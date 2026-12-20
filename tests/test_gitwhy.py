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


class Origins(unittest.TestCase):
    """Which ignore file decided it, and the pattern rules that decide matches.

    Mutation testing found these unguarded: the suites checked that a path was
    ignored, never which file won when a global ignore file and a repository
    exclude file both existed, and never the pattern forms that must not match.
    """

    def setUp(self):
        self.repo = Repo()
        self.home = tempfile.mkdtemp(prefix="gitwhy-home-")
        self.global_ignore = os.path.join(self.home, "ignore")
        write(self.global_ignore, "*.log\n")
        self.config = os.path.join(self.home, "gitconfig")
        write(self.config, f"[core]\n\texcludesFile = {self.global_ignore}\n")
        self.saved = os.environ.get("GIT_CONFIG_GLOBAL")
        os.environ["GIT_CONFIG_GLOBAL"] = self.config

    def tearDown(self):
        if self.saved is None:
            os.environ.pop("GIT_CONFIG_GLOBAL", None)
        else:
            os.environ["GIT_CONFIG_GLOBAL"] = self.saved
        self.repo.cleanup()
        shutil.rmtree(self.home, ignore_errors=True)

    def test_a_global_ignore_file_is_named_as_the_origin(self):
        from gitwhy.checks import rule_origin
        self.assertEqual(rule_origin(self.repo.dir, self.global_ignore), "global gitignore")

    def test_an_expanduser_path_still_matches_the_global_file(self):
        from gitwhy.checks import rule_origin
        with open(self.config, "w", encoding="utf-8") as fh:
            fh.write("[core]\n\texcludesFile = ~/ignore\n")
        saved = os.environ.get("HOME")
        os.environ["HOME"] = self.home
        try:
            self.assertEqual(rule_origin(self.repo.dir, self.global_ignore), "global gitignore")
        finally:
            if saved is None:
                os.environ.pop("HOME", None)
            else:
                os.environ["HOME"] = saved

    def test_the_repository_exclude_file_is_named_as_the_origin(self):
        from gitwhy.checks import rule_origin
        self.assertEqual(rule_origin(self.repo.dir, ".git/info/exclude"), "repository exclude file")

    def test_a_plain_gitignore_is_the_fallback_origin(self):
        from gitwhy.checks import rule_origin
        self.assertEqual(rule_origin(self.repo.dir, ".gitignore"), ".gitignore")

    def test_comment_negation_and_empty_patterns_never_match(self):
        from gitwhy.checks import _pattern_matches
        self.assertFalse(_pattern_matches("# comment", "x.txt"))
        self.assertFalse(_pattern_matches("!keep.txt", "keep.txt"))
        self.assertFalse(_pattern_matches("", "x.txt"))
        self.assertFalse(_pattern_matches("   ", "x.txt"))
        self.assertFalse(_pattern_matches("/", "x.txt"))

    def test_a_trailing_slash_is_stripped_before_matching(self):
        from gitwhy.checks import _pattern_matches
        self.assertTrue(_pattern_matches("build/", "build"))
        self.assertFalse(_pattern_matches("build/", "out.o"))

    def test_an_anchored_pattern_only_matches_from_the_root(self):
        from gitwhy.checks import _pattern_matches
        self.assertTrue(_pattern_matches("/top.txt", "top.txt"))
        self.assertFalse(_pattern_matches("/top.txt", "sub/top.txt"))

    def test_a_bare_name_matches_at_any_depth(self):
        from gitwhy.checks import _pattern_matches
        self.assertTrue(_pattern_matches("*.log", "deep/nested/a.log"))

    def test_the_matching_rule_is_reported_with_its_real_line_number(self):
        from gitwhy.checks import find_ignoring_rule
        write(self.repo.path(".gitignore"), "first\n*.log\nlast\n")
        number, text = find_ignoring_rule(self.repo.dir, ".gitignore", "a.log")
        self.assertEqual((number, text), ("2", "*.log"))

    def test_the_last_matching_rule_wins(self):
        from gitwhy.checks import find_ignoring_rule
        write(self.repo.path(".gitignore"), "*.log\n!keep.log\n*.log\n")
        number, text = find_ignoring_rule(self.repo.dir, ".gitignore", "a.log")
        self.assertEqual((number, text), ("3", "*.log"))


class RepositoryShapes(unittest.TestCase):
    def setUp(self):
        self.repo = Repo()

    def tearDown(self):
        self.repo.cleanup()

    def test_a_nested_repository_is_found(self):
        from gitwhy.checks import nested_repo
        inner = self.repo.path("inner")
        os.makedirs(inner, exist_ok=True)
        git(inner, "init", "-q")
        self.assertEqual(nested_repo(self.repo.dir, "inner/file.txt"), "inner")

    def test_a_plain_directory_has_no_nested_repository(self):
        from gitwhy.checks import nested_repo
        os.makedirs(self.repo.path("plain"), exist_ok=True)
        self.assertIsNone(nested_repo(self.repo.dir, "plain/file.txt"))

    def test_the_root_itself_is_not_reported_as_nested(self):
        from gitwhy.checks import nested_repo
        self.assertIsNone(nested_repo(self.repo.dir, "tracked.txt"))

    def test_sparse_checkout_is_none_when_it_is_off(self):
        from gitwhy.checks import sparse_checkout
        self.assertIsNone(sparse_checkout(self.repo.dir))

    def test_sparse_checkout_is_none_outside_a_repository(self):
        from gitwhy.checks import sparse_checkout
        outside = tempfile.mkdtemp(prefix="gitwhy-plain-")
        try:
            self.assertIsNone(sparse_checkout(outside))
        finally:
            shutil.rmtree(outside, ignore_errors=True)

    def test_sparse_checkout_lists_the_paths_when_it_is_on(self):
        from gitwhy.checks import sparse_checkout
        git(self.repo.dir, "sparse-checkout", "set", "--cone", ".")
        listed = sparse_checkout(self.repo.dir)
        self.assertIsInstance(listed, list)

    def test_the_exact_name_is_not_a_case_variant(self):
        from gitwhy.checks import case_variant
        self.assertIsNone(case_variant(self.repo.dir, "tracked.txt"))

    def test_an_untracked_name_is_not_a_case_variant(self):
        from gitwhy.checks import case_variant
        self.assertIsNone(case_variant(self.repo.dir, "not-here.txt"))


class ConfidenceOutput(unittest.TestCase):
    def test_high_confidence_prints_no_confidence_line(self):
        from gitwhy.checks import Finding
        from gitwhy.cli import render
        finding = Finding(code="x", cause="because", confidence="high")
        self.assertNotIn("Confidence:", render("a.txt", "/repo", finding))

    def test_low_confidence_prints_it(self):
        from gitwhy.checks import Finding
        from gitwhy.cli import render
        finding = Finding(code="x", cause="because", confidence="low")
        self.assertIn("Confidence: low", render("a.txt", "/repo", finding))
