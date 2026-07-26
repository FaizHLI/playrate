"""IGDB: genre and release metadata.

Backloggd is itself built on IGDB, so this is the same catalogue its pages are
drawn from — which makes it the cleanest way to answer "do I actually finish
RPGs slower than fighting games, or does it just feel that way?".

Entirely optional. Without Twitch credentials every genre-flavoured metric is
simply omitted rather than guessed at.
"""
from __future__ import annotations

import time
from typing import Dict, List, Optional

import requests

from .. import cache
from ..config import Config
from ..model import Library, best_match, canonical

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
GAMES_URL = "https://api.igdb.com/v4/games"
TTL = 60 * cache.DAY

#: IGDB asks for no more than 4 requests/second.
_MIN_INTERVAL = 0.26
_last_call = 0.0


class IGDBError(RuntimeError):
    pass


def _token(cfg: Config) -> str:
    """A Twitch app access token, cached until shortly before it expires."""
    cached = cache.get("igdb-token", cfg.igdb_client_id, ttl=float("inf"))
    if cached and cached.get("expires_at", 0) > time.time() + 300:
        return cached["token"]

    try:
        resp = requests.post(
            TOKEN_URL,
            params={
                "client_id": cfg.igdb_client_id,
                "client_secret": cfg.igdb_client_secret,
                "grant_type": "client_credentials",
            },
            timeout=20,
        )
    except requests.RequestException as e:
        raise IGDBError(f"Could not reach Twitch for an IGDB token: {e}") from e
    if resp.status_code != 200:
        raise IGDBError(
            f"Twitch rejected the IGDB credentials (HTTP {resp.status_code}). "
            "Re-check igdb_client_id / igdb_client_secret."
        )
    payload = resp.json()
    token = payload["access_token"]
    cache.put("igdb-token", cfg.igdb_client_id,
              {"token": token, "expires_at": time.time() + int(payload.get("expires_in", 0))})
    return token


def _throttle() -> None:
    global _last_call
    gap = time.monotonic() - _last_call
    if gap < _MIN_INTERVAL:
        time.sleep(_MIN_INTERVAL - gap)
    _last_call = time.monotonic()


def _query(cfg: Config, body: str) -> List[dict]:
    _throttle()
    try:
        resp = requests.post(
            GAMES_URL,
            data=body,
            headers={
                "Client-ID": cfg.igdb_client_id,
                "Authorization": f"Bearer {_token(cfg)}",
                "Accept": "application/json",
            },
            timeout=25,
        )
    except requests.RequestException as e:
        raise IGDBError(f"Could not reach IGDB: {e}") from e
    if resp.status_code != 200:
        raise IGDBError(f"IGDB returned HTTP {resp.status_code}: {resp.text[:200]}")
    try:
        return resp.json()
    except ValueError:
        return []


def lookup(cfg: Config, title: str) -> Optional[dict]:
    """Genres and release year for one title, cached for two months."""

    def produce():
        safe = title.replace('"', " ").strip()
        rows = _query(
            cfg,
            f'search "{safe}"; '
            "fields name,slug,genres.name,first_release_date,category; "
            "limit 8;",
        )
        if not rows:
            return None
        by_name = {r["name"]: r for r in rows if r.get("name")}
        picked = best_match(title, by_name.keys())
        if picked is None:
            return None
        row = by_name[picked]
        released = None
        if row.get("first_release_date"):
            released = time.strftime("%Y-%m-%d",
                                     time.gmtime(row["first_release_date"]))
        return {
            "igdb_id": row.get("id"),
            "slug": row.get("slug"),
            "genres": [g["name"] for g in row.get("genres", []) if g.get("name")],
            "released": released,
        }

    try:
        return cache.memo("igdb", canonical(title), TTL, produce)
    except IGDBError:
        return None


def collect(cfg: Config, lib: Library, *, only_played: bool = True) -> Dict[str, int]:
    if not cfg.has_igdb:
        return {"skipped": len(lib.games)}
    targets = [g for g in lib.games.values()
               if not only_played or g.minutes_played > 0]
    matched = 0
    for game in targets:
        data = lookup(cfg, game.title)
        if not data:
            continue
        game.igdb_id = data.get("igdb_id")
        game.genres = data.get("genres") or []
        game.released = game.released or data.get("released")
        if "igdb" not in game.sources:
            game.sources.append("igdb")
        matched += 1
    return {"matched": matched}
