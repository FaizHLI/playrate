"""Persist the merged library, and keep a dated copy of every run.

Two reasons the history matters more than it looks:

  * Collection is slow and depends on three third parties. Separating "go and
    fetch" from "work out what it means" means you can iterate on the analysis
    without re-scraping anything.
  * Nothing in any source records *when* a game moved from Playing to Played.
    Snapshots make that observable: two runs a week apart reveal the
    transitions between them. The finish-rate estimate is inferred today, but
    once there are a few months of snapshots it can be measured instead.
"""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import date
from typing import Dict, List, Optional

from .model import Game, Library, PlaySession
from .paths import home, snapshot_path


def history_dir():
    d = home() / "history"
    d.mkdir(parents=True, exist_ok=True)
    return d


def to_dict(lib: Library, meta: Optional[dict] = None) -> dict:
    return {
        "version": 1,
        "captured": date.today().isoformat(),
        "meta": meta or {},
        "games": [asdict(g) for g in lib.games.values()],
        "sessions": [asdict(s) for s in lib.sessions],
    }


def from_dict(blob: dict) -> Library:
    lib = Library()
    game_fields = set(Game.__dataclass_fields__)
    session_fields = set(PlaySession.__dataclass_fields__)
    for row in blob.get("games", []):
        clean = {k: v for k, v in row.items() if k in game_fields}
        game = Game(**clean)
        lib.games[game.key] = game
    for row in blob.get("sessions", []):
        clean = {k: v for k, v in row.items() if k in session_fields}
        lib.sessions.append(PlaySession(**clean))
    return lib


def save(lib: Library, meta: Optional[dict] = None) -> dict:
    blob = to_dict(lib, meta)
    payload = json.dumps(blob, indent=2, ensure_ascii=False)
    snapshot_path().write_text(payload, encoding="utf-8")
    (history_dir() / f"{blob['captured']}.json").write_text(payload, encoding="utf-8")
    return blob


def load() -> Optional[Library]:
    path = snapshot_path()
    if not path.exists():
        return None
    try:
        return from_dict(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return None


def load_meta() -> dict:
    path = snapshot_path()
    if not path.exists():
        return {}
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return {"captured": blob.get("captured"), **(blob.get("meta") or {})}


def transitions() -> List[dict]:
    """Status changes observed between consecutive snapshots.

    This is the only *measured* record of finishing anything; everything else
    on the dashboard infers it. It stays empty until there are two runs.
    """
    files = sorted(history_dir().glob("*.json"))
    if len(files) < 2:
        return []

    events: List[dict] = []
    previous: Dict[str, str] = {}
    first = True
    for path in files:
        try:
            blob = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        current = {g["key"]: g.get("status", "unknown") for g in blob.get("games", [])}
        if not first:
            for key, status in current.items():
                was = previous.get(key)
                if was and was != status:
                    events.append({
                        "key": key, "date": blob.get("captured"),
                        "from": was, "to": status,
                        "title": next((g["title"] for g in blob["games"]
                                       if g["key"] == key), key),
                    })
        previous = current
        first = False
    return events
