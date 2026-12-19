"""Command line entry point for gitwhy."""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import List, Optional

from . import __version__
from .checks import Finding, explain, repo_root

EXIT_EXPLAINED_OK = 0
EXIT_EXPLAINED_PROBLEM = 1
EXIT_USAGE = 3


class Parser(argparse.ArgumentParser):
    """Usage errors exit 3, not argparse's default 2, so each code means one thing."""

    def error(self, message):
        self.print_usage(sys.stderr)
        print(f"{self.prog}: {message}", file=sys.stderr)
        raise SystemExit(EXIT_USAGE)

OK_CODES = {"tracked-clean", "tracked-with-changes"}


def render(path: str, root: Optional[str], f: Finding) -> str:
    out: List[str] = [f"gitwhy {__version__}"]
    bits = [path]
    if root:
        bits.append(f"repo {root}")
    out.append("  " + "  ".join(bits))
    out.append("")
    out.append("CAUSE")
    out.append("  " + f.cause)
    if f.fix:
        out.append("")
        out.append("FIX")
        for i, step in enumerate(f.fix, start=1):
            parts = step.split("\n")
            out.append(f"  {i}. {parts[0]}")
            for extra in parts[1:]:
                out.append(f"     {extra}")
    if f.evidence:
        out.append("")
        out.append("PROOF")
        for line in f.evidence:
            out.append(f"  {line}")
    if f.confidence != "high":
        out.append("")
        out.append(f"Confidence: {f.confidence}")
    return "\n".join(out)


def as_json(path: str, root: Optional[str], f: Finding) -> dict:
    return {
        "tool": "gitwhy",
        "version": __version__,
        "path": os.path.abspath(path),
        "repo": root,
        "code": f.code,
        "confidence": f.confidence,
        "cause": f.cause,
        "fix": f.fix,
        "proof": f.evidence,
    }


def main(argv: Optional[List[str]] = None) -> int:
    p = Parser(
        prog="gitwhy",
        description="Explain what git is doing with one path, and why.",
        epilog="Examples:\n"
               "  gitwhy src/app.log\n"
               "  gitwhy .env --json",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("path", help="file or directory to explain")
    p.add_argument("--json", action="store_true", help="machine readable output")
    p.add_argument("--version", action="version", version=f"gitwhy {__version__}")
    args = p.parse_args(argv)

    finding = explain(args.path)
    root = repo_root(args.path) if os.path.exists(args.path) else None

    if args.json:
        print(json.dumps(as_json(args.path, root, finding), indent=2, ensure_ascii=False))
    else:
        print(render(args.path, root, finding))

    if finding.code == "missing":
        return EXIT_USAGE
    return EXIT_EXPLAINED_OK if finding.code in OK_CODES else EXIT_EXPLAINED_PROBLEM


if __name__ == "__main__":
    raise SystemExit(main())
