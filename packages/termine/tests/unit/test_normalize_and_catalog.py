"""Pure unit tests for normalisation and places/categories catalogues (items 1, 2, 3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from malenter.instance import InstanceConfigError
from termine.catalog import (
    CategoryRule,
    build_place_lookup,
    choose_event_place,
    load_categories_file,
    load_optional_categories,
    load_optional_places,
    load_places_file,
    resolve_category,
    resolve_place_text,
    validate_source_categories,
)
from termine.normalize import normalize_place, normalize_title

pytestmark = pytest.mark.unit


class TestNormalisation:
    """Shared normalisation for titles and places."""

    def test_nfc_casefold_whitespace_dashes_quotes_and_outer_punctuation(self) -> None:
        # NFD vs NFC
        assert normalize_title("Cafe\u0301 \u2013 Konzert!") == normalize_title("Café - Konzert")
        # German ß / ss casefold
        assert normalize_place("Bahnhofstraße 64") == normalize_place("Bahnhofstrasse 64")
        # Dashes unified (hyphen, en-dash, em-dash, minus)
        assert (
            normalize_title("A \u2013 B \u2014 C \u2212 D")
            == normalize_title("A - B - C - D")
            == "a - b - c - d"
        )
        # Double and single quotes unified, outer quotes stripped
        assert normalize_title("\u201eFrühling\u201c") == "frühling"
        assert normalize_title("L\u2019été \u201827") == "l'été '27"
        assert normalize_title("Konzert \u00abLive\u00bb im Park") == 'konzert "live" im park'
        assert normalize_title("Konzert \u00abLive\u00bb") == normalize_title('Konzert "Live"')
        # Whitespace runs (NBSP, tabs, newlines) collapsed
        assert normalize_place("  Rathaus\u00a0\t\nNeubach  ") == "rathaus neubach"
        # Punctuation at both ends dropped, words/numbers/brackets preserved
        assert normalize_title("--- 50 Jahre (Eintritt frei)! ---") == "50 jahre (eintritt frei)"
        assert normalize_title("(Probe) [2027]") == "(probe) [2027]"
        assert normalize_place("Immenhof-Museum e.V.") == "immenhof-museum e.v"


class TestPlacesCatalogValidation:
    """Item 1: strict places.toml validation and optionality."""

    def test_missing_places_and_categories_files_return_none(self, tmp_path: Path) -> None:
        assert load_optional_places(tmp_path) is None
        assert load_optional_categories(tmp_path) is None

    def test_valid_places_with_all_three_area_modes(self, tmp_path: Path) -> None:
        p = tmp_path / "places.toml"
        p.write_text(
            "[[place]]\n"
            'slug = "rathaus"\n'
            'name = "Rathaus Neubach"\n'
            'aliases = ["Rathaus, Hauptstr. 1"]\n'
            'address = "Hauptstr. 1, 99999 Neubach"\n'
            'area = "altbach"\n\n'
            "[[place]]\n"
            'slug = "kapelle-nachbarort"\n'
            'name = "Kapelle Nachbarort"\n'
            "outside = true\n\n"
            "[[place]]\n"
            'slug = "buergerhaus"\n'
            'name = "Bürgerhaus"\n'
            "area_open = true\n",
            encoding="utf-8",
        )
        cat = load_places_file(p, known_areas={"altbach"})
        assert [pl.slug for pl in cat.places] == ["rathaus", "kapelle-nachbarort", "buergerhaus"]
        assert cat.places[0].area == "altbach"
        assert cat.places[1].outside is True
        assert cat.places[2].area_open is True

    @pytest.mark.parametrize(
        ("toml_text", "match_re"),
        [
            (
                "extra = 1\n",
                r"places\.toml.*extra.*unknown",
            ),
            (
                '[[place]]\nslug = "a"\nname = "A"\narea_open = true\nbogus = 1\n',
                r"places\.toml.*place\[0\].*bogus.*unknown",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Ort A"\narea_open = true\n\n'
                '[[place]]\nslug = "a"\nname = "Ort B"\narea_open = true\n',
                r"places\.toml.*place\[1\].*'a'.*duplicates",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Rathaus Neubach"\narea_open = true\n\n'
                '[[place]]\nslug = "b"\nname = "Bürgeramt"\naliases = ["rathaus  neubach!"]\narea_open = true\n',
                r"places\.toml.*place\[1\].*'b'.*collides.*'a'",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Ort A"\n',
                r"places\.toml.*place\[0\].*'a'.*exactly one",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Ort A"\narea = "altbach"\noutside = true\n',
                r"places\.toml.*place\[0\].*'a'.*exactly one",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Ort A"\noutside = true\narea_open = true\n',
                r"places\.toml.*place\[0\].*'a'.*exactly one",
            ),
            (
                '[[place]]\nslug = "a"\nname = "Ort A"\narea = "nonexistent"\n',
                r"places\.toml.*place\[0\].*'a'.*unknown core area",
            ),
        ],
    )
    def test_invalid_places_refused_naming_file_and_entry(
        self, tmp_path: Path, toml_text: str, match_re: str
    ) -> None:
        p = tmp_path / "places.toml"
        p.write_text(toml_text, encoding="utf-8")
        with pytest.raises(InstanceConfigError, match=match_re):
            load_places_file(p, known_areas={"altbach"})


class TestCategoriesCatalogAndPureResolvers:
    """Items 1, 2, 3: categories.toml validation, exact place matching, majority place, ordered category rules."""

    def test_invalid_categories_and_source_default_refused(
        self, tmp_path: Path, termine_helpers: Any
    ) -> None:
        p = tmp_path / "categories.toml"
        p.write_text("extra = 1\n", encoding="utf-8")
        with pytest.raises(InstanceConfigError, match=r"categories\.toml.*extra"):
            load_categories_file(p)

        p.write_text(
            '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n\n'
            '[[category]]\nslug = "kirche"\nname = { de = "Kirche 2", en = "Church 2" }\n',
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match=r"categories\.toml.*duplicates"):
            load_categories_file(p)

        p.write_text(
            '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n\n'
            '[[rule]]\nmatch = "Sport"\ncategory = "undeclared"\n',
            encoding="utf-8",
        )
        with pytest.raises(InstanceConfigError, match=r"categories\.toml.*undeclared"):
            load_categories_file(p)

        p.write_text(
            '[[category]]\nslug = "kirche"\nname = { de = "Kirche", en = "Church" }\n',
            encoding="utf-8",
        )
        cats = load_categories_file(p)
        src = termine_helpers.make_source("club", default_category="vereine")
        with pytest.raises(InstanceConfigError, match=r"default_category.*vereine"):
            validate_source_categories({"club": src}, cats)

    def test_exact_place_resolution_never_guesses_from_partial_name(self, tmp_path: Path) -> None:
        p = tmp_path / "places.toml"
        p.write_text(
            "[[place]]\n"
            'slug = "kurpark"\n'
            'name = "Kurpark Neubach"\n'
            'aliases = ["Kurpark Neubach, Parkstr. 1"]\n'
            "area_open = true\n",
            encoding="utf-8",
        )
        lookup = build_place_lookup(load_places_file(p).places)
        assert resolve_place_text("Kurpark Neubach", lookup) is not None
        assert resolve_place_text("  kurpark  neubach! ", lookup) is not None
        assert resolve_place_text("Kurpark Neubach, Parkstr. 1", lookup) is not None
        # Partial name or extra words must NEVER match!
        assert resolve_place_text("Kurpark", lookup) is None
        assert resolve_place_text("Kurpark Neubach (Nord)", lookup) is None
        assert resolve_place_text(None, lookup) is None

    def test_choose_event_place_majority_and_ties(self) -> None:
        assert choose_event_place(["a", "a", "b"], leading_place="b") == "a"
        # Tie between known place and None -> None so unmatched date never falsely inherits place.
        assert choose_event_place(["a", None], leading_place="a") is None
        # Tie between two known places prefers leading place, else deterministic tie_key.
        assert choose_event_place(["a", "b"], leading_place="b") == "b"
        assert choose_event_place(["b", "a"], leading_place=None) == "a"

    def test_resolve_category_first_rule_in_file_order_wins(self) -> None:
        rules = (
            CategoryRule(match="Gottesdienst", normalized_match="gottesdienst", category="kirche"),
            CategoryRule(match="Kultur", normalized_match="kultur", category="veranstaltungen"),
        )
        # Even though "Kultur" comes first in categories_text, "Gottesdienst" stands first in rules.
        assert (
            resolve_category(["Kultur", "Gottesdienst!"], default_category="vereine", rules=rules)
            == "kirche"
        )
        assert resolve_category(["Unbekannt"], default_category="vereine", rules=rules) == "vereine"
        assert resolve_category([], default_category="vereine", rules=rules) == "vereine"
