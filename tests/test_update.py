"""Tests for update.py with local repositories only (no network). Run: python3 -m unittest discover -s tests -v"""
import importlib
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent.parent
OVERLAY_PATH = "united-states/federal/sentencing-guidelines"
ID = ["-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false",
      "-c", "protocol.file.allow=always", "-c", "init.defaultBranch=main"]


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


class OverlayTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.corpus = t / "corpus"       # the overlay corpus repo (working repo; HEAD is what ls-remote reads)
        self.sub = t / "sub"             # a corpus upstream lists
        self.up = t / "upstream"         # upstream root
        self.clone = t / "data" / "global-law"
        for r in (self.corpus, self.sub, self.up):
            r.mkdir()
            run("init", "-q", "-b", "main", cwd=r)
        self.corpus_sha = commit_file(self.corpus, "README.md", "ussg\n", "corpus 1")
        commit_file(self.sub, "README.md", "sub\n", "sub 1")
        run("submodule", "add", "-q", str(self.sub), "united-states/federal/code", cwd=self.up)
        self.up_sha = commit_file(self.up, "manifest.json", "{}\n", "upstream 1")
        self.clone.parent.mkdir()
        run("clone", "-q", str(self.up), str(self.clone))
        run("submodule", "update", "--init", "-q", "--", "united-states/federal/code", cwd=self.clone)
        self.env = {"GLOBAL_LAW_DIR": str(self.clone), "GLOBAL_LAW_UPSTREAM": str(self.up),
                    "GLOBAL_LAW_ALLOW_FILE_PROTOCOL": "1", "JURISDICTIONS": "united-states",
                    "OVERLAY_CORPORA": f"{OVERLAY_PATH}={self.corpus}"}

    def tearDown(self):
        self.tmp.cleanup()

    def load(self, **over):
        env = {**self.env, **over}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            sys.path.insert(0, str(HERE))
            sys.modules.pop("update", None)
            return importlib.import_module("update")
        finally:
            sys.path.remove(str(HERE))
            for k, v in saved.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v

    def head(self):
        return run("rev-parse", "HEAD", cwd=self.clone)

    def gitlinks(self):
        out = run("ls-tree", "-r", "-d", "HEAD", cwd=self.clone)
        return {l.split("\t")[1]: l.split()[2] for l in out.splitlines() if l.split()[1] == "commit"}

    def modules(self):
        return run("show", "HEAD:.gitmodules", cwd=self.clone)

    def overlay(self, up=None):
        up = up or self.load()
        up.apply_overlay()
        return up

    def test_overlay_commit_has_gitlink_and_gitmodules(self):
        self.overlay()
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)
        self.assertIn(f'[submodule "{OVERLAY_PATH}"]', self.modules())
        self.assertIn(f"url = {self.corpus}", self.modules())
        self.assertIn("united-states/federal/code", self.modules())  # upstream block kept
        self.assertEqual(run("rev-parse", "HEAD^", cwd=self.clone), self.up_sha)
        self.assertIn(f"Overlay-base: {self.up_sha}", run("log", "-1", "--format=%B", cwd=self.clone))
        self.assertTrue((self.clone / OVERLAY_PATH / "README.md").exists())

    def test_unchanged_upstream_returns_0(self):
        up = self.overlay()
        before = self.head()
        self.assertEqual(up.update(), 0)
        self.assertEqual(self.head(), before)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)

    def test_upstream_move_returns_10_and_keeps_overlay(self):
        up = self.overlay()
        new = commit_file(self.up, "manifest.json", '{"a": 1}\n', "upstream 2")
        self.assertEqual(up.update(), 10)
        self.assertEqual(run("rev-parse", "HEAD^", cwd=self.clone), new)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)
        self.assertIn(OVERLAY_PATH, self.modules())
        self.assertEqual(up.update(), 0)

    def test_overlay_repo_move_returns_10_and_updates_gitlink(self):
        up = self.overlay()
        new = commit_file(self.corpus, "README.md", "ussg 2\n", "corpus 2")
        self.assertEqual(up.update(), 10)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], new)
        self.assertEqual(run("rev-parse", "HEAD^", cwd=self.clone), self.up_sha)
        self.assertEqual((self.clone / OVERLAY_PATH / "README.md").read_text(), "ussg 2\n")

    def test_unreachable_overlay_keeps_previous_pin(self):
        up = self.overlay()
        os.rename(self.corpus, str(self.corpus) + ".gone")
        self.assertEqual(up.update(), 0)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)

    def test_empty_overlay_list_leaves_no_overlay(self):
        up = self.load(OVERLAY_CORPORA="")
        up.apply_overlay()
        self.assertEqual(self.head(), self.up_sha)
        self.assertNotIn(OVERLAY_PATH, self.gitlinks())
        self.assertEqual(up.update(), 0)

    def test_upstream_listing_the_path_skips_overlay(self):
        run("submodule", "add", "-q", str(self.sub), OVERLAY_PATH, cwd=self.up)
        commit_file(self.up, "manifest.json", '{"b": 1}\n', "upstream lists it")
        run("pull", "-q", cwd=self.clone)
        up = self.load()
        up.apply_overlay()
        self.assertEqual(self.head(), run("rev-parse", "main", cwd=self.up))
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], run("rev-parse", "HEAD:" + OVERLAY_PATH, cwd=self.up))
        self.assertNotIn(str(self.corpus), self.modules())

    def lose_checkout(self):
        """Leave the overlay corpus recorded in the root but never checked out (`-` in submodule status), as after a
        failed checkout."""
        run("submodule", "deinit", "-f", "--", OVERLAY_PATH, cwd=self.clone)
        shutil.rmtree(self.clone / ".git" / "modules" / OVERLAY_PATH, ignore_errors=True)
        self.assertEqual(run("submodule", "status", "--", OVERLAY_PATH, cwd=self.clone)[:1], "-")

    def test_failed_overlay_checkout_is_not_reported_as_success(self):
        up = self.overlay()
        self.lose_checkout()
        gone = str(self.corpus) + ".gone"
        os.rename(self.corpus, gone)
        self.assertEqual(up.update(), 1)  # not 0: the corpus is missing
        self.assertEqual(up.out_of_step(["united-states"]), {OVERLAY_PATH: "-"})
        os.rename(gone, self.corpus)
        self.assertEqual(up.update(), 10)  # the retry restores it and asks for a restart
        self.assertTrue((self.clone / OVERLAY_PATH / "README.md").exists())
        self.assertEqual(up.update(), 0)

    def test_checkout_overlay_returns_the_paths_that_failed(self):
        up = self.load()
        up.build_overlay(self.up_sha, {OVERLAY_PATH: self.corpus_sha})
        os.rename(self.corpus, str(self.corpus) + ".gone")
        self.assertEqual(up.checkout_overlay({OVERLAY_PATH: self.corpus_sha}), [OVERLAY_PATH])

    def test_init_fails_when_the_overlay_cannot_be_checked_out(self):
        up = self.load()
        up.countries = lambda *args: None  # the fixture upstream has no tools/countries.py
        up.remote_head = lambda url: self.corpus_sha  # the pin is readable, the clone is not
        os.rename(self.corpus, str(self.corpus) + ".gone")
        with self.assertRaises(SystemExit) as raised:
            up.init()
        self.assertIn(OVERLAY_PATH, str(raised.exception))
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)  # recorded, not on disk
        self.assertEqual(up.out_of_step(["united-states"]), {OVERLAY_PATH: "-"})

    def test_init_retries_an_uninitialized_overlay_when_the_commit_needs_no_change(self):
        up = self.load()
        up.countries = lambda *args: None
        up.remote_head = lambda url: self.corpus_sha
        os.rename(self.corpus, str(self.corpus) + ".gone")
        with self.assertRaises(SystemExit):
            up.init()
        os.rename(str(self.corpus) + ".gone", self.corpus)
        self.assertEqual(up.init(), 0)  # the overlay commit already matches: only the checkout is retried
        self.assertTrue((self.clone / OVERLAY_PATH / "README.md").exists())
        self.assertEqual(up.out_of_step(["united-states"]), {})

    def test_malformed_entry_ignored(self):
        up = self.load(OVERLAY_CORPORA="nonsense a=b")
        self.assertEqual(up.OVERLAYS, {"a": "b"})


if __name__ == "__main__":
    unittest.main()
