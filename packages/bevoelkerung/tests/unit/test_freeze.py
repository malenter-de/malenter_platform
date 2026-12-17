"""Unit tests for ``bevoelkerung.freeze`` contract validation, JSON export and CLI."""

from __future__ import annotations

import json
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest

from bevoelkerung import __main__ as cli_mod
from bevoelkerung.answers import (
    MissingSourceMetadataError,
    PopulationRow,
    PublishedPopulationRelease,
)
from bevoelkerung.freeze import (
    build_frozen_answers,
    freeze_release,
    load_contract_validator,
)
from bevoelkerung.instance import load_instance
from bevoelkerung.release import SourceInfo, release, write_release_files
from malenter.freeze import ContractValidationError, ReleaseRow

pytestmark = pytest.mark.unit

OPENAPI_SPEC = Path(__file__).resolve().parents[4] / "spec" / "api" / "bevoelkerung.openapi.yaml"

SAMPLE_SOURCE = SourceInfo(
    title="Bevölkerung der Gemeinden im Musterland",
    publisher="Statistisches Landesamt Musterland",
    address="https://opendata.example.invalid",
    licence="DL-DE-BY-2.0",
)


def _sample_release() -> PublishedPopulationRelease:
    return PublishedPopulationRelease(
        release=ReleaseRow(
            release_id=1,
            dataset_id="bevoelkerung",
            label="2026-12-17.1",
            released_at=datetime(2026, 12, 17, 14, 30, tzinfo=UTC),
            licence="DL-DE-BY-2.0",
            ars="990550028028",
            area_name="Musterstadt",
            note="Initial release",
        ),
        source=SAMPLE_SOURCE,
        rows=(
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2021, 12, 31),
                residents=1000,
                male=490,
                female=510,
                basis="Zensus 2011",
                official_url="https://stats.example.invalid/pop_2021.xlsx",
                sha256="a" * 64,
            ),
            PopulationRow(
                ars="990550028028",
                area_name="Musterstadt",
                reference_date=date(2025, 12, 31),
                residents=1050,
                male=500,
                female=550,
                basis="Zensus 2022",
                official_url="https://stats.example.invalid/pop_2025.xlsx",
                sha256="c" * 64,
            ),
        ),
    )


def test_freeze_release_writes_validated_sorted_json_and_prunes_stale_only(tmp_path: Path) -> None:
    validator = load_contract_validator(OPENAPI_SPEC)
    assert set(validator.frozen_operations) == {"listPopulationAreas", "getPopulation"}

    sample = _sample_release()
    answers = build_frozen_answers(sample)
    assert [addr for _, addr, _ in answers] == ["/v1/population", "/v1/population/990550028028"]

    out_dir = tmp_path / "api"
    # Pre-seed an unrelated file and a stale area file under v1/population/.
    unrelated = out_dir / "README.md"
    stale_area = out_dir / "v1" / "population" / "990550099099.json"
    unrelated.parent.mkdir(parents=True, exist_ok=True)
    stale_area.parent.mkdir(parents=True, exist_ok=True)
    unrelated.write_text("keep\n", encoding="utf-8")
    stale_area.write_text("{}\n", encoding="utf-8")

    written = freeze_release(sample, out_dir, spec_path=OPENAPI_SPEC)
    assert {p.relative_to(out_dir).as_posix() for p in written} == {
        "v1/population.json",
        "v1/population/990550028028.json",
    }
    assert unrelated.is_file()
    assert not stale_area.exists()

    for path in written:
        raw = path.read_text(encoding="utf-8")
        parsed = json.loads(raw)
        assert raw == json.dumps(parsed, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
        assert "Bevölkerung" in raw  # UTF-8 umlauts preserved without ASCII escaping


def test_freeze_release_refuses_invalid_answer_without_writing(tmp_path: Path) -> None:
    bad = replace(
        _sample_release(),
        release=replace(_sample_release().release, label="bad-label"),
    )
    out_dir = tmp_path / "api"
    with pytest.raises(ContractValidationError) as exc_info:
        freeze_release(bad, out_dir, spec_path=OPENAPI_SPEC)
    assert exc_info.value.address == "/v1/population"
    assert not out_dir.exists()


def test_freeze_release_reads_source_from_sibling_manifest_when_freezing_release_dir(
    tmp_path: Path,
) -> None:
    """Freezing into ``<release_dir>/api`` reads ``source`` from ``<release_dir>/manifest.json``."""
    sample = _sample_release()
    rel = sample.release
    release_dir = write_release_files(
        tmp_path,
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=SAMPLE_SOURCE,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
    )

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    written = freeze_release(conn, release_dir / "api", release="latest", spec_path=OPENAPI_SPEC)
    assert len(written) == 2

    # Without a sibling manifest or explicit source, freezing to a standalone directory fails clearly.
    with pytest.raises(MissingSourceMetadataError, match=r"published"):
        freeze_release(conn, tmp_path / "standalone_api", release="latest", spec_path=OPENAPI_SPEC)

    # Freezing to a standalone directory with --manifest binds to the release manifest.
    written_explicit = freeze_release(
        conn,
        tmp_path / "standalone_with_manifest",
        release="latest",
        spec_path=OPENAPI_SPEC,
        manifest_path=release_dir / "manifest.json",
    )
    assert len(written_explicit) == 2

    with pytest.raises(FileNotFoundError, match=r"missing_manifest\.json"):
        freeze_release(
            conn,
            tmp_path / "standalone_missing_manifest",
            release="latest",
            spec_path=OPENAPI_SPEC,
            manifest_path=tmp_path / "missing_manifest.json",
        )


def test_freeze_cli_errors_cleanly_without_database_url_or_missing_spec(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.delenv("MALENTER_DATABASE_URL", raising=False)
    rc_no_url = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(OPENAPI_SPEC),
        ]
    )
    assert rc_no_url == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    rc_no_spec = cli_mod.main(
        [
            "freeze",
            "--release",
            "latest",
            "--out",
            str(tmp_path / "out"),
            "--spec",
            str(tmp_path / "missing.yaml"),
        ]
    )
    assert rc_no_spec == 1
    assert "missing.yaml" in capsys.readouterr().err


def test_freeze_rejects_mismatched_source_tampered_manifest_and_mutable_source_flags(
    tmp_path: Path,
) -> None:
    """``freeze`` binds ``source`` to the release manifest and refuses mismatched or tampered attribution (M2)."""
    sample = _sample_release()
    rel = sample.release
    release_dir = write_release_files(
        tmp_path,
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=SAMPLE_SOURCE,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
    )

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    wrong_source = replace(SAMPLE_SOURCE, publisher="Somebody Else")

    # 1. Explicit source_info disagreeing with the release's manifest must fail.
    with pytest.raises(ValueError, match=r"manifest"):
        freeze_release(
            conn,
            release_dir / "api",
            release=rel.label,
            spec_path=OPENAPI_SPEC,
            source_info=wrong_source,
        )

    # 2. CLI refuses mutable --instance/--source flags on freeze (accepts --manifest instead).
    with pytest.raises(SystemExit) as bad_flags:
        cli_mod.main(
            [
                "freeze",
                "--release",
                rel.label,
                "--out",
                str(tmp_path / "other_api"),
                "--instance",
                str(tmp_path),
                "--source",
                "population",
            ]
        )
    assert bad_flags.value.code == 2

    # 3. Editing manifest.json["source"] without matching the hashed LICENSE.txt must fail.
    manifest_path = release_dir / "manifest.json"
    tampered = json.loads(manifest_path.read_text(encoding="utf-8"))
    tampered["source"]["publisher"] = "Somebody Else"
    manifest_path.write_text(json.dumps(tampered, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"LICENSE\.txt"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)

    # 4. Manifest whose release metadata (e.g. released_at) disagrees with published.release must fail.
    wrong_meta = json.loads(manifest_path.read_text(encoding="utf-8"))
    wrong_meta["source"] = SAMPLE_SOURCE.to_dict()
    wrong_meta["released_at"] = "2020-01-01T00:00:00+00:00"
    manifest_path.write_text(json.dumps(wrong_meta, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"released_at"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)


def test_freeze_accepts_source_licence_differing_from_dataset_licence(tmp_path: Path) -> None:
    """Dataset licence (e.g. CC-BY-4.0) and source licence (e.g. DL-DE-BY-2.0) may differ (L1)."""
    sample = _sample_release()
    rel = replace(sample.release, licence="CC-BY-4.0")
    source = replace(SAMPLE_SOURCE, licence="DL-DE-BY-2.0")
    release_dir = write_release_files(
        tmp_path,
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=source,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
    )

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    written = freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)
    assert len(written) == 2
    area_list = json.loads((release_dir / "api" / "v1" / "population.json").read_text("utf-8"))
    assert area_list["release"]["licence"] == "CC-BY-4.0"
    assert area_list["source"]["licence"] == "DL-DE-BY-2.0"


def test_freeze_rejects_substring_spoofed_manifest_source_against_license_txt(
    tmp_path: Path,
) -> None:
    """Editing ``manifest.json["source"]`` to substrings of ``LICENSE.txt`` must fail (L2)."""
    sample = _sample_release()
    rel = sample.release
    release_dir = write_release_files(
        tmp_path,
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=SAMPLE_SOURCE,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
        project_name="Musterstadt Open Data",
    )

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    # Unedited release with custom project_name must succeed.
    written = freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)
    assert len(written) == 2

    # Spoofing source fields with strings that each appear somewhere in LICENSE.txt must fail.
    manifest_path = release_dir / "manifest.json"
    spoofed = json.loads(manifest_path.read_text(encoding="utf-8"))
    spoofed["source"] = {
        "publisher": "Musterstadt Open Data",
        "title": "population.csv",
        "address": "https://www.govdata.de/dl-de/by-2-0",
        "licence": "DL-DE-BY-2.0",
    }
    manifest_path.write_text(json.dumps(spoofed, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"LICENSE\.txt"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)

    # Spoofing source.licence alone to another substring in LICENSE.txt must also fail.
    spoofed_lic = json.loads(manifest_path.read_text(encoding="utf-8"))
    spoofed_lic["source"] = {
        **SAMPLE_SOURCE.to_dict(),
        "licence": "DL-DE-BY",
    }
    manifest_path.write_text(json.dumps(spoofed_lic, indent=2) + "\n", encoding="utf-8")
    with pytest.raises(ValueError, match=r"LICENSE\.txt"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)


def test_release_to_freeze_roundtrip_handles_multiline_project_name_and_padded_source(
    tmp_path: Path,
    musterstadt_dir: Path,
) -> None:
    """Multiline ``[project].name`` and whitespace-padded ``core.source`` fields round-trip cleanly (L2)."""
    sample = _sample_release()
    rel = sample.release

    # Case 1: multiline [project].name in LICENSE.txt.
    multi_dir = write_release_files(
        tmp_path / "multiline",
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=SAMPLE_SOURCE,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
        project_name="Musterstadt\nOpen Data",
    )

    class _FreezeCur:
        def __init__(self, target_rel: ReleaseRow, rows: tuple[PopulationRow, ...]) -> None:
            self._rel = target_rel
            self._rows = rows
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FreezeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FreezeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    self._rel.release_id,
                    self._rel.dataset_id,
                    self._rel.label,
                    self._rel.released_at,
                    self._rel.licence,
                    self._rel.ars,
                    self._rel.area_name,
                    self._rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in self._rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FreezeConn:
        def __init__(self, target_rel: ReleaseRow, rows: tuple[PopulationRow, ...]) -> None:
            self._rel = target_rel
            self._rows = rows

        def cursor(self) -> _FreezeCur:
            return _FreezeCur(self._rel, self._rows)

    written_multi = freeze_release(
        _FreezeConn(rel, sample.rows),  # type: ignore[arg-type]
        multi_dir / "api",
        release=rel.label,
        spec_path=OPENAPI_SPEC,
    )
    assert len(written_multi) == 2

    # Case 2: core.source fields with surrounding whitespace released via release() and then frozen.
    instance = load_instance(musterstadt_dir)
    padded_loaded = [
        (
            r.ars,
            r.area_name,
            r.reference_date,
            r.residents,
            r.male,
            r.female,
            r.basis,
            r.official_url,
            r.sha256,
            "musterland_population",
            f"  {SAMPLE_SOURCE.title}  ",
            f" {SAMPLE_SOURCE.publisher} ",
            f" {SAMPLE_SOURCE.address} ",
            f" {SAMPLE_SOURCE.licence} ",
        )
        for r in sample.rows
    ]

    class _ReleaseCur:
        def __init__(self) -> None:
            self.inserted: list[tuple[Any, ...]] = []
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _ReleaseCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _ReleaseCur:
            q = " ".join(query.split())
            if q.startswith("SELECT licence FROM core.dataset"):
                self._one = ("DL-DE-BY-2.0",)
            elif q.startswith("SELECT name FROM core.area"):
                self._one = ("Musterstadt",)
            elif "FROM bevoelkerung.population" in q:
                self._all = list(padded_loaded)
            elif "FROM core.release" in q:
                self._all = []
            elif q.startswith("INSERT INTO core.release"):
                self._one = (1,)
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [row[1:] for row in self.inserted]
            return self

        def executemany(self, query: str, params: Any) -> None:
            if "INSERT INTO published.bevoelkerung_population" in " ".join(query.split()):
                self.inserted = [tuple(row) for row in params]

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _ReleaseConn:
        def __init__(self) -> None:
            self.cur = _ReleaseCur()

        @contextmanager
        def transaction(self) -> Any:
            yield None

        def cursor(self) -> _ReleaseCur:
            return self.cur

    padded_out = tmp_path / "padded"
    rel_res = release(
        _ReleaseConn(),  # type: ignore[arg-type]
        instance,
        out_dir=padded_out,
        released_by="releaser",
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
    )
    assert rel_res.out_dir is not None
    written_padded = freeze_release(
        _FreezeConn(rel, sample.rows),  # type: ignore[arg-type]
        rel_res.out_dir / "api",
        release=rel.label,
        spec_path=OPENAPI_SPEC,
    )
    assert len(written_padded) == 2
    frozen_list = json.loads(
        (rel_res.out_dir / "api" / "v1" / "population.json").read_text("utf-8")
    )
    assert frozen_list["source"] == SAMPLE_SOURCE.to_dict()


def test_freeze_rejects_tampered_or_missing_release_files_against_manifest_checksums(
    tmp_path: Path,
) -> None:
    """Modifying a byte in ``population.csv`` or deleting a listed file fails ``freeze`` (L3)."""
    sample = _sample_release()
    rel = sample.release
    release_dir = write_release_files(
        tmp_path,
        label=rel.label,
        released_at=rel.released_at if isinstance(rel.released_at, datetime) else datetime.now(UTC),
        licence=rel.licence,
        ars=rel.ars,
        area_name=rel.area_name,
        source=SAMPLE_SOURCE,
        note=rel.note,
        population_rows=[
            (
                r.ars,
                r.area_name,
                r.reference_date,
                r.residents,
                r.male,
                r.female,
                r.basis,
                r.official_url,
                r.sha256,
            )
            for r in sample.rows
        ],
    )

    class _FakeCur:
        def __init__(self) -> None:
            self._one: Any = None
            self._all: list[Any] = []

        def __enter__(self) -> _FakeCur:
            return self

        def __exit__(self, *_exc: object) -> None:
            return None

        def execute(self, query: str, _params: Any = None) -> _FakeCur:
            q = " ".join(query.split())
            if "FROM published.release" in q:
                self._one = (
                    rel.release_id,
                    rel.dataset_id,
                    rel.label,
                    rel.released_at,
                    rel.licence,
                    rel.ars,
                    rel.area_name,
                    rel.note,
                )
            elif "FROM published.bevoelkerung_population" in q:
                self._all = [
                    (
                        r.ars,
                        r.area_name,
                        r.reference_date,
                        r.residents,
                        r.male,
                        r.female,
                        r.basis,
                        r.official_url,
                        r.sha256,
                    )
                    for r in sample.rows
                ]
            return self

        def fetchone(self) -> Any:
            return self._one

        def fetchall(self) -> list[Any]:
            return self._all

    class _FakeConn:
        def cursor(self) -> _FakeCur:
            return _FakeCur()

    conn: Any = _FakeConn()
    csv_path = release_dir / "population.csv"
    original_csv = csv_path.read_bytes()

    # Flip a single byte in population.csv without changing manifest.json -> checksum mismatch.
    csv_path.write_bytes(original_csv.replace(b"1000", b"1001", 1))
    with pytest.raises(ValueError, match=r"population\.csv.*checksum"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)

    # Restore population.csv and delete population.parquet -> missing file error.
    csv_path.write_bytes(original_csv)
    (release_dir / "population.parquet").unlink()
    with pytest.raises(ValueError, match=r"population\.parquet.*missing"):
        freeze_release(conn, release_dir / "api", release=rel.label, spec_path=OPENAPI_SPEC)
