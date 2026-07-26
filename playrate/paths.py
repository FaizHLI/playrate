"""Where playrate keeps things.

Personal data lives in ~/.playrate, deliberately *outside* the source tree, so
that cloning or publishing this repo can never leak a library, a play history,
or a session cookie. Set PLAYRATE_HOME to relocate it (the tests do).

The one exception is web/data/insights.json, which is written inside the repo
because the dashboard has to fetch it over HTTP — it's covered by .gitignore.
"""
from __future__ import annotations

import os
from pathlib import Path

# ~/.steamlog, the data directory of the companion Backloggd auto-logger.
# If it exists we read from it; we never write to it.
STEAMLOG_HOME_ENV = "STEAMLOG_HOME"


def home() -> Path:
    """The playrate data directory, created on demand."""
    override = os.environ.get("PLAYRATE_HOME")
    root = Path(override) if override else Path.home() / ".playrate"
    root.mkdir(parents=True, exist_ok=True)
    return root


def config_path() -> Path:
    return home() / "config.json"


def snapshot_path() -> Path:
    """The merged, deduplicated view of every source after `playrate collect`."""
    return home() / "snapshot.json"


def cache_dir() -> Path:
    d = home() / "cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def browser_state_path() -> Path:
    """Playwright storage state for backloggd.com (cookies). Treat as a secret."""
    return home() / "backloggd_state.json"


def steamlog_home() -> Path:
    """The companion tool's data directory, whether or not it exists."""
    override = os.environ.get(STEAMLOG_HOME_ENV)
    return Path(override) if override else Path.home() / ".steamlog"


def repo_root() -> Path:
    """The checkout this module was imported from."""
    return Path(__file__).resolve().parent.parent


def web_dir() -> Path:
    return repo_root() / "web"


def insights_path() -> Path:
    d = web_dir() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d / "insights.json"
