// Shared test helper that invokes the real Python backend
// (`haushalt.topics.build_topics_answer_from_loaders` and `parse_topics_toml`)
// for synthetic in-memory web unit tests without duplicating topic aggregation
// logic in JavaScript.

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { formatTopicPartsSupplementNotice, formatUnitTableSupplementNotice } from "../../src/lib/supplements.ts";

const HELPER_DIR = path.dirname(fileURLToPath(import.meta.url));
function findUp(startDirs, relPath) {
	for (const start of startDirs) {
		let cur = path.resolve(start);
		while (true) {
			const candidate = path.join(cur, relPath);
			if (existsSync(candidate)) return candidate;
			const parent = path.dirname(cur);
			if (parent === cur) break;
			cur = parent;
		}
	}
	return undefined;
}
const REPO_ROOT = path.resolve(HELPER_DIR, "../../../..");
const VENV_PYTHON = findUp([HELPER_DIR, process.cwd()], ".venv/bin/python") ?? "python3";

const PYTHON_RUNNER = `
import json, sys
from haushalt.instance import QuestionSlotConfig, TopicConfig, parse_topics_toml
from haushalt.topics import build_topics_answer_from_loaders
from haushaltsrecht import SCHLESWIG_HOLSTEIN

inp = json.loads(sys.stdin.read())
if "topics_toml" in inp and inp["topics_toml"] is not None:
    topics = parse_topics_toml(inp["topics_toml"])
else:
    topics = tuple(
        TopicConfig(
            id=str(t["id"]),
            name_de=str(t.get("name_de", t.get("nameDe", t["id"]))),
            name_en=str(t.get("name_en", t.get("nameEn", t["id"]))),
            description_de=str(t.get("description_de", t.get("descriptionDe", ""))),
            description_en=str(t.get("description_en", t.get("descriptionEn", ""))),
            measure=str(t.get("measure", "expenses")),
            synonyms_de=tuple(t.get("synonyms_de", t.get("synonymsDe", ()))),
            synonyms_en=tuple(t.get("synonyms_en", t.get("synonymsEn", ()))),
            codes=tuple(t.get("codes", ())),
            unit_names=tuple(t.get("unit_names", t.get("unitNames", ()))),
            items=tuple(t.get("items", ())),
            items_group_rest=bool(t.get("items_group_rest", t.get("itemsGroupRest", False))),
            featured=bool(t.get("featured", True)),
            link_development=bool(t.get("link_development", t.get("linkDevelopment", False))),
        )
        for t in inp.get("topic_configs") or ()
    )
budget = inp["budget"]
task_trees = {int(k): v for k, v in inp.get("task_trees", {}).items()}
accounts = {int(k): v for k, v in inp.get("accounts", {}).items()}
details = {int(k): v for k, v in inp.get("details", {}).items()}
tax_overview = inp.get("tax_overview")
question_slots = tuple(
    QuestionSlotConfig(
        slot=str(q["slot"]),
        topic_id=q.get("topic_id"),
        codes=tuple(q.get("codes") or ()),
    )
    for q in inp.get("question_slots") or ()
)

def load_unit(py, slug):
    return details.get(int(py), {}).get(slug)

ans = build_topics_answer_from_loaders(
    release=budget["release"],
    area=budget["area"],
    topics=topics,
    budget=budget,
    task_trees_by_plan_year=task_trees,
    accounts_by_year=accounts,
    tax_overview=tax_overview,
    load_unit=load_unit,
    profile=SCHLESWIG_HOLSTEIN,
    question_slots=question_slots,
)
sys.stdout.write(json.dumps(ans, ensure_ascii=False))
`;

/**
 * Compute real backend `TopicList` for synthetic unit-test inputs via Python
 * `haushalt.topics.build_topics_answer_from_loaders`.
 */
export function buildSyntheticTopicsList({
	topicsToml = null,
	topicConfigs = null,
	budget,
	taskTreesByPlanYear = {},
	accountsByYear = {},
	detailsByPlanYear = {},
	taxOverview = null,
	questionsConfig = null,
}) {
	const toObj = (m) => (m instanceof Map ? Object.fromEntries(m.entries()) : m);
	const treesObj = {};
	for (const [k, v] of Object.entries(toObj(taskTreesByPlanYear))) {
		if (!v) continue;
		treesObj[String(k)] = typeof v === "object" && "byId" in v ? { nodes: [...v.byId.values()] } : v;
	}
	const detailsObj = {};
	for (const [k, v] of Object.entries(toObj(detailsByPlanYear))) {
		detailsObj[String(k)] = toObj(v);
	}
	const accountsObj = toObj(accountsByYear);
	const questionSlots = [];
	if (questionsConfig && typeof questionsConfig === "object") {
		for (const [slot, target] of Object.entries(questionsConfig)) {
			if (!target) continue;
			if ("topic" in target) questionSlots.push({ slot, topic_id: target.topic, codes: [] });
			else if ("codes" in target) questionSlots.push({ slot, topic_id: null, codes: target.codes });
		}
	}
	const payload = JSON.stringify({
		topics_toml: topicsToml,
		topic_configs: topicConfigs,
		budget,
		task_trees: treesObj,
		accounts: accountsObj,
		details: detailsObj,
		tax_overview: taxOverview,
		question_slots: questionSlots,
	});
	const out = execFileSync(VENV_PYTHON, ["-c", PYTHON_RUNNER], {
		cwd: REPO_ROOT,
		input: payload,
		encoding: "utf8",
		maxBuffer: 32 * 1024 * 1024,
	});
	return JSON.parse(out);
}

const VALIDATE_RUNNER = `
import json, sys
from haushalt.instance import TopicConfig, parse_topics_toml
from haushalt.topics import validate_topics_against_loaders

inp = json.loads(sys.stdin.read())
if "topics_toml" in inp and inp["topics_toml"] is not None:
    topics = parse_topics_toml(inp["topics_toml"])
else:
    topics = tuple(
        TopicConfig(
            id=str(t["id"]),
            name_de=str(t.get("name_de", t.get("nameDe", t["id"]))),
            name_en=str(t.get("name_en", t.get("nameEn", t["id"]))),
            description_de=str(t.get("description_de", t.get("descriptionDe", ""))),
            description_en=str(t.get("description_en", t.get("descriptionEn", ""))),
            measure=str(t.get("measure", "expenses")),
            synonyms_de=tuple(t.get("synonyms_de", t.get("synonymsDe", ()))),
            synonyms_en=tuple(t.get("synonyms_en", t.get("synonymsEn", ()))),
            codes=tuple(t.get("codes", ())),
            unit_names=tuple(t.get("unit_names", t.get("unitNames", ()))),
            items=tuple(t.get("items", ())),
            items_group_rest=bool(t.get("items_group_rest", t.get("itemsGroupRest", False))),
            featured=bool(t.get("featured", True)),
            link_development=bool(t.get("link_development", t.get("linkDevelopment", False))),
        )
        for t in inp.get("topic_configs") or ()
    )
task_trees = {int(k): v for k, v in inp.get("task_trees", {}).items()}
details = {int(k): v for k, v in inp.get("details", {}).items()}

def load_unit(py, slug):
    return details.get(int(py), {}).get(slug)

validate_topics_against_loaders(
    topics,
    task_trees_by_plan_year=task_trees,
    load_unit=load_unit,
)
sys.stdout.write("OK")
`;

/**
 * Run Python `haushalt.topics.validate_topics_against_loaders` against synthetic
 * trees and unit details. Throws an Error containing Python's message on failure.
 */
export function validateSyntheticTopics({
	topicsToml = null,
	topicConfigs = null,
	taskTreesByPlanYear = {},
	detailsByPlanYear = {},
}) {
	const toObj = (m) => (m instanceof Map ? Object.fromEntries(m.entries()) : m);
	const treesObj = {};
	for (const [k, v] of Object.entries(toObj(taskTreesByPlanYear))) {
		if (!v) continue;
		treesObj[String(k)] = typeof v === "object" && "byId" in v ? { nodes: [...v.byId.values()] } : v;
	}
	const detailsObj = {};
	for (const [k, v] of Object.entries(toObj(detailsByPlanYear))) {
		detailsObj[String(k)] = toObj(v);
	}
	const payload = JSON.stringify({
		topics_toml: topicsToml,
		topic_configs: topicConfigs,
		task_trees: treesObj,
		details: detailsObj,
	});
	try {
		execFileSync(VENV_PYTHON, ["-c", VALIDATE_RUNNER], {
			cwd: REPO_ROOT,
			input: payload,
			encoding: "utf8",
			stdio: ["pipe", "pipe", "pipe"],
			maxBuffer: 16 * 1024 * 1024,
		});
	} catch (err) {
		const stderr = err?.stderr ? String(err.stderr) : String(err);
		throw new Error(stderr);
	}
}

const KNOWN_TAX_OVERVIEW_RUNNER = `
import json, sys
from haushalt.income import resolve_tax_overview_row_fallback

inp = json.loads(sys.stdin.read())
tax_overview = inp["tax_overview"]
unit_details = inp["unit_details"]
rows = inp["rows"]
fiscal_year = int(inp["fiscal_year"])
role = str(inp["role"])
plan_year = int(inp["plan_year"])

out = {}
for row_no in rows:
    matched = []
    for det in unit_details:
        for tbl in det.get("tables") or ():
            if tbl.get("statement") != "result" or not tbl.get("detailed"):
                continue
            matched.append((det, tbl, int(row_no)))
    fb = resolve_tax_overview_row_fallback(
        tax_overview=tax_overview,
        matched_unit_rows=matched,
        fiscal_year=fiscal_year,
        role=role,
        plan_year=plan_year,
    )
    if fb is not None:
        out[str(row_no)] = fb.meta
sys.stdout.write(json.dumps(out, ensure_ascii=False))
`;

/**
 * Resolve preliminary-report `TaxOverviewSource` metadata per budget row via
 * the canonical Python `haushalt.income.resolve_tax_overview_row_fallback`.
 * Returns a `Map<number, Map<string, KnownTaxOverviewAccount>>` compatible with
 * `buildUnitTableSupplementNotice` and `buildAccountLinesSupplementNotice`.
 */
export function buildSyntheticKnownTaxOverviewByRow({
	taxOverview,
	unitDetails,
	rows,
	fiscalYear,
	role = "plan",
	planYear = fiscalYear,
}) {
	const payload = JSON.stringify({
		tax_overview: taxOverview,
		unit_details: unitDetails,
		rows,
		fiscal_year: fiscalYear,
		role,
		plan_year: planYear,
	});
	const out = execFileSync(VENV_PYTHON, ["-c", KNOWN_TAX_OVERVIEW_RUNNER], {
		cwd: REPO_ROOT,
		input: payload,
		encoding: "utf8",
		maxBuffer: 16 * 1024 * 1024,
	});
	const rawByRow = JSON.parse(out);
	const byRow = new Map();
	for (const [rowKey, meta] of Object.entries(rawByRow)) {
		const inner = new Map();
		for (const acc of meta.known_accounts ?? []) {
			inner.set(acc.item, {
				amountEur: acc.amount_eur,
				precisionEur: meta.precision_eur,
				supplement: meta.supplement,
				page: meta.page,
			});
		}
		if (inner.size > 0) byRow.set(Number(rowKey), inner);
	}
	return byRow;
}

const ACCOUNT_LINES_SUPP_RUNNER = `
import json, sys
from haushalt.income import build_account_lines_supplement_notice
from haushalt.topics import item_matches_pattern
from haushaltsrecht import SCHLESWIG_HOLSTEIN

inp = json.loads(sys.stdin.read())
known_raw = inp.get("known_tov_by_row")
known_tov = None
if known_raw is not None:
    known_tov = {
        int(row_k): {str(item_k): (int(v["amountEur"]), int(v["precisionEur"])) for item_k, v in inner.items()}
        for row_k, inner in known_raw.items()
    }
bs_raw = inp.get("block_slug_filter")
bs_filter = [(str(x["block"]), str(x["slugEn"])) for x in bs_raw] if bs_raw is not None else None
row_raw = inp.get("row_filter")
row_filter = [int(r) for r in row_raw] if row_raw is not None else None
item_pats = inp.get("item_patterns")
item_match_all = bool(inp.get("item_match_all", False))
item_filter = None
if item_match_all:
    item_filter = lambda _line: True
elif item_pats is not None:
    pats = tuple(str(p) for p in item_pats)
    def _match(line):
        return any(
            item_matches_pattern(None if line.get("item") is None else str(line["item"]), str(line.get("label") or ""), p)
            for p in pats
        )
    item_filter = _match

ans = build_account_lines_supplement_notice(
    details_by_slug=inp["details"],
    unit_slugs=inp["unit_slugs"],
    fiscal_year=int(inp["fiscal_year"]),
    role=str(inp["role"]),
    plan_year=int(inp["plan_year"]),
    tax_overview=inp.get("tax_overview"),
    block_slug_filter=bs_filter,
    row_filter=row_filter,
    item_filter=item_filter,
    known_tov_by_row=known_tov,
    profile=SCHLESWIG_HOLSTEIN,
)
sys.stdout.write(json.dumps(ans, ensure_ascii=False))
`;

/**
 * Compute `TopicPartsSupplement` via the single Python backend
 * `haushalt.income.build_account_lines_supplement_notice` for synthetic unit tests (M1).
 */
export function buildSyntheticAccountLinesSupplement({
	details,
	unitSlugs,
	col,
	planYear,
	taxOverview = null,
	blockSlugFilter = null,
	rowFilter = null,
	itemPatterns = null,
	itemMatchAll = false,
	knownTaxOverviewByRow = null,
}) {
	const toObj = (m) => (m instanceof Map ? Object.fromEntries(m.entries()) : m);
	let knownObj = null;
	if (knownTaxOverviewByRow) {
		knownObj = {};
		const entries =
			knownTaxOverviewByRow instanceof Map
				? [...knownTaxOverviewByRow.entries()]
				: Object.entries(knownTaxOverviewByRow);
		for (const [r, inner] of entries) {
			knownObj[String(r)] = toObj(inner);
		}
	}
	const payload = JSON.stringify({
		details: toObj(details),
		unit_slugs: [...unitSlugs],
		fiscal_year: col.fiscalYear,
		role: col.role,
		plan_year: planYear,
		tax_overview: taxOverview,
		block_slug_filter: blockSlugFilter ? [...blockSlugFilter] : null,
		row_filter: rowFilter ? [...rowFilter] : null,
		item_patterns: itemPatterns ? [...itemPatterns] : null,
		item_match_all: Boolean(itemMatchAll),
		known_tov_by_row: knownObj,
	});
	const out = execFileSync(VENV_PYTHON, ["-c", ACCOUNT_LINES_SUPP_RUNNER], {
		cwd: REPO_ROOT,
		input: payload,
		encoding: "utf8",
		maxBuffer: 16 * 1024 * 1024,
	});
	return JSON.parse(out);
}

/**
 * Convenience test helper: compute `TopicPartsSupplement` via Python
 * `haushalt.income.build_account_lines_supplement_notice` and format it with
 * `formatTopicPartsSupplementNotice` (the exact live portal pipeline after M1).
 */
export function formatSyntheticAccountLinesSupplementNotice({
	details,
	unitSlugs,
	col,
	planYear,
	originalDoc,
	supplements,
	locale,
	topicName = "",
	taxOverview = null,
	blockSlugFilter = null,
	rowFilter = null,
	itemPatterns = null,
	itemMatchAll = false,
	knownTaxOverviewByRow = null,
}) {
	const partsSupplement = buildSyntheticAccountLinesSupplement({
		details,
		unitSlugs,
		col,
		planYear,
		taxOverview,
		blockSlugFilter,
		rowFilter,
		itemPatterns,
		itemMatchAll,
		knownTaxOverviewByRow,
	});
	return formatTopicPartsSupplementNotice({
		partsSupplement,
		topicName,
		planYear,
		originalDoc,
		supplements,
		locale,
	});
}

const SUPPLEMENTS_RUNNER = `
import json, sys
from haushalt.supplements_api import build_supplements_answer_from_loaders
from haushaltsrecht import SCHLESWIG_HOLSTEIN

inp = json.loads(sys.stdin.read())
to_int_dict = lambda d: {int(k): v for k, v in (d or {}).items()}
details = {int(k): v for k, v in (inp.get("details") or {}).items()}
def _load_unit(py, slug):
    return (details.get(int(py)) or {}).get(slug)

ans = build_supplements_answer_from_loaders(
    release=inp["release"],
    area=inp["area"],
    budget=inp["budget"],
    plans_by_year=to_int_dict(inp.get("plans_by_year")),
    task_trees_by_plan_year=to_int_dict(inp.get("task_trees")),
    dept_trees_by_plan_year=to_int_dict(inp.get("dept_trees")),
    orig_plans_by_year=to_int_dict(inp.get("orig_plans")),
    orig_task_trees_by_plan_year=to_int_dict(inp.get("orig_task_trees")),
    orig_dept_trees_by_plan_year=to_int_dict(inp.get("orig_dept_trees")),
    income_by_year=to_int_dict(inp.get("income_by_year")),
    load_unit=_load_unit,
    series_payload=inp.get("series_payload"),
    accounts_docs_by_year=to_int_dict(inp.get("accounts_docs_by_year")),
    stored_checks=None,
    require_stored_checks=False,
    profile=SCHLESWIG_HOLSTEIN,
)
sys.stdout.write(json.dumps(ans, ensure_ascii=False))
`;

/**
 * Compute a `getSupplements` payload via Python `haushalt.supplements_api` for synthetic tests.
 */
export function buildSyntheticSupplements({
	release,
	area,
	budget,
	plansByYear = {},
	taskTreesByPlanYear = {},
	deptTreesByPlanYear = {},
	origPlansByYear = {},
	origTaskTreesByPlanYear = {},
	origDeptTreesByPlanYear = {},
	incomeByYear = {},
	detailsByPlanYear = {},
	seriesPayload = null,
	accountsDocsByYear = {},
}) {
	const toObj = (m) => (m instanceof Map ? Object.fromEntries(m.entries()) : m);
	const normalizeTrees = (m) => {
		const out = {};
		for (const [k, v] of Object.entries(toObj(m))) {
			if (!v) continue;
			out[String(k)] = typeof v === "object" && "byId" in v ? { nodes: [...v.byId.values()] } : v;
		}
		return out;
	};
	const detailsObj = {};
	for (const [k, v] of Object.entries(toObj(detailsByPlanYear))) {
		detailsObj[String(k)] = toObj(v);
	}
	const payload = JSON.stringify({
		release,
		area,
		budget,
		plans_by_year: toObj(plansByYear),
		task_trees: normalizeTrees(taskTreesByPlanYear),
		dept_trees: normalizeTrees(deptTreesByPlanYear),
		orig_plans: toObj(origPlansByYear),
		orig_task_trees: normalizeTrees(origTaskTreesByPlanYear),
		orig_dept_trees: normalizeTrees(origDeptTreesByPlanYear),
		income_by_year: toObj(incomeByYear),
		details: detailsObj,
		series_payload: seriesPayload,
		accounts_docs_by_year: toObj(accountsDocsByYear),
	});
	const out = execFileSync(VENV_PYTHON, ["-c", SUPPLEMENTS_RUNNER], {
		cwd: REPO_ROOT,
		input: payload,
		encoding: "utf8",
		maxBuffer: 16 * 1024 * 1024,
	});
	return JSON.parse(out);
}

const UNIT_TABLE_SUPP_RUNNER = `
import json, sys
from haushalt.supplements_api import _build_unit_detail_supplements, _index_known_tax_overview_accounts_by_row
from haushaltsrecht import SCHLESWIG_HOLSTEIN

inp = json.loads(sys.stdin.read())
known_raw = inp.get("known_tov_by_row")
if known_raw is not None:
    known_tov = {
        int(row_k): {str(item_k): (int(v["amountEur"]), int(v["precisionEur"])) for item_k, v in inner.items()}
        for row_k, inner in known_raw.items()
    }
elif inp.get("income_view") is not None:
    known_tov = _index_known_tax_overview_accounts_by_row(
        inp["income_view"], unit_slug=inp.get("unit_slug")
    )
else:
    known_tov = {}

detail = {"unit": {"slug": inp["unit_slug"], "name": inp["unit_slug"]}, "tables": [inp["table"]]}
u_detail, *_ = _build_unit_detail_supplements(
    slug=inp["unit_slug"],
    unit_node=None,
    detail=detail,
    plan_year=int(inp["plan_year"]),
    known_tov_by_row=known_tov,
    profile=SCHLESWIG_HOLSTEIN,
)
tbl = u_detail["tables"][0] if u_detail and u_detail.get("tables") else None
sys.stdout.write(json.dumps(tbl, ensure_ascii=False))
`;

/**
 * Compute per-table supplement changes via Python `haushalt.supplements_api`
 * and render them with `formatUnitTableSupplementNotice`.
 */
export function formatSyntheticUnitTableSupplementNotice({
	table,
	unitSlug = "produktbudget-61100",
	planYear,
	originalDoc,
	supplements,
	locale,
	knownTaxOverviewByRow = null,
	incomeView = null,
}) {
	let knownObj = null;
	if (knownTaxOverviewByRow) {
		knownObj = {};
		const entries =
			knownTaxOverviewByRow instanceof Map ? knownTaxOverviewByRow.entries() : Object.entries(knownTaxOverviewByRow);
		for (const [rk, inner] of entries) {
			knownObj[String(rk)] = inner instanceof Map ? Object.fromEntries(inner.entries()) : inner;
		}
	}
	const payload = JSON.stringify({
		table,
		unit_slug: unitSlug,
		plan_year: planYear,
		known_tov_by_row: knownObj,
		income_view: incomeView,
	});
	const out = execFileSync(VENV_PYTHON, ["-c", UNIT_TABLE_SUPP_RUNNER], {
		cwd: REPO_ROOT,
		input: payload,
		encoding: "utf8",
		maxBuffer: 16 * 1024 * 1024,
	});
	const tableChanges = JSON.parse(out);
	if (!tableChanges) return null;
	const sortedSupps = [...supplements].sort((a, b) => a.number - b.number);
	const planSummary = {
		plan_year: planYear,
		original_document: originalDoc,
		supplements: sortedSupps,
		latest_supplement: sortedSupps[sortedSupps.length - 1],
	};
	return formatUnitTableSupplementNotice({ planSummary, tableChanges, locale });
}
