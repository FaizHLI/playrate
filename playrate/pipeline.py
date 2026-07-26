"""Fetch everything, then work out what it means.

Two deliberately separate phases. `collect()` talks to the network and writes a
snapshot; `build()` reads that snapshot and produces the JSON the dashboard
renders. Keeping them apart means the analysis can be reworked a dozen times
without scraping Backloggd a dozen times.
"""
from __future__ import annotations

from datetime import date
from typing import Callable, Dict, List, Optional

from . import snapshot
from .config import Config
from .metrics import coach, forecast, outcome, playrate, wip
from .model import BACKLOG, PLAYING, WISHLIST, Library
from .sources import backloggd, hltb, igdb
from .sources import steam as steam_source
from .sources import steamlog as steamlog_source

Reporter = Callable[[str], None]


def _noop(msg: str) -> None:
    pass


def collect(cfg: Config, *, report: Reporter = _noop,
            skip: Optional[List[str]] = None, headless: bool = True) -> Library:
    """Pull every configured source into one library and save a snapshot."""
    skip = set(skip or [])
    lib = Library()
    meta: Dict[str, object] = {"sources": {}, "errors": {}}

    if "backloggd" not in skip:
        report("Reading Backloggd shelves and journal…")
        try:
            stats = backloggd.collect(lib, cfg.backloggd_user, headless=headless)
            meta["sources"]["backloggd"] = stats
            if not cfg.backloggd_user and stats.get("user"):
                cfg.backloggd_user = str(stats["user"])
            report(f"  shelves: playing={stats.get('playing')} "
                   f"played={stats.get('played')} backlog={stats.get('backlog')} "
                   f"wishlist={stats.get('wishlist')}, "
                   f"journal={stats.get('journal')}")
        except backloggd.BackloggdError as e:
            meta["errors"]["backloggd"] = str(e)
            report(f"  ! Backloggd: {e}")

    if "steamlog" not in skip and steamlog_source.available():
        report("Importing the local steamlog session queue…")
        stats = steamlog_source.collect(lib)
        meta["sources"]["steamlog"] = stats
        report(f"  {stats['sessions']} session(s)")

    if "steam" not in skip and cfg.has_steam:
        report("Reading the Steam library and achievements…")
        try:
            stats = steam_source.collect(cfg, lib)
            meta["sources"]["steam"] = stats
            report(f"  {stats['owned_played']} played app(s), "
                   f"{stats['achievements']} with achievement data")
        except steam_source.SteamError as e:
            meta["errors"]["steam"] = str(e)
            report(f"  ! Steam: {e}")

    # Order matters: sessions have to be merged before anything derives dates
    # from them, and playtime has to be settled before HLTB decides which games
    # are worth pricing.
    lib.dedupe_sessions()
    lib.backfill_from_sessions()

    if cfg.exclude:
        lib.drop(cfg.exclude)

    if "hltb" not in skip:
        report("Looking up completion times on HowLongToBeat…")
        try:
            stats = hltb.collect(cfg, lib)
            meta["sources"]["hltb"] = stats
            report(f"  matched {stats['matched']}, missed {stats['missed']}")
        except hltb.HLTBUnavailable as e:
            meta["errors"]["hltb"] = str(e)
            report(f"  ! HowLongToBeat: {e}")

    if "igdb" not in skip and cfg.has_igdb:
        report("Fetching genres from IGDB…")
        try:
            stats = igdb.collect(cfg, lib)
            meta["sources"]["igdb"] = stats
            report(f"  matched {stats.get('matched', 0)}")
        except igdb.IGDBError as e:
            meta["errors"]["igdb"] = str(e)
            report(f"  ! IGDB: {e}")

    tally = outcome.annotate(lib)
    meta["outcomes"] = tally
    meta["backloggd_user"] = cfg.backloggd_user
    report(f"Classified {len(lib.games)} games: "
           + ", ".join(f"{k}={v}" for k, v in sorted(tally.items())))

    snapshot.save(lib, meta)
    return lib


def build(cfg: Config, lib: Optional[Library] = None) -> dict:
    """Turn a snapshot into the payload the dashboard reads."""
    if lib is None:
        lib = snapshot.load()
        if lib is None:
            raise RuntimeError("No snapshot yet — run `playrate collect` first.")

    outcome.annotate(lib)

    play = playrate.summary(lib)
    wip_panel = wip.analysis(lib, cfg.wip_target)
    in_flight_keys = [row["key"] for row in wip_panel["in_flight"]]
    fc = forecast.summary(lib, in_flight_keys)

    # Give the coach the ranked forecast rows for the games actually in flight.
    coaching = coach.build(lib, fc["games"], wip_panel, play, cfg.stall_days)

    rate, rate_n = outcome.completion_rate(lib)
    by_year = outcome.ended_by_year(lib)

    library_stats = {
        "total_games": len(lib.games),
        "played": sum(1 for g in lib.games.values() if g.minutes_played > 0),
        "lifetime_hours": round(
            sum(g.minutes_played for g in lib.games.values()) / 60.0, 1),
        "rated": sum(1 for g in lib.games.values() if g.rating),
        "shelves": {
            "playing": sum(1 for g in lib.games.values() if g.status == PLAYING),
            "backlog": sum(1 for g in lib.games.values() if g.status == BACKLOG),
            "wishlist": sum(1 for g in lib.games.values() if g.status == WISHLIST),
        },
        "outcomes": {},
    }
    for game in lib.games.values():
        library_stats["outcomes"][game.outcome] = (
            library_stats["outcomes"].get(game.outcome, 0) + 1)

    return {
        "generated": date.today().isoformat(),
        "meta": snapshot.load_meta(),
        "library": library_stats,
        "completion_rate": {"value": round(rate, 3) if rate is not None else None,
                            "n": rate_n},
        "ended_by_year": by_year,
        "backlog": outcome.backlog_size(lib),
        "playrate": play,
        "wip": wip_panel,
        "wip_curve": wip.counterfactual_curve(lib),
        "forecast": fc,
        "coach": coaching,
        "transitions": snapshot.transitions(),
        "top_games": sorted(
            ({"title": g.title, "hours": g.hours_played, "outcome": g.outcome,
              "progress": g.progress, "rating": g.rating,
              "last_played": g.last_played, "genres": g.genres}
             for g in lib.games.values() if g.minutes_played > 0),
            key=lambda r: -r["hours"],
        )[:25],
    }
