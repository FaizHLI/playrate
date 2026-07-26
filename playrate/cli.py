"""Command line entry point."""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from . import __version__, snapshot
from .config import Config, import_steamlog_config, load_config, save_config
from .paths import home, insights_path


def _say(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------
def cmd_setup(args) -> int:
    cfg = load_config()
    note = import_steamlog_config(cfg)
    if note:
        _say(note)

    if args.steam_api_key:
        cfg.steam_api_key = args.steam_api_key
    if args.steam_id:
        cfg.steam_id = args.steam_id
    if args.backloggd_user:
        cfg.backloggd_user = args.backloggd_user
    if args.igdb_client_id:
        cfg.igdb_client_id = args.igdb_client_id
    if args.igdb_client_secret:
        cfg.igdb_client_secret = args.igdb_client_secret
    if args.wip_target is not None:
        cfg.wip_target = args.wip_target
    if args.stall_days is not None:
        cfg.stall_days = args.stall_days

    # Interactive only when nothing was supplied and there's a terminal.
    if not cfg.has_steam and sys.stdin.isatty() and not args.non_interactive:
        _say("\nSteam Web API key: https://steamcommunity.com/dev/apikey")
        cfg.steam_api_key = input("  API key: ").strip() or cfg.steam_api_key
        _say("Your 64-bit Steam ID: https://steamid.io")
        cfg.steam_id = input("  Steam ID: ").strip() or cfg.steam_id

    save_config(cfg)
    _say(f"\nSaved to {home() / 'config.json'}")
    _say(f"  steam:     {'configured' if cfg.has_steam else 'MISSING'}")
    _say(f"  backloggd: {cfg.backloggd_user or 'auto-detect at login'}")
    _say(f"  igdb:      {'configured' if cfg.has_igdb else 'not configured (optional)'}")
    _say(f"  wip target: {cfg.wip_target}   stall after: {cfg.stall_days} days")
    if not cfg.has_steam:
        _say("\nSteam is the main source of playtime — run `playrate setup` again "
             "with --steam-api-key and --steam-id.")
    return 0


def cmd_login(args) -> int:
    from .sources import backloggd
    try:
        user = backloggd.login()
    except backloggd.BackloggdError as e:
        _say(f"Login failed: {e}")
        return 1
    cfg = load_config()
    cfg.backloggd_user = user
    save_config(cfg)
    return 0


def cmd_collect(args) -> int:
    from . import pipeline
    cfg = load_config()
    note = import_steamlog_config(cfg)
    if note:
        _say(note)
    if not cfg.has_steam and not args.skip:
        _say("Warning: no Steam credentials — playtime will be limited to "
             "whatever the Backloggd journal records. Run `playrate setup`.")
    try:
        pipeline.collect(cfg, report=_say, skip=args.skip,
                         headless=not args.show_browser)
    except Exception as e:
        _say(f"\nCollection failed: {type(e).__name__}: {e}")
        return 1
    save_config(cfg)
    _say(f"\nSnapshot saved to {home() / 'snapshot.json'}")
    if not args.no_build:
        return cmd_build(args)
    return 0


def cmd_build(args) -> int:
    from . import pipeline
    cfg = load_config()
    try:
        payload = pipeline.build(cfg)
    except RuntimeError as e:
        _say(str(e))
        return 1
    dest = insights_path()
    dest.write_text(json.dumps(payload, indent=2, ensure_ascii=False),
                    encoding="utf-8")
    _say(f"Dashboard data written to {dest}")

    rec = (payload.get("coach") or {}).get("recommendation")
    if rec:
        left = rec.get("remaining_hours")
        _say(f"\nFinish next: {rec['title']}"
             + (f" — about {left}h left" if left is not None else ""))
    plan = (payload.get("coach") or {}).get("plan")
    if plan:
        _say(f"Plan: {plan['text']}")
    return 0


def cmd_serve(args) -> int:
    from .server import serve
    return serve(port=args.port, open_browser=not args.no_open)


def cmd_publish(args) -> int:
    from .publish import publish
    return publish(remote=args.remote, branch=args.branch, yes=args.yes)


def cmd_probe(args) -> int:
    from .sources import backloggd
    cfg = load_config()
    out = backloggd.probe(cfg.backloggd_user or None,
                          headless=not args.show_browser)
    _say(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


def cmd_status(args) -> int:
    cfg = load_config()
    meta = snapshot.load_meta()
    lib = snapshot.load()
    _say(f"playrate {__version__}")
    _say(f"  data dir:   {home()}")
    _say(f"  steam:      {'configured' if cfg.has_steam else 'not configured'}")
    _say(f"  backloggd:  {cfg.backloggd_user or 'unknown'}")
    _say(f"  igdb:       {'configured' if cfg.has_igdb else 'not configured'}")
    if not lib:
        _say("\nNo snapshot yet. Run `playrate collect`.")
        return 0
    _say(f"\n  last collected: {meta.get('captured')}")
    _say(f"  games:          {len(lib.games)}")
    _say(f"  sessions:       {len(lib.sessions)}")
    outcomes = meta.get("outcomes") or {}
    if outcomes:
        _say("  outcomes:       "
             + ", ".join(f"{k}={v}" for k, v in sorted(outcomes.items())))
    errors = meta.get("errors") or {}
    for source, message in errors.items():
        _say(f"  ! {source}: {message}")
    snaps = sorted(snapshot.history_dir().glob("*.json"))
    _say(f"  snapshots kept: {len(snaps)}")
    return 0


def cmd_cache(args) -> int:
    from . import cache
    n = cache.clear(args.namespace)
    _say(f"Cleared {n} cached file(s)"
         + (f" from {args.namespace}" if args.namespace else ""))
    return 0


# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="playrate",
        description="Evidence-based insights on your game backlog and play rate.",
    )
    p.add_argument("--version", action="version", version=f"playrate {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    s = sub.add_parser("setup", help="save credentials and preferences")
    s.add_argument("--steam-api-key")
    s.add_argument("--steam-id")
    s.add_argument("--backloggd-user")
    s.add_argument("--igdb-client-id")
    s.add_argument("--igdb-client-secret")
    s.add_argument("--wip-target", type=int,
                   help="how many games you want in progress at once")
    s.add_argument("--stall-days", type=int)
    s.add_argument("--non-interactive", action="store_true")
    s.set_defaults(func=cmd_setup)

    s = sub.add_parser("login", help="sign in to Backloggd once and save the session")
    s.set_defaults(func=cmd_login)

    s = sub.add_parser("collect", help="fetch everything and save a snapshot")
    s.add_argument("--skip", nargs="*", default=[],
                   choices=["backloggd", "steam", "hltb", "igdb", "steamlog"],
                   help="sources to leave out of this run")
    s.add_argument("--show-browser", action="store_true",
                   help="run Chromium visibly (useful when a bot check appears)")
    s.add_argument("--no-build", action="store_true")
    s.set_defaults(func=cmd_collect)

    s = sub.add_parser("build", help="recompute the dashboard from the last snapshot")
    s.set_defaults(func=cmd_build)

    s = sub.add_parser("serve", help="view the dashboard locally")
    s.add_argument("--port", type=int, default=8777)
    s.add_argument("--no-open", action="store_true")
    s.set_defaults(func=cmd_serve)

    s = sub.add_parser("publish", help="push the dashboard to GitHub Pages")
    s.add_argument("--remote", default="origin")
    s.add_argument("--branch", default="gh-pages")
    s.add_argument("--yes", action="store_true",
                   help="skip the confirmation prompt")
    s.set_defaults(func=cmd_publish)

    s = sub.add_parser("probe", help="dump what the Backloggd scraper can see")
    s.add_argument("--show-browser", action="store_true")
    s.set_defaults(func=cmd_probe)

    s = sub.add_parser("status", help="show configuration and last run")
    s.set_defaults(func=cmd_status)

    s = sub.add_parser("cache", help="clear cached third-party lookups")
    s.add_argument("namespace", nargs="?",
                   help="hltb, igdb, steam-achievements, … (default: all)")
    s.set_defaults(func=cmd_cache)

    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
