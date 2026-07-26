"""Did you finish it, drop it, or is it still open?

Backloggd can't tell us: its library filter only distinguishes played from
playing, and the richer per-log statuses aren't addressable. The account this
was built against has *zero* recorded finish events, which is not unusual —
almost nobody marks completion reliably. So finishing has to be inferred.

The inference is: a game is finished when the hours in it reach a meaningful
fraction of what it takes to finish. That fraction comes from the outside view
(HowLongToBeat's median, the community median) or from achievements, in that
order of preference.

The important honesty here is `ENDLESS`. Rocket League, Bloons TD 6 and
Fortnite have no credits roll, and quietly counting them as "dropped at 4%
progress" would trash every completion statistic on the page. They're
identified and excluded from completion maths entirely.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Dict, List, Optional

from ..model import (
    BACKLOG, DROPPED, FINISHED, IN_PROGRESS, PLAYING, UNPLAYED, WISHLIST,
    Game, Library,
)

#: Progress at which we call it finished. Deliberately below 1.0: HLTB medians
#: include a lot of dawdling, and people routinely see credits under the median.
FINISH_THRESHOLD = 0.80

#: Achievement completion that counts as finished when there's no HLTB time.
ACHIEVEMENT_FINISH = 0.60

#: Untouched for longer than this and a game is no longer "in progress",
#: whatever shelf it sits on.
ACTIVE_DAYS = 45

#: A game with no completion time and more hours than this is a treadmill, not
#: a story — multiplayer, roguelike, sandbox, live service.
ENDLESS_HOURS = 120.0

#: Community medians above this are a sign of a live-service game rather than
#: a long one; Backloggd's average includes everyone's grind.
ENDLESS_COMMUNITY_HOURS = 250.0

#: The sharpest available signal for "this game has no end".
#:
#: When HowLongToBeat's completionist time dwarfs its main-story time, the
#: game is a treadmill rather than a long story — the "main story" is a
#: tutorial or an arcade ladder and the real game is unbounded. Measured
#: against a real library the separation is unambiguous: Rocket League 23x,
#: Destiny 2 and Bloons TD 6 16x, Risk of Rain 2 13x, Overwatch 6.4x,
#: Street Fighter 6 4.2x — against Forza Horizon 6 at 2.7x, Portal 2 at 2.6x
#: and Outer Wilds at 1.7x, all of which genuinely end.
ENDLESS_COMPLETIONIST_RATIO = 4.0

#: Same idea from the other direction: the community sinks far more time into
#: this than its story length implies.
ENDLESS_COMMUNITY_RATIO = 3.0

#: Fallback for games HowLongToBeat has no completionist time for: you have
#: played this many times the whole main story. Set above the ratio gate so a
#: game with completionist data is always judged by the sharper signal.
ENDLESS_UNBOUNDED_MULTIPLE = 4.0

ENDLESS = "endless"


def _today() -> date:
    return date.today()


def _days_since(iso: Optional[str]) -> Optional[int]:
    if not iso:
        return None
    try:
        when = datetime.strptime(iso, "%Y-%m-%d").date()
    except ValueError:
        return None
    return (_today() - when).days


def reference_hours(game: Game) -> tuple[Optional[float], str]:
    """The best available estimate of how long this game takes, and its source."""
    if game.hltb_main:
        return game.hltb_main, "hltb"
    if game.community_hours and game.community_hours < ENDLESS_COMMUNITY_HOURS:
        return game.community_hours, "community"
    return None, ""


def is_endless(game: Game) -> bool:
    """True for games that cannot meaningfully be finished.

    Getting this wrong is expensive in both directions. Treat Rocket League as
    finishable and it reports as "abandoned at 4%", dragging down a completion
    rate it was never part of; treat a long RPG as endless and it disappears
    from the one list that should be nagging you about it.
    """
    if game.hltb_main and game.hltb_completionist:
        if game.hltb_completionist / game.hltb_main >= ENDLESS_COMPLETIONIST_RATIO:
            return True
    if game.hltb_main and game.community_hours:
        if game.community_hours / game.hltb_main >= ENDLESS_COMMUNITY_RATIO:
            return True
    if game.community_hours and game.community_hours >= ENDLESS_COMMUNITY_HOURS:
        return True
    if game.hltb_main:
        # No completionist figure to compare against, but you've played several
        # times the entire main story. Whatever that number describes, it isn't
        # how you use this game — a fighting game's "story" is an arcade ladder.
        # Excluding it beats asserting either "finished" or "abandoned".
        if (game.hltb_completionist is None
                and game.hours_played >= ENDLESS_UNBOUNDED_MULTIPLE * game.hltb_main):
            return True
        return False
    # No reference time anywhere, but hundreds of hours in it: whatever this
    # is, "percent complete" is not a question it answers.
    return game.hours_played >= ENDLESS_HOURS


def progress_for(game: Game) -> tuple[Optional[float], str]:
    """Share of the game completed, 0..1+, and what that's based on.

    Prefers time against the outside view, because it's comparable across
    games. Achievements are the fallback: they're objective but wildly
    inconsistent in what they demand — some fire in the tutorial, some need
    three playthroughs — so they're a second opinion, not a first.
    """
    hours, basis = reference_hours(game)
    if hours and hours > 0:
        return round(game.hours_played / hours, 3), basis
    frac = game.achievement_fraction
    if frac is not None:
        return round(frac, 3), "achievements"
    return None, ""


def classify(game: Game) -> str:
    """One of FINISHED / DROPPED / IN_PROGRESS / UNPLAYED / ENDLESS."""
    if game.minutes_played <= 0:
        return UNPLAYED
    if is_endless(game):
        return ENDLESS

    progress, basis = progress_for(game)
    idle = _days_since(game.last_played)

    # Your own shelf beats our inference. If you say you're playing it and you
    # played it recently, it's in progress however many hours are in it —
    # otherwise a fighting game with 60 hours against a 17-hour "main story"
    # gets declared finished while you're still playing it every week.
    if game.status == PLAYING and (idle is None or idle <= ACTIVE_DAYS):
        return IN_PROGRESS

    if progress is not None:
        finished = (progress >= FINISH_THRESHOLD if basis != "achievements"
                    else progress >= ACHIEVEMENT_FINISH)
        if finished:
            return FINISHED

    if idle is not None and idle <= ACTIVE_DAYS:
        return IN_PROGRESS
    return DROPPED


def annotate(lib: Library) -> Dict[str, int]:
    """Stamp every game with its outcome and progress. Returns a tally."""
    tally: Dict[str, int] = {}
    for game in lib.games.values():
        progress, basis = progress_for(game)
        game.progress, game.progress_basis = progress, basis
        game.outcome = classify(game)
        tally[game.outcome] = tally.get(game.outcome, 0) + 1
    return tally


# --------------------------------------------------------------------------
# aggregate views over outcomes
# --------------------------------------------------------------------------
def finishable(lib: Library) -> List[Game]:
    """Games where "did you finish it" is a meaningful question."""
    return [g for g in lib.games.values()
            if g.outcome in {FINISHED, DROPPED, IN_PROGRESS} and not g.is_trial]


def completion_rate(lib: Library) -> tuple[Optional[float], int]:
    """Share of started, finishable, *settled* games that reached the end.

    In-progress games are excluded from the denominator on purpose — counting
    a game you started yesterday as "not finished" would drag the number down
    for no reason and punish you for playing.
    """
    settled = [g for g in finishable(lib) if g.outcome in {FINISHED, DROPPED}]
    if not settled:
        return None, 0
    wins = sum(1 for g in settled if g.outcome == FINISHED)
    return wins / len(settled), len(settled)


def drop_profile(lib: Library) -> dict:
    """Where in a game you tend to give up, and how much time you sink first.

    This is the most actionable number the whole tool produces: it converts
    "I have loads of unfinished games" into "I bail at 31% after 9 hours",
    which is a specific, checkable habit rather than a vague failing.
    """
    dropped = [g for g in finishable(lib)
               if g.outcome == DROPPED and g.progress is not None]
    if not dropped:
        return {"n": 0}
    progresses = sorted(g.progress for g in dropped)
    hours = sorted(g.hours_played for g in dropped)
    mid = len(progresses) // 2
    return {
        "n": len(dropped),
        "median_progress": round(progresses[mid], 3),
        "median_hours": round(hours[len(hours) // 2], 1),
        "total_hours": round(sum(hours), 1),
        # Games abandoned within sight of the end: the cheapest wins available.
        "near_misses": sorted(
            ({"key": g.key, "title": g.title, "progress": g.progress,
              "hours": g.hours_played, "last_played": g.last_played,
              "remaining_hours": round(max(0.0, (reference_hours(g)[0] or 0)
                                           - g.hours_played), 1)}
             for g in dropped if 0.5 <= (g.progress or 0) < FINISH_THRESHOLD),
            key=lambda d: -d["progress"],
        )[:12],
    }


def backlog_size(lib: Library) -> dict:
    """The shape of what's queued, in games and in hours."""
    queued = [g for g in lib.games.values()
              if g.status in {BACKLOG, WISHLIST} or g.outcome == UNPLAYED]
    owned_unplayed = [g for g in queued if g.status != WISHLIST]
    hours = sum((reference_hours(g)[0] or 0) for g in owned_unplayed)
    return {
        "games": len(owned_unplayed),
        "wishlist": sum(1 for g in queued if g.status == WISHLIST),
        "hours": round(hours, 1),
        "priced": sum(1 for g in owned_unplayed if reference_hours(g)[0]),
    }


def ended_by_year(lib: Library) -> Dict[str, Dict[str, int]]:
    """Finishes and drops per calendar year, keyed off when play stopped.

    Steam records a last-played timestamp for every app you've ever launched,
    which is what makes a decade of history available at all — the journal
    only goes back as far as you've been keeping one.
    """
    out: Dict[str, Dict[str, int]] = {}
    for game in finishable(lib):
        if game.outcome not in {FINISHED, DROPPED} or not game.last_played:
            continue
        year = game.last_played[:4]
        bucket = out.setdefault(year, {"finished": 0, "dropped": 0})
        bucket[game.outcome] += 1
    return dict(sorted(out.items()))


def stalled(lib: Library, stall_days: int) -> List[dict]:
    """Open games you've stopped touching, worst first.

    Every one of these is occupying a slot in your work-in-progress count
    without moving, which is precisely what makes everything else slower.
    """
    rows = []
    for game in lib.games.values():
        if game.outcome not in {IN_PROGRESS, DROPPED}:
            continue
        if game.status not in {PLAYING} and game.outcome != IN_PROGRESS:
            continue
        idle = _days_since(game.last_played)
        if idle is None or idle < stall_days:
            continue
        ref = reference_hours(game)[0]
        rows.append({
            "key": game.key, "title": game.title,
            "days_idle": idle, "hours": game.hours_played,
            "progress": game.progress,
            "remaining_hours": round(max(0.0, (ref or 0) - game.hours_played), 1)
                               if ref else None,
            "last_played": game.last_played,
            "status": game.status,
        })
    return sorted(rows, key=lambda r: -r["days_idle"])
