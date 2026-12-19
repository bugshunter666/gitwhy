import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from contextlib import redirect_stdout

from gitwhy.checks import explain
from gitwhy.cli import main


def git(cwd, *args):
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com",
        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
    })
    return subprocess.run(["git", *args], cwd=cwd, env=env, check=True,
                          capture_output=True, text=True).stdout


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class Repo:
    def __init__(self):
        self.dir = tempfile.mkdtemp(prefix="gitwhy-test-")
        git(self.dir, "init", "-q", "-b", "main")
        write(os.path.join(self.dir, "tracked.txt"), "one\n")
        git(self.dir, "add", ".")
        git(self.dir, "commit", "-qm", "init")

    def path(self, *parts):
        return os.path.join(self.dir, *parts)

    def cleanup(self):
        shutil.rmtree(self.dir, ignore_errors=True)


class Checks(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()

    def tearDown(self):
        self.repo.cleanup()

    def test_tracked_and_clean(self):
        self.assertEqual(explain(self.repo.path("tracked.txt")).code, "tracked-clean")

    def test_tracked_with_changes(self):
        write(self.repo.path("tracked.txt"), "two\n")
        self.assertEqual(explain(self.repo.path("tracked.txt")).code, "tracked-with-changes")

    def test_untracked(self):
        write(self.repo.path("new.txt"), "x")
        f = explain(self.repo.path("new.txt"))
        self.assertEqual(f.code, "untracked")
        self.assertIn("git add", " ".join(f.fix))

    def test_ignored_names_file_line_and_pattern(self):
        write(self.repo.path(".gitignore"), "*.log\n")
        write(self.repo.path("app.log"), "x")
        f = explain(self.repo.path("app.log"))
        self.assertEqual(f.code, "ignored")
        self.assertIn(".gitignore", f.cause)
        self.assertIn("line 1", f.cause)
        self.assertIn("*.log", f.cause)
        self.assertIn(":1: *.log", f.evidence[0])

    def test_ignored_by_parent_gitignore_names_the_parent_file(self):
        write(self.repo.path("sub/.gitignore"), "*.tmp\n")
        write(self.repo.path("sub/notes.tmp"), "x")
        f = explain(self.repo.path("sub/notes.tmp"))
        self.assertEqual(f.code, "ignored")
        self.assertIn(os.path.join(self.repo.dir, "sub", ".gitignore"), f.cause)

    def test_negation_rule_is_named(self):
        write(self.repo.path(".gitignore"), "*.log\n!keep.log\n")
        write(self.repo.path("keep.log"), "x")
        f = explain(self.repo.path("keep.log"))
        self.assertEqual(f.code, "negation-rule")
        self.assertIn("!keep.log", f.cause)
        self.assertIn("line 2", f.cause)
        self.assertTrue(any("ignore rule, overridden" in e for e in f.evidence))

    def test_assume_unchanged(self):
        git(self.repo.dir, "update-index", "--assume-unchanged", "tracked.txt")
        write(self.repo.path("tracked.txt"), "two\n")
        self.assertEqual(explain(self.repo.path("tracked.txt")).code, "assume-unchanged")

    def test_skip_worktree(self):
        git(self.repo.dir, "update-index", "--skip-worktree", "tracked.txt")
        self.assertEqual(explain(self.repo.path("tracked.txt")).code, "skip-worktree")

    def test_status_hides_untracked(self):
        git(self.repo.dir, "config", "status.showUntrackedFiles", "no")
        write(self.repo.path("hidden.txt"), "x")
        self.assertEqual(explain(self.repo.path("hidden.txt")).code, "status-hides-untracked")

    def test_nested_repo(self):
        os.makedirs(self.repo.path("nested"), exist_ok=True)
        git(self.repo.path("nested"), "init", "-q")
        write(self.repo.path("nested/file.txt"), "x")
        f = explain(self.repo.path("nested/file.txt"), cwd=self.repo.dir)
        self.assertEqual(f.code, "nested-repo")
        self.assertIn("nested", f.cause)

    def test_inside_git_dir(self):
        self.assertEqual(explain(self.repo.path(".git/config")).code, "inside-git-dir")

    def test_not_a_repo(self):
        outside = tempfile.mkdtemp(prefix="gitwhy-outside-")
        try:
            write(os.path.join(outside, "x.txt"), "x")
            self.assertEqual(explain(os.path.join(outside, "x.txt")).code, "not-a-repo")
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    def test_missing_path(self):
        self.assertEqual(explain(self.repo.path("nope.txt")).code, "missing")


class Output(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()

    def tearDown(self):
        self.repo.cleanup()

    def test_render_puts_cause_before_fix_and_proof(self):
        write(self.repo.path(".gitignore"), "*.log\n")
        write(self.repo.path("app.log"), "x")
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main([self.repo.path("app.log")])
        out = buf.getvalue()
        self.assertEqual(code, 1)
        self.assertLess(out.index("CAUSE"), out.index("FIX"))
        self.assertLess(out.index("FIX"), out.index("PROOF"))
        self.assertIn(".gitignore", out)

    def test_json_shape(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            main([self.repo.path("tracked.txt"), "--json"])
        payload = json.loads(buf.getvalue())
        for key in ("tool", "version", "path", "repo", "code", "cause", "fix", "proof"):
            self.assertIn(key, payload)
        self.assertEqual(payload["code"], "tracked-clean")

    def test_clean_exits_zero(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.assertEqual(main([self.repo.path("tracked.txt")]), 0)


class ExitCodeTests(unittest.TestCase):
    def test_bad_flag_exits_three(self):
        import contextlib
        import io
        with self.assertRaises(SystemExit) as caught:
            with contextlib.redirect_stderr(io.StringIO()):
                main(["--nonsense-flag"])
        self.assertEqual(caught.exception.code, 3)


if __name__ == "__main__":
    unittest.main()
