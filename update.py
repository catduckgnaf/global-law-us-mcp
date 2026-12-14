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
import re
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


GENERIC_LEVELS = {"national", "federal", "bund", "uk", "central", "state", "acts", "statutes"}  # as in tools/law.py


def covers(name: str, path: str) -> bool:
    """Whether a configured name takes in a corpus path, as tools/law.py matches() does for folder names: the corpus
    itself, a folder inside it, a level or country above it, or a state or city by its own folder name."""
    plain = name.strip("/").lower()
    if not plain:
        return False
    if path == plain or path.startswith(plain + "/") or plain.startswith(path + "/"):
        return True
    return plain not in GENERIC_LEVELS and plain in path.split("/")[1:-1]


def wanted(path: str) -> bool:
    """Whether a corpus that is not checked out should be: one a configured name takes in, except case law that no
    name asks for (the rule of tools/countries.py: `add united-states` does not fetch case law,
    `add connecticut/caselaw` does). The status scan is scoped to the top folders of the names, so it also sees
    corpora that a narrower name (`united-states/federal`) does not take in: `countries.py add` would never fetch
    those, so retrying them would report an error on every update."""
    if "caselaw" not in path:
        return any(covers(name, path) for name in JURIS + EXTRA + NO_FILES)
    for name in JURIS + EXTRA + NO_FILES:
        plain = name.strip("/").lower()
        if not re.search(r"(^|/)case-?law(/|$)", plain):
            continue  # a name that does not ask for case law does not take it in
        above = re.sub(r"/?case-?law(/.*)?$", "", plain)
        if not above or covers(above, path) or covers(plain, path):
            return True
    return False


def out_of_step(scope: list[str]) -> dict[str, str]:
    """Corpora in scope whose checkout is not at the pin of the root: behind or ahead (+), merge conflict (U), or
    never checked out (-) although configured. Path -> status character."""
    found = {}
    for line in git("submodule", "status", "--", *scope).splitlines():
        flag, fields = line[:1], line.split()
        if flag in "+U" and len(fields) > 1:
            found[fields[1]] = flag
        elif flag == "-" and len(fields) > 1 and wanted(fields[1]):
            found[fields[1]] = flag
    return found


def catch_up(scope: list[str]) -> tuple[list[str], dict[str, str]]:
    """Advance every corpus that is out of step with the root, whatever moved the root: the previous run may have
    failed after the root reached upstream. Returns the corpora that advanced and the ones still out of step."""
    todo = out_of_step(scope)
    log(f"corpora out of step: {len(todo)}")
    if not todo:
        return [], {}
    behind = [p for p, flag in todo.items() if flag in "+U"]
    if behind:
        git("submodule", "update", "--jobs", "3", "--", *behind, check=False)
        # One corpus that cannot be fetched can stop the others in a batch: give each one still behind its own try.
        for path in sorted(set(behind) & set(out_of_step(scope))):
            git("submodule", "update", "--", path, check=False)
    if any(flag == "-" for flag in todo.values()):
        try:  # downloads only what is not checked out; it exits non-zero when every one of them failed
            countries("add", *JURIS, *EXTRA)
            if NO_FILES:
                countries("add", "--no-files", *NO_FILES)
        except SystemExit as err:
            log(str(err))
    left = out_of_step(scope)
    if left:
        log("still out of step: " + ", ".join(sorted(left)))
    return sorted(set(todo) - set(left)), left


def update() -> int:
    before = git("rev-parse", "HEAD")
    git("fetch", "--depth=1", "--filter=blob:none", "origin", "main")
    after = git("rev-parse", "FETCH_HEAD")
    moved = before != after
    if moved:
        git("reset", "--hard", "--no-recurse-submodules", "FETCH_HEAD")
        log(f"root {before[:8]} -> {after[:8]}")
    else:
        log(f"root unchanged at {before[:8]}")
    # Also when the root did not move: a run that failed after the reset leaves the root at upstream and corpora behind.
    advanced, left = catch_up(top_dirs() or JURIS)
    if advanced:
        log("advanced: " + ", ".join(advanced))
    if moved or advanced:
        return 10  # the root or a corpus moved: the server code (tools/) or the data changed, so restart it
    return 1 if left else 0  # nothing moved: still behind is an error, already current is not


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "init":
        raise SystemExit(init())
    if cmd == "update":
        raise SystemExit(update())
    raise SystemExit(__doc__)
