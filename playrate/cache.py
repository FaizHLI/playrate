"""A tiny on-disk cache with a TTL.

HowLongToBeat and the Steam store front-end are both third-party services we
have no business hammering: the store endpoint throttles at roughly 200 calls
per 5 minutes, and HLTB is a volunteer-run site with no API contract at all.
Everything they tell us (a game's median completion time, its genres) changes
on the order of months, so a long TTL costs nothing and keeps repeat runs
polite and fast.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any, Callable, Optional

from .paths import cache_dir

DAY = 86400


def _slot(namespace: str, key: str):
    digest = hashlib.sha256(key.encode("utf-8")).hexdigest()[:20]
    d = cache_dir() / namespace
    d.mkdir(parents=True, exist_ok=True)
    return d / f"{digest}.json"


def get(namespace: str, key: str, ttl: float) -> Optional[Any]:
    path = _slot(namespace, key)
    if not path.exists():
        return None
    try:
        blob = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if time.time() - blob.get("stored", 0) > ttl:
        return None
    return blob.get("value")


def put(namespace: str, key: str, value: Any) -> None:
    payload = {"stored": time.time(), "key": key, "value": value}
    try:
        _slot(namespace, key).write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
    except OSError:
        pass  # a cache that can't write is still a working program


def memo(namespace: str, key: str, ttl: float, produce: Callable[[], Any]) -> Any:
    """Return the cached value, or call `produce` and cache what it returns.

    A None result is cached too — a game genuinely missing from HLTB should not
    trigger a fresh lookup on every single run.
    """
    hit = get(namespace, key, ttl)
    if hit is not None:
        return hit.get("v") if isinstance(hit, dict) and "v" in hit else hit
    value = produce()
    put(namespace, key, {"v": value})
    return value


def clear(namespace: Optional[str] = None) -> int:
    """Delete cached entries; returns how many files were removed."""
    root = cache_dir() / namespace if namespace else cache_dir()
    if not root.exists():
        return 0
    n = 0
    for p in root.rglob("*.json"):
        try:
            p.unlink()
            n += 1
        except OSError:
            pass
    return n
