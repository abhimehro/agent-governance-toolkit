#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Tests for check_upstream_divergence.py."""

from __future__ import annotations

import json
import os
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import check_upstream_divergence as cud  # noqa: E402

LOCAL = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
UPSTREAM = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
BASE = "cccccccccccccccccccccccccccccccccccccccc"


@dataclass(frozen=True)
class CollectReportCase:
    """One mocked collect_report snapshot expectation."""

    ahead: int
    behind: int
    paths: tuple[str, ...]
    expect_ok: bool
    expect_unexpected: tuple[str, ...]


@contextmanager
def _patched_git_snapshot(case: CollectReportCase):
    """Patch git helpers used by collect_report for one snapshot."""
    with (
        patch.object(cud, "git_rev_parse_head", return_value=LOCAL),
        patch.object(cud, "git_rev_parse_ref", return_value=UPSTREAM),
        patch.object(cud, "git_merge_base", return_value=BASE),
        patch.object(
            cud, "git_ahead_behind", return_value=(case.ahead, case.behind)
        ),
        patch.object(cud, "git_diff_names", return_value=list(case.paths)),
    ):
        yield


@pytest.mark.parametrize(
    "case",
    [
        CollectReportCase(
            ahead=2,
            behind=0,
            paths=(".trunk/trunk.yaml", ".sonar-config.json"),
            expect_ok=True,
            expect_unexpected=(),
        ),
        CollectReportCase(
            ahead=1,
            behind=3,
            paths=(".trunk/trunk.yaml", "README.md"),
            expect_ok=False,
            expect_unexpected=("README.md",),
        ),
    ],
    ids=["allowlisted_ahead", "behind_with_unexpected"],
)
def test_collect_report_snapshots(case: CollectReportCase):
    with _patched_git_snapshot(case):
        report = cud.collect_report("FETCH_HEAD")

    assert report.ok is case.expect_ok
    assert report.ahead == case.ahead
    assert report.behind == case.behind
    assert report.unexpected_paths == list(case.expect_unexpected)
    if case.expect_ok:
        assert report.intentional_paths == list(case.paths)


def test_path_is_intentional_matches_prefixes_and_exact_files():
    assert cud.path_is_intentional(".trunk/trunk.yaml")
    assert cud.path_is_intentional(".causari/config.toml")
    assert cud.path_is_intentional(".sonar-config.json")
    assert not cud.path_is_intentional("agent-governance-rust/agentmesh/src/policy.rs")
    assert not cud.path_is_intentional("docs/operations/upstream-divergence.md")


def test_classify_paths_splits_allowlisted_and_unexpected():
    intentional, unexpected = cud.classify_paths(
        [
            ".trunk/trunk.yaml",
            ".sonar-config.json",
            "agent-governance-rust/agentmesh/src/policy.rs",
        ]
    )
    assert intentional == [".trunk/trunk.yaml", ".sonar-config.json"]
    assert unexpected == ["agent-governance-rust/agentmesh/src/policy.rs"]


def test_validate_ref_rejects_injection_shapes():
    assert cud.validate_ref("FETCH_HEAD") == "FETCH_HEAD"
    assert cud.validate_ref("upstream/main") == "upstream/main"
    with pytest.raises(ValueError):
        cud.validate_ref("--output=/tmp/x")
    with pytest.raises(ValueError):
        cud.validate_ref("main..HEAD")
    with pytest.raises(ValueError):
        cud.validate_ref("HEAD^{tree}")


def test_build_status_synced_and_ok_ahead():
    ok, notes = cud.build_status(0, 0, [], [])
    assert ok
    assert "no divergence" in notes[0]

    ok, notes = cud.build_status(2, 0, [".trunk/x"], [])
    assert ok
    assert "allowlisted" in notes[0]


def test_main_print_allowlist(capsys: pytest.CaptureFixture[str]):
    code = cud.main(["--print-allowlist"])
    captured = capsys.readouterr()
    assert code == 0
    assert ".trunk/" in captured.out
    assert ".sonar-config.json" in captured.out


def test_main_json_and_missing_ref(capsys: pytest.CaptureFixture[str]):
    with patch.object(cud, "collect_report", side_effect=FileNotFoundError("missing")):
        code = cud.main(["--upstream", "missing-ref", "--json"])
    assert code == 2
    assert "missing" in capsys.readouterr().err

    report = cud.DivergenceReport(
        local_sha=LOCAL,
        upstream_sha=UPSTREAM,
        merge_base=BASE,
        ahead=0,
        behind=0,
        ok=True,
        notes=["local HEAD matches Microsoft main (no divergence)"],
    )
    with patch.object(cud, "collect_report", return_value=report):
        code = cud.main(["--upstream", "FETCH_HEAD", "--json"])
    out = capsys.readouterr().out
    assert code == 0
    payload = json.loads(out)
    assert payload["ok"] is True
    assert payload["upstream_repo"] == "microsoft/agent-governance-toolkit"


def test_main_rejects_invalid_upstream_ref(capsys: pytest.CaptureFixture[str]):
    code = cud.main(["--upstream", "HEAD^{tree}"])
    assert code == 1
    assert "disallowed" in capsys.readouterr().err
