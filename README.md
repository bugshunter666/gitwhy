# gitignore-why

Answers one question: why is this file not showing up in git. It names the rule or the setting that hides it, and the command that undoes it.

```
pipx install gitignore-why
```

## Example

```
gitwhy 0.1.1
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

MIT. Source and issues: https://github.com/bugshunter666/gitwhy
