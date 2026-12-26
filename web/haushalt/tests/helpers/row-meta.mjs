// Shared test helper attaching statutory SH model-form metadata (block, total,
// plain_de, plain_en, slug_de, slug_en) to synthetic kinds, table lines,
// corrections, and temporary API fixture directories.
// Reads the generated ./row-meta.json produced from
// packages/haushaltsrecht/src/haushaltsrecht/state_forms.py by
// web/haushalt/scripts/gen-row-meta.py (verified by the Form Rows gate stage).

import { execFileSync } from "node:child_process";
import { existsSync, readFileSync } from "node:fs";
import { readdir, readFile, writeFile } from "node:fs/promises";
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
const GEN_FIXTURE_INCOME =
	findUp([HELPER_DIR, process.cwd()], "web/haushalt/scripts/gen-fixture-income.py") ??
	findUp([HELPER_DIR, process.cwd()], "scripts/gen-fixture-income.py");
const VENV_PYTHON = findUp([HELPER_DIR, process.cwd()], ".venv/bin/python");

const GENERATED = JSON.parse(readFileSync(new URL("./row-meta.json", import.meta.url), "utf8"));

export const PARTIAL_RESULT_META = GENERATED.partial_result;
export const PARTIAL_RESULT_27_META = GENERATED.partial_result_27;
export const OVERALL_RESULT_META = GENERATED.overall_result;
export const OVERALL_RESULT_CLOSING_META = GENERATED.overall_result_closing;
export const FINANCIAL_META = GENERATED.financial;
export const FINANCIAL_SUBROWS_META = GENERATED.financial_subrows;

function isOverallLevel(level) {
	return level === "Gesamthaushalt" || level === "Jahresabschluss";
}

function inferMeta(row, { statement = "result", overall = false, extended = false, item = null } = {}) {
	if (statement === "financial") {
		if (item !== null && item !== undefined) {
			const sub = FINANCIAL_SUBROWS_META[String(item).trim().toLowerCase()];
			if (sub) return sub;
		}
		if (FINANCIAL_META[row]) return FINANCIAL_META[row];
		throw new Error(`Unknown financial row ${row} (item=${String(item)}) not in row-meta.json`);
	}
	if (overall) {
		if (OVERALL_RESULT_META[row]) return OVERALL_RESULT_META[row];
		const closingKey = extended
			? row === 23
				? "global_expense_reduction"
				: row === 24
					? "reserve_drawdown"
					: row === 25
						? "result_after_reserve"
						: null
			: row === 23
				? "reserve_drawdown"
				: row === 24
					? "result_after_reserve"
					: null;
		if (closingKey && OVERALL_RESULT_CLOSING_META[closingKey]) {
			return OVERALL_RESULT_CLOSING_META[closingKey];
		}
		throw new Error(`Unknown overall result row ${row} (extended=${extended}) not in row-meta.json`);
	}
	const table = extended ? PARTIAL_RESULT_27_META : PARTIAL_RESULT_META;
	if (table[row]) return table[row];
	throw new Error(`Unknown partial result row ${row} (extended=${extended}) not in row-meta.json`);
}

export function enrichKind(kind, opts = {}) {
	if (
		kind.block &&
		kind.total !== undefined &&
		"plain_de" in kind &&
		"plain_en" in kind &&
		"slug_de" in kind &&
		"slug_en" in kind
	) {
		return kind;
	}
	const extended =
		opts.extended ??
		(opts.statement !== "financial" && !opts.overall && (kind.feeds === 19 || kind.feeds === 23 || kind.feeds === 27));
	const meta = inferMeta(kind.row, { ...opts, extended });
	return {
		...kind,
		block: kind.block ?? meta.block,
		total: kind.total ?? false,
		plain_de: "plain_de" in kind ? kind.plain_de : meta.plain_de,
		plain_en: "plain_en" in kind ? kind.plain_en : meta.plain_en,
		slug_de: "slug_de" in kind ? kind.slug_de : meta.slug_de,
		slug_en: "slug_en" in kind ? kind.slug_en : meta.slug_en,
	};
}

export function enrichLine(line, statement = "result", overall = false, extended = false) {
	if (line.block && line.plain_de && line.plain_en && line.slug_de && line.slug_en) {
		return line;
	}
	const meta = inferMeta(line.row, { statement, overall, extended, item: line.item });
	return {
		...line,
		block: line.block ?? meta.block,
		plain_de: line.plain_de ?? meta.plain_de,
		plain_en: line.plain_en ?? meta.plain_en,
		slug_de: line.slug_de ?? meta.slug_de,
		slug_en: line.slug_en ?? meta.slug_en,
	};
}

export function enrichCorrection(corr, overall = false, extended = false) {
	if (corr.kind !== "amend" || corr.row === null || corr.row === undefined) {
		return corr;
	}
	if (corr.block && typeof corr.total === "boolean") {
		return corr;
	}
	const isOverall = overall || isOverallLevel(corr.unit?.level);
	const meta = inferMeta(corr.row, {
		statement: corr.statement ?? "result",
		overall: isOverall,
		extended,
		item: corr.item ?? null,
	});
	return {
		...corr,
		block: corr.block ?? meta.block,
		total: corr.total ?? meta.total,
	};
}

export function enrichDocument(doc) {
	if (!doc || !Array.isArray(doc.corrections)) return doc;
	const overall = doc.kind === "annual_accounts";
	return {
		...doc,
		corrections: doc.corrections.map((c) => enrichCorrection(c, overall)),
	};
}

export function enrichNode(node) {
	const out = { ...node };
	if (Array.isArray(node.kinds)) {
		const extended = node.kinds.some((k) => k.feeds === 19 || k.feeds === 23 || k.feeds === 27);
		out.kinds = node.kinds.map((k) => enrichKind(k, { statement: "result", extended }));
	}
	if (Array.isArray(node.financial_kinds)) {
		out.financial_kinds = node.financial_kinds.map((k) => enrichKind(k, { statement: "financial" }));
	}
	return out;
}

export function enrichLensTree(tree) {
	return {
		...tree,
		document: tree.document ? enrichDocument(tree.document) : tree.document,
		nodes: Array.isArray(tree.nodes) ? tree.nodes.map(enrichNode) : tree.nodes,
	};
}

export function enrichUnitDetail(detail) {
	const isOverall = isOverallLevel(detail.unit?.level);
	return {
		...detail,
		document: detail.document ? enrichDocument(detail.document) : detail.document,
		tables: Array.isArray(detail.tables)
			? detail.tables.map((t) => {
					const lines = Array.isArray(t.lines) ? t.lines : [];
					const extended =
						t.statement === "result" && (isOverall ? lines.some((l) => l.row === 25) : lines.some((l) => l.row === 27));
					return {
						...t,
						lines: Array.isArray(t.lines)
							? t.lines.map((l) => enrichLine(l, t.statement, isOverall, extended))
							: t.lines,
					};
				})
			: detail.tables,
	};
}

export function enrichAccountsPayload(accounts) {
	return {
		...accounts,
		document: accounts.document ? enrichDocument(accounts.document) : accounts.document,
		result: Array.isArray(accounts.result)
			? accounts.result.map((k) => enrichKind(k, { statement: "result", overall: true }))
			: accounts.result,
		financial: Array.isArray(accounts.financial)
			? accounts.financial.map((k) => enrichKind(k, { statement: "financial", overall: true }))
			: accounts.financial,
	};
}

export function enrichPayload(data) {
	if (!data || typeof data !== "object") return data;
	if (Array.isArray(data.nodes)) return enrichLensTree(data);
	if (Array.isArray(data.tables) && data.unit) return enrichUnitDetail(data);
	if (Array.isArray(data.result) && Array.isArray(data.columns)) return enrichAccountsPayload(data);
	if (Array.isArray(data.documents)) {
		return { ...data, documents: data.documents.map(enrichDocument) };
	}
	if (data.document && Array.isArray(data.document.corrections)) {
		return { ...data, document: enrichDocument(data.document) };
	}
	if (Array.isArray(data.plans)) {
		return {
			...data,
			plans: data.plans.map((p) => (p.document ? { ...p, document: enrichDocument(p.document) } : p)),
		};
	}
	return data;
}

/** Recursively enrich every JSON file under a synthetic test API directory, including income/*.json. */
export async function enrichApiDir(
	apiDir,
	{ generateIncome = true, topicsFile = null, instanceFile = null, state = null } = {},
) {
	async function walk(dir) {
		const entries = await readdir(dir, { withFileTypes: true });
		for (const entry of entries) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				await walk(full);
			} else if (entry.isFile() && entry.name.endsWith(".json")) {
				const raw = await readFile(full, "utf8");
				const parsed = JSON.parse(raw);
				const enriched = enrichPayload(parsed);
				const next = `${JSON.stringify(enriched, null, "\t")}\n`;
				if (next !== raw) {
					await writeFile(full, next, "utf8");
				}
			}
		}
	}
	await walk(apiDir);
	if (generateIncome && GEN_FIXTURE_INCOME) {
		const pythonBin = VENV_PYTHON ?? "python3";
		const args = [GEN_FIXTURE_INCOME];
		if (topicsFile) args.push("--topics-file", topicsFile);
		if (instanceFile) {
			args.push("--instance-file", instanceFile);
		} else if (state) {
			args.push("--state", state);
		} else if (!existsSync(path.join(path.dirname(apiDir), "instance.toml"))) {
			args.push("--state", "SH");
		}
		args.push(apiDir);
		execFileSync(pythonBin, args, { stdio: "pipe" });
	}
}
