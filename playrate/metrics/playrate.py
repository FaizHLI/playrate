"""How fast you actually play, measured rather than assumed.

Everything here comes from dated sessions, which means it only reaches as far
back as your journal does. That's a real limitation and the reason each figure
carries an `n`: five weeks of entries can tell you your current pace, but it
cannot tell you anything about last year.

Note what is deliberately *absent*: there is no time-of-day analysis. Neither
Backloggd's journal nor Steam records what time you played, only the date, so
an hour-of-day heatmap would be invented. Day-of-week is real and is included.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from ..model import Library, PlaySession
from .confidence import Stat, stat

#: Weight halves every this many weeks, so a change of pace shows up quickly
#: without a single quiet week erasing the trend.
EWMA_HALF_LIFE_WEEKS = 3.0

DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday",
             "Friday", "Saturday", "Sunday"]


def _parse(iso: str) -> Optional[date]:
    try:
        return datetime.strptime(iso, "%Y-%m-%d").date()
    except (ValueError, TypeError):
        return None


def _week_start(d: date) -> date:
    return d - timedelta(days=d.weekday())


def weekly_hours(sessions: List[PlaySession]) -> Dict[str, float]:
    """Hours per ISO week, keyed by the Monday of that week."""
    buckets: Dict[str, float] = defaultdict(float)
    for s in sessions:
        d = _parse(s.date)
        if d:
            buckets[_week_start(d).isoformat()] += s.minutes / 60.0
    return {k: round(v, 2) for k, v in sorted(buckets.items())}


def _fill_gaps(series: Dict[str, float]) -> Dict[str, float]:
    """Insert zero-hour weeks between the first and last observed week.

    Without this, a fortnight off simply vanishes and the average pace reads
    far higher than it was — the weeks you didn't play are exactly the ones
    that make a forecast honest.
    """
    if not series:
        return {}
    weeks = sorted(_parse(k) for k in series)
    cursor, last = weeks[0], weeks[-1]
    out: Dict[str, float] = {}
    while cursor <= last:
        key = cursor.isoformat()
        out[key] = series.get(key, 0.0)
        cursor += timedelta(days=7)
    return out


def ewma_velocity(series: Dict[str, float]) -> Optional[float]:
    """Exponentially weighted hours per week, most recent week weighted most."""
    filled = _fill_gaps(series)
    if not filled:
        return None
    decay = 0.5 ** (1.0 / EWMA_HALF_LIFE_WEEKS)
    weighted = total = 0.0
    # Walk newest-first so the most recent week gets weight 1.
    for i, key in enumerate(sorted(filled, reverse=True)):
        w = decay ** i
        weighted += filled[key] * w
        total += w
    return round(weighted / total, 2) if total else None


def overall(lib: Library) -> Dict[str, Stat]:
    """Headline play-rate figures across every logged session."""
    sessions = lib.sessions
    series = weekly_hours(sessions)
    filled = _fill_gaps(series)
    n_weeks = len(filled)

    velocity = ewma_velocity(series)
    total_hours = round(sum(s.minutes for s in sessions) / 60.0, 1)

    lengths = sorted(s.minutes for s in sessions if s.minutes > 0)
    median_session = lengths[len(lengths) // 2] if lengths else None

    active_days = len({s.date for s in sessions})
    span_days = 0
    if sessions:
        days = sorted(filter(None, (_parse(s.date) for s in sessions)))
        if days:
            span_days = (days[-1] - days[0]).days + 1

    return {
        "velocity": stat(
            velocity, n_weeks, "h/week", "Current pace",
            caveat=("Weighted toward recent weeks; based on "
                    f"{n_weeks} week(s) of journal entries."),
        ),
        "total_logged_hours": stat(total_hours, len(sessions), "h", "Hours logged"),
        "median_session": stat(
            median_session / 60.0 if median_session else None,
            len(lengths), "h", "Typical session",
        ),
        "sessions_per_week": stat(
            round(len(sessions) / n_weeks, 2) if n_weeks else None,
            n_weeks, "/week", "Sessions per week",
        ),
        "play_day_rate": stat(
            round(active_days / span_days, 3) if span_days else None,
            span_days, "", "Share of days played",
            caveat=f"{active_days} day(s) played out of {span_days} elapsed.",
        ),
    }


def by_day_of_week(lib: Library) -> List[dict]:
    """Hours and session counts per weekday.

    Feeds the if–then plan: an intention pinned to the day you already play is
    an intention you might keep, which is the whole point of specifying one.
    """
    hours = [0.0] * 7
    counts = [0] * 7
    for s in lib.sessions:
        d = _parse(s.date)
        if d:
            hours[d.weekday()] += s.minutes / 60.0
            counts[d.weekday()] += 1
    return [
        {"day": DAY_NAMES[i], "index": i,
         "hours": round(hours[i], 2), "sessions": counts[i]}
        for i in range(7)
    ]


def best_day(lib: Library) -> Optional[dict]:
    rows = [r for r in by_day_of_week(lib) if r["sessions"] > 0]
    if not rows:
        return None
    return max(rows, key=lambda r: (r["hours"], r["sessions"]))


def game_velocity(lib: Library, key: str, fallback: Optional[float] = None
                  ) -> Optional[float]:
    """Hours per week going into one specific game.

    With a short history most games have one or two sessions, which is not
    enough to weight. When that's the case we fall back to the overall pace
    divided across however many games are genuinely in flight — the assumption
    being that attention gets split, which is exactly the behaviour the WIP
    analysis is about.
    """
    rows = [s for s in lib.sessions if s.key == key]
    if len(rows) >= 3:
        v = ewma_velocity(weekly_hours(rows))
        if v:
            return v
    return fallback


def recent_hours(lib: Library, days: int = 30) -> float:
    cutoff = date.today() - timedelta(days=days)
    return round(sum(s.minutes for s in lib.sessions
                     if (_parse(s.date) or date.min) >= cutoff) / 60.0, 1)


def discovery_ratio(lib: Library, days: int = 60) -> Stat:
    """Share of recent hours spent on games you'd never played before.

    A high number is the signature of a growing backlog: time going into
    starting things rather than into closing them. It isn't a vice — trying
    games is most of the fun — but it's the dial that trades breadth against
    ever finishing anything.
    """
    cutoff = date.today() - timedelta(days=days)
    recent = [s for s in lib.sessions if (_parse(s.date) or date.min) >= cutoff]
    if not recent:
        return stat(None, 0, "", "New-game share")

    # A game counts as new only if nearly all the time in it was spent inside
    # the window. Deciding this from journal entries alone would call every
    # game new the moment the journal is younger than the window — which is
    # exactly the situation a new install is in — so lifetime playtime, which
    # Steam knows going back years, is the arbiter.
    per_game: Dict[str, int] = defaultdict(int)
    for s in recent:
        per_game[s.key] += s.minutes

    new_minutes = 0
    for key, minutes in per_game.items():
        game = lib.games.get(key)
        lifetime = game.minutes_played if game else 0
        if lifetime <= 0 or minutes >= 0.8 * lifetime:
            new_minutes += minutes

    total = sum(per_game.values())
    if not total:
        return stat(None, 0, "", "New-game share")
    return stat(
        round(new_minutes / total, 3), len(recent), "", "New-game share",
        caveat=(f"Of {round(total/60,1)}h played in the last {days} days, "
                f"{round(new_minutes/60,1)}h went into games you hadn't "
                "played before."),
    )


def summary(lib: Library) -> dict:
    core = overall(lib)
    return {
        **{k: v.to_dict() for k, v in core.items()},
        "discovery_ratio": discovery_ratio(lib).to_dict(),
        "weekly_series": [{"week": k, "hours": v}
                          for k, v in _fill_gaps(weekly_hours(lib.sessions)).items()],
        "by_day": by_day_of_week(lib),
        "best_day": best_day(lib),
        "recent_30d_hours": recent_hours(lib, 30),
    }
