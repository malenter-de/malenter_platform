// Shared test helper attaching statutory SH model-form metadata (block, total,
// plain_de, plain_en, slug_de, slug_en) to synthetic kinds, table lines,
// corrections, and temporary API fixture directories.
// Reads the generated ./row-meta.json produced from
// packages/budget_pdf/src/budget_pdf/state_forms.py by
// web/haushalt/scripts/gen-row-meta.py (verified by the Form Rows gate stage).

import { readFileSync } from "node:fs";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

const GENERATED = JSON.parse(readFileSync(new URL("./row-meta.json", import.meta.url), "utf8"));

export const PARTIAL_RESULT_META = GENERATED.partial_result;
export const PARTIAL_RESULT_27_META = GENERATED.partial_result_27;
export const OVERALL_RESULT_META = GENERATED.overall_result;
export const FINANCIAL_META = GENERATED.financial;

function inferMeta(row, { statement = "result", overall = false, feeds = null, total = false, label = "" } = {}) {
	if (statement === "financial") {
		if (FINANCIAL_META[row]) return FINANCIAL_META[row];
		if (feeds === 9)
			return {
				block: "operating_in",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 16)
			return {
				block: "operating_out",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 26)
			return {
				block: "investing_in",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 34)
			return {
				block: "investing_out",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		if (feeds === 43)
			return {
				block: "financing",
				total: false,
				plain_de: label || `Zeile ${row}`,
				plain_en: label || `Row ${row}`,
				slug_de: `zeile-${row}`,
				slug_en: `row-${row}`,
			};
		return {
			block: "investing_out",
			total: Boolean(total),
			plain_de: label || `Zeile ${row}`,
			plain_en: label || `Row ${row}`,
			slug_de: `zeile-${row}`,
			slug_en: `row-${row}`,
		};
	}
	const table = overall ? OVERALL_RESULT_META : PARTIAL_RESULT_META;
	if (table[row]) return table[row];
	let block = "ordinary_expenses";
	if (feeds === 10) block = "ordinary_income";
	else if (feeds === 17 || feeds === 18) block = "ordinary_expenses";
	else if (feeds === 21 || feeds === 22) block = "financial";
	else if (feeds === 26) block = "internal";
	return {
		block,
		total: Boolean(total),
		plain_de: null,
		plain_en: null,
		slug_de: null,
		slug_en: null,
	};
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
	const meta = inferMeta(kind.row, { ...opts, feeds: kind.feeds, total: false, label: kind.label });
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

export function enrichLine(line, statement = "result", overall = false) {
	if (line.block && line.plain_de && line.plain_en && line.slug_de && line.slug_en) {
		return line;
	}
	const meta = inferMeta(line.row, { statement, overall, total: line.total, label: line.label });
	return {
		...line,
		block: line.block ?? meta.block,
		plain_de: line.plain_de ?? meta.plain_de,
		plain_en: line.plain_en ?? meta.plain_en,
		slug_de: line.slug_de ?? meta.slug_de,
		slug_en: line.slug_en ?? meta.slug_en,
	};
}

export function enrichCorrection(corr, overall = false) {
	if (corr.kind !== "amend" || corr.row === null || corr.row === undefined) {
		return corr;
	}
	if (corr.block && typeof corr.total === "boolean") {
		return corr;
	}
	const isOverall = overall || corr.unit?.is_whole_budget === true;
	const meta = inferMeta(corr.row, {
		statement: corr.statement ?? "result",
		overall: isOverall,
		label: corr.label ?? "",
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
		out.kinds = node.kinds.map((k) => enrichKind(k, { statement: "result" }));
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
	const isOverall = detail.unit?.is_whole_budget === true;
	return {
		...detail,
		document: detail.document ? enrichDocument(detail.document) : detail.document,
		tables: Array.isArray(detail.tables)
			? detail.tables.map((t) => ({
					...t,
					lines: Array.isArray(t.lines) ? t.lines.map((l) => enrichLine(l, t.statement, isOverall)) : t.lines,
				}))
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

/** Recursively enrich every JSON file under a synthetic test API directory. */
export async function enrichApiDir(apiDir) {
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
}
