"""The shared vocabulary: one Game, one PlaySession, and one way to name things.

Four sources describe the same game four different ways. Steam says
"Street Fighter™ 6", Backloggd says "Street Fighter 6", HowLongToBeat says
"Street Fighter 6" but files Final Fantasy under roman numerals, and IGDB has
its own slugs. Nothing joins unless we agree on a canonical key first, so
`canonical()` is the load-bearing function in this file: get it wrong and a
game silently splits into two half-populated records, each with half the
playtime and no completion estimate.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from typing import Dict, Iterable, List, Optional

# Backloggd's shelves, plus "unknown" for games we only ever saw on Steam.
#
# These four are the *only* shelves Backloggd can actually filter a library by.
# It has richer per-log statuses (Completed, Retired, Shelved, Abandoned), but
# they aren't addressable from a URL — asking for one silently returns the
# entire unfiltered library, which is a spectacular way to mislabel 200 games.
# So "played" here means "I've stopped playing this", and whether that was a
# finish or a bailout is inferred in metrics/outcome.py from actual progress.
PLAYING, PLAYED, BACKLOG, WISHLIST, UNKNOWN = (
    "playing", "played", "backlog", "wishlist", "unknown",
)

#: Shelves representing games you own an intention about, in funnel order.
SHELVES = (PLAYING, PLAYED, BACKLOG, WISHLIST)

#: Derived outcomes, computed rather than scraped. See metrics/outcome.py.
FINISHED, DROPPED, IN_PROGRESS, UNPLAYED = (
    "finished", "dropped", "in_progress", "unplayed",
)

#: Editions and re-releases that don't change which game it is.
_EDITION_NOISE = re.compile(
    r"\b("
    r"game of the year|goty|definitive|enhanced|complete|ultimate|deluxe|"
    r"premium|gold|special|anniversary|remastered|remaster|redux|"
    r"director'?s cut|extended|standard|legacy|classic"
    r")\b\s*(edition|version|cut)?",
    re.IGNORECASE,
)

#: Trial builds share a name with the real game but are a separate Steam app.
_TRIAL_SUFFIX = re.compile(r"\b(playtest|demo|beta|open beta|closed beta|trial)\b\s*$",
                           re.IGNORECASE)

_ROMAN = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
    "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}

_APOSTROPHE = re.compile(r"['’ʼ]")
_PUNCT = re.compile(r"[^\w\s]", re.UNICODE)
_SPACE = re.compile(r"\s+")


def looks_like_trial(title: str) -> bool:
    """True for playtests, demos and betas — a different app, the same game."""
    return bool(_TRIAL_SUFFIX.search(title.strip()))


def canonical(title: str) -> str:
    """Reduce a title to a key that survives the differences between sources.

    Strips trademark glyphs and accents, drops edition noise, folds roman
    numerals to digits (so "Final Fantasy VII" meets "Final Fantasy 7"), and
    collapses everything else to lowercase words joined by hyphens.
    """
    if not title:
        return ""
    # Strip the trademark glyphs *before* normalising. NFKD is a compatibility
    # decomposition, so it rewrites "™" to the literal letters "TM" — run it
    # first and "Street Fighter™ 6" becomes "street-fightertm-6", which never
    # meets the Backloggd spelling and quietly splits the game in two.
    text = title
    for glyph in ("™", "®", "©", "℠"):
        text = text.replace(glyph, " ")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = text.replace("&", " and ")

    text = _TRIAL_SUFFIX.sub(" ", text)
    text = _EDITION_NOISE.sub(" ", text)

    # Apostrophes are deleted, not spaced. Every other punctuation mark
    # separates words, but "Baldur's Gate" spaced becomes "baldur s gate",
    # which no longer matches a source that writes "Baldurs Gate". Same for
    # Assassin's Creed and Tom Clancy's, all of which appear in real libraries.
    text = _APOSTROPHE.sub("", text)
    text = _PUNCT.sub(" ", text)
    text = _SPACE.sub(" ", text).strip().lower()

    words = [_ROMAN.get(w, w) for w in text.split()]
    words = [str(w) for w in words if str(w) not in {"the", "a", "an"}]
    return "-".join(words)


def similarity(a: str, b: str) -> float:
    """0..1 similarity between two canonical keys."""
    return SequenceMatcher(None, a, b).ratio()


def best_match(target: str, candidates: Iterable[str], threshold: float = 0.86
               ) -> Optional[str]:
    """The closest candidate to `target`, or None if nothing clears `threshold`.

    Used for HowLongToBeat, whose search returns near-misses cheerfully — a
    loose threshold here means a 40-hour RPG gets the completion time of an
    unrelated spin-off, which silently poisons every forecast downstream.
    """
    target_key = canonical(target)
    best, best_score = None, 0.0
    for cand in candidates:
        score = similarity(target_key, canonical(cand))
        if score > best_score:
            best, best_score = cand, score
    return best if best_score >= threshold else None


@dataclass
class PlaySession:
    """One dated chunk of play. The atom every play-rate metric is built from."""
    key: str                 # canonical game key
    date: str                # YYYY-MM-DD, local calendar day
    minutes: int
    source: str              # backloggd | steamlog | steam
    note: str = ""
    title: str = ""          # the title as this source spelled it

    @property
    def hours(self) -> float:
        return self.minutes / 60.0


@dataclass
class Game:
    """Everything we know about one game, merged across sources."""
    key: str
    title: str
    status: str = UNKNOWN

    # identifiers
    steam_appid: Optional[int] = None
    backloggd_slug: Optional[str] = None
    igdb_id: Optional[int] = None

    # playtime, in minutes, best available estimate
    minutes_played: int = 0
    minutes_source: str = ""     # which source supplied minutes_played

    # completion signals
    hltb_main: Optional[float] = None           # hours, median main story
    hltb_extra: Optional[float] = None          # hours, main + extras
    hltb_completionist: Optional[float] = None  # hours, 100%
    achievements_unlocked: Optional[int] = None
    achievements_total: Optional[int] = None

    #: Backloggd's community median completion time, in hours. A second
    #: reference class, used only when HowLongToBeat has no match — it's
    #: computed from time *logged*, so live-service games skew it badly.
    community_hours: Optional[float] = None

    # context
    rating: Optional[float] = None    # 0.5..5.0 stars (Backloggd shows 1..10)
    genres: List[str] = field(default_factory=list)
    released: Optional[str] = None
    first_played: Optional[str] = None
    last_played: Optional[str] = None
    is_trial: bool = False

    # derived by metrics/outcome.py; stored here so one JSON dump feeds the UI
    outcome: str = UNPLAYED
    progress: Optional[float] = None       # 0..1+, share of the main story done
    progress_basis: str = ""               # "hltb" | "achievements" | "community"

    # provenance, so the UI can be honest about where a number came from
    sources: List[str] = field(default_factory=list)

    @property
    def hours_played(self) -> float:
        return round(self.minutes_played / 60.0, 1)

    @property
    def achievement_fraction(self) -> Optional[float]:
        if not self.achievements_total:
            return None
        return (self.achievements_unlocked or 0) / self.achievements_total

    def backloggd_url(self) -> Optional[str]:
        if self.backloggd_slug:
            return f"https://backloggd.com/games/{self.backloggd_slug}/"
        return None

    def steam_url(self) -> Optional[str]:
        if self.steam_appid:
            return f"https://store.steampowered.com/app/{self.steam_appid}/"
        return None


class Library:
    """A keyed collection of games plus the sessions that touched them."""

    def __init__(self) -> None:
        self.games: Dict[str, Game] = {}
        self.sessions: List[PlaySession] = []

    # --- building ----------------------------------------------------------
    def upsert(self, key: str, title: str, source: str, **fields) -> Game:
        """Merge a source's view of a game in, without clobbering what we have.

        Later sources fill gaps but never overwrite a value that is already
        set, except for `status`, where Backloggd is authoritative and passes
        an explicit value.
        """
        game = self.games.get(key)
        if game is None:
            game = Game(key=key, title=title)
            self.games[key] = game
        elif looks_like_trial(game.title) and title and not looks_like_trial(title):
            # A playtest and the real game share a canonical key. Whichever we
            # saw first, the record should carry the real game's name.
            game.title = title
        if source not in game.sources:
            game.sources.append(source)

        # Derived from the resolved title rather than accepted per-source: a
        # sighting under the real name has to be able to clear the flag, and
        # the generic merge below cannot do that (`False in (None, "", [], 0)`
        # is True in Python, so a False never survives it).
        fields.pop("is_trial", None)
        game.is_trial = looks_like_trial(game.title)

        for name, value in fields.items():
            if value in (None, "", [], 0) and name != "status":
                continue
            current = getattr(game, name, None)
            if current in (None, "", [], 0, UNKNOWN):
                setattr(game, name, value)
        return game

    def add_session(self, session: PlaySession) -> None:
        self.sessions.append(session)

    # --- queries -----------------------------------------------------------
    def get(self, key: str) -> Optional[Game]:
        return self.games.get(key)

    def sessions_for(self, key: str) -> List[PlaySession]:
        return [s for s in self.sessions if s.key == key]

    def by_status(self, *statuses: str) -> List[Game]:
        wanted = set(statuses)
        return [g for g in self.games.values() if g.status in wanted]

    def drop(self, keys: Iterable[str]) -> None:
        """Remove games (and their sessions) — used for the exclude list."""
        dead = set(keys)
        for k in dead:
            self.games.pop(k, None)
        self.sessions = [s for s in self.sessions if s.key not in dead]

    def dedupe_sessions(self) -> None:
        """Collapse the same game-day reported by more than one source.

        Backloggd's journal and the local steamlog queue overlap by design:
        steamlog wrote most of those journal entries. Counting both would
        double every recent day's hours and inflate every velocity figure, so
        one entry per game-day wins, preferring the source with more detail.
        """
        priority = {"backloggd": 3, "steamlog": 2, "steam": 1}
        best: Dict[tuple, PlaySession] = {}
        for s in self.sessions:
            slot = (s.key, s.date)
            held = best.get(slot)
            if held is None:
                best[slot] = s
                continue
            if priority.get(s.source, 0) > priority.get(held.source, 0):
                # Keep the richer source's row, but never lose recorded time —
                # or the note, which usually came from the local queue rather
                # than from the website.
                s.minutes = max(s.minutes, held.minutes)
                if not s.note and held.note:
                    s.note = held.note
                best[slot] = s
            else:
                held.minutes = max(held.minutes, s.minutes)
                if not held.note and s.note:
                    held.note = s.note
        self.sessions = sorted(best.values(), key=lambda s: (s.date, s.key))

    def backfill_from_sessions(self) -> None:
        """Derive first/last played and a playtime floor from session history.

        Steam only knows lifetime totals for games you still own on Steam; the
        Backloggd journal is the only record for anything played elsewhere, so
        for those games the summed journal hours *are* the playtime.
        """
        for key, game in self.games.items():
            rows = [s for s in self.sessions if s.key == key]
            if not rows:
                continue
            dates = sorted(s.date for s in rows)
            game.first_played = game.first_played or dates[0]
            game.last_played = max(game.last_played or "", dates[-1]) or None
            logged = sum(s.minutes for s in rows)
            if logged > game.minutes_played:
                game.minutes_played = logged
                game.minutes_source = game.minutes_source or "sessions"
