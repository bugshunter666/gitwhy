# gitwhy

[![test](https://github.com/bugshunter666/gitwhy/actions/workflows/test.yml/badge.svg)](https://github.com/bugshunter666/gitwhy/actions/workflows/test.yml)

Explain what git is doing with one path, and why.

```
pipx install git+https://github.com/bugshunter666/gitwhy
```

There is no PyPI package. The repository and its release are the only source; the name is
unclaimed on PyPI, not ours.

```
gitwhy 0.1.0
  src/sub/notes.tmp  repo /tmp/demo2

CAUSE
  The .gitignore at /tmp/demo2/src/.gitignore line 1 matches with pattern *.tmp, so git skips this path.

FIX
  1. Open /tmp/demo2/src/.gitignore and look at line 1.
  2. If the file should be tracked: git add -f src/sub/notes.tmp (bypasses the ignore rule)
  3. Or change that rule, then: git add src/sub/notes.tmp

PROOF
  /tmp/demo2/src/.gitignore:1: *.tmp
```

_Captured in a throwaway repository created with `git init`, a root `.gitignore` containing `build/` and `*.log`, and `src/.gitignore` containing `*.tmp`._


## Why this exists

A file is missing from git and git will not say why. There are at least eight reasons, and
the usual answers list all of them and tell you to check each one:

| What you see | What it usually means |
|---|---|
| file never appears in `git status` | an ignore rule matches it, in this repo, a parent folder, your global ignore, or `.git/info/exclude` |
| `git status` shows nothing at all | `status.showUntrackedFiles=no` is set |
| file is visible but edits never appear | `assume-unchanged` or `skip-worktree` is set on it |
| a whole folder is invisible | the folder has its own `.git`, so the outer repo only stores a pointer |
| files in a submodule do not change | submodule pointer is behind, or changes belong to the inner repo |
| `git add` says nothing happened | sparse checkout excludes the path |
| file exists but git says it does not | the tracked name differs in case, which matters to git even when it does not matter to your filesystem |
| `.gitignore` has a `!` rule but the file is still ignored | a later rule wins, and the negation does not apply |

`gitwhy` reads the repo, the index flags and the ignore rules, then prints one cause, the fix,
and the exact file and line that decided it. When the answer is an ignore rule, it names the
file and the line number, so the next step is opening that file rather than guessing.

## Install

```
pipx install git+https://github.com/bugshunter666/gitwhy
```

or:

```
python3 -m pip install --user git+https://github.com/bugshunter666/gitwhy
```

Written for Python 3.8 or newer (run here on 3.10), and needs git on your PATH.

## Use it

Run it inside the repository you are working in:

```
gitwhy app.log
gitwhy src/
gitwhy .env --json
```

It resolves the path against its own repository, and tells you when that repository is
nested inside the one you are standing in, which is the case where the wrong rules would
otherwise be applied.

Exit codes: `0` git sees the file as expected, `1` a cause was found for it being ignored,
untracked or hidden, `3` the path does not exist.

Code 2 is not used by this tool. A usage error exits 3, because the parser's default of 2 would otherwise be indistinguishable from a real result.

`--json` returns `code`, `cause`, `fix`, `proof`, `path`, `repo` and `confidence`.

## What it checks, in order

1. The path exists.
2. It is inside a git repository.
3. It is inside `.git` itself.
4. It belongs to a repository nested inside the one you are in.
5. It is a submodule.
6. An ignore rule matches it (`.gitignore` at any level, `.git/info/exclude`, global ignore).
7. A negation rule puts it back in view.
8. `assume-unchanged` or `skip-worktree` is set.
9. Sparse checkout excludes it.
10. The tracked path differs only in case.
11. `status.showUntrackedFiles=no` hides it.
12. It is simply untracked, or tracked with changes.

## Limits, honestly

- It explains one path at a time. For a whole tree, `git status --ignored` is the right tool.
- It does not change anything. No config, no index flags, no files are touched.
- Ignore matching for the negation case is done by reading the ignore file and matching the
  pattern itself, because git only reports the deciding rule. Simple patterns are exact;
  unusual patterns with `**` may be described less precisely, and the tool then shows the
  rule line without claiming it is the only match.
- It needs a git with `sparse-checkout list` (checked with git 2.34). Older git still works
  for everything else, and sparse checkout reports "unknown" instead.
- It does not explain filter or line-ending problems (`clean`/`smudge`, `core.autocrlf`).
  Those need the file's diff, not its ignore state.

## Development

```
git clone https://github.com/bugshunter666/gitwhy
cd gitwhy
python3 -m unittest discover -s tests
```

The tests build throwaway repositories in a temp directory, so they need git but no network.
They run offline.

## License

MIT
