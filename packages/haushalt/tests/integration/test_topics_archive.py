"""Archive-gated integration test: real Malente plans + supplement + ``instances/malente/topics.toml``.

Reads archived Malente budget plans (2023, 2026) and 1st supplementary budget
2026 from ``BUDGET_PDF_ARCHIVE`` (skipped cleanly when unset), runs
:func:`haushalt.release.release` and :func:`haushalt.freeze.freeze_release`
through the in-memory release double, and verifies:

- every single selector in ``instances/malente/topics.toml`` (all 9 topics,
  including 1.2.8 from Plan 2023 and every 2026 code, unit_name and item)
  validates cleanly during ``release()``;
- ``v1/budget/{ars}/topics.json`` freezes and validates against
  ``spec/api/haushalt.openapi.yaml``;
- the equal-name parts of ``baden-und-schwimmen`` (``Strandbad am Dieksee``)
  carry distinct structured qualifiers (``building`` vs ``area``) so the chart
  can keep the distinguishing word readable (Req 6);
- a dead selector in ``topics.toml`` aborts ``release()`` before commit.
"""

from __future__ import annotations

import json
import re
from datetime import date
from pathlib import Path

import pytest

from haushalt.freeze import freeze_release, load_contract_validator
from haushalt.instance import load_corrections, load_instance, load_topics_config
from haushalt.load import map_reading, read_pdf
from haushalt.release import format_release_summary, release
from haushalt.topics import TopicsValidationError
from haushaltsrecht import SCHLESWIG_HOLSTEIN

from .test_supplement_2026 import _InMemoryReleaseDB

pytestmark = [pytest.mark.integration, pytest.mark.timeout(480)]

REPO_ROOT = Path(__file__).resolve().parents[4]
OPENAPI_SPEC = REPO_ROOT / "spec" / "api" / "haushalt.openapi.yaml"

_PLAN_PDF_RE = re.compile(r"^haushaltsplan_(\d{4})\.pdf$", re.IGNORECASE)
_SUPP_2026_RE = re.compile(r"^1\._nachtrag.*2026.*seite_1-\d+\.pdf$", re.IGNORECASE)


def _find_archived_pdfs(archive: Path) -> tuple[Path, Path, Path]:
    plan_2023: Path | None = None
    plan_2026: Path | None = None
    supp_2026: Path | None = None
    for pdf in sorted(archive.rglob("*.pdf")):
        if not pdf.is_file():
            continue
        m_plan = _PLAN_PDF_RE.fullmatch(pdf.name)
        if m_plan is not None:
            year = int(m_plan.group(1))
            if year == 2023:
                plan_2023 = pdf
            elif year == 2026:
                plan_2026 = pdf
        elif _SUPP_2026_RE.fullmatch(pdf.name):
            supp_2026 = pdf
    assert plan_2023 is not None
    assert plan_2026 is not None
    assert supp_2026 is not None
    return plan_2023, plan_2026, supp_2026


def test_malente_archive_topics_release_and_freeze(
    archive: Path,
    tmp_path: Path,
    instance_with_corrections: Path,
) -> None:
    """Real Malente 2023/2026 plans & 2026 supplement validate ``topics.toml`` and freeze ``topics.json``."""
    instance = load_instance(instance_with_corrections)
    topics_cfg = load_topics_config(instance_with_corrections)
    assert len(topics_cfg) >= 9

    all_corrections = load_corrections(instance_with_corrections, instance=instance)
    corrections_23_26 = tuple(c for c in all_corrections if c.plan_year in (2023, 2026))

    p23, p26, s26 = _find_archived_pdfs(archive)
    r23, sha23, _ = read_pdf(p23, profile=SCHLESWIG_HOLSTEIN)
    r26, sha26, _ = read_pdf(p26, profile=SCHLESWIG_HOLSTEIN)
    rs26, shas26, _ = read_pdf(s26, profile=SCHLESWIG_HOLSTEIN)

    loads = [
        (
            1,
            2023,
            "budget_plan",
            "Haushaltsplan 2023",
            sha23,
            r23.pages,
            date(2023, 3, 24),
            None,
            None,
            map_reading(r23, profile=SCHLESWIG_HOLSTEIN),
        ),
        (
            2,
            2026,
            "budget_plan",
            "Haushaltsplan 2026",
            sha26,
            r26.pages,
            date(2026, 2, 18),
            None,
            None,
            map_reading(r26, profile=SCHLESWIG_HOLSTEIN),
        ),
        (
            3,
            2026,
            "supplementary_budget",
            "1. Nachtrag 2026",
            shas26,
            rs26.pages,
            date(2026, 12, 2),
            1,
            2,
            map_reading(rs26, profile=SCHLESWIG_HOLSTEIN),
        ),
    ]

    db = _InMemoryReleaseDB(instance.area.name, loads)
    res = release(
        db,  # type: ignore[arg-type]
        instance,
        released_by="Integration Test",
        out_dir=tmp_path / "rel",
        corrections=corrections_23_26,
    )
    assert res.released, format_release_summary(res)
    assert res.topics_count == len(topics_cfg)

    pub = db.to_published_release(ars=instance.area.ars, label=res.label or "test")
    api_dir = tmp_path / "api"
    written = freeze_release(pub, api_dir, spec_path=OPENAPI_SPEC)
    topics_file = api_dir / f"v1/budget/{instance.area.ars}/topics.json"
    assert topics_file in written

    payload = json.loads(topics_file.read_text(encoding="utf-8"))
    load_contract_validator(OPENAPI_SPEC).validate(
        "getTopics", f"/v1/budget/{instance.area.ars}/topics", payload
    )

    by_id = {t["id"]: t for t in payload["topics"]}
    assert len(by_id) == len(topics_cfg)

    # Supplemented 2026 taxes topic has positive amount and breakdown
    steuern_2026 = next(y for y in by_id["steuern"]["years"] if y["fiscal_year"] == 2026)
    assert steuern_2026["amount_eur"] is not None
    assert steuern_2026["amount_eur"] > 0
    assert steuern_2026["accounts"] is not None

    # Equal-name Strandbad parts carry distinct structured qualifiers (Req 6 backing data)
    baden_2026 = next(y for y in by_id["baden-und-schwimmen"]["years"] if y["fiscal_year"] == 2026)
    strandbad = [p for p in baden_2026["course_parts"] if p["label"] == "Strandbad am Dieksee"]
    assert len(strandbad) == 2
    assert {p["qualifier_kind"] for p in strandbad} == {"building", "area"}

    # Dead selector aborts release() before commit (Review 1 L3)
    bad_topic = topics_cfg[0].__class__(
        id="dead",
        name_de="Tot",
        name_en="Dead",
        measure="expenses",
        codes=("9.9.9",),
    )
    db_bad = _InMemoryReleaseDB(instance.area.name, loads)
    with pytest.raises(TopicsValidationError, match=r"9\.9\.9"):
        release(
            db_bad,  # type: ignore[arg-type]
            instance,
            released_by="Integration Test",
            out_dir=tmp_path / "rel-bad",
            corrections=corrections_23_26,
            topics=(bad_topic,),
        )
    assert db_bad.published_topics == []
    assert db_bad.published_topic_releases == []
