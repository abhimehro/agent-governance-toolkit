#!/usr/bin/env python3
# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Tests for check_upstream_divergence.py."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import check_upstream_divergence as cud  # noqa: E402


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


def test_collect_report_ok_when_ahead_only_on_allowlist(tmp_path: Path):
    def fake_require(args: list[str]) -> str:
        joined = " ".join(args)
        if joined == "rev-parse HEAD":
            return "localsha"
        if joined.startswith("merge-base"):
            return "basesha"
        if "rev-list" in joined:
            return "2\t0"
        if joined.startswith("diff --name-only"):
            return ".trunk/trunk.yaml\n.sonar-config.json\n"
        raise AssertionError(joined)

    with (
        patch.object(cud, "require_git", side_effect=fake_require),
        patch.object(cud, "resolve_ref", return_value="upstreamsha"),
    ):
        report = cud.collect_report("FETCH_HEAD")

    assert report.ok
    assert report.ahead == 2
    assert report.behind == 0
    assert report.unexpected_paths == []
    assert report.intentional_paths == [".trunk/trunk.yaml", ".sonar-config.json"]


def test_collect_report_fails_when_behind_or_unexpected():
    def fake_require(args: list[str]) -> str:
        joined = " ".join(args)
        if joined == "rev-parse HEAD":
            return "localsha"
        if joined.startswith("merge-base"):
            return "basesha"
        if "rev-list" in joined:
            return "1\t3"
        if joined.startswith("diff --name-only"):
            return ".trunk/trunk.yaml\nREADME.md\n"
        raise AssertionError(joined)

    with (
        patch.object(cud, "require_git", side_effect=fake_require),
        patch.object(cud, "resolve_ref", return_value="upstreamsha"),
    ):
        report = cud.collect_report("FETCH_HEAD")

    assert not report.ok
    assert report.behind == 3
    assert report.unexpected_paths == ["README.md"]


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
        local_sha="a",
        upstream_sha="b",
        merge_base="c",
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
