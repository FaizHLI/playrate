"""The part that tells you what to do, and refuses to tell you four things.

Three findings shape this module:

  * Effort rises as a goal gets closer (the goal-gradient effect), so the game
    worth recommending is the one nearest the end — not the newest, not the
    best-rated, not the one you feel guiltiest about.
  * Intentions phrased as "if <situation>, then I will <action>" are met far
    more often than intentions phrased as goals, because they hand control of
    starting to a cue instead of to willpower. So the output is a specific
    plan pinned to a day you demonstrably already play, not "play more".
  * Motivation to start something jumps at temporal landmarks — a Monday, the
    first of a month — which makes the landmark a better start date than
    "now" when one is close.

And the refusal: exactly one game is recommended at a time. The evidence on
whether long option lists reduce follow-through is genuinely mixed — the
famous jam study did not survive meta-analysis — so this isn't claimed as a
proven effect. It's a design stance. A dashboard that recommends four games
recommends nothing.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from ..model import Library
from .outcome import FINISH_THRESHOLD, drop_profile, stalled
from .playrate import DAY_NAMES, best_day

#: Weights for the finish-next score. Closeness dominates by design.
W_CLOSENESS = 0.45
W_QUICKNESS = 0.25
W_RECENCY = 0.20
W_ENJOYMENT = 0.10


def _days_since(iso: Optional[str]) -> Optional[int]:
    if not iso:
        return None
    try:
        return (date.today() - datetime.strptime(iso, "%Y-%m-%d").date()).days
    except ValueError:
        return None


def _normalise(value: Optional[float], lo: float, hi: float) -> float:
    if value is None:
        return 0.0
    if hi <= lo:
        return 0.0
    return max(0.0, min(1.0, (value - lo) / (hi - lo)))


def score_games(rows: List[dict], lib: Library) -> List[dict]:
    """Rank in-flight games by how likely finishing them is to actually happen."""
    if not rows:
        return []

    # A game with nothing left to play cannot be "finished next", however
    # appealing a zero-hours-remaining figure looks to a ranking function.
    # Endless games and games already past their reference time are shown
    # elsewhere, as something to close out rather than to complete.
    playable = [r for r in rows
                if not r.get("endless") and not r.get("past_reference")
                and (r.get("remaining_hours") is None
                     or r["remaining_hours"] > 0.25)]
    if not playable:
        return []

    remainings = [r["remaining_hours"] for r in playable
                  if r["remaining_hours"] is not None]
    worst_remaining = max(remainings) if remainings else 1.0

    scored = []
    for r in playable:
        game = lib.games.get(r["key"])

        closeness = _normalise(r.get("progress"), 0.0, FINISH_THRESHOLD)
        quickness = (1.0 - _normalise(r["remaining_hours"], 0.0, worst_remaining)
                     if r["remaining_hours"] is not None else 0.3)
        idle = _days_since(r.get("last_played"))
        recency = 1.0 - _normalise(idle, 0.0, 60.0) if idle is not None else 0.3
        enjoyment = _normalise(game.rating if game else None, 2.0, 5.0) if (
            game and game.rating) else 0.5

        total = (W_CLOSENESS * closeness + W_QUICKNESS * quickness
                 + W_RECENCY * recency + W_ENJOYMENT * enjoyment)

        scored.append({
            **r,
            "score": round(total, 4),
            "factors": {
                "closeness": round(closeness, 2),
                "quickness": round(quickness, 2),
                "recency": round(recency, 2),
                "enjoyment": round(enjoyment, 2),
            },
            "rating": game.rating if game else None,
        })
    return sorted(scored, key=lambda r: -r["score"])


def next_landmark(today: Optional[date] = None) -> dict:
    """The nearest fresh-start date worth aiming at, within a fortnight."""
    today = today or date.today()
    options = []

    days_to_monday = (7 - today.weekday()) % 7 or 7
    options.append({"date": today + timedelta(days=days_to_monday),
                    "label": "next Monday"})

    if today.month == 12:
        first_next = date(today.year + 1, 1, 1)
    else:
        first_next = date(today.year, today.month + 1, 1)
    options.append({"date": first_next,
                    "label": f"the 1st of {first_next.strftime('%B')}"})

    soonest = min(options, key=lambda o: o["date"])
    return {
        "date": soonest["date"].isoformat(),
        "label": soonest["label"],
        "days_away": (soonest["date"] - today).days,
    }


def implementation_intention(lib: Library, target: Optional[dict],
                             median_session_hours: Optional[float]) -> Optional[dict]:
    """Build one concrete if–then plan around a day you already play."""
    if not target:
        return None

    day = best_day(lib)
    day_name = day["day"] if day else "Saturday"
    inferred = bool(day)

    minutes = int(round((median_session_hours or 1.0) * 60))
    minutes = max(30, min(minutes, 180))
    block = (f"{minutes} minutes" if minutes < 60
             else f"{round(minutes / 60, 1):g} hours".replace(".0", ""))

    remaining = target.get("remaining_hours")
    sessions_needed = None
    if remaining and minutes:
        sessions_needed = max(1, int(round(remaining / (minutes / 60))))

    return {
        "day": day_name,
        "day_inferred": inferred,
        "block": block,
        "minutes": minutes,
        "game": target["title"],
        "text": (f"If it's {day_name} evening, then I will play "
                 f"{target['title']} for {block}."),
        "sessions_to_finish": sessions_needed,
        "rationale": (
            f"{day_name} is when you actually play most"
            if inferred else
            "Not enough history to spot your usual day — pick one that suits you"
        ),
    }


def build(lib: Library, forecast_rows: List[dict], wip_panel: dict,
          play_summary: dict, stall_days: int) -> dict:
    """Assemble the coaching block: one recommendation plus the supporting case."""
    ranked = score_games(forecast_rows, lib)
    target = ranked[0] if ranked else None
    runners_up = ranked[1:4]

    median_session = (play_summary.get("median_session") or {}).get("value")
    plan = implementation_intention(lib, target, median_session)
    landmark = next_landmark()
    drops = drop_profile(lib)
    stale = stalled(lib, stall_days)

    # Nudges are ordered by how much they'd change, not by how bad they sound.
    nudges: List[dict] = []

    if wip_panel.get("over_limit") and wip_panel.get("months_saved_per_game"):
        nudges.append({
            "kind": "wip",
            "severity": "high",
            "title": (f"You have {wip_panel['wip']} games on the go, "
                      f"against a target of {wip_panel['wip_target']}"),
            "body": (
                f"At your finish rate that's about "
                f"{wip_panel['cycle_time_months']} months per game. Dropping to "
                f"{wip_panel['wip_target']} would bring it to "
                f"{wip_panel['target_cycle_time_months']} — roughly "
                f"{wip_panel['months_saved_per_game']} months sooner per game, "
                "without playing any more than you already do."
            ),
        })

    overtime = [r for r in forecast_rows
                if r.get("past_reference") or r.get("endless")]
    if overtime:
        nudges.append({
            "kind": "overtime",
            "severity": "medium",
            "title": (f"{len(overtime)} game{'s' if len(overtime) > 1 else ''} on "
                      "your Playing shelf can't be finished"),
            "body": (
                "You're either past the point most players stop, or it's a game "
                "with no ending at all. Nothing wrong with playing it — but "
                "while it sits on Playing it counts against the number above, "
                "and that number is what sets how long everything else takes. "
                "Move it off Playing and your other games get quicker."
            ),
            "games": [{
                "title": r["title"], "hours": r["hours_played"],
                "progress": r.get("progress"),
                "days_idle": _days_since(r.get("last_played")) or 0,
            } for r in overtime[:5]],
        })

    if stale:
        worst = stale[0]
        nudges.append({
            "kind": "stalled",
            "severity": "medium",
            "title": f"{worst['title']} has sat untouched for {worst['days_idle']} days",
            "body": (
                "Either put it back in rotation or shelve it deliberately. "
                "Leaving it open costs you nothing in hours and everything in "
                "the arithmetic above."
            ),
            "games": stale[:5],
        })

    if drops.get("n", 0) >= 3:
        pct = int(round((drops["median_progress"] or 0) * 100))
        nudges.append({
            "kind": "drop_pattern",
            "severity": "info",
            "title": f"You typically stop at {pct}% of a game",
            "body": (
                f"Across {drops['n']} abandoned games the median was {pct}% done "
                f"after {drops['median_hours']}h. "
                + (f"{len(drops['near_misses'])} of them were past halfway — "
                   "those are the cheapest finishes available to you."
                   if drops.get("near_misses") else "")
            ),
            "near_misses": drops.get("near_misses", [])[:5],
        })

    discovery = (play_summary.get("discovery_ratio") or {})
    if discovery.get("value") is not None and discovery["value"] > 0.5:
        nudges.append({
            "kind": "discovery",
            "severity": "medium",
            "title": (f"{int(round(discovery['value'] * 100))}% of your recent "
                      "hours went into games you'd never played"),
            "body": (
                "Starting things is most of the fun, and it's also the reason "
                "the queue grows faster than it drains. Nothing to fix unless "
                "finishing is what you want."
            ),
        })

    return {
        "recommendation": target,
        "runners_up": runners_up,
        "plan": plan,
        "landmark": landmark,
        "nudges": nudges,
        "drop_profile": drops,
        "stalled": stale,
    }
