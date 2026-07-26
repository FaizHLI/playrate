"""The maths behind the claims on the dashboard."""
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playrate.metrics import outcome, playrate as pr, wip
from playrate.metrics.confidence import level_for
from playrate.model import (
    DROPPED, FINISHED, IN_PROGRESS, PLAYED, PLAYING, UNPLAYED,
    Game, Library, PlaySession,
)


def days_ago(n: int) -> str:
    return (date.today() - timedelta(days=n)).isoformat()


def make_game(**kw) -> Game:
    base = dict(key=kw.pop("key", "g"), title=kw.pop("title", "Game"))
    return Game(**base, **kw)


# --------------------------------------------------------------- confidence
def test_confidence_levels_track_observation_count():
    assert level_for(50) == "high"
    assert level_for(12) == "medium"
    assert level_for(4) == "low"
    assert level_for(1) == "none"


# ------------------------------------------------------------------ outcome
def test_a_game_past_the_threshold_counts_as_finished():
    g = make_game(minutes_played=25 * 60, hltb_main=27.0, status=PLAYED)
    assert outcome.classify(g) == FINISHED  # 25/27 = 0.93


def test_a_barely_touched_stale_game_counts_as_dropped():
    g = make_game(minutes_played=2 * 60, hltb_main=40.0,
                  status=PLAYED, last_played=days_ago(400))
    assert outcome.classify(g) == DROPPED


def test_a_recently_played_game_stays_in_progress():
    g = make_game(minutes_played=5 * 60, hltb_main=40.0,
                  status=PLAYING, last_played=days_ago(3))
    assert outcome.classify(g) == IN_PROGRESS


def test_never_launched_games_are_unplayed():
    assert outcome.classify(make_game(minutes_played=0)) == UNPLAYED


def test_endless_games_are_excluded_rather_than_called_dropped():
    """Rocket League has no credits roll.

    Counting it as "abandoned at 4%" would drag the completion rate down for a
    game that was never going to end, which is the fastest way to make every
    completion figure on the page meaningless.
    """
    g = make_game(title="Rocket League", minutes_played=140 * 60,
                  hltb_main=None, last_played=days_ago(200))
    assert outcome.classify(g) == outcome.ENDLESS

    live = make_game(title="Fortnite", minutes_played=10 * 60,
                     community_hours=1523.0, last_played=days_ago(200))
    assert outcome.classify(live) == outcome.ENDLESS


def test_endless_detection_uses_the_completionist_to_main_ratio():
    """Real values from a real library — the separation is unambiguous.

    A game whose 100% time dwarfs its main-story time is a treadmill: the
    "story" is a tutorial or an arcade ladder and the real game never ends.
    """
    endless = [
        ("Rocket League", 4.68, 105.61),
        ("Destiny 2", 12.24, 199.79),
        ("Bloons TD 6", 36.42, 592.97),
        ("Overwatch", 92.59, 589.70),
        ("Street Fighter 6", 17.33, 73.24),
    ]
    for title, main, completionist in endless:
        g = make_game(title=title, minutes_played=100 * 60,
                      hltb_main=main, hltb_completionist=completionist,
                      last_played=days_ago(200))
        assert outcome.classify(g) == outcome.ENDLESS, title

    finite = [
        ("Forza Horizon 6", 27.07, 72.37),
        ("Portal 2", 8.54, 22.55),
        ("Outer Wilds", 17.10, 29.11),
    ]
    for title, main, completionist in finite:
        g = make_game(title=title, minutes_played=int(main * 60),
                      hltb_main=main, hltb_completionist=completionist,
                      last_played=days_ago(200))
        assert outcome.classify(g) == FINISHED, title


def test_a_game_with_no_completionist_time_falls_back_to_a_multiple():
    # Avatar Legends: a fighting game, 23h played against a 3.65h "main story"
    # and no completionist figure for the ratio test to use.
    grind = make_game(title="Avatar Legends", minutes_played=1395,
                      hltb_main=3.65, hltb_completionist=None,
                      status=PLAYING, last_played=days_ago(1))
    assert outcome.classify(grind) == outcome.ENDLESS

    # But a game with a completionist time is judged by the sharper signal, so
    # a long exploratory playthrough still counts as finished.
    outer_wilds = make_game(title="Outer Wilds", minutes_played=int(79.8 * 60),
                            hltb_main=17.10, hltb_completionist=29.11,
                            last_played=days_ago(300))
    assert outcome.classify(outer_wilds) == FINISHED


def test_endless_games_are_kept_out_of_the_completion_rate():
    lib = Library()
    lib.games["done"] = make_game(key="done", minutes_played=30 * 60,
                                  hltb_main=30.0, hltb_completionist=45.0)
    lib.games["grind"] = make_game(key="grind", title="Rocket League",
                                   minutes_played=140 * 60, hltb_main=4.68,
                                   hltb_completionist=105.61,
                                   last_played=days_ago(200))
    outcome.annotate(lib)
    rate, n = outcome.completion_rate(lib)
    assert n == 1 and rate == 1.0


def test_achievements_stand_in_when_no_completion_time_exists():
    g = make_game(minutes_played=20 * 60, hltb_main=None,
                  achievements_unlocked=7, achievements_total=10,
                  last_played=days_ago(300))
    assert outcome.classify(g) == FINISHED
    assert outcome.progress_for(g) == (0.7, "achievements")


def test_completion_rate_ignores_games_still_in_progress():
    lib = Library()
    lib.games["a"] = make_game(key="a", minutes_played=30 * 60, hltb_main=30.0)
    lib.games["b"] = make_game(key="b", minutes_played=1 * 60, hltb_main=30.0,
                               last_played=days_ago(400))
    lib.games["c"] = make_game(key="c", minutes_played=2 * 60, hltb_main=30.0,
                               status=PLAYING, last_played=days_ago(1))
    outcome.annotate(lib)
    rate, n = outcome.completion_rate(lib)
    assert n == 2 and rate == 0.5  # the in-progress game is not counted against you


def test_drop_profile_reports_where_you_stop():
    lib = Library()
    for i, frac in enumerate([0.2, 0.3, 0.6]):
        lib.games[f"g{i}"] = make_game(
            key=f"g{i}", title=f"Game {i}", minutes_played=int(frac * 20 * 60),
            hltb_main=20.0, last_played=days_ago(300))
    outcome.annotate(lib)
    profile = outcome.drop_profile(lib)
    assert profile["n"] == 3
    assert profile["median_progress"] == 0.3
    assert len(profile["near_misses"]) == 1  # only the 0.6 is past halfway


# ----------------------------------------------------------------- playrate
def test_weekly_hours_buckets_by_iso_week():
    lib = Library()
    lib.add_session(PlaySession(key="g", date="2026-07-20", minutes=60, source="s"))
    lib.add_session(PlaySession(key="g", date="2026-07-22", minutes=30, source="s"))
    lib.add_session(PlaySession(key="g", date="2026-07-27", minutes=60, source="s"))
    series = pr.weekly_hours(lib.sessions)
    assert series == {"2026-07-20": 1.5, "2026-07-27": 1.0}


def test_quiet_weeks_are_filled_in_so_the_average_stays_honest():
    series = {"2026-06-01": 10.0, "2026-06-22": 2.0}
    filled = pr._fill_gaps(series)
    assert list(filled) == ["2026-06-01", "2026-06-08", "2026-06-15", "2026-06-22"]
    assert filled["2026-06-08"] == 0.0
    # A fortnight off has to pull the pace down, or every forecast is optimistic.
    assert pr.ewma_velocity(series) < 10.0


def test_velocity_weights_recent_weeks_more_heavily():
    rising = {"2026-06-01": 1.0, "2026-06-08": 1.0, "2026-06-15": 9.0}
    falling = {"2026-06-01": 9.0, "2026-06-08": 1.0, "2026-06-15": 1.0}
    assert pr.ewma_velocity(rising) > pr.ewma_velocity(falling)


def test_discovery_ratio_measures_hours_going_into_brand_new_games():
    lib = Library()
    # A long-running game: 60 recent minutes against 40 lifetime hours.
    lib.games["old"] = make_game(key="old", minutes_played=40 * 60)
    lib.add_session(PlaySession(key="old", date=days_ago(5), minutes=60, source="s"))
    # A game whose entire playtime happened inside the window.
    lib.games["new"] = make_game(key="new", minutes_played=180)
    lib.add_session(PlaySession(key="new", date=days_ago(4), minutes=180, source="s"))
    ratio = pr.discovery_ratio(lib, days=60)
    assert ratio.value == 0.75  # 180 of 240 recent minutes


def test_discovery_ratio_does_not_call_everything_new_on_a_short_journal():
    """The journal is younger than the window on any fresh install.

    Judging novelty from journal entries alone would then report 100% and
    produce a confident, wrong nudge about never revisiting anything.
    """
    lib = Library()
    lib.games["veteran"] = make_game(key="veteran", minutes_played=60 * 60)
    lib.add_session(PlaySession(key="veteran", date=days_ago(3), minutes=120, source="s"))
    assert pr.discovery_ratio(lib, days=60).value == 0.0


# ---------------------------------------------------------------------- wip
def test_littles_law_cycle_time_is_wip_over_throughput():
    lib = Library()
    # Six finishes spread over the trailing window.
    for i in range(6):
        lib.games[f"f{i}"] = make_game(
            key=f"f{i}", minutes_played=30 * 60, hltb_main=30.0,
            last_played=(date.today() - timedelta(days=120 + i * 30)).isoformat())
    # Four games genuinely in flight.
    for i in range(4):
        lib.games[f"p{i}"] = make_game(
            key=f"p{i}", minutes_played=2 * 60, hltb_main=40.0,
            status=PLAYING, last_played=days_ago(2))
    outcome.annotate(lib)

    panel = wip.analysis(lib, wip_target=2)
    assert panel["wip"] == 4
    assert panel["over_limit"] is True
    assert panel["games_to_shed"] == 2

    rate_per_month = panel["throughput"]["value"] / 12
    assert abs(panel["cycle_time_months"] - 4 / rate_per_month) < 0.15
    # Halving what's in flight halves the time per game — the whole point.
    assert panel["target_cycle_time_months"] < panel["cycle_time_months"]


def test_no_finish_history_yields_no_cycle_time_rather_than_a_guess():
    lib = Library()
    lib.games["p"] = make_game(key="p", minutes_played=60, hltb_main=40.0,
                               status=PLAYING, last_played=days_ago(1))
    outcome.annotate(lib)
    panel = wip.analysis(lib, wip_target=2)
    assert panel["cycle_time_months"] is None
    assert panel["throughput"]["confidence"] == "none"
