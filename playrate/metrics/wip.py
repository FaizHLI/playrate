"""Work in progress, and what holding too much of it costs you.

Little's Law says that for any stable queue, the average time an item spends
inside it equals the number of items in progress divided by the rate at which
they leave:

    cycle time = WIP / throughput

It's an identity, not a theory — it falls out of the arithmetic, given a system
that isn't growing without bound. Applied to a game backlog it says something
uncomfortable and useful: if you finish roughly six games a year and you keep
six on the go at once, then on average a game you start takes a *year* to
finish, no matter how fast you play. Halving the number in flight halves the
time to finish each one, without playing a single extra hour.

Two caveats the UI repeats rather than buries:
  * the law describes a system at steady state. A backlog that's still growing
    violates that, so the number is a good comparison and a rough forecast, not
    a promise.
  * throughput here is inferred from when play *stopped* on games that reached
    the end (see outcome.py), because almost nobody records finish dates.
"""
from __future__ import annotations

from datetime import date
from typing import Dict, List, Optional

from ..model import FINISHED, IN_PROGRESS, PLAYING, Library
from .confidence import HIGH, LOW, MEDIUM, NONE, Stat, stat
from .outcome import ended_by_year, finishable

#: Years of history used to estimate the current finish rate. Long enough to
#: smooth out a quiet patch, short enough to reflect who you are now.
THROUGHPUT_WINDOW_YEARS = 3


def current_wip(lib: Library) -> List[dict]:
    """Games genuinely in flight: on the Playing shelf, or recently played."""
    rows = []
    for game in lib.games.values():
        if game.is_trial:
            continue
        if game.status == PLAYING or game.outcome == IN_PROGRESS:
            rows.append({
                "key": game.key, "title": game.title,
                "hours": game.hours_played, "progress": game.progress,
                "last_played": game.last_played, "status": game.status,
                "outcome": game.outcome,
            })
    return sorted(rows, key=lambda r: (r["last_played"] or ""), reverse=True)


def throughput_per_year(lib: Library) -> Stat:
    """Games finished per year, from the trailing window."""
    by_year = ended_by_year(lib)
    if not by_year:
        return stat(None, 0, "/year", "Finish rate")

    this_year = date.today().year
    window = range(this_year - THROUGHPUT_WINDOW_YEARS + 1, this_year + 1)
    finished = sum(by_year.get(str(y), {}).get("finished", 0) for y in window)

    # The current year is only partly elapsed; counting it as a whole year
    # would understate the rate every January and overstate it every December.
    elapsed = (date.today() - date(this_year, 1, 1)).days / 365.25
    years = (THROUGHPUT_WINDOW_YEARS - 1) + max(elapsed, 0.08)

    if finished == 0:
        # Nothing in the window: fall back to the lifetime rate so the panel
        # still says something, and label it as the weaker number it is.
        lifetime = sum(v.get("finished", 0) for v in by_year.values())
        span = max(1, len(by_year))
        return stat(
            round(lifetime / span, 2) if lifetime else None, lifetime, "/year",
            "Finish rate",
            caveat=(f"No finishes detected in the last {THROUGHPUT_WINDOW_YEARS} "
                    f"years; using the lifetime average over {span} year(s)."),
            confidence=LOW if lifetime else NONE,
        )

    return stat(
        round(finished / years, 2), finished, "/year", "Finish rate",
        caveat=(f"{finished} game(s) finished in the last "
                f"{round(years, 1)} years, dated by when play stopped."),
    )


def analysis(lib: Library, wip_target: int) -> dict:
    """The full Little's Law panel, including the counterfactual."""
    in_flight = current_wip(lib)
    wip = len(in_flight)
    rate = throughput_per_year(lib)

    per_month = (rate.value or 0) / 12.0 if rate.value else 0.0
    cycle_months: Optional[float] = None
    target_months: Optional[float] = None
    if per_month > 0:
        cycle_months = round(wip / per_month, 1)
        target_months = round(max(wip_target, 1) / per_month, 1)

    # How many games would have to leave the queue to hit the target.
    shed = max(0, wip - wip_target)
    saving = None
    if cycle_months and target_months:
        saving = round(cycle_months - target_months, 1)

    return {
        "wip": wip,
        "wip_target": wip_target,
        "in_flight": in_flight,
        "throughput": rate.to_dict(),
        "cycle_time_months": cycle_months,
        "target_cycle_time_months": target_months,
        "months_saved_per_game": saving,
        "games_to_shed": shed,
        "over_limit": wip > wip_target,
        "law": "cycle time = work in progress ÷ throughput",
        "caveat": (
            "Little's Law assumes a queue at steady state. Your backlog is "
            "still growing, so treat this as a comparison between choices "
            "rather than a promise about dates."
        ),
    }


def counterfactual_curve(lib: Library, max_wip: int = 8) -> List[dict]:
    """Average months-to-finish at each possible WIP level, for the chart."""
    rate = throughput_per_year(lib)
    per_month = (rate.value or 0) / 12.0 if rate.value else 0.0
    if per_month <= 0:
        return []
    return [{"wip": n, "months": round(n / per_month, 1)}
            for n in range(1, max_wip + 1)]
