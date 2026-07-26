"""Backloggd renders each date label once and blanks it on the rows beneath.

Both regressions guarded here were real: the day-carry bug silently dropped
every second session of any day played twice, and the shelf-ordering bug
relabelled every in-progress game as finished-with.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playrate.model import PLAYED, PLAYING
from playrate.sources.backloggd import (
    SHELF_TYPES, parse_minutes, parse_month_year, parse_stars, rating_from_card,
)


def test_parse_minutes_handles_backloggd_formats():
    assert parse_minutes("0h 31m") == 31
    assert parse_minutes("10h 25m") == 625
    assert parse_minutes("2h") == 120
    assert parse_minutes("45m") == 45
    assert parse_minutes("1523 hrs") == 91380
    assert parse_minutes("") == 0
    assert parse_minutes(None) == 0


def test_parse_month_year():
    assert parse_month_year("July, 2026") == (2026, 7)
    assert parse_month_year("June, 2026") == (2026, 6)
    assert parse_month_year(None) is None
    assert parse_month_year("not a date") is None


def test_rating_conversion_from_ten_point_scale():
    # Backloggd's data-rating is 1..10; we store half-stars out of five.
    assert rating_from_card("8") == 4.0
    assert rating_from_card("7") == 3.5
    assert rating_from_card(None) is None
    assert rating_from_card("0") is None


def test_parse_stars_from_overlay_width():
    assert parse_stars("width:80%") == 4.0
    assert parse_stars("width: 50%") == 2.5
    assert parse_stars(None) is None


def test_playing_shelf_is_applied_after_played():
    """A game you're playing also sits on the `played` shelf.

    Each shelf overwrites the status of the games it contains, so `playing`
    has to come last or every in-progress game is quietly relabelled.
    """
    order = list(SHELF_TYPES)
    assert order.index(PLAYING) > order.index(PLAYED)


def _replay(rows):
    """The date-carrying logic from scrape_journal, in isolation."""
    year = month = day = None
    out = []
    for row in rows:
        got = parse_month_year(row.get("month"))
        if got:
            year, month = got
        raw = (row.get("day") or "").strip()
        if raw.isdigit():
            day = int(raw)
        if not (year and month and day):
            continue
        out.append((f"{year:04d}-{month:02d}-{day:02d}",
                    parse_minutes(row.get("time"))))
    return out


def test_journal_carries_month_and_day_across_blank_rows():
    # Shape taken verbatim from a real journal page: the month heading appears
    # once per month, the day number once per day.
    rows = [
        {"month": "July, 2026", "day": "26", "time": "0h 31m"},
        {"month": None, "day": "25", "time": "10h 25m"},
        {"month": "June, 2026", "day": "27", "time": "2h 38m"},
        {"month": None, "day": "", "time": "2h 34m"},   # same day as above
        {"month": None, "day": "26", "time": "0h 16m"},
        {"month": None, "day": "", "time": "0h 11m"},   # same day again
    ]
    assert _replay(rows) == [
        ("2026-07-26", 31),
        ("2026-07-25", 625),
        ("2026-06-27", 158),
        ("2026-06-27", 154),
        ("2026-06-26", 16),
        ("2026-06-26", 11),
    ]


def test_journal_skips_rows_before_any_date_is_known():
    assert _replay([{"month": None, "day": "", "time": "1h"}]) == []
