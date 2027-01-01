"""Shared fixtures and synthetic builders for ``packages/wahlen`` tests."""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from election_files import ContestKind, ElectionKind, OptionKind, PostalMode, UnitKind
from malenter.freeze import ContractValidator, load_contract_validator
from malenter.instance import AreaConfig
from wahlen.model import (
    BilingualText,
    ContestRow,
    ElectionInput,
    NoteRow,
    OptionRow,
    ReleaseMeta,
    SourceMeta,
    TurnoutRow,
    UnitContestRow,
    UnitRow,
    VoteRow,
)

PACKAGES_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = PACKAGES_DIR.parent
SPEC_PATH = REPO_ROOT / "spec" / "api" / "wahlen.openapi.yaml"


def _load_sibling_conftest(package: str) -> ModuleType:
    path = PACKAGES_DIR / package / "tests" / "conftest.py"
    name = f"_shared_{package}_conftest"
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        msg = f"Could not load shared test module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_malenter_conftest = _load_sibling_conftest("malenter")
database_url = _malenter_conftest.database_url
second_database_url = _malenter_conftest.second_database_url
sandbox_worker_if_no_bwrap = _malenter_conftest.sandbox_worker_if_no_bwrap
sandbox_worker_without_bwrap = _malenter_conftest.sandbox_worker_without_bwrap


@pytest.fixture
def third_database_url() -> Any:
    """Create a third throwaway PostgreSQL database on the same test cluster."""
    yield from _malenter_conftest._throwaway_database()


INVENTED_ARS = "031590016016"
INVENTED_NAME = "Musterhausen"
INVENTED_AREA = AreaConfig(ars=INVENTED_ARS, name=INVENTED_NAME, level="municipality")
TEST_RELEASE = ReleaseMeta(
    label="2026-12-25.1",
    released_at="2026-12-25T00:00:00Z",
    licence="CC-BY-4.0",
)


@pytest.fixture(scope="session")
def wahlen_spec_path() -> Path:
    """Return the path to ``spec/api/wahlen.openapi.yaml``."""
    return SPEC_PATH


@pytest.fixture(scope="session")
def wahlen_validator(wahlen_spec_path: Path) -> ContractValidator:
    """Return a loaded OpenAPI 3.1 contract validator for ``wahlen``."""
    return load_contract_validator(wahlen_spec_path)


@pytest.fixture(scope="session")
def federal_archive() -> Path:
    """Return the real federal archive path when configured, else skip system tests."""
    raw = os.environ.get("ELECTION_FILES_FEDERAL_ARCHIVE")
    if not raw:
        pytest.skip("ELECTION_FILES_FEDERAL_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_FEDERAL_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def statistik_nord_archive() -> Path:
    """Return the real Statistik Nord election archive path when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_STATISTIK_NORD_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_STATISTIK_NORD_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_STATISTIK_NORD_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def wahlen_sh_archive() -> Path:
    """Return the real wahlen-sh.de election archive path when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_WAHLEN_SH_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_WAHLEN_SH_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_WAHLEN_SH_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def kreis_oh_archive() -> Path:
    """Return the real result files of the county of Ostholstein when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_KREIS_OH_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_KREIS_OH_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_KREIS_OH_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def kreis_ploen_archive() -> Path:
    """Return the real result files of the county of Plön when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_KREIS_PLOEN_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_KREIS_PLOEN_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_KREIS_PLOEN_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def malente_archive() -> Path:
    """Return the real result files of the municipality when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_MALENTE_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_MALENTE_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_MALENTE_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def gerda_archive() -> Path:
    """Return the kept copies of older SH official files (GERDA) when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_GERDA_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_GERDA_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_GERDA_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def statistische_bibliothek_archive() -> Path:
    """Return the printed SH statistical reports archive when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_STATISTISCHE_BIBLIOTHEK_ARCHIVE does not exist: {path}")
    return path


@pytest.fixture(scope="session")
def bundeswahlleiterin_laender_archive() -> Path:
    """Return the Bundeswahlleiterin national/Länder final-result archive when configured, else skip."""
    raw = os.environ.get("ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE", "").strip()
    if not raw:
        pytest.skip("ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE is unset")
    path = Path(raw)
    if not path.is_dir():
        pytest.fail(f"ELECTION_FILES_BUNDESWAHLLEITERIN_LAENDER_ARCHIVE does not exist: {path}")
    return path


def make_source(
    source_id: str,
    *,
    role: str = "primary",
    retrieved_on: date = date(2026, 12, 25),
) -> SourceMeta:
    """Build a valid ``SourceMeta`` for tests."""
    digest = hashlib.sha256(source_id.encode("utf-8")).hexdigest()
    return SourceMeta(
        id=source_id,
        publisher="Test Returning Officer",
        title=f"Test file {source_id}",
        official_url=f"https://example.invalid/elections/{source_id}.zip",
        sha256=digest,
        retrieved_on=retrieved_on,
        licence=None,
        channel="official",
        role="second_source" if role == "second_source" else "primary",
    )


def make_option(
    position: int,
    printed_name: str,
    *,
    kind: OptionKind = "list",
    printed_short: str | None = None,
) -> OptionRow:
    """Build a test ``OptionRow``."""
    return OptionRow(
        position=position,
        kind=kind,
        printed_name=printed_name,
        printed_short=printed_name if printed_short is None else printed_short,
        source_column=printed_name,
    )


def make_unit(
    number: str,
    *,
    kind: UnitKind = "ballot_box",
    postal_mode: PostalMode | None = "separate",
    contest_kind: ContestKind = "second_vote",
    entitled: int | None = 200,
    with_card: int | None = 40,
    voters: int | None = 120,
    invalid: int | None = 2,
    valid: int | None = 118,
    votes: tuple[tuple[int, int | None], ...] = ((1, 60), (2, 58)),
    area_key: str = INVENTED_ARS,
    source_ref: str | None = None,
    printed_name: str | None = None,
    contest_position: int = 1,
) -> UnitRow:
    """Build a single-contest test ``UnitRow``."""
    ref = source_ref or f"fixture.csv:unit-{kind}-{number}"
    return UnitRow(
        area_key=area_key,
        number=number,
        printed_name=printed_name,
        kind=kind,
        postal_mode=postal_mode,
        source_ref=ref,
        contests=(
            UnitContestRow(
                contest_kind=contest_kind,
                contest_position=contest_position,
                turnout=TurnoutRow(
                    entitled=entitled,
                    entitled_with_card=with_card,
                    voters=voters,
                    invalid=invalid,
                    valid=valid,
                ),
                votes=tuple(
                    VoteRow(option_position=pos, votes=val) for pos, val in votes if val is not None
                ),
            ),
        ),
    )


def make_election(
    slug: str,
    *,
    kind: ElectionKind = "federal",
    election_date: date = date(2021, 9, 26),
    contests: tuple[ContestRow, ...] | None = None,
    units: tuple[UnitRow, ...] = (),
    printed_totals: tuple[UnitRow, ...] = (),
    notes: tuple[NoteRow, ...] = (),
    second_source: ElectionInput | None = None,
    second_sources: tuple[ElectionInput, ...] = (),
) -> ElectionInput:
    """Build a minimal valid ``ElectionInput`` for unit tests."""
    default_contests = (
        ContestRow(
            kind="second_vote",
            position=1,
            options=(
                make_option(1, "CDU"),
                make_option(2, "SPD"),
            ),
        ),
    )
    all_seconds = (second_source, *second_sources) if second_source is not None else second_sources
    return ElectionInput(
        slug=slug,
        kind=kind,
        election_date=election_date,
        round=1,
        title=BilingualText(de=f"Wahl {slug}", en=f"Election {slug}"),
        result_status="final",
        contests=default_contests if contests is None else contests,
        units=units,
        printed_totals=printed_totals,
        notes=notes,
        sources=(make_source(f"src-{slug}"),),
        second_sources=all_seconds,
    )


def write_federal_zip(
    path: Path,
    *,
    csv_member: str,
    csv_text: str,
    hinweise_text: str = "Endgültiges Ergebnis",
) -> str:
    """Write a minimal Bundeswahlleiterin-form ZIP archive and return its SHA-256."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(csv_member, csv_text.encode("utf-8-sig"))
        zf.writestr("Hinweise.txt", hinweise_text.encode("utf-8"))
    return hashlib.sha256(path.read_bytes()).hexdigest()


@dataclass(frozen=True)
class WahlenTestHelpers:
    """Bundle of test constants and row/archive builders injected via pytest fixture."""

    repo_root: Path
    invented_ars: str
    invented_area: AreaConfig
    test_release: ReleaseMeta
    make_source: Any
    make_option: Any
    make_unit: Any
    make_election: Any
    write_federal_zip: Any


@pytest.fixture
def invented_municipality(tmp_path: Path) -> Any:
    """Build the invented Lower Saxony municipality fixture covering all 5 special scenarios."""
    path = Path(__file__).resolve().parent / "invented_fixture.py"
    spec = importlib.util.spec_from_file_location("_wahlen_invented_fixture", path)
    if spec is None or spec.loader is None:
        msg = f"Could not load invented fixture module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.build_invented_municipality(tmp_path)


@pytest.fixture
def fake_wahlen_conn_factory() -> Any:
    """Return a factory creating fresh in-memory ``FakeWahlenConn`` instances."""
    path = Path(__file__).resolve().parent / "fake_wahlen_db.py"
    spec = importlib.util.spec_from_file_location("_wahlen_fake_db", path)
    if spec is None or spec.loader is None:
        msg = f"Could not load fake DB module from {path}"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.FakeWahlenConn


@pytest.fixture(scope="session")
def helpers() -> WahlenTestHelpers:
    """Return shared test constants and builders."""
    return WahlenTestHelpers(
        repo_root=REPO_ROOT,
        invented_ars=INVENTED_ARS,
        invented_area=INVENTED_AREA,
        test_release=TEST_RELEASE,
        make_source=make_source,
        make_option=make_option,
        make_unit=make_unit,
        make_election=make_election,
        write_federal_zip=write_federal_zip,
    )


@pytest.fixture(scope="session")
def empty_catalogue(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """Return an empty catalogue directory for self-contained synthetic instance tests."""
    return tmp_path_factory.mktemp("empty_catalogue")


def _declared_wahlen_loads(instance_dir: Path) -> int:
    from wahlen.instance import load_elections_instance

    cfg = load_elections_instance(instance_dir)
    unique_files = {(src.archive, src.file) for decl in cfg.elections for src in decl.sources}
    return len(unique_files)


@pytest.fixture
def declared_wahlen_loads() -> Callable[[Path], int]:
    """Count the election files an instance declares for loading."""
    return _declared_wahlen_loads
