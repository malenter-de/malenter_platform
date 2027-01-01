// Data client for the official finance-statistics read API's frozen answers (`finanzstatistik`).
// Delegates frozen JSON loading, ARS checks and manifest reading to web-shared/frozen.

import { createOptionalAreaClient } from "web-shared/frozen";
import type { ReleaseManifest } from "./client.ts";
import type { components, operations } from "./finance-stats-schema";

export type FinanceStatsArea = components["schemas"]["Area"];
export type FinanceStatsAreaList =
	operations["listFinanceStatsAreas"]["responses"]["200"]["content"]["application/json"];
export type FinanceStats = operations["getFinanceStats"]["responses"]["200"]["content"]["application/json"];
export type FinanceIndicatorSeries = components["schemas"]["FinanceIndicatorSeries"];
export type FinanceSeriesSummary = components["schemas"]["SeriesSummary"];
export type FinanceIndicatorUnit = FinanceIndicatorSeries["unit"];
export type FinanceSeriesBreak = components["schemas"]["SeriesBreak"];
export type FiscalYearValue = components["schemas"]["FiscalYearValue"];
export type FinanceStatsRelease = components["schemas"]["Release"];
export type FinanceStatsSource = components["schemas"]["Source"];
export type FinanceStatsSourceFile = components["schemas"]["SourceFile"];
export type FinanceStatsHistory = components["schemas"]["FinanceStatsHistory"];
export type FinanceStatsHistoryCheck = components["schemas"]["FinanceStatsHistoryCheck"];
export type FinanceUnbrokenTail = components["schemas"]["UnbrokenTail"];
export type FinanceStepChange = components["schemas"]["StepChange"];
export type FinanceCombinedTaxRateSeries = components["schemas"]["CombinedTaxRateSeries"];
export type FinanceTaxRatesHistory = components["schemas"]["TaxRatesHistory"];
export type FinanceDebtHistoryMeta = components["schemas"]["DebtHistoryMeta"];
export type FinanceTaxesHistoryMeta = components["schemas"]["TaxesHistoryMeta"];
export type FinanceDistrictStateHistoryMeta = components["schemas"]["DistrictStateHistoryMeta"];

export const FINANCE_STATS_REFREEZE_HINT =
	"Release and freeze again with `just finance-stats-release` and `just finance-stats-freeze` (published.finanzstatistik_history_check).";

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
 * requested area when FINANZSTATISTIK_API_DIR is set but lacks that area or
 * when the frozen answer predates `history.check`.
 */
export async function getFinanceStats(ars: string, areaName?: string): Promise<FinanceStats | null> {
	const data = await financeStatsClient.getArea(ars, areaName);
	if (data === null) return null;
	if (data.history?.check?.status !== "ok") {
		throw new Error(
			`Frozen finance-statistics answer for ${ars} is missing a verified history.check. ${FINANCE_STATS_REFREEZE_HINT}`,
		);
	}
	if (Array.isArray(data.indicators) && data.indicators.length > 0) {
		for (const src of data.sources ?? []) {
			const hasValidFiles =
				Array.isArray(src.files) &&
				src.files.length > 0 &&
				src.files.every((f) => typeof f?.official_url === "string" && f.official_url.trim().length > 0);
			if (!hasValidFiles) {
				throw new Error(
					`Frozen finance-statistics answer for ${ars} is missing sources[].files for source ${src.key}. ${FINANCE_STATS_REFREEZE_HINT}`,
				);
			}
		}
	}
	return data;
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
