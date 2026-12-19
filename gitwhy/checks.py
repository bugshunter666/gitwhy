"""Work out what git is doing with one path, and why."""

from __future__ import annotations

import fnmatch
import os
import subprocess
from dataclasses import dataclass, field
from typing import List, Optional, Tuple


@dataclass
class Finding:
    code: str
    cause: str
    fix: List[str] = field(default_factory=list)
    evidence: List[str] = field(default_factory=list)
    confidence: str = "high"


def git(args: List[str], cwd: str) -> Tuple[int, str]:
    try:
        proc = subprocess.run(
            ["git"] + args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, errors="replace",
        )
    except FileNotFoundError:
        return 127, ""
    return proc.returncode, proc.stdout


def repo_root(path: str) -> Optional[str]:
    start = path if os.path.isdir(path) else os.path.dirname(path) or "."
    rc, out = git(["rev-parse", "--show-toplevel"], start)
    if rc != 0 or not out.strip():
        return None
    return out.strip()


def rel_path(root: str, path: str) -> str:
    return os.path.relpath(os.path.abspath(path), root).replace(os.sep, "/")


def is_tracked(root: str, rel: str) -> bool:
    rc, _ = git(["ls-files", "--error-unmatch", "--", rel], root)
    return rc == 0


def index_flag(root: str, rel: str) -> Optional[str]:
    rc, out = git(["ls-files", "-v", "--", rel], root)
    if rc != 0 or not out.strip():
        return None
    return out.split()[0]


def ignore_rule(root: str, rel: str) -> Optional[Tuple[str, str, str, str]]:
    """Return (source, line, pattern, raw) for the rule that ignores this path."""
    rc, out = git(["check-ignore", "-v", "--no-index", "--", rel], root)
    if rc != 0 or not out.strip():
        return None
    raw = out.strip().splitlines()[0]
    head = raw.split("\t")[0]
    bits = head.split(":", 2)
    if len(bits) < 3:
        return (head, "", "", raw)
    if bits[2].startswith("!"):
        # The last matching rule is a negation, so the path is not ignored.
        return None
    return (bits[0], bits[1], bits[2], raw)


def rule_origin(root: str, source: str) -> str:
    if "/.git/" in source or source.startswith(".git/"):
        return "repository exclude file"
    rc, cfg = git(["config", "--get", "core.excludesFile"], root)
    if rc == 0 and cfg.strip():
        if os.path.abspath(os.path.expanduser(cfg.strip())) == os.path.abspath(source):
            return "global gitignore"
    return ".gitignore"


def _pattern_matches(pattern: str, rel: str) -> bool:
    p = pattern.strip()
    if not p or p.startswith("#") or p.startswith("!"):
        return False
    if p.endswith("/"):
        p = p[:-1]
    anchored = p.startswith("/")
    p = p.lstrip("/")
    if not p:
        return False
    if anchored or "/" in p:
        return fnmatch.fnmatch(rel, p) or fnmatch.fnmatch(rel, p + "/*")
    return fnmatch.fnmatch(os.path.basename(rel), p)


def find_ignoring_rule(root: str, source: str, rel: str) -> Optional[Tuple[str, str]]:
    """Look in one ignore file for the non-negated rule that would ignore this path."""
    path = source if os.path.isabs(source) else os.path.join(root, source)
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return None
    for number in range(len(lines), 0, -1):
        text = lines[number - 1].strip()
        if _pattern_matches(text, rel):
            return (str(number), text)
    return None


def matched_rules(root: str, rel: str) -> List[Tuple[str, str, str]]:
    """Every rule that matched, including negations (needs --non-matching)."""
    rc, out = git(["check-ignore", "-v", "--no-index", "--non-matching", "--", rel], root)
    if not out.strip():
        return []
    rules = []
    for line in out.splitlines():
        bits = line.split("\t")[0].split(":", 2)
        if len(bits) == 3:
            rules.append((bits[0], bits[1], bits[2]))
    return rules


def nested_repo(root: str, rel: str) -> Optional[str]:
    """Return the path of a nested repository between root and the target, if any."""
    current = os.path.dirname(os.path.join(root, rel))
    root = os.path.abspath(root)
    while os.path.abspath(current).startswith(root) and os.path.abspath(current) != root:
        if os.path.exists(os.path.join(current, ".git")):
            return os.path.relpath(current, root)
        current = os.path.dirname(current)
    return None


def submodule_entry(root: str, rel: str) -> Optional[str]:
    rc, out = git(["ls-files", "-s", "--", rel], root)
    if rc != 0 or not out.strip():
        return None
    for line in out.splitlines():
        parts = line.split()
        if len(parts) >= 2 and parts[0] == "160000":
            return line
    return None


def sparse_checkout(root: str) -> Optional[List[str]]:
    rc, out = git(["config", "--bool", "core.sparseCheckout"], root)
    if rc != 0 or out.strip() != "true":
        return None
    rc, listed = git(["sparse-checkout", "list"], root)
    return [x for x in listed.splitlines() if x.strip()] if rc == 0 else []


def case_variant(root: str, rel: str) -> Optional[str]:
    rc, out = git(["ls-files", "--", rel], root)
    if rc != 0 or not out.strip():
        return None
    for line in out.splitlines():
        if line.lower() == rel.lower() and line != rel:
            return line
    return None


def status_hides_untracked(root: str) -> Optional[str]:
    rc, out = git(["config", "--get", "status.showUntrackedFiles"], root)
    if rc == 0 and out.strip() == "no":
        return out.strip()
    return None


def explain(path: str, cwd: Optional[str] = None) -> Finding:
    cwd = cwd or os.getcwd()
    if not os.path.exists(path):
        return Finding(
            "missing",
            f"{path} does not exist on disk, so git has nothing to look at.",
            ["Check the path spelling, and whether the file is inside a directory that was not cloned."],
            [],
        )

    absp = os.path.abspath(path)
    abs_parts = absp.split(os.sep)
    if ".git" in abs_parts[:-1]:
        idx = abs_parts.index(".git")
        enclosing = os.sep.join(abs_parts[:idx]) or os.sep
        return Finding(
            "inside-git-dir",
            f"{path} is inside the .git directory of {enclosing}. Git never tracks anything "
            "in there, so this is not an ignore rule.",
            ["Look for the file in the working tree instead of .git."],
            [f".git directory: {os.path.join(enclosing, '.git')}"],
        )

    path_root = repo_root(path)
    if path_root is None:
        return Finding(
            "not-a-repo",
            "This path is not inside a git repository, so no git rule applies to it.",
            [
                "Run git rev-parse --show-toplevel in the directory you expect.",
                "If this is a subdirectory of another project, its own .git may be missing or deleted.",
            ],
            [],
        )

    cwd_root = repo_root(cwd) if os.path.isdir(cwd) else None
    if (cwd_root and os.path.abspath(cwd_root) != os.path.abspath(path_root)
            and os.path.abspath(path_root).startswith(os.path.abspath(cwd_root) + os.sep)):
        return Finding(
            "nested-repo",
            f"{path_root} is a separate repository inside {cwd_root}. The outer repo "
            "records only a pointer to it, never its files, so nothing inside it is "
            "tracked by the repo you are in.",
            [
                f"If it belongs here: back up and remove {path_root}/.git, then git add the files",
                f"If it stays separate: git submodule add <url> {path_root}",
            ],
            [f"nested repository: {path_root}/.git"],
        )

    root = path_root
    rel = rel_path(root, path)
    if rel.startswith(".."):
        return Finding("outside-repo", f"{path} is outside the repository at {root}.", [], [])

    parts = rel.split("/")
    if ".git" in parts[:-1] or rel == ".git":
        return Finding(
            "inside-git-dir",
            "This path is inside the .git directory, which git never tracks.",
            ["Look for the file in the working tree instead of .git."],
            [rel],
        )

    sub = submodule_entry(root, rel)
    if sub:
        return Finding(
            "submodule",
            "This path belongs to a submodule. The outer repo records only the commit the "
            "submodule points at, not its files.",
            [
                "git submodule update --init --recursive",
                "Changes inside it must be committed in the submodule, then the pointer committed here.",
            ],
            [sub],
        )

    tracked = is_tracked(root, rel)
    rule = ignore_rule(root, rel)

    if not tracked and rule:
        source, lineno, pattern, _raw = rule
        absolute = source if os.path.isabs(source) else os.path.abspath(os.path.join(root, source))
        where = rule_origin(root, source)
        cause = (f"The {where} at {absolute} line {lineno} matches with pattern "
                 f"{pattern}, so git skips this path.")
        fix = [
            f"Open {absolute} and look at line {lineno}.",
            "If the file should be tracked: git add -f " + rel + " (bypasses the ignore rule)",
            f"Or change that rule, then: git add {rel}",
        ]
        evidence = [f"{absolute}:{lineno}: {pattern}"]
        return Finding("ignored", cause, fix, evidence)

    flag = index_flag(root, rel) if tracked else None
    if flag in ("h", "S"):
        if flag == "h":
            return Finding(
                "assume-unchanged",
                "The file is tracked with the assume-unchanged bit set. Git is told to pretend "
                "it never changes, so edits do not show up.",
                [f"git update-index --no-assume-unchanged {rel}"],
                [f"ls-files -v reports: {flag} {rel}"],
            )
        return Finding(
            "skip-worktree",
            "The file is tracked with the skip-worktree bit set, which is what sparse checkout "
            "uses. Git ignores local changes to it.",
            [f"git update-index --no-skip-worktree {rel}"],
            [f"ls-files -v reports: {flag} {rel}"],
        )

    sparse = sparse_checkout(root)
    if sparse is not None and not tracked:
        return Finding(
            "sparse-checkout",
            "Sparse checkout is on and this path is outside the checked-out set.",
            ["git sparse-checkout list", "git sparse-checkout add <dir>", "Or turn it off: git sparse-checkout disable"],
            [f"core.sparseCheckout=true; patterns: {', '.join(sparse) or 'none'}"],
        )

    variant = case_variant(root, rel)
    if variant:
        return Finding(
            "case-mismatch",
            f"The repository tracks {variant}, but you asked about {rel}. On a case-insensitive "
            "filesystem these are the same file; in git they are not.",
            [f"git mv {variant} {rel}", "Or check out with the tracked spelling."],
            [f"tracked as: {variant}"],
        )

    if not tracked:
        rules = matched_rules(root, rel)
        negations = [r for r in rules if r[2].startswith("!")]
        if negations:
            src, ln, pat = negations[-1]
            absolute = src if os.path.isabs(src) else os.path.abspath(os.path.join(root, src))
            evidence = [f"{absolute}:{ln}: {pat}"]
            ignored_by = find_ignoring_rule(root, src, rel)
            cause = (f"{absolute} line {ln} has the negation rule {pat}, which puts this file "
                     "back in git's view.")
            if ignored_by:
                iln, ipat = ignored_by
                evidence.append(f"{absolute}:{iln}: {ipat} (ignore rule, overridden by the negation)")
                cause = (f"{absolute} line {ln} has the negation rule {pat}, which overrides "
                         f"line {iln} ({ipat}). That is why git still sees this file.")
            return Finding(
                "negation-rule",
                cause,
                [
                    f"Open {absolute} and look at line {ln}.",
                    "If the file should not be tracked: delete that negation rule.",
                    f"If it should be tracked: git add {rel}",
                ],
                evidence,
            )
        hidden = status_hides_untracked(root)
        if hidden:
            return Finding(
                "status-hides-untracked",
                "The file is untracked and git status is configured to hide untracked files, so "
                "it never appears.",
                [
                    "git config --unset status.showUntrackedFiles",
                    f"Or add it: git add {rel}",
                ],
                [f"status.showUntrackedFiles={hidden}"],
            )
        return Finding(
            "untracked",
            "Nothing is ignoring this file. It is simply not tracked yet, so it only appears as "
            "an untracked file in git status.",
            [f"git add {rel}"],
            [],
        )

    rc, status = git(["status", "--porcelain", "--", rel], root)
    if rc == 0 and status.strip():
        return Finding(
            "tracked-with-changes",
            "Git already sees this file and its changes. The confusion is elsewhere: the change "
            "may be staged, or hidden by a diff filter.",
            [
                "git diff --stat -- " + rel + "  (unstaged)",
                "git diff --cached --stat -- " + rel + "  (staged)",
                "git status --porcelain -- " + rel,
            ],
            [status.strip().splitlines()[0]],
        )

    return Finding(
        "tracked-clean",
        "The file is tracked and has no changes against the index.",
        ["If you expected a change, check that you edited the file in this working tree."],
        [],
    )
