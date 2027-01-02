"""May this branch be merged? Every check on GitHub, its newest run, and what changed since.

A check that runs only when certain files change is easy to forget: "Model check" was red from
Phase 56 to Phase 64, and the phases were merged, because the newest commit had not started it.

    python scripts/merge_check.py phase/65-finishes-tasks
"""

from __future__ import annotations

import fnmatch
import json
import subprocess
import sys
import urllib.request
from pathlib import Path
from typing import Any

import yaml

API = "https://api.github.com/repos/PreeyasTumulu/JARVIS/actions/runs?per_page=100&page={page}"
ROOT = Path(__file__).resolve().parents[1]
PAGES = 5


def git(*args: str) -> list[str]:
    done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True)
    return done.stdout.split("\n")[:-1]


def paths_of(workflow: str) -> list[str] | None:
    """What a push to a phase branch has to change to start it. Empty: any push does. None: no
    push to a phase branch ever does."""
    starts = yaml.safe_load(workflow).get(True) or {}  # YAML reads the word "on" as yes
    push = starts.get("push") if isinstance(starts, dict) else None
    if not push or not any(name.startswith("phase/") for name in push.get("branches", [])):
        return None
    return list(push.get("paths", []))


def touches(files: list[str], patterns: list[str]) -> list[str]:
    """Those of the files that would have started it."""
    if not patterns:
        return files
    return [
        name for name in files if any(fnmatch.fnmatch(name, each.replace("**", "*"))
                                      for each in patterns)
    ]  # fmt: skip


def verdict(run: dict[str, Any] | None, changed: list[str]) -> tuple[bool, str]:
    """Whether it is fine, and in words. `changed`: files of the check, newer than the run."""
    if run is None:
        return False, "never ran on this branch"
    if run["status"] != "completed":
        return False, "still running"
    if run["conclusion"] != "success":
        return False, f"{run['conclusion']}: {run['html_url']}"
    if changed:
        return False, f"green, but {len(changed)} of its files are newer, such as {changed[0]}"
    return True, "green"


def newest_runs(commits: set[str]) -> dict[str, dict[str, Any]]:
    """By the file of the check, its newest run on one of these commits."""
    newest: dict[str, dict[str, Any]] = {}
    for page in range(1, PAGES + 1):
        with urllib.request.urlopen(API.format(page=page), timeout=30) as reply:
            runs = json.load(reply)["workflow_runs"]
        for run in runs:  # GitHub lists the newest first
            if run["head_sha"] in commits:
                newest.setdefault(Path(run["path"].split("@")[0]).name, run)
        if not runs:
            break
    return newest


def main() -> int:
    branch = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
    new = git("diff", "--name-only", f"origin/main...{branch}")
    newest = newest_runs(set(git("rev-list", "-n", "200", branch)))
    fine = True
    for file in sorted((ROOT / ".github/workflows").glob("*.yml")):
        patterns = paths_of(file.read_text(encoding="utf-8"))
        if patterns is None or not touches(new, patterns):
            continue  # by hand or for a release, or nothing in this branch concerns it
        run = newest.get(file.name)
        since = git("diff", "--name-only", run["head_sha"], branch) if run else []
        ok, words = verdict(run, touches(since, patterns))
        fine = fine and ok
        print(f"{'ok ' if ok else 'NO '} {file.stem:16} {words}")
    print("It may be merged." if fine else "Not yet.")
    return 0 if fine else 1


if __name__ == "__main__":
    raise SystemExit(main())
