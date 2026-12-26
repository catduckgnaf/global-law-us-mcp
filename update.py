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
  OVERLAY_CORPORA  space-separated `path=url` pairs: corpora that are not in upstream but are served anyway (default: the
                   U.S. Sentencing Guidelines). Each is recorded as a submodule in one local commit on top of upstream
                   main, pinned to the HEAD of the corpus repo's default branch at every update. An empty value turns
                   overlays off. A path upstream already lists in its own .gitmodules is skipped: upstream wins.
  SERVER_PATCHES   folder of *.patch files (git diff format) applied to upstream's own files in the same local commit, in
                   name order (default none). All of them apply and tools/*.py still compiles, or none is used and
                   upstream's code is served as it is; the log says which.
  GLOBAL_LAW_UPSTREAM  the upstream root repository (default https://github.com/lexifina/global-law.git; tests point
                   it at a local repository)
  GLOBAL_LAW_ALLOW_FILE_PROTOCOL  test only: set to 1 to let git use local file repositories. Leave it unset otherwise.

The checkout is a read-only mirror: nothing in it is edited by hand, so the root is reset to upstream, and the overlay
commit is made again on top of it. The commit message carries `Overlay-base: <sha>`, the upstream commit it sits on;
update compares that commit, not HEAD, with the fetched upstream main.
Standard library only.
"""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path

UPSTREAM = os.environ.get("GLOBAL_LAW_UPSTREAM") or "https://github.com/lexifina/global-law.git"
DEFAULT_OVERLAYS = (
    "united-states/federal/sentencing-guidelines="
    "https://github.com/catduckgnaf/united-states-sentencing-guidelines-law.git"
)
CLONE = Path(os.environ.get("GLOBAL_LAW_DIR", "/data/global-law"))
JURIS = os.environ.get("JURISDICTIONS", "united-states puerto-rico").split()
EXTRA = os.environ.get("EXTRA_CORPORA", "").split()
NO_FILES = os.environ.get("NO_FILES_CORPORA", "").split()
# Test only: GLOBAL_LAW_ALLOW_FILE_PROTOCOL=1 lets git read local file repositories (submodules, ls-remote).
FILE_PROTOCOL = "always" if os.environ.get("GLOBAL_LAW_ALLOW_FILE_PROTOCOL") == "1" else "never"
GIT = ["git", "-c", "core.hooksPath=/dev/null", "-c", f"protocol.file.allow={FILE_PROTOCOL}", "-c", "safe.directory=*"]
IDENTITY = ["-c", "user.name=global-law-us-mcp", "-c", "user.email=overlay@global-law-us-mcp.invalid",
            "-c", "commit.gpgsign=false"]
PATCH_DIR = os.environ.get("SERVER_PATCHES", "")
PATCH_TRAILER = re.compile(r"^Server-patches: ([0-9a-f]{64}) (applied|refused)$", re.M)
TRAILER = re.compile(r"^Overlay-base: ([0-9a-f]{40})$", re.M)


def parse_overlays(raw: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for item in raw.split():
        path, sep, url = item.partition("=")
        path = path.strip("/")
        if not sep or not path or not url:
            print(f"[global-law-us] ignoring malformed OVERLAY_CORPORA entry {item!r} (want path=url)", flush=True)
            continue
        out[path] = url
    return out


OVERLAYS = parse_overlays(os.environ.get("OVERLAY_CORPORA", DEFAULT_OVERLAYS))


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
    names = JURIS + EXTRA + NO_FILES + list(OVERLAYS)
    return sorted({n.split("/")[0] for n in names if "/" in n or (CLONE / n).is_dir()})


def upstream_base() -> str:
    """The upstream commit HEAD is based on: HEAD itself, or the first parent of our overlay commit."""
    head = git("rev-parse", "HEAD")
    m = TRAILER.search(git("log", "-1", "--format=%B", "HEAD"))
    if m and git("rev-parse", "HEAD^", check=False) == m.group(1):
        return m.group(1)
    return head


def overlay_pins(base: str) -> dict[str, str]:
    """Gitlinks the overlay commit adds on top of `base` (empty when HEAD is plain upstream)."""
    if git("rev-parse", "HEAD") == base:
        return {}
    pins = {}
    for line in git("diff-tree", "-r", "--no-commit-id", base, "HEAD").splitlines():
        meta, _, path = line.partition("\t")
        fields = meta.lstrip(":").split()
        if len(fields) >= 4 and fields[1] == "160000" and path in OVERLAYS:
            pins[path] = fields[3]
    return pins


def upstream_lists(base: str, path: str) -> bool:
    mods = git("config", "--blob", f"{base}:.gitmodules", "--get-regexp", r"^submodule\..*\.path$", check=False)
    listed = {line.partition(" ")[2].strip() for line in mods.splitlines()}
    return path in listed or bool(git("ls-tree", base, "--", path, check=False))


def remote_head(url: str) -> str | None:
    try:
        done = subprocess.run([*GIT, "ls-remote", url, "HEAD"], capture_output=True, encoding="utf-8",
                              errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as err:
        log(f"cannot reach {url}: {err}")
        return None
    sha = done.stdout.split()[0] if done.returncode == 0 and done.stdout.split() else ""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        log(f"cannot read HEAD of {url}: {done.stderr.strip() or 'no HEAD'}")
        return None
    return sha


def plan_overlay(base: str, previous: dict[str, str]) -> dict[str, str]:
    """The gitlinks the overlay commit should hold on `base`. An unreachable overlay repo keeps its previous pin."""
    pins = {}
    for path, url in OVERLAYS.items():
        if upstream_lists(base, path):
            log(f"overlay {path}: upstream already lists it, skipped (upstream wins)")
            continue
        sha = remote_head(url) or previous.get(path)
        if sha:
            pins[path] = sha
        else:
            log(f"overlay {path}: no pin available, skipped for now")
    return pins


def patch_files() -> list[Path]:
    return sorted(Path(PATCH_DIR).glob("*.patch")) if PATCH_DIR else []


def patch_id() -> str:
    """One hash over the patches' names and contents; "" when there is none."""
    files = patch_files()
    if not files:
        return ""
    h = hashlib.sha256()
    for f in files:
        data = f.read_bytes()
        h.update(f"{f.name}\0{len(data)}\0".encode() + data)
    return h.hexdigest()


def recorded_patch_id() -> str:
    m = PATCH_TRAILER.search(git("log", "-1", "--format=%B"))
    return m.group(1) if m else ""


def apply_patches() -> bool:
    """Apply every patch to the index and the working tree, or none of them."""
    files = [str(f.resolve()) for f in patch_files()]
    done = subprocess.run([*GIT, "apply", "--index", *files], cwd=CLONE, capture_output=True, encoding="utf-8",
                          errors="replace")
    if done.returncode:  # git apply is atomic: nothing was changed
        log(f"server patches do not fit this upstream, serving upstream's code: {done.stderr.strip()[-300:]}")
        return False
    for f in sorted((CLONE / "tools").glob("*.py")):
        try:
            compile(f.read_text(encoding="utf-8"), str(f), "exec")
        except (SyntaxError, ValueError) as err:
            log(f"server patches break {f.name}, serving upstream's code: {err}")
            back = subprocess.run([*GIT, "apply", "--index", "--reverse", *reversed(files)], cwd=CLONE)
            if back.returncode:
                raise SystemExit("server patches could not be taken back out")
            return False
    log("server patches applied: " + ", ".join(Path(f).name for f in files))
    return True


def overlay_stale(base: str, previous: dict[str, str]) -> tuple[bool, dict[str, str]]:
    pins = plan_overlay(base, previous)
    plain = git("rev-parse", "HEAD") == base
    want = patch_id()
    return (pins != previous or plain == bool(pins or want) or recorded_patch_id() != want), pins


def build_overlay(base: str, pins: dict[str, str]) -> None:
    """Make HEAD = one local commit on `base` adding each gitlink and its .gitmodules block, and the server
    patches (no commit when there are neither)."""
    git("reset", "--hard", "--no-recurse-submodules", base)
    patches = patch_id()
    if not pins and not patches:
        return
    trailers = f"Overlay-base: {base}"
    if patches:  # a refused set is recorded too, so it is tried again only when upstream or the patches change
        trailers += f"\nServer-patches: {patches} {'applied' if apply_patches() else 'refused'}"
    if pins:
        mods = git("show", f"{base}:.gitmodules", check=False) if git("ls-tree", base, "--", ".gitmodules") else ""
        mods = mods + "\n" if mods and not mods.endswith("\n") else mods
        for path in pins:
            mods += f'[submodule "{path}"]\n\tpath = {path}\n\turl = {OVERLAYS[path]}\n'
        (CLONE / ".gitmodules").write_text(mods, encoding="utf-8")
        git("add", ".gitmodules")
        for path, sha in pins.items():
            git("update-index", "--add", "--cacheinfo", f"160000,{sha},{path}")
    git(*IDENTITY, "commit", "-q", "--allow-empty", "-m", "Local overlay: " + (" ".join(pins) or "server patches"), "-m", trailers)
    log(f"overlay commit on {base[:8]}: " + (", ".join(f"{p} {s[:8]}" for p, s in pins.items()) or "server patches only"))


def checkout_overlay(pins: dict[str, str]) -> list[str]:
    """Check out each overlay corpus at its pin. Returns the paths that failed: they stay uninitialized (`-`), which
    out_of_step() reports and catch_up() retries, so update never reports success with the corpus missing."""
    failed = []
    for path in pins:
        git("submodule", "sync", "--", path, check=False)
        out = git("submodule", "update", "--init", "--filter=blob:none", "--", path, check=False)
        if git("-C", path, "rev-parse", "HEAD", check=False) != pins[path]:
            log(f"overlay {path}: checkout failed, will retry at the next update: {out[-300:]}")
            failed.append(path)
    return failed


def apply_overlay(previous: dict[str, str] | None = None) -> list[str]:
    """Bring the overlay commit in line with the overlay repos and check each corpus out at its pin, also when the
    commit needs no change (a gitlink left uninitialized by an earlier failure). Returns the paths that could not be
    checked out."""
    base = upstream_base()
    previous = overlay_pins(base) if previous is None else previous
    stale, pins = overlay_stale(base, previous)
    if stale:
        build_overlay(base, pins)
    return checkout_overlay(pins)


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
    # The overlay commit comes before `only`: countries.py reads the corpora from HEAD's gitlinks and .gitmodules, so a
    # corpus recorded there is served although manifest.json does not list it.
    failed = apply_overlay()
    if failed:  # recorded in the root but not on disk: do not report ready, the entrypoint stops and a restart retries
        raise SystemExit("overlay corpora could not be checked out: " + ", ".join(failed))
    overlay = list(overlay_pins(upstream_base()))
    # Case law is served only when named, so the extra corpora are part of the served set too.
    countries("only", *JURIS, *EXTRA, *NO_FILES, *overlay)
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
    if path in OVERLAYS:
        return True  # served whatever names are configured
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
    for path in sorted(p for p, flag in todo.items() if flag == "-" and p in OVERLAYS):
        git("submodule", "sync", "--", path, check=False)
        out = git("submodule", "update", "--init", "--filter=blob:none", "--", path, check=False)
        if path in out_of_step(scope):
            log(f"overlay {path}: still not checked out: {out[-300:]}")
    if any(flag == "-" and p not in OVERLAYS for p, flag in todo.items()):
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
    base = upstream_base()
    previous = overlay_pins(base)
    git("fetch", "--depth=1", "--filter=blob:none", "origin", "main")
    after = git("rev-parse", "FETCH_HEAD")
    moved = False
    if after == base:
        log(f"root unchanged at {base[:8]}")
        stale, pins = overlay_stale(base, previous)
        if stale:  # an overlay repo moved (or the overlay was never made): one local commit on the same root
            build_overlay(base, pins)
            checkout_overlay(pins)
            log(f"overlay changed on root {base[:8]}")
            moved = True
    else:
        git("reset", "--hard", "--no-recurse-submodules", "FETCH_HEAD")
        apply_overlay(previous)
        log(f"root {base[:8]} -> {after[:8]}")
        moved = True
    # Also when nothing moved: a run that failed after the reset leaves the root at upstream and corpora behind, and an
    # overlay corpus whose checkout failed shows as never checked out.
    advanced, left = catch_up(top_dirs() or JURIS)
    if advanced:
        log("advanced: " + ", ".join(advanced))
    if moved or advanced or git("rev-parse", "HEAD") != before:
        return 10  # the root, an overlay pin or a corpus moved: the server code (tools/) or the data changed, so restart it
    return 1 if left else 0  # nothing moved: still behind is an error, already current is not


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "init":
        raise SystemExit(init())
    if cmd == "update":
        raise SystemExit(update())
    raise SystemExit(__doc__)
