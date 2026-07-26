"""HowLongToBeat: the reference class.

This is the outside view. Left to our own devices we estimate how much of a
game is left by feel, which is exactly the inside view that produces the
planning fallacy. HLTB replaces that guess with the pooled experience of
thousands of other players who finished the same game — a distribution instead
of a hunch.

Two caveats the UI is expected to repeat rather than hide:
  * these are self-reported times, skewed toward engaged players who bother to
    submit, and
  * a fuzzy title match to the wrong game silently corrupts the forecast, so
    `model.best_match` is deliberately strict and misses are left blank.
"""
from __future__ import annotations

from typing import Dict, Optional

from .. import cache
from ..config import Config
from ..model import Game, Library, best_match, canonical

TTL = 30 * cache.DAY


class HLTBUnavailable(RuntimeError):
    pass


def _search(title: str) -> Optional[dict]:
    """Query HLTB and return the best-matching entry as a plain dict."""
    try:
        from howlongtobeatpy import HowLongToBeat
    except ImportError as e:  # pragma: no cover - depends on install
        raise HLTBUnavailable(
            "howlongtobeatpy isn't installed. Run: pip install howlongtobeatpy"
        ) from e

    try:
        results = HowLongToBeat().search(title)
    except Exception:
        # The library scrapes an undocumented endpoint; a change there should
        # degrade the forecast, not crash the whole collection run.
        return None
    if not results:
        return None

    by_name = {r.game_name: r for r in results if getattr(r, "game_name", None)}
    picked_name = best_match(title, by_name.keys())
    if picked_name is None:
        return None
    r = by_name[picked_name]

    def hours(attr: str) -> Optional[float]:
        value = getattr(r, attr, None)
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None
        return round(value, 2) if value > 0 else None

    return {
        "name": r.game_name,
        "main": hours("main_story"),
        "extra": hours("main_extra"),
        "completionist": hours("completionist"),
    }


def lookup(title: str) -> Optional[dict]:
    """Cached HLTB lookup for one title."""
    return cache.memo("hltb", canonical(title), TTL, lambda: _search(title))


def collect(cfg: Config, lib: Library, *, only_played: bool = True) -> Dict[str, int]:
    """Attach completion times to games in `lib`.

    By default only games you've actually started are looked up: an untouched
    600-game backlog would mean 600 scrape requests to a volunteer-run site to
    populate a column nothing reads yet.
    """
    targets = [
        g for g in lib.games.values()
        if (not only_played or g.minutes_played > 0) and not g.is_trial
    ]
    matched = missed = 0
    for game in targets:
        query = cfg.hltb_overrides.get(game.key, game.title)
        data = lookup(query)
        if not data:
            missed += 1
            continue
        game.hltb_main = data.get("main")
        game.hltb_extra = data.get("extra")
        game.hltb_completionist = data.get("completionist")
        if "hltb" not in game.sources:
            game.sources.append("hltb")
        matched += 1
    return {"matched": matched, "missed": missed}


def unmatched(lib: Library) -> list[Game]:
    """Games we played but couldn't price — candidates for `hltb_overrides`."""
    return sorted(
        (g for g in lib.games.values()
         if g.minutes_played > 0 and g.hltb_main is None and not g.is_trial),
        key=lambda g: g.minutes_played,
        reverse=True,
    )
