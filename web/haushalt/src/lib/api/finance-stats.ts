// Data client for the official finance-statistics read API's frozen answers (`finanzstatistik`).
// Reads JSON files under FINANZSTATISTIK_API_DIR at each operation's path + ".json".
// Returns null when FINANZSTATISTIK_API_DIR is unset; fails naming the requested
// area when FINANZSTATISTIK_API_DIR is set to a folder that lacks the area.

import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import type { ReleaseManifest, ReleaseManifestFile } from "./client.ts";
import type { components, operations } from "./finance-stats-schema";

export type FinanceStatsArea = components["schemas"]["Area"];
export type FinanceStatsAreaList =
	operations["listFinanceStatsAreas"]["responses"]["200"]["content"]["application/json"];
export type FinanceStats = operations["getFinanceStats"]["responses"]["200"]["content"]["application/json"];
export type FinanceIndicatorSeries = components["schemas"]["FinanceIndicatorSeries"];
export type FinanceIndicatorUnit = FinanceIndicatorSeries["unit"];
export type FiscalYearValue = components["schemas"]["FiscalYearValue"];
export type FinanceStatsRelease = components["schemas"]["Release"];
export type FinanceStatsSource = components["schemas"]["Source"];

/** One publisher file address (`official_url`) read from `indicators.csv` beside the frozen API answers. */
export interface FinanceStatsSourceFile {
	url: string;
	years: number[];
}

const ARS_PATTERN = /^[0-9]{12}$/;

const FINANCE_STATS_RELEASE_FILE_ORDER = [
	"indicators.csv",
	"indicators.parquet",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

function assertArs(ars: string): void {
	if (!ARS_PATTERN.test(ars)) {
		throw new Error(`Invalid ARS "${ars}": expected a 12-digit regional key.`);
	}
}

/** Resolve the optional frozen-API directory from FINANZSTATISTIK_API_DIR, or null when unset. */
export function resolveFinanceStatsApiDir(): string | null {
	const raw = process.env.FINANZSTATISTIK_API_DIR;
	if (!raw || raw.trim() === "") {
		return null;
	}
	return path.resolve(raw.trim());
}

async function readFinanceStatsFrozenJson<T>(apiDir: string, operationPath: string): Promise<T> {
	const relativeFile = `${operationPath.replace(/^\/+/, "")}.json`;
	const filePath = path.join(apiDir, relativeFile);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		throw new Error(
			`Failed to read frozen finance-statistics API answer at "${filePath}" (FINANZSTATISTIK_API_DIR="${apiDir}").`,
			{
				cause: error,
			},
		);
	}
	try {
		return JSON.parse(content) as T;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen finance-statistics API answer at "${filePath}".`, { cause: error });
	}
}

/** List every area in the finance-statistics release, or null when FINANZSTATISTIK_API_DIR is unset. */
export async function listFinanceStatsAreas(): Promise<FinanceStatsAreaList | null> {
	const apiDir = resolveFinanceStatsApiDir();
	if (!apiDir) return null;
	return readFinanceStatsFrozenJson<FinanceStatsAreaList>(apiDir, "/v1/finance-stats");
}

function formatAreaLabel(ars: string, areaName?: string): string {
	return areaName ? `${ars} (${areaName})` : ars;
}

function formatAvailableFinanceStatsAreas(list: FinanceStatsAreaList): string {
	if (list.areas.length === 0) return "(none)";
	return list.areas.map((entry) => `${entry.ars} (${entry.name})`).join(", ");
}

/**
 * Read one area's official finance-statistics indicators.
 * Returns null when FINANZSTATISTIK_API_DIR is unset; throws an error naming the
 * requested area when FINANZSTATISTIK_API_DIR is set but lacks that area.
 */
export async function getFinanceStats(ars: string, areaName?: string): Promise<FinanceStats | null> {
	assertArs(ars);
	const apiDir = resolveFinanceStatsApiDir();
	if (!apiDir) return null;

	const areaList = await readFinanceStatsFrozenJson<FinanceStatsAreaList>(apiDir, "/v1/finance-stats");
	const listed = areaList.areas.find((entry) => entry.ars === ars);
	if (!listed) {
		throw new Error(
			`Finance-statistics release at "${apiDir}" does not contain area ${formatAreaLabel(ars, areaName)}. Available areas: ${formatAvailableFinanceStatsAreas(areaList)}.`,
		);
	}

	try {
		return await readFinanceStatsFrozenJson<FinanceStats>(apiDir, `/v1/finance-stats/${ars}`);
	} catch (error) {
		throw new Error(
			`Finance-statistics release at "${apiDir}" is missing /v1/finance-stats/${ars}.json for area ${formatAreaLabel(ars, areaName ?? listed.name)}.`,
			{ cause: error },
		);
	}
}

/**
 * Read `manifest.json` from the finance-statistics release directory beside
 * FINANZSTATISTIK_API_DIR when present, returning null when unset or absent.
 */
export async function readFinanceStatsReleaseManifest(): Promise<ReleaseManifest | null> {
	const apiDir = resolveFinanceStatsApiDir();
	if (!apiDir) return null;
	const manifestPath = path.join(path.dirname(apiDir), "manifest.json");
	let raw: string;
	try {
		raw = await readFile(manifestPath, "utf8");
	} catch {
		return null;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return null;
	}
	if (typeof parsed !== "object" || parsed === null || !Array.isArray((parsed as { files?: unknown }).files)) {
		return null;
	}
	const files: ReleaseManifestFile[] = [];
	for (const entry of (parsed as { files: unknown[] }).files) {
		if (typeof entry === "object" && entry !== null && typeof (entry as { path?: unknown }).path === "string") {
			const item = entry as { path: string; bytes?: unknown; sha256?: unknown };
			files.push({
				path: item.path,
				bytes: typeof item.bytes === "number" ? item.bytes : undefined,
				sha256: typeof item.sha256 === "string" ? item.sha256 : undefined,
			});
		}
	}
	return { files };
}

/**
 * Return the ordered list of top-level files deployed for the finance-statistics
 * release. Reads `manifest.json` beside FINANZSTATISTIK_API_DIR and never invents
 * file names when unset or when no manifest is present.
 */
export async function getFinanceStatsReleaseFileList(): Promise<string[]> {
	const manifest = await readFinanceStatsReleaseManifest();
	if (!manifest) return [];
	return [...new Set([...manifest.files.map((f) => f.path).filter((p) => !p.includes("/")), "manifest.json"])].sort(
		(a, b) => {
			const ia = FINANCE_STATS_RELEASE_FILE_ORDER.indexOf(a);
			const ib = FINANCE_STATS_RELEASE_FILE_ORDER.indexOf(b);
			if (ia !== -1 && ib !== -1) return ia - ib;
			if (ia !== -1) return -1;
			if (ib !== -1) return 1;
			return a.localeCompare(b);
		},
	);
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
