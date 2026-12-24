// Shared test helper that invokes the real Python backend
// (`haushalt.topics.build_topics_answer_from_loaders` and `parse_topics_toml`)
// for synthetic in-memory web unit tests without duplicating topic aggregation
// logic in JavaScript.

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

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
from haushalt.instance import TopicConfig, parse_topics_toml
from haushalt.topics import build_topics_answer_from_loaders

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
        for t in inp.get("topic_configs", ())
    )
budget = inp["budget"]
task_trees = {int(k): v for k, v in inp.get("task_trees", {}).items()}
accounts = {int(k): v for k, v in inp.get("accounts", {}).items()}
details = {int(k): v for k, v in inp.get("details", {}).items()}
tax_overview = inp.get("tax_overview")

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
	const payload = JSON.stringify({
		topics_toml: topicsToml,
		topic_configs: topicConfigs,
		budget,
		task_trees: treesObj,
		accounts: accountsObj,
		details: detailsObj,
		tax_overview: taxOverview,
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
        for t in inp.get("topic_configs", ())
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
