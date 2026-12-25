"""Integration tests verifying the Schleswig-Holstein profile against checked-in artefacts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from haushaltsrecht import SCHLESWIG_HOLSTEIN, get_state_profile

pytestmark = pytest.mark.integration

REPO_ROOT = Path(__file__).resolve().parents[4]


def test_sh_profile_row_specs_match_web_row_meta_json() -> None:
    profile = get_state_profile("SH")
    assert profile is SCHLESWIG_HOLSTEIN
    meta_path = REPO_ROOT / "web/haushalt/tests/helpers/row-meta.json"
    assert meta_path.is_file()
    actual = json.loads(meta_path.read_text(encoding="utf-8"))
    assert actual == profile.row_specs_payload()


def test_sh_profile_exposes_consistent_forms_and_rules() -> None:
    profile = get_state_profile("SH")
    assert profile.totals("result") == set(profile.partial_result.totals)
    assert profile.totals("result", rows={27}) == set(profile.partial_result_27.totals)
    assert profile.totals("financial") == set(profile.partial_financial.totals)
    assert profile.totals("financial", overall=True) == set(profile.overall_financial.totals)
    assert profile.totals("financial", accounts=True) == set(profile.accounts_financial.totals)
