// Pure view-model builder and data loader for the year-end cash balance
// ("Kassenbestand", rows 44–48 of the overall financial statement) on
// `/verlauf/` (`/en/trend/`), `/fragen/`, and assistant briefs.
// Strictly obeys the API's `cash_check` (`status`, `columns[].comparable`,
// `basis`, `breaks`) and column `unfilled` flags: never invents figures or
// connects across breaks or across `original_plan` stretches.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { cashHistoryCsvFileName, dataDocumentRoute, tableCsvDataHref } from "../i18n/routes.ts";
import {
	type AnnualAccounts,
	type Budget,
	type CashCheck,
	type CashCheckColumn,
	getAccounts,
	getLens,
	getPlan,
	getUnit,
	type LensId,
	type Node,
	type Plan,
	type UnitDetail,
} from "./api/index.ts";
import { formatEuroExact, formatEuroPlain, formatEuroShort, formatOrdinal } from "./format.ts";
import {
	CASH_SLUG_CHANGE,
	CASH_SLUG_CLOSING,
	CASH_SLUG_OPENING,
	CASH_SLUG_OTHER_IN,
	CASH_SLUG_OTHER_OUT,
} from "./row-blocks.ts";
import { getLatestSupplement } from "./supplements.ts";
import { fill } from "./text.ts";

export type CashSeriesKind = "accounts" | "provisional" | "plan" | "original_plan";

export interface CashPoint {
	year: number;
	value: number;
	displayShort: string;
	displayExact: string;
	seriesKind: CashSeriesKind;
	statusLabel: string;
	docSha256: string;
	docLabel: string;
	markAlt: string;
	breakBefore: boolean;
}

export interface CashTableRow {
	year: number;
	seriesKind: CashSeriesKind;
	statusLabel: string;
	docSha256: string;
	docHref: string;
	docLabel: string;
	row44: number | null;
	row45: number | null;
	row46: number | null;
	row47: number | null;
	row48: number | null;
	row44Text: string | null;
	row45Text: string | null;
	row46Text: string | null;
	row47Text: string | null;
	row48Text: string | null;
	note: string | null;
}

export interface CashNonComparableNote {
	docSha256: string;
	docLabel: string;
	docHref: string;
	text: string;
}

export interface CashBreakNote {
	number: number;
	fromYear: number;
	toYear: number;
	kind: string;
	docSha256: string;
	text: string;
}

export interface CashChartYTick {
	value: number;
	label: string;
}

export interface CashChartSeries {
	id: CashSeriesKind;
	label: string;
	points: CashPoint[];
}

export interface CashChartModel {
	captionTitle: string;
	altSentence: string;
	years: number[];
	yMin: number;
	yMax: number;
	yTicks: CashChartYTick[];
	hasZeroBaseline: boolean;
	hasNegativeValues: boolean;
	series: CashChartSeries[];
	breakYears: number[];
	breaks: CashBreakNote[];
	legendAccounts: string;
	legendProvisional: string;
	legendPlanInForce: string;
	legendOriginalPlan: string;
	legendZeroLine: string;
}

export interface CashSourceItem {
	label: string;
	href: string;
	sha256: string;
}

export interface CashHistoryModel {
	heading: string;
	answerSentence: string;
	latestAccountsPoint: CashPoint | null;
	latestPlanPoint: CashPoint | null;
	hasNegativePlannedBalance: boolean;
	negativePlanNote: string | null;
	hasOriginalPlanStretch: boolean;
	hasAccountsMissingDetailRows: boolean;
	chart: CashChartModel;
	tableSummary: string;
	tableCaption: string;
	tableRegionLabel: string;
	rows: CashTableRow[];
	breaks: CashBreakNote[];
	nonComparableNotes: CashNonComparableNote[];
	sources: CashSourceItem[];
	csvHref: string;
	csvFileName: string;
}

export interface CashHistoryInputs {
	budget: Budget;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	plansByYear: ReadonlyMap<number, Plan>;
	wholeBudgetUnitsByPlanYear: ReadonlyMap<number, UnitDetail>;
}

/**
 * Dynamically find the whole-budget unit slug for a plan year by inspecting
 * `node.unit?.is_whole_budget === true` across its lenses — never hardcodes a slug.
 */
/** Find the whole-budget unit node in a lens node list by API `is_whole_budget`. */
export function findWholeBudgetNode(nodes: readonly Node[]): Node | null {
	for (const node of nodes) {
		if (node.unit?.is_whole_budget === true) return node;
	}
	return null;
}

export async function findWholeBudgetSlugForPlan(
	ars: string,
	planYear: number,
	lenses?: readonly LensId[],
): Promise<string | null> {
	const resolvedLenses = lenses ?? (await getPlan(ars, planYear)).lenses;
	// Prefer department lens first because the whole-budget unit typically sits at its root.
	const ordered: LensId[] = resolvedLenses.includes("department")
		? ["department", ...resolvedLenses.filter((l) => l !== "department")]
		: [...resolvedLenses];
	for (const lens of ordered) {
		const tree = await getLens(ars, planYear, lens);
		const found = findWholeBudgetNode(tree.nodes);
		if (found?.unit?.slug) return found.unit.slug;
	}
	return null;
}

/** Load all released accounts, plans and whole-budget unit tables needed for the cash history model. */
export async function loadCashHistoryInputs(ars: string, budget: Budget): Promise<CashHistoryInputs> {
	const accountsYears = [
		...new Set((budget.years ?? []).filter((y) => y.accounts != null).map((y) => y.fiscal_year)),
	].sort((a, b) => a - b);

	const planYears = [...new Set(budget.plans.map((p) => p.plan_year))].sort((a, b) => a - b);

	const [accountsEntries, planEntries] = await Promise.all([
		Promise.all(
			accountsYears.map(async (yr) => {
				const acc = await getAccounts(ars, yr);
				return [yr, acc] as const;
			}),
		),
		Promise.all(
			planYears.map(async (py) => {
				const plan = await getPlan(ars, py);
				return [py, plan] as const;
			}),
		),
	]);

	const wholeUnitEntries = await Promise.all(
		planEntries.map(async ([py, plan]) => {
			const slug = await findWholeBudgetSlugForPlan(ars, py, plan.lenses);
			if (!slug) return null;
			const unit = await getUnit(ars, py, slug);
			return [py, unit] as const;
		}),
	);

	return {
		budget,
		accountsByYear: new Map(accountsEntries),
		plansByYear: new Map(planEntries),
		wholeBudgetUnitsByPlanYear: new Map(wholeUnitEntries.filter((e): e is readonly [number, UnitDetail] => e !== null)),
	};
}

function escapeCsvCell(value: string): string {
	return /[",\r\n]/.test(value) ? `"${value.replaceAll('"', '""')}"` : value;
}

function formatPlanDocLabel(plan: Plan, locale: Locale): string {
	const t = copy[locale];
	const latestSupp = getLatestSupplement(plan.supplements);
	const base = `${t.documentKinds.budget_plan} ${plan.document.plan_year}`;
	if (!latestSupp) return base;
	const ordinal = formatOrdinal(latestSupp.number, locale);
	return `${base} (${fill(t.supplements.shortTag, { ordinal })})`;
}

function formatPlanStatusLabel(plan: Plan, basis: CashCheckColumn["basis"], locale: Locale): string {
	const c = copy[locale].cash;
	const planYear = plan.document.plan_year;
	if (basis === "original_plan") {
		return fill(c.statusOriginalPlan, { planYear });
	}
	const latestSupp = getLatestSupplement(plan.supplements);
	if (latestSupp) {
		return fill(c.statusPlanSupp, { planYear, ordinal: formatOrdinal(latestSupp.number, locale) });
	}
	return fill(c.statusPlan, { planYear });
}

interface CashRows44To48 {
	row44: number | null;
	row45: number | null;
	row46: number | null;
	row47: number | null;
	row48: number | null;
}

function extractCashRowsFromUnit(unit: UnitDetail | undefined, colCheck: CashCheckColumn): CashRows44To48 {
	const out: CashRows44To48 = {
		row44: null,
		row45: colCheck.opening_eur,
		row46: null,
		row47: null,
		row48: colCheck.closing_eur,
	};
	if (!unit) return out;
	const finTable = unit.tables.find((tbl) => tbl.statement === "financial");
	if (!finTable) return out;
	const colIdx = finTable.columns.findIndex(
		(col) => col.fiscal_year === colCheck.fiscal_year && col.role === colCheck.role,
	);
	if (colIdx < 0) return out;
	for (const line of finTable.lines) {
		if (line.item !== null || line.block !== "cash") continue;
		const val = line.amounts[colIdx] ?? null;
		if (line.slug_en === CASH_SLUG_CHANGE) out.row44 = val;
		else if (line.slug_en === CASH_SLUG_OPENING && val !== null) out.row45 = val;
		else if (line.slug_en === CASH_SLUG_OTHER_OUT) out.row46 = val;
		else if (line.slug_en === CASH_SLUG_OTHER_IN) out.row47 = val;
		else if (line.slug_en === CASH_SLUG_CLOSING && val !== null) out.row48 = val;
	}
	return out;
}

function extractCashRowsFromAccounts(acc: AnnualAccounts, colCheck: CashCheckColumn): CashRows44To48 {
	const out: CashRows44To48 = {
		row44: null,
		row45: colCheck.opening_eur,
		row46: null,
		row47: null,
		row48: colCheck.closing_eur,
	};
	const colIdx = acc.columns.findIndex(
		(col) => col.column === colCheck.column || (col.fiscal_year === colCheck.fiscal_year && col.role === colCheck.role),
	);
	if (colIdx < 0) return out;
	for (const line of acc.financial) {
		if (line.block !== "cash") continue;
		const val = line.amounts[colIdx] ?? null;
		if (line.slug_en === CASH_SLUG_CHANGE) out.row44 = val;
		else if (line.slug_en === CASH_SLUG_OPENING && val !== null) out.row45 = val;
		else if (line.slug_en === CASH_SLUG_OTHER_OUT) out.row46 = val;
		else if (line.slug_en === CASH_SLUG_OTHER_IN) out.row47 = val;
		else if (line.slug_en === CASH_SLUG_CLOSING && val !== null) out.row48 = val;
	}
	return out;
}

function isAccountsColumnUnfilled(acc: AnnualAccounts, colCheck: CashCheckColumn): boolean {
	const col = acc.columns.find(
		(c) => c.column === colCheck.column || (c.fiscal_year === colCheck.fiscal_year && c.role === colCheck.role),
	);
	if (col?.unfilled === true) return true;
	const check = acc.checks.column_checks?.find(
		(c) => c.column === colCheck.column || (c.fiscal_year === colCheck.fiscal_year && c.role === colCheck.role),
	);
	if (check && !check.filled) return true;
	return false;
}

function computeNiceYTicks(
	minVal: number,
	maxVal: number,
	locale: Locale,
): { yMin: number; yMax: number; ticks: CashChartYTick[] } {
	const lo = Math.min(0, minVal);
	const hi = Math.max(0, maxVal);
	const span = hi - lo || 1_000_000;
	const rawStep = span / 4;
	const mag = 10 ** Math.floor(Math.log10(rawStep));
	const norm = rawStep / mag;
	const step = (norm <= 1 ? 1 : norm <= 2 ? 2 : norm <= 5 ? 5 : 10) * mag;
	const yMin = lo < 0 ? Math.floor(lo / step) * step : 0;
	const yMax = hi > 0 ? Math.ceil(hi / step) * step : 0;

	const values: number[] = [];
	for (let v = yMin; v <= yMax + step * 0.01; v += step) {
		const rounded = Math.round(v);
		if (!values.includes(rounded)) values.push(rounded);
	}
	if (!values.includes(0)) {
		values.push(0);
		values.sort((a, b) => a - b);
	}
	return {
		yMin,
		yMax: yMax === yMin ? yMin + step : yMax,
		ticks: values.map((v) => ({ value: v, label: formatEuroShort(v, locale) })),
	};
}

function buildNonComparableNote(
	docSha256: string,
	docLabel: string,
	cashCheck: CashCheck,
	locale: Locale,
): CashNonComparableNote {
	const c = copy[locale].cash;
	const tpl = cashCheck.opening_unpopulated ? c.noteNonComparableUnpopulated : c.noteNonComparableGeneric;
	return {
		docSha256,
		docLabel,
		docHref: dataDocumentRoute(locale, docSha256),
		text: fill(tpl, { docLabel }),
	};
}

/** Build the pure year-end cash view model from released accounts, plans and whole-budget tables. */
export function prepareCashHistoryModel(inputs: CashHistoryInputs, locale: Locale): CashHistoryModel | null {
	const t = copy[locale];
	const c = t.cash;

	const accountsRows: CashTableRow[] = [];
	const accountsPoints: CashPoint[] = [];
	const nonComparableNotes: CashNonComparableNote[] = [];
	const sourcesBySha = new Map<string, CashSourceItem>();

	const addSource = (sha256: string, label: string) => {
		if (!sourcesBySha.has(sha256)) {
			sourcesBySha.set(sha256, { sha256, label, href: dataDocumentRoute(locale, sha256) });
		}
	};

	// 1. Annual accounts (ascending by fiscal year). Only comparable, filled columns are drawn or printed.
	const sortedAccounts = [...inputs.accountsByYear.values()].sort((a, b) => a.fiscal_year - b.fiscal_year);
	const accountsByClosingYear = new Map<number, { acc: AnnualAccounts; col: CashCheckColumn }>();
	const rawBreaks: {
		fromYear: number;
		toYear: number;
		prevClosingEur: number;
		nextOpeningEur: number;
		kind: string;
		docSha256: string;
		docLabel: string;
		fromAccounts: boolean;
	}[] = [];

	for (const acc of sortedAccounts) {
		const cc = acc.cash_check;
		if (!cc || cc.status === "absent") continue;
		const docLabel = `${t.documentKinds.annual_accounts} ${acc.fiscal_year}`;
		if (cc.status === "not_comparable") {
			nonComparableNotes.push(buildNonComparableNote(acc.document.sha256, docLabel, cc, locale));
			continue;
		}
		for (const colCheck of cc.columns) {
			if (colCheck.fiscal_year === null) continue;
			if (isAccountsColumnUnfilled(acc, colCheck)) continue;
			if (!colCheck.comparable) continue;
			if (colCheck.closing_eur === null) continue;
			// Prefer a year's own annual accounts over a later year's prior-year column.
			if (colCheck.fiscal_year === acc.fiscal_year || !accountsByClosingYear.has(colCheck.fiscal_year)) {
				accountsByClosingYear.set(colCheck.fiscal_year, { acc, col: colCheck });
			}
		}
		for (const brk of cc.breaks) {
			rawBreaks.push({
				fromYear: brk.from_year,
				toYear: brk.to_year,
				prevClosingEur: brk.prev_closing_eur,
				nextOpeningEur: brk.next_opening_eur,
				kind: brk.kind,
				docSha256: acc.document.sha256,
				docLabel,
				fromAccounts: true,
			});
		}
	}

	const sortedAccYears = [...accountsByClosingYear.keys()].sort((a, b) => a - b);

	for (const yr of sortedAccYears) {
		const entry = accountsByClosingYear.get(yr);
		if (!entry) continue;
		const { acc, col } = entry;
		if (col.closing_eur === null) continue;
		const docLabel = `${t.documentKinds.annual_accounts} ${acc.fiscal_year}`;
		addSource(acc.document.sha256, docLabel);
		const rows44 = extractCashRowsFromAccounts(acc, col);

		const displayShort = formatEuroShort(col.closing_eur, locale);
		const displayExact = formatEuroExact(col.closing_eur, locale);
		accountsPoints.push({
			year: yr,
			value: col.closing_eur,
			displayShort,
			displayExact,
			seriesKind: "accounts",
			statusLabel: c.statusAccounts,
			docSha256: acc.document.sha256,
			docLabel,
			markAlt: fill(c.pointAlt, { year: yr, status: c.statusAccounts, amount: displayExact }),
			breakBefore: false,
		});
		accountsRows.push({
			year: yr,
			seriesKind: "accounts",
			statusLabel: c.statusAccounts,
			docSha256: acc.document.sha256,
			docHref: dataDocumentRoute(locale, acc.document.sha256),
			docLabel,
			row44: rows44.row44,
			row45: rows44.row45,
			row46: rows44.row46,
			row47: rows44.row47,
			row48: rows44.row48,
			row44Text: rows44.row44 !== null ? formatEuroPlain(rows44.row44, locale) : null,
			row45Text: rows44.row45 !== null ? formatEuroPlain(rows44.row45, locale) : null,
			row46Text: rows44.row46 !== null ? formatEuroPlain(rows44.row46, locale) : null,
			row47Text: rows44.row47 !== null ? formatEuroPlain(rows44.row47, locale) : null,
			row48Text: rows44.row48 !== null ? formatEuroPlain(rows44.row48, locale) : null,
			note: null,
		});
	}

	const maxAccountsYear = sortedAccYears.length > 0 ? sortedAccYears[sortedAccYears.length - 1] : -Infinity;

	// 2. Budget plans: record any `not_comparable` plan document in the table notes,
	//    and take later years from the newest plan with comparable cash columns.
	const sortedPlansDesc = [...inputs.plansByYear.values()].sort((a, b) => b.document.plan_year - a.document.plan_year);
	let newestComparablePlan: Plan | null = null;
	for (const plan of sortedPlansDesc) {
		const cc = plan.cash_check;
		if (!cc || cc.status === "absent") continue;
		const docLabel = formatPlanDocLabel(plan, locale);
		if (cc.status === "not_comparable") {
			nonComparableNotes.push(buildNonComparableNote(plan.document.sha256, docLabel, cc, locale));
			continue;
		}
		if (!newestComparablePlan && cc.columns.some((col) => col.comparable && col.closing_eur !== null)) {
			newestComparablePlan = plan;
		}
	}

	const provisionalPoints: CashPoint[] = [];
	const planInForcePoints: CashPoint[] = [];
	const originalPlanPoints: CashPoint[] = [];
	const planRows: CashTableRow[] = [];

	if (newestComparablePlan?.cash_check) {
		const cc = newestComparablePlan.cash_check;
		const planYear = newestComparablePlan.document.plan_year;
		const docLabel = formatPlanDocLabel(newestComparablePlan, locale);
		const wholeUnit = inputs.wholeBudgetUnitsByPlanYear.get(planYear);
		for (const brk of cc.breaks) {
			rawBreaks.push({
				fromYear: brk.from_year,
				toYear: brk.to_year,
				prevClosingEur: brk.prev_closing_eur,
				nextOpeningEur: brk.next_opening_eur,
				kind: brk.kind,
				docSha256: newestComparablePlan.document.sha256,
				docLabel,
				fromAccounts: false,
			});
		}

		const comparablePlanCols = cc.columns
			.filter(
				(col) =>
					col.fiscal_year !== null &&
					col.fiscal_year > maxAccountsYear &&
					col.comparable &&
					col.closing_eur !== null &&
					col.role !== "commitment",
			)
			.sort((a, b) => (a.fiscal_year ?? 0) - (b.fiscal_year ?? 0));

		// Deduplicate by fiscal year (prefer `plan` over `previous_plan` / `planning`).
		const byYear = new Map<number, CashCheckColumn>();
		for (const col of comparablePlanCols) {
			if (col.fiscal_year === null) continue;
			const prev = byYear.get(col.fiscal_year);
			if (!prev || col.role === "plan") {
				byYear.set(col.fiscal_year, col);
			}
		}

		for (const yr of [...byYear.keys()].sort((a, b) => a - b)) {
			const col = byYear.get(yr);
			if (!col || col.closing_eur === null) continue;
			addSource(newestComparablePlan.document.sha256, docLabel);
			const isProvisional = col.role === "actual";
			const isOrig = !isProvisional && col.basis === "original_plan";
			const seriesKind: CashSeriesKind = isProvisional ? "provisional" : isOrig ? "original_plan" : "plan";
			const statusLabel = isProvisional
				? fill(c.statusProvisional, { planYear })
				: formatPlanStatusLabel(newestComparablePlan, col.basis, locale);
			const rows44 = extractCashRowsFromUnit(wholeUnit, col);

			const displayShort = formatEuroShort(col.closing_eur, locale);
			const displayExact = formatEuroExact(col.closing_eur, locale);
			const point: CashPoint = {
				year: yr,
				value: col.closing_eur,
				displayShort,
				displayExact,
				seriesKind,
				statusLabel,
				docSha256: newestComparablePlan.document.sha256,
				docLabel,
				markAlt: fill(c.pointAlt, { year: yr, status: statusLabel, amount: displayExact }),
				breakBefore: false,
			};
			if (isProvisional) provisionalPoints.push(point);
			else if (isOrig) originalPlanPoints.push(point);
			else planInForcePoints.push(point);

			planRows.push({
				year: yr,
				seriesKind,
				statusLabel,
				docSha256: newestComparablePlan.document.sha256,
				docHref: dataDocumentRoute(locale, newestComparablePlan.document.sha256),
				docLabel,
				row44: rows44.row44,
				row45: rows44.row45,
				row46: rows44.row46,
				row47: rows44.row47,
				row48: rows44.row48,
				row44Text: rows44.row44 !== null ? formatEuroPlain(rows44.row44, locale) : null,
				row45Text: rows44.row45 !== null ? formatEuroPlain(rows44.row45, locale) : null,
				row46Text: rows44.row46 !== null ? formatEuroPlain(rows44.row46, locale) : null,
				row47Text: rows44.row47 !== null ? formatEuroPlain(rows44.row47, locale) : null,
				row48Text: rows44.row48 !== null ? formatEuroPlain(rows44.row48, locale) : null,
				note: isOrig ? c.noteOriginalPlan : null,
			});
		}
	}

	const allPoints = [...accountsPoints, ...provisionalPoints, ...planInForcePoints, ...originalPlanPoints].sort(
		(a, b) => a.year - b.year,
	);
	const allRows = [...accountsRows, ...planRows].sort((a, b) => a.year - b.year);
	if (allPoints.length === 0 && nonComparableNotes.length === 0) return null;

	const latestAccountsPoint = accountsPoints.length > 0 ? accountsPoints[accountsPoints.length - 1] : null;
	const latestProvisionalPoint = provisionalPoints.length > 0 ? provisionalPoints[provisionalPoints.length - 1] : null;
	// Prefer the newest in-force plan point for the headline answer; fall back to original_plan if no in-force plan exists.
	const latestPlanPoint =
		planInForcePoints.length > 0
			? planInForcePoints[planInForcePoints.length - 1]
			: originalPlanPoints.length > 0
				? originalPlanPoints[originalPlanPoints.length - 1]
				: null;

	let answerSentence = "";
	if (latestAccountsPoint && latestPlanPoint) {
		answerSentence = fill(c.answerAccountsAndPlan, {
			accountsYear: latestAccountsPoint.year,
			accountsAmount: latestAccountsPoint.displayShort,
			planLabel: latestPlanPoint.docLabel,
			planYear: latestPlanPoint.year,
			planAmount: latestPlanPoint.displayShort,
		});
	} else if (latestAccountsPoint) {
		answerSentence = fill(c.answerAccounts, {
			year: latestAccountsPoint.year,
			amount: latestAccountsPoint.displayShort,
		});
	} else if (latestProvisionalPoint && latestPlanPoint) {
		answerSentence = fill(c.answerProvisionalAndPlan, {
			provYear: latestProvisionalPoint.year,
			provPlanLabel: latestProvisionalPoint.docLabel,
			provAmount: latestProvisionalPoint.displayShort,
			planLabel: latestPlanPoint.docLabel,
			planYear: latestPlanPoint.year,
			planAmount: latestPlanPoint.displayShort,
		});
	} else if (latestProvisionalPoint) {
		answerSentence = fill(c.answerProvisional, {
			year: latestProvisionalPoint.year,
			planLabel: latestProvisionalPoint.docLabel,
			amount: latestProvisionalPoint.displayShort,
		});
	} else if (latestPlanPoint) {
		answerSentence = fill(c.answerPlanOnly, {
			planLabel: latestPlanPoint.docLabel,
			planYear: latestPlanPoint.year,
			planAmount: latestPlanPoint.displayShort,
		});
	}

	// R4: when the comparable plan extends further than `latestPlanPoint` (e.g. into original_plan planning years),
	// append a second sentence naming the last comparable planned year and its document before any Kassenkredit note.
	const allPlannedPoints = [...planInForcePoints, ...originalPlanPoints].sort((a, b) => a.year - b.year);
	const lastPlannedPoint = allPlannedPoints.length > 0 ? allPlannedPoints[allPlannedPoints.length - 1] : null;
	if (
		answerSentence &&
		lastPlannedPoint &&
		latestPlanPoint &&
		lastPlannedPoint.year > latestPlanPoint.year &&
		newestComparablePlan
	) {
		const followUp =
			lastPlannedPoint.seriesKind === "original_plan"
				? fill(c.answerFollowUpOriginalPlan, {
						planYear: newestComparablePlan.document.plan_year,
						lastYear: lastPlannedPoint.year,
						lastAmount: lastPlannedPoint.displayShort,
					})
				: fill(c.answerFollowUpPlan, {
						planLabel: lastPlannedPoint.docLabel,
						lastYear: lastPlannedPoint.year,
						lastAmount: lastPlannedPoint.displayShort,
					});
		answerSentence = `${answerSentence} ${followUp}`;
	}

	const hasNegativePlannedBalance = [...planInForcePoints, ...originalPlanPoints].some((p) => p.value < 0);
	const hasNegativeValues = allPoints.some((p) => p.value < 0);
	const hasOriginalPlanStretch = originalPlanPoints.length > 0;
	const hasAccountsMissingDetailRows = accountsRows.some(
		(r) => r.row44 === null || r.row46 === null || r.row47 === null,
	);

	const years = [...new Set(allPoints.map((p) => p.year))].sort((a, b) => a - b);
	// M1: a break belongs strictly to the document it comes from; keep it ONLY when BOTH plotted endpoints
	// (`fromYear` and `toYear`) are actually supplied by that same document. Never attach a plan break to
	// an accounts-to-plan transition or to an annual-accounts row. Between two annual accounts the later
	// document answers for the step: it prints its own previous year, and each year is plotted from its own
	// accounts, so both endpoints never come from one document there.
	const accountsYears = new Set(accountsPoints.map((p) => p.year));
	const docShaByYear = new Map(allPoints.map((p) => [p.year, p.docSha256]));
	const formatBreakText = (brk: {
		fromYear: number;
		toYear: number;
		prevClosingEur: number;
		nextOpeningEur: number;
		kind: string;
		docLabel: string;
	}): string => {
		const tpl =
			brk.kind === "pre_supplement_opening_update"
				? c.breakPreSupplement
				: brk.kind === "post_supplement_original_basis"
					? c.breakPostSupplementOriginal
					: brk.kind === "unpopulated_opening"
						? c.breakUnpopulatedOpening
						: c.breakGeneric;
		return fill(tpl, {
			fromYear: brk.fromYear,
			toYear: brk.toYear,
			prevClosing: formatEuroExact(brk.prevClosingEur, locale),
			nextOpening: formatEuroExact(brk.nextOpeningEur, locale),
			docLabel: brk.docLabel,
		});
	};
	const seenBreaks = new Set<string>();
	const breaks: CashBreakNote[] = rawBreaks
		.filter((brk) => {
			const betweenAccounts = brk.fromAccounts && accountsYears.has(brk.fromYear);
			if (docShaByYear.get(brk.fromYear) !== brk.docSha256 && !betweenAccounts) return false;
			if (docShaByYear.get(brk.toYear) !== brk.docSha256) return false;
			const key = `${brk.fromYear}:${brk.toYear}:${brk.docSha256}`;
			if (seenBreaks.has(key)) return false;
			seenBreaks.add(key);
			return true;
		})
		.sort((a, b) => a.toYear - b.toYear)
		.map((brk, idx) => ({
			number: idx + 1,
			fromYear: brk.fromYear,
			toYear: brk.toYear,
			kind: brk.kind,
			docSha256: brk.docSha256,
			text: formatBreakText(brk),
		}));
	const breakByYearAndDoc = new Map(breaks.map((b) => [`${b.toYear}:${b.docSha256}`, b]));
	for (const pt of allPoints) {
		pt.breakBefore = breakByYearAndDoc.has(`${pt.year}:${pt.docSha256}`);
	}
	for (const row of allRows) {
		const brk = breakByYearAndDoc.get(`${row.year}:${row.docSha256}`);
		if (brk) {
			row.note = row.note ? `${row.note}; [${brk.number}] ${brk.text}` : `[${brk.number}] ${brk.text}`;
		}
	}
	const breakYears = breaks.map((b) => b.toYear);
	const firstYear = years[0] ?? 0;
	const lastYear = years[years.length - 1] ?? firstYear;
	const vals = allPoints.map((p) => p.value);
	const minVal = vals.length > 0 ? Math.min(...vals) : 0;
	const maxVal = vals.length > 0 ? Math.max(...vals) : 0;
	const { yMin, yMax, ticks: yTicks } = computeNiceYTicks(minVal, maxVal, locale);

	const series: CashChartSeries[] = [];
	if (accountsPoints.length > 0) {
		series.push({ id: "accounts", label: c.legendAccounts, points: accountsPoints });
	}
	if (provisionalPoints.length > 0) {
		series.push({ id: "provisional", label: c.legendProvisional, points: provisionalPoints });
	}
	if (planInForcePoints.length > 0) {
		series.push({ id: "plan", label: c.legendPlanInForce, points: planInForcePoints });
	}
	if (originalPlanPoints.length > 0) {
		series.push({ id: "original_plan", label: c.legendOriginalPlan, points: originalPlanPoints });
	}

	const altPointsText = allPoints.map((p) => p.markAlt).join("; ");
	const chart: CashChartModel = {
		captionTitle: fill(c.chartTitle, { firstYear, lastYear }),
		altSentence: `${fill(c.chartAltPrefix, { firstYear, lastYear })} ${altPointsText}.`,
		years,
		yMin,
		yMax,
		yTicks,
		hasZeroBaseline: true,
		hasNegativeValues,
		series,
		breakYears,
		breaks,
		legendAccounts: c.legendAccounts,
		legendProvisional: c.legendProvisional,
		legendPlanInForce: c.legendPlanInForce,
		legendOriginalPlan: c.legendOriginalPlan,
		legendZeroLine: c.legendZeroLine,
	};

	const csvHeaders = [
		c.csvColYear,
		c.csvColStatus,
		c.csvColRow44,
		c.csvColRow45,
		c.csvColRow46,
		c.csvColRow47,
		c.csvColRow48,
		c.csvColNote,
	];
	const csvRows = allRows.map((r) => [
		String(r.year),
		r.statusLabel,
		r.row44 !== null ? String(r.row44) : "",
		r.row45 !== null ? String(r.row45) : "",
		r.row46 !== null ? String(r.row46) : "",
		r.row47 !== null ? String(r.row47) : "",
		r.row48 !== null ? String(r.row48) : "",
		r.note ?? "",
	]);
	const csvText = `\uFEFF${[csvHeaders, ...csvRows].map((row) => row.map(escapeCsvCell).join(",")).join("\r\n")}\r\n`;

	return {
		heading: c.heading,
		answerSentence,
		latestAccountsPoint,
		latestPlanPoint,
		hasNegativePlannedBalance,
		negativePlanNote: hasNegativePlannedBalance ? c.negativePlanNote : null,
		hasOriginalPlanStretch,
		hasAccountsMissingDetailRows,
		chart,
		tableSummary: c.tableSummary,
		tableCaption: c.tableCaption,
		tableRegionLabel: c.tableRegionLabel,
		rows: allRows,
		breaks,
		nonComparableNotes,
		sources: [...sourcesBySha.values()],
		csvHref: tableCsvDataHref(csvText),
		csvFileName: cashHistoryCsvFileName(locale),
	};
}
