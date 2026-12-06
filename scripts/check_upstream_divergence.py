#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Track divergence between this fork and microsoft/agent-governance-toolkit."""

# Codacy enables both pydocstyle D212 and D213, so a multi-line module
# docstring literal cannot satisfy both. Keep the one-line summary above as the
# AST docstring, then expand ``__doc__`` so argparse ``description=__doc__``
# still shows usage and exit codes (not ``#``-only comments).
__doc__ = """Track divergence between this fork and microsoft/agent-governance-toolkit.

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
import re
import shutil
import subprocess  # nosec B404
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

# Strict ref grammar for CLI-supplied upstream refs (same contract as
# scripts/check_lockfile_integrity.py). Blocks option injection, revision
# arithmetic, path smuggling, and shell metacharacters before any argv use.
_REF_RE = re.compile(r"^[A-Za-z0-9_/][A-Za-z0-9_./-]*$")
_OBJECT_NAME_RE = re.compile(r"^[0-9a-f]{40,64}$")

_GIT_BIN = shutil.which("git") or "git"


@dataclass
class DivergenceReport:
    """Machine-readable summary of fork vs Microsoft main."""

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


def validate_ref(ref: str) -> str:
    """Return *ref* if it is a safe git object name for argv use."""
    if len(ref) > 256:
        raise ValueError(f"upstream ref too long: {ref[:64]!r}")
    if ".." in ref:
        raise ValueError(f"upstream ref must not contain '..': {ref!r}")
    if not _REF_RE.match(ref):
        raise ValueError(f"upstream ref has disallowed characters: {ref!r}")
    return ref


def validate_object_name(sha: str) -> str:
    """Return *sha* when it is a hex object id from git."""
    if not _OBJECT_NAME_RE.match(sha):
        raise RuntimeError(f"git returned a non-hex object name: {sha!r}")
    return sha


def _run_git(*argv: str) -> subprocess.CompletedProcess[str]:
    """Run a fixed git argv list with shell disabled."""
    # SECURITY: callers pass only constants plus validate_ref /
    # validate_object_name outputs. Never forward raw CLI strings here.
    cmd = [_GIT_BIN, *argv]
    # noqa: S603 — argv is constants + validate_ref/validate_object_name only
    return subprocess.run(
        cmd,
        cwd=REPO_ROOT,
        check=False,
        text=True,
        capture_output=True,
        shell=False,  # nosec
    )


def _require_stdout(result: subprocess.CompletedProcess[str], label: str) -> str:
    """Return stripped stdout or raise when git failed."""
    if result.returncode != 0:
        detail = result.stderr.strip() or result.stdout.strip()
        raise RuntimeError(f"git {label} failed: {detail}")
    return result.stdout.strip()


def git_rev_parse_head() -> str:
    """Resolve local HEAD to a hex object id."""
    out = _require_stdout(_run_git("rev-parse", "HEAD"), "rev-parse HEAD")
    return validate_object_name(out)


def git_rev_parse_ref(ref: str) -> str:
    """Resolve a validated upstream ref to a hex object id."""
    safe_ref = validate_ref(ref)
    result = _run_git("rev-parse", "--verify", safe_ref)
    if result.returncode != 0:
        raise FileNotFoundError(
            f"upstream ref {safe_ref!r} is not available locally; "
            f"fetch first with: git fetch {UPSTREAM_URL} main"
        )
    return validate_object_name(result.stdout.strip())


def git_merge_base(local_sha: str, upstream_sha: str) -> str:
    """Return the merge-base object id for two hex SHAs."""
    left = validate_object_name(local_sha)
    right = validate_object_name(upstream_sha)
    out = _require_stdout(_run_git("merge-base", left, right), "merge-base")
    return validate_object_name(out)


def git_ahead_behind(local_sha: str, upstream_sha: str) -> tuple[int, int]:
    """Return (ahead, behind) counts for local...upstream."""
    left = validate_object_name(local_sha)
    right = validate_object_name(upstream_sha)
    counts = _require_stdout(
        _run_git("rev-list", "--left-right", "--count", f"{left}...{right}"),
        "rev-list --count",
    )
    ahead_s, behind_s = counts.split()
    return int(ahead_s), int(behind_s)


def git_diff_names(merge_base: str, local_sha: str) -> list[str]:
    """List paths that differ between merge-base and local HEAD."""
    base = validate_object_name(merge_base)
    head = validate_object_name(local_sha)
    diff = _require_stdout(
        _run_git("diff", "--name-only", f"{base}...{head}"),
        "diff --name-only",
    )
    return [line for line in diff.splitlines() if line.strip()]


def _matches_directory_allowlist(normalized: str, entry: str) -> bool:
    """Return True when *normalized* is under directory allowlist *entry*."""
    prefix = entry.rstrip("/")
    if normalized == prefix:
        return True
    return normalized.startswith(entry)


def _matches_file_allowlist(normalized: str, entry: str) -> bool:
    """Return True when *normalized* equals a file allowlist entry."""
    return normalized == entry


def path_is_intentional(
    path: str, allowlist: tuple[str, ...] = INTENTIONAL_FORK_PATHS
) -> bool:
    """Return True when *path* is covered by the fork tooling allowlist."""
    normalized = path.replace("\\", "/")
    for entry in allowlist:
        if entry.endswith("/"):
            if _matches_directory_allowlist(normalized, entry):
                return True
            continue
        if _matches_file_allowlist(normalized, entry):
            return True
    return False


def classify_paths(
    paths: list[str], allowlist: tuple[str, ...] = INTENTIONAL_FORK_PATHS
) -> tuple[list[str], list[str]]:
    """Split *paths* into (intentional, unexpected) using the allowlist."""
    intentional: list[str] = []
    unexpected: list[str] = []
    for path in paths:
        if path_is_intentional(path, allowlist):
            intentional.append(path)
        else:
            unexpected.append(path)
    return intentional, unexpected


def _is_fully_synced(ahead: int, behind: int, differing_paths: list[str]) -> bool:
    """Return True when local HEAD matches upstream with no file diffs."""
    if ahead != 0:
        return False
    if behind != 0:
        return False
    return not differing_paths


def build_status(
    ahead: int,
    behind: int,
    differing_paths: list[str],
    unexpected_paths: list[str],
) -> tuple[bool, list[str]]:
    """Compute ok flag and human notes for a divergence snapshot."""
    notes: list[str] = []
    ok = True

    if behind > 0:
        ok = False
        notes.append(
            f"local HEAD is {behind} commit(s) behind {UPSTREAM_REPO}; "
            "merge or rebase microsoft/main before relying on fork-only work"
        )

    if unexpected_paths:
        ok = False
        notes.append(
            "unexpected paths differ from the Microsoft merge-base; "
            "update INTENTIONAL_FORK_PATHS only for deliberate fork tooling, "
            "or port the change upstream"
        )

    if _is_fully_synced(ahead, behind, differing_paths):
        notes.append("local HEAD matches Microsoft main (no divergence)")
        return ok, notes

    if ok:
        notes.append(
            f"fork is {ahead} commit(s) ahead with only allowlisted tooling deltas"
        )
    return ok, notes


def collect_report(upstream_ref: str) -> DivergenceReport:
    """Build a DivergenceReport for HEAD vs *upstream_ref*."""
    local_sha = git_rev_parse_head()
    upstream_sha = git_rev_parse_ref(upstream_ref)
    merge_base = git_merge_base(local_sha, upstream_sha)
    ahead, behind = git_ahead_behind(local_sha, upstream_sha)
    differing_paths = git_diff_names(merge_base, local_sha)
    intentional, unexpected = classify_paths(differing_paths)
    ok, notes = build_status(ahead, behind, differing_paths, unexpected)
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


def _append_path_section(lines: list[str], title: str, paths: list[str]) -> None:
    """Append a titled path bullet list when *paths* is non-empty."""
    if not paths:
        return
    lines.append(title)
    lines.extend(f"  - {path}" for path in paths)


def format_human(report: DivergenceReport) -> str:
    """Format *report* as multi-line operator text."""
    status = "OK" if report.ok else "DIVERGED"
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
        f"Status:   {status}",
    ]
    _append_path_section(lines, "Intentional fork paths:", report.intentional_paths)
    _append_path_section(lines, "Unexpected paths:", report.unexpected_paths)
    lines.extend(f"Note: {note}" for note in report.notes)
    return "\n".join(lines) + "\n"


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments for the divergence checker."""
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


def _emit_report(report: DivergenceReport, as_json: bool) -> None:
    """Write *report* to stdout in JSON or human form."""
    if as_json:
        print(json.dumps(asdict(report), indent=2, sort_keys=True))
        return
    sys.stdout.write(format_human(report))


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint. Return process exit code."""
    args = parse_args(argv)
    if args.print_allowlist:
        print("\n".join(INTENTIONAL_FORK_PATHS))
        return 0

    try:
        report = collect_report(args.upstream)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except FileNotFoundError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except RuntimeError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    _emit_report(report, args.json)
    if report.ok:
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
