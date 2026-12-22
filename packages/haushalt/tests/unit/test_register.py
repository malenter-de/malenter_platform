"""Unit tests for ``haushalt.register`` dataset catalogue registration."""

from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from typing import Any

import psycopg
import pytest

from haushalt import register as register_mod
from haushalt.instance import DatasetConfig, load_instance
from haushalt.register import (
    RegisterError,
    RegisterOutcome,
    RegisterResult,
    format_register_summary,
    main,
    register_datasets,
)
from malenter import config

pytestmark = pytest.mark.unit


def _write_instance_with_dataset(
    root: Path,
    *,
    title: str = "Haushalt Musterstadt",
    description: str = "Municipal budget plans of Musterstadt",
    licence: str = "CC-BY-4.0",
    cadence: str = "yearly",
    include_dataset: bool = True,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    body = (
        'root_levels = ["Gesamtbudget"]\n'
        '[area]\nars = "999990000000"\nname = "Musterstadt"\nlevel = "municipality"\n'
    )
    if include_dataset:
        body += (
            "\n[datasets.haushalt]\n"
            f'title = "{title}"\n'
            f'description = "{description}"\n'
            f'licence = "{licence}"\n'
            f'cadence = "{cadence}"\n'
        )
    (root / "instance.toml").write_text(body, encoding="utf-8")
    return root


class _FakeDatasetStore:
    def __init__(self, initial: dict[str, tuple[str, str, str, str]] | None = None) -> None:
        self.rows: dict[str, tuple[str, str, str, str]] = dict(initial or {})
        self.fail_privilege = False

    def cursor(self) -> _FakeCursor:
        return _FakeCursor(self)

    @contextmanager
    def transaction(self) -> Any:
        yield None

    def __enter__(self) -> _FakeDatasetStore:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class _FakeCursor:
    def __init__(self, store: _FakeDatasetStore) -> None:
        self._store = store
        self._one: Any = None

    def __enter__(self) -> _FakeCursor:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def execute(self, query: str, params: tuple[Any, ...] = ()) -> _FakeCursor:
        if self._store.fail_privilege:
            msg = "permission denied for table dataset"
            raise psycopg.errors.InsufficientPrivilege(msg)
        q = " ".join(query.split())
        if q.startswith("SELECT title, description, licence, cadence FROM core.dataset"):
            self._one = self._store.rows.get(str(params[0]))
        elif q.startswith("INSERT INTO core.dataset"):
            dataset_id, title, description, licence, cadence = params
            self._store.rows[str(dataset_id)] = (
                str(title),
                str(description),
                str(licence),
                str(cadence),
            )
        elif q.startswith("UPDATE core.dataset"):
            title, description, licence, cadence, dataset_id = params
            self._store.rows[str(dataset_id)] = (
                str(title),
                str(description),
                str(licence),
                str(cadence),
            )
        return self

    def fetchone(self) -> Any:
        return self._one


def test_register_datasets_creates_skips_unchanged_and_updates(tmp_path: Path) -> None:
    inst_dir = _write_instance_with_dataset(tmp_path / "inst")
    instance = load_instance(inst_dir)
    store: Any = _FakeDatasetStore()

    created = register_datasets(store, instance)
    assert created.outcomes == (
        RegisterOutcome(
            dataset=DatasetConfig(
                id="haushalt",
                title="Haushalt Musterstadt",
                description="Municipal budget plans of Musterstadt",
                licence="CC-BY-4.0",
                cadence="yearly",
            ),
            action="created",
        ),
    )
    assert store.rows["haushalt"] == (
        "Haushalt Musterstadt",
        "Municipal budget plans of Musterstadt",
        "CC-BY-4.0",
        "yearly",
    )

    unchanged = register_datasets(store, instance)
    assert unchanged.outcomes[0].action == "unchanged"

    _write_instance_with_dataset(
        inst_dir,
        title="Haushaltsplaene Musterstadt",
        description="Updated description",
    )
    updated_instance = load_instance(inst_dir)
    updated = register_datasets(store, updated_instance)
    assert updated.outcomes[0].action == "updated"
    assert store.rows["haushalt"][0] == "Haushaltsplaene Musterstadt"
    assert store.rows["haushalt"][1] == "Updated description"


def test_register_datasets_rejects_empty_config_and_reports_owner_rights_error(
    tmp_path: Path,
) -> None:
    empty_dir = _write_instance_with_dataset(tmp_path / "empty", include_dataset=False)
    empty_instance = load_instance(empty_dir)
    store: Any = _FakeDatasetStore()

    with pytest.raises(RegisterError, match=r"datasets"):
        register_datasets(store, empty_instance)

    full_dir = _write_instance_with_dataset(tmp_path / "full")
    full_instance = load_instance(full_dir)
    store.fail_privilege = True
    with pytest.raises(RegisterError, match=r"owner"):
        register_datasets(store, full_instance)


def test_format_register_summary_and_cli(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    summary = format_register_summary(
        RegisterResult(
            outcomes=(
                RegisterOutcome(
                    dataset=DatasetConfig(
                        id="haushalt",
                        title="Haushalt Musterstadt",
                        description="Budget plans",
                        licence="CC-BY-4.0",
                        cadence="yearly",
                    ),
                    action="created",
                ),
            )
        )
    )
    assert summary == "haushalt: created (CC-BY-4.0, yearly) — Haushalt Musterstadt"

    inst_dir = _write_instance_with_dataset(tmp_path / "inst")

    def fail_db_url() -> str:
        msg = "MALENTER_DATABASE_URL is not set"
        raise config.ConfigError(msg)

    monkeypatch.setattr(config, "database_url", fail_db_url)
    assert main(["--instance", str(inst_dir)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "MALENTER_DATABASE_URL" in captured.err

    store: Any = _FakeDatasetStore()
    monkeypatch.setattr(config, "database_url", lambda: "postgresql://u:p@127.0.0.1:5433/db")
    monkeypatch.setattr(register_mod.psycopg, "connect", lambda _url: store)

    assert main(["--instance", str(inst_dir)]) == 0
    out_created = capsys.readouterr().out
    assert "haushalt: created" in out_created

    store.fail_privilege = True
    assert main(["--instance", str(inst_dir)]) == 1
    err_priv = capsys.readouterr().err
    assert err_priv.startswith("error:")
    assert "owner" in err_priv.lower()
