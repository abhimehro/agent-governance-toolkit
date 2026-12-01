#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Track divergence between this fork and microsoft/agent-governance-toolkit.

Compares the local HEAD against an upstream ref (default ``upstream/main`` or
``FETCH_HEAD`` after a fetch) and reports:

* commits ahead of / behind Microsoft ``main``
* file paths that differ from the merge-base
* whether every differing path is covered by the intentional fork allowlist

Exit codes:
    0 - synced or only allowlisted fork deltas
    1 - behind upstream, unexpected file diffs, or invalid arguments
    2 - upstream ref missing / not fetchable

Usage:
    # After: git fetch https://github.com/microsoft/agent-governance-toolkit.git main
    python scripts/check_upstream_divergence.py --upstream FETCH_HEAD

    # With a configured remote named ``upstream``
    python scripts/check_upstream_divergence.py --upstream upstream/main

    # Machine-readable summary
    python scripts/check_upstream_divergence.py --upstream FETCH_HEAD --json
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

# Canonical Microsoft upstream for this fork.
UPSTREAM_REPO = "microsoft/agent-governance-toolkit"
UPSTREAM_URL = f"https://github.com/{UPSTREAM_REPO}.git"

# Paths this fork intentionally keeps that Microsoft main does not ship.
# Keep entries as repo-relative POSIX paths or directory prefixes ending in /.
# SECURITY: this is an allowlist for fork-only tooling, not a waiver for
# product or policy behavior diverging from upstream.
INTENTIONAL_FORK_PATHS: tuple[str, ...] = (
    ".causari/",
    ".sonar-config.json",
    ".trunk/",
)


@dataclass
class DivergenceReport:
    local_sha: str
    upstream_sha: str
    merge_base: str
    ahead: int
    behind: int
    differing_paths: list[str] = field(default_factory=list)
    unexpected_paths: list[str] = field(default_factory=list)
    intentional_paths: list[str] = field(default_factory=list)
    upstream_repo: str = UPSTREAM_REPO
    ok: bool = True
    notes: list[str] = field(default_factory=list)


def run_git(args: list[str], *, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=cwd,
        check=False,
        text=True,
        capture_output=True,
    )


def require_git(args: list[str]) -> str:
    result = run_git(args)
    if result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args)} failed: {result.stderr.strip() or result.stdout.strip()}"
        )
    return result.stdout.strip()


def path_is_intentional(path: str, allowlist: tuple[str, ...] = INTENTIONAL_FORK_PATHS) -> bool:
    normalized = path.replace("\\", "/")
    for entry in allowlist:
        if entry.endswith("/"):
            if normalized.startswith(entry) or normalized == entry.rstrip("/"):
                return True
        elif normalized == entry:
            return True
    return False


def classify_paths(
    paths: list[str], allowlist: tuple[str, ...] = INTENTIONAL_FORK_PATHS
) -> tuple[list[str], list[str]]:
    intentional: list[str] = []
    unexpected: list[str] = []
    for path in paths:
        if path_is_intentional(path, allowlist):
            intentional.append(path)
        else:
            unexpected.append(path)
    return intentional, unexpected


def resolve_ref(ref: str) -> str:
    result = run_git(["rev-parse", "--verify", ref])
    if result.returncode != 0:
        raise FileNotFoundError(
            f"upstream ref {ref!r} is not available locally; "
            f"fetch first with: git fetch {UPSTREAM_URL} main"
        )
    return result.stdout.strip()


def collect_report(upstream_ref: str) -> DivergenceReport:
    local_sha = require_git(["rev-parse", "HEAD"])
    upstream_sha = resolve_ref(upstream_ref)
    merge_base = require_git(["merge-base", local_sha, upstream_sha])
    counts = require_git(["rev-list", "--left-right", "--count", f"{local_sha}...{upstream_sha}"])
    ahead_s, behind_s = counts.split()
    ahead, behind = int(ahead_s), int(behind_s)

    diff = require_git(["diff", "--name-only", f"{merge_base}...{local_sha}"])
    differing_paths = [line for line in diff.splitlines() if line.strip()]
    intentional, unexpected = classify_paths(differing_paths)

    notes: list[str] = []
    ok = True
    if behind > 0:
        ok = False
        notes.append(
            f"local HEAD is {behind} commit(s) behind {UPSTREAM_REPO}; "
            "merge or rebase microsoft/main before relying on fork-only work"
        )
    if unexpected:
        ok = False
        notes.append(
            "unexpected paths differ from the Microsoft merge-base; "
            "update INTENTIONAL_FORK_PATHS only for deliberate fork tooling, "
            "or port the change upstream"
        )
    if ahead == 0 and behind == 0 and not differing_paths:
        notes.append("local HEAD matches Microsoft main (no divergence)")
    elif ok:
        notes.append(
            f"fork is {ahead} commit(s) ahead with only allowlisted tooling deltas"
        )

    return DivergenceReport(
        local_sha=local_sha,
        upstream_sha=upstream_sha,
        merge_base=merge_base,
        ahead=ahead,
        behind=behind,
        differing_paths=differing_paths,
        unexpected_paths=unexpected,
        intentional_paths=intentional,
        ok=ok,
        notes=notes,
    )


def format_human(report: DivergenceReport) -> str:
    lines = [
        f"Upstream: {report.upstream_repo}",
        f"Local:    {report.local_sha}",
        f"Upstream: {report.upstream_sha}",
        f"Base:     {report.merge_base}",
        f"Ahead:    {report.ahead}",
        f"Behind:   {report.behind}",
        f"Diffs:    {len(report.differing_paths)} path(s)",
        f"Allowed:  {len(report.intentional_paths)}",
        f"Unexpected: {len(report.unexpected_paths)}",
        f"Status:   {'OK' if report.ok else 'DIVERGED'}",
    ]
    if report.intentional_paths:
        lines.append("Intentional fork paths:")
        lines.extend(f"  - {path}" for path in report.intentional_paths)
    if report.unexpected_paths:
        lines.append("Unexpected paths:")
        lines.extend(f"  - {path}" for path in report.unexpected_paths)
    for note in report.notes:
        lines.append(f"Note: {note}")
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--upstream",
        default="upstream/main",
        help="git ref for Microsoft main (default: upstream/main)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit JSON instead of human-readable text",
    )
    parser.add_argument(
        "--print-allowlist",
        action="store_true",
        help="print the intentional fork path allowlist and exit",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.print_allowlist:
        print("\n".join(INTENTIONAL_FORK_PATHS))
        return 0

    try:
        report = collect_report(args.upstream)
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
    else:
        sys.stdout.write(format_human(report))
    return 0 if report.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
