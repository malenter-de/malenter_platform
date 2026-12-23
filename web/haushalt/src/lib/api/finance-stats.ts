// Data client for the official finance-statistics read API's frozen answers (`finanzstatistik`).
// Delegates frozen JSON loading, ARS checks and manifest reading to ./frozen.ts.

import { readFile } from "node:fs/promises";
import path from "node:path";
import type { ReleaseManifest } from "./client.ts";
import type { components, operations } from "./finance-stats-schema";
import { assertArs, createOptionalAreaClient } from "./frozen.ts";

export type FinanceStatsArea = components["schemas"]["Area"];
export type FinanceStatsAreaList =
	operations["listFinanceStatsAreas"]["responses"]["200"]["content"]["application/json"];
export type FinanceStats = operations["getFinanceStats"]["responses"]["200"]["content"]["application/json"];
export type FinanceIndicatorSeries = components["schemas"]["FinanceIndicatorSeries"];
export type FinanceIndicatorUnit = FinanceIndicatorSeries["unit"];
export type FinanceSeriesBreak = components["schemas"]["SeriesBreak"];
export type FiscalYearValue = components["schemas"]["FiscalYearValue"];
export type FinanceStatsRelease = components["schemas"]["Release"];
export type FinanceStatsSource = components["schemas"]["Source"];

/** One publisher file address (`official_url`) read from `indicators.csv` beside the frozen API answers. */
export interface FinanceStatsSourceFile {
	url: string;
	years: number[];
}

const FINANCE_STATS_RELEASE_FILE_ORDER = [
	"indicators.csv",
	"indicators.parquet",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

const financeStatsClient = createOptionalAreaClient<FinanceStatsAreaList, FinanceStats>({
	envVar: "FINANZSTATISTIK_API_DIR",
	jsonLabel: "finance-statistics",
	datasetTitle: "Finance-statistics",
	listPath: "/v1/finance-stats",
	fileOrder: FINANCE_STATS_RELEASE_FILE_ORDER,
});

/** Resolve the optional frozen-API directory from FINANZSTATISTIK_API_DIR, or null when unset. */
export function resolveFinanceStatsApiDir(): string | null {
	return financeStatsClient.resolveApiDir();
}

/** List every area in the finance-statistics release, or null when FINANZSTATISTIK_API_DIR is unset. */
export async function listFinanceStatsAreas(): Promise<FinanceStatsAreaList | null> {
	return financeStatsClient.listAreas();
}

/**
 * Read one area's official finance-statistics indicators.
 * Returns null when FINANZSTATISTIK_API_DIR is unset; throws an error naming the
 * requested area when FINANZSTATISTIK_API_DIR is set but lacks that area.
 */
export async function getFinanceStats(ars: string, areaName?: string): Promise<FinanceStats | null> {
	return financeStatsClient.getArea(ars, areaName);
}

/**
 * Read `manifest.json` from the finance-statistics release directory beside
 * FINANZSTATISTIK_API_DIR when present, returning null when unset or absent.
 */
export async function readFinanceStatsReleaseManifest(): Promise<ReleaseManifest | null> {
	return financeStatsClient.readReleaseManifest();
}

/**
 * Return the ordered list of top-level files deployed for the finance-statistics
 * release. Reads `manifest.json` beside FINANZSTATISTIK_API_DIR and never invents
 * file names when unset or when no manifest is present.
 */
export async function getFinanceStatsReleaseFileList(): Promise<string[]> {
	return financeStatsClient.getReleaseFileList();
}

function parseCsvLine(line: string): string[] {
	const fields: string[] = [];
	let current = "";
	let inQuotes = false;
	for (let i = 0; i < line.length; i++) {
		const ch = line[i];
		if (inQuotes) {
			if (ch === '"') {
				if (line[i + 1] === '"') {
					current += '"';
					i++;
				} else {
					inQuotes = false;
				}
			} else {
				current += ch;
			}
		} else if (ch === '"') {
			inQuotes = true;
		} else if (ch === ",") {
			fields.push(current);
			current = "";
		} else {
			current += ch;
		}
	}
	fields.push(current);
	return fields;
}

/**
 * Collect the publisher's own file addresses (`official_url`) per `source_key`
 * for `ars` from `indicators.csv` beside FINANZSTATISTIK_API_DIR. Fails loudly
 * when a release directory (carrying `manifest.json`) lacks a readable
 * `indicators.csv` or when the CSV omits required columns; warns when a bare
 * API-only directory (without `manifest.json`) omits `indicators.csv`.
 */
export async function getFinanceStatsSourceFiles(ars: string): Promise<Map<string, FinanceStatsSourceFile[]>> {
	assertArs(ars);
	const result = new Map<string, FinanceStatsSourceFile[]>();
	const apiDir = resolveFinanceStatsApiDir();
	if (!apiDir) return result;
	const csvPath = path.join(path.dirname(apiDir), "indicators.csv");
	let raw: string;
	try {
		raw = await readFile(csvPath, "utf8");
	} catch (err) {
		const manifest = await readFinanceStatsReleaseManifest();
		if (manifest !== null) {
			const reason = err instanceof Error ? err.message : String(err);
			throw new Error(
				`Finance-statistics release at "${path.dirname(apiDir)}" is missing readable indicators.csv at "${csvPath}" (${reason}).`,
			);
		}
		console.warn(
			`[finance-stats] indicators.csv not found beside bare API directory "${apiDir}" (${csvPath}); falling back to publisher addresses.`,
		);
		return result;
	}
	const lines = raw.replace(/^\uFEFF/, "").split(/\r?\n/);
	if (lines.length < 2) {
		throw new Error(`Finance-statistics CSV "${csvPath}" is empty or missing data rows.`);
	}
	const header = parseCsvLine(lines[0]);
	const arsIdx = header.indexOf("ars");
	const yearIdx = header.indexOf("fiscal_year");
	const sourceKeyIdx = header.indexOf("source_key");
	const urlIdx = header.indexOf("official_url");
	const missingCols = [
		...(arsIdx === -1 ? ["ars"] : []),
		...(sourceKeyIdx === -1 ? ["source_key"] : []),
		...(urlIdx === -1 ? ["official_url"] : []),
	];
	if (missingCols.length > 0) {
		throw new Error(`Finance-statistics CSV "${csvPath}" is missing required column(s): ${missingCols.join(", ")}.`);
	}

	const bySource = new Map<string, Map<string, Set<number>>>();
	for (let i = 1; i < lines.length; i++) {
		const line = lines[i];
		if (!line.trim()) continue;
		const cols = parseCsvLine(line);
		if (cols[arsIdx] !== ars) continue;
		const sourceKey = cols[sourceKeyIdx]?.trim();
		const url = cols[urlIdx]?.trim();
		if (!sourceKey || !url) continue;
		let urlMap = bySource.get(sourceKey);
		if (!urlMap) {
			urlMap = new Map<string, Set<number>>();
			bySource.set(sourceKey, urlMap);
		}
		let years = urlMap.get(url);
		if (!years) {
			years = new Set<number>();
			urlMap.set(url, years);
		}
		if (yearIdx !== -1) {
			const yr = Number.parseInt(cols[yearIdx] ?? "", 10);
			if (Number.isFinite(yr)) years.add(yr);
		}
	}

	for (const [sourceKey, urlMap] of bySource.entries()) {
		const entries: FinanceStatsSourceFile[] = [...urlMap.entries()]
			.map(([url, yearsSet]) => ({
				url,
				years: [...yearsSet].sort((a, b) => a - b),
			}))
			.sort((a, b) => {
				const aMax = a.years[a.years.length - 1] ?? 0;
				const bMax = b.years[b.years.length - 1] ?? 0;
				return bMax - aMax || a.url.localeCompare(b.url);
			});
		result.set(sourceKey, entries);
	}
	return result;
}
