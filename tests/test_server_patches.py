"""SERVER_PATCHES: local patches to upstream's own files, kept across updates. Local repositories only."""
import unittest
from pathlib import Path

import test_update
from test_update import OVERLAY_PATH, commit_file, run

_Base = test_update.OverlayTest  # not imported by name: its own tests would run twice

OLD, NEW = "A = 1\nB = 2\nC = 3\n", "A = 1\nB = 20\nC = 3\n"


class ServerPatches(unittest.TestCase):
    load, head, gitlinks = _Base.load, _Base.head, _Base.gitlinks

    def setUp(self):
        _Base.setUp(self)
        self.up_sha = commit_file(self.up, "tools/server.py", OLD, "upstream tools")
        run("fetch", "-q", "origin", "main", cwd=self.clone)
        run("reset", "-q", "--hard", "origin/main", cwd=self.clone)
        self.patches = Path(self.tmp.name) / "patches"
        self.patches.mkdir()
        self.patch("B = 20")
        self.env["SERVER_PATCHES"] = str(self.patches)

    def tearDown(self):
        self.tmp.cleanup()

    def patch(self, line):
        (self.patches / "01.patch").write_text(
            "diff --git a/tools/server.py b/tools/server.py\n--- a/tools/server.py\n+++ b/tools/server.py\n"
            f"@@ -1,3 +1,3 @@\n A = 1\n-B = 2\n+{line}\n C = 3\n")

    def served(self):
        return (self.clone / "tools/server.py").read_text()

    def test_patch_and_overlay_share_one_commit(self):
        self.load().apply_overlay()
        self.assertEqual(self.served(), NEW)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)
        self.assertEqual(run("rev-parse", "HEAD^", cwd=self.clone), self.up_sha)

    def test_unchanged_patch_makes_no_new_commit(self):
        self.load().apply_overlay()
        before = self.head()
        self.load().apply_overlay()
        self.assertEqual(self.head(), before)

    def test_patch_survives_an_upstream_move(self):
        self.load().apply_overlay()
        commit_file(self.up, "other.txt", "x\n", "upstream 3")
        self.assertEqual(self.load().update(), 10)
        self.assertEqual(self.served(), NEW)
        self.assertTrue((self.clone / "other.txt").exists())

    def test_patch_that_no_longer_fits_serves_upstream(self):
        self.load().apply_overlay()
        changed = "A = 1\nB = 5\nC = 3\n"
        commit_file(self.up, "tools/server.py", changed, "upstream rewrote the line")
        self.assertEqual(self.load().update(), 10)
        self.assertEqual(self.served(), changed)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)
        before = self.head()
        self.load().update()
        self.assertEqual(self.head(), before)  # refused once, not rebuilt at every update

    def test_patch_that_breaks_python_is_taken_back_out(self):
        self.patch("B = (")
        self.load().apply_overlay()
        self.assertEqual(self.served(), OLD)
        self.assertEqual(self.gitlinks()[OVERLAY_PATH], self.corpus_sha)

    def test_removing_the_patch_restores_upstream(self):
        self.load().apply_overlay()
        (self.patches / "01.patch").unlink()
        self.assertEqual(self.load().update(), 10)
        self.assertEqual(self.served(), OLD)

    def test_patches_without_overlays(self):
        self.load(OVERLAY_CORPORA="").apply_overlay()
        self.assertEqual(self.served(), NEW)


if __name__ == "__main__":
    unittest.main()
