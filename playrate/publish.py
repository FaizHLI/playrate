"""Publish the dashboard to GitHub Pages, but only on purpose.

Publishing is the one irreversible thing this tool does. A pushed commit is
public the moment it lands and stays in the branch history even if the file is
deleted afterwards, so this module is built around making the user say yes to
a specific, itemised description of what is about to become readable by
anyone: which games, how many hours, which notes.

The output is a single self-contained HTML file — markup, styles, script and
data inlined — pushed to an orphan `gh-pages` branch in a temporary worktree.
The main working tree is never touched, and `main` never carries your data.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional, Tuple

from .paths import insights_path, repo_root, web_dir


class PublishError(RuntimeError):
    pass


def _git(args: List[str], cwd: Optional[Path] = None) -> str:
    result = subprocess.run(
        ["git", *args], cwd=str(cwd or repo_root()),
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        raise PublishError(
            f"git {' '.join(args)} failed:\n{result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def bundle() -> str:
    """Inline styles, script and data into one standalone HTML document."""
    root = web_dir()
    html = (root / "index.html").read_text(encoding="utf-8")
    data_path = insights_path()
    if not data_path.exists():
        raise PublishError("No dashboard data — run `playrate collect` first.")

    css = (root / "styles.css").read_text(encoding="utf-8")
    js = (root / "app.js").read_text(encoding="utf-8")
    data = data_path.read_text(encoding="utf-8")

    html = html.replace(
        '<link rel="stylesheet" href="styles.css">',
        f"<style>\n{css}\n</style>",
    )
    html = html.replace(
        '<script src="app.js"></script>',
        f"<script>\n{js}\n</script>",
    )
    # The bootstrap element is how the page avoids a fetch when it's a single
    # file; `</script>` inside JSON would end the tag early, hence the escape.
    safe = data.replace("</", "<\\/")
    html = re.sub(
        r'(<script id="playrate-data" type="application/json">).*?(</script>)',
        lambda m: m.group(1) + safe + m.group(2),
        html, flags=re.DOTALL,
    )
    return html


def _describe(payload: dict) -> List[str]:
    lib = payload.get("library", {})
    coach = payload.get("coach", {})
    sessions = payload.get("playrate", {}).get("weekly_series", [])
    notes = 0
    for row in payload.get("forecast", {}).get("games", []):
        if row.get("note"):
            notes += 1
    lines = [
        f"{lib.get('total_games', 0)} games, with titles and shelf status",
        f"{lib.get('lifetime_hours', 0)}h of lifetime playtime, per game",
        f"{lib.get('rated', 0)} of your personal ratings",
        f"{len(sessions)} weeks of dated play history",
    ]
    if payload.get("top_games"):
        lines.append("your most-played games, in order, with dates last played")
    if coach.get("stalled"):
        lines.append(f"{len(coach['stalled'])} games flagged as abandoned")
    return lines


def _confirm(payload: dict, remote_url: str, branch: str) -> bool:
    print("\nPublishing makes the following readable by anyone with the link:")
    for line in _describe(payload):
        print(f"  · {line}")
    print(f"\n  destination: {remote_url} (branch {branch})")
    print("  a pushed commit stays in that branch's history even if you later "
          "delete the file.")
    if not sys.stdin.isatty():
        print("\nRefusing to publish without a terminal to confirm at. "
              "Re-run with --yes if you're sure.")
        return False
    reply = input("\nType 'publish' to continue: ").strip().lower()
    return reply == "publish"


def _remote_url(remote: str) -> str:
    try:
        return _git(["remote", "get-url", remote])
    except PublishError as e:
        raise PublishError(
            f"No git remote named '{remote}'. Create the repo first, e.g.\n"
            "    gh repo create playrate --public --source . --push"
        ) from e


def publish(remote: str = "origin", branch: str = "gh-pages",
            yes: bool = False) -> int:
    try:
        _git(["rev-parse", "--git-dir"])
    except PublishError:
        print("Not a git repository. Run `git init` first.")
        return 1

    try:
        url = _remote_url(remote)
        payload = json.loads(insights_path().read_text(encoding="utf-8"))
    except PublishError as e:
        print(str(e))
        return 1
    except (OSError, json.JSONDecodeError):
        print("No dashboard data — run `playrate collect` first.")
        return 1

    if not yes and not _confirm(payload, url, branch):
        print("Cancelled. Nothing was pushed.")
        return 1

    try:
        html = bundle()
    except PublishError as e:
        print(str(e))
        return 1

    workdir = Path(tempfile.mkdtemp(prefix="playrate-pages-"))
    tree = workdir / "tree"
    try:
        # A detached worktree keeps the main checkout untouched, so publishing
        # can never leave the user on a surprise branch with a dirty tree.
        _git(["worktree", "add", "--detach", str(tree)])
        try:
            _git(["checkout", "--orphan", branch], cwd=tree)
        except PublishError:
            _git(["checkout", "-B", branch], cwd=tree)
        # Clear the index so the published branch holds only the dashboard.
        subprocess.run(["git", "rm", "-rf", "--cached", "."], cwd=str(tree),
                       capture_output=True, text=True)
        for child in tree.iterdir():
            if child.name == ".git":
                continue
            shutil.rmtree(child) if child.is_dir() else child.unlink()

        (tree / "index.html").write_text(html, encoding="utf-8")
        (tree / ".nojekyll").write_text("", encoding="utf-8")

        _git(["add", "-A"], cwd=tree)
        status = subprocess.run(["git", "status", "--porcelain"], cwd=str(tree),
                                capture_output=True, text=True).stdout.strip()
        if not status:
            print("Nothing changed since the last publish.")
            return 0
        _git(["commit", "-m",
              f"Publish dashboard ({payload.get('generated', 'unknown date')})"],
             cwd=tree)
        _git(["push", "--force", remote, f"HEAD:{branch}"], cwd=tree)
    except PublishError as e:
        print(f"Publish failed: {e}")
        return 1
    finally:
        subprocess.run(["git", "worktree", "remove", "--force", str(tree)],
                       cwd=str(repo_root()), capture_output=True, text=True)
        shutil.rmtree(workdir, ignore_errors=True)

    slug = re.sub(r"^.*github\.com[:/]", "", url).removesuffix(".git")
    owner, _, name = slug.partition("/")
    print("\nPublished.")
    if owner and name:
        print(f"  https://{owner}.github.io/{name}/")
        print(f"  If it 404s, enable Pages for the {branch} branch at:")
        print(f"  https://github.com/{owner}/{name}/settings/pages")
    return 0
