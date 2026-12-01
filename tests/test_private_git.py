import os
import subprocess
import tempfile
import unittest
from pathlib import Path

SETUP = Path(__file__).resolve().parents[1] / "scripts" / "init-private-git.sh"


@unittest.skipUnless(os.name == "posix", "private Git setup requires a POSIX shell")
class PrivateGitTests(unittest.TestCase):
    def test_remote_rejects_main_updates_branch_rewinds_and_deletions(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "source"
            private = Path(root) / "private.git"

            def git(*args, check=True):
                return subprocess.run(
                    ["git", "-C", source, *args],
                    check=check,
                    capture_output=True,
                    text=True,
                )

            source.mkdir()
            git("init", "--initial-branch=main")
            git("config", "user.email", "fixture@example.test")
            git("config", "user.name", "Synthetic Git fixture")
            git("commit", "--allow-empty", "-m", "base")
            subprocess.run(
                [SETUP, private], cwd=source, check=True, capture_output=True
            )
            self.assertEqual(private.stat().st_mode & 0o777, 0o700)

            git("commit", "--allow-empty", "-m", "task")
            result = git("push", private, "main:main", check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Direct pushes to private main are disabled", result.stderr)
            git("push", private, "main:refs/heads/work/task")

            result = git(
                "push", "--force", private, "HEAD^:refs/heads/work/task", check=False
            )
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("non-fast-forward", result.stderr)
            result = git("push", private, ":refs/heads/work/task", check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("deletion prohibited", result.stderr)
