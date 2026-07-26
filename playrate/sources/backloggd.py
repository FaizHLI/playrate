"""Backloggd: your shelves, your ratings, and your journal.

Backloggd has no public API and no CSV export — "Exporting" has been an open
roadmap item with thousands of votes for years — so the only way to get your
own data back out is to render the site as you and read it. That means
Playwright with a saved login, not `requests`: the site sits behind BotStopper,
which serves a plain HTTP client an "Access Denied" page and nothing else.

Everything here was derived by pointing `playrate probe` at a real account, so
a few things are worth writing down before they get lost:

  * `/u/<user>/games/playing/` is a *sort order*, not a filter. The real filter
    is `/u/<user>/games/added:desc/type:<type>/`.
  * Only four `type:` values exist — playing, played, backlog, wishlist. Any
    other value (`type:completed`, `status:completed`, …) is silently ignored
    and you get the whole unfiltered library back, looking exactly like a
    successful response. `_looks_unfiltered` exists to catch that.
  * Listing pages hold 40 tiles and paginate with `?page=N`. The journal does
    not paginate at all — it renders every entry at once, and `?page=2` returns
    page one again.
  * A tile's anchor sits *inside* `div.game-cover`, not around it, and the
    title lives in the cover image's `alt`. The card also carries
    `data-rating` on a 1–10 scale, which is a free read of your rating.
  * Journal rows are `div.journal_entry`, but the date is split: the month
    heading appears only on the first entry of each month and has to be
    carried forward, while `.date-day` holds the day number.
"""
from __future__ import annotations

import contextlib
import json
import re
from datetime import datetime
from typing import Dict, Iterator, List, Optional

from ..model import (
    BACKLOG, PLAYED, PLAYING, WISHLIST,
    Library, PlaySession, canonical, looks_like_trial,
)
from ..paths import browser_state_path, cache_dir, steamlog_home

BASE = "https://backloggd.com"

#: Text that means a bot wall rather than a page.
CHALLENGE_MARKERS = [
    "Just a moment", "Checking your browser", "Verifying you are human",
    "Access Denied", "Oh noes!", "BotStopper", "cf-browser-verification",
]

#: The only library filters Backloggd honours.
#
# Ordered least- to most-specific *on purpose*. A game you're currently playing
# also appears on the `played` shelf, and one you own appears on both `backlog`
# and, once touched, `played`. Since each shelf overwrites the status of the
# games it contains, the most specific shelf has to be applied last or every
# in-progress game gets quietly relabelled as finished-with.
SHELF_TYPES = {
    WISHLIST: "wishlist",
    BACKLOG: "backlog",
    PLAYED: "played",
    PLAYING: "playing",
}

PAGE_SIZE = 40      # tiles per listing page
MAX_PAGES = 60      # hard stop, ~2,400 games

_HOURS_MINUTES = re.compile(r"(?:(\d+)\s*h)?\s*(?:(\d+)\s*m)?", re.IGNORECASE)
_HRS = re.compile(r"([\d.]+)\s*hrs?\b", re.IGNORECASE)
_MONTH_YEAR = re.compile(
    r"([A-Za-z]+)[,\s]+(\d{4})")
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun",
     "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}

# Pull every tile off a listing page in one round trip. Doing this in the page
# rather than with per-element Playwright calls turns ~40 IPC round trips into
# one, which is the difference between a 6-page shelf taking seconds and taking
# most of a minute.
JS_CARDS = """() => [...document.querySelectorAll('div.game-cover')].map(card => {
  const anchor = card.querySelector("a[href^='/games/']")
               || card.closest("a[href^='/games/']");
  const img = card.querySelector('img');
  const wrap = card.parentElement;
  return {
    href:   anchor ? anchor.getAttribute('href') : null,
    title:  img ? img.getAttribute('alt') : null,
    rating: card.getAttribute('data-rating'),
    text:   wrap ? wrap.innerText.trim() : ''
  };
})"""

# Journal rows, with the month heading left in place so Python can carry it.
JS_JOURNAL = """() => [...document.querySelectorAll('div.journal_entry')].map(row => {
  const link  = row.querySelector(".game-name a[href^='/games/']")
              || row.querySelector("a[href^='/games/']");
  const cover = row.querySelector('div.game-cover img');
  const day   = row.querySelector('.date-day');
  const month = row.querySelector('.month-year-date h4');
  const time  = [...row.querySelectorAll('.journal-time')]
                  .map(e => e.innerText.trim()).filter(Boolean)[0] || null;
  const stars = row.querySelector('.journal-rating .stars-top');
  return {
    href:  link ? link.getAttribute('href') : null,
    title: (link && link.innerText.trim()) || (cover && cover.getAttribute('alt')) || null,
    day:   day ? day.innerText.trim() : null,
    month: month ? month.innerText.trim() : null,
    time:  time,
    stars: stars ? stars.getAttribute('style') : null
  };
})"""


class BackloggdError(RuntimeError):
    pass


class NotLoggedIn(BackloggdError):
    pass


# --------------------------------------------------------------------------
# browser plumbing
# --------------------------------------------------------------------------
def _require_playwright():
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as e:
        raise BackloggdError(
            "Playwright isn't installed. Run:\n"
            "    pip install playwright\n"
            "    python -m playwright install chromium"
        ) from e
    return sync_playwright


def state_file() -> Optional[str]:
    """Our saved login, falling back to the companion steamlog tool's.

    steamlog already signs in to Backloggd to post journal entries, so reusing
    its cookies means you don't log in twice on one machine to one account.
    """
    ours = browser_state_path()
    if ours.exists():
        return str(ours)
    theirs = steamlog_home() / "backloggd_state.json"
    if theirs.exists():
        return str(theirs)
    return None


@contextlib.contextmanager
def browser(headless: bool = True, state: Optional[str] = None) -> Iterator:
    """A Chromium page carrying our Backloggd session."""
    sync_playwright = _require_playwright()
    with sync_playwright() as pw:
        b = pw.chromium.launch(headless=headless)
        ctx = b.new_context(
            storage_state=state if state else (state_file() or None),
            viewport={"width": 1440, "height": 2400},
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
            ),
        )
        page = ctx.new_page()
        try:
            yield page
        finally:
            with contextlib.suppress(Exception):
                ctx.close()
            with contextlib.suppress(Exception):
                b.close()


def _blocked(page) -> bool:
    try:
        head = page.inner_text("body", timeout=4000)[:600].lower()
    except Exception:
        return False
    return any(m.lower() in head for m in CHALLENGE_MARKERS)


def _goto(page, url: str, *, settle_ms: int = 900) -> None:
    """Navigate, waiting out a bot check if one appears."""
    page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(settle_ms)
    for _ in range(3):
        if not _blocked(page):
            return
        page.wait_for_timeout(2500)
    raise BackloggdError(
        f"Backloggd served a bot check for {url} that didn't clear.\n"
        "Run `playrate login` to refresh the session in a visible browser."
    )


def detect_username(page) -> Optional[str]:
    """Read the signed-in username out of the header profile link."""
    _goto(page, BASE + "/")
    hrefs = page.evaluate(
        """() => [...document.querySelectorAll("a[href^='/u/']")]
                   .map(a => a.getAttribute('href'))"""
    )
    for href in hrefs or []:
        m = re.match(r"^/u/([^/]+)/?$", href or "")
        if m and m.group(1) not in {"", "sign_in", "sign_up"}:
            return m.group(1)
    return None


def login(timeout_s: int = 300) -> str:
    """Open a real window, wait for sign-in, then save the cookies."""
    print("Opening Backloggd in a browser window. Sign in, then come back here.")
    with browser(headless=False, state=None) as page:
        page.goto(BASE + "/login/", wait_until="domcontentloaded", timeout=60000)
        deadline = datetime.now().timestamp() + timeout_s
        while datetime.now().timestamp() < deadline:
            page.wait_for_timeout(2000)
            user = None
            with contextlib.suppress(Exception):
                hrefs = page.evaluate(
                    """() => [...document.querySelectorAll("a[href^='/u/']")]
                               .map(a => a.getAttribute('href'))"""
                )
                for href in hrefs or []:
                    m = re.match(r"^/u/([^/]+)/?$", href or "")
                    if m and m.group(1) not in {"", "sign_in", "sign_up"}:
                        user = m.group(1)
                        break
            if user:
                page.context.storage_state(path=str(browser_state_path()))
                print(f"Signed in as {user}. Session saved.")
                return user
        raise NotLoggedIn("Timed out waiting for sign-in.")


# --------------------------------------------------------------------------
# parsing
# --------------------------------------------------------------------------
def parse_minutes(text: Optional[str]) -> int:
    """"0h 31m" / "10h 25m" / "3 hrs" -> minutes. 0 when absent."""
    if not text:
        return 0
    hrs = _HRS.search(text)
    if hrs:
        with contextlib.suppress(ValueError):
            return int(round(float(hrs.group(1)) * 60))
    m = _HOURS_MINUTES.search(text)
    if m and (m.group(1) or m.group(2)):
        return int(m.group(1) or 0) * 60 + int(m.group(2) or 0)
    return 0


def parse_month_year(text: Optional[str]) -> Optional[tuple]:
    """"July, 2026" -> (2026, 7)."""
    if not text:
        return None
    m = _MONTH_YEAR.search(text)
    if not m:
        return None
    month = _MONTHS.get(m.group(1)[:3].lower())
    if not month:
        return None
    return int(m.group(2)), month


def parse_stars(style: Optional[str]) -> Optional[float]:
    """`width:80%` on the star overlay -> 4.0 stars."""
    if not style:
        return None
    m = re.search(r"width:\s*([\d.]+)%", style)
    if not m:
        return None
    with contextlib.suppress(ValueError):
        return round(float(m.group(1)) / 20.0, 1)
    return None


def rating_from_card(raw: Optional[str]) -> Optional[float]:
    """Backloggd's `data-rating` is 1..10; we store 0.5..5.0 stars."""
    if not raw:
        return None
    with contextlib.suppress(ValueError):
        value = float(raw)
        if value > 0:
            return round(value / 2.0, 1)
    return None


def _slug(href: Optional[str]) -> Optional[str]:
    m = re.match(r"^/games/([^/?#]+)", href or "")
    return m.group(1) if m else None


def _community_hours(text: str) -> Optional[float]:
    """Tile caption "Fortnite | 1523 hrs" -> 1523.0, on the hours views."""
    m = _HRS.search(text or "")
    if not m:
        return None
    with contextlib.suppress(ValueError):
        return float(m.group(1))
    return None


# --------------------------------------------------------------------------
# scraping
# --------------------------------------------------------------------------
def _listing(page, url_base: str) -> List[dict]:
    """Every tile across a paginated listing, deduplicated by slug."""
    seen: Dict[str, dict] = {}
    for page_no in range(1, MAX_PAGES + 1):
        url = url_base if page_no == 1 else f"{url_base}?page={page_no}"
        _goto(page, url)
        rows = page.evaluate(JS_CARDS)
        fresh = 0
        for row in rows:
            slug = _slug(row.get("href"))
            if slug and slug not in seen:
                row["slug"] = slug
                seen[slug] = row
                fresh += 1
        # No new slugs means Backloggd handed us a repeat of the last page,
        # which is how it signals "past the end" rather than 404ing.
        if fresh == 0 or len(rows) < PAGE_SIZE:
            break
    return list(seen.values())


def _looks_unfiltered(shelves: Dict[str, List[dict]]) -> Optional[str]:
    """Detect Backloggd silently ignoring a filter and returning everything.

    Two shelves that come back with an identical set of slugs is the tell. If
    that ever happens the statuses are worthless, and it's far better to say so
    than to publish a dashboard built on 200 mislabelled games.
    """
    signatures = {
        status: frozenset(r["slug"] for r in rows)
        for status, rows in shelves.items() if rows
    }
    names = list(signatures)
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            if signatures[a] and signatures[a] == signatures[b]:
                return (f"shelves '{a}' and '{b}' returned identical games — "
                        "Backloggd appears to be ignoring the type filter")
    return None


def scrape_shelves(page, user: str) -> Dict[str, List[dict]]:
    out: Dict[str, List[dict]] = {}
    for status, type_value in SHELF_TYPES.items():
        url = f"{BASE}/u/{user}/games/added:desc/type:{type_value}/"
        out[status] = _listing(page, url)
    return out


def scrape_community_hours(page, user: str) -> Dict[str, float]:
    """Backloggd's community average completion time per game, by slug.

    A weaker reference class than HowLongToBeat — it averages time *logged*, so
    anything live-service reads as hundreds of hours — but it covers console
    games that never touch Steam, so it earns its keep as a fallback.
    """
    out: Dict[str, float] = {}
    for row in _listing(page, f"{BASE}/u/{user}/games/avg-finish-time/"):
        hours = _community_hours(row.get("text", ""))
        if hours:
            out[row["slug"]] = hours
    return out


def scrape_journal(page, user: str) -> List[PlaySession]:
    """Every dated journal entry. Backloggd renders them all on one page."""
    _goto(page, f"{BASE}/u/{user}/journal/", settle_ms=1600)
    rows = page.evaluate(JS_JOURNAL)

    sessions: List[PlaySession] = []
    seen = set()
    year = month = day = None

    for row in rows:
        # Backloggd prints each date label exactly once and leaves it blank on
        # every following row that shares it — the month heading on the first
        # entry of a month, the day number on the first entry of a day. Both
        # have to be carried forward. Skipping the blanks instead silently
        # drops every second and third session of any day you played twice,
        # which is precisely the heavy days you most want counted.
        got = parse_month_year(row.get("month"))
        if got:
            year, month = got
        day_raw = (row.get("day") or "").strip()
        if day_raw.isdigit():
            day = int(day_raw)
        if not (year and month and day and 1 <= day <= 31):
            continue

        title = (row.get("title") or "").strip()
        slug = _slug(row.get("href"))
        if not title and slug:
            title = slug.replace("-", " ").title()
        key = canonical(title)
        if not key:
            continue

        date = f"{year:04d}-{month:02d}-{day:02d}"
        if (key, date) in seen:
            continue
        seen.add((key, date))

        sessions.append(PlaySession(
            key=key, date=date, minutes=parse_minutes(row.get("time")),
            source="backloggd", title=title,
        ))
    return sessions


def collect(lib: Library, user: str = "", *, want_journal: bool = True,
            want_community: bool = True, headless: bool = True) -> Dict[str, object]:
    """Fill `lib` with shelves, ratings and journal entries."""
    stats: Dict[str, object] = {}
    with browser(headless=headless) as page:
        if not user:
            user = detect_username(page) or ""
            if not user:
                raise NotLoggedIn(
                    "Not signed in to Backloggd. Run `playrate login` first."
                )
        stats["user"] = user

        shelves = scrape_shelves(page, user)
        warning = _looks_unfiltered(shelves)
        if warning:
            raise BackloggdError(
                f"Refusing to import Backloggd statuses: {warning}.\n"
                "Run `playrate probe` to see what the shelf pages returned."
            )

        for status, rows in shelves.items():
            for row in rows:
                title = (row.get("title") or "").strip()
                key = canonical(title)
                if not key:
                    continue
                lib.upsert(key, title, "backloggd",
                           backloggd_slug=row["slug"],
                           rating=rating_from_card(row.get("rating")),
                           is_trial=looks_like_trial(title))
                # upsert deliberately won't overwrite; status is the one field
                # where the shelf we just asked for is the authority.
                lib.games[key].status = status
            stats[status] = len(rows)

        if want_community:
            hours = scrape_community_hours(page, user)
            hit = 0
            for game in lib.games.values():
                if game.backloggd_slug in hours:
                    game.community_hours = hours[game.backloggd_slug]
                    hit += 1
            stats["community_hours"] = hit

        if want_journal:
            entries = scrape_journal(page, user)
            for entry in entries:
                lib.upsert(entry.key, entry.title, "backloggd")
                lib.add_session(entry)
            stats["journal"] = len(entries)

    return stats


# --------------------------------------------------------------------------
# discovery
# --------------------------------------------------------------------------
def probe(user: Optional[str] = None, headless: bool = True) -> dict:
    """Report what the scraper can see, and save each page's HTML.

    Run this when the numbers look wrong. It writes rendered HTML into
    ~/.playrate/cache/probe/ so the selectors above can be re-tuned against
    reality instead of guesswork.
    """
    out: dict = {"base": BASE, "pages": {}}
    dest = cache_dir() / "probe"
    dest.mkdir(parents=True, exist_ok=True)

    with browser(headless=headless) as page:
        detected = detect_username(page)
        out["detected_user"] = detected
        user = user or detected
        if not user:
            out["error"] = "not signed in — run `playrate login`"
            return out

        targets = {"journal": f"{BASE}/u/{user}/journal/",
                   "avg-finish-time": f"{BASE}/u/{user}/games/avg-finish-time/"}
        for status, type_value in SHELF_TYPES.items():
            targets[f"shelf-{status}"] = (
                f"{BASE}/u/{user}/games/added:desc/type:{type_value}/")

        for label, url in targets.items():
            info: dict = {"url": url}
            try:
                _goto(page, url)
                info["title"] = page.title()
                cards = page.evaluate(JS_CARDS)
                info["cards"] = len(cards)
                info["with_href"] = sum(1 for c in cards if c.get("href"))
                info["with_rating"] = sum(1 for c in cards if c.get("rating"))
                info["sample"] = cards[:3]
                if label == "journal":
                    rows = page.evaluate(JS_JOURNAL)
                    info["journal_rows"] = len(rows)
                    info["journal_sample"] = rows[:3]
                (dest / f"{label}.html").write_text(page.content(), encoding="utf-8")
                info["html"] = str(dest / f"{label}.html")
            except Exception as e:
                info["error"] = f"{type(e).__name__}: {e}"
            out["pages"][label] = info

    (dest / "probe.json").write_text(
        json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    return out
