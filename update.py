#!/usr/bin/env python3
"""Clone or update a jurisdiction-limited checkout of lexifina/global-law.

  update.py init     clone if missing, check out the configured corpora (ones already here are not downloaded again),
                     and serve only the configured jurisdictions and extra corpora
  update.py update   move the root to upstream main and advance every checked-out corpus to its new pin

Exit code of `update`: 0 = nothing changed, 10 = the checkout moved (the server should restart), anything else = error.

Configuration (environment):
  GLOBAL_LAW_DIR   checkout location (default /data/global-law)
  JURISDICTIONS    space-separated names passed to tools/countries.py (default "united-states puerto-rico")
  EXTRA_CORPORA    extra names to check out, for example case law corpora (default none)
  NO_FILES_CORPORA corpora to add as history only (countries.py add --no-files)

The checkout is a read-only mirror: nothing in it is edited by hand, so the root is reset to upstream.
Standard library only.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

UPSTREAM = "https://github.com/lexifina/global-law.git"
CLONE = Path(os.environ.get("GLOBAL_LAW_DIR", "/data/global-law"))
JURIS = os.environ.get("JURISDICTIONS", "united-states puerto-rico").split()
EXTRA = os.environ.get("EXTRA_CORPORA", "").split()
NO_FILES = os.environ.get("NO_FILES_CORPORA", "").split()
GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=never", "-c", "safe.directory=*"]


def log(msg: str) -> None:
    print(f"[global-law-us] {msg}", flush=True)


def git(*args: str, check: bool = True) -> str:
    done = subprocess.run([*GIT, "-C", str(CLONE), *args], capture_output=True, encoding="utf-8", errors="replace")
    if check and done.returncode:
        raise SystemExit(f"git {' '.join(args)} failed:\n{done.stderr.strip()}")
    return (done.stdout + done.stderr).strip()


def countries(*args: str) -> None:
    done = subprocess.run([sys.executable, "tools/countries.py", *args], cwd=CLONE)
    if done.returncode:
        raise SystemExit(f"countries.py {' '.join(args)} failed ({done.returncode})")


def top_dirs() -> list[str]:
    """Top-level folders of the configured names, for scoping submodule commands."""
    return sorted({n.split("/")[0] for n in JURIS + EXTRA + NO_FILES if "/" in n or (CLONE / n).is_dir()})


def init() -> int:
    if not (CLONE / ".git").exists():
        log(f"cloning {UPSTREAM} into {CLONE}")
        CLONE.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run([*GIT, "clone", "--depth=1", "--filter=blob:none", UPSTREAM, str(CLONE)], check=True)
    origin = git("remote", "get-url", "origin")
    if origin.removesuffix(".git") != UPSTREAM.removesuffix(".git"):
        raise SystemExit(f"origin is {origin}, not lexifina/global-law; refusing to manage this checkout")
    log("corpora: " + " ".join(JURIS + EXTRA) + " (only ones not already here are downloaded)")
    countries("add", *JURIS, *EXTRA)
    if NO_FILES:
        countries("add", "--no-files", *NO_FILES)
    # Case law is served only when named, so the extra corpora are part of the served set too.
    countries("only", *JURIS, *EXTRA, *NO_FILES)
    log(f"ready at {git('rev-parse', '--short=8', 'HEAD')}")
    return 0


def update() -> int:
    before = git("rev-parse", "HEAD")
    git("fetch", "--depth=1", "--filter=blob:none", "origin", "main")
    after = git("rev-parse", "FETCH_HEAD")
    if before == after:
        log(f"root unchanged at {before[:8]}")
        return 0
    git("reset", "--hard", "--no-recurse-submodules", "FETCH_HEAD")
    scope = top_dirs() or JURIS
    todo = [l for l in git("submodule", "status", "--", *scope).splitlines() if l[:1] == "+"]
    log(f"root {before[:8]} -> {after[:8]}; corpora to advance: {len(todo)}")
    if todo:
        git("submodule", "update", "--jobs", "3", "--", *[l.split()[1] for l in todo], check=False)
    left = [l.split()[1] for l in git("submodule", "status", "--", *scope).splitlines() if l[:1] in "+U"]
    if left:
        log("still out of step: " + ", ".join(left))
        return 1
    return 10  # the root moved: the server code (tools/) or the pins changed, so restart it


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "init":
        raise SystemExit(init())
    if cmd == "update":
        raise SystemExit(update())
    raise SystemExit(__doc__)
