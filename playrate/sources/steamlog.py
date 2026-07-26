"""Import the companion steamlog tool's queue, if it's installed.

steamlog (github.com/…/backloggd-auto) watches Steam and writes dated journal
entries to Backloggd. Its sessions.json is a *higher-resolution* record than
anything we can read back off the website: it has exact per-day minute deltas
and the note text, including for days that were never posted.

Read-only. We never write to ~/.steamlog.
"""
from __future__ import annotations

import json
from typing import Dict

from ..model import Library, PlaySession, canonical, looks_like_trial
from ..paths import steamlog_home


def available() -> bool:
    return (steamlog_home() / "sessions.json").exists()


def collect(lib: Library) -> Dict[str, int]:
    path = steamlog_home() / "sessions.json"
    if not path.exists():
        return {"sessions": 0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"sessions": 0}

    added = 0
    for row in data.get("sessions", []):
        title = (row.get("game") or "").strip()
        key = canonical(title)
        minutes = int(row.get("minutes", 0) or 0)
        date = row.get("date")
        if not (key and date and minutes > 0):
            continue
        lib.upsert(key, title, "steamlog",
                   steam_appid=row.get("appid"),
                   rating=row.get("rating"),
                   is_trial=looks_like_trial(title))
        lib.add_session(PlaySession(
            key=key, date=date, minutes=minutes, source="steamlog",
            note=(row.get("notes") or "").strip(), title=title,
        ))
        added += 1
    return {"sessions": added}
