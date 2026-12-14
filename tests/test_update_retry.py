"""Tests for update.py catching up corpora that are out of step with the root pin. Local repositories only, no network.

Run: python3 -m unittest discover -s tests -v
"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import update  # noqa: E402

ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
      "-c", "protocol.file.allow=always", "-c", "init.defaultBranch=main"]
A = "united-states/federal/cfr"
B = "united-states/california/acts"
C = "united-states/connecticut/caselaw"  # case law is never checked out unless a name asks for it

# A stand-in for upstream tools/countries.py: `add NAME...` checks out the corpora under those names that are not
# already here, case law only when a name mentions it, and reports a failed corpus the way the real script does.
COUNTRIES = r'''import subprocess, sys
from pathlib import Path
names = [a for a in sys.argv[2:] if a != "--no-files"]
out = subprocess.run(["git", "config", "-f", ".gitmodules", "--get-regexp", r"^submodule\..*\.path$"],
                     capture_output=True, encoding="utf-8").stdout.splitlines()
paths = [l.split(" ", 1)[1] for l in out if " " in l]
want = [p for p in paths if any(p.startswith(n) for n in names)
        and ("caselaw" not in p or any("caselaw" in n for n in names)) and not Path(p, ".git").exists()]
failed = 0
for p in want:
    done = subprocess.run(["git", "-c", "protocol.file.allow=always", "submodule", "update", "--init", "--", p],
                          capture_output=True, encoding="utf-8")
    if done.returncode:
        failed += 1
        sys.stderr.write(done.stderr)
        print(f"Could not check out {p}: see git's message above (often the network: try again).", file=sys.stderr)
if failed and failed == len(want):
    raise SystemExit(1)
'''


def run(*args, cwd=None):
    done = subprocess.run(["git", *ID, *args], cwd=cwd, capture_output=True, encoding="utf-8")
    if done.returncode:
        raise AssertionError(f"git {args} failed: {done.stderr}")
    return done.stdout.strip()


def commit_file(repo, name, text, msg):
    Path(repo, name).parent.mkdir(parents=True, exist_ok=True)
    Path(repo, name).write_text(text)
    run("add", "-A", cwd=repo)
    run("commit", "-q", "-m", msg, cwd=repo)
    return run("rev-parse", "HEAD", cwd=repo)


class CatchUpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        t = Path(self.tmp.name)
        self.up = t / "upstream"
        self.clone = t / "data" / "global-law"
        self.corpus = {p: t / "corpora" / p.replace("/", "_") for p in (A, B, C)}
        self.pins = {}
        self.n = 0
        self.up.mkdir()
        run("init", "-q", "-b", "main", cwd=self.up)
        mods = ""
        for path, repo in self.corpus.items():
            repo.mkdir(parents=True)
            run("init", "-q", "-b", "main", cwd=repo)
            self.pins[path] = commit_file(repo, "README.md", f"{path} 0\n", "corpus 0")
            mods += f'[submodule "{path}"]\n\tpath = {path}\n\turl = {repo}\n'
        Path(self.up, ".gitmodules").write_text(mods)
        Path(self.up, "tools").mkdir()
        Path(self.up, "tools", "countries.py").write_text(COUNTRIES)
        run("add", ".gitmodules", "tools", cwd=self.up)
        for path, sha in self.pins.items():
            run("update-index", "--add", "--cacheinfo", f"160000,{sha},{path}", cwd=self.up)
        run("commit", "-q", "-m", "upstream 0", cwd=self.up)
        patches = {
            "CLONE": self.clone, "OVERLAYS": {}, "JURIS": ["united-states"], "EXTRA": [], "NO_FILES": [],
            "GIT": ["git", "-c", "core.hooksPath=/dev/null", "-c", "protocol.file.allow=always", "-c", "safe.directory=*"],
        }
        for name, value in patches.items():
            patcher = mock.patch.object(update, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.clone.parent.mkdir()

    def clone_root(self, init=(A, B)):
        """A checkout like the container's: the root cloned, then the chosen corpora (not the case law) checked out."""
        run("clone", "-q", str(self.up), str(self.clone))
        if init:
            run("submodule", "update", "--init", "--", *init, cwd=self.clone)

    def move(self, path):
        """The corpus repo gets a new commit and upstream pins it (the root commit upstream moves too)."""
        self.n += 1
        self.pins[path] = commit_file(self.corpus[path], "README.md", f"{path} {self.n}\n", f"corpus {self.n}")
        run("update-index", "--cacheinfo", f"160000,{self.pins[path]},{path}", cwd=self.up)
        run("commit", "-q", "-m", f"upstream {self.n}", cwd=self.up)
        return self.pins[path]

    def sub_head(self, path):
        return run("rev-parse", "HEAD", cwd=self.clone / path)

    def flag(self, path):
        done = subprocess.run(["git", "submodule", "status", "--", path], cwd=self.clone, capture_output=True,
                              encoding="utf-8")
        return done.stdout[:1]  # " " current, "+" at another commit, "-" not checked out, "U" conflict

    def hide(self, path):
        self.corpus[path].rename(str(self.corpus[path]) + ".gone")

    def unhide(self, path):
        Path(str(self.corpus[path]) + ".gone").rename(self.corpus[path])

    def test_all_current_returns_0(self):
        self.clone_root()
        before = run("rev-parse", "HEAD", cwd=self.clone)
        self.assertEqual(update.update(), 0)
        self.assertEqual(run("rev-parse", "HEAD", cwd=self.clone), before)
        self.assertEqual(self.sub_head(A), self.pins[A])
        self.assertEqual(self.flag(C), "-")  # case law nobody asked for stays out and is not an error

    def test_root_unchanged_but_submodule_behind_is_advanced(self):
        self.clone_root()
        new = self.move(A)
        run("pull", "-q", cwd=self.clone)  # the root reached upstream, its corpora did not: what a failed run leaves
        self.assertEqual(self.flag(A), "+")
        self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(A), new)
        self.assertEqual(self.flag(A), " ")
        self.assertEqual(update.update(), 0)

    def test_partial_failure_then_later_run_recovers(self):
        self.clone_root()
        new_a, new_b = self.move(A), self.move(B)
        self.hide(B)  # the second corpus cannot be fetched during the first run
        self.assertEqual(update.update(), 10)  # the root and A moved: restart the server
        self.assertEqual(self.sub_head(A), new_a)
        self.assertEqual(self.flag(B), "+")
        # The root now equals upstream. This run used to report "root unchanged" and return 0 forever.
        self.assertEqual(update.update(), 1)
        self.assertEqual(self.flag(B), "+")
        self.unhide(B)
        self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(B), new_b)
        self.assertEqual(update.update(), 0)

    def test_failure_with_nothing_advanced_returns_1_then_recovers(self):
        self.clone_root()
        new = self.move(A)
        self.hide(A)
        run("pull", "-q", "--no-recurse-submodules", cwd=self.clone)  # the earlier failed run had already moved the root
        self.assertEqual(update.update(), 1)
        self.assertEqual(update.update(), 1)
        self.unhide(A)
        self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(A), new)

    def test_never_initialized_corpus_is_retried(self):
        self.clone_root(init=(A,))  # B was never initialized: `git submodule status` shows "-"
        self.assertEqual(self.flag(B), "-")
        self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(B), self.pins[B])
        self.assertEqual(self.flag(C), "-")
        self.assertEqual(update.update(), 0)

    def test_narrow_name_does_not_retry_unrelated_uninitialized_corpus(self):
        # The scan is scoped to the top folder (united-states), but only united-states/federal is configured.
        self.clone_root(init=(A,))
        with mock.patch.object(update, "JURIS", ["united-states/federal"]):
            self.assertEqual(update.out_of_step(update.top_dirs()), {})
            self.assertEqual(update.update(), 0)  # B is not served here, so it is not an error
        self.assertEqual(self.flag(B), "-")

    def test_narrow_name_still_retries_its_own_uninitialized_corpus(self):
        self.clone_root(init=(A,))
        with mock.patch.object(update, "JURIS", ["united-states/california"]):
            self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(B), self.pins[B])
        self.assertEqual(self.flag(C), "-")

    def test_wanted_follows_the_names(self):
        with mock.patch.object(update, "JURIS", ["united-states/federal", "california"]):
            self.assertTrue(update.wanted(A))
            self.assertTrue(update.wanted(B))  # a state by its own folder name
            self.assertFalse(update.wanted("united-states/connecticut/acts"))
            self.assertFalse(update.wanted(C))
        with mock.patch.object(update, "JURIS", ["united-states"]), \
                mock.patch.object(update, "EXTRA", [C]):
            self.assertTrue(update.wanted(B))
            self.assertTrue(update.wanted(C))
            self.assertFalse(update.wanted("united-states/california/caselaw"))
        with mock.patch.object(update, "JURIS", ["united-states"]), \
                mock.patch.object(update, "EXTRA", ["united-states/caselaw"]):
            self.assertTrue(update.wanted("united-states/california/caselaw"))
        with mock.patch.object(update, "JURIS", ["united-states"]), \
                mock.patch.object(update, "NO_FILES", ["united-states/connecticut/acts"]):
            self.assertFalse(update.wanted(C))  # a name that does not ask for case law does not take it in

    def test_case_law_named_through_jurisdictions_is_wanted_and_retried(self):
        with mock.patch.object(update, "JURIS", ["united-states", C]):
            self.assertTrue(update.wanted(C))
        with mock.patch.object(update, "JURIS", ["united-states", "united-states/caselaw"]):
            self.assertTrue(update.wanted(C))
        with mock.patch.object(update, "JURIS", ["united-states"]):
            self.assertFalse(update.wanted(C))
        self.clone_root(init=(A, B))
        with mock.patch.object(update, "JURIS", ["united-states", C]):
            self.assertEqual(update.out_of_step(update.top_dirs()).get(C), "-")
            self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(C), self.pins[C])

    def test_never_initialized_corpus_that_cannot_be_fetched_returns_1(self):
        self.clone_root(init=(A,))
        self.hide(B)
        self.assertEqual(update.update(), 1)
        self.unhide(B)
        self.assertEqual(update.update(), 10)
        self.assertEqual(self.sub_head(B), self.pins[B])


if __name__ == "__main__":
    unittest.main()
