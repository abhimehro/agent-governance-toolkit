#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Tests for check_upstream_divergence.py."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Sequence
from contextlib import contextmanager
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import check_upstream_divergence as cud  # noqa: E402

LOCAL = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
UPSTREAM = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
BASE = "cccccccccccccccccccccccccccccccccccccccc"


@contextmanager
def _patched_git_snapshot(
    *,
    ahead: int,
    behind: int,
    differing_paths: Sequence[str],
):
    """Patch git helpers used by collect_report for one snapshot."""
    with (
        patch.object(cud, "git_rev_parse_head", return_value=LOCAL),
        patch.object(cud, "git_rev_parse_ref", return_value=UPSTREAM),
        patch.object(cud, "git_merge_base", return_value=BASE),
        patch.object(cud, "git_ahead_behind", return_value=(ahead, behind)),
        patch.object(cud, "git_diff_names", return_value=list(differing_paths)),
    ):
        yield


@pytest.mark.parametrize(
    ("ahead", "behind", "paths", "expect_ok", "expect_unexpected"),
    [
        (
            2,
            0,
            [".trunk/trunk.yaml", ".sonar-config.json"],
            True,
            [],
        ),
        (
            1,
            3,
            [".trunk/trunk.yaml", "README.md"],
            False,
            ["README.md"],
        ),
    ],
    ids=["allowlisted_ahead", "behind_with_unexpected"],
)
def test_collect_report_snapshots(
    ahead: int,
    behind: int,
    paths: list[str],
    expect_ok: bool,
    expect_unexpected: list[str],
):
    with _patched_git_snapshot(ahead=ahead, behind=behind, differing_paths=paths):
        report = cud.collect_report("FETCH_HEAD")

    assert report.ok is expect_ok
    assert report.ahead == ahead
    assert report.behind == behind
    assert report.unexpected_paths == expect_unexpected
    if expect_ok:
        assert report.intentional_paths == list(paths)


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
