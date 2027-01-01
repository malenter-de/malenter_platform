"""Unit tests for ``[[area.former_keys]]`` parsing and date-based ARS lookup."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import pytest

from malenter.instance import (
    AreaConfig,
    FormerAreaKey,
    InstanceConfigError,
    ars_on_date,
    load_instance,
)

pytestmark = pytest.mark.unit

CURRENT_ARS = "990790016016"
FORMER_ARS_NEW = "990720012012"
FORMER_ARS_OLD = "990710005005"


def _write_instance(tmp_path: Path, body: str) -> Path:
    inst = tmp_path / "inst"
    inst.mkdir(exist_ok=True)
    (inst / "instance.toml").write_text(body, encoding="utf-8")
    return inst


def test_instance_without_former_keys_behaves_unchanged(tmp_path: Path) -> None:
    """An instance omitting ``[[area.former_keys]]`` keeps empty former_keys and returns area.ars."""
    inst = _write_instance(
        tmp_path,
        f'[area]\nars = "{CURRENT_ARS}"\nname = "Wiesenbach"\nlevel = "municipality"\n',
    )
    loaded = load_instance(inst)
    assert loaded.area == AreaConfig(
        ars=CURRENT_ARS,
        name="Wiesenbach",
        level="municipality",
        former_keys=(),
    )
    assert ars_on_date(loaded.area, date(1954, 9, 12)) == CURRENT_ARS
    assert ars_on_date(loaded.area, date(2025, 2, 23)) == CURRENT_ARS


def test_single_former_key_switches_on_day_of_change_and_day_after(tmp_path: Path) -> None:
    """``valid_to`` is the last day of the former key; the next day returns the current key."""
    inst = _write_instance(
        tmp_path,
        f"""
[area]
ars = "{CURRENT_ARS}"
name = "Wiesenbach"
level = "municipality"

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31
evidence = "Kreisreform im Musterkreis zum 1. November 2016."
evidence_en = "District reform in Musterkreis effective 1 November 2016."
""".strip()
        + "\n",
    )
    loaded = load_instance(inst)
    assert loaded.area.former_keys == (
        FormerAreaKey(
            ars=FORMER_ARS_NEW,
            valid_to=date(2016, 10, 31),
            evidence="Kreisreform im Musterkreis zum 1. November 2016.",
            evidence_en="District reform in Musterkreis effective 1 November 2016.",
            valid_from=None,
        ),
    )
    assert ars_on_date(loaded.area, date(1980, 10, 5)) == FORMER_ARS_NEW
    assert ars_on_date(loaded.area, date(2016, 10, 31)) == FORMER_ARS_NEW
    assert ars_on_date(loaded.area, date(2016, 11, 1)) == CURRENT_ARS
    assert ars_on_date(loaded.area, date(2025, 2, 23)) == CURRENT_ARS


def test_chain_of_contiguous_former_keys_sorted_and_resolved(tmp_path: Path) -> None:
    """Multiple contiguous former keys (declared out of order, with ISO strings) resolve cleanly."""
    inst = _write_instance(
        tmp_path,
        f"""
[area]
ars = "{CURRENT_ARS}"
name = "Wiesenbach"
level = "municipality"

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_from = "2001-01-01"
valid_to = "2016-10-31"
evidence = "Zweite Gebietsreform."
evidence_en = "Second territorial reform."

[[area.former_keys]]
ars = "{FORMER_ARS_OLD}"
valid_to = 2000-12-31
evidence = "Erster historischer Schlüssel."
evidence_en = "First historical key."
""".strip()
        + "\n",
    )
    loaded = load_instance(inst)
    assert [fk.ars for fk in loaded.area.former_keys] == [FORMER_ARS_OLD, FORMER_ARS_NEW]
    assert ars_on_date(loaded.area, date(1990, 12, 2)) == FORMER_ARS_OLD
    assert ars_on_date(loaded.area, date(2000, 12, 31)) == FORMER_ARS_OLD
    assert ars_on_date(loaded.area, date(2001, 1, 1)) == FORMER_ARS_NEW
    assert ars_on_date(loaded.area, date(2016, 10, 31)) == FORMER_ARS_NEW
    assert ars_on_date(loaded.area, date(2016, 11, 1)) == CURRENT_ARS


def test_date_before_earliest_bounded_valid_from_is_refused(tmp_path: Path) -> None:
    """When the earliest former key sets ``valid_from``, an earlier date raises ValueError."""
    inst = _write_instance(
        tmp_path,
        f"""
[area]
ars = "{CURRENT_ARS}"
name = "Wiesenbach"
level = "municipality"

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_from = 2001-01-01
valid_to = 2016-10-31
evidence = "Schlüssel ab 2001."
evidence_en = "Key from 2001."
""".strip()
        + "\n",
    )
    loaded = load_instance(inst)
    assert ars_on_date(loaded.area, date(2001, 1, 1)) == FORMER_ARS_NEW
    with pytest.raises(ValueError, match=r"1998-09-27.*2001-01-01.*\[\[area\.former_keys\]\]"):
        ars_on_date(loaded.area, date(1998, 9, 27))


@pytest.mark.parametrize(
    ("former_toml", "expected_field", "expected_reason"),
    [
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_OLD}"
valid_to = 2000-12-31
evidence = "Alt."
evidence_en = "Old."

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_from = 2000-12-31
valid_to = 2016-10-31
evidence = "Mittel."
evidence_en = "Middle."
""",
            "area.former_keys[1]",
            "overlaps",
            id="overlap_same_day",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_OLD}"
valid_to = 2000-12-31
evidence = "Alt."
evidence_en = "Old."

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31
evidence = "Auch offen."
evidence_en = "Also open."
""",
            "area.former_keys[1].valid_from",
            "overlaps",
            id="overlap_two_open_starts",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_OLD}"
valid_from = 1990-01-01
valid_to = 2000-12-31
evidence = "Alt."
evidence_en = "Old."

[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_from = 2001-01-02
valid_to = 2016-10-31
evidence = "Lücke."
evidence_en = "Gap."
""",
            "area.former_keys[1]",
            "gap",
            id="gap_between_periods",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_from = 2016-11-01
valid_to = 2016-10-31
evidence = "Verdreht."
evidence_en = "Reversed."
""",
            "area.former_keys[0].valid_from",
            "must not be after valid_to",
            id="valid_from_after_valid_to",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{CURRENT_ARS}"
valid_to = 2016-10-31
evidence = "Aktueller Schlüssel."
evidence_en = "Current key."
""",
            "area.former_keys[0].ars",
            "must not repeat the current area.ars",
            id="current_key_among_former",
        ),
        pytest.param(
            """
[[area.former_keys]]
ars = "99072012"
valid_to = 2016-10-31
evidence = "Achtstellig."
evidence_en = "Eight digits."
""",
            "area.former_keys[0].ars",
            "must be 12 digits",
            id="wrong_digit_count",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
evidence = "Ohne Ende."
evidence_en = "Missing end."
""",
            "area.former_keys[0].valid_to",
            "is missing",
            id="missing_valid_to",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31
evidence = "   "
evidence_en = "English only."
""",
            "area.former_keys[0].evidence",
            "must be a non-empty string",
            id="empty_evidence",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31
evidence = "Nur Deutsch."
evidence_en = ""
""",
            "area.former_keys[0].evidence_en",
            "must be a non-empty string",
            id="empty_evidence_en",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31T00:00:00Z
evidence = "Zeitstempel."
evidence_en = "Timestamp."
""",
            "area.former_keys[0].valid_to",
            "must be a calendar date",
            id="datetime_instead_of_date",
        ),
        pytest.param(
            f"""
[[area.former_keys]]
ars = "{FORMER_ARS_NEW}"
valid_to = 2016-10-31
evidence = "Unbekanntes Feld."
evidence_en = "Unknown field."
extra = "nope"
""",
            "area.former_keys[0].extra",
            "is unknown",
            id="unknown_field",
        ),
    ],
)
def test_invalid_former_keys_are_refused_naming_file_and_field(
    tmp_path: Path,
    former_toml: str,
    expected_field: str,
    expected_reason: str,
) -> None:
    """Every malformed ``[[area.former_keys]]`` entry raises InstanceConfigError naming file and field."""
    inst = _write_instance(
        tmp_path,
        f'[area]\nars = "{CURRENT_ARS}"\nname = "Wiesenbach"\nlevel = "municipality"\n{former_toml}',
    )
    with pytest.raises(InstanceConfigError) as exc_info:
        load_instance(inst)
    msg = str(exc_info.value)
    assert "instance.toml" in msg
    assert expected_field in msg
    assert expected_reason in msg
