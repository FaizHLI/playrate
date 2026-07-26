"""Steam: the whole library, plus per-game achievement progress.

The companion steamlog tool uses GetRecentlyPlayedGames, which only sees a
rolling two-week window. That's the right call for *detecting* new play, but
useless for analysis — it can't tell you how many hours you have in a game you
last touched in March. GetOwnedGames returns every app you own with its
lifetime `playtime_forever`, which is the backbone of every progress estimate
here.

Achievements are the other half. They're the only objective, per-game "how far
in am I" signal that doesn't depend on a stranger's estimate of how long the
game is — though they're noisy in their own way, which forecast.py accounts
for.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Dict, List, Optional, Tuple

import requests

from .. import cache
from ..config import Config
from ..model import Library, canonical, looks_like_trial

OWNED_URL = "https://api.steampowered.com/IPlayerService/GetOwnedGames/v0001/"
ACHIEVEMENTS_URL = (
    "https://api.steampowered.com/ISteamUserStats/GetPlayerAchievements/v0001/"
)

ACHIEVEMENT_TTL = 7 * cache.DAY

#: Don't spend an API call on a game with almost no time in it.
MIN_MINUTES_FOR_ACHIEVEMENTS = 30
#: Politeness cap per run. The documented limit is 100k/day; we need dozens.
MAX_ACHIEVEMENT_CALLS = 120


class SteamError(RuntimeError):
    pass


def _get(url: str, params: dict, timeout: int = 30) -> Optional[dict]:
    try:
        resp = requests.get(url, params=params, timeout=timeout)
    except requests.RequestException as e:
        raise SteamError(f"Could not reach Steam: {e}") from e

    if resp.status_code == 403:
        # For achievements this just means "no stats for this app" or a private
        # profile; the caller decides whether that's fatal.
        return None
    if resp.status_code == 429:
        raise SteamError("Steam is rate-limiting this key. Try again later.")
    if resp.status_code != 200:
        raise SteamError(f"Steam returned HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError:
        return None


def fetch_owned(cfg: Config) -> List[dict]:
    """Every owned app with its lifetime playtime, newest data straight from Steam."""
    payload = _get(
        OWNED_URL,
        {
            "key": cfg.steam_api_key,
            "steamid": cfg.steam_id,
            "include_appinfo": 1,
            "include_played_free_games": 1,
            "format": "json",
        },
    )
    if payload is None:
        raise SteamError(
            "Steam returned 403. Check the API key, and make sure your profile's "
            "'Game details' privacy setting is Public."
        )
    return payload.get("response", {}).get("games", []) or []


def fetch_achievements(cfg: Config, appid: int) -> Optional[Tuple[int, int]]:
    """(unlocked, total) for one app, or None if it has no achievements.

    Cached for a week: achievement *schemas* essentially never change, and your
    own unlock count only moves when you play, which is what the rest of the
    pipeline is already tracking.
    """

    def produce():
        payload = _get(
            ACHIEVEMENTS_URL,
            {"key": cfg.steam_api_key, "steamid": cfg.steam_id, "appid": appid},
            timeout=20,
        )
        if not payload:
            return None
        stats = payload.get("playerstats", {})
        if not stats.get("success"):
            return None
        rows = stats.get("achievements") or []
        if not rows:
            return None
        unlocked = sum(1 for a in rows if a.get("achieved"))
        return [unlocked, len(rows)]

    try:
        result = cache.memo("steam-achievements", f"{cfg.steam_id}:{appid}",
                            ACHIEVEMENT_TTL, produce)
    except SteamError:
        return None
    if not result:
        return None
    return int(result[0]), int(result[1])


def collect(cfg: Config, lib: Library, *, with_achievements: bool = True) -> Dict[str, int]:
    """Load the Steam library into `lib`. Returns a short stats summary."""
    games = fetch_owned(cfg)
    seen = 0
    for g in games:
        minutes = int(g.get("playtime_forever", 0) or 0)
        if minutes <= 0:
            # Owned but never launched. It belongs in the backlog, not in any
            # play-rate figure, and Backloggd is the better authority on
            # whether you actually intend to play it.
            continue
        title = (g.get("name") or f"App {g['appid']}").strip()
        key = canonical(title)
        if not key:
            continue
        seen += 1
        # rtime_last_played is the quietly valuable field here: Steam keeps it
        # for every app you've ever launched, so it dates a play history going
        # back years, long before any local tracking existed. Without it the
        # entire analysis would rest on however many weeks of journal entries
        # happen to exist.
        last_played = None
        stamp = int(g.get("rtime_last_played", 0) or 0)
        if stamp > 0:
            last_played = datetime.fromtimestamp(stamp, timezone.utc).strftime("%Y-%m-%d")

        lib.upsert(
            key, title, "steam",
            steam_appid=int(g["appid"]),
            minutes_played=minutes,
            minutes_source="steam",
            last_played=last_played,
            is_trial=looks_like_trial(title),
        )

    enriched = 0
    if with_achievements:
        # Spend the achievement budget where it changes a decision: the games
        # with real time in them, most-played first.
        candidates = sorted(
            (g for g in lib.games.values()
             if g.steam_appid and g.minutes_played >= MIN_MINUTES_FOR_ACHIEVEMENTS),
            key=lambda g: g.minutes_played,
            reverse=True,
        )[:MAX_ACHIEVEMENT_CALLS]
        for game in candidates:
            got = fetch_achievements(cfg, game.steam_appid)
            if got:
                game.achievements_unlocked, game.achievements_total = got
                enriched += 1

    return {"owned_played": seen, "achievements": enriched}
