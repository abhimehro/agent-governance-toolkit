# Copyright (c) Microsoft Corporation.
# Licensed under the MIT License.
"""Validate the cross-language empty-policy default-deny parity fixture."""

from __future__ import annotations

import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "policy-engine" / "tests" / "parity" / "language-default-deny.json"
REQUIRED_LANGUAGES = {"python", "typescript", "dotnet", "go", "rust"}


def test_language_default_deny_fixture_covers_all_sdks() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert payload["contract"] == "empty_policy_engine_default_deny"
    languages = {entry["id"]: entry for entry in payload["languages"]}
    assert set(languages) == REQUIRED_LANGUAGES
    for lang_id, entry in languages.items():
        assert entry["empty_policy_default"] == "deny", lang_id
        assert entry["evidence"], lang_id
        for rel in entry["evidence"]:
            path = REPO / rel
            assert path.exists(), f"{lang_id} evidence missing: {rel}"
