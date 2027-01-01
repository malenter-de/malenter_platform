"""Unit tests for the project's own gate stages in ``scripts/project_checks.py``."""

from __future__ import annotations

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest

pytestmark = pytest.mark.unit

REPO_ROOT = Path(__file__).resolve().parents[4]


def _load_project_checks() -> ModuleType:
    scripts_dir = REPO_ROOT / "scripts"
    import sys

    added = str(scripts_dir) not in sys.path
    if added:
        sys.path.insert(0, str(scripts_dir))
    try:
        spec = importlib.util.spec_from_file_location(
            "_test_project_checks", scripts_dir / "project_checks.py"
        )
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        if added:
            sys.path.remove(str(scripts_dir))


def test_shared_mechanics_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_shared_mechanics_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Shared Mechanics" in stage_names
    assert "Shared Mechanics" in mod.STAGE_INPUTS


def test_file_length_cap_stage_is_removed() -> None:
    """The 600-line file length cap stage and its finder are removed."""
    mod = _load_project_checks()
    assert not hasattr(mod, "find_file_length_violations")
    stage_names = [name for name, _fn in mod.STAGES]
    assert "File Length" not in stage_names
    assert "File Length" not in mod.STAGE_INPUTS


def test_shared_mechanics_stage_goes_red_on_python_duplicate_and_malenter_owned_symbol(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    pkg_a = tmp_path / "packages/alpha/src/alpha"
    pkg_b = tmp_path / "packages/beta/src/beta"
    pkg_a.mkdir(parents=True)
    pkg_b.mkdir(parents=True)

    duplicate_fn = (
        "def compute_helper(values: list[int]) -> int:\n"
        "    total = 0\n"
        "    for item in values:\n"
        "        total += item * 2\n"
        "    return total\n"
    )
    (pkg_a / "work.py").write_text(duplicate_fn, encoding="utf-8")
    (pkg_b / "work.py").write_text(
        duplicate_fn + "\ndef sha256_file(path: str) -> str:\n    return path\n",
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("compute_helper" in v and "AST similarity" in v for v in violations)
    assert any("sha256_file" in v and "packages/malenter" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_copy_from_malenter(tmp_path: Path) -> None:
    mod = _load_project_checks()
    core_dir = tmp_path / "packages/malenter/src/malenter"
    app_dir = tmp_path / "packages/alpha/src/alpha"
    core_dir.mkdir(parents=True)
    app_dir.mkdir(parents=True)

    shared_fn = (
        "def ensure_custom_entity(values: list[int]) -> int:\n"
        "    total = 0\n"
        "    for item in values:\n"
        "        total += item + 1\n"
        "    return total\n"
    )
    (core_dir / "shared.py").write_text(shared_fn, encoding="utf-8")
    (app_dir / "shared.py").write_text(shared_fn, encoding="utf-8")

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any(
        "packages/alpha/src/alpha/shared.py" in v and "ensure_custom_entity" in v
        for v in violations
    )


def test_shared_mechanics_stage_goes_red_on_web_api_duplication(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    (api_dir / "dataset.ts").write_text(
        (
            "const ARS_PATTERN = /^[0-9]{12}$/;\n"
            "function assertArs(ars: string): void { if (!ARS_PATTERN.test(ars)) throw new Error(); }\n"
            "function formatAreaLabel(ars: string): string { return ars; }\n"
        ),
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("dataset.ts" in v and "ARS_PATTERN" in v for v in violations)
    assert any("dataset.ts" in v and "assertArs" in v for v in violations)
    assert any("dataset.ts" in v and "formatAreaLabel" in v for v in violations)


def test_shared_mechanics_stage_checks_topics_and_index_ts(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    snippet = "function assertArs(ars: string): void { if (!ars) throw new Error(); }\n"
    (api_dir / "topics.ts").write_text(snippet, "utf-8")
    (api_dir / "index.ts").write_text(snippet, "utf-8")

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("topics.ts" in v and "assertArs" in v for v in violations)
    assert any("index.ts" in v and "assertArs" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_read_file_sync(tmp_path: Path) -> None:
    mod = _load_project_checks()
    api_dir = tmp_path / "web/portal/src/lib/api"
    api_dir.mkdir(parents=True)
    (api_dir / "frozen.ts").write_text("export const ARS_PATTERN = /^[0-9]{12}$/;\n", "utf-8")
    (api_dir / "extra.ts").write_text(
        'import { readFileSync } from "node:fs";\nexport const raw = readFileSync("a.toml", "utf8");\n',
        encoding="utf-8",
    )

    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={},
        allowed_web_exceptions={},
    )
    assert any("extra.ts" in v and "readFile" in v for v in violations)


def test_shared_mechanics_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_shared_mechanics_violations(
        tmp_path,
        allowed_py_duplicates={("packages/alpha/src/alpha/x.py", "gone"): "old reason"},
        allowed_web_exceptions={("web/portal/src/lib/api/x.ts", "readFile"): "old reason"},
    )
    assert any("stale ALLOWED_PY_DUPLICATES" in v and "gone" in v for v in violations)
    assert any("stale ALLOWED_WEB_API_EXCEPTIONS" in v and "readFile" in v for v in violations)


def test_shared_mechanics_allowlists_cannot_grow_past_pinned_keys() -> None:
    """Pin the maximum allowed exception keys so both allowlists may only shrink."""
    mod = _load_project_checks()
    pinned_py = {
        ("packages/haushalt/src/haushalt/release.py", "_populate_release_dir"),
        ("packages/haushalt/src/haushalt/release.py", "_stage_release_files"),
        ("packages/finanzstatistik/src/finanzstatistik/release.py", "write_release_files"),
        ("packages/finanzstatistik/src/finanzstatistik/release.py", "format_release_summary"),
        ("packages/finanzstatistik/src/finanzstatistik/debt_reader.py", "_norm_cell"),
        ("packages/finanzstatistik/src/finanzstatistik/debt_reader.py", "_cell_at"),
        ("packages/finanzstatistik/src/finanzstatistik/realsteuer_reader.py", "_cell_at"),
    }
    pinned_web = {
        ("web/haushalt/src/lib/api/client.ts", "JSON.parse"),
        ("web/haushalt/src/lib/api/client.ts", "readFile"),
        ("web/haushalt/src/lib/api/finance-stats.ts", "readFile"),
        ("web/haushalt/src/lib/api/instance.ts", "readFile"),
    }
    assert set(mod.ALLOWED_PY_DUPLICATES) <= pinned_py
    assert set(mod.ALLOWED_WEB_API_EXCEPTIONS) <= pinned_web


def test_portal_domain_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_portal_domain_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Portal Domain" in stage_names
    assert "Portal Domain" in mod.STAGE_INPUTS
    assert set(mod.ALLOWED_PORTAL_DOMAIN_EXCEPTIONS) == set()


def test_portal_domain_stage_goes_red_on_literal_in_every_guarded_location(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    # Construct the forbidden domain dynamically so this test file itself stays clean.
    forbidden = "malenter" + ".de"
    targets = [
        "web/haushalt/src/i18n/routes.ts",
        "web/haushalt/scripts/check-llms-urls.mjs",
        "web/haushalt/astro.config.mjs",
        "packages/haushalt/src/haushalt/example.py",
        "scripts/check-live.sh",
        ".github/workflows/live.yml",
    ]
    for rel in targets:
        file_path = tmp_path / rel
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    violations = mod.find_portal_domain_violations(tmp_path, allowed_files={})
    for rel in targets:
        assert any(rel in v for v in violations), f"expected violation for {rel}, got {violations}"


def test_portal_domain_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_portal_domain_violations(
        tmp_path,
        allowed_files={"web/haushalt/src/gone.ts": "stale reason"},
    )
    assert any("stale ALLOWED_PORTAL_DOMAIN_EXCEPTIONS" in v and "gone.ts" in v for v in violations)


def test_portal_domain_stage_scans_checkout_under_dist_parent(tmp_path: Path) -> None:
    """Skip directories apply relative to root, never to parent directories above it."""
    mod = _load_project_checks()
    forbidden = "malenter" + ".de"
    repo_root = tmp_path / "dist" / "checkout"
    bad_file = repo_root / "web/haushalt/src/example.ts"
    bad_file.parent.mkdir(parents=True)
    bad_file.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    # A genuine dist/ directory inside the checkout must still be skipped.
    built_file = repo_root / "web/haushalt/src/dist/built.ts"
    built_file.parent.mkdir(parents=True)
    built_file.write_text(f'const url = "https://haushalt.{forbidden}";\n', encoding="utf-8")

    violations = mod.find_portal_domain_violations(repo_root, allowed_files={})
    assert any("web/haushalt/src/example.ts" in v for v in violations), (
        f"expected violation under dist/checkout parent, got {violations}"
    )
    assert not any("web/haushalt/src/dist/built.ts" in v for v in violations)


def test_form_rows_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_form_row_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Form Rows" in stage_names
    assert "Form Rows" in mod.STAGE_INPUTS
    assert set(mod.ALLOWED_FORM_ROW_EXCEPTIONS) == set()


def test_form_rows_stage_goes_red_on_comparisons_lists_lookups_and_sql(tmp_path: Path) -> None:
    mod = _load_project_checks()
    src_dir = tmp_path / "packages/haushalt/src/haushalt"
    src_dir.mkdir(parents=True)

    (src_dir / "bad_compare.py").write_text(
        "def f(row_no: int, row: str) -> bool:\n"
        "    return row_no == 36 or row_no <= 22 or row == '43'\n",
        encoding="utf-8",
    )
    (src_dir / "bad_const.py").write_text(
        "RESULT_TOTAL_ROWS = (10, 18, 26)\n"
        "_FINANCING_ROWS = frozenset({37, 38, 39})\n"
        "_SUMMABLE = {'result': {str(r) for r in range(1, 23)}}\n",
        encoding="utf-8",
    )
    (src_dir / "bad_sql.py").write_text(
        'QUERY = "SELECT row_no FROM haushalt.line WHERE l.row_no IN (10, 17, 22)"\n',
        encoding="utf-8",
    )
    (src_dir / "bad_lookup.py").write_text(
        "def g(by_row: dict[int, int], cash_vals: dict[tuple[int, str], int], k: str) -> int:\n"
        "    if (44, k) in cash_vals:\n"
        "        return cash_vals[(44, k)]\n"
        "    return sum(by_row.get(rn, 0) for rn in range(37, 43)) + by_row.get(10, 0)\n",
        encoding="utf-8",
    )

    violations = mod.find_form_row_violations(tmp_path, allowed_files={})
    assert any("bad_compare.py" in v and "row-number comparison" in v for v in violations)
    assert any("bad_const.py" in v and "RESULT_TOTAL_ROWS" in v for v in violations)
    assert any("bad_const.py" in v and "_FINANCING_ROWS" in v for v in violations)
    assert any("bad_const.py" in v and "_SUMMABLE" in v for v in violations)
    assert any("bad_sql.py" in v and "SQL row_no literal" in v for v in violations)
    assert any("bad_lookup.py" in v and "tuple membership" in v for v in violations)
    assert any("bad_lookup.py" in v and "row-number subscript" in v for v in violations)
    assert any("bad_lookup.py" in v and "row-number comprehension" in v for v in violations)
    assert any("bad_lookup.py" in v and "row-number lookup" in v for v in violations)


def test_form_rows_stage_allows_positivity_checks_tuple_indexing_and_state_forms(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    src_dir = tmp_path / "packages/haushalt/src/haushalt"
    src_dir.mkdir(parents=True)
    state_dir = tmp_path / "packages/haushaltsrecht/src/haushaltsrecht"
    state_dir.mkdir(parents=True)

    # Generic positivity validation, DB tuple indexing and length checks stay allowed.
    (src_dir / "clean.py").write_text(
        "def ok(row_no: int, rows: list[tuple[int, int]]) -> int:\n"
        "    if row_no <= 0 or row_no < 1:\n"
        "        raise ValueError('must be positive')\n"
        "    total = 0\n"
        "    for row in rows:\n"
        "        if len(rows) > 2:\n"
        "            total += int(row[0]) + int(row[1])\n"
        "    return total\n",
        encoding="utf-8",
    )
    # State forms live outside packages/haushalt/src and are never flagged.
    (state_dir / "state_forms.py").write_text(
        "RESULT_TOTAL_ROWS = (10, 18, 26)\n",
        encoding="utf-8",
    )

    assert mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={}) == []


def test_form_rows_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_form_row_violations(
        tmp_path,
        allowed_files={"packages/haushalt/src/haushalt/gone.py": "stale reason"},
    )
    assert any("stale ALLOWED_FORM_ROW_EXCEPTIONS" in v and "gone.py" in v for v in violations)


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        (
            "number_compare",
            "def f(number: int) -> bool:\n    return number < 17 or number == 24 or 17 < number < 24\n",
        ),
        (
            "summary_rows_ifexp",
            "def f(overall: bool) -> set[int]:\n"
            "    summary_rows = {10, 17, 22} if overall else {10, 18, 26}\n"
            "    return summary_rows\n",
        ),
        (
            "exp_row_ifexp",
            "def f(is_27: bool) -> int:\n    exp_row = 19 if is_27 else 18\n    return exp_row\n",
        ),
        (
            "generic_map_tuple_get",
            "def f(m: dict[tuple[int, str], int], ckey: str) -> int:\n"
            "    return m.get((36, ckey), 0)\n",
        ),
        (
            "generic_map_ifexp_tuple_get",
            "def f(m: dict[tuple[int, str], int], is_27: bool, ckey: str) -> int:\n"
            "    return m.get((27 if is_27 else 26, ckey), 0)\n",
        ),
        (
            "dict_literal_get",
            "def f(row_no: int) -> str | None:\n"
            '    return {23: "reserve_drawdown", 24: "result_after_reserve"}.get(row_no)\n',
        ),
        (
            "bare_row_string_list_and_tuple",
            "def f(group: tuple[str, int], sign: int) -> tuple[list[str], tuple[str, int]]:\n"
            '    return [group[0], "43"], ("43", sign)\n',
        ),
        (
            "subrow_code_compare",
            'def f(subrow: object) -> bool:\n    return getattr(subrow, "code", "") == "35c"\n',
        ),
        (
            "subrow_attr_compare",
            'def f(subrow: object) -> bool:\n    return subrow.code == "35c"\n',
        ),
        (
            "int_cast_row_compare",
            "def f(row: str) -> bool:\n    return int(row) == 36\n",
        ),
        (
            "int_cast_subscript_row_no_compare",
            'def f(line: dict[str, str]) -> bool:\n    return int(line["row_no"]) == 36\n',
        ),
        (
            "neutral_const_tuple_membership",
            "SUMS = (10, 18, 26)\n\ndef f(ln: object) -> bool:\n    return ln.row_no in SUMS\n",
        ),
        (
            "neutral_const_scalar_compare",
            "INCOME = 10\n\ndef f(ln: object) -> bool:\n    return ln.row_no == INCOME\n",
        ),
        (
            "keyword_row_no_literal",
            "def f(g: object) -> object:\n    return g(row_no=36)\n",
        ),
        (
            "match_row_no_case",
            "def f(row_no: int) -> bool:\n"
            "    match row_no:\n"
            "        case 36:\n"
            "            return True\n"
            "        case _:\n"
            "            return False\n",
        ),
        (
            "row_second_in_tuple_key",
            "def f(pages: dict[tuple[str, int], int]) -> int:\n"
            '    return pages.get(("financial", 36), 1)\n',
        ),
        (
            "sql_any_array_literal",
            'SQL = "SELECT amount FROM t WHERE row_no = ANY(ARRAY[10, 17])"\n',
        ),
    ],
)
def test_form_rows_stage_goes_red_on_every_removed_shape_and_subrow(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    mod = _load_project_checks()
    src_dir = tmp_path / "packages/haushalt/src/haushalt"
    src_dir.mkdir(parents=True)
    target = src_dir / f"{name}.py"
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_form_row_violations(tmp_path, allowed_files={})
    assert any(f"{name}.py" in v for v in violations), (
        f"expected Form Rows violation for {name}, got {violations}"
    )


@pytest.mark.parametrize(
    ("name", "rel_path", "expected_rule", "snippet"),
    [
        (
            "feeds_const",
            "web/haushalt/src/lib/explain-props.ts",
            "feeds-const",
            "const FEEDS_ORDINARY_INCOME = 10;\n",
        ),
        (
            "accounts_feeds_const",
            "web/haushalt/src/lib/accounts-kinds.ts",
            "feeds-const",
            "const ACCOUNTS_FEEDS_FINANCIAL = 21;\n",
        ),
        (
            "feeds_property_access",
            "web/haushalt/src/lib/income.ts",
            "feeds-property",
            "export const isInc = (k: { feeds: number }) => k.feeds === 10;\n",
        ),
        (
            "feeds_filter_prop",
            "web/haushalt/src/views/IncomeOverview.astro",
            "feeds-property",
            "const opts = { feedsFilter: new Set([10]) };\n",
        ),
        (
            "form_row_const",
            "web/haushalt/src/lib/income.ts",
            "form-row-const",
            "export const TAXES_INCOME_ROW = 1;\n",
        ),
        (
            "row_equality_compare",
            "web/haushalt/src/lib/compact-brief.ts",
            "row-number-comparison",
            "export const isTax = (k: { row: number }) => k.row === 1;\n",
        ),
        (
            "row_yoda_compare",
            "web/haushalt/src/lib/corrections.ts",
            "row-number-comparison",
            "export const isTransfer = (row: number) => 15 === row;\n",
        ),
        (
            "row_range_compare",
            "web/haushalt/src/lib/topics.ts",
            "row-number-comparison",
            "export const isIncRow = (row: number) => row >= 1 && row <= 9;\n",
        ),
        (
            "row_signed_total_threshold",
            "web/haushalt/src/views/Unit.astro",
            "row-number-comparison",
            "export const signed = (line: { row: number }) => line.row >= 22;\n",
        ),
        (
            "row_switch_cases",
            "web/haushalt/src/lib/explain-props.ts",
            "row-number-switch",
            "export function f(row: number) { switch (row) { case 19: return 20; default: return row; } }\n",
        ),
        (
            "row_filter_set_literal",
            "web/haushalt/src/views/IncomeOverview.astro",
            "row-literal-set-or-array",
            "const notice = { rowFilter: new Set([15, 21]) };\n",
        ),
        (
            "row_array_includes",
            "web/haushalt/src/lib/corrections.ts",
            "row-literal-set-or-array",
            "export const isInternal = (row: number) => [24, 25].includes(row);\n",
        ),
        (
            "removed_kind_slug_symbol",
            "web/haushalt/src/i18n/routes.ts",
            "row-keyed-kind-symbol",
            "export const FIXED_INCOME_KIND_SLUGS = {};\n",
        ),
        (
            "explain_copy_kinds_map",
            "web/haushalt/src/copy/explain-de.ts",
            "explain-row-kinds-map",
            'export const explainDe = { kinds: { "1": "Steuern" } };\n',
        ),
        (
            "row_keyed_record_map",
            "web/haushalt/src/i18n/routes.ts",
            "row-keyed-kind-map",
            'const LABELS: Record<number, string> = { 1: "Steuern", 2: "Zuwendungen" };\n',
        ),
        (
            "other_income_label_regex",
            "web/haushalt/src/lib/flow.ts",
            "other-income-label-regex",
            "export const isOther = (label: string) => /(?:sonstige|übrige).*ertr[äa]ge/i.test(label);\n",
        ),
        (
            "internal_charges_label_regex",
            "web/haushalt/src/views/Unit.astro",
            "internal-charges-label-regex",
            "const hasInternal = (line: { label: string }) => /interne[n]?\\s+leistungsbeziehungen/i.test(line.label);\n",
        ),
        # Review 1 L3: close variants of forbidden row/feeds/map patterns.
        (
            "named_set_has_row",
            "web/haushalt/src/lib/income.ts",
            "row-literal-set-or-array",
            "const INCOME = new Set([1, 2, 3]);\nexport const f = (k: { row: number }) => INCOME.has(k.row);\n",
        ),
        (
            "named_array_includes_row",
            "web/haushalt/src/lib/income.ts",
            "row-literal-set-or-array",
            "const INCOME = [1, 2, 3];\nexport const f = (k: { row: number }) => INCOME.includes(k.row);\n",
        ),
        (
            "camel_case_row_compare",
            "web/haushalt/src/lib/plan-header.ts",
            "row-number-comparison",
            "export const isInt = (kindRow: number) => kindRow === 21;\n",
        ),
        (
            "camel_case_row_const",
            "web/haushalt/src/lib/income.ts",
            "form-row-const",
            "const taxesRow = 1;\nexport const x = taxesRow;\n",
        ),
        (
            "named_row_map_subscript",
            "web/haushalt/src/i18n/routes.ts",
            "row-keyed-kind-map",
            'const NAMES = { 1: "Steuern" };\nexport const f = (k: { row: number }) => NAMES[k.row];\n',
        ),
        (
            "feeds_bracket_access",
            "web/haushalt/src/lib/income.ts",
            "feeds-property",
            'export const f = (k: Record<string, unknown>) => k["feeds"];\n',
        ),
        (
            "kind_helper_literal_row_arg",
            "web/haushalt/src/views/Development.astro",
            "row-literal-call-arg",
            "export const taxes = getRootKindAmount(root, 1, col);\n",
        ),
        # Review 2 L4: renamed scalar constant, array rowFilter, and other statutory row-label regexes.
        (
            "renamed_row_const_compare",
            "web/haushalt/src/lib/income.ts",
            "row-number-comparison",
            "const INTEREST = 21;\nexport const f = (k: { row: number }) => k.row === INTEREST;\n",
        ),
        (
            "row_filter_array_literal",
            "web/haushalt/src/lib/income.ts",
            "row-literal-set-or-array",
            "export const opts = { rowFilter: [15, 21] };\n",
        ),
        (
            "interest_label_regex",
            "web/haushalt/src/lib/income.ts",
            "row-label-regex",
            "export const isInt = (line: { label: string }) => /^zinsen/i.test(line.label);\n",
        ),
        # Review 3 L6: string-method label matches (.includes / .startsWith), row enums, and numeric Map lookups.
        (
            "l6_label_includes_zinsen",
            "web/haushalt/src/lib/income.ts",
            "row-label-regex",
            'export const isInt = (line: { label: string }) => line.label.toLowerCase().includes("zinsen");\n',
        ),
        (
            "l6_label_starts_with_steuern",
            "web/haushalt/src/lib/income.ts",
            "row-label-regex",
            'export const isTax = (kind: { label: string }) => kind.label.startsWith("Steuern");\n',
        ),
        (
            "l6_form_row_enum",
            "web/haushalt/src/lib/income.ts",
            "form-row-const",
            "enum FormRow { Taxes = 1, Interest = 21 }\n",
        ),
        (
            "l6_numeric_row_map_get",
            "web/haushalt/src/lib/income.ts",
            "row-keyed-kind-map",
            'const SLUGS = new Map([[1, "steuern"]]);\nexport const f = (k: { row: number }) => SLUGS.get(k.row);\n',
        ),
        (
            "low7_form_row_enum_newline",
            "web/haushalt/src/lib/income.ts",
            "form-row-const",
            "enum\nFormRow { Taxes = 1, Interest = 21 }\n",
        ),
        (
            "low7_numeric_row_map_newline",
            "web/haushalt/src/lib/income.ts",
            "row-keyed-kind-map",
            'const SLUGS = new\nMap([[1, "steuern"]]);\nexport const f = (k: { row: number }) => SLUGS.get(k.row);\n',
        ),
    ],
)
def test_form_rows_stage_goes_red_on_web_form_rows_and_label_regexes(
    tmp_path: Path,
    name: str,
    rel_path: str,
    expected_rule: str,
    snippet: str,
) -> None:
    """Form Rows stage covers web/*/src/** and refuses every removed row/feeds/label pattern."""
    mod = _load_project_checks()
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={})
    assert any(rel_path in v and expected_rule in v for v in violations), (
        f"expected {expected_rule} violation for {name} in {rel_path}, got {violations}"
    )


def test_form_rows_stage_allows_clean_web_block_and_slug_reads(tmp_path: Path) -> None:
    """Clean block/slug/plain-name reads, positivity checks, and copy prose stay allowed."""
    mod = _load_project_checks()
    lib_dir = tmp_path / "web/haushalt/src/lib"
    copy_dir = tmp_path / "web/haushalt/src/copy"
    lib_dir.mkdir(parents=True)
    copy_dir.mkdir(parents=True)

    (lib_dir / "clean.ts").write_text(
        "// Comments mentioning FEEDS_ORDINARY_INCOME or row === 15 are ignored.\n"
        'export const isInc = (k: { block: string; row: number }) => k.block === "ordinary_income" && k.row > 0;\n'
        "export const sameRow = (a: { row: number }, b: { row: number }) => a.row === b.row;\n"
        'export const fin = sumKindsBySign(kinds, "financial", 1, idx);\n',
        encoding="utf-8",
    )
    (lib_dir / "terms.ts").write_text(
        'export const TERMS = [{ termId: "interne-leistungsbeziehungen", phrase: "interne Leistungsbeziehungen" }];\n',
        encoding="utf-8",
    )
    (copy_dir / "de.ts").write_text(
        'export const de = { note: "sonstige Erträge und interne Leistungsbeziehungen" };\n',
        encoding="utf-8",
    )

    assert mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={}) == []
    assert "web/*/src/**" in mod.STAGE_INPUTS["Form Rows"]


def test_form_rows_stage_explicit_web_allowlist_and_stale_detection(tmp_path: Path) -> None:
    """Review 1 L4: web Form Rows exemptions live in ALLOWED_WEB_FORM_ROW_EXCEPTIONS, never hidden in code."""
    mod = _load_project_checks()
    pinned_web = {
        ("web/haushalt/src/lib/corrections.ts", "internal-charges-label-regex"),
    }
    assert set(mod.ALLOWED_WEB_FORM_ROW_EXCEPTIONS) <= pinned_web

    # Without the explicit allowlist entry, the glossary regex in corrections.ts is flagged.
    corr = tmp_path / "web/haushalt/src/lib/corrections.ts"
    corr.parent.mkdir(parents=True)
    corr.write_text(
        'const PATS = [["interne-leistungsbeziehungen", /\\binterne[n]?\\s+Leistungsbeziehungen\\b/i]];\n',
        encoding="utf-8",
    )
    violations_without = mod.find_form_row_violations(
        tmp_path, allowed_files={}, allowed_web_exceptions={}
    )
    assert any(
        "corrections.ts" in v and "internal-charges-label-regex" in v for v in violations_without
    ), f"expected un-exempted corrections.ts regex to fail, got {violations_without}"

    # With the explicit allowlist entry it passes, while a stale entry turns the gate red.
    assert (
        mod.find_form_row_violations(
            tmp_path,
            allowed_files={},
            allowed_web_exceptions={
                ("web/haushalt/src/lib/corrections.ts", "internal-charges-label-regex"): "glossary"
            },
        )
        == []
    )
    stale = mod.find_form_row_violations(
        tmp_path,
        allowed_files={},
        allowed_web_exceptions={
            ("web/haushalt/src/lib/gone.ts", "internal-charges-label-regex"): "stale"
        },
    )
    assert any("stale ALLOWED_WEB_FORM_ROW_EXCEPTIONS" in v and "gone.ts" in v for v in stale)


def test_form_rows_stage_goes_red_when_row_meta_json_drifts(tmp_path: Path) -> None:
    """Review 1 M1: Form Rows gate fails if web/haushalt/tests/helpers/row-meta.json drifts from state_forms."""
    meta_path = tmp_path / "web/haushalt/tests/helpers/row-meta.json"
    meta_path.parent.mkdir(parents=True)
    meta_path.write_text('{"partial_result": {"1": {"slug_de": "wrong"}}}\n', encoding="utf-8")

    mod = _load_project_checks()
    violations = mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={})
    assert any("row-meta.json" in v for v in violations), (
        f"expected row-meta.json drift violation, got {violations}"
    )


def test_unit_heuristics_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_unit_heuristics_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Unit Heuristics" in stage_names
    assert "Unit Heuristics" in mod.STAGE_INPUTS
    assert set(mod.ALLOWED_UNIT_HEURISTICS_EXCEPTIONS) == {
        ("web/haushalt/src/views/Home.astro", "supplements-client-aggregation"),
        ("web/haushalt/src/lib/investments.ts", "supplements-client-aggregation"),
        ("web/haushalt/src/lib/questions.ts", "supplements-client-aggregation"),
        ("web/haushalt/src/lib/view-helpers.ts", "supplements-client-aggregation"),
    }


@pytest.mark.parametrize(
    ("rel_path", "expected_rule", "snippet"),
    [
        (
            "web/haushalt/src/lib/topics.ts",
            "moved-unit-symbol",
            "export function parseMovedUnitReference(label: string) { return label; }\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "moved-unit-label-regex",
            r"const RE = /\bab\s+(\d{4})\s*:\s*([A-Za-z0-9.-]+)/i;" + "\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "building-twin-symbol",
            "export function isBuildingUnitTwin(a: string) { return Boolean(a); }\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "building-label-regex",
            "const BLDG = /geb[äa]ude|liegenschaft/i;\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "building-label-regex",
            "const BLDG = /hochbau/i;\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "building-label-regex",
            "const BLDG = /immobili/i;\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "building-label-regex",
            "const BLDG = /grundstück/i;\n",
        ),
        (
            "web/haushalt/src/lib/topics.ts",
            "central-property-code-heuristic",
            'export const isProp = (c: string) => c.startsWith("1.1.1");\n',
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "whole-budget-string-check",
            'export const isOverall = (u: { level: string }) => u.level === "Gesamthaushalt";\n',
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "framework-code-reconstructor",
            "export function formatFrameworkKeyAsCode(level: string, key: string) { return level + key; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "level-word-code-dispatch",
            'export function fmt(level: string) { if (level === "Produktgruppe") return "1.1.1"; return ""; }\n',
        ),
        (
            "web/haushalt/src/copy/de.ts",
            "copy-level-plain-names",
            'export const de = { unitView: { levelPlainNames: { Produktbudget: "Produkt" } } };\n',
        ),
        (
            "web/haushalt/src/copy/de.ts",
            "copy-department-root-heading",
            'export const de = { lenses: { department: { name: "Amt", rootHeading: { planned: "Wer?" } } } };\n',
        ),
        # hh-income-api: no 6.1.1/6.1.2 product codes, no Kreisumlage label match, no chart table in web/.
        (
            "web/haushalt/src/lib/income.ts",
            "general-finance-product-code",
            'export const TAX_TRANSFER_CODE_PREFIX = "6.1.1";\n',
        ),
        (
            "web/haushalt/src/pages/llms.txt.ts",
            "general-finance-product-code",
            'const example = findUnit("6.1.1");\n',
        ),
        (
            "web/haushalt/src/copy/de.ts",
            "general-finance-product-code",
            'export const de = { note: "Steuern stehen unter 6.1.1 und 6.1.2." };\n',
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "district-levy-label-match",
            "export const isDistrict = (a: { label: string }) => /kreisumlage/i.test(a.label);\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "district-levy-label-match",
            'export const isDistrict = (a: { label: string }) => a.label.toLowerCase().includes("kreisumlage");\n',
        ),
        (
            "web/haushalt/src/lib/accounts-chart.ts",
            "account-chart-table",
            'export const ACCOUNT_CHART_ENTRIES = { "4581": { fullLabelDe: "Zuschreibungen" } };\n',
        ),
        (
            "web/haushalt/src/lib/accounts-chart.ts",
            "account-chart-table",
            "export function lookupAccountChart(item: string) { return item; }\n",
        ),
        (
            "web/haushalt/src/lib/accounts-chart.ts",
            "account-chart-table",
            'const CHART_REF = "02_Kontenrahmen";\n',
        ),
        # Review 1 M1: income.ts must not net correction pairs, compute dominance, or sum accounts.
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const netted = netAccountCorrectionPairs(formattedItems);\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const dom = summarizeCashEffectDominance({ items, rowTotal: 100, side: 'income', locale });\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const origSum = sumAmounts(kind.dropped_original_accounts.map((a) => a.original_amount_eur));\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "yearMap.set(year, prev === undefined ? entry.amount : prev + entry.amount);\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "total += acc.amount_eur;\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const s = accounts.reduce((sum, acc) => sum + acc.amount_eur, 0);\n",
        ),
        # Review 2 M2: no second copy of netting/dominance anywhere in web/, and catch multiline/loop/helper sums in income.ts.
        (
            "web/haushalt/src/lib/accounts-chart.ts",
            "account-chart-table",
            "export function netAccountCorrectionPairs(items: unknown[]) { return items; }\n",
        ),
        (
            "web/haushalt/src/lib/accounts-chart.ts",
            "account-chart-table",
            "export function summarizeCashEffectDominance() { return null; }\n",
        ),
        (
            "web/haushalt/src/lib/accounts-items.ts",
            "account-chart-table",
            "const RE = /(?:EÖB[\\s-]+Korrektur|Korrektur|Berichtigung|Storno)$/i;\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const s = accounts\n  .map((a) => a.amount_eur)\n  .reduce((x, y) => x + y, 0);\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "let total = 0;\nfor (const v of values) total += v;\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const part = partitionRingSlices(parts.map((p) => p.amount), 6);\n",
        ),
        # Review 3 L5: reversed addition, indexed for-loop, and d3.sum over accounts.
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "sum = acc.amount_eur + sum;\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "for (let i = 0; i < a.length; i++) t += a[i].amount_eur;\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "income-client-aggregation",
            "const total = d3.sum(kind.accounts, (a) => a.amount_eur);\n",
        ),
        # Review 4 L1: catch income-account summing across all web/*/src/** files and === "Kreisumlage".
        (
            "web/haushalt/src/lib/income-sums.ts",
            "income-client-aggregation",
            "export const total = (kind: { accounts: { amount_eur: number }[] }) => kind.accounts.reduce((a, b) => a + b.amount_eur, 0);\n",
        ),
        (
            "web/haushalt/src/lib/questions.ts",
            "income-client-aggregation",
            "const total = kind.accounts.reduce((a, b) => a + b.amount_eur, 0);\n",
        ),
        (
            "web/haushalt/src/views/IncomeKind.astro",
            "income-client-aggregation",
            "---\nconst total = kind.accounts.reduce((a, b) => a + b.amount_eur, 0);\n---\n",
        ),
        (
            "web/haushalt/src/lib/income.ts",
            "district-levy-label-match",
            'const isLevy = a.label === "Kreisumlage";\n',
        ),
        # hh-arch-series: deleted client-side flow, investments, comparisons and series symbols.
        (
            "web/haushalt/src/lib/flow.ts",
            "series-client-logic",
            "export function extractFlowData(index: unknown) { return index; }\n",
        ),
        (
            "web/haushalt/src/lib/flow.ts",
            "series-client-logic",
            "export function extractAccountsFlowData(acc: unknown) { return acc; }\n",
        ),
        (
            "web/haushalt/src/lib/flow.ts",
            "series-client-logic",
            "export function sortIncomeKinds(items: unknown[]) { return items; }\n",
        ),
        (
            "web/haushalt/src/lib/investments.ts",
            "series-client-logic",
            "export function resolveRootFinancial(fy: unknown) { return fy; }\n",
        ),
        (
            "web/haushalt/src/lib/investments.ts",
            "series-client-logic",
            "export function readUnitInvestingOut(node: unknown) { return node; }\n",
        ),
        (
            "web/haushalt/src/lib/compare.ts",
            "series-client-logic",
            "export function resolveNodeFigure(node: unknown) { return node; }\n",
        ),
        (
            "web/haushalt/src/lib/compare.ts",
            "series-client-logic",
            "export function resolveYearBefore(node: unknown) { return node; }\n",
        ),
        (
            "web/haushalt/src/lib/compare.ts",
            "series-client-logic",
            "export function collectTrendNodes(plans: unknown) { return plans; }\n",
        ),
        (
            "web/haushalt/src/lib/compare.ts",
            "series-client-logic",
            "export function computeTrendNewestYearNote(rows: unknown) { return rows; }\n",
        ),
        (
            "web/haushalt/src/lib/compare.ts",
            "series-client-logic",
            "export function findPlanBasisColumn(snap: unknown) { return snap; }\n",
        ),
        # Review 1 M1 & M2: deleted held-back, correction scoping, and whole-budget printed-vs-units checks.
        (
            "web/haushalt/src/lib/held-back.ts",
            "series-client-logic",
            "export function isPlanColumnConfirmedComplete(b: unknown) { return Boolean(b); }\n",
        ),
        (
            "web/haushalt/src/lib/held-back.ts",
            "series-client-logic",
            "export function planColumnResultHeldBackCount(d: unknown) { return 0; }\n",
        ),
        (
            "web/haushalt/src/lib/held-back.ts",
            "series-client-logic",
            "export function nodeColumnResultHeldBackCount(d: unknown) { return 0; }\n",
        ),
        (
            "web/haushalt/src/lib/held-back.ts",
            "series-client-logic",
            "export function nodeResultHeldBackCount(d: unknown) { return 0; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function nodeResultCorrections(d: unknown) { return []; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function accountsResultCorrections(d: unknown) { return []; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function descendantCorrectedUnits(d: unknown) { return []; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "function feedsAncestorSum(idx: unknown) { return Boolean(idx); }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function wholeBudgetFinancialDiffNotice(d: unknown) { return null; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function wholeBudgetResultDiffNotice(d: unknown) { return null; }\n",
        ),
        (
            "web/haushalt/src/lib/corrections.ts",
            "series-client-logic",
            "export function findPrintedWholeNodes(d: unknown) { return []; }\n",
        ),
        # hh-arch-supplements: deleted client-side supplement diffing, precision checks, and original-plan reads.
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-logic",
            "export function isWithinTaxOverviewPrecision(a: number, b: number, p: number) { return a === b && p > 1; }\n",
        ),
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-logic",
            "export function indexKnownTaxOverviewAccountsByRow(v: unknown) { return v; }\n",
        ),
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-logic",
            "export function prepareSupplementPageModel(p: unknown) { return p; }\n",
        ),
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-logic",
            "export function buildUnitTableSupplementNotice(p: unknown) { return p; }\n",
        ),
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-logic",
            "export function hasResultSupplementChanges(idx: unknown) { return Boolean(idx); }\n",
        ),
        (
            "web/haushalt/src/views/Supplement.astro",
            "supplements-deprecated-original-api",
            "---\nconst orig = await getOriginalPlan(ars, 2026);\n---\n",
        ),
        (
            "web/haushalt/src/lib/compact-brief.ts",
            "supplements-deprecated-original-api",
            "const tree = await getOriginalLens(ars, 2026, 'task');\n",
        ),
        (
            "web/haushalt/src/views/IncomeKind.astro",
            "supplements-client-aggregation",
            "---\nif (Math.abs(inForce - orig) <= taxPrecision) continue;\n---\n",
        ),
        (
            "web/haushalt/src/views/Unit.astro",
            "supplements-client-aggregation",
            "---\nconst has = line.replaced?.some((r) => Boolean(r));\n---\n",
        ),
        (
            "web/haushalt/src/lib/supplements.ts",
            "supplements-client-aggregation",
            "export function compare(originalPlan: unknown) { return originalPlan; }\n",
        ),
    ],
)
def test_unit_heuristics_stage_goes_red_on_every_removed_pattern(
    tmp_path: Path,
    rel_path: str,
    expected_rule: str,
    snippet: str,
) -> None:
    mod = _load_project_checks()
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_unit_heuristics_violations(tmp_path, allowed_exceptions={})
    assert any(rel_path in v and expected_rule in v for v in violations), (
        f"expected {expected_rule} violation for {rel_path}, got {violations}"
    )


@pytest.mark.parametrize(
    ("rel_path", "snippet"),
    [
        (
            "web/haushalt/src/views/Home.astro",
            "---\nconst orig = await getOriginalPlan(ars, 2026);\n---\n",
        ),
        (
            "web/haushalt/src/lib/view-helpers.ts",
            "export const t = (ars: string) => getOriginalLens(ars, 2026, 'task');\n",
        ),
        (
            "web/haushalt/src/lib/investments.ts",
            "export const p = (ars: string) => getOriginalPlan(ars, 2026);\n",
        ),
        (
            "web/haushalt/src/lib/questions.ts",
            "export const q = (ars: string) => getOriginalLens(ars, 2026, 'department');\n",
        ),
    ],
)
def test_deprecated_original_api_call_is_red_even_in_allowlisted_files(
    tmp_path: Path,
    rel_path: str,
    snippet: str,
) -> None:
    """Requirement 8: getOriginalPlan/getOriginalLens has its own rule and fails in EVERY file."""
    mod = _load_project_checks()
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    # Even when the production allowlist (which allows supplements-client-aggregation on these
    # files) is active, calling getOriginalPlan/getOriginalLens MUST be red.
    violations = mod.find_unit_heuristics_violations(
        tmp_path,
        allowed_exceptions=mod.ALLOWED_UNIT_HEURISTICS_EXCEPTIONS,
    )
    assert any(rel_path in v and "supplements-deprecated-original-api" in v for v in violations), (
        f"Expected supplements-deprecated-original-api violation on {rel_path}, got: {violations}"
    )


def test_unit_heuristics_stage_allows_clean_api_reads_and_copy_prose(tmp_path: Path) -> None:
    mod = _load_project_checks()
    lib_dir = tmp_path / "web/haushalt/src/lib"
    copy_dir = tmp_path / "web/haushalt/src/copy"
    lib_dir.mkdir(parents=True)
    copy_dir.mkdir(parents=True)

    (lib_dir / "clean.ts").write_text(
        "// Comment mentioning Gesamthaushalt and ab 2026: 440104 is ignored.\n"
        "export const isMoved = (u: { moved_to?: { year: number; key: string } | null }) => Boolean(u.moved_to);\n"
        "export const isBldg = (u: { building_for?: string | null }) => Boolean(u.building_for);\n"
        "export const isWhole = (u: { is_whole_budget?: boolean }) => u.is_whole_budget === true;\n"
        'export const ov = (m: Map<string, number>) => m.get("kreisumlage") ?? null;\n',
        encoding="utf-8",
    )
    (copy_dir / "de.ts").write_text(
        "export const de = {\n"
        '  lenses: { task: { rootHeading: { planned: "Welche Aufgaben?" } }, department: { name: "Nach Zuständigkeit" } },\n'
        '  glossary: { term: "Produktbereich und Produktgruppe" },\n'
        '  levy: "Kreisumlage an den Kreis",\n'
        "};\n",
        encoding="utf-8",
    )

    assert mod.find_unit_heuristics_violations(tmp_path, allowed_exceptions={}) == []


def test_unit_heuristics_stage_goes_red_on_stale_allowlist_entry(tmp_path: Path) -> None:
    mod = _load_project_checks()
    violations = mod.find_unit_heuristics_violations(
        tmp_path,
        allowed_exceptions={("web/haushalt/src/lib/gone.ts", "moved-unit-symbol"): "old reason"},
    )
    assert any(
        "stale ALLOWED_UNIT_HEURISTICS_EXCEPTIONS" in v and "gone.ts" in v for v in violations
    )


@pytest.mark.parametrize(
    ("name", "rel_path", "snippet"),
    [
        (
            "moved_regex_charclass",
            "web/haushalt/src/lib/topics.ts",
            r"const RE = /\bab ([0-9]{4}): (\S+)/;" + "\n",
        ),
        (
            "building_includes",
            "web/haushalt/src/lib/topics.ts",
            'export const isBldg = (label: string) => label.includes("Gebäude");\n',
        ),
        (
            "building_regex_umlaut",
            "web/haushalt/src/lib/topics.ts",
            "const BLDG = /gebäude|immobilie/i;\n",
        ),
        (
            "whole_budget_yoda_compare",
            "web/haushalt/src/lib/corrections.ts",
            'export const isWhole = (u: { level: string }) => "Gesamthaushalt" === u.level;\n',
        ),
        (
            "whole_budget_set",
            "web/haushalt/src/lib/corrections.ts",
            'const WHOLE = new Set(["Gesamthaushalt"]);\n',
        ),
        (
            "compound_level_word",
            "web/haushalt/src/lib/corrections.ts",
            'export const isSb = (level: string) => level === "Sachbereichs- / Sonderbudget";\n',
        ),
        (
            "renamed_plain_level_map_in_lib",
            "web/haushalt/src/lib/view-helpers.ts",
            'const LABELS = { Produktbudget: "Produkt", Budgetgruppe: "Bereich" };\n',
        ),
        (
            "renamed_plain_level_map_in_copy",
            "web/haushalt/src/copy/de.ts",
            'export const de = { unitView: { kinds: { Produktbudget: "Produkt", Budgetgruppe: "Bereich" } } };\n',
        ),
        (
            "moved_regex_d_plus",
            "web/haushalt/src/lib/topics.ts",
            r"const RE = /ab (\d+): (\S+)/;" + "\n",
        ),
        (
            "moved_new_regexp",
            "web/haushalt/src/lib/topics.ts",
            r'const RE = new RegExp("\\bab\\s+(\\d{4})\\s*:");' + "\n",
        ),
        (
            "central_property_starts_with_dot",
            "web/haushalt/src/lib/topics.ts",
            'export const isProp = (code: string) => code.startsWith("1.1.1.");\n',
        ),
        (
            "central_property_array_includes",
            "web/haushalt/src/lib/topics.ts",
            'export const isProp = (group: string) => ["1.1.1"].includes(group);\n',
        ),
        (
            "whole_budget_template_string",
            "web/haushalt/src/lib/corrections.ts",
            "export const isWhole = (u: { level: string }) => u.level === `Gesamthaushalt`;\n",
        ),
        (
            "whole_budget_regex",
            "web/haushalt/src/lib/corrections.ts",
            "export const isWhole = (u: { level: string }) => /^Gesamthaushalt$/.test(u.level);\n",
        ),
        (
            "framework_code_slice_template",
            "web/haushalt/src/lib/corrections.ts",
            "export const fmt = (key: string) => `${key[0]}.${key[1]}.${key[2]}`;\n",
        ),
        (
            "copy_level_map_quoted_keys",
            "web/haushalt/src/copy/de.ts",
            'export const de = { unitView: { kinds: { "Produktbudget": "Produkt" } } };\n',
        ),
        (
            "copy_dept_heading_renamed_key",
            "web/haushalt/src/copy/de.ts",
            'export const de = { lenses: { department: { title: "Welcher Sachbereich verantwortet {year} wie viel?" } } };\n',
        ),
        # Review income_final L2: client-side sum forms and switch case "Kreisumlage" outside income.ts.
        (
            "l2_accounts_map_arrow_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (kind: { accounts: { amount_eur: number }[] }) => kind.accounts.map((a) => a.amount_eur).reduce((s, v) => s + v, 0);\n",
        ),
        (
            "l2_accounts_filter_arrow_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (kind: { accounts: { amount_eur: number }[] }) => kind.accounts.filter((a) => a.amount_eur > 0).reduce((s, a) => s + a.amount_eur, 0);\n",
        ),
        (
            "l2_sum_amounts_helper_on_accounts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (kind: { accounts: unknown[] }) => sumAmounts(kind.accounts);\n",
        ),
        (
            "l2_accounts_foreach_accumulate",
            "web/haushalt/src/lib/x.ts",
            "export const total = (kind: { accounts: { amount_eur: number }[] }) => { let t = 0; kind.accounts.forEach((a) => { t += a.amount_eur; }); return t; };\n",
        ),
        (
            "l2_income_view_kinds_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (incomeView: { kinds: { amount_eur: number }[] }) => incomeView.kinds.reduce((s, k) => s + k.amount_eur, 0);\n",
        ),
        (
            "l2_switch_case_kreisumlage",
            "web/haushalt/src/lib/x.ts",
            'export const isLevy = (label: string) => { switch (label) { case "Kreisumlage": return true; default: return false; } };\n',
        ),
        # hh-arch-topics: portal must never read topics.toml, resolve/sum topics, or duplicate tax-overview fallback rules.
        (
            "topics_read_toml_file",
            "web/haushalt/src/lib/x.ts",
            'export const p = path.join(dir, "topics.toml");\n',
        ),
        (
            "topics_parse_toml_symbol",
            "web/haushalt/src/lib/x.ts",
            "export const cfg = parseTopicsToml(raw);\n",
        ),
        (
            "topics_env_override",
            "web/haushalt/src/lib/x.ts",
            "export const p = process.env.HAUSHALT_TOPICS_FILE;\n",
        ),
        (
            "topics_client_resolver_symbol",
            "web/haushalt/src/lib/x.ts",
            "export const r = resolveTopicParts(topic, idx, col);\n",
        ),
        (
            "topics_client_accounts_extractor",
            "web/haushalt/src/lib/x.ts",
            "export const r = extractTopicAccountParts({ topic });\n",
        ),
        (
            "topics_client_build_validator",
            "web/haushalt/src/lib/x.ts",
            "export const check = () => validateTopicsAgainstTrees(topics, trees);\n",
        ),
        (
            "tax_overview_client_fallback_rules",
            "web/haushalt/src/lib/x.ts",
            "export const r = resolveAcceptedTaxOverviewRow(ov, 1, col, details);\n",
        ),
        # Review 1 M5: behavioural / structural patterns (not only deleted identifiers).
        (
            "m5_topic_parts_reduce_sum",
            "web/haushalt/src/lib/x.ts",
            "export const total = (y: { parts: { expenses_eur: number }[] }) => y.parts.reduce((s, p) => s + p.expenses_eur, 0);\n",
        ),
        (
            "m5_topic_years_reduce_sum",
            "web/haushalt/src/lib/x.ts",
            "export const total = (topic: { years: { amount_eur: number }[] }) => topic.years.reduce((s, y) => s + y.amount_eur, 0);\n",
        ),
        (
            "m5_topic_subsidy_subtraction",
            "web/haushalt/src/lib/x.ts",
            "export const subsidy = (y: { amount_eur: number; own_income_eur: number }) => y.amount_eur - y.own_income_eur;\n",
        ),
        (
            "m5_topic_codes_filter_and_sum",
            "web/haushalt/src/lib/x.ts",
            "export const total = (nodes: { code: string; amount: number }[], topic: { codes: string[] }) => nodes.filter((n) => topic.codes.some((c) => n.code === c)).reduce((s, n) => s + n.amount, 0);\n",
        ),
        (
            "m5_any_var_kinds_map_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (v: { kinds: { amount_eur: number }[] }) => v.kinds.map((k) => k.amount_eur).reduce((a, b) => a + b, 0);\n",
        ),
        (
            "m5_reimplemented_financial_interest_sum_in_compact_brief",
            "web/haushalt/src/lib/compact-brief.ts",
            'function readNodeInterest(node: any) { let paid = 0; for (const kind of node.kinds) { if (requireRowBlock(kind, "x") !== "financial") continue; if (kind.sign === -1) paid += kind.amounts[0]; } return paid; }\n',
        ),
        # Review 2 M1, M2 & L3: plain local-variable loops, accounts.entries sums, parenthesized subtraction,
        # and deleted duplicate helpers (buildAccountLinesSupplementNotice, resolveQuestionCodeNodes).
        (
            "r2_l3_local_var_parts_for_of_sum",
            "web/haushalt/src/lib/x.ts",
            "export const total = (y: { parts: { expenses_eur?: number }[] }) => { const parts = y.parts; let t = 0; for (const p of parts) { t += p.expenses_eur ?? 0; } return t; };\n",
        ),
        (
            "r2_l3_accounts_entries_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (y: { accounts: { entries: { amount_eur: number }[] } }) => y.accounts.entries.reduce((s, e) => s + e.amount_eur, 0);\n",
        ),
        (
            "r2_l3_accounts_entries_for_of",
            "web/haushalt/src/lib/x.ts",
            "export const total = (y: { accounts: { entries: { amount_eur: number }[] } }) => { let t = 0; for (const e of y.accounts.entries) { t += e.amount_eur; } return t; };\n",
        ),
        (
            "r2_l3_parenthesized_subsidy_subtraction",
            "web/haushalt/src/lib/x.ts",
            "export const sub = (y: { amount_eur?: number; own_income_eur?: number }) => (y.amount_eur ?? 0) - (y.own_income_eur ?? 0);\n",
        ),
        (
            "r2_m1_build_account_lines_supplement_notice",
            "web/haushalt/src/lib/x.ts",
            "export function buildAccountLinesSupplementNotice() { return null; }\n",
        ),
        (
            "r2_m2_resolve_question_code_nodes",
            "web/haushalt/src/lib/x.ts",
            "function resolveQuestionCodeNodes(index: unknown, codes: string[]) { return { index, codes }; }\n",
        ),
        # Review 3 L3: destructured parts reduce/for-of, dropped_original_items reduce, and nodes filter-by-code reduce.
        (
            "r3_l3_destructured_parts_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (yearData: { parts: { expenses_eur: number }[] }) => { const { parts } = yearData; return parts.reduce((s, p) => s + p.expenses_eur, 0); };\n",
        ),
        (
            "r3_l3_destructured_for_of_parts_sum",
            "web/haushalt/src/lib/x.ts",
            "export const total = (yearData: { parts: { expenses_eur: number }[] }) => { let t = 0; for (const { expenses_eur } of yearData.parts) { t += expenses_eur; } return t; };\n",
        ),
        (
            "r3_l3_dropped_original_items_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (accounts: { dropped_original_items: { original_amount_eur: number }[] }) => accounts.dropped_original_items.reduce((s, i) => s + i.original_amount_eur, 0);\n",
        ),
        (
            "r3_l3_nodes_filter_by_code_then_reduce",
            "web/haushalt/src/lib/x.ts",
            "export const total = (nodes: { code?: string; amount: number }[], codes: string[]) => nodes.filter((n) => n.code && codes.includes(n.code)).reduce((s, n) => s + n.amount, 0);\n",
        ),
        # Review topics_final L2: sumAmounts / d3.sum over topic arrays (parts, years, entries, dropped_original_items).
        (
            "topics_final_l2_sum_amounts_parts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (yearData: { parts: { expenses_eur: number }[] }) => sumAmounts(yearData.parts.map((p) => p.expenses_eur));\n",
        ),
        (
            "topics_final_l2_sum_amounts_years",
            "web/haushalt/src/lib/x.ts",
            "export const total = (topic: { years: { amount_eur: number }[] }) => sumAmounts(topic.years.map((y) => y.amount_eur));\n",
        ),
        (
            "topics_final_l2_sum_amounts_entries",
            "web/haushalt/src/lib/x.ts",
            "export const total = (acc: { entries: { amount_eur: number }[] }) => sumAmounts(acc.entries.map((e) => e.amount_eur));\n",
        ),
        (
            "topics_final_l2_sum_amounts_dropped_original_items",
            "web/haushalt/src/lib/x.ts",
            "export const total = (acc: { dropped_original_items: { original_amount_eur: number }[] }) => sumAmounts(acc.dropped_original_items.map((d) => d.original_amount_eur));\n",
        ),
        (
            "topics_final_l2_d3_sum_parts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (yearData: { parts: { expenses_eur: number }[] }) => d3.sum(yearData.parts, (p) => p.expenses_eur);\n",
        ),
        # hh-arch-series: behavioural / structural patterns for client-side investments/flow/comparisons.
        (
            "series_investing_out_reduce",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (rows: { investing_out: number }[]) => rows.reduce((s, r) => s + r.investing_out, 0);\n",
        ),
        (
            "series_investing_out_for_of",
            "web/haushalt/src/lib/x.ts",
            "export const total = (rows: { investing_out: number }[]) => { let t = 0; for (const r of rows) { t += r.investing_out; } return t; };\n",
        ),
        (
            "series_investing_out_sum_amounts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (rows: { investing_out: number }[]) => sumAmounts(rows.map((r) => r.investing_out));\n",
        ),
        (
            "series_investments_units_reduce",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (view: { units: { amount_eur: number }[] }) => view.units.reduce((s, u) => s + u.amount_eur, 0);\n",
        ),
        (
            "series_investments_units_sum_amounts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (view: { units: { amount_eur: number }[] }) => sumAmounts(view.units.map((u) => u.amount_eur));\n",
        ),
        (
            "series_investments_units_vs_root_check",
            "web/haushalt/src/lib/investments.ts",
            "export const undistributed = (rootTotal: number, unitsSum: number) => rootTotal - unitsSum;\n",
        ),
        (
            "series_flow_left_items_reduce",
            "web/haushalt/src/lib/flow.ts",
            "export const total = (v: { left_items: { amount_eur: number }[] }) => v.left_items.reduce((s, i) => s + i.amount_eur, 0);\n",
        ),
        (
            "series_flow_right_areas_sum_amounts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (v: { right_areas: { amount_eur: number }[] }) => sumAmounts(v.right_areas.map((a) => a.amount_eur));\n",
        ),
        (
            "series_flow_right_expense_kinds_for_of",
            "web/haushalt/src/lib/x.ts",
            "export const total = (v: { right_expense_kinds: { amount_eur: number }[] }) => { let s = 0; for (const k of v.right_expense_kinds) { s += k.amount_eur; } return s; };\n",
        ),
        (
            "series_flow_euro_reconciliation",
            "web/haushalt/src/lib/flow.ts",
            "export const ok = (incomeSum: number, printedIncome: number) => Math.abs(incomeSum - printedIncome) <= 4;\n",
        ),
        (
            "series_flow_income_kinds_sum_ident",
            "web/haushalt/src/lib/x.ts",
            "export const check = (incomeKindsSum: number, printed: number) => incomeKindsSum === printed;\n",
        ),
        (
            "series_cross_plan_node_lookup",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (plansByYear: Map<number, any>, y: number, id: string) => plansByYear.get(y)?.taskIndex?.byId.get(id);\n",
        ),
        # Review 1 L2: multi-line formatted sumAmounts calls, snapshots lookup, two-step lookup, generic Math.abs.
        (
            "review_1_l2_multiline_sum_amounts_parts",
            "web/haushalt/src/lib/x.ts",
            "export const total = (yearData: { parts: { expenses_eur: number }[] }) =>\n\tsumAmounts(\n\t\tyearData.parts.map((p) => p.expenses_eur),\n\t);\n",
        ),
        (
            "review_1_l2_multiline_sum_amounts_units",
            "web/haushalt/src/lib/x.ts",
            "export const total = (view: { units: { amount_eur: number }[] }) =>\n\tsumAmounts(\n\t\tview.units.map((u) => u.amount_eur),\n\t);\n",
        ),
        (
            "review_1_l2_multiline_sum_amounts_left_items",
            "web/haushalt/src/lib/x.ts",
            "export const total = (flowView: { left_items: { amount_eur: number }[] }) =>\n\tsumAmounts(\n\t\tflowView.left_items.map((i) => i.amount_eur),\n\t);\n",
        ),
        (
            "review_1_l2_snapshots_cross_plan_lookup",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (snapshots: Map<number, any>, y: number, id: string) => snapshots.get(y)?.taskIndex?.byId.get(id);\n",
        ),
        (
            "review_1_l2_two_step_plans_by_year_lookup",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (plansByYear: Map<number, any>, y: number, id: string) => {\n\tconst snap = plansByYear.get(y);\n\treturn snap?.taskIndex?.byId.get(id);\n};\n",
        ),
        (
            "review_1_l2_generic_abs_sum_minus_root",
            "web/haushalt/src/lib/flow.ts",
            "export const ok = (sum: number, root: number) => Math.abs(sum - root) <= 4;\n",
        ),
        # review_series L5: three forms that previously slipped past the gate.
        (
            "review_series_l5_loop_t_equals_t_plus_amount",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (view: { units: { amount_eur: number }[] }) => {\n\tlet t = 0;\n\tfor (const u of view.units) { t = t + u.amount_eur; }\n\treturn t;\n};\n",
        ),
        (
            "review_series_l5_two_step_lookup_over_120_chars",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (plansByYear: Map<number, any>, y: number, id: string) => {\n"
            "\tconst snap = plansByYear.get(y);\n"
            "\tconst padding = 'x'.repeat(200);\n"
            "\tconst morePadding = padding.length + 1 + 2 + 3 + 4 + 5 + 6 + 7 + 8 + 9;\n"
            "\tif (morePadding < 0) return null;\n"
            "\treturn snap?.taskIndex?.byId.get(id);\n"
            "};\n",
        ),
        (
            "review_series_l5_two_step_lookup_with_supplements_word",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (snapshots: Map<number, any>, y: number, id: string) => {\n"
            "\tconst snap = snapshots.get(y);\n"
            "\tif (!snap?.supplements?.length) return null;\n"
            "\treturn snap.taskIndex?.byId.get(id);\n"
            "};\n",
        ),
        # Review 1 M4: renamed supplement comparisons, replaced array indexing/iteration,
        # tax-overview account indexing, getOriginalPlan even in src/lib/api/, and L5 bypasses.
        (
            "review_1_m4_renamed_fig_replaced_comparison",
            "web/haushalt/src/lib/supplements.ts",
            "export function anyChange(fig: any) {\n"
            "\tconst rep = fig?.replaced;\n"
            "\tif (!rep) return null;\n"
            "\treturn fig.expenses !== rep.expenses ? fig.expenses - rep.expenses : null;\n"
            "}\n",
        ),
        (
            "review_1_m4_renamed_financial_replaced_comparison",
            "web/haushalt/src/lib/supplements.ts",
            "export function finNotice(fin: any) {\n"
            "\tconst r = fin.replaced;\n"
            "\tif (!r) return null;\n"
            "\treturn fin.investing_out !== r.investing_out;\n"
            "}\n",
        ),
        (
            "review_1_m4_short_var_replaced_index",
            "web/haushalt/src/lib/supplements.ts",
            "export function lineRep(l: any, i: number) {\n\treturn l.replaced?.[i] ?? null;\n}\n",
        ),
        (
            "review_1_m4_for_of_line_replaced",
            "web/haushalt/src/lib/supplements.ts",
            "export function anyRep(line: any) {\n\tfor (const r of line.replaced) { if (r) return true; }\n\treturn false;\n}\n",
        ),
        (
            "review_1_m4_renamed_tax_overview_account_index",
            "web/haushalt/src/lib/supplements.ts",
            "export function mapKnown(kinds: any[]) {\n"
            "\tconst out = new Map<number, Map<string, number>>();\n"
            "\tfor (const k of kinds) {\n"
            "\t\tconst src = k.tax_overview_source;\n"
            "\t\tfor (const a of src?.known_accounts ?? []) { out.set(k.row, new Map([[a.item, a.amount_eur]])); }\n"
            "\t}\n"
            "\treturn out;\n"
            "}\n",
        ),
        (
            "review_1_m4_get_original_plan_inside_api_client",
            "web/haushalt/src/lib/api/client.ts",
            "export async function getOriginalPlan(ars: string, y: number) { return { ars, y }; }\n",
        ),
        (
            "review_1_m4_l5_loop_over_generic_list",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (list: { amount_eur: number }[]) => {\n"
            "\tlet t = 0;\n"
            "\tfor (const item of list) { t = t + item.amount_eur; }\n"
            "\treturn t;\n"
            "};\n",
        ),
        (
            "review_1_m4_l5_property_accumulator_sum",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (view: { units: { amount_eur: number }[] }) => {\n"
            "\tconst s = { t: 0 };\n"
            "\tfor (const u of view.units) { s.t = s.t + u.amount_eur; }\n"
            "\treturn s.t;\n"
            "};\n",
        ),
        (
            "review_1_m4_l5_loop_sum_over_180_chars",
            "web/haushalt/src/lib/investments.ts",
            "export const total = (view: { units: { amount_eur: number; slug: string }[] }) => {\n"
            "\tlet t = 0;\n"
            "\tfor (const u of view.units) {\n"
            "\t\tconst note = 'padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding-padding';\n"
            "\t\tif (note.length > 0 && u.slug.length > 0) { t = t + u.amount_eur; }\n"
            "\t}\n"
            "\treturn t;\n"
            "};\n",
        ),
        (
            "review_1_m4_l5_task_index_binding",
            "web/haushalt/src/lib/compare.ts",
            "export const find = (snapshots: Map<number, any>, y: number, id: string) => {\n"
            "\tconst idx = snapshots.get(y)?.taskIndex;\n"
            "\treturn idx?.byId.get(id);\n"
            "};\n",
        ),
        # Review 2 L3: destructured replaced object/fields, helper call passing .replaced, and indexed for-loop sum.
        (
            "review_2_l3_destructured_replaced_object",
            "web/haushalt/src/lib/supplements.ts",
            "export function f(fig: any) {\n"
            "\tconst { replaced } = fig;\n"
            "\tif (!replaced) return null;\n"
            "\treturn fig.expenses !== replaced.expenses;\n"
            "}\n",
        ),
        (
            "review_2_l3_destructured_replaced_aliased",
            "web/haushalt/src/lib/supplements.ts",
            "export function f(fig: any) {\n"
            "\tconst { replaced: prev } = fig;\n"
            "\treturn prev ? fig.expenses - prev.expenses : null;\n"
            "}\n",
        ),
        (
            "review_2_l3_destructured_replaced_field_aliased",
            "web/haushalt/src/lib/supplements.ts",
            "export function f(fig: any) {\n"
            "\tconst { expenses: was } = fig.replaced;\n"
            "\treturn fig.expenses === was ? null : fig.expenses - was;\n"
            "}\n",
        ),
        (
            "review_2_l3_destructured_replaced_field_shorthand",
            "web/haushalt/src/lib/supplements.ts",
            "export function f(fig: any) {\n"
            "\tconst { expenses } = fig.replaced;\n"
            "\treturn fig.expenses !== expenses;\n"
            "}\n",
        ),
        (
            "review_2_l3_replaced_passed_as_argument",
            "web/haushalt/src/lib/supplements.ts",
            "export function f(cur: any, rep: any) {\n"
            "\treturn cur.expenses !== rep.expenses;\n"
            "}\n"
            "export const g = (fig: any) => f(fig, fig.replaced);\n",
        ),
        (
            "review_2_l3_for_index_sum_loop",
            "web/haushalt/src/lib/investments.ts",
            "export const t = (v: any) => {\n"
            "\tlet s = 0;\n"
            "\tfor (let i = 0; i < v.units.length; i++) { s += v.units[i].amount_eur; }\n"
            "\treturn s;\n"
            "};\n",
        ),
        # hh-arch-caveats: removed client-side scoping/counting helpers and structural patterns.
        (
            "hh_arch_caveats_removed_getDocumentCorrections",
            "web/haushalt/src/lib/corrections.ts",
            "export const c = (doc: any) => getDocumentCorrections(doc);\n",
        ),
        (
            "hh_arch_caveats_removed_unitResultCorrectionsForColumn",
            "web/haushalt/src/lib/corrections.ts",
            "export const c = (doc: any, s: string, col: any) => unitResultCorrectionsForColumn(doc, s, col);\n",
        ),
        (
            "hh_arch_caveats_removed_unitMovedAwayRefiles",
            "web/haushalt/src/lib/corrections.ts",
            "export const c = (doc: any, u: any, st: any) => unitMovedAwayRefiles(doc, u, st);\n",
        ),
        (
            "hh_arch_caveats_removed_countHeldBackBreakdown",
            "web/haushalt/src/lib/held-back.ts",
            "export const b = (doc: any) => countHeldBackBreakdown(doc);\n",
        ),
        (
            "hh_arch_caveats_removed_wholeResultHeldBackCount",
            "web/haushalt/src/lib/held-back.ts",
            "export const n = (doc: any) => wholeResultHeldBackCount(doc);\n",
        ),
        (
            "hh_arch_caveats_client_held_back_tables_filter",
            "web/haushalt/src/lib/held-back.ts",
            'export const r = (doc: any) => (doc.held_back_tables ?? []).filter((t: any) => t.statement === "result");\n',
        ),
        (
            "hh_arch_caveats_client_doc_corrections_filter",
            "web/haushalt/src/lib/corrections.ts",
            'export const r = (planDoc: any) => planDoc.corrections.filter((c: any) => c.statement === "result");\n',
        ),
        (
            "hh_arch_caveats_client_doc_corrections_loop",
            "web/haushalt/src/views/LensNode.astro",
            "---\nfor (const c of plan.document.corrections) { console.log(c); }\n---\n",
        ),
        (
            "hh_arch_caveats_client_is_whole_budget_filter",
            "web/haushalt/src/lib/corrections.ts",
            "export const w = (items: any[]) => items.filter((c) => c.unit.is_whole_budget === true);\n",
        ),
        (
            "hh_arch_caveats_client_column_kind_match",
            "web/haushalt/src/lib/corrections.ts",
            'export const m = (c: any) => c.column_kind === "result";\n',
        ),
        (
            "hh_arch_caveats_client_year_guess_preliminary",
            "web/haushalt/src/lib/view-helpers.ts",
            "export const isPreliminary = (fiscalYear: number) => fiscalYear < 2026;\n",
        ),
        # hh-arch-history: removed client-side history/census/CSV/fallback helpers and heuristics.
        (
            "hh_arch_history_removed_getFinanceStatsSourceFiles",
            "web/haushalt/src/lib/api/finance-stats.ts",
            "export async function getFinanceStatsSourceFiles(ars: string) { return ars; }\n",
        ),
        (
            "hh_arch_history_removed_detectFinanceStatsCensusBreaks",
            "web/haushalt/src/lib/finance-stats.ts",
            "export function detectFinanceStatsCensusBreaks() { return []; }\n",
        ),
        (
            "hh_arch_history_removed_computeUnbrokenTail",
            "web/haushalt/src/lib/development.ts",
            "export function computeUnbrokenTail(pts: any[]) { return pts; }\n",
        ),
        (
            "hh_arch_history_removed_findMidSeriesGaps",
            "web/haushalt/src/lib/development.ts",
            "export function findMidSeriesGaps(years: number[]) { return years; }\n",
        ),
        (
            "hh_arch_history_removed_extractAccountClosingAmount",
            "web/haushalt/src/lib/development.ts",
            "export function extractAccountClosingAmount() { return null; }\n",
        ),
        (
            "hh_arch_history_removed_findLastUnbrokenTaxRateChange",
            "web/haushalt/src/lib/questions.ts",
            "export function findLastUnbrokenTaxRateChange() { return null; }\n",
        ),
        (
            "hh_arch_history_removed_isSeriesAllZero",
            "web/haushalt/src/lib/finance-stats.ts",
            "export function isSeriesAllZero() { return false; }\n",
        ),
        (
            "hh_arch_history_removed_unitFinancialNode_fallback",
            "web/haushalt/src/views/Unit.astro",
            "---\nconst unitFinancialNode = deptUnitNode;\n---\n",
        ),
        (
            "hh_arch_history_hardcoded_indicator_code",
            "web/haushalt/src/lib/finance-stats.ts",
            'export const DEBT = "wegweiser_debt_core_per_resident";\n',
        ),
        (
            "hh_arch_history_tax_rate_regex_guess",
            "web/haushalt/src/lib/questions.ts",
            "export const isPropB = (c: string) => /property_tax_b|grundsteuer_b/.test(c);\n",
        ),
        (
            "hh_arch_history_read_indicators_csv",
            "web/haushalt/src/lib/api/finance-stats.ts",
            'export const p = (d: string) => path.join(d, "indicators.csv");\n',
        ),
        (
            "hh_arch_history_hardcoded_account_number",
            "web/haushalt/src/lib/development.ts",
            'export const TAX_ACCT = "4012000";\n',
        ),
        (
            "hh_arch_history_dept_node_financial_fallback",
            "web/haushalt/src/views/Unit.astro",
            "---\nconst fin = unitNode.financial.length ? unitNode.financial : deptUnitNode?.financial;\n---\n",
        ),
        (
            "hh_arch_history_census_regex_on_basis",
            "web/haushalt/src/lib/population.ts",
            "export const yr = (f: any) => f.basis?.match(/zensus\\s*(\\d{4})/i);\n",
        ),
        (
            "hh_arch_history_source_key_pairing_development",
            "web/haushalt/src/lib/development.ts",
            "export const same = (a: any, k: string) => a.source_key === k;\n",
        ),
        (
            "hh_arch_history_source_key_pairing_finance_stats",
            "web/haushalt/src/lib/finance-stats.ts",
            "export const same = (a: any, k: string) => a.source_key !== k;\n",
        ),
        (
            "hh_arch_history_source_key_pairing_questions",
            "web/haushalt/src/lib/questions.ts",
            "export const same = (a: any, k: string) => a.source_key === k;\n",
        ),
    ],
)
def test_unit_heuristics_stage_goes_red_on_reimplemented_patterns(
    tmp_path: Path,
    name: str,
    rel_path: str,
    snippet: str,
) -> None:
    """Review 1 L1: gate must catch re-implementations of the removed patterns, not only old names."""
    mod = _load_project_checks()
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_unit_heuristics_violations(tmp_path, allowed_exceptions={})
    assert any(rel_path in v for v in violations), (
        f"expected Unit Heuristics violation for {name} in {rel_path}, got {violations}"
    )


def test_web_portal_imports_stage_passes_on_repository_and_replaces_old_stages(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    assert mod.find_web_portal_import_violations(REPO_ROOT) == []
    assert not hasattr(mod, "find_portal_shared_import_violations")
    assert not hasattr(mod, "find_wahlen_shared_import_violations")
    assert not hasattr(mod, "check_wahlen_shared_imports")
    assert not hasattr(mod, "check_termine_shared_boundary")

    stage_names = [name for name, _fn in mod.STAGES]
    assert "Web Portal Imports" in stage_names
    assert "Wahlen Shared Imports" not in stage_names
    assert "Termine Shared Boundary" not in stage_names
    assert "Web Portal Imports" in mod.STAGE_INPUTS
    for folder in ("web/_shared/**", "web/haushalt/**", "web/wahlen/**", "web/termine/**"):
        assert folder in mod.STAGE_INPUTS["Web Portal Imports"]
    assert "web/_shared/**" in mod.STAGE_INPUTS["Area Names"]

    # Valid layout: portals import from themselves and from web-shared; web/_shared imports only itself.
    for rel, content in [
        ("web/_shared/src/lib/text.ts", "export const fill = (s: string) => s;\n"),
        (
            "web/haushalt/src/lib/a.ts",
            'import { fill } from "web-shared/text";\nexport { fill };\n',
        ),
        ("web/wahlen/src/lib/b.ts", 'import { fill } from "web-shared/text";\nexport { fill };\n'),
        ("web/termine/src/lib/c.ts", 'import { fill } from "web-shared/text";\nexport { fill };\n'),
        (
            "web/wahlen/tests/helpers/chrome.mjs",
            'export { findHeadlessChrome } from "web-shared/testing/chrome";\n',
        ),
    ]:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    assert mod.find_web_portal_import_violations(tmp_path) == []

    # Planted legacy src/shared/ re-export directory must fail.
    legacy = tmp_path / "web/wahlen/src/shared/locales.ts"
    legacy.parent.mkdir(parents=True, exist_ok=True)
    legacy.write_text('export { locales } from "web-shared/locales";\n', encoding="utf-8")
    violations = mod.find_web_portal_import_violations(tmp_path)
    assert any("web/wahlen/src/shared" in v for v in violations), violations


@pytest.mark.parametrize(
    ("name", "rel_path", "snippet"),
    [
        (
            "portal_to_portal_static",
            "web/wahlen/src/views/Bad.astro",
            '---\nimport BrandMark from "../../../haushalt/src/components/BrandMark.astro";\n---\n',
        ),
        (
            "portal_to_portal_dynamic",
            "web/wahlen/src/lib/lazy.ts",
            'export const load = () => import("../../../haushalt/src/lib/text.ts");\n',
        ),
        (
            "portal_to_portal_glob",
            "web/wahlen/src/lib/glob.ts",
            'export const mods = import.meta.glob("../../../haushalt/src/lib/*.ts");\n',
        ),
        (
            "portal_to_portal_new_url",
            "web/wahlen/src/lib/url.ts",
            'export const target = new URL("../../../haushalt/src/lib/text.ts", import.meta.url);\n',
        ),
        (
            "portal_to_portal_css_url",
            "web/wahlen/src/styles/bad.css",
            'body { background-image: url("../../../haushalt/src/assets/bg.svg"); }\n',
        ),
        (
            "portal_to_portal_css_import",
            "web/wahlen/src/styles/bad-import.css",
            '@import url("../../../haushalt/src/styles/global.css");\n',
        ),
        (
            "portal_to_portal_multiline_from",
            "web/wahlen/src/lib/multiline.ts",
            'export { fill } from\n\t"../../../haushalt/src/lib/text.ts";\n',
        ),
        (
            "portal_to_portal_astro_config",
            "web/wahlen/astro.config.mjs",
            'import { fill } from "../haushalt/src/lib/text.ts";\n',
        ),
        (
            "portal_to_portal_scripts",
            "web/wahlen/scripts/helper.mjs",
            'import { fill } from "../../haushalt/src/lib/text.ts";\n',
        ),
        (
            "portal_to_portal_package_name",
            "web/wahlen/src/lib/pkg.ts",
            'import { fill } from "haushalt/src/lib/text.ts";\n',
        ),
        (
            "portal_to_portal_backtick_dynamic",
            "web/wahlen/src/lib/tick.ts",
            "export const load = () => import(`../../../haushalt/src/lib/text.ts`);\n",
        ),
        (
            "portal_to_portal_bundler_alias",
            "web/wahlen/astro.config.mjs",
            'export default { alias: { "@budget": path.resolve("../haushalt/src") } };\n',
        ),
        (
            "portal_to_portal_test_import",
            "web/wahlen/tests/other.test.mjs",
            'import { fill } from "../../haushalt/src/lib/text.ts";\n',
        ),
        (
            "chrome_helper_no_longer_exempt",
            "web/termine/tests/helpers/chrome.mjs",
            'export { findHeadlessChrome } from "../../../haushalt/tests/helpers/chrome.mjs";\n',
        ),
        (
            "test_path_to_file_url_import",
            "web/termine/tests/deploy.test.mjs",
            'const m = await import(pathToFileURL(path.join(repoRoot, "web/wahlen/tests/helpers/fake-lftp.mjs")).href);\n',
        ),
        (
            "haushalt_importing_termine",
            "web/haushalt/src/lib/bad.ts",
            'import { x } from "../../../termine/src/lib/x.ts";\n',
        ),
        (
            "shared_importing_portal_relative",
            "web/_shared/src/lib/bad.ts",
            'import { x } from "../../../haushalt/src/lib/budget.ts";\n',
        ),
        (
            "shared_importing_portal_package",
            "web/_shared/scripts/bad.mjs",
            'import { x } from "wahlen/src/lib/x.ts";\n',
        ),
        (
            "shared_testing_importing_portal",
            "web/_shared/testing/bad.mjs",
            'import { x } from "../../termine/tests/helpers/wait.mjs";\n',
        ),
        (
            "portal_source_path_to_file_url",
            "web/termine/src/lib/bad.ts",
            'const m = await import(pathToFileURL(path.join(repoRoot, "web/haushalt/scripts/x.mjs")).href);\n',
        ),
        (
            "portal_script_path_to_file_url",
            "web/termine/scripts/live-build.mjs",
            'const m = await import(pathToFileURL(path.join(repoRoot, "web/haushalt/scripts/x.mjs")).href);\n',
        ),
        (
            "shared_path_to_file_url",
            "web/_shared/scripts/bad.mjs",
            'const m = await import(pathToFileURL(path.join(repoRoot, "web/haushalt/scripts/x.mjs")).href);\n',
        ),
        (
            "test_two_step_path_to_file_url",
            "web/termine/tests/deploy.test.mjs",
            'const p = path.join(repoRoot, "web/haushalt/scripts/x.mjs");\nconst m = await import(pathToFileURL(p).href);\n',
        ),
        (
            "path_joined_over_several_lines",
            "web/termine/tests/deploy-lines.test.mjs",
            'const p = path.join(\n\trepoRoot,\n\t"web/haushalt/scripts/x.mjs",\n);\n'
            "const m = await import(pathToFileURL(p).href);\n",
        ),
        (
            "import_written_over_several_lines",
            "web/termine/tests/deploy-lines.test.mjs",
            "const m = await import(\n\tpathToFileURL(\n"
            '\t\tpath.join(repoRoot, "web/haushalt/scripts/x.mjs"),\n\t).href\n);\n',
        ),
        (
            "test_split_segments_path_to_file_url",
            "web/termine/tests/deploy-split.test.mjs",
            'const p = path.join(repoRoot, "web", "haushalt", "scripts", "x.mjs");\nconst m = await import(pathToFileURL(p).href);\n',
        ),
        (
            "test_require_call",
            "web/wahlen/tests/req.test.mjs",
            'const x = require("../../haushalt/scripts/x.cjs");\n',
        ),
        (
            "cjs_file_require",
            "web/wahlen/scripts/bad.cjs",
            'const x = require("../../haushalt/scripts/x.cjs");\n',
        ),
        (
            "jsdoc_type_import_in_test",
            "web/wahlen/tests/jsdoc.test.mjs",
            '/** @type {import("../../haushalt/src/lib/text.ts").TextToken} */\nexport const tok = null;\n',
        ),
        (
            "package_json_portal_dependency",
            "web/wahlen/package.json",
            '{"name":"wahlen","dependencies":{"haushalt":"workspace:*"}}\n',
        ),
        (
            "shared_package_json_portal_dependency",
            "web/_shared/package.json",
            '{"name":"web-shared","devDependencies":{"termine":"workspace:*"}}\n',
        ),
        (
            "package_json_scripts_other_portal",
            "web/termine/package.json",
            '{"name":"termine","scripts":{"gen":"node ../haushalt/scripts/gen-api.mjs"}}\n',
        ),
        (
            "package_json_imports_other_portal",
            "web/wahlen/package.json",
            '{"name":"wahlen","imports":{"#x":"../haushalt/src/lib/x.ts"}}\n',
        ),
        (
            "package_json_imports_nested_condition",
            "web/termine/package.json",
            '{"name":"termine","imports":{"#y":{"default":"haushalt/src/y.ts"}}}\n',
        ),
        (
            "tsconfig_paths_other_portal",
            "web/wahlen/tsconfig.json",
            '{"compilerOptions":{"paths":{"@x/*":["../haushalt/src/*"]}}}\n',
        ),
        (
            "tsconfig_extends_other_portal",
            "web/termine/tsconfig.json",
            '{"extends":"../haushalt/tsconfig.json"}\n',
        ),
        (
            "mts_file_import",
            "web/wahlen/src/lib/bad.mts",
            'import { x } from "../../../haushalt/src/lib/x.ts";\n',
        ),
        (
            "portal_escape_outside_web",
            "web/wahlen/src/lib/escape.ts",
            'import x from "../../../../packages/haushalt/x.json";\n',
        ),
        (
            "portal_escape_web_root_helper",
            "web/termine/src/lib/escape.ts",
            'import annotations from "../../../ci-annotations.mjs";\n',
        ),
        (
            "shared_escape_outside_web",
            "web/_shared/src/lib/escape.ts",
            'import x from "../../../../instances/malente/x.json";\n',
        ),
        (
            "tsx_file_import",
            "web/wahlen/src/lib/bad.tsx",
            'import { x } from "../../../haushalt/src/lib/x.ts";\n',
        ),
        (
            "jsx_file_import",
            "web/termine/src/lib/bad.jsx",
            'import { x } from "../../../haushalt/src/lib/x.ts";\n',
        ),
        (
            "package_json_aliased_workspace_dep",
            "web/wahlen/package.json",
            '{"name":"wahlen","dependencies":{"budget":"workspace:haushalt@*"}}\n',
        ),
        (
            "package_json_aliased_link_dep",
            "web/termine/package.json",
            '{"name":"termine","dependencies":{"budget":"link:../haushalt"}}\n',
        ),
        (
            "package_json_aliased_file_escape_dep",
            "web/wahlen/package.json",
            '{"name":"wahlen","dependencies":{"ext":"file:../../packages/malenter"}}\n',
        ),
        (
            "tsconfig_trailing_comma_other_portal",
            "web/wahlen/tsconfig.json",
            '{\n  "compilerOptions": {\n    "paths": {\n      "@x/*": ["../haushalt/src/*",],\n    },\n  },\n}\n',
        ),
        (
            "tsconfig_unparsable_json",
            "web/wahlen/tsconfig.json",
            '{"extends": "astro/tsconfigs/strict", "broken": }\n',
        ),
        (
            "tsconfig_build_extends_other_portal",
            "web/termine/tsconfig.build.json",
            '{"extends": "../haushalt/tsconfig.json"}\n',
        ),
        (
            "tsconfig_include_other_portal",
            "web/wahlen/tsconfig.json",
            '{"include": ["src/**/*", "../haushalt/src/**/*"]}\n',
        ),
    ],
)
def test_web_portal_imports_refuses_all_planted_violations(
    tmp_path: Path,
    name: str,
    rel_path: str,
    snippet: str,
) -> None:
    """Requirement 4: every forbidden import form across portals and web/_shared fails the gate."""
    mod = _load_project_checks()
    for pkg in ("_shared", "haushalt", "wahlen", "termine"):
        (tmp_path / "web" / pkg).mkdir(parents=True, exist_ok=True)
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_web_portal_import_violations(tmp_path)
    assert any(rel_path in v for v in violations), (
        f"expected Web Portal Imports violation for {name} in {rel_path}, got {violations}"
    )


def test_every_neutral_component_helper_exists() -> None:
    """An entry without a file would let a later file of that name in unreviewed."""
    mod = _load_project_checks()
    missing = [p for p in mod._COMPONENT_NEUTRAL_HELPER_PATHS if not (REPO_ROOT / p).is_file()]
    assert missing == []


def _seed_workspace_packages(root: Path, names: tuple[str, ...]) -> None:
    for name in names:
        src_dir = root / "packages" / name / "src" / name
        src_dir.mkdir(parents=True, exist_ok=True)
        (src_dir / "__init__.py").write_text("", encoding="utf-8")


def test_package_imports_stage_passes_on_repository_and_matches_architecture() -> None:
    mod = _load_project_checks()
    assert mod.find_package_import_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Package Imports" in stage_names
    assert "Package Imports" in mod.STAGE_INPUTS

    # Handover exceptions are completely gone; the shrink-only allowlists stay empty.
    assert set(mod.ALLOWED_PACKAGE_IMPORT_EXCEPTIONS) == set()
    assert set(mod.ALLOWED_PACKAGE_IMPORT_EXCEPTION_SYMBOLS) == set()
    assert mod.ALLOWED_PACKAGE_IMPORTS["budget_pdf"] == frozenset({"haushaltsrecht", "malenter"})

    # ARCHITECTURE.md must display the exact same allowed-package-imports table.
    arch_text = (REPO_ROOT / "ARCHITECTURE.md").read_text(encoding="utf-8")
    in_table = False
    arch_table: dict[str, frozenset[str]] = {}
    for line in arch_text.splitlines():
        if line.strip() == "### Allowed package imports":
            in_table = True
            continue
        if in_table and line.startswith("##"):
            break
        if in_table and line.startswith("| `"):
            cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            pkg = cells[0].strip("`")
            raw_targets = cells[1].strip()
            if raw_targets == "*(none)*":
                targets: frozenset[str] = frozenset()
            else:
                targets = frozenset(part.strip().strip("`") for part in raw_targets.split(","))
            arch_table[pkg] = targets
    assert arch_table == mod.ALLOWED_PACKAGE_IMPORTS


@pytest.mark.parametrize(
    ("name", "pkg", "filename", "snippet", "forbidden_target"),
    [
        (
            "top_level_import",
            "haushalt",
            "answers.py",
            "import budget_pdf\n",
            "budget_pdf",
        ),
        (
            "top_level_from_import",
            "haushalt",
            "answers.py",
            "from budget_pdf.plans import Table\n",
            "budget_pdf",
        ),
        (
            "app_to_app_import",
            "haushalt",
            "answers.py",
            "from bevoelkerung.answers import population_overview\n",
            "bevoelkerung",
        ),
        (
            "inside_function_from_import",
            "haushalt",
            "answers.py",
            "def helper() -> object:\n    from budget_pdf.plans import Table\n    return Table\n",
            "budget_pdf",
        ),
        (
            "inside_function_plain_import",
            "haushaltsrecht",
            "profiles.py",
            "def helper() -> object:\n    import malenter\n    return malenter\n",
            "malenter",
        ),
        (
            "inside_async_function_import",
            "budget_pdf",
            "plans.py",
            "async def helper() -> object:\n    from haushalt.instance import load_instance\n    return load_instance\n",
            "haushalt",
        ),
        (
            "inside_function_importlib_import_module",
            "haushalt",
            "answers.py",
            'import importlib\n\ndef helper() -> object:\n    return importlib.import_module("budget_pdf.plans")\n',
            "budget_pdf",
        ),
        (
            "inside_function_dunder_import",
            "malenter",
            "cli.py",
            'def helper() -> object:\n    return __import__("haushalt.load")\n',
            "haushalt",
        ),
        (
            "haushaltsrecht_imports_budget_pdf",
            "haushaltsrecht",
            "state_forms.py",
            "from budget_pdf import checks\n",
            "budget_pdf",
        ),
    ],
)
def test_package_imports_stage_goes_red_on_forbidden_imports(
    tmp_path: Path,
    name: str,
    pkg: str,
    filename: str,
    snippet: str,
    forbidden_target: str,
) -> None:
    """Forbidden imports fail the gate at module level, inside functions, and dynamically."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    target = tmp_path / "packages" / pkg / "src" / pkg / filename
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
    )
    assert any(filename in v and repr(forbidden_target) in v for v in violations), (
        f"expected Package Imports violation for {name}, got {violations}"
    )


def test_package_imports_stage_goes_red_on_undeclared_package_stale_exception_and_relocated_paths(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, (*mod.ALLOWED_PACKAGE_IMPORTS, "mystery"))
    (tmp_path / "packages/budget_pdf/src/budget_pdf/state_forms.py").write_text(
        "# copy\n", encoding="utf-8"
    )
    (tmp_path / "packages/haushalt/src/haushalt/frameworks").mkdir(parents=True)

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={
            ("packages/haushalt/src/haushalt/gone.py", "budget_pdf"): "stale",
            ("packages/haushalt/src/haushalt/empty.py", "budget_pdf"): "   ",
        },
    )
    assert any("packages/mystery" in v and "not declared" in v for v in violations)
    assert any("state_forms.py" in v and "relocated" in v for v in violations)
    assert any("haushalt/frameworks" in v and "relocated" in v for v in violations)
    assert any(
        "stale ALLOWED_PACKAGE_IMPORT_EXCEPTIONS" in v and "gone.py" in v for v in violations
    )
    assert any("empty reason" in v and "empty.py" in v for v in violations)


@pytest.mark.parametrize(
    ("name", "filename", "snippet"),
    [
        (
            "new_rule_file_with_totals",
            "sh_rules.py",
            "TOTALS = {10, 18, 19}\n",
        ),
        (
            "hardcoded_rule_total_36",
            "checks.py",
            "def f(table: object, rule: object) -> bool:\n    return table.overall and rule.total == 36\n",
        ),
        (
            "hardcoded_subrow_tuple",
            "checks.py",
            'def f() -> list[str]:\n    return [c for c in ("35c", "35e")]\n',
        ),
        (
            "hardcoded_ifexp_row_set",
            "plans.py",
            "def f(table: object) -> set[int]:\n    total_exp_rows = {17} if table.overall else {18}\n    return total_exp_rows\n",
        ),
    ],
)
def test_form_rows_stage_scans_budget_pdf_and_catches_returned_rules(
    tmp_path: Path,
    name: str,
    filename: str,
    snippet: str,
) -> None:
    """M2: Form Rows must scan packages/budget_pdf/src and refuse state rules returning there."""
    mod = _load_project_checks()
    reader_dir = tmp_path / "packages/budget_pdf/src/budget_pdf"
    reader_dir.mkdir(parents=True)
    (reader_dir / filename).write_text(snippet, encoding="utf-8")

    violations = mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={})
    assert any(f"packages/budget_pdf/src/budget_pdf/{filename}" in v for v in violations), (
        f"expected Form Rows violation for {name}, got {violations}"
    )
    assert "packages/budget_pdf/src/**/*.py" in mod.STAGE_INPUTS["Form Rows"]


def test_package_imports_stage_refuses_reader_reexport_and_unpinned_exception_symbol(
    tmp_path: Path,
) -> None:
    """M2: budget_pdf cannot re-export haushaltsrecht law and excepted files cannot import it."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))

    (tmp_path / "packages/budget_pdf/src/budget_pdf/plans.py").write_text(
        "from haushaltsrecht.state_forms import *\n",
        encoding="utf-8",
    )
    (tmp_path / "packages/haushalt/src/haushalt/load.py").write_text(
        "from budget_pdf.plans import PARTIAL_RESULT_FORM\n",
        encoding="utf-8",
    )

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={("packages/haushalt/src/haushalt/load.py", "budget_pdf"): "synthetic"},
        allowed_exception_symbols={
            ("packages/haushalt/src/haushalt/load.py", "budget_pdf"): frozenset(
                {"budget_pdf.plans.read_document"}
            )
        },
    )
    assert any("packages/budget_pdf/src/budget_pdf/plans.py" in v for v in violations), (
        f"expected wildcard/state_forms violation in budget_pdf/plans.py, got {violations}"
    )
    assert any("packages/haushalt/src/haushalt/load.py" in v for v in violations), (
        f"expected unpinned symbol violation in haushalt/load.py, got {violations}"
    )


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        (
            "from_importlib_import_module_alias",
            'from importlib import import_module as im\n\ndef f() -> object:\n    return im("budget_pdf.plans")\n',
        ),
        (
            "import_importlib_alias",
            'import importlib as il\n\ndef f() -> object:\n    return il.import_module("budget_pdf.plans")\n',
        ),
        (
            "from_importlib_util_find_spec_alias",
            'from importlib.util import find_spec as fs\n\ndef f() -> object:\n    return fs("budget_pdf")\n',
        ),
        (
            "assigned_dunder_import_alias",
            'imp = __import__\n\ndef f() -> object:\n    return imp("budget_pdf.plans")\n',
        ),
    ],
)
def test_package_imports_stage_catches_aliased_dynamic_imports(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    """M2: Package Imports must catch aliased importlib/find_spec/__import__ calls."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/haushalt/src/haushalt/answers.py").write_text(snippet, encoding="utf-8")

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
    )
    assert any("answers.py" in v and "'budget_pdf'" in v for v in violations), (
        f"expected aliased dynamic import violation for {name}, got {violations}"
    )


@pytest.mark.parametrize(
    ("pkg", "filename", "snippet"),
    [
        (
            "haushalt",
            "answers.py",
            "from haushaltsrecht import SCHLESWIG_HOLSTEIN\n",
        ),
        (
            "haushalt",
            "answers.py",
            "from haushaltsrecht.state_forms import PARTIAL_RESULT_FORM\n",
        ),
        (
            "budget_pdf",
            "checks.py",
            "from haushaltsrecht.forms import RULES\n",
        ),
        (
            "budget_pdf",
            "plans.py",
            "from haushaltsrecht import SCHLESWIG_HOLSTEIN\n",
        ),
    ],
)
def test_package_imports_stage_refuses_sh_globals_and_state_law_submodules_outside_haushaltsrecht(
    tmp_path: Path,
    pkg: str,
    filename: str,
    snippet: str,
) -> None:
    """M1+M2: budget_pdf and haushalt must read state law through StateProfile, not SH globals."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages" / pkg / "src" / pkg / filename).write_text(snippet, encoding="utf-8")

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
    )
    assert any(filename in v and "StateProfile" in v for v in violations), (
        f"expected StateProfile-only violation in {pkg}/{filename}, got {violations}"
    )


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        (
            "any_receiver_dot_total",
            "def f(table, r):\n    return table.overall and r.total == 36\n",
        ),
        (
            "finding_literal_row",
            'def f(Finding, c):\n    return Finding(35, c, 0, 0, 0, "subrows")\n',
        ),
        (
            "max_form_row_48_bound",
            "def f(c1_num):\n    return 1 <= c1_num <= 48\n",
        ),
        (
            "framework_code_regex",
            'import re\nCODE = re.compile(r"^[1-6]\\.\\d\\.\\d$")\n',
        ),
        (
            "account_prefix_literal",
            'def f(item):\n    return item.startswith("5372")\n',
        ),
    ],
)
def test_form_rows_stage_catches_l2_reader_rule_shapes(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    """L2: Form Rows catches generic .total, Finding(row), <= 48, framework regexes, and account prefixes."""
    mod = _load_project_checks()
    d = tmp_path / "packages/budget_pdf/src/budget_pdf"
    d.mkdir(parents=True)
    (d / "probe.py").write_text(snippet, encoding="utf-8")

    violations = mod.find_form_row_violations(
        tmp_path,
        allowed_files={},
        allowed_web_exceptions={},
    )
    assert any("probe.py" in v for v in violations), (
        f"expected Form Rows violation for {name}, got {violations}"
    )


def test_package_imports_stage_fails_on_stale_pinned_exception_symbol(tmp_path: Path) -> None:
    """L2: ALLOWED_PACKAGE_IMPORT_EXCEPTION_SYMBOLS must be shrink-only (stale symbols fail)."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/haushalt/src/haushalt/load.py").write_text(
        "from budget_pdf.plans import Table\n",
        encoding="utf-8",
    )

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={("packages/haushalt/src/haushalt/load.py", "budget_pdf"): "handover"},
        allowed_exception_symbols={
            ("packages/haushalt/src/haushalt/load.py", "budget_pdf"): frozenset(
                {"budget_pdf.plans.Table", "budget_pdf.plans.StaleSymbol"}
            )
        },
    )
    assert any("StaleSymbol" in v for v in violations), (
        f"expected stale pinned symbol violation, got {violations}"
    )


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        (
            "importlib_dunder_import",
            'import importlib\nm = importlib.__import__("budget_pdf.plans")\n',
        ),
        (
            "sys_modules_subscript",
            'import sys\nm = sys.modules["budget_pdf.plans"]\n',
        ),
        (
            "sys_modules_get",
            'import sys\nm = sys.modules.get("budget_pdf.plans")\n',
        ),
        (
            "pkgutil_resolve_name",
            'import pkgutil\nm = pkgutil.resolve_name("budget_pdf.plans:Table")\n',
        ),
        (
            "pkgutil_resolve_name_alias",
            'from pkgutil import resolve_name as rn\nm = rn("budget_pdf.plans:Table")\n',
        ),
    ],
)
def test_package_imports_stage_catches_l2_indirect_import_shapes(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    """L2: Package Imports catches importlib.__import__, sys.modules, and pkgutil.resolve_name."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/haushalt/src/haushalt/answers.py").write_text(snippet, encoding="utf-8")

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
    )
    assert any("answers.py" in v and "'budget_pdf'" in v for v in violations), (
        f"expected indirect import violation for {name}, got {violations}"
    )


def test_package_imports_stage_refuses_reader_reexport_via_excepted_module(tmp_path: Path) -> None:
    """L2: importing a budget_pdf reader symbol through an excepted haushalt module must fail."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/haushalt/src/haushalt/load.py").write_text(
        "from budget_pdf.plans import Table\n",
        encoding="utf-8",
    )
    (tmp_path / "packages/haushalt/src/haushalt/answers.py").write_text(
        "from haushalt.load import Table\n",
        encoding="utf-8",
    )

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={("packages/haushalt/src/haushalt/load.py", "budget_pdf"): "handover"},
        allowed_exception_symbols={
            ("packages/haushalt/src/haushalt/load.py", "budget_pdf"): frozenset(
                {"budget_pdf.plans.Table"}
            )
        },
    )
    assert any("answers.py" in v and "Table" in v and "budget_pdf" in v for v in violations), (
        f"expected transitive re-export violation in answers.py, got {violations}"
    )


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        (
            "import_as_alias_attr",
            "import haushalt.load as hl\ndef f() -> object:\n    return hl.Table\n",
        ),
        (
            "import_dotted_attr",
            "import haushalt.load\ndef f() -> object:\n    return haushalt.load.Table\n",
        ),
        (
            "from_pkg_import_mod_as_alias",
            "from haushalt import load as hl\ndef f() -> object:\n    return hl.Table\n",
        ),
        (
            "from_pkg_import_mod",
            "from haushalt import load\ndef f() -> object:\n    return load.Table\n",
        ),
        (
            "relative_import_mod_as_alias",
            "from . import load as hl\ndef f() -> object:\n    return hl.Table\n",
        ),
        (
            "reassigned_module_alias",
            "import haushalt.load as hl\nmod = hl\ndef f() -> object:\n    return mod.Table\n",
        ),
        (
            "getattr_on_module_alias",
            'import haushalt.load as hl\ndef f() -> object:\n    return getattr(hl, "Table")\n',
        ),
        (
            "relative_from_import_symbol",
            "from .load import Table\ndef f() -> object:\n    return Table\n",
        ),
        (
            "star_import_from_excepted_module",
            "from haushalt.load import *\n",
        ),
    ],
)
def test_package_imports_stage_catches_l4_attribute_access_via_excepted_module_aliases(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    """L4: Package Imports follows attribute access through module aliases of excepted modules."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/haushalt/src/haushalt/load.py").write_text(
        "from budget_pdf.plans import Table\n",
        encoding="utf-8",
    )
    (tmp_path / "packages/haushalt/src/haushalt/answers.py").write_text(snippet, encoding="utf-8")

    # Fails both with pinned exception symbols and with unpinned allowed_exceptions.
    for pinned in (
        {
            ("packages/haushalt/src/haushalt/load.py", "budget_pdf"): frozenset(
                {"budget_pdf.plans.Table"}
            )
        },
        {},
    ):
        violations = mod.find_package_import_violations(
            tmp_path,
            allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
            allowed_exceptions={
                ("packages/haushalt/src/haushalt/load.py", "budget_pdf"): "handover"
            },
            allowed_exception_symbols=pinned,
        )
        assert any("answers.py" in v and "budget_pdf" in v for v in violations), (
            f"expected L4 transitive violation for {name} (pinned={bool(pinned)}), got {violations}"
        )


@pytest.mark.parametrize(
    ("name", "snippet"),
    [
        ("bare_malenter", "import malenter\n"),
        ("malenter_db", "from malenter.db import connect\n"),
        ("malenter_sandbox", "from malenter.sandbox import run_reader_in_sandbox\n"),
        ("malenter_config", "from malenter import config\n"),
        ("malenter_reading_star", "from malenter.reading import *\n"),
    ],
)
def test_package_imports_stage_restricts_budget_pdf_to_core_handover_modules(
    tmp_path: Path,
    name: str,
    snippet: str,
) -> None:
    """budget_pdf may import only malenter.reading and malenter.statement_checks from malenter."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/budget_pdf/src/budget_pdf/plans.py").write_text(snippet, encoding="utf-8")

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
        allowed_exception_symbols={},
    )
    assert any("plans.py" in v and "malenter.reading" in v for v in violations), (
        f"expected reader core-module restriction violation for {name}, got {violations}"
    )


def test_package_imports_stage_refuses_relocated_checks_and_duplicate_handover_types_in_budget_pdf(
    tmp_path: Path,
) -> None:
    """budget_pdf/checks.py and duplicate handover model classes in budget_pdf must fail the gate."""
    mod = _load_project_checks()
    _seed_workspace_packages(tmp_path, tuple(mod.ALLOWED_PACKAGE_IMPORTS))
    (tmp_path / "packages/budget_pdf/src/budget_pdf/checks.py").write_text(
        "# second copy\n", encoding="utf-8"
    )
    (tmp_path / "packages/budget_pdf/src/budget_pdf/plans.py").write_text(
        "class Table:\n    pass\n", encoding="utf-8"
    )

    violations = mod.find_package_import_violations(
        tmp_path,
        allowed_imports=mod.ALLOWED_PACKAGE_IMPORTS,
        allowed_exceptions={},
        allowed_exception_symbols={},
    )
    assert any("budget_pdf/checks.py" in v and "relocated" in v for v in violations)
    assert any("budget_pdf/plans.py" in v and "'Table'" in v for v in violations)


# ---------------------------------------------------------------------------
# Safe Intake gate stage (hh-safe-intake req 6)
# ---------------------------------------------------------------------------


def test_safe_intake_stage_passes_on_repository() -> None:
    mod = _load_project_checks()
    assert mod.find_safe_intake_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Safe Intake" in stage_names
    assert "Safe Intake" in mod.STAGE_INPUTS
    assert not any(
        rel.startswith("packages/election_files/")
        for rel, _target in mod.ALLOWED_SAFE_INTAKE_EXCEPTIONS
    )
    for expected_mod in (
        "election_files.dispatch",
        "election_files.excel_io",
        "election_files.federal",
        "election_files.municipal_table",
        "election_files.state_workbook",
        "election_files.wahlen_sh_companion",
        "election_files.wahlen_sh_csv",
        "election_files.xls_formulas",
    ):
        assert expected_mod in mod.SAFE_INTAKE_READER_FUNCTIONS
    assert {"inspect_xls_metadata", "inspect_xls_formulas"} <= mod.SAFE_INTAKE_READER_FUNCTIONS[
        "election_files.xls_formulas"
    ]


def test_safe_intake_stage_goes_red_on_parser_import_outside_readers(tmp_path: Path) -> None:
    mod = _load_project_checks()
    app_dir = tmp_path / "packages/haushalt/src/haushalt"
    app_dir.mkdir(parents=True)
    (app_dir / "bad_parser.py").write_text(
        "import openpyxl\nfrom pdfminer.high_level import extract_text\n",
        encoding="utf-8",
    )

    violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("bad_parser.py" in v and "'openpyxl'" in v for v in violations)
    assert any("bad_parser.py" in v and "'pdfminer'" in v for v in violations)


def test_safe_intake_stage_goes_red_on_direct_pdftotext_and_direct_reader_calls(
    tmp_path: Path,
) -> None:
    mod = _load_project_checks()
    proof_dir = tmp_path / "packages/haushalt/src/haushalt/proof"
    proof_dir.mkdir(parents=True)
    (proof_dir / "text.py").write_text(
        "import subprocess\ndef bad(p: str) -> bytes:\n"
        "    return subprocess.run(['pdftotext', '-layout', p, '-'], capture_output=True).stdout\n",
        encoding="utf-8",
    )

    bev_dir = tmp_path / "packages/bevoelkerung/src/bevoelkerung"
    bev_dir.mkdir(parents=True)
    (bev_dir / "load.py").write_text(
        "from bevoelkerung.reader import read_workbook\n"
        "def bad(p: object) -> object:\n"
        "    return read_workbook(p)\n",
        encoding="utf-8",
    )

    fs_dir = tmp_path / "packages/finanzstatistik/src/finanzstatistik"
    fs_dir.mkdir(parents=True)
    (fs_dir / "load.py").write_text(
        "from finanzstatistik import debt_reader as dr\n"
        "def bad(p: object) -> object:\n"
        "    return dr.read_debt_workbook(p)\n",
        encoding="utf-8",
    )

    violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("proof/text.py" in v and "pdftotext" in v for v in violations)
    assert any("bevoelkerung/load.py" in v and "read_workbook" in v for v in violations)
    assert any("finanzstatistik/load.py" in v and "read_debt_workbook" in v for v in violations)

    wahlen_dir = tmp_path / "packages/wahlen/src/wahlen"
    wahlen_dir.mkdir(parents=True)
    (wahlen_dir / "direct_call.py").write_text(
        "from election_files import read_election_file, read_federal_zip\n"
        "def bad(p: object) -> tuple[object, object]:\n"
        "    return read_election_file(p), read_federal_zip(p)\n",
        encoding="utf-8",
    )
    wahlen_violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("direct_call.py" in v and "read_election_file" in v for v in wahlen_violations)
    assert any("direct_call.py" in v and "read_federal_zip" in v for v in wahlen_violations)


def test_safe_intake_stage_rejects_stale_or_empty_exceptions(tmp_path: Path) -> None:
    mod = _load_project_checks()
    pkg_dir = tmp_path / "packages/malenter/src/malenter"
    pkg_dir.mkdir(parents=True)
    (pkg_dir / "clean.py").write_text("x = 1\n", encoding="utf-8")

    violations = mod.find_safe_intake_violations(
        tmp_path,
        allowed_exceptions={
            ("packages/election_files/src/election_files/zip_io.py", "zipfile"): "stale entry",
            ("packages/election_files/src/election_files/empty.py", "pdfminer"): "   ",
        },
    )
    assert any("stale ALLOWED_SAFE_INTAKE_EXCEPTIONS" in v and "zip_io.py" in v for v in violations)
    assert any("empty reason" in v and "empty.py" in v for v in violations)


def test_f2_safe_intake_stage_catches_variable_built_pdftotext_and_indirect_reader_refs(
    tmp_path: Path,
) -> None:
    """F2: variable-built pdftotext subprocess call and map()/alias reader refs must go red."""
    mod = _load_project_checks()
    proof_dir = tmp_path / "packages/haushalt/src/haushalt/proof"
    proof_dir.mkdir(parents=True)
    # Exact pattern removed from packages/haushalt/src/haushalt/proof/text.py:
    (proof_dir / "text.py").write_text(
        "import subprocess\n"
        "from pathlib import Path\n"
        "def pdf_pages(path: Path) -> list[str]:\n"
        "    command = ['pdftotext', '-layout']\n"
        "    command += [str(path), '-']\n"
        "    result = subprocess.run(command, check=True, capture_output=True)\n"
        "    return [result.stdout.decode('utf-8')]\n",
        encoding="utf-8",
    )

    bev_dir = tmp_path / "packages/bevoelkerung/src/bevoelkerung"
    bev_dir.mkdir(parents=True)
    (bev_dir / "map_call.py").write_text(
        "from bevoelkerung.reader import read_workbook\n"
        "def go(paths: list[object]) -> list[object]:\n"
        "    return list(map(read_workbook, paths))\n",
        encoding="utf-8",
    )
    (bev_dir / "alias_call.py").write_text(
        "from bevoelkerung.reader import read_workbook\n"
        "read = read_workbook\n"
        "def go(path: object) -> object:\n"
        "    return read(path)\n",
        encoding="utf-8",
    )

    violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("proof/text.py" in v and "pdftotext" in v for v in violations), violations
    assert any("map_call.py" in v and "read_workbook" in v for v in violations), violations
    assert any("alias_call.py" in v and "read_workbook" in v for v in violations), violations


def test_f5_safe_intake_uses_single_exception_list_and_flags_budget_pdf_cli() -> None:
    """F5: no second allowlist; budget_pdf/__main__.py is flagged unless explicitly excepted."""
    mod = _load_project_checks()
    assert not hasattr(mod, "SAFE_INTAKE_INTERNAL_READER_CALLERS")
    key = ("packages/budget_pdf/src/budget_pdf/__main__.py", "budget_pdf.text.read_pages")
    assert key in mod.ALLOWED_SAFE_INTAKE_EXCEPTIONS
    assert mod.ALLOWED_SAFE_INTAKE_EXCEPTIONS[key].strip()

    violations = mod.find_safe_intake_violations(REPO_ROOT, allowed_exceptions={})
    assert any("budget_pdf/__main__.py" in v and "read_pages" in v for v in violations), violations


def test_n4_safe_intake_stage_catches_relative_and_dotted_reader_imports(tmp_path: Path) -> None:
    """N4: relative imports, dotted module imports and inspect_document must go red."""
    mod = _load_project_checks()
    bev_dir = tmp_path / "packages/bevoelkerung/src/bevoelkerung"
    bev_dir.mkdir(parents=True)
    (bev_dir / "rel_fn.py").write_text(
        "from .reader import read_workbook\ndef go(p: object) -> object:\n    return read_workbook(p)\n",
        encoding="utf-8",
    )
    (bev_dir / "rel_mod.py").write_text(
        "from . import reader\ndef go(p: object) -> object:\n    return reader.read_workbook(p)\n",
        encoding="utf-8",
    )
    (bev_dir / "dotted_own.py").write_text(
        "import bevoelkerung.reader\ndef go(p: object) -> object:\n    return bevoelkerung.reader.read_workbook(p)\n",
        encoding="utf-8",
    )

    hh_dir = tmp_path / "packages/haushalt/src/haushalt"
    hh_dir.mkdir(parents=True)
    (hh_dir / "dotted_cross.py").write_text(
        "import budget_pdf.text\ndef go(p: object) -> object:\n    return budget_pdf.text.read_pages(p)\n",
        encoding="utf-8",
    )
    (hh_dir / "direct_inspect.py").write_text(
        "from budget_pdf.__main__ import inspect_document\ndef go(p: object) -> object:\n    return inspect_document(p)\n",
        encoding="utf-8",
    )

    violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("rel_fn.py" in v and "read_workbook" in v for v in violations), violations
    assert any("rel_mod.py" in v and "read_workbook" in v for v in violations), violations
    assert any("dotted_own.py" in v and "read_workbook" in v for v in violations), violations
    assert any("dotted_cross.py" in v and "read_pages" in v for v in violations), violations
    assert any("direct_inspect.py" in v and "inspect_document" in v for v in violations), violations


def test_l4_safe_intake_stage_catches_polars_read_excel_modern_parsers_and_star_import(
    tmp_path: Path,
) -> None:
    """L4: polars.read_excel, fastexcel, pymupdf, pypdfium2 and wildcard reader imports go red."""
    mod = _load_project_checks()
    fs_dir = tmp_path / "packages/finanzstatistik/src/finanzstatistik"
    fs_dir.mkdir(parents=True)
    (fs_dir / "pl_excel.py").write_text(
        "import polars as pl\ndef go(p: object) -> object:\n    return pl.read_excel(p)\n",
        encoding="utf-8",
    )
    (fs_dir / "pl_excel_from.py").write_text(
        "from polars import read_excel\ndef go(p: object) -> object:\n    return read_excel(p)\n",
        encoding="utf-8",
    )
    (fs_dir / "use_fastexcel.py").write_text(
        "import fastexcel\ndef go(p: object) -> object:\n    return fastexcel.read_excel(p)\n",
        encoding="utf-8",
    )
    (fs_dir / "use_pymupdf.py").write_text(
        "import pymupdf\ndef go(p: object) -> object:\n    return pymupdf.open(p)\n",
        encoding="utf-8",
    )
    (fs_dir / "use_pypdfium2.py").write_text(
        "import pypdfium2\ndef go(p: object) -> object:\n    return pypdfium2.PdfDocument(p)\n",
        encoding="utf-8",
    )
    (fs_dir / "star_reader.py").write_text(
        "from finanzstatistik.debt_reader import *\n"
        "def go(p: object) -> object:\n"
        "    return read_debt_workbook(p)\n",
        encoding="utf-8",
    )

    violations = mod.find_safe_intake_violations(tmp_path, allowed_exceptions={})
    assert any("pl_excel.py" in v and "read_excel" in v for v in violations), violations
    assert any("pl_excel_from.py" in v and "read_excel" in v for v in violations), violations
    assert any("use_fastexcel.py" in v and "'fastexcel'" in v for v in violations), violations
    assert any("use_pymupdf.py" in v and "'pymupdf'" in v for v in violations), violations
    assert any("use_pypdfium2.py" in v and "'pypdfium2'" in v for v in violations), violations
    assert any("star_reader.py" in v and "debt_reader" in v for v in violations), violations


def test_core_dataset_names_stage_passes_on_repository() -> None:
    """Core Dataset Names gate passes on the real repository and is wired in STAGES/STAGE_INPUTS."""
    mod = _load_project_checks()
    assert mod.find_core_dataset_name_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Core Dataset Names" in stage_names
    assert "Core Dataset Names" in mod.STAGE_INPUTS


def test_core_dataset_names_stage_goes_red_on_dataset_name_outside_migrations(
    tmp_path: Path,
) -> None:
    """Any dataset id, recipe or archive env var returning to packages/malenter/src turns red."""
    mod = _load_project_checks()
    manifest_dir = tmp_path / "packages/pegel/src/pegel"
    manifest_dir.mkdir(parents=True)
    (manifest_dir / "dataset.toml").write_text(
        'id = "pegel"\n'
        "order = 40\n"
        "[commands.load]\n"
        'module = "pegel"\n'
        'recipe = "pegel-load"\n'
        'args = ["{file}"]\n'
        "[commands.release]\n"
        'module = "pegel"\n'
        'args = ["{out}"]\n'
        "[compare]\n"
        'required = ["levels.csv"]\n'
        "[[test_archives]]\n"
        'env = "PEGEL_ARCHIVE"\n'
        'archive_keys = ["pegel"]\n'
        'fixture = "pegel_archive"\n',
        encoding="utf-8",
    )

    core_src = tmp_path / "packages/malenter/src/malenter"
    migrations_dir = core_src / "migrations" / "versions"
    migrations_dir.mkdir(parents=True)
    # Applied migrations are allowed to name dataset schemas and tables.
    (migrations_dir / "0001_pegel.py").write_text(
        'SCHEMA = "pegel"\nARCHIVE = "PEGEL_ARCHIVE"\n',
        encoding="utf-8",
    )
    assert mod.find_core_dataset_name_violations(tmp_path) == []

    # Re-introducing a dataset id, recipe or archive env var in core src fails loudly.
    (core_src / "pipeline.py").write_text(
        'if ds == "pegel":\n    recipe = "pegel-load"\n    env = "PEGEL_ARCHIVE"\n',
        encoding="utf-8",
    )
    violations = mod.find_core_dataset_name_violations(tmp_path)
    assert any("pipeline.py:1" in v and "pegel" in v for v in violations)
    assert any("pipeline.py:2" in v and "pegel-load" in v for v in violations)
    assert any("pipeline.py:3" in v and "PEGEL_ARCHIVE" in v for v in violations)
    assert not any("migrations" in v for v in violations)


def test_web_portal_imports_refuses_termine_src_shared_and_cross_portal_bypass(
    tmp_path: Path,
) -> None:
    """Requirement 4: web/termine is governed by the single Web Portal Imports stage with no src/shared/."""
    mod = _load_project_checks()
    assert not hasattr(mod, "find_termine_shared_boundary_violations")
    assert mod.find_web_portal_import_violations(REPO_ROOT) == []

    for pkg in ("_shared", "haushalt", "wahlen", "termine"):
        (tmp_path / "web" / pkg).mkdir(parents=True, exist_ok=True)
    shared_ok = tmp_path / "web/termine/src/lib/ok.ts"
    shared_ok.parent.mkdir(parents=True, exist_ok=True)
    shared_ok.write_text('export { locales } from "web-shared/locales";\n', encoding="utf-8")
    assert mod.find_web_portal_import_violations(tmp_path) == []

    legacy_shared = tmp_path / "web/termine/src/shared/ok.ts"
    legacy_shared.parent.mkdir(parents=True, exist_ok=True)
    legacy_shared.write_text('export { locales } from "web-shared/locales";\n', encoding="utf-8")
    assert any(
        "web/termine/src/shared" in v for v in mod.find_web_portal_import_violations(tmp_path)
    )


def test_form_rows_and_unit_heuristics_do_not_skip_web_termine(tmp_path: Path) -> None:
    """F9: Form Rows (except calendar .feeds) and Unit Heuristics scan web/termine/src/."""
    mod = _load_project_checks()
    clean_feeds = tmp_path / "web/termine/src/lib/feeds.ts"
    clean_feeds.parent.mkdir(parents=True)
    clean_feeds.write_text(
        "export function listSlugs(d: { feeds: string[] }): string[] { return d.feeds; }\n",
        encoding="utf-8",
    )
    assert mod.find_form_row_violations(tmp_path, allowed_files={}, allowed_web_exceptions={}) == []

    bad_row = tmp_path / "web/termine/src/lib/bad_row.ts"
    bad_row.write_text(
        'export function pick(row: number): string { return row === 12 ? "x" : "y"; }\n',
        encoding="utf-8",
    )
    form_violations = mod.find_form_row_violations(
        tmp_path, allowed_files={}, allowed_web_exceptions={}
    )
    assert any("web/termine/src/lib/bad_row.ts" in v for v in form_violations), form_violations

    bad_unit = tmp_path / "web/termine/src/lib/bad_unit.ts"
    bad_unit.write_text(
        "export const isWhole = (label: string) => /gesamtbudget/i.test(label);\n",
        encoding="utf-8",
    )
    unit_violations = mod.find_unit_heuristics_violations(tmp_path, allowed_exceptions={})
    assert any("web/termine/src/lib/bad_unit.ts" in v for v in unit_violations), unit_violations


def test_package_imports_isolates_beteiligungen_haushalt_and_reader(tmp_path: Path) -> None:
    """Req 7: beteiligungen and haushalt import nothing of each other, and budget_pdf imports neither."""
    mod = _load_project_checks()
    for pkg in mod.ALLOWED_PACKAGE_IMPORTS:
        src = tmp_path / "packages" / pkg / "src" / pkg
        src.mkdir(parents=True)
        (src / "__init__.py").write_text("", encoding="utf-8")

    # Baseline clean synthetic tree passes
    assert mod.find_package_import_violations(tmp_path, allowed_exceptions={}) == []

    # Every forbidden cross-edge must turn Package Imports red
    forbidden_cases = [
        ("beteiligungen", "bad_haushalt.py", "import haushalt.answers\n", "haushalt"),
        (
            "haushalt",
            "bad_beteiligungen.py",
            "from beteiligungen import answers\n",
            "beteiligungen",
        ),
        (
            "beteiligungen",
            "bad_reader.py",
            "from budget_pdf.holdings import read_holdings_overviews\n",
            "budget_pdf",
        ),
        ("budget_pdf", "bad_haushalt.py", "import haushalt\n", "haushalt"),
        ("budget_pdf", "bad_beteiligungen.py", "from beteiligungen import load\n", "beteiligungen"),
        (
            "budget_pdf",
            "bad_core_orgs.py",
            "from malenter import organisations\n",
            "malenter.organisations",
        ),
    ]
    for pkg, filename, snippet, expected_token in forbidden_cases:
        target = tmp_path / "packages" / pkg / "src" / pkg / filename
        target.write_text(snippet, encoding="utf-8")
        try:
            violations = mod.find_package_import_violations(tmp_path, allowed_exceptions={})
            assert any(filename in v and expected_token in v for v in violations), (
                f"expected Package Imports violation for {pkg}/{filename} ({expected_token}), got {violations}"
            )
        finally:
            target.unlink()


def test_schedule_forms_stage_passes_on_repository_and_refuses_second_parser_or_law_literal(
    tmp_path: Path,
) -> None:
    """Schedule Forms gate passes on repo and turns red on duplicate Nr. 17 parser or hardcoded law."""
    mod = _load_project_checks()
    assert mod.find_schedule_form_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Schedule Forms" in stage_names
    assert "Schedule Forms" in mod.STAGE_INPUTS
    assert set(mod.ALLOWED_SCHEDULE_FORM_EXCEPTIONS) == {
        ("packages/haushalt/src/haushalt/answers.py", "kameral"),
        ("packages/haushalt/src/haushalt/tax_overview.py", "kameral"),
    }
    assert all(reason.strip() for reason in mod.ALLOWED_SCHEDULE_FORM_EXCEPTIONS.values())
    assert mod.ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS == {}

    # 1. Duplicate Nr. 17 parser in holdings.py -> red
    holdings_file = tmp_path / "packages/budget_pdf/src/budget_pdf/holdings.py"
    holdings_file.parent.mkdir(parents=True)
    holdings_file.write_text("def _parse_nr17(page):\n    return [], []\n", encoding="utf-8")
    v1 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("_parse_nr17" in v and "holdings.py" in v for v in v1), v1
    holdings_file.unlink()

    # 2. Hardcoded schedule heading in haushalt -> red
    hh_file = tmp_path / "packages/haushalt/src/haushalt/bad_sched.py"
    hh_file.parent.mkdir(parents=True)
    hh_file.write_text('HEADING = "Verbindlichkeitenspiegel"\n', encoding="utf-8")
    v2 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("Verbindlichkeitenspiegel" in v and "bad_sched.py" in v for v in v2), v2
    hh_file.unlink()

    # 3. Finding 8: hardcoded Nr. 17 or 'kameral' outside haushaltsrecht -> red
    nr17_bad = tmp_path / "packages/haushalt/src/haushalt/bad_nr17.py"
    nr17_bad.write_text('REF = "§ 6 Abs. 1 Nr. 17"\n', encoding="utf-8")
    v3 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("Nr. 17" in v and "bad_nr17.py" in v for v in v3), v3
    nr17_bad.unlink()

    kam_bad = tmp_path / "packages/haushalt/src/haushalt/bad_kameral.py"
    kam_bad.write_text('IS_OLD = "kameral" in note.lower()\n', encoding="utf-8")
    v4 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("kameral" in v and "bad_kameral.py" in v for v in v4), v4
    kam_bad.unlink()

    # 4. Finding 6: form code / label_token literals inside budget_pdf/schedules.py -> red
    sched_file = tmp_path / "packages/budget_pdf/src/budget_pdf/schedules.py"
    sched_file.write_text('CODE = "792..5"\n', encoding="utf-8")
    v5 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("792..5" in v and "schedules.py" in v for v in v5), v5

    sched_file.write_text('TOK = "ordentliche tilgung"\n', encoding="utf-8")
    v6 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("ordentliche tilgung" in v and "schedules.py" in v for v in v6), v6

    # 5. Clean synthetic tree -> green
    sched_file.write_text("def parse_nr17_schedule_page(page):\n    return []\n", encoding="utf-8")
    assert mod.find_schedule_form_violations(tmp_path, allowed_exceptions={}) == []

    # 6. Finding 6: form tokens inside longer literals, regexes, or f-strings -> red
    sched_file.write_text('MSG = "Keine Angaben — Fehlanzeige"\n', encoding="utf-8")
    v7 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("fehlanzeige" in v.lower() and "schedules.py" in v for v in v7), v7

    sched_file.write_text('import re\nPAT = re.compile(r"ordentliche tilgung")\n', encoding="utf-8")
    v8 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("ordentliche tilgung" in v.lower() and "schedules.py" in v for v in v8), v8

    sched_file.write_text('def f(y: int) -> str:\n    return f"ve_total:{y}"\n', encoding="utf-8")
    v9 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("ve_total" in v.lower() and "schedules.py" in v for v in v9), v9

    sched_file.write_text('def f(y: int) -> str:\n    return f"ve_plan_{y}"\n', encoding="utf-8")
    v10 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("ve_plan_" in v.lower() and "schedules.py" in v for v in v10), v10

    sched_file.write_text('UNIT = "in TEUR"\n', encoding="utf-8")
    v11 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("teur" in v.lower() and "schedules.py" in v for v in v11), v11

    holdings_file.write_text('KEY = "total_debt_nr17"\n', encoding="utf-8")
    v12 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("total_debt_nr17" in v.lower() and "holdings.py" in v for v in v12), v12
    holdings_file.unlink()

    # 7. Review 1 M2 & L2: duplicate helper from _table_primitives.py, redundant re-export,
    # and nested/method duplicate schedule parser -> red
    prim_file = tmp_path / "packages/budget_pdf/src/budget_pdf/_table_primitives.py"
    prim_file.write_text(
        "class _ColAnchor:\n    pass\n\ndef _precision_from_token(raw: str) -> int:\n    return 1\n",
        encoding="utf-8",
    )
    sched_file.write_text(
        "def _precision_from_token(raw: str) -> int:\n    return 2\n", encoding="utf-8"
    )
    v13 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("_precision_from_token" in v and "schedules.py" in v for v in v13), v13

    sched_file.write_text(
        "from budget_pdf._table_primitives import _ColAnchor as _ColAnchor\n",
        encoding="utf-8",
    )
    v14 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("_ColAnchor" in v and "schedules.py" in v for v in v14), v14
    sched_file.write_text("def parse_nr17_schedule_page(page):\n    return []\n", encoding="utf-8")

    nested_file = tmp_path / "packages/beteiligungen/src/beteiligungen/sneaky.py"
    nested_file.parent.mkdir(parents=True)
    nested_file.write_text(
        "class Reader:\n    def _parse_nr17(self, page):\n        return []\n",
        encoding="utf-8",
    )
    v15 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("_parse_nr17" in v and "sneaky.py" in v for v in v15), v15
    nested_file.unlink()
    prim_file.unlink()

    # 8. Review 3 L8: form literals in sibling budget_pdf modules, municipality names,
    # hardcoded budget years, and hardcoded million fallbacks in schedules.py -> red
    sibling_file = tmp_path / "packages/budget_pdf/src/budget_pdf/helper.py"
    sibling_file.write_text('MSG = "ordentliche tilgung"\n', encoding="utf-8")
    v16 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("ordentliche tilgung" in v.lower() and "helper.py" in v for v in v16), v16
    sibling_file.unlink()

    sched_file.write_text('NAME = "Malente"\n', encoding="utf-8")
    v17 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("malente" in v.lower() and "schedules.py" in v for v in v17), v17

    sched_file.write_text("YEAR = 2024\n", encoding="utf-8")
    v18 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("2024" in v and "schedules.py" in v for v in v18), v18

    sched_file.write_text("SCALE = form.default_unit_eur or 1_000_000\n", encoding="utf-8")
    v19 = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
    assert any("1000000" in v or "1_000_000" in v for v in v19), v19


def test_component_imports_stage_passes_on_repository() -> None:
    """Component Imports passes on the repository with zero allowlist exceptions."""
    mod = _load_project_checks()
    assert mod.find_component_import_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Component Imports" in stage_names
    assert "Component Imports" in mod.STAGE_INPUTS
    assert mod.ALLOWED_COMPONENT_IMPORT_EXCEPTIONS == {}


def test_component_imports_stage_goes_red_on_dataset_and_api_imports(tmp_path: Path) -> None:
    """Any dataset-module or API-type import in src/components/ or statement.ts fails."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/haushalt/src/components"
    nested_dir = comp_dir / "years"
    nested_dir.mkdir(parents=True)
    lib_dir = tmp_path / "web/haushalt/src/lib"
    lib_dir.mkdir(parents=True)

    # Clean neutral component and statement module pass.
    (lib_dir / "statement.ts").write_text(
        'import type { ChartSlot } from "./colours.ts";\nexport type S = ChartSlot;\n',
        encoding="utf-8",
    )
    (comp_dir / "Clean.svelte").write_text(
        '<script lang="ts">\n'
        'import { scaleLinear } from "d3-scale";\n'
        'import type { S } from "../lib/statement.ts";\n'
        'import { fill } from "../lib/text.ts";\n'
        'import Other from "./Other.svelte";\n'
        "</script>\n",
        encoding="utf-8",
    )
    assert mod.find_component_import_violations(tmp_path, allowed_exceptions={}) == []

    # Forbidden cases that must turn the stage red.
    bad_cases = [
        (
            comp_dir / "BadApiType.svelte",
            '<script lang="ts">\nimport type { Budget } from "../lib/api/index.ts";\n</script>\n',
            "../lib/api/index.ts",
        ),
        (
            comp_dir / "BadDataset.astro",
            '---\nimport { resolveYearContext } from "../lib/budget.ts";\n---\n',
            "../lib/budget.ts",
        ),
        (
            nested_dir / "BadNestedType.astro",
            '---\nimport type { PreparedTrendPage } from "../../lib/compare.ts";\n---\n',
            "../../lib/compare.ts",
        ),
        (
            comp_dir / "BadDynamic.ts",
            'export async function load() { return import("../lib/income.ts"); }\n',
            "../lib/income.ts",
        ),
        (
            comp_dir / "BadInlineType.ts",
            'export type X = import("../lib/api/schema.d.ts").components;\n',
            "../lib/api/schema.d.ts",
        ),
        (
            comp_dir / "BadRoutes.astro",
            '---\nimport { yearRoute } from "../i18n/routes.ts";\n---\n',
            "../i18n/routes.ts",
        ),
    ]
    for path, content, expected in bad_cases:
        path.write_text(content, encoding="utf-8")
        try:
            violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
            assert any(path.name in v and expected in v for v in violations), (
                f"expected Component Imports violation for {path.name} ({expected}), got {violations}"
            )
            # Allowing by file with a non-empty reason suppresses only that file.
            rel = path.relative_to(tmp_path).as_posix()
            assert (
                mod.find_component_import_violations(
                    tmp_path, allowed_exceptions={rel: "temporary migration exception"}
                )
                == []
            )
            # An empty reason fails the gate.
            empty_reason_violations = mod.find_component_import_violations(
                tmp_path, allowed_exceptions={rel: "   "}
            )
            assert any("empty reason" in v for v in empty_reason_violations)
        finally:
            path.unlink()

    # Forbidden import inside statement.ts itself must also fail.
    (lib_dir / "statement.ts").write_text(
        'import type { Budget } from "./api/index.ts";\nexport type Bad = Budget;\n',
        encoding="utf-8",
    )
    stmt_violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("statement.ts" in v and "./api/index.ts" in v for v in stmt_violations)

    # Stale exception entry must fail so the list may only shrink.
    (lib_dir / "statement.ts").write_text("export type Clean = string;\n", encoding="utf-8")
    stale_violations = mod.find_component_import_violations(
        tmp_path,
        allowed_exceptions={"web/haushalt/src/components/Gone.svelte": "old reason"},
    )
    assert any("stale ALLOWED_COMPONENT_IMPORT_EXCEPTIONS" in v for v in stale_violations)


def test_component_imports_stage_refuses_non_neutral_web_shared_imports(tmp_path: Path) -> None:
    """Finding 2: components may import only neutral web-shared helpers, never frozen/portal-config/scripts."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/haushalt/src/components"
    comp_dir.mkdir(parents=True)

    # Neutral web-shared exports stay allowed in components.
    (comp_dir / "Good.astro").write_text(
        "---\n"
        'import BrandMark from "web-shared/components/BrandMark.astro";\n'
        'import { fill } from "web-shared/text";\n'
        'import { locales } from "web-shared/locales";\n'
        'import "web-shared/styles/theme.css";\n'
        "---\n",
        encoding="utf-8",
    )
    assert mod.find_component_import_violations(tmp_path, allowed_exceptions={}) == []

    # Non-neutral web-shared exports must be refused.
    for bad_spec in (
        "web-shared/frozen",
        "web-shared/portal-config",
        "web-shared/scripts/live-build",
    ):
        bad_file = comp_dir / "BadShared.svelte"
        bad_file.write_text(
            f'<script>import * as x from "{bad_spec}";</script>\n', encoding="utf-8"
        )
        try:
            violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
            assert any("BadShared.svelte" in v and bad_spec in v for v in violations), (
                f"expected Component Imports violation for {bad_spec}, got {violations}"
            )
        finally:
            bad_file.unlink()

    # Shared components under web/_shared/src/components/ must also refuse frozen/portal-config.
    shared_comp = tmp_path / "web/_shared/src/components/BadSharedComp.astro"
    shared_comp.parent.mkdir(parents=True, exist_ok=True)
    shared_comp.write_text(
        '---\nimport { assertArs } from "../lib/frozen.ts";\n---\n', encoding="utf-8"
    )
    violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("BadSharedComp.astro" in v for v in violations), violations


def test_component_imports_stage_guards_neutral_helpers_extra_suffixes_and_jsdoc(
    tmp_path: Path,
) -> None:
    """F4: neutral helpers, .tsx/.mts/.cts files, JSDoc imports and STAGE_INPUTS are covered."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/haushalt/src/components"
    comp_dir.mkdir(parents=True)
    lib_dir = tmp_path / "web/haushalt/src/lib"
    lib_dir.mkdir(parents=True)

    # Every allowed neutral helper must be tracked in STAGE_INPUTS["Component Imports"].
    stage_inputs = set(mod.STAGE_INPUTS["Component Imports"])
    for helper_path in mod._COMPONENT_NEUTRAL_HELPER_PATHS:
        assert helper_path in stage_inputs, f"missing helper {helper_path} in STAGE_INPUTS"

    # A dataset/API import inside an allowed neutral helper (e.g. colours.ts) must fail.
    (lib_dir / "colours.ts").write_text(
        'import type { Node } from "./api/index.ts";\n'
        'import type { LensIndex } from "./budget.ts";\n'
        "export type Leaky = Node | LensIndex;\n",
        encoding="utf-8",
    )
    helper_violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("colours.ts" in v and "./api/index.ts" in v for v in helper_violations), (
        helper_violations
    )
    assert any("colours.ts" in v and "./budget.ts" in v for v in helper_violations), (
        helper_violations
    )
    (lib_dir / "colours.ts").unlink()

    # .tsx, .mts, .cts component files and JSDoc import() / @import must all fail.
    extra_cases = [
        (
            comp_dir / "Bad.tsx",
            'import type { Budget } from "../lib/api/index.ts";\nexport const x: Budget = {};\n',
            "../lib/api/index.ts",
        ),
        (
            comp_dir / "Bad.mts",
            'import { resolveYearContext } from "../lib/budget.ts";\nexport const y = resolveYearContext;\n',
            "../lib/budget.ts",
        ),
        (
            comp_dir / "Bad.cts",
            'const b = require("../lib/income.ts");\nmodule.exports = b;\n',
            "../lib/income.ts",
        ),
        (
            comp_dir / "BadJsDoc.js",
            '/** @type {import("../lib/api/index.ts").Budget} */\nexport const v = null;\n',
            "../lib/api/index.ts",
        ),
        (
            comp_dir / "BadJsDocTag.js",
            '/** @import { Budget } from "../lib/api/index.ts" */\nexport const w = null;\n',
            "../lib/api/index.ts",
        ),
    ]
    for path, content, expected in extra_cases:
        path.write_text(content, encoding="utf-8")
        try:
            violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
            assert any(path.name in v and expected in v for v in violations), (
                f"expected violation for {path.name} ({expected}), got {violations}"
            )
        finally:
            path.unlink()


def test_component_imports_stage_handles_strings_with_comment_markers_and_jsx(
    tmp_path: Path,
) -> None:
    """F8: /* and */ inside string literals cannot mask imports, .jsx is scanned."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/haushalt/src/components"
    comp_dir.mkdir(parents=True)

    # String literals containing /* and */ must not fool comment stripping into
    # hiding a forbidden import between them.
    tricky = comp_dir / "StringMask.ts"
    tricky.write_text(
        'const open = "a/*.b";\n'
        'import { resolveYearContext } from "../lib/budget.ts";\n'
        'const close = "c*/d";\n'
        "export const x = [open, close, resolveYearContext];\n",
        encoding="utf-8",
    )
    violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("StringMask.ts" in v and "../lib/budget.ts" in v for v in violations), violations
    tricky.unlink()

    # .jsx components must be scanned too.
    jsx_file = comp_dir / "Bad.jsx"
    jsx_file.write_text(
        'import { resolveYearContext } from "../lib/budget.ts";\n'
        "export const C = () => resolveYearContext;\n",
        encoding="utf-8",
    )
    jsx_violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("Bad.jsx" in v and "../lib/budget.ts" in v for v in jsx_violations), jsx_violations
    jsx_file.unlink()


def test_component_imports_stage_does_not_mask_imports_after_regex_literal(
    tmp_path: Path,
) -> None:
    """L5: a regex literal containing /* must not hide forbidden imports after it."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/haushalt/src/components"
    comp_dir.mkdir(parents=True)

    regex_mask = comp_dir / "RegexMask.ts"
    regex_mask.write_text(
        "const r = /[/*]/;\n"
        'import { resolveYearContext } from "../lib/budget.ts";\n'
        "// */\n"
        "export const x = [r, resolveYearContext];\n",
        encoding="utf-8",
    )
    violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
    assert any("RegexMask.ts" in v and "../lib/budget.ts" in v for v in violations), violations
    regex_mask.unlink()


def test_component_imports_stage_refuses_wahlen_contract_type_imports(tmp_path: Path) -> None:
    """web/wahlen components, views and layouts must import view models, never src/lib/api/*."""
    mod = _load_project_checks()
    comp_dir = tmp_path / "web/wahlen/src/components/home"
    views_dir = tmp_path / "web/wahlen/src/views"
    layouts_dir = tmp_path / "web/wahlen/src/layouts"
    lib_dir = tmp_path / "web/wahlen/src/lib"
    api_dir = lib_dir / "api"
    for d in (comp_dir, views_dir, layouts_dir, api_dir):
        d.mkdir(parents=True)

    # Clean view-model imports pass across components, views, layouts and lib.
    (lib_dir / "home-view-models.ts").write_text(
        'import type { Catalogue } from "./api/client.ts";\n'
        "export interface HomePageModel { readonly title: string; }\n"
        "export function buildHome(c: Catalogue): HomePageModel { return { title: c.area.name }; }\n",
        encoding="utf-8",
    )
    (comp_dir / "CleanCard.astro").write_text(
        '---\nimport type { HomePageModel } from "../../lib/home-view-models.ts";\n---\n',
        encoding="utf-8",
    )
    (views_dir / "CleanView.astro").write_text(
        '---\nimport type { HomePageModel } from "../lib/home-view-models.ts";\n---\n',
        encoding="utf-8",
    )
    (layouts_dir / "Layout.astro").write_text(
        '---\nimport { homePath } from "../lib/pages.ts";\n---\n',
        encoding="utf-8",
    )
    assert mod.find_component_import_violations(tmp_path, allowed_exceptions={}) == []

    # Direct contract imports fail in components, views and layouts.
    bad_cases = [
        (
            comp_dir / "BadComp.svelte",
            '<script lang="ts">\nimport type { Seats } from "../../lib/api/client.ts";\n</script>\n',
            "../../lib/api/client.ts",
        ),
        (
            views_dir / "BadView.astro",
            '---\nimport type { Catalogue } from "../lib/api/client.ts";\n---\n',
            "../lib/api/client.ts",
        ),
        (
            views_dir / "BadSchema.astro",
            '---\nimport type { components } from "../lib/api/schema.d.ts";\n---\n',
            "../lib/api/schema.d.ts",
        ),
        (
            layouts_dir / "BadLayout.astro",
            '---\nimport type { Release } from "../lib/api/client";\n---\n',
            "../lib/api/client",
        ),
        (
            comp_dir / "BadDynamic.ts",
            'export async function load() { return import("../../lib/api/client.ts"); }\n',
            "../../lib/api/client.ts",
        ),
        (
            views_dir / "BadJsDoc.js",
            '/** @typedef {import("../lib/api/schema.d.ts").components} C */\nexport const x = 1;\n',
            "../lib/api/schema.d.ts",
        ),
    ]
    for bad_path, content, expected in bad_cases:
        bad_path.write_text(content, encoding="utf-8")
        try:
            violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
            assert any(bad_path.name in v and expected in v for v in violations), (
                f"expected wahlen Component Imports violation for {bad_path.name}, got {violations}"
            )
        finally:
            bad_path.unlink()

    # Re-exporting generated contract types from src/lib/* also fails (direct and two-step).
    reexport_cases = [
        (
            lib_dir / "bad-reexport.ts",
            'export type { ElectionDetail } from "./api/client.ts";\n',
        ),
        (
            lib_dir / "bad-two-step-reexport.ts",
            'import type { ElectionDetail } from "./api/client.ts";\n'
            "export type { ElectionDetail };\n",
        ),
        (
            lib_dir / "bad-two-step-alias.ts",
            'import type { ElectionDetail as Detail } from "./api/client.ts";\n'
            "export type { Detail };\n",
        ),
        (
            lib_dir / "bad-type-alias-reexport.ts",
            'import type { Catalogue } from "./api/client.ts";\n'
            "export type PortalCatalogue = Catalogue;\n",
        ),
    ]
    for reexport_file, content in reexport_cases:
        reexport_file.write_text(content, encoding="utf-8")
        try:
            violations = mod.find_component_import_violations(tmp_path, allowed_exceptions={})
            assert any(reexport_file.name in v for v in violations), (
                f"expected contract re-export violation for {reexport_file.name}, got {violations}"
            )
        finally:
            reexport_file.unlink()

    # STAGE_INPUTS tracks all wahlen consumer directories and lib.
    stage_inputs = set(mod.STAGE_INPUTS["Component Imports"])
    for expected_glob in (
        "web/wahlen/src/components/**",
        "web/wahlen/src/views/**",
        "web/wahlen/src/layouts/**",
        "web/wahlen/src/lib/**",
    ):
        assert expected_glob in stage_inputs


def test_holdings_overviews_stage_passes_on_repository() -> None:
    """bt-overviews 'It stays that way' gate stage is registered and passes on the repo."""
    mod = _load_project_checks()
    assert mod.find_holdings_overview_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Holdings Overviews" in stage_names
    assert "Holdings Overviews" in mod.STAGE_INPUTS
    assert mod.ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS == {}


@pytest.mark.parametrize(
    ("rel_path", "expected_rule", "snippet"),
    [
        (
            "packages/haushaltsrecht/src/haushaltsrecht/profiles.py",
            "unlabelled-actual-inference",
            "class Form:\n    unlabelled_actual_lag_years: int = 2\n",
        ),
        (
            "packages/budget_pdf/src/budget_pdf/holdings.py",
            "unlabelled-actual-inference",
            "def _default_unlabelled_basis(yr: int) -> str:\n    return 'actual'\n",
        ),
        (
            "packages/budget_pdf/src/budget_pdf/holdings.py",
            "unlabelled-actual-inference",
            "def _pick_col_basis(yr: int, document_year: int) -> str:\n"
            "    return 'actual' if yr <= document_year - 2 else 'plan'\n",
        ),
        (
            "packages/budget_pdf/src/budget_pdf/holdings.py",
            "unlabelled-actual-inference",
            "def _parse_nr14() -> object:\n"
            "    return HoldingsFact(basis='actual', basis_inferred=True)\n",
        ),
        (
            "packages/budget_pdf/src/budget_pdf/holdings.py",
            "silent-decimal-drop",
            "def _parse_nr14(tok: str) -> object:\n    return _parse_german_decimal(tok, frozenset())\n",
        ),
        (
            "packages/budget_pdf/tests/unit/test_holdings.py",
            "source-grep-test",
            'def test_bad() -> None:\n    src = (Path("holdings.py")).read_text("utf-8")\n    assert "x" in src\n',
        ),
        (
            "packages/beteiligungen/tests/unit/test_transfer.py",
            "hand-built-transfer-rows",
            "def test_t() -> None:\n    row = PublishedOrganisationRow(key='a')\n",
        ),
    ],
)
def test_holdings_overviews_stage_goes_red_on_removed_patterns(
    tmp_path: Path,
    rel_path: str,
    expected_rule: str,
    snippet: str,
) -> None:
    """Holdings Overviews stage turns red on every pattern bt-overviews removed."""
    mod = _load_project_checks()
    target = tmp_path / rel_path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(snippet, encoding="utf-8")

    violations = mod.find_holdings_overview_violations(tmp_path, allowed_exceptions={})
    assert any(rel_path in v and expected_rule in v for v in violations), (
        f"expected {expected_rule} violation for {rel_path}, got {violations}"
    )


def test_holdings_overviews_stage_flags_instance_names_and_stale_allowlist(tmp_path: Path) -> None:
    """Holdings Overviews rejects instance names in package code and stale allowlist entries."""
    mod = _load_project_checks()
    inst = tmp_path / "instances" / "muster"
    inst.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "991620000001"\nname = "Musterhausen"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "organisations.toml").write_text(
        '[[organisations]]\nkey = "sw"\nkind = "company"\nname = "Musterwerke GmbH"\n'
        'purpose_de = "x"\npurpose_en = "x"\naliases = ["Musterwerke"]\n',
        encoding="utf-8",
    )
    bad = tmp_path / "packages/budget_pdf/src/budget_pdf/holdings.py"
    bad.parent.mkdir(parents=True)
    bad.write_text('NAME = "Musterwerke"\n', encoding="utf-8")

    violations = mod.find_holdings_overview_violations(tmp_path, allowed_exceptions={})
    assert any("holdings.py" in v and "instance-name" in v for v in violations), violations

    # Shrink-only allowlist: stale entry turns gate red
    stale = mod.find_holdings_overview_violations(
        tmp_path,
        allowed_exceptions={
            ("packages/budget_pdf/src/budget_pdf/gone.py", "silent-decimal-drop"): "stale"
        },
    )
    assert any("stale ALLOWED_HOLDINGS_OVERVIEW_EXCEPTIONS" in v and "gone.py" in v for v in stale)


def _seed_direction_package(root: Path, pkg: str, module_names: list[str]) -> Path:
    pkg_dir = root / "packages" / pkg / "src" / pkg
    pkg_dir.mkdir(parents=True, exist_ok=True)
    for mod_name in module_names:
        target = pkg_dir / (mod_name.replace(".", "/") + ".py")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text('"""Stub module."""\n', encoding="utf-8")
    # Seed valid allowed workspace imports into a quiet rules module so strict
    # stale-allowlist checks pass on synthetic stubs without touching probe files.
    if pkg == "wahlen" and "votes_checks" in module_names:
        (pkg_dir / "votes_checks.py").write_text(
            "from election_files import ElectionKind\n"
            "from election_files.reading import ELECTION_KINDS\n"
            "from malenter.errors import LoadError\n"
            "from malenter.freeze import area_dict\n"
            "from malenter.instance import AreaConfig\n",
            encoding="utf-8",
        )
    elif pkg == "termine" and "unfold" in module_names:
        (pkg_dir / "unfold.py").write_text(
            "from event_feeds import EventRecord\n"
            "from malenter.areas import AreaError\n"
            "from malenter.config import ConfigError\n"
            "from malenter.freeze import ReleaseRow\n"
            "from malenter.instance import InstanceConfig\n"
            "from malenter.register import SPDX_LICENCE_PATTERN\n",
            encoding="utf-8",
        )
    return pkg_dir


def test_wahlen_internal_directions_pass_on_repository_and_refuse_wrong_way_imports(
    tmp_path: Path,
) -> None:
    """Internal Directions holds every wahlen layer and external closure, with zero exceptions."""
    mod = _load_project_checks()
    assert mod.find_internal_direction_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Internal Directions" in stage_names
    assert "Internal Directions" in mod.STAGE_INPUTS
    assert mod.WAHLEN_DIRECTION_EXCEPTIONS == {}

    spec = mod.INTERNAL_DIRECTION_SPECS[0]
    assert spec.package == "wahlen"
    pkg_dir = _seed_direction_package(tmp_path, "wahlen", list(spec.module_groups))
    assert mod.find_internal_direction_violations(tmp_path, specs=(spec,)) == []

    # Neutral election_files types in rules stay green.
    answers = pkg_dir / "answers.py"
    answers.write_text(
        "from election_files import ContestKind, ElectionKind\n"
        "from election_files.reading import CONTEST_KINDS\n",
        encoding="utf-8",
    )
    assert mod.find_internal_direction_violations(tmp_path, specs=(spec,)) == []

    # Every wrong-way or closed import style in rules turns the gate red.
    bad_rules_snippets = [
        ("import psycopg\n", "psycopg"),
        ("from wahlen import load\n", "wahlen.'load'"),
        ("from . import load\n", "wahlen.'load'"),
        ("from .db_read import read_checks_from_db\n", "wahlen.'db_read'"),
        (
            "import importlib\ndef f():\n    return importlib.import_module('wahlen.load')\n",
            "wahlen.'load'",
        ),
        (
            "import importlib as il\nil.import_module('.load', 'wahlen')\n",
            "wahlen.'load'",
        ),
        (
            "from typing import TYPE_CHECKING\nif TYPE_CHECKING:\n    from wahlen.freeze import freeze_instance\n",
            "wahlen.'freeze'",
        ),
        ("def f():\n    import malenter.db\n", "malenter.db"),
        ("from malenter import sandbox\n", "malenter.sandbox"),
        ("from malenter.intake import preflight_file\n", "malenter.intake"),
        ("from malenter.load import LoadError\n", "malenter.load"),
        ("from election_files import read_election_file\n", "election_files"),
        ("import election_files.federal\n", "election_files"),
    ]
    for snippet, expected in bad_rules_snippets:
        answers.write_text(snippet, encoding="utf-8")
        violations = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
        assert any("answers.py" in v and expected in v for v in violations), (
            f"expected {expected!r} violation for {snippet!r}, got {violations}"
        )
    answers.write_text('"""Stub."""\n', encoding="utf-8")

    # psycopg is closed to declarations and sources; database may not import commands.
    (pkg_dir / "instance.py").write_text("import psycopg\n", encoding="utf-8")
    v_decl = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("instance.py" in v and "psycopg" in v for v in v_decl), v_decl
    (pkg_dir / "instance.py").write_text('"""Stub."""\n', encoding="utf-8")

    (pkg_dir / "reader.py").write_text("import psycopg\n", encoding="utf-8")
    v_src = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("reader.py" in v and "psycopg" in v for v in v_src), v_src
    (pkg_dir / "reader.py").write_text('"""Stub."""\n', encoding="utf-8")

    # The module that opens the connection is as closed to them as the driver.
    for name in ("instance.py", "reader.py"):
        (pkg_dir / name).write_text("from malenter.db import connect\n", encoding="utf-8")
        v_conn = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
        assert any(name in v and "malenter.db" in v for v in v_conn), v_conn
        (pkg_dir / name).write_text('"""Stub."""\n', encoding="utf-8")

    (pkg_dir / "db_read.py").write_text(
        "from wahlen.freeze import freeze_instance\n", encoding="utf-8"
    )
    v_db = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("db_read.py" in v and "freeze" in v for v in v_db), v_db
    (pkg_dir / "db_read.py").write_text('"""Stub."""\n', encoding="utf-8")

    # Undeclared module fails.
    stray = pkg_dir / "undeclared_module.py"
    stray.write_text('"""Stray."""\n', encoding="utf-8")
    v_stray = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("undeclared_module" in v and "not assigned" in v for v in v_stray), v_stray
    stray.unlink()

    # Stale table entry (missing module file) fails.
    (pkg_dir / "seats.py").unlink()
    v_stale_mod = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("stale direction group entry" in v and "seats" in v for v in v_stale_mod), (
        v_stale_mod
    )
    (pkg_dir / "seats.py").write_text('"""Stub."""\n', encoding="utf-8")

    # Stale exception fails.
    stale_spec = mod.PackageDirectionSpec(
        package=spec.package,
        module_groups=spec.module_groups,
        allowed_group_imports=spec.allowed_group_imports,
        closed_external_modules=spec.closed_external_modules,
        closed_reader_packages=spec.closed_reader_packages,
        allowed_exceptions={("packages/wahlen/src/wahlen/answers.py", "psycopg"): "stale"},
    )
    v_stale_exc = mod.find_internal_direction_violations(tmp_path, specs=(stale_spec,))
    assert any("stale direction exception" in v and "answers.py" in v for v in v_stale_exc), (
        v_stale_exc
    )


def test_termine_internal_directions_pass_on_repository_and_refuse_wrong_way_imports(
    tmp_path: Path,
) -> None:
    """Internal Directions isolates termine pure rules, keeps fetch apart from publish, and allows answers DB access."""
    mod = _load_project_checks()
    assert mod.TERMINE_DIRECTION_EXCEPTIONS == {}
    spec = mod.INTERNAL_DIRECTION_SPECS[1]
    assert spec.package == "termine"

    pkg_dir = _seed_direction_package(tmp_path, "termine", list(spec.module_groups))
    assert mod.find_internal_direction_violations(tmp_path, specs=(spec,)) == []

    # answers.py may use psycopg (reads published).
    (pkg_dir / "answers.py").write_text("import psycopg\n", encoding="utf-8")
    assert mod.find_internal_direction_violations(tmp_path, specs=(spec,)) == []

    # Pure modules know neither psycopg nor network nor sandbox.
    for mod_file, snippet, expected in (
        ("ics.py", "import psycopg\n", "psycopg"),
        ("normalize.py", "import httpx\n", "httpx"),
        ("rules.py", "from malenter.sandbox import run_reader_in_sandbox\n", "malenter.sandbox"),
        ("rss.py", "import socket\n", "socket"),
        ("checks.py", "from . import fetch\n", "termine.'fetch'"),
    ):
        target = pkg_dir / mod_file
        target.write_text(snippet, encoding="utf-8")
        violations = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
        assert any(mod_file in v and expected in v for v in violations), (
            f"expected {expected!r} violation in {mod_file}, got {violations}"
        )
        target.write_text('"""Stub."""\n', encoding="utf-8")

    # What fetches does not import what publishes (and vice versa).
    (pkg_dir / "fetch.py").write_text(
        "from termine.publish import publish_calendar\n", encoding="utf-8"
    )
    v_fp = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("fetch.py" in v and "publish" in v for v in v_fp), v_fp
    (pkg_dir / "fetch.py").write_text('"""Stub."""\n', encoding="utf-8")

    (pkg_dir / "publish.py").write_text("import termine.fetch\n", encoding="utf-8")
    v_pf = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("publish.py" in v and "fetch" in v for v in v_pf), v_pf
    (pkg_dir / "publish.py").write_text('"""Stub."""\n', encoding="utf-8")

    # Undeclared module fails.
    (pkg_dir / "extra.py").write_text('"""Extra."""\n', encoding="utf-8")
    v_extra = mod.find_internal_direction_violations(tmp_path, specs=(spec,))
    assert any("extra" in v and "not assigned" in v for v in v_extra), v_extra


def test_area_names_guard_passes_on_repository_and_refuses_municipality_place_county_state(
    tmp_path: Path,
) -> None:
    """Area Names reads names dynamically from instances/ and reference_areas.toml and guards code, comments and catalogue."""
    mod = _load_project_checks()
    assert mod.find_area_name_violations(REPO_ROOT) == []
    stage_names = [name for name, _fn in mod.STAGES]
    assert "Area Names" in stage_names
    assert "Area Names" in mod.STAGE_INPUTS

    # Synthetic instance + state registry with invented names (nothing hardcoded in the gate).
    inst = tmp_path / "instances/wiesenbach"
    (inst / "sources").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n'
        '[[area.localities]]\nslug = "erlenhain"\nname = "Erlenhain"\n',
        encoding="utf-8",
    )
    (inst / "sources/county.toml").write_text(
        'publisher = "Kreis Nordmark"\n',
        encoding="utf-8",
    )
    ref_areas = tmp_path / "packages/wahlen/src/wahlen/data/reference_areas.toml"
    ref_areas.parent.mkdir(parents=True)
    ref_areas.write_text(
        '[[states]]\nprefix = "99"\nkey = "990000000000"\n'
        'name = { de = "Musterland", en = "Sample State" }\n'
        '[[states]]\nprefix = "98"\nkey = "980000000000"\n'
        'name = { de = "Berlin", en = "Berlin" }\n',
        encoding="utf-8",
    )

    # Whole-word check allows project-name-like words containing the municipality name and IANA Europe/Berlin.
    ok_file = tmp_path / "packages/termine/src/termine/ok.py"
    ok_file.parent.mkdir(parents=True)
    ok_file.write_text(
        'PROJECT = "Wiesenbacher"\nZONE = "Europe/Berlin"\n',
        encoding="utf-8",
    )
    # Migrations under packages/malenter/src/malenter/migrations/ are excluded.
    mig_file = tmp_path / "packages/malenter/src/malenter/migrations/0001_init.py"
    mig_file.parent.mkdir(parents=True)
    mig_file.write_text('COMMENT = "Wiesenbach in Musterland"\n', encoding="utf-8")
    # State-subject data files allow state names (but still forbid instance names).
    state_cat = (
        tmp_path / "packages/wahlen/src/wahlen/data/catalogue/states/99/elections_state.toml"
    )
    state_cat.parent.mkdir(parents=True)
    state_cat.write_text('title = "Landtagswahl Musterland"\n', encoding="utf-8")

    synth_state_subject_paths = {
        "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry",
        "packages/wahlen/src/wahlen/data/catalogue/states/": "state catalogue",
    }
    assert (
        mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths=synth_state_subject_paths,
        )
        == []
    )

    # Strings, identifiers and comments across general code all fail.
    bad_cases = [
        ("packages/wahlen/src/wahlen/bad_str.py", 'X = "Wiesenbach"\n', "Wiesenbach"),
        ("packages/wahlen/src/wahlen/bad_ident.py", "wiesenbach_key = 1\n", "wiesenbach"),
        (
            "packages/election_files/src/election_files/bad_cmt.py",
            "# see Wiesenbach\n",
            "Wiesenbach",
        ),
        ("web/wahlen/src/copy/de.ts", 'export const x = "Erlenhain";\n', "Erlenhain"),
        ("packages/termine/src/termine/bad_county.py", 'COUNTY = "Nordmark"\n', "Nordmark"),
        ("packages/malenter/src/malenter/bad_state.py", 'STATE = "Musterland"\n', "Musterland"),
        ("web/termine/src/lib/bad_state.ts", 'export const s = "Berlin";\n', "Berlin"),
        (
            "packages/wahlen/src/wahlen/data/catalogue/states/99/elections_state.toml",
            'title = "Wahl in Wiesenbach (Kreis Nordmark)"\n',
            "Wiesenbach",
        ),
        (
            "packages/wahlen/src/wahlen/data/catalogue/country/elections_federal.toml",
            'title = "Bundestagswahl Musterland"\n',
            "Musterland",
        ),
    ]
    for rel_path, content, expected in bad_cases:
        target = tmp_path / rel_path
        prev = target.read_text(encoding="utf-8") if target.exists() else None
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        violations = mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths=synth_state_subject_paths,
        )
        assert any(rel_path in v and expected in v for v in violations), (
            f"expected {expected!r} violation in {rel_path}, got {violations}"
        )
        if prev is None:
            target.unlink()
        else:
            target.write_text(prev, encoding="utf-8")

    # Stale exception turns the gate red.
    stale_v = mod.find_area_name_violations(
        tmp_path,
        allowed_exceptions={("packages/wahlen/src/wahlen/gone.py", "state"): "stale"},
        state_subject_paths=synth_state_subject_paths,
    )
    assert any("stale ALLOWED_AREA_NAME_EXCEPTIONS" in v and "gone.py" in v for v in stale_v)


def test_workflows_refuse_instance_names_and_resolve_instance_follows_one_rule(
    tmp_path: Path,
) -> None:
    """Workflows/scripts refuse hardcoded instance names and resolve-instance.sh shares one rule with Python."""
    import subprocess

    from malenter.instance import InstanceConfigError, resolve_instance_dir
    from malenter.pipeline import discover_archive_instance

    mod = _load_project_checks()
    inst_dir = tmp_path / "instances/wiesenbach"
    inst_dir.mkdir(parents=True)
    (inst_dir / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n'
        '[archives]\ndatasets = "~/datasets"\n',
        encoding="utf-8",
    )

    # Planting instances/<name> in a workflow, local.just or script turns the gate red.
    for rel_path, content in (
        (
            ".github/workflows/live.yml",
            "run: bash scripts/check-live.sh --instance instances/wiesenbach/instance.toml\n",
        ),
        ("local.just", "run --instance instances/wiesenbach\n"),
        ("scripts/calendar-container.sh", "echo instances/wiesenbach\n"),
    ):
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        violations = mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths={},
            allowed_wire_tokens={},
        )
        assert any(rel_path in v and "wiesenbach" in v for v in violations), (
            f"expected instance-name violation in {rel_path}, got {violations}"
        )
        target.unlink()

    resolver = REPO_ROOT / "scripts/resolve-instance.sh"

    def _run_sh(env_val: str | None, *extra: str) -> subprocess.CompletedProcess[str]:
        env = {"PATH": "/usr/bin:/bin"}
        if env_val is not None:
            env["INSTANCE"] = env_val
        return subprocess.run(
            ["bash", str(resolver), "--root", str(tmp_path), *extra],
            env=env,
            capture_output=True,
            text=True,
            check=False,
        )

    # 1. Single instance with INSTANCE unset or empty -> resolves cleanly in both bash and Python.
    for env_val in (None, ""):
        res = _run_sh(env_val)
        assert res.returncode == 0, res.stderr
        assert res.stdout.strip() == "instances/wiesenbach"
        res_file = _run_sh(env_val, "--file")
        assert res_file.returncode == 0, res_file.stderr
        assert res_file.stdout.strip() == "instances/wiesenbach/instance.toml"
        assert resolve_instance_dir(tmp_path / "instances", instance_env=env_val) == inst_dir
        assert discover_archive_instance(tmp_path / "instances", instance_env=env_val) == inst_dir

    # 2. Second instance -> unset stops and names INSTANCE; explicit INSTANCE selects cleanly.
    second = tmp_path / "instances/norddorf"
    second.mkdir()
    (second / "instance.toml").write_text(
        '[area]\nars = "990770042099"\nname = "Norddorf"\nlevel = "municipality"\n'
        '[archives]\ndatasets = "~/datasets"\n',
        encoding="utf-8",
    )
    res_multi = _run_sh(None)
    assert res_multi.returncode != 0
    assert "INSTANCE" in res_multi.stderr
    with pytest.raises(InstanceConfigError, match="INSTANCE"):
        resolve_instance_dir(tmp_path / "instances")

    for explicit in ("norddorf", "instances/norddorf"):
        res_pick = _run_sh(explicit)
        assert res_pick.returncode == 0, res_pick.stderr
        assert res_pick.stdout.strip() == "instances/norddorf"
        assert resolve_instance_dir(tmp_path / "instances", instance_env=explicit) == second
        assert discover_archive_instance(tmp_path / "instances", instance_env=explicit) == second

    # 3. Traversal, absolute paths, nested paths, missing folders and symlink escapes are refused.
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "instance.toml").write_text("[area]\n", encoding="utf-8")
    (tmp_path / "instances/escape").symlink_to(outside)
    (tmp_path / "instances/empty_dir").mkdir()

    for bad in (
        "../outside",
        "/etc",
        "instances/../outside",
        "wiesenbach/sub",
        "missing",
        "empty_dir",
        "escape",
        "wiesenbach\nevil",
    ):
        res_bad = _run_sh(bad)
        assert res_bad.returncode != 0, f"resolve-instance.sh must refuse INSTANCE={bad!r}"
        with pytest.raises(InstanceConfigError):
            resolve_instance_dir(tmp_path / "instances", instance_env=bad)

    # 4. Zero instances -> stops and names INSTANCE.
    empty_root = tmp_path / "no_instances"
    (empty_root / "instances").mkdir(parents=True)
    res_none = subprocess.run(
        ["bash", str(resolver), "--root", str(empty_root)],
        env={"PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=False,
    )
    assert res_none.returncode != 0
    assert "INSTANCE" in res_none.stderr
    with pytest.raises(InstanceConfigError, match="INSTANCE"):
        resolve_instance_dir(empty_root / "instances")

    # 5. All five checked-in workflows pass vars.INSTANCE through env:, never inside run:.
    for wf_name in ("haushalt.yml", "live.yml", "termine.yml", "termine-sources.yml", "wahlen.yml"):
        wf_text = (REPO_ROOT / ".github/workflows" / wf_name).read_text(encoding="utf-8")
        assert "INSTANCE: ${{ vars.INSTANCE }}" in wf_text, f"{wf_name} missing env INSTANCE"
        assert "scripts/resolve-instance.sh" in wf_text, f"{wf_name} missing resolve-instance.sh"
        assert "instances/malente" not in wf_text, f"{wf_name} must not name an instance"
        for line in wf_text.splitlines():
            if "${{ vars.INSTANCE }}" in line:
                assert line.strip().startswith("INSTANCE:"), (
                    f"{wf_name} interpolates vars.INSTANCE outside env: {line!r}"
                )


def test_area_names_refuses_hyphenated_state_identifiers_and_json_counties(
    tmp_path: Path,
) -> None:
    """Hyphenated/multi-word state names as underscore identifiers and JSON counties are refused."""
    mod = _load_project_checks()
    inst = tmp_path / "instances/wiesenbach"
    (inst / "elections/transcriptions").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    (inst / "elections/transcriptions/state-1954.json").write_text(
        '{"publisher": "Kreis Nordstadt"}\n',
        encoding="utf-8",
    )
    ref_areas = tmp_path / "packages/wahlen/src/wahlen/data/reference_areas.toml"
    ref_areas.parent.mkdir(parents=True)
    ref_areas.write_text(
        '[[states]]\nprefix = "99"\nkey = "990000000000"\n'
        'name = { de = "Muster-Land", en = "Sample-State" }\n'
        '[[states]]\nprefix = "98"\nkey = "980000000000"\n'
        'name = { de = "Bär-Land", en = "North West" }\n',
        encoding="utf-8",
    )

    target = tmp_path / "packages/wahlen/src/wahlen/probe.py"
    target.parent.mkdir(parents=True, exist_ok=True)
    for snippet, expected in (
        ("muster_land = 1\n", "muster_land"),
        ('MUSTER_LAND = "x"\n', "MUSTER_LAND"),
        ("sample_state = 1\n", "sample_state"),
        ("north_west = 1\n", "north_west"),
        ("baer_land = 1\n", "baer_land"),
        ("BÄR_LAND = 1\n", "BÄR_LAND"),
        ('COUNTY = "Nordstadt"\n', "Nordstadt"),
    ):
        target.write_text(snippet, encoding="utf-8")
        violations = mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths={
                "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry"
            },
        )
        assert any("probe.py" in v and expected in v for v in violations), (
            f"expected {expected!r} violation for {snippet!r}, got {violations}"
        )

    # Historical counties declared in real instance transcription JSONs are collected dynamically.
    repo_inst_names, _ = mod._collect_area_names(REPO_ROOT)
    assert any(name.casefold() == "eutin" for name in repo_inst_names), repo_inst_names


def test_area_names_keep_a_hyphenated_place_whole(tmp_path: Path) -> None:
    """A part of a hyphenated place is an ordinary word and bans nothing by itself."""
    mod = _load_project_checks()
    inst = tmp_path / "instances/wiesenbach"
    (inst / "elections").mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n'
        '[[area.localities]]\nslug = "hafen-nord"\nname = "Hafen-Nord"\n',
        encoding="utf-8",
    )
    (inst / "elections/places.toml").write_text(
        '[[place]]\nslug = "markt-mitte-erlenhain"\nname = "Markt-Mitte und Erlenhain"\n',
        encoding="utf-8",
    )
    probe = tmp_path / "packages/wahlen/src/wahlen/probe.py"
    probe.parent.mkdir(parents=True)

    def violations(text: str) -> list[str]:
        probe.write_text(text, encoding="utf-8")
        found = mod.find_area_name_violations(
            tmp_path, allowed_exceptions={}, state_subject_paths={}, allowed_wire_tokens={}
        )
        return [v for v in found if "probe.py" in v]

    assert violations('OFFICE = "Statistik Nord, Hafen und Markt in der Mitte"\n') == []
    for name in ("Hafen-Nord", "hafen_nord", "HafenNord", "Markt-Mitte", "Erlenhain"):
        assert violations(f"# {name}\n"), name


def test_area_names_never_read_a_local_env_file(tmp_path: Path) -> None:
    """A machine's `.env` holds passwords and may name its instance; its example is guarded."""
    mod = _load_project_checks()
    inst = tmp_path / "instances/wiesenbach"
    inst.mkdir(parents=True)
    (inst / "instance.toml").write_text('[area]\nname = "Wiesenbach"\n', encoding="utf-8")
    deploy = tmp_path / "deploy/calendar"
    deploy.mkdir(parents=True)
    for name in (".env", ".env.example"):
        (deploy / name).write_text("TERMINE_INSTANCE=instances/wiesenbach\n", encoding="utf-8")
    found = mod.find_area_name_violations(
        tmp_path, allowed_exceptions={}, state_subject_paths={}, allowed_wire_tokens={}
    )
    assert any("deploy/calendar/.env.example" in v for v in found), found
    assert not any("deploy/calendar/.env:" in v for v in found), found


def test_area_names_stale_state_subject_paths_wire_tokens_and_scoped_state_keys(
    tmp_path: Path,
) -> None:
    """Stale STATE_SUBJECT_DATA_PATHS and wire tokens fail, and state_keys exception is line-scoped."""
    mod = _load_project_checks()
    inst = tmp_path / "instances/wiesenbach"
    inst.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    ref_areas = tmp_path / "packages/wahlen/src/wahlen/data/reference_areas.toml"
    ref_areas.parent.mkdir(parents=True)
    ref_areas.write_text(
        '[[states]]\nprefix = "99"\nkey = "990000000000"\n'
        'name = { de = "Musterland", en = "Sample State" }\n'
        '[[states]]\nprefix = "98"\nkey = "980000000000"\n'
        'name = { de = "Berlin", en = "Berlin" }\n',
        encoding="utf-8",
    )
    no_state = tmp_path / "packages/wahlen/src/wahlen/data/no_state.toml"
    no_state.write_text('title = "Neutral"\n', encoding="utf-8")

    # Missing file, existing file with no state hit, and unmatched dir prefix must all fail as stale.
    stale_v = mod.find_area_name_violations(
        tmp_path,
        allowed_exceptions={},
        state_subject_paths={
            "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry",
            "packages/wahlen/src/wahlen/data/gone.toml": "stale missing",
            "packages/wahlen/src/wahlen/data/no_state.toml": "stale no hit",
            "packages/wahlen/src/wahlen/data/empty_states/": "stale dir",
        },
    )
    for expected_path in ("gone.toml", "no_state.toml", "empty_states/"):
        assert any("stale STATE_SUBJECT_DATA_PATHS" in v and expected_path in v for v in stale_v), (
            f"expected stale STATE_SUBJECT_DATA_PATHS for {expected_path!r}, got {stale_v}"
        )

    # Wire tokens live in a declared table with reasons and fail when stale.
    assert "Europe/Berlin" in mod.ALLOWED_AREA_NAME_WIRE_TOKENS
    assert mod.ALLOWED_AREA_NAME_WIRE_TOKENS["Europe/Berlin"].strip()
    stale_tok_v = mod.find_area_name_violations(
        tmp_path,
        allowed_exceptions={},
        state_subject_paths={
            "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry"
        },
        allowed_wire_tokens={"Europe/NoSuchPlace": "stale"},
    )
    assert any(
        "stale ALLOWED_AREA_NAME_WIRE_TOKENS" in v and "Europe/NoSuchPlace" in v
        for v in stale_tok_v
    ), stale_tok_v

    # state_keys.py exception is scoped to _FIXED_STATE_PREFIXES wire lines, not the whole file.
    state_keys_rel = "packages/election_files/src/election_files/state_keys.py"
    assert (state_keys_rel, "state") not in mod.ALLOWED_AREA_NAME_EXCEPTIONS
    assert (state_keys_rel, "state-wire-table") in mod.ALLOWED_AREA_NAME_EXCEPTIONS
    sk = tmp_path / state_keys_rel
    sk.parent.mkdir(parents=True)
    sk.write_text(
        "_FIXED_STATE_PREFIXES: tuple[tuple[str, str], ...] = (\n"
        '    ("musterland", "990"),\n'
        ")\n"
        'OUTSIDE = "Musterland"\n',
        encoding="utf-8",
    )
    sk_v = mod.find_area_name_violations(
        tmp_path,
        allowed_exceptions={(state_keys_rel, "state-wire-table"): "wire table"},
        state_subject_paths={
            "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry"
        },
    )
    assert any(state_keys_rel in v and ":4:" in v and "Musterland" in v for v in sk_v), sk_v
    assert not any(":2:" in v for v in sk_v), sk_v


def test_area_names_stage_inputs_cover_all_scanned_files_and_structural_catalogue_text(
    tmp_path: Path,
) -> None:
    """Every file scanned by Area Names matches STAGE_INPUTS, and wrapped TOML strings are caught."""
    import importlib.util

    mod = _load_project_checks()
    stamps_spec = importlib.util.spec_from_file_location("stamps", REPO_ROOT / "scripts/stamps.py")
    assert stamps_spec is not None and stamps_spec.loader is not None
    stamps_mod = importlib.util.module_from_spec(stamps_spec)
    stamps_spec.loader.exec_module(stamps_mod)

    tree = stamps_mod.Tree()
    matched = set(tree.match(mod.STAGE_INPUTS["Area Names"]))
    scanned = {p.relative_to(REPO_ROOT).as_posix() for p in mod._iter_area_name_files(REPO_ROOT)}
    missing = sorted(scanned - matched)
    assert not missing, f"Area Names scans files missing from STAGE_INPUTS: {missing}"

    # Multi-line line-ending backslash and Unicode-escaped TOML strings evade raw line scan
    # and must still be refused by the structural published-catalogue check.
    inst = tmp_path / "instances/wiesenbach"
    inst.mkdir(parents=True)
    (inst / "instance.toml").write_text(
        '[area]\nars = "990770042042"\nname = "Wiesenbach"\nlevel = "municipality"\n',
        encoding="utf-8",
    )
    cat = tmp_path / "packages/wahlen/src/wahlen/data/catalogue/country/elections_federal.toml"
    cat.parent.mkdir(parents=True)
    for snippet in (
        'title = """Wahl in Wiesen\\\nbach"""\n',
        'title = "Wahl in Wiesen\\u0062ach"\n',
    ):
        cat.write_text(snippet, encoding="utf-8")
        v = mod.find_area_name_violations(tmp_path, allowed_exceptions={}, state_subject_paths={})
        assert any("published catalogue text" in item and "Wiesenbach" in item for item in v), (
            f"expected structural catalogue violation for {snippet!r}, got {v}"
        )


def test_internal_directions_refuse_every_forbidden_border_and_closed_module(
    tmp_path: Path,
) -> None:
    """Every forbidden group edge and closed external module in wahlen and termine turns red."""
    mod = _load_project_checks()

    expected_wahlen_allowed = {
        "rules": frozenset({"rules"}),
        "declarations": frozenset({"rules", "declarations"}),
        "sources": frozenset({"rules", "declarations", "sources"}),
        "database": frozenset({"rules", "declarations", "sources", "database"}),
        "commands": frozenset({"rules", "declarations", "sources", "database", "commands"}),
    }
    expected_wahlen_closed = {
        "rules": ("psycopg", "malenter.db", "malenter.load", "malenter.sandbox", "malenter.intake"),
        "declarations": ("psycopg",),
        "sources": ("psycopg",),
        "database": (),
        "commands": (),
    }
    expected_termine_allowed = {
        "rules": frozenset({"rules"}),
        "fetch": frozenset({"rules", "fetch"}),
        "database": frozenset({"rules", "database"}),
        "publish": frozenset({"rules", "database", "publish"}),
        "commands": frozenset({"rules", "fetch", "database", "publish", "commands"}),
    }
    expected_termine_closed = {
        "rules": (
            "psycopg",
            "httpx",
            "urllib.request",
            "http.client",
            "ftplib",
            "socket",
            "ssl",
            "subprocess",
            "malenter.db",
            "malenter.load",
            "malenter.sandbox",
            "malenter.intake",
        ),
        "fetch": ("psycopg", "ftplib", "malenter.db"),
        "database": (
            "httpx",
            "urllib.request",
            "http.client",
            "ftplib",
            "socket",
            "ssl",
            "subprocess",
            "malenter.sandbox",
            "malenter.intake",
        ),
        "publish": ("malenter.sandbox", "malenter.intake", "subprocess"),
        "commands": (),
    }

    for spec, allowed_map, closed_map in (
        (mod.INTERNAL_DIRECTION_SPECS[0], expected_wahlen_allowed, expected_wahlen_closed),
        (mod.INTERNAL_DIRECTION_SPECS[1], expected_termine_allowed, expected_termine_closed),
    ):
        root = tmp_path / spec.package
        pkg_dir = _seed_direction_package(root, spec.package, list(spec.module_groups))
        rep_by_group: dict[str, str] = {}
        for mod_name, grp in sorted(spec.module_groups.items()):
            if mod_name not in {"__init__", "__main__"} and grp not in rep_by_group:
                rep_by_group[grp] = mod_name

        # Every forbidden group -> group edge must fail.
        for src_grp, src_mod in rep_by_group.items():
            src_file = pkg_dir / (src_mod.replace(".", "/") + ".py")
            for dst_grp, dst_mod in rep_by_group.items():
                if dst_grp in allowed_map[src_grp]:
                    continue
                src_file.write_text(f"import {spec.package}.{dst_mod}\n", encoding="utf-8")
                v = mod.find_internal_direction_violations(root, specs=(spec,))
                assert any(f"{src_mod}.py" in item and dst_mod in item for item in v), (
                    f"{spec.package}: expected {src_grp}->{dst_grp} ({src_mod}->{dst_mod}) refusal, got {v}"
                )
            src_file.write_text('"""Stub."""\n', encoding="utf-8")

        # Every closed external module for each group must fail.
        for src_grp, closed_mods in closed_map.items():
            src_mod = rep_by_group[src_grp]
            src_file = pkg_dir / (src_mod.replace(".", "/") + ".py")
            for closed_mod in closed_mods:
                snippets = [f"import {closed_mod}\n"]
                if "." in closed_mod:
                    parent, leaf = closed_mod.rsplit(".", 1)
                    snippets.append(f"from {parent} import {leaf}\n")
                for snippet in snippets:
                    src_file.write_text(snippet, encoding="utf-8")
                    v = mod.find_internal_direction_violations(root, specs=(spec,))
                    assert any(f"{src_mod}.py" in item and closed_mod in item for item in v), (
                        f"{spec.package}: expected {src_grp} refusal for {snippet!r}, got {v}"
                    )
            src_file.write_text('"""Stub."""\n', encoding="utf-8")

    # urllib.parse stays open to termine rules and database even though urllib.request is closed.
    t_root = tmp_path / "termine"
    t_dir = t_root / "packages/termine/src/termine"
    for allowed_mod in ("ics.py", "load.py"):
        (t_dir / allowed_mod).write_text("from urllib.parse import urljoin\n", encoding="utf-8")
    assert (
        mod.find_internal_direction_violations(t_root, specs=(mod.INTERNAL_DIRECTION_SPECS[1],))
        == []
    )


def test_calendar_container_setup_and_round_export_same_resolved_instance(
    tmp_path: Path,
) -> None:
    """calendar-container.sh resolves INSTANCE once and exports TERMINE_INSTANCE for setup and round."""
    import shutil
    import subprocess

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy2(REPO_ROOT / "scripts/calendar-container.sh", scripts_dir / "calendar-container.sh")
    shutil.copy2(REPO_ROOT / "scripts/resolve-instance.sh", scripts_dir / "resolve-instance.sh")
    (tmp_path / "deploy/calendar").mkdir(parents=True)
    (tmp_path / "deploy/calendar/.env").write_text(
        "MALENTER_DATABASE_URL=postgres://stub\n", encoding="utf-8"
    )
    for name in ("one", "two"):
        d = tmp_path / "instances" / name
        d.mkdir(parents=True)
        (d / "instance.toml").write_text(
            f'[area]\nars = "990770042001"\nname = "{name.title()}"\nlevel = "municipality"\n',
            encoding="utf-8",
        )

    log_file = tmp_path / "podman.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    stub_podman = fake_bin / "podman"
    stub_podman.write_text(
        f'#!/usr/bin/env bash\nprintf "TERMINE_INSTANCE=%s | %s\\n" "${{TERMINE_INSTANCE:-<unset>}}" "$*" >> "{log_file}"\n',
        encoding="utf-8",
    )
    stub_podman.chmod(0o755)

    env = {"PATH": f"{fake_bin}:/usr/bin:/bin", "INSTANCE": "two"}
    r_setup = subprocess.run(
        ["bash", str(scripts_dir / "calendar-container.sh"), "setup"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_setup.returncode == 0, r_setup.stderr
    r_round = subprocess.run(
        ["bash", str(scripts_dir / "calendar-container.sh"), "round", "--dry-run"],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r_round.returncode == 0, r_round.stderr

    lines = log_file.read_text(encoding="utf-8").splitlines()
    register_lines = [line for line in lines if "malenter.register" in line]
    round_lines = [line for line in lines if "termine round" in line]
    assert register_lines, lines
    assert round_lines, lines
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in register_lines), (
        register_lines
    )
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in round_lines), (
        round_lines
    )


def test_area_names_matches_camelcase_genitive_and_paths_while_keeping_longer_words(
    tmp_path: Path,
) -> None:
    """Area Names refuses camelCase identifiers, genitives, file/folder names and deploy/ hits while keeping project/longer words allowed."""
    mod = _load_project_checks()
    for folder, name in (("wiesenbach", "Wiesenbach"), ("malente", "Malente")):
        inst = tmp_path / "instances" / folder
        (inst / "sources").mkdir(parents=True)
        (inst / "instance.toml").write_text(
            f'[area]\nars = "990770042042"\nname = "{name}"\nlevel = "municipality"\n',
            encoding="utf-8",
        )
    (tmp_path / "instances/wiesenbach/sources/county.toml").write_text(
        'publisher = "Kreis Nordmark"\n',
        encoding="utf-8",
    )
    ref_areas = tmp_path / "packages/wahlen/src/wahlen/data/reference_areas.toml"
    ref_areas.parent.mkdir(parents=True)
    ref_areas.write_text(
        '[[states]]\nprefix = "99"\nkey = "990000000000"\n'
        'name = { de = "Muster-Land", en = "Sample State" }\n'
        '[[states]]\nprefix = "98"\nkey = "980000000000"\n'
        'name = { de = "Berlin", en = "Berlin" }\n'
        '[[states]]\nprefix = "97"\nkey = "970000000000"\n'
        'name = { de = "Hessen", en = "Hesse" }\n',
        encoding="utf-8",
    )
    state_subject = {
        "packages/wahlen/src/wahlen/data/reference_areas.toml": "state registry",
        "packages/wahlen/src/wahlen/data/catalogue/states/": "state catalogue",
    }

    # Longer words and the project name in every case stay allowed.
    ok_file = tmp_path / "packages/termine/src/termine/ok.py"
    ok_file.parent.mkdir(parents=True)
    ok_file.write_text(
        'A = "malenter"\n'
        'B = "Malenter"\n'
        'C = "MALENTER"\n'
        "MALENTERConfig = 1\n"
        "malenterConfig = 1\n"
        'D = "Wiesenbacher"\n'
        'E = "hessenweite"\n'
        'TZ = "Europe/Berlin"\n',
        encoding="utf-8",
    )
    # State-subject data file may carry a state name in its file name and content.
    state_cat = tmp_path / "packages/wahlen/src/wahlen/data/catalogue/states/99/musterland.toml"
    state_cat.parent.mkdir(parents=True)
    state_cat.write_text('title = "Landtagswahl Muster-Land"\n', encoding="utf-8")

    assert (
        mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths=state_subject,
        )
        == []
    )

    # CamelCase identifiers, genitive -s, and deploy/ content must all be refused.
    bad_content_cases = [
        ("web/wahlen/src/lib/bad.ts", "export function loadWiesenbachConfig() {}\n", "Wiesenbach"),
        ("web/termine/src/lib/bad.ts", "export const wiesenbachFeeds = [];\n", "wiesenbach"),
        ("packages/wahlen/src/wahlen/bad.py", "class WiesenbachArea:\n    pass\n", "Wiesenbach"),
        ("web/termine/src/lib/bad.ts", "const musterLand = 1;\n", "musterLand"),
        ("web/termine/src/lib/bad.ts", "export function getBerlinDateKey() {}\n", "Berlin"),
        ("web/termine/src/lib/bad.ts", "const berlinDateFmt = 1;\n", "berlin"),
        ("web/termine/src/lib/bad.ts", "const endBerlin = 1;\n", "Berlin"),
        ("packages/wahlen/src/wahlen/bad.py", "# Wiesenbachs Haushalt\n", "Wiesenbachs"),
        ("packages/wahlen/src/wahlen/bad.py", "# Nordmarks Kreistag\n", "Nordmarks"),
        (
            "deploy/compose.yml",
            "TERMINE_INSTANCE: ${TERMINE_INSTANCE:-instances/wiesenbach}\n",
            "wiesenbach",
        ),
    ]
    for rel_path, content, expected in bad_content_cases:
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        violations = mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths=state_subject,
        )
        assert any(rel_path in v and expected in v for v in violations), (
            f"expected {expected!r} violation in {rel_path} for {content!r}, got {violations}"
        )
        target.unlink()

    # File names and folder names outside instances/, tests and declared state data must fail.
    bad_path_cases = [
        (
            "packages/wahlen/src/wahlen/wiesenbach.py",
            "packages/wahlen/src/wahlen/wiesenbach.py",
            "wiesenbach",
        ),
        (
            "packages/wahlen/src/wahlen/wiesenbach_helpers/ok.py",
            "packages/wahlen/src/wahlen/wiesenbach_helpers",
            "wiesenbach",
        ),
        ("web/termine/src/lib/berlin.ts", "web/termine/src/lib/berlin.ts", "berlin"),
        (
            "packages/termine/src/termine/nordmark/ok.py",
            "packages/termine/src/termine/nordmark",
            "nordmark",
        ),
        (
            "packages/wahlen/src/wahlen/data/catalogue/states/99/wiesenbach.toml",
            "packages/wahlen/src/wahlen/data/catalogue/states/99/wiesenbach.toml",
            "wiesenbach",
        ),
    ]
    for rel_path, expected_path, expected in bad_path_cases:
        target = tmp_path / rel_path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("X = 1\n", encoding="utf-8")
        violations = mod.find_area_name_violations(
            tmp_path,
            allowed_exceptions={},
            state_subject_paths=state_subject,
        )
        assert any(expected_path in v and expected in v for v in violations), (
            f"expected path violation {expected!r} for {expected_path}, got {violations}"
        )
        target.unlink()
        if target.parent != tmp_path and not any(target.parent.iterdir()):
            target.parent.rmdir()


def test_calendar_container_instance_precedence_and_env_file_parsing(tmp_path: Path) -> None:
    """calendar-container.sh follows shell TERMINE_INSTANCE > shell INSTANCE > env-file TERMINE_INSTANCE > sole folder without sourcing .env."""
    import shutil
    import subprocess

    scripts_dir = tmp_path / "scripts"
    scripts_dir.mkdir()
    shutil.copy2(REPO_ROOT / "scripts/calendar-container.sh", scripts_dir / "calendar-container.sh")
    shutil.copy2(REPO_ROOT / "scripts/resolve-instance.sh", scripts_dir / "resolve-instance.sh")
    env_file = tmp_path / "deploy/calendar/.env"
    env_file.parent.mkdir(parents=True)
    for name in ("one", "two"):
        d = tmp_path / "instances" / name
        d.mkdir(parents=True)
        (d / "instance.toml").write_text(
            f'[area]\nars = "990770042001"\nname = "{name.title()}"\nlevel = "municipality"\n',
            encoding="utf-8",
        )

    log_file = tmp_path / "podman.log"
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    stub_podman = fake_bin / "podman"
    stub_podman.write_text(
        f'#!/usr/bin/env bash\nprintf "TERMINE_INSTANCE=%s | %s\\n" "${{TERMINE_INSTANCE:-<unset>}}" "$*" >> "{log_file}"\n',
        encoding="utf-8",
    )
    stub_podman.chmod(0o755)

    def _run_both(extra_env: dict[str, str]) -> tuple[list[str], list[str]]:
        log_file.write_text("", encoding="utf-8")
        env = {"PATH": f"{fake_bin}:/usr/bin:/bin", **extra_env}
        for args in (["setup"], ["round", "--dry-run"]):
            res = subprocess.run(
                ["bash", str(scripts_dir / "calendar-container.sh"), *args],
                env=env,
                capture_output=True,
                text=True,
                check=False,
            )
            assert res.returncode == 0, f"{args}: {res.stderr}"
        lines = log_file.read_text(encoding="utf-8").splitlines()
        return (
            [line for line in lines if "malenter.register" in line],
            [line for line in lines if "termine round" in line],
        )

    canary = tmp_path / "sourced_canary"
    # 1. Env file TERMINE_INSTANCE works with two instances, handles quotes and later-line-wins, and is never sourced.
    env_file.write_text(
        f"MALENTER_DATABASE_URL=postgres://stub\n"
        f"DANGER=$(touch '{canary}')\n"
        'TERMINE_INSTANCE="instances/one"\n'
        "TERMINE_INSTANCE='instances/two'\n",
        encoding="utf-8",
    )
    reg, rnd = _run_both({})
    assert not canary.exists(), "env file must never be sourced"
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in reg), reg
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in rnd), rnd

    # 2. Shell INSTANCE beats env-file TERMINE_INSTANCE.
    reg, rnd = _run_both({"INSTANCE": "one"})
    assert all(line.startswith("TERMINE_INSTANCE=instances/one |") for line in reg), reg
    assert all(line.startswith("TERMINE_INSTANCE=instances/one |") for line in rnd), rnd

    # 3. Shell TERMINE_INSTANCE beats shell INSTANCE and env-file TERMINE_INSTANCE.
    reg, rnd = _run_both({"TERMINE_INSTANCE": "instances/two", "INSTANCE": "one"})
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in reg), reg
    assert all(line.startswith("TERMINE_INSTANCE=instances/two |") for line in rnd), rnd

    # 4. Double-quoted value in env file with trailing comment and without shell vars.
    env_file.write_text(
        'MALENTER_DATABASE_URL=postgres://stub\nTERMINE_INSTANCE="instances/one" # host default\n',
        encoding="utf-8",
    )
    reg, rnd = _run_both({})
    assert all(line.startswith("TERMINE_INSTANCE=instances/one |") for line in reg), reg
    assert all(line.startswith("TERMINE_INSTANCE=instances/one |") for line in rnd), rnd


def test_deploy_compose_passes_empty_termine_instance_without_municipality() -> None:
    """deploy/compose.yml passes TERMINE_INSTANCE empty (not :?, not a municipality) and Area Names scans deploy/."""
    mod = _load_project_checks()
    compose = (REPO_ROOT / "deploy/compose.yml").read_text(encoding="utf-8")
    assert "TERMINE_INSTANCE: ${TERMINE_INSTANCE:-}" in compose
    assert "TERMINE_INSTANCE: ${TERMINE_INSTANCE:?" not in compose
    assert "instances/malente" not in compose
    assert "deploy/**" in mod.STAGE_INPUTS["Area Names"]


def test_internal_directions_rules_workspace_allowlist_and_extra_http_clients(
    tmp_path: Path,
) -> None:
    """rules allowlists workspace modules (refusing unlisted and stale entries) and termine closes requests/urllib3."""
    mod = _load_project_checks()
    assert hasattr(mod, "WAHLEN_ALLOWED_WORKSPACE_MODULES")
    assert hasattr(mod, "TERMINE_ALLOWED_WORKSPACE_MODULES")
    assert mod.find_internal_direction_violations(REPO_ROOT) == []

    # wahlen rules: unlisted workspace modules (malenter neighbours, election_files.zip_io) fail.
    w_spec = mod.INTERNAL_DIRECTION_SPECS[0]
    w_root = tmp_path / "wahlen"
    w_dir = _seed_direction_package(w_root, "wahlen", list(w_spec.module_groups))
    for snippet, expected in (
        ("import malenter.release\n", "malenter.release"),
        ("import malenter.areas\n", "malenter.areas"),
        ("import malenter.export\n", "malenter.export"),
        ("import malenter.register\n", "malenter.register"),
        ("import malenter.organisations\n", "malenter.organisations"),
        ("import malenter.pipeline\n", "malenter.pipeline"),
        ("from election_files.zip_io import read_zip_member\n", "election_files.zip_io"),
        ("from election_files import zip_io\n", "election_files.zip_io"),
    ):
        (w_dir / "answers.py").write_text(snippet, encoding="utf-8")
        v = mod.find_internal_direction_violations(w_root, specs=(w_spec,))
        assert any("answers.py" in item and expected in item for item in v), (
            f"wahlen rules must refuse {snippet!r}, got {v}"
        )
    (w_dir / "answers.py").write_text('"""Stub."""\n', encoding="utf-8")

    # Stale workspace allowlist entry in rules fails.
    stale_w_spec = mod.PackageDirectionSpec(
        package=w_spec.package,
        module_groups=w_spec.module_groups,
        allowed_group_imports=w_spec.allowed_group_imports,
        closed_external_modules=w_spec.closed_external_modules,
        closed_reader_packages=w_spec.closed_reader_packages,
        allowed_exceptions=w_spec.allowed_exceptions,
        allowed_workspace_modules={"rules": frozenset({"malenter.release"})},
    )
    v_stale = mod.find_internal_direction_violations(w_root, specs=(stale_w_spec,))
    assert any(
        "stale allowed workspace module" in item and "malenter.release" in item for item in v_stale
    ), v_stale

    # termine rules & database: unlisted workspace modules and requests/urllib3 fail.
    t_spec = mod.INTERNAL_DIRECTION_SPECS[1]
    t_root = tmp_path / "termine"
    t_dir = _seed_direction_package(t_root, "termine", list(t_spec.module_groups))
    for target_name, snippet, expected in (
        ("ics.py", "import malenter.release\n", "malenter.release"),
        ("ics.py", "import malenter.pipeline\n", "malenter.pipeline"),
        ("ics.py", "import event_feeds.ical\n", "event_feeds.ical"),
        ("ics.py", "import requests\n", "requests"),
        ("ics.py", "import urllib3\n", "urllib3"),
        ("load.py", "import requests\n", "requests"),
        ("load.py", "import urllib3\n", "urllib3"),
    ):
        (t_dir / target_name).write_text(snippet, encoding="utf-8")
        v = mod.find_internal_direction_violations(t_root, specs=(t_spec,))
        assert any(target_name in item and expected in item for item in v), (
            f"termine {target_name} must refuse {snippet!r}, got {v}"
        )
        (t_dir / target_name).write_text('"""Stub."""\n', encoding="utf-8")


def test_schedule_forms_keeps_base_word_boundary_and_declares_instance_toml_input(
    tmp_path: Path,
) -> None:
    """Schedule Forms lists instances/*/instance.toml in STAGE_INPUTS and preserves base \\b matching without ASCII widening."""
    import importlib.util

    mod = _load_project_checks()
    stamps_spec = importlib.util.spec_from_file_location("stamps", REPO_ROOT / "scripts/stamps.py")
    assert stamps_spec is not None and stamps_spec.loader is not None
    stamps_mod = importlib.util.module_from_spec(stamps_spec)
    stamps_spec.loader.exec_module(stamps_mod)

    tree = stamps_mod.Tree()
    sched_matched = set(tree.match(mod.STAGE_INPUTS["Schedule Forms"]))
    instance_tomls = sorted(
        p.relative_to(REPO_ROOT).as_posix()
        for p in (REPO_ROOT / "instances").glob("*/instance.toml")
    )
    assert instance_tomls
    for inst_toml in instance_tomls:
        assert inst_toml in sched_matched, (
            f"Schedule Forms STAGE_INPUTS missing {inst_toml!r}: {mod.STAGE_INPUTS['Schedule Forms']}"
        )

    for folder, name in (("malente", "Malente"), ("gruenau", "Grünau")):
        inst = tmp_path / "instances" / folder
        inst.mkdir(parents=True)
        (inst / "instance.toml").write_text(
            f'[area]\nars = "990770042042"\nname = "{name}"\nlevel = "municipality"\n',
            encoding="utf-8",
        )
    sched = tmp_path / "packages/budget_pdf/src/budget_pdf/schedules.py"
    sched.parent.mkdir(parents=True)
    # Underscore-joined names and ASCII umlaut spellings stay allowed as at base (\b only, no ASCII variants).
    sched.write_text(
        'A = "x_malente"\nB = "malente_2024"\nC = "gruenau"\n',
        encoding="utf-8",
    )
    assert mod.find_schedule_form_violations(tmp_path, allowed_exceptions={}) == []

    # Exact whole-word municipality names from instance.toml are still refused.
    for bad_line, expected in (
        ('BAD = "Gemeinde Malente"\n', "Malente"),
        ('BAD = "Grünau"\n', "Grünau"),
    ):
        sched.write_text(bad_line, encoding="utf-8")
        v = mod.find_schedule_form_violations(tmp_path, allowed_exceptions={})
        assert any("schedules.py" in item and expected in item for item in v), (
            f"expected {expected!r} schedule violation for {bad_line!r}, got {v}"
        )
