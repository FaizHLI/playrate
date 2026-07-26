"""When you will actually finish, estimated from the outside.

Asked how much of a game is left, people answer from the inside: they picture
the bit they're in and extrapolate. That's the planning fallacy, and it is
remarkably resistant to knowing about it. The documented fix is to stop
introspecting and look at a reference class — what actually happened to
comparable cases — which here means two things:

  * how long this game takes other people (HowLongToBeat's median), and
  * how *you* compare to that median on the games you've already finished.

The second is what makes this yours rather than generic. If your finished
games consistently took 1.4x the median, every remaining estimate is scaled by
1.4 rather than pretending you're average. That correction is computed from
your own history in `calibration()`.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Dict, List, Optional

from ..model import FINISHED, Game, Library
from .confidence import LOW, MEDIUM, NONE, Stat, stat
from .outcome import ENDLESS, FINISH_THRESHOLD, reference_hours
from .playrate import ewma_velocity, game_velocity, weekly_hours

#: Clamp the personal correction. With three finished games a single outlier
#: can otherwise produce a 4x multiplier and a forecast measured in years.
CALIBRATION_BOUNDS = (0.5, 2.5)


def calibration(lib: Library) -> Stat:
    """How your completion times compare to the community median.

    >1 means you take longer than most people (explored more, played on a
    harder difficulty, put it down for a month). <1 means you move faster.
    """
    ratios = []
    for game in lib.games.values():
        if game.outcome != FINISHED or not game.hltb_main:
            continue
        if game.hours_played <= 0:
            continue
        ratios.append(game.hours_played / game.hltb_main)

    if not ratios:
        return stat(None, 0, "x", "Your pace vs the median",
                    caveat="No finished games with a reference time yet.")

    ratios.sort()
    median = ratios[len(ratios) // 2]
    clamped = min(max(median, CALIBRATION_BOUNDS[0]), CALIBRATION_BOUNDS[1])
    return stat(
        round(clamped, 2), len(ratios), "x", "Your pace vs the median",
        caveat=(f"Median across {len(ratios)} finished game(s)"
                + (" — clamped to keep one outlier from dominating."
                   if abs(clamped - median) > 0.01 else ".")),
    )


def _fallback_velocity(lib: Library, in_flight: int) -> Optional[float]:
    """Overall pace split across the games actually in flight."""
    overall = ewma_velocity(weekly_hours(lib.sessions))
    if not overall:
        return None
    return round(overall / max(in_flight, 1), 2)


def project(lib: Library, games: List[Game], calibration_factor: Optional[float]
            ) -> List[dict]:
    """Remaining hours and a finish date for each game, where possible."""
    factor = calibration_factor or 1.0
    fallback = _fallback_velocity(lib, len(games))
    today = date.today()
    rows: List[dict] = []

    for game in games:
        ref, basis = reference_hours(game)
        velocity = game_velocity(lib, game.key, fallback)

        # Progress and remaining have to share one denominator, or the card
        # says "97% done" directly above "28.9 hours left" and neither number
        # can be trusted. The reference median is that denominator; the
        # personal correction rides in the band below, where it belongs.
        remaining = (round(max(0.0, ref - game.hours_played), 1)
                     if ref else None)

        eta_weeks = eta_date = None
        if remaining is not None and velocity and velocity > 0:
            eta_weeks = round(remaining / velocity, 1)
            # Two years out is not a forecast, it's a rounding error with a
            # date attached. Better to say "not at this pace".
            if eta_weeks <= 104:
                eta_date = (today + timedelta(weeks=eta_weeks)).isoformat()

        # A spread, not a point estimate. The low end is the community median;
        # the high end is that median scaled by how much longer you personally
        # tend to take, which is the pessimistic-but-earned case.
        band = None
        if ref:
            stretched = max(ref * factor,
                            game.hltb_completionist or game.hltb_extra or 0)
            band = {
                "low_remaining": remaining,
                "high_remaining": round(max(0.0, stretched - game.hours_played), 1),
            }

        rows.append({
            "key": game.key,
            "title": game.title,
            "hours_played": game.hours_played,
            "progress": game.progress,
            "progress_basis": game.progress_basis,
            "reference_hours": ref,
            "reference_basis": basis,
            "expected_hours": round(ref * factor, 1) if ref else None,
            "remaining_hours": remaining,
            "velocity_h_per_week": velocity,
            "eta_weeks": eta_weeks,
            "eta_date": eta_date,
            "band": band,
            # Already past the reference time: there is no "finish" left to
            # recommend, however long you keep playing it.
            "past_reference": bool(ref and game.hours_played >= ref),
            "last_played": game.last_played,
            "achievements": (
                {"unlocked": game.achievements_unlocked,
                 "total": game.achievements_total,
                 "fraction": round(game.achievement_fraction, 3)}
                if game.achievement_fraction is not None else None
            ),
            "backloggd_url": game.backloggd_url(),
            "steam_url": game.steam_url(),
            "endless": game.outcome == ENDLESS,
        })

    # Nearest to done first. That ordering is the intervention, not a
    # convenience: effort rises as a goal gets closer, so the game with the
    # least left is the one most likely to actually get finished.
    #
    # Games with no finish line sort last regardless. They report zero hours
    # remaining — not because they are nearly done but because there is
    # nothing left to do — and letting that float to the top would head a list
    # ordered by closeness-to-done with a game that can never be done.
    def sort_key(r):
        unfinishable = bool(r["endless"] or r["past_reference"])
        remaining = r["remaining_hours"]
        return (unfinishable, remaining if remaining is not None else 1e9)

    return sorted(rows, key=sort_key)


def summary(lib: Library, in_flight_keys: List[str]) -> dict:
    cal = calibration(lib)
    games = [lib.games[k] for k in in_flight_keys if k in lib.games]
    rows = project(lib, games, cal.value)
    priced = [r for r in rows if r["remaining_hours"] is not None and not r["endless"]]
    return {
        "calibration": cal.to_dict(),
        "games": rows,
        "total_remaining_hours": round(sum(r["remaining_hours"] for r in priced), 1)
                                  if priced else None,
        "unpriced": [r["title"] for r in rows if r["remaining_hours"] is None],
    }
