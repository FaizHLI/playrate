"""User settings, persisted to ~/.playrate/config.json."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

from .paths import config_path


@dataclass
class Config:
    # --- identities ---------------------------------------------------------
    steam_api_key: str = ""
    steam_id: str = ""
    backloggd_user: str = ""  # auto-detected at login from the avatar link

    # --- optional IGDB (Twitch) credentials ---------------------------------
    igdb_client_id: str = ""
    igdb_client_secret: str = ""

    # --- behaviour knobs ----------------------------------------------------
    # Games in progress you're willing to hold at once. Little's Law says your
    # average time-to-finish is roughly this number divided by your monthly
    # finish rate, so it is the single biggest lever you control.
    wip_target: int = 2
    # Untouched for this many days and a game is reported as stalled.
    stall_days: int = 21
    # Playtime below this is noise (launcher opened, wrong game, idle).
    min_session_minutes: int = 5
    # Weekly hours you intend to play. Used only to sanity-check forecasts;
    # 0 means "infer it from my actual history".
    weekly_hours_goal: float = 0.0

    # --- matching escape hatches -------------------------------------------
    # Canonical key -> HowLongToBeat title, when fuzzy matching gets it wrong.
    hltb_overrides: Dict[str, str] = field(default_factory=dict)
    # Canonical keys to leave out of every metric (test apps, benchmarks...).
    exclude: List[str] = field(default_factory=list)

    @property
    def has_steam(self) -> bool:
        return bool(self.steam_api_key and self.steam_id)

    @property
    def has_igdb(self) -> bool:
        return bool(self.igdb_client_id and self.igdb_client_secret)


def load_config() -> Config:
    path = config_path()
    if not path.exists():
        return Config()
    raw = json.loads(path.read_text(encoding="utf-8"))
    known = {f for f in Config.__dataclass_fields__}
    return Config(**{k: v for k, v in raw.items() if k in known})


def save_config(cfg: Config) -> None:
    config_path().write_text(
        json.dumps(asdict(cfg), indent=2, ensure_ascii=False), encoding="utf-8"
    )


def import_steamlog_config(cfg: Config) -> Optional[str]:
    """Copy Steam credentials from the companion tool if we don't have any.

    Returns a human-readable note when something was imported, else None.
    """
    from .paths import steamlog_home

    if cfg.has_steam:
        return None
    src = steamlog_home() / "config.json"
    if not src.exists():
        return None
    try:
        raw = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    key, sid = raw.get("steam_api_key", ""), raw.get("steam_id", "")
    if not (key and sid):
        return None
    cfg.steam_api_key, cfg.steam_id = key, sid
    return "Imported Steam credentials from ~/.steamlog/config.json"
