// Pure builder and cached loader for the topic-split plain-text budget briefs:
//   - German:  /haushalt-kompakt.txt (overview) + /haushalt-{steuern,aufgaben,themen,einheiten,investitionen,nachtrag}.txt
//   - English: /en/budget-brief.txt  (overview) + /en/budget-{taxes,tasks,topics,units,investments,supplements}.txt
//
// Each file is self-contained, starts with a shared head (<= 900 characters),
// ends with "Ende der Datei" / "End of file", and stays <= 9,000 characters.
// Lists too long for one file divide automatically by main area; any file still
// above the limit fails the build loudly naming the file and its exact size.

import { type Copy, copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	type BriefTopicId,
	briefPartRoute,
	briefTopicPart,
	briefTopicRoute,
	dataDocumentsRoute,
	developmentRoute,
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
	type KindRouteRef,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	trendRoute,
	unitRoute,
	yearRoute,
} from "../i18n/routes.ts";
import { formatChartAccountLabel } from "./accounts-chart.ts";
import {
	type AnnualAccounts,
	type Budget,
	type Document,
	type FinanceStats,
	type FiscalYear,
	getAccounts,
	getBudget,
	getFinanceStats,
	getLens,
	getOriginalLens,
	getOriginalPlan,
	getPlan,
	getPopulation,
	getTaxOverview,
	getUnit,
	type LensTree,
	listDocuments,
	loadTopics,
	type Node,
	type Plan,
	type Population,
	resolveMunicipality,
	type TaxOverview,
	type TopicConfig,
	type UnitDetail,
} from "./api/index.ts";
import {
	type ColumnRef,
	getChildTargetHref,
	getColumnFigure,
	getNavigableYears,
	getPlanningYears,
	hasAccountsResult,
	hasPlanActualColumn,
	type LensIndex,
	selectOverviewHighlights,
	sortChildrenByExpenses,
} from "./budget.ts";
import { loadPlanSnapshots, type PlanSnapshot } from "./compare.ts";
import { prepareFinanceStatsPageModel } from "./finance-stats.ts";
import {
	formatDate,
	formatEuroExact,
	formatInteger,
	formatOrdinal,
	formatPercentValue,
	formatSignedChangeExact,
} from "./format.ts";
import { countHeldBackBreakdown } from "./held-back.ts";
import {
	collectDrilldownIncomeRows,
	extractDistrictStateLevies,
	extractIncomeKindsFromAccounts,
	extractIncomeKindsFromNode,
	extractRowAccounts,
	findGeneralFinanceUnits,
	getRootKindAmountBySlug,
	getRootKindBySlug,
	loadGeneralFinanceUnitDetails,
} from "./income.ts";
import { prepareInvestmentUnits, resolveRootFinancial } from "./investments.ts";
import { resolveLicence } from "./licences.ts";
import { computePerCapitaAmount, resolvePopulationDenominator } from "./population.ts";
import {
	findResultRowNumberInDetails,
	KIND_SLUG_TAXES,
	KIND_SLUG_TRANSFER_EXPENSES,
	KIND_SLUG_TRANSFERS,
} from "./row-blocks.ts";
import { formatSupplementAwareDocLabel, getLatestSupplement, prepareSupplementPageModel } from "./supplements.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import {
	collectTopicLeafUnits,
	extractAccountsInterest,
	extractNodeFinancialInterest,
	extractTopicAccountParts,
	isTopicItemsMode,
	prepareTopicYears,
	resolveTopicParts,
	topicDisplayName,
	validateTopicsAgainstTrees,
} from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

/** Hard character limit for every plain-text brief file. */
export const MAX_BRIEF_FILE_CHARS = 9_000;

/** Hard character limit for the shared head of every plain-text brief file. */
export const MAX_BRIEF_HEAD_CHARS = 900;

/** Maximum number of changed units listed per supplementary budget. */
export const MAX_SUPPLEMENT_CHANGED_UNITS = 10;

const SENTINEL_YEAR = 9999;
const SENTINEL_SLUG = "__UNIT_SLUG__";

export interface SupplementBundle {
	plan: Plan;
	originalPlan: Plan | null;
	taskTree: LensTree | null;
	originalTaskTree: LensTree | null;
	deptTree: LensTree | null;
	originalDeptTree: LensTree | null;
}

export interface CompactBriefInputs {
	locale: Locale;
	site: URL | undefined;
	budget: Budget;
	documents: readonly Document[];
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	detailsByPlanYear: ReadonlyMap<number, ReadonlyMap<string, UnitDetail>>;
	supplementBundles: readonly SupplementBundle[];
	population: Population | null;
	financeStats: FinanceStats | null;
	topics: readonly TopicConfig[];
	taxOverview?: TaxOverview | null;
	maxChars?: number;
}

export interface CompactBriefFile {
	topic: BriefTopicId;
	part: string;
	path: string;
	title: string;
	promptLabel: string;
	text: string;
	chars: number;
	headChars: number;
	areaCodes?: readonly string[];
	/** True for a lightweight base index emitted alongside numbered split parts so bookmarked base URLs never 404. */
	isIndex?: boolean;
}

interface AreaTag {
	areaCode: string;
	areaLabel: string;
}

interface BriefCtx {
	inp: CompactBriefInputs;
	locale: Locale;
	t: Copy;
	cb: Copy["compactBrief"];
	dash: string;
	maxChars: number;
	baseUrl: string;
	documentsUrl: string;
	releaseDate: string;
	highlights: ReturnType<typeof selectOverviewHighlights>;
	navYears: readonly FiscalYear[];
	navYearsAsc: readonly FiscalYear[];
	planningYears: readonly FiscalYear[];
	allYearsAsc: readonly FiscalYear[];
	planByYear: ReadonlyMap<number, Budget["plans"][number]>;
	planTarget: FiscalYear;
	planIdx: LensIndex | null;
	planCol: ColumnRef;
	planStatus: string;
	fsModel: ReturnType<typeof prepareFinanceStatsPageModel> | null;
}

const clean = (raw: string): string =>
	raw
		.replaceAll("\u00a0", " ")
		.replace(/[\r\n\t]+/g, " ")
		.replace(/\s+/g, " ")
		.trim();

const cell = (raw: string | null | undefined, fallback: string): string => {
	const v = raw == null ? "" : clean(raw).replaceAll("|", "/");
	return v || fallback;
};

const fmtEuro = (val: number | null | undefined, locale: Locale, fb: string, signed = false): string =>
	val == null || !Number.isFinite(val)
		? fb
		: clean(signed ? formatSignedChangeExact(val, locale) : formatEuroExact(val, locale));

const fmtNet = (exp: number | null | undefined, inc: number | null | undefined, locale: Locale, fb: string): string =>
	exp == null || inc == null || !Number.isFinite(exp) || !Number.isFinite(inc)
		? fb
		: clean(formatSignedChangeExact(exp - inc, locale));

function renderTable(headers: readonly string[], rows: readonly (readonly string[])[], fb: string): string[] {
	const hs = headers.map((h) => cell(h, fb));
	return [
		`|${hs.join("|")}|`,
		`|${hs.map(() => "-").join("|")}|`,
		...rows.map((r) => `|${hs.map((_, i) => cell(r[i], fb)).join("|")}|`),
	];
}

function commonPrefix(values: readonly string[], delim: string): string {
	if (values.length < 2) return "";
	let p = values[0];
	for (let i = 1; i < values.length && p; i += 1) {
		let j = 0;
		while (j < p.length && j < values[i].length && p[j] === values[i][j]) j += 1;
		p = p.slice(0, j);
	}
	const cut = p.lastIndexOf(delim);
	return cut > 0 ? p.slice(0, cut + 1) : "";
}

function dominantPathPrefix(paths: readonly string[]): string {
	if (paths.length < 3) return "";
	const counts = new Map<string, number>();
	for (const p of paths) {
		if (!p.startsWith("/") || !p.endsWith("/") || p.includes(";")) continue;
		const cut = p.slice(0, -1).lastIndexOf("/");
		if (cut > 0) counts.set(p.slice(0, cut + 1), (counts.get(p.slice(0, cut + 1)) ?? 0) + 1);
	}
	let best = "";
	let n = 0;
	for (const [k, v] of counts) {
		if (v > n) {
			best = k;
			n = v;
		}
	}
	return n >= Math.ceil(paths.length / 2) ? best : "";
}

function formatYearRanges(years: readonly number[]): string {
	const s = [...new Set(years)].sort((a, b) => a - b);
	if (!s.length) return "";
	const out: string[] = [];
	let a = s[0];
	let b = s[0];
	for (let i = 1; i < s.length; i += 1) {
		if (s[i] === b + 1) b = s[i];
		else {
			out.push(a === b ? `${a}` : `${a}–${b}`);
			a = b = s[i];
		}
	}
	out.push(a === b ? `${a}` : `${a}–${b}`);
	return out.join(", ");
}

function suppNumber(fy: FiscalYear, planByYear: ReadonlyMap<number, Budget["plans"][number]>): number | null {
	if (fy.status !== "plan") return null;
	const n =
		fy.best.supplement ??
		fy.best.totals.replaced?.supplement ??
		getLatestSupplement(planByYear.get(fy.best.plan_year)?.supplements)?.number ??
		null;
	return n !== null && n >= 1 ? n : null;
}

function fyStatus(fy: FiscalYear, planByYear: ReadonlyMap<number, Budget["plans"][number]>, locale: Locale): string {
	const cb = copy[locale].compactBrief;
	if (fy.status === "planning") return fill(cb.sec4StatusPlanning, { planYear: fy.best.plan_year });
	if (fy.status === "actual") {
		return hasAccountsResult(fy)
			? cb.sec4StatusActualAccounts
			: fill(cb.sec4StatusActualPlan, { planYear: fy.best.plan_year });
	}
	const n = suppNumber(fy, planByYear);
	return n !== null
		? fill(cb.sec4StatusPlanSupplemented, { planYear: fy.best.plan_year, ordinal: formatOrdinal(n, locale) })
		: fill(cb.sec4StatusPlan, { planYear: fy.best.plan_year });
}

function resultWithWord(val: number | null | undefined, locale: Locale, fb: string): string {
	if (val == null || !Number.isFinite(val)) return fb;
	const cb = copy[locale].compactBrief;
	const amount = fmtEuro(val, locale, fb, true);
	return fill(val > 0 ? cb.sec4ResultSurplus : val < 0 ? cb.sec4ResultDeficit : cb.sec4ResultBalanced, { amount });
}

function yearInterest(
	fy: FiscalYear,
	accountsByYear: ReadonlyMap<number, AnnualAccounts>,
	snapshots: ReadonlyMap<number, PlanSnapshot>,
): { paid: number | null; received: number | null; net: number | null } {
	const res = hasAccountsResult(fy) ? extractAccountsInterest(accountsByYear.get(fy.fiscal_year)) : null;
	const picked =
		res && (res.paid !== null || res.received !== null)
			? res
			: extractNodeFinancialInterest(snapshots.get(fy.best.plan_year)?.taskIndex?.root, {
					fiscalYear: fy.fiscal_year,
					role: fy.best.role,
				});
	const net = picked.paid === null && picked.received === null ? null : (picked.received ?? 0) - (picked.paid ?? 0);
	return { paid: picked.paid, received: picked.received, net };
}

function formatHeldBack(doc: Document, locale: Locale): string {
	const t = copy[locale];
	const ov = t.overview;
	const bd = countHeldBackBreakdown(doc);
	const total = bd.total === 1 ? ov.heldBackTableOne : fill(ov.heldBackTableMany, { count: bd.total });
	const parts = [
		...(bd.result > 0
			? [bd.result === 1 ? ov.heldBackResultOne : fill(ov.heldBackResultMany, { count: bd.result })]
			: []),
		...(bd.financial > 0
			? [bd.financial === 1 ? ov.heldBackFinancialOne : fill(ov.heldBackFinancialMany, { count: bd.financial })]
			: []),
	];
	const countText =
		bd.hasBreakdown && parts.length ? fill(ov.heldBackCountWithParts, { total, parts: parts.join(", ") }) : total;
	const tables = doc.held_back_tables ?? [];
	if (!tables.length) return countText;

	const byReason = new Map<string, Map<string, Set<string>>>();
	for (const ht of tables) {
		const note = clean(locale === "en" ? ht.note_en || ht.reason || "" : ht.reason || "");
		const uMap = byReason.get(note) ?? new Map<string, Set<string>>();
		const uName = normalizePrintedLabel(ht.unit.name);
		const stmts = uMap.get(uName) ?? new Set<string>();
		stmts.add(t.statements[ht.statement] ?? ht.statement);
		uMap.set(uName, stmts);
		byReason.set(note, uMap);
	}
	const details = [...byReason.entries()]
		.map(([reason, uMap]) => {
			const s = [...uMap.entries()].map(([n, st]) => `${n} (${[...st].join(", ")})`).join(", ");
			return reason ? `${s}: ${reason}` : s;
		})
		.join("; ");
	return details ? `${countText} (${details})` : countText;
}

function extractReplacedRow(
	units: readonly Node[],
	details: ReadonlyMap<string, UnitDetail>,
	row: number,
	col: ColumnRef,
	locale: Locale,
) {
	const byItem = new Map<string, { item: string; label: string; amount: number }>();
	let sum = 0;
	let hasSum = false;
	let rowLabel: string | null = null;
	for (const u of units) {
		const det = u.unit?.slug ? details.get(u.unit.slug) : undefined;
		const rts = det?.tables.filter((t) => t.statement === "result") ?? [];
		const tbl =
			rts.find((t) => t.lines.some((l) => l.row === row && l.item !== null && l.breakdown !== false)) ??
			rts.find((t) => t.detailed && t.lines.some((l) => l.row === row));
		const ci = tbl ? tbl.columns.findIndex((c) => c.fiscal_year === col.fiscalYear && c.role === col.role) : -1;
		if (!tbl || ci === -1) continue;
		const hdr = tbl.lines.find((l) => l.row === row && l.item === null);
		if (hdr) {
			if (!rowLabel && hdr.label) rowLabel = normalizePrintedLabel(hdr.label);
			const v = hdr.amounts[ci] ?? null;
			if (v !== null) {
				sum += v;
				hasSum = true;
			}
		}
		for (const l of tbl.lines) {
			if (l.row !== row || l.item === null || l.breakdown === false || (l.amounts[ci] ?? null) !== null) continue;
			const rep = l.replaced?.[ci];
			if (!rep || typeof rep.amount_eur !== "number") continue;
			const item = l.item.trim();
			const label =
				item || l.label.trim().length > 0
					? formatChartAccountLabel(item, l.label, locale).label
					: normalizePrintedLabel(l.label);
			const key = item || label;
			const cur = byItem.get(key);
			if (cur) cur.amount += rep.amount_eur;
			else byItem.set(key, { item, label, amount: rep.amount_eur });
		}
	}
	return { accounts: [...byItem.values()], inForceRowSum: hasSum ? sum : null, rowLabel };
}

function resolveMainArea(node: Node, idx: LensIndex, locale: Locale, fallback: string): AreaTag {
	let cur: Node | undefined = node;
	while (cur?.parent && cur.parent !== idx.root.id) cur = idx.byId.get(cur.parent);
	if (!cur || cur.id === idx.root.id) return { areaCode: "", areaLabel: fallback };
	return { areaCode: (cur.code ?? "").trim(), areaLabel: displayNodeLabel(cur, locale, idx).label || fallback };
}

/** Build the shared head once for every brief file and enforce <= 900 characters. */
function buildBriefHead(ctx: BriefCtx, routePath: string, title: string, description: string): string {
	const { cb } = ctx;
	const { area, release } = ctx.inp.budget;
	const head = [
		`# ${fill(cb.headTitle, { municipality: area.name, title })}`,
		"",
		fill(cb.headMeta, {
			municipality: area.name,
			ars: area.ars,
			releaseLabel: release.label,
			releaseDate: ctx.releaseDate,
			baseUrl: ctx.baseUrl,
		}),
		fill(cb.headContent, { description }),
		"",
		cb.headRulesHeading,
		...cb.headRules.map((rule, i) => `${i + 1}. ${rule}`),
		cb.headTruncatedWarning,
	].join("\n");
	if (head.length > MAX_BRIEF_HEAD_CHARS) {
		throw new Error(
			`Brief head for ${routePath} exceeds ${MAX_BRIEF_HEAD_CHARS} characters: ${head.length} characters.`,
		);
	}
	return head;
}

function wrapBriefFile(
	ctx: BriefCtx,
	spec: {
		topic: BriefTopicId;
		part: string;
		title: string;
		description: string;
		promptLabel: string;
		bodyLines: readonly string[];
		areaCodes?: readonly string[];
		isIndex?: boolean;
	},
	enforce = true,
): CompactBriefFile {
	const routePath = briefPartRoute(ctx.locale, spec.part);
	const head = buildBriefHead(ctx, routePath, spec.title, spec.description);
	const text = `${head}\n\n${spec.bodyLines.join("\n").trim()}\n\n${ctx.cb.endOfFile}\n`;
	if (enforce && text.length > ctx.maxChars) {
		throw new Error(`Brief file ${routePath} exceeds ${ctx.maxChars} characters: ${text.length} characters.`);
	}
	return {
		topic: spec.topic,
		part: spec.part,
		path: routePath,
		title: spec.title,
		promptLabel: spec.promptLabel,
		text,
		chars: text.length,
		headChars: head.length,
		...(spec.areaCodes ? { areaCodes: spec.areaCodes } : {}),
		...(spec.isIndex ? { isIndex: true } : {}),
	};
}

/** Keep an area-tagged list in one file if <= maxChars; else pack whole main areas greedily into <= maxChars files. */
function buildAreaSplittableFiles<T extends AreaTag>(
	ctx: BriefCtx,
	topic: BriefTopicId,
	items: readonly T[],
	renderBody: (subset: readonly T[]) => string[],
): CompactBriefFile[] {
	const meta = ctx.cb.files[topic];
	const basePart = briefTopicPart[topic][ctx.locale];
	const single = wrapBriefFile(ctx, { topic, part: basePart, ...meta, bodyLines: renderBody(items) }, false);
	if (single.chars <= ctx.maxChars) return [single];

	const map = new Map<string, { code: string; label: string; items: T[] }>();
	for (const it of items) {
		const key = it.areaCode || `__u__:${it.areaLabel}`;
		const g = map.get(key) ?? { code: it.areaCode, label: it.areaLabel, items: [] };
		g.items.push(it);
		map.set(key, g);
	}
	const groups = [...map.values()].sort(
		(a, b) =>
			(!a.code ? 1 : !b.code ? -1 : a.code.localeCompare(b.code, "de-DE", { numeric: true })) ||
			a.label.localeCompare(b.label, "de-DE"),
	);
	if (groups.length <= 1) {
		throw new Error(`Brief file ${single.path} exceeds ${ctx.maxChars} characters: ${single.chars} characters.`);
	}

	const makeChunk = (gs: typeof groups, idx: number, enforce: boolean) => {
		const areas = gs.map((g) => g.label).join(", ");
		return wrapBriefFile(
			ctx,
			{
				topic,
				part: `${basePart}-${idx}`,
				title: fill(ctx.cb.splitTitle, { title: meta.title, partNum: idx }),
				description: fill(ctx.cb.splitDescription, { areas }),
				promptLabel: fill(ctx.cb.splitPromptLabel, { label: meta.promptLabel, areas }),
				bodyLines: renderBody(gs.flatMap((g) => g.items)),
				areaCodes: gs.map((g) => g.code || g.label),
			},
			enforce,
		);
	};

	const chunks: CompactBriefFile[] = [];
	let cur = [groups[0]];
	for (let i = 1; i < groups.length; i += 1) {
		if (makeChunk([...cur, groups[i]], chunks.length + 1, false).chars <= ctx.maxChars) {
			cur.push(groups[i]);
		} else {
			chunks.push(makeChunk(cur, chunks.length + 1, true));
			cur = [groups[i]];
		}
	}
	chunks.push(makeChunk(cur, chunks.length + 1, true));
	// Also emit a short base index at `<base>.txt` linking the numbered chunks so bookmarked base URLs never 404.
	const indexBody = [
		`## ${ctx.cb.splitIndexHeading}`,
		"",
		fill(ctx.cb.splitIndexIntro, {
			count: chunks.length,
			limit: formatInteger(ctx.maxChars, ctx.locale),
		}),
		"",
		...chunks.map((c) => `- ${c.promptLabel}: ${ctx.inp.site ? new URL(c.path, ctx.inp.site).href : c.path}`),
	];
	const indexFile = wrapBriefFile(ctx, { topic, part: basePart, ...meta, bodyLines: indexBody, isIndex: true }, true);
	return [...chunks, indexFile];
}

// ── File 1: Overview (all fiscal years, debt/loans/interest, gaps, sources, links to other files) ──

function renderOverviewFile(ctx: BriefCtx, otherFiles: readonly CompactBriefFile[]): CompactBriefFile {
	const { locale, cb, t, dash, allYearsAsc, planByYear, fsModel } = ctx;
	const { accountsByYear, snapshots, population, financeStats, documents, budget, site } = ctx.inp;
	const missing = cb.notReported;
	const hasPop = Boolean(population?.figures.length);
	const lines: string[] = [];

	const yearHeaders = [
		cb.sec4ColYear,
		cb.sec4ColStatus,
		cb.sec4ColIncome,
		cb.sec4ColExpenses,
		cb.sec4ColResult,
		cb.sec4ColInterest,
		...(hasPop ? [cb.sec4ColPerResident, cb.sec4ColResidents] : []),
		cb.sec4ColPage,
	];
	const yearRows = allYearsAsc.map((fy) => {
		const tot = hasAccountsResult(fy) ? fy.accounts?.totals : fy.best.totals;
		const page = fy.status === "planning" ? dash : yearRoute(locale, fy.fiscal_year, "default");
		const base = [
			`${fy.fiscal_year}`,
			fyStatus(fy, planByYear, locale),
			fmtEuro(tot?.income, locale, missing),
			fmtEuro(tot?.expenses, locale, missing),
			resultWithWord(tot?.result, locale, missing),
			fmtEuro(yearInterest(fy, accountsByYear, snapshots).net, locale, dash, true),
		];
		if (!hasPop || !population) return [...base, page];
		const denom = resolvePopulationDenominator(population, fy.fiscal_year, fy.status);
		const pc = computePerCapitaAmount(tot?.expenses ?? null, denom, locale, false);
		return [
			...base,
			pc ? clean(pc.roundedFormatted) : dash,
			denom ? `${clean(formatInteger(denom.residents, locale))} (${denom.referenceDate})` : dash,
			page,
		];
	});
	lines.push(
		`## ${cb.sec4Heading}`,
		"",
		cb.sec4Intro,
		"",
		...renderTable(yearHeaders, yearRows, dash),
		"",
		hasPop && population
			? fill(cb.sec4PopulationNote, {
					publisher: population.source.publisher,
					licence: resolveLicence(population.source.licence).name[locale],
				})
			: cb.sec4NoPopulationNote,
		fill(cb.sec4TrendLink, { path: trendRoute(locale) }),
		"",
	);

	const loanRows = allYearsAsc.map((fy) => {
		const fin = resolveRootFinancial(fy, "default", snapshots.get(fy.best.plan_year)?.taskIndex?.root ?? null, {
			fiscalYear: fy.fiscal_year,
			role: fy.best.role,
		}).figures;
		const intr = yearInterest(fy, accountsByYear, snapshots);
		const page =
			fy.status === "planning"
				? `${trendRoute(locale)}#${t.investments.sectionId}`
				: investmentsRoute(locale, fy.fiscal_year, "default");
		return [
			`${fy.fiscal_year}`,
			fyStatus(fy, planByYear, locale),
			fmtEuro(fin?.borrowing, locale, dash),
			fmtEuro(fin?.repayment, locale, dash),
			fmtEuro(intr.paid, locale, dash),
			fmtEuro(intr.received, locale, dash),
			fmtEuro(intr.net, locale, dash, true),
			page,
		];
	});
	lines.push(
		`## ${cb.sec6Heading}`,
		"",
		`### ${cb.sec6LoansHeading}`,
		"",
		...renderTable(
			[
				cb.sec6ColYear,
				cb.sec6ColStatus,
				cb.sec6ColBorrowing,
				cb.sec6ColRepayment,
				cb.sec6ColInterestPaid,
				cb.sec6ColInterestReceived,
				cb.sec6ColInterestNet,
				cb.sec6ColPage,
			],
			loanRows,
			dash,
		),
		"",
		`### ${cb.sec6DebtHeading}`,
		"",
	);
	const summarizeCompactBreak = (kind: string, rawText: string): string => {
		const sb = cb.sec6BreakShort;
		if (kind === "population_basis") {
			const m = rawText.match(/(?:zensus|census)\s*(\d{4})|(\d{4})\s*census/i);
			const yr = m?.[1] ?? m?.[2];
			return yr ? fill(sb.censusYear, { year: yr }) : sb.populationBasis;
		}
		if (kind === "accounting_basis") return sb.accountingBasis;
		if (kind === "source") return sb.sourceSwitch;
		if (kind === "definition") {
			if (/kassenführer|operating a shared cash office/i.test(rawText)) return sb.cashOfficeOperator;
			if (/einheitskass|shared.*cash office/i.test(rawText)) return sb.sharedCashOffice;
			if (/kassenkredit|liquiditätskredit|cash credit|liquidity credit/i.test(rawText)) return sb.cashCredits;
			return sb.definition;
		}
		return sb.definition;
	};
	const flatLabel = (s: string) => s.replace(/[()]/g, "").replace(/\s+/g, " ").trim();
	const debtSeriesNames: Record<string, string> = {
		debt_core_total: flatLabel(cb.sec6DebtColTotal),
		debt_non_public_total: flatLabel(cb.sec6DebtColNonPublic),
		wegweiser_debt_core_per_resident: flatLabel(cb.sec6DebtColPerResPrimary),
		debt_core_per_resident: flatLabel(cb.sec6DebtColPerResStat),
	};
	const debtCodes = new Set(Object.keys(debtSeriesNames));
	// Never drop a single year of debt data: keep all rows and name breaks concisely in our own short words.
	const buildDebtBlock = (opts: { shortSources?: boolean; compactIntro?: boolean }): string[] => {
		if (!fsModel?.debtChart?.tableRows.length || !financeStats) {
			return [cb.sec6NoDebtStatsNote, ""];
		}
		const debtIndicators = financeStats.indicators.filter((ind) => debtCodes.has(ind.code));
		const debtSourceKeys = new Set(debtIndicators.map((ind) => ind.source_key));
		const debtSources = financeStats.sources.filter((s) => debtSourceKeys.has(s.key));
		const allDebtRows = fsModel.debtChart.tableRows
			.filter((r) => r.wegweiserPerResident || r.statOfficePerResident || r.totalEur || r.nonPublicEur)
			.map((r) => [
				`${r.fiscalYear}`,
				r.totalEur ? clean(r.totalEur.exact) : dash,
				r.nonPublicEur ? clean(r.nonPublicEur.exact) : dash,
				r.wegweiserPerResident ? clean(r.wegweiserPerResident.display) : dash,
				r.statOfficePerResident ? clean(r.statOfficePerResident.display) : dash,
			]);
		const debtBreakGroups = new Map<string, { year: number; kind: string; text: string; series: string[] }>();
		for (const ind of debtIndicators) {
			const shortName = debtSeriesNames[ind.code] ?? (locale === "de" ? ind.label_de : ind.label_en);
			const indYears = ind.values.map((v) => v.fiscal_year);
			const minY = indYears.length > 0 ? Math.min(...indYears) : Number.POSITIVE_INFINITY;
			const maxY = indYears.length > 0 ? Math.max(...indYears) : Number.NEGATIVE_INFINITY;
			for (const brk of ind.breaks ?? []) {
				if (brk.fiscal_year <= minY || brk.fiscal_year > maxY) continue;
				const rawText = (locale === "de" ? brk.text_de : brk.text_en).trim();
				if (!rawText) continue;
				const summary = summarizeCompactBreak(brk.kind, rawText);
				const key = `${brk.fiscal_year}:${summary}`;
				const existing = debtBreakGroups.get(key);
				if (existing) {
					if (!existing.series.includes(shortName)) existing.series.push(shortName);
				} else {
					debtBreakGroups.set(key, { year: brk.fiscal_year, kind: brk.kind, text: summary, series: [shortName] });
				}
			}
		}
		const groupedDebtBreaks = [...debtBreakGroups.values()].sort(
			(a, b) => a.year - b.year || a.kind.localeCompare(b.kind),
		);
		const debtBreakSummary =
			groupedDebtBreaks.length > 0
				? groupedDebtBreaks.map((bn) => `${bn.year} (${bn.series.join(", ")}): ${bn.text}`).join(" | ")
				: fsModel.debtChart.tableBreakNotes
						.map(
							(bn) =>
								`${bn.year} (${debtSeriesNames.wegweiser_debt_core_per_resident}): ${summarizeCompactBreak(bn.kind, bn.text)}`,
						)
						.join(" | ");
		const srcList = (debtSources.length > 0 ? debtSources : financeStats.sources)
			.map((s) => (opts.shortSources ? s.publisher : `${s.publisher} (${s.title})`))
			.join("; ");
		return [
			...(opts.compactIntro ? [] : [cb.sec6DebtIntro, ""]),
			`${cb.sec6DebtColSource}: ${srcList}`,
			...(debtBreakSummary ? ["", fill(cb.sec6DebtBreaksNote, { breaks: debtBreakSummary })] : []),
			"",
			...renderTable(
				[
					cb.sec6DebtColYear,
					cb.sec6DebtColTotal,
					cb.sec6DebtColNonPublic,
					cb.sec6DebtColPerResPrimary,
					cb.sec6DebtColPerResStat,
				],
				allDebtRows,
				dash,
			),
			"",
			fill(cb.sec6DebtPage, {
				path: statisticsRoute(locale),
				firstYear: fsModel.firstYear,
				devPath: developmentRoute(locale),
			}),
			"",
		];
	};

	const debtInsertIdx = lines.length;
	lines.push(...buildDebtBlock({}));

	lines.push(`## ${cb.sec12Heading}`, "");
	const heldBackDocs = documents.filter((d) => d.held_back > 0);
	if (heldBackDocs.length) {
		lines.push(`### ${cb.sec12HeldBackHeading}`, "");
		for (const doc of heldBackDocs) {
			lines.push(
				`- ${fill(cb.sec12HeldBackDocLine, { docLabel: formatSupplementAwareDocLabel(doc.kind, doc.plan_year, locale, doc.supplement), detail: formatHeldBack(doc, locale) })}`,
			);
		}
		lines.push("");
	} else {
		lines.push(`- ${cb.sec12HeldBackNone}`);
	}
	const noAccYears = ctx.navYears
		.filter((fy) => !hasAccountsResult(fy))
		.map((fy) => fy.fiscal_year)
		.sort((a, b) => a - b);
	if (noAccYears.length) lines.push(`- ${fill(cb.sec12NoAccountsYears, { years: noAccYears.join(", ") })}`);
	if (ctx.planningYears.length)
		lines.push(`- ${fill(cb.sec12PlanningYears, { years: ctx.planningYears.map((fy) => fy.fiscal_year).join(", ") })}`);
	if (!hasPop) lines.push(`- ${cb.sec12MissingPopulation}`);
	if (!financeStats) lines.push(`- ${cb.sec12MissingFinanceStats}`);
	for (const l of cb.sec12FixedLimits) lines.push(`- ${l}`);
	lines.push("", fill(cb.sec12WhomToAsk, { municipality: budget.area.name, documentsUrl: ctx.documentsUrl }), "");

	const lic = resolveLicence(budget.release.licence);
	lines.push(
		`## ${cb.sourcesHeading}`,
		"",
		`- ${cb.metaStatus}: ${fill(cb.metaStatusText, { municipality: budget.area.name, documentsUrl: ctx.documentsUrl })}`,
		`- ${cb.metaLicence}: ${fill(cb.metaLicenceLine, { licence: lic.name[locale], url: lic.url, municipality: budget.area.name, releaseLabel: budget.release.label })}`,
	);
	if (population) {
		const pLic = resolveLicence(population.source.licence);
		lines.push(
			`- ${cb.metaPopulationAttribution}: ${fill(cb.metaPopulationAttributionLine, { publisher: population.source.publisher, licence: pLic.name[locale], url: pLic.url, releaseLabel: population.release.label })}`,
		);
	}
	if (financeStats) {
		const seenFsSrc = new Set<string>();
		const srcParts: string[] = [];
		for (const s of financeStats.sources) {
			const entry = `${s.publisher} (${resolveLicence(s.licence).name[locale]})`;
			if (!seenFsSrc.has(entry)) {
				seenFsSrc.add(entry);
				srcParts.push(entry);
			}
		}
		const src = srcParts.join("; ");
		lines.push(
			`- ${cb.metaFinanceStatsAttribution}: ${fill(cb.metaFinanceStatsAttributionLine, { sources: src || financeStats.release.licence, releaseLabel: financeStats.release.label })}`,
		);
	}
	lines.push(`- ${cb.metaGlossary}: ${routes.glossary[locale]}`, "", `## ${cb.otherFilesHeading}`, "");
	for (const f of otherFiles.filter((file) => !file.isIndex)) {
		lines.push(`- ${f.promptLabel}: ${site ? new URL(f.path, site).href : f.path}`);
	}

	const fullOverview = wrapBriefFile(
		ctx,
		{
			topic: "overview",
			part: briefTopicPart.overview[locale],
			...cb.files.overview,
			bodyLines: lines,
		},
		false,
	);
	if (fullOverview.chars <= ctx.maxChars || !fsModel?.debtChart?.tableRows.length || !financeStats) {
		return wrapBriefFile(ctx, {
			topic: "overview",
			part: briefTopicPart.overview[locale],
			...cb.files.overview,
			bodyLines: lines,
		});
	}

	const sec12Idx = lines.indexOf(`## ${cb.sec12Heading}`);
	if (sec12Idx > debtInsertIdx) {
		const attempts: { shortSources?: boolean; compactIntro?: boolean }[] = [
			{ shortSources: true },
			{ shortSources: true, compactIntro: true },
		];
		for (const opts of attempts) {
			const trimmedLines = [...lines.slice(0, debtInsertIdx), ...buildDebtBlock(opts), ...lines.slice(sec12Idx)];
			const candidate = wrapBriefFile(
				ctx,
				{
					topic: "overview",
					part: briefTopicPart.overview[locale],
					...cb.files.overview,
					bodyLines: trimmedLines,
				},
				false,
			);
			if (candidate.chars <= ctx.maxChars) {
				return candidate;
			}
		}
	}

	return wrapBriefFile(ctx, {
		topic: "overview",
		part: briefTopicPart.overview[locale],
		...cb.files.overview,
		bodyLines: lines,
	});
}

// ── File 2: Taxes, levies and grants ──

function renderTaxesFile(ctx: BriefCtx): CompactBriefFile {
	const { locale, cb, t, dash, navYearsAsc, planByYear, fsModel } = ctx;
	const { accountsByYear, snapshots, detailsByPlanYear, taxOverview } = ctx.inp;
	const lines: string[] = [];

	// Most-asked figures first: (1) official tax assessment rates (Hebesätze),
	// (2) individual taxes, grants and levies, (3) ordinary income by kind.
	if (fsModel?.taxRatesChart?.series.length) {
		const rateRows = fsModel.taxRatesChart.series
			.map((s) => {
				const pts = s.points.filter((p): p is typeof p & { value: number } => p.value !== null);
				if (!pts.length) return null;
				const breakSet = new Set(s.breakYears ?? []);
				const segments: (typeof pts)[] = [];
				let cur: typeof pts = [];
				for (const pt of pts) {
					if (breakSet.has(pt.year) && cur.length > 0) {
						segments.push(cur);
						cur = [pt];
					} else {
						cur.push(pt);
					}
				}
				if (cur.length > 0) segments.push(cur);
				const val = segments
					.map((seg) => {
						const first = seg[0];
						const last = seg[seg.length - 1];
						const firstStr = formatPercentValue(first.value, locale);
						const lastStr = formatPercentValue(last.value, locale);
						if (first.year === last.year) return `${last.year}: ${lastStr}`;
						if (first.value === last.value) return `${first.year}–${last.year}: ${lastStr}`;
						return `${first.year}: ${firstStr} → ${last.year}: ${lastStr}`;
					})
					.join(" ; ");
				return [s.label, clean(val)];
			})
			.filter((r): r is string[] => r !== null);
		if (rateRows.length) {
			const rateBreakGroups = new Map<string, { year: number; text: string; series: string[] }>();
			const addRateBreak = (year: number, text: string, seriesName: string) => {
				const trimmed = text.trim();
				if (!trimmed) return;
				const key = `${year}:${trimmed}`;
				const existing = rateBreakGroups.get(key);
				if (existing) {
					if (!existing.series.includes(seriesName)) existing.series.push(seriesName);
				} else {
					rateBreakGroups.set(key, { year, text: trimmed, series: [seriesName] });
				}
			};
			const rateCodes = new Set([
				"property_tax_a_rate",
				"bylaw_property_tax_a_rate",
				"property_tax_b_rate",
				"bylaw_property_tax_b_rate",
				"hebesatz_grundsteuer_b",
				"trade_tax_rate",
				"bylaw_trade_tax_rate",
				"hebesatz_gewerbesteuer",
			]);
			const flatRateLabel = (s: string) => s.replace(/[()]/g, "").replace(/\s+/g, " ").trim();
			for (const ind of ctx.inp.financeStats?.indicators ?? []) {
				if (!rateCodes.has(ind.code)) continue;
				const seriesName = flatRateLabel(locale === "de" ? ind.label_de : ind.label_en);
				for (const brk of ind.breaks ?? []) {
					addRateBreak(brk.fiscal_year, locale === "de" ? brk.text_de : brk.text_en, seriesName);
				}
			}
			for (const brk of taxOverview?.breaks ?? []) {
				addRateBreak(
					brk.fiscal_year,
					locale === "de" ? brk.text_de : brk.text_en,
					flatRateLabel(t.development.overviewResultLegend),
				);
			}
			const rateBreakParts = [...rateBreakGroups.values()]
				.sort((a, b) => a.year - b.year)
				.map((g) => `${g.year} (${g.series.join(", ")}): ${g.text}`);
			lines.push(
				`## ${cb.sec5RatesHeading}`,
				"",
				fill(cb.sec5RatesPathNote, {
					path: statisticsRoute(locale),
					devPath: developmentRoute(locale),
				}),
				...(rateBreakParts.length > 0
					? ["", fill(cb.sec5RatesBreaksNote, { breaks: rateBreakParts.join(" | ") })]
					: []),
				"",
				...renderTable([cb.sec5ColKind, cb.sec5ColRate], rateRows, dash),
				"",
			);
		}
	}

	type Cat = "tax" | "transfer" | "levy";
	const dCols: { year: number; header: string; values: Map<string, number> }[] = [];
	const dMeta = new Map<string, { key: string; cat: Cat; label: string; latest: number }>();
	const accOnlyYears: number[] = [];
	const defTaxY: number[] = [];
	const defTrY: number[] = [];
	const defLevY: number[] = [];
	let taxKindRouteRef: KindRouteRef | null = null;
	let transferKindRouteRef: KindRouteRef | null = null;
	const planPathLines: string[] = [];
	const suppNotes: string[] = [];

	const emptyRowExtract = (rowNo: number) => ({
		row: rowNo,
		rowLabel: null as string | null,
		accounts: [] as ReturnType<typeof extractRowAccounts>["accounts"],
		rowFallbackEntries: [] as ReturnType<typeof extractRowAccounts>["rowFallbackEntries"],
		droppedOriginalAccounts: [] as ReturnType<typeof extractRowAccounts>["droppedOriginalAccounts"],
		droppedSupplementNumber: null as number | null,
		accountsSum: null as number | null,
		printedUnitsRowSum: null as number | null,
		unitRowGap: null as number | null,
		unreportedCount: 0,
		sources: [] as ReturnType<typeof extractRowAccounts>["sources"],
		taxOverviewSource: undefined as ReturnType<typeof extractRowAccounts>["taxOverviewSource"],
	});

	const addDet = (vals: Map<string, number>, cat: Cat, item: string, label: string, amt: number) => {
		const nl =
			item || label.trim().length > 0
				? formatChartAccountLabel(item, label, locale).label
				: normalizePrintedLabel(label);
		const key = `${cat}:${item || nl}`;
		vals.set(key, (vals.get(key) ?? 0) + amt);
		const ex = dMeta.get(key);
		if (ex) {
			ex.label = nl;
			if (amt !== 0) ex.latest = amt;
		} else dMeta.set(key, { key, cat, label: nl, latest: amt });
	};

	for (const fy of navYearsAsc) {
		const accOnly = hasAccountsResult(fy) && !hasPlanActualColumn(fy);
		const src = accOnly ? fy.planned : fy.best;
		const snap = src ? snapshots.get(src.plan_year) : undefined;
		const dets = src ? detailsByPlanYear.get(src.plan_year) : undefined;
		if (!src || !snap?.taskIndex || !dets?.size) continue;
		const gf = findGeneralFinanceUnits(snap.taskIndex);
		if (!gf.allUnits.length) continue;

		const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: src.role };
		const dKinds = extractIncomeKindsFromNode(snap.taskIndex.root, col);
		const ddRows = dKinds ? new Set(collectDrilldownIncomeRows(dKinds, gf, dets, col, taxOverview)) : new Set<number>();
		const taxesKind = getRootKindBySlug(snap.taskIndex.root, KIND_SLUG_TAXES, "ordinary_income");
		const transfersKind = getRootKindBySlug(snap.taskIndex.root, KIND_SLUG_TRANSFERS, "ordinary_income");
		if (taxesKind) taxKindRouteRef = taxesKind;
		if (transfersKind) transferKindRouteRef = transfersKind;
		const taxesRow = taxesKind?.row ?? findResultRowNumberInDetails(dets.values(), KIND_SLUG_TAXES, "ordinary_income");
		const transfersRow =
			transfersKind?.row ?? findResultRowNumberInDetails(dets.values(), KIND_SLUG_TRANSFERS, "ordinary_income");
		const transferExpRow = findResultRowNumberInDetails(
			dets.values(),
			KIND_SLUG_TRANSFER_EXPENSES,
			"ordinary_expenses",
		);
		const tAcc =
			taxesRow !== null ? extractRowAccounts(gf.allUnits, dets, taxesRow, col, taxOverview) : emptyRowExtract(0);
		const trAcc =
			transfersRow !== null
				? extractRowAccounts(gf.allUnits, dets, transfersRow, col, taxOverview)
				: emptyRowExtract(0);
		const levies = extractDistrictStateLevies(
			gf.taxTransferUnits,
			gf.financeUnits,
			dets,
			col,
			getRootKindAmountBySlug(snap.taskIndex.root, KIND_SLUG_TAXES, col, "ordinary_income"),
			undefined,
			taxOverview,
		);
		const tovMeta = tAcc.taxOverviewSource ?? trAcc.taxOverviewSource ?? levies?.transfers.taxOverviewSource;

		// When a partial preliminary-report overview covers some accounts of a row while
		// other accounts remain dropped (R2 L1), keep an explicit original-plan column
		// alongside the in-force rounded column so non-overview grants are not lost to "–".
		let partialOrigVals: Map<string, number> | null = null;
		if (tovMeta && (tAcc.droppedOriginalAccounts.length > 0 || trAcc.droppedOriginalAccounts.length > 0)) {
			const rTax =
				taxesRow !== null
					? extractReplacedRow(gf.allUnits, dets, taxesRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			const rTr =
				transfersRow !== null
					? extractReplacedRow(gf.allUnits, dets, transfersRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			const rLev =
				transferExpRow !== null
					? extractReplacedRow(gf.allUnits, dets, transferExpRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			if (rTax.accounts.length || rTr.accounts.length || rLev.accounts.length) {
				partialOrigVals = new Map<string, number>();
				for (const l of rTax.accounts) addDet(partialOrigVals, "tax", l.item, l.label, l.amount);
				for (const l of rTr.accounts) addDet(partialOrigVals, "transfer", l.item, l.label, l.amount);
				for (const l of rLev.accounts) addDet(partialOrigVals, "levy", l.item, l.label, l.amount);
			}
		}

		if (tovMeta) {
			const rowSums = (
				[
					[taxesRow, tAcc.rowLabel, tAcc.printedUnitsRowSum],
					[transfersRow, trAcc.rowLabel, trAcc.printedUnitsRowSum],
					[
						transferExpRow,
						levies?.transfers.rowLabel ?? (levies?.transfers.accounts[0] ? cb.sec5CatLevy : null),
						levies?.transfers.printedUnitsRowSum,
					],
				] as const
			)
				.filter(([rn, , sum]) => rn !== null && sum !== null && sum !== undefined)
				.map(([rn, lbl, sum]) =>
					fill(cb.sec5RowSumEntry, {
						label: lbl ?? String(rn),
						row: rn as number,
						amount: fmtEuro(sum as number, locale, dash),
					}),
				);
			const inForceColHeader = fill(src.role === "actual" ? cb.sec5YearColActual : cb.sec5YearColPlan, {
				year: fy.fiscal_year,
			});
			const origColHeader = fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year });
			suppNotes.push(
				partialOrigVals?.size && rowSums.length
					? fill(cb.sec5TaxOverviewTwoColsNote, {
							year: fy.fiscal_year,
							inForceCol: inForceColHeader,
							origCol: origColHeader,
							ordinal: formatOrdinal(tovMeta.supplement, locale),
							sourcePlanYear: tovMeta.sourcePlanYear,
							page: tovMeta.page,
							rowSums: rowSums.join(", "),
						})
					: rowSums.length
						? fill(cb.sec5TaxOverviewRowSumsNote, {
								year: fy.fiscal_year,
								ordinal: formatOrdinal(tovMeta.supplement, locale),
								sourcePlanYear: tovMeta.sourcePlanYear,
								page: tovMeta.page,
								rowSums: rowSums.join(", "),
							})
						: fill(t.income.taxOverviewSourceNote, {
								year: fy.fiscal_year,
								ordinal: formatOrdinal(tovMeta.supplement, locale),
								sourcePlanYear: tovMeta.sourcePlanYear,
								page: tovMeta.page,
							}),
			);
		}

		const vals = new Map<string, number>();
		for (const l of tAcc.accounts) if (l.item) addDet(vals, "tax", l.item, l.label, l.amount);
		for (const l of trAcc.accounts) if (l.item) addDet(vals, "transfer", l.item, l.label, l.amount);
		if (trAcc.taxOverviewSource && trAcc.rowFallbackEntries.length) {
			for (const l of trAcc.rowFallbackEntries) {
				if (l.amount > 0) addDet(vals, "transfer", "__remainder__", cb.sec5PartialRemainderRowLabel, l.amount);
			}
		}
		for (const l of levies?.transfers.accounts ?? []) if (l.item) addDet(vals, "levy", l.item, l.label, l.amount);

		let origFallback = false;
		if (!vals.size) {
			const rTax =
				taxesRow !== null
					? extractReplacedRow(gf.allUnits, dets, taxesRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			const rTr =
				transfersRow !== null
					? extractReplacedRow(gf.allUnits, dets, transfersRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			const rLev =
				transferExpRow !== null
					? extractReplacedRow(gf.allUnits, dets, transferExpRow, col, locale)
					: { accounts: [], inForceRowSum: null, rowLabel: null };
			if (rTax.accounts.length || rTr.accounts.length || rLev.accounts.length) {
				origFallback = true;
				for (const l of rTax.accounts) addDet(vals, "tax", l.item, l.label, l.amount);
				for (const l of rTr.accounts) addDet(vals, "transfer", l.item, l.label, l.amount);
				for (const l of rLev.accounts) addDet(vals, "levy", l.item, l.label, l.amount);
				const sums = (
					[
						[taxesRow, rTax],
						[transfersRow, rTr],
						[transferExpRow, rLev],
					] as const
				)
					.filter(([rn, r]) => rn !== null && r.inForceRowSum !== null && r.rowLabel)
					.map(([rn, r]) =>
						fill(cb.sec5RowSumEntry, {
							label: r.rowLabel as string,
							row: rn as number,
							amount: fmtEuro(r.inForceRowSum, locale, dash),
						}),
					);
				if (sums.length) {
					suppNotes.push(
						fill(cb.sec5DetailsSupplementOriginalNote, {
							year: fy.fiscal_year,
							rowSums: sums.join(", "),
							colHeader: fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year }),
							taxPath: taxesKind
								? incomeKindRoute(locale, fy.fiscal_year, taxesKind, "default")
								: incomeRoute(locale, fy.fiscal_year, "default"),
							transferPath: transfersKind
								? incomeKindRoute(locale, fy.fiscal_year, transfersKind, "default")
								: incomeRoute(locale, fy.fiscal_year, "default"),
							incomePath: incomeRoute(locale, fy.fiscal_year, "default"),
							supplementPath: supplementRoute(locale, fy.fiscal_year),
						}),
					);
				}
			}
		}
		if (!vals.size) continue;

		if (!origFallback) {
			const hasT = taxesRow !== null && ddRows.has(taxesRow);
			const hasTr = transfersRow !== null && ddRows.has(transfersRow);
			const hasL = Boolean(levies?.transfers.accounts.some((l) => l.amount !== 0));
			if (accOnly) {
				accOnlyYears.push(fy.fiscal_year);
				const ps = [
					...(hasT && taxesKind ? [incomeKindRoute(locale, fy.fiscal_year, taxesKind, "plan")] : []),
					...(hasTr && transfersKind ? [incomeKindRoute(locale, fy.fiscal_year, transfersKind, "plan")] : []),
					...(hasL ? [`${incomeRoute(locale, fy.fiscal_year, "plan")}#${t.income.levies.sectionId}`] : []),
				];
				if (ps.length)
					planPathLines.push(fill(cb.sec5DetailsPlanViewPaths, { year: fy.fiscal_year, paths: ps.join(", ") }));
			} else {
				if (hasT) defTaxY.push(fy.fiscal_year);
				if (hasTr) defTrY.push(fy.fiscal_year);
				if (hasL) defLevY.push(fy.fiscal_year);
			}
		}
		if (partialOrigVals?.size) {
			dCols.push({
				year: fy.fiscal_year,
				header: fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year }),
				values: partialOrigVals,
			});
		}
		const hTpl = origFallback
			? cb.sec5YearColOrigPlan
			: src.role === "actual"
				? cb.sec5YearColActual
				: cb.sec5YearColPlan;
		dCols.push({ year: fy.fiscal_year, header: fill(hTpl, { year: fy.fiscal_year }), values: vals });
	}

	const catOrd: Record<Cat, number> = { tax: 0, transfer: 1, levy: 2 };
	const catLbl: Record<Cat, string> = { tax: cb.sec5CatTax, transfer: cb.sec5CatTransfer, levy: cb.sec5CatLevy };
	const metas = [...dMeta.values()]
		.filter((m) => dCols.some((c) => (c.values.get(m.key) ?? 0) !== 0))
		.sort((a, b) => catOrd[a.cat] - catOrd[b.cat] || b.latest - a.latest || a.label.localeCompare(b.label, "de-DE"));

	if (dCols.length && metas.length) {
		const yPat = (p: string) => p.replace(String(SENTINEL_YEAR), cb.yearPlaceholder);
		const segs = [
			...(defTaxY.length && taxKindRouteRef
				? [
						fill(cb.sec5DetailsPathTax, {
							pattern: yPat(incomeKindRoute(locale, SENTINEL_YEAR, taxKindRouteRef, "default")),
							years: formatYearRanges(defTaxY),
						}),
					]
				: []),
			...(defTrY.length && transferKindRouteRef
				? [
						fill(cb.sec5DetailsPathTransfer, {
							pattern: yPat(incomeKindRoute(locale, SENTINEL_YEAR, transferKindRouteRef, "default")),
							years: formatYearRanges(defTrY),
						}),
					]
				: []),
			...(defLevY.length
				? [
						fill(cb.sec5DetailsPathLevy, {
							pattern: `${yPat(incomeRoute(locale, SENTINEL_YEAR, "default"))}#${t.income.levies.sectionId}`,
							years: formatYearRanges(defLevY),
						}),
					]
				: []),
		];
		lines.push(`## ${cb.sec5DetailsHeading}`, "");
		if (segs.length) lines.push(`${cb.sec5DetailsPathPrefix} ${segs.join(", ")}.`);
		lines.push(...planPathLines);
		if (accOnlyYears.length)
			lines.push(fill(cb.sec5DetailsAccountsOnlyNote, { years: formatYearRanges(accOnlyYears) }));
		lines.push(
			...suppNotes,
			"",
			...renderTable(
				[cb.sec5ColCategory, cb.sec5ColAccount, ...dCols.map((c) => c.header)],
				metas.map((m) => [
					catLbl[m.cat],
					m.label,
					...dCols.map((c) => (c.values.has(m.key) ? fmtEuro(c.values.get(m.key), locale, dash) : dash)),
				]),
				dash,
			),
			"",
		);
	} else {
		lines.push(cb.sec5NoDetailsNote, "");
	}

	const kindCols: { year: number; header: string; supp: boolean; byRow: Map<number, number> }[] = [];
	const kindLabels = new Map<number, string>();
	for (const fy of navYearsAsc) {
		const fromAcc = hasAccountsResult(fy);
		const extracted =
			fromAcc && accountsByYear.has(fy.fiscal_year)
				? extractIncomeKindsFromAccounts(
						accountsByYear.get(fy.fiscal_year) as AnnualAccounts,
						fy.accounts?.totals.income ?? null,
					)
				: snapshots.get(fy.best.plan_year)?.taskIndex
					? extractIncomeKindsFromNode(snapshots.get(fy.best.plan_year)?.taskIndex?.root as Node, {
							fiscalYear: fy.fiscal_year,
							role: fy.best.role,
						})
					: null;
		if (!extracted?.positiveItems.length) continue;
		const supp = suppNumber(fy, planByYear) !== null;
		const header = fill(
			fy.status === "actual" ? cb.sec5YearColActual : supp ? cb.sec5YearColPlanSupp : cb.sec5YearColPlan,
			{ year: fy.fiscal_year },
		);
		const byRow = new Map<number, number>();
		for (const it of extracted.items) {
			if (it.amount === null) continue;
			byRow.set(it.row, it.amount);
			if (it.amount !== 0) kindLabels.set(it.row, normalizePrintedLabel(it.label));
		}
		kindCols.push({ year: fy.fiscal_year, header, supp, byRow });
	}
	if (kindCols.length && kindLabels.size) {
		const newest = kindCols[kindCols.length - 1];
		const rows = [...kindLabels.entries()]
			.sort((a, b) => (newest.byRow.get(b[0]) ?? -Infinity) - (newest.byRow.get(a[0]) ?? -Infinity) || a[0] - b[0])
			.map(([r, label]) => [
				label,
				...kindCols.map((c) => (c.byRow.has(r) ? fmtEuro(c.byRow.get(r), locale, dash) : dash)),
			]);
		const pat = incomeRoute(locale, SENTINEL_YEAR, "default").replace(String(SENTINEL_YEAR), cb.yearPlaceholder);
		lines.push(
			`## ${cb.sec5KindsHeading}`,
			"",
			fill(kindCols.some((c) => c.supp) ? cb.sec5KindsPathNoteSupp : cb.sec5KindsPathNote, {
				pattern: pat,
				years: formatYearRanges(kindCols.map((c) => c.year)),
			}),
			"",
			...renderTable([cb.sec5ColKind, ...kindCols.map((c) => c.header)], rows, dash),
		);
	} else {
		lines.push(cb.sec5NoDataNote);
	}

	return wrapBriefFile(ctx, {
		topic: "taxes",
		part: briefTopicPart.taxes[locale],
		...cb.files.taxes,
		bodyLines: lines,
	});
}

// ── File 3: Tasks (areas and product groups, splittable by main area) ──

function collectAreasAndGroups(idx: LensIndex, col: ColumnRef, year: number, locale: Locale, unassigned: string) {
	const out: (AreaTag & {
		key: string;
		isArea: boolean;
		code: string;
		label: string;
		exp: number | null;
		inc: number | null;
		path: string;
	})[] = [];
	for (const area of sortChildrenByExpenses(idx.childrenByParent.get(idx.root.id) ?? [], col)) {
		const af = getColumnFigure(area.figures, col);
		const aLabel = displayNodeLabel(area, locale, idx).label || unassigned;
		const aCode = (area.code ?? "").trim();
		const pushRow = (
			node: Node,
			isArea: boolean,
			code: string,
			label: string,
			fig: ReturnType<typeof getColumnFigure>,
		) => {
			const href = getChildTargetHref(node, idx, locale, year, "task", "default");
			out.push({
				areaCode: aCode,
				areaLabel: aLabel,
				key: `${isArea ? "a" : "g"}:${code || node.id}`,
				isArea,
				code,
				label,
				exp: fig?.expenses ?? null,
				inc: fig?.income ?? null,
				path: href ? href.split("#")[0] : yearRoute(locale, year, "default"),
			});
		};
		pushRow(area, true, aCode, aLabel, af);
		const subs = sortChildrenByExpenses(idx.childrenByParent.get(area.id) ?? [], col);
		if (area.kind === "unassigned" && subs.length === 1) continue;
		for (const s of subs) {
			if (s.kind === "group" || s.kind === "area") {
				pushRow(
					s,
					false,
					(s.code ?? "").trim(),
					displayNodeLabel(s, locale, idx).label,
					getColumnFigure(s.figures, col),
				);
			}
		}
	}
	return out;
}

function renderTasksFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, dash, highlights, navYears, planByYear, planTarget, planIdx, planCol } = ctx;
	const planRows = planIdx
		? collectAreasAndGroups(planIdx, planCol, planTarget.fiscal_year, locale, cb.unassignedAreaLabel)
		: [];

	const accNote: string[] = [];
	let actTarget: FiscalYear | null = null;
	if (highlights.newestActual && highlights.newestActual.fiscal_year !== planTarget.fiscal_year) {
		if (hasPlanActualColumn(highlights.newestActual)) actTarget = highlights.newestActual;
		else {
			accNote.push(
				fill(cb.sec7AccountsOnlyActualNote, {
					year: highlights.newestActual.fiscal_year,
					path: yearRoute(locale, highlights.newestActual.fiscal_year, "default"),
				}),
				"",
			);
			actTarget = navYears.find((fy) => fy.fiscal_year !== planTarget.fiscal_year && hasPlanActualColumn(fy)) ?? null;
		}
	}
	const actIdx = actTarget ? (ctx.inp.snapshots.get(actTarget.best.plan_year)?.taskIndex ?? null) : null;
	const actRows =
		actTarget && actIdx
			? collectAreasAndGroups(
					actIdx,
					{ fiscalYear: actTarget.fiscal_year, role: actTarget.best.role },
					actTarget.fiscal_year,
					locale,
					cb.unassignedAreaLabel,
				)
			: [];

	const combined = Boolean(planRows.length && actTarget && actRows.length);
	const actByKey = new Map(actRows.map((r) => [r.key, r]));
	const seen = new Set<string>();
	const mergePath = (p?: string, a?: string) => {
		if (!p || !a || !actTarget) return p ?? a ?? "";
		const np = p.replace(`/${planTarget.fiscal_year}/`, `/${cb.yearPlaceholder}/`);
		const na = a.replace(`/${actTarget.fiscal_year}/`, `/${cb.yearPlaceholder}/`);
		return np === na ? np : `${p}; ${a}`;
	};
	const entries = [
		...planRows.map((p) => {
			seen.add(p.key);
			const a = combined ? actByKey.get(p.key) : undefined;
			return {
				...p,
				pExp: p.exp,
				pInc: p.inc,
				aExp: a?.exp ?? null,
				aInc: a?.inc ?? null,
				path: combined ? mergePath(p.path, a?.path) : p.path,
			};
		}),
		...(combined
			? actRows.filter((a) => !seen.has(a.key)).map((a) => ({ ...a, pExp: null, pInc: null, aExp: a.exp, aInc: a.inc }))
			: []),
	];

	return buildAreaSplittableFiles(ctx, "tasks", entries, (subset) => {
		const out = [`## ${cb.sec7Heading}`, "", cb.sec7Intro, "", ...accNote];
		if (!subset.length) return out;
		if (combined && actTarget) {
			const prefix = dominantPathPrefix(subset.map((r) => r.path));
			out.push(
				fill(cb.sec7CombinedNote, {
					planYear: planTarget.fiscal_year,
					planStatus: ctx.planStatus,
					actualYear: actTarget.fiscal_year,
					actualStatus: fyStatus(actTarget, planByYear, locale),
					yearPlaceholder: cb.yearPlaceholder,
				}),
			);
			if (prefix) out.push(fill(cb.sec7PathPrefixNote, { prefix, slugPlaceholder: cb.slugPlaceholder }));
			out.push(
				"",
				...renderTable(
					[
						cb.sec7ColCode,
						cb.sec7ColName,
						fill(cb.sec7ColExpensesYear, { year: planTarget.fiscal_year }),
						fill(cb.sec7ColIncomeYear, { year: planTarget.fiscal_year }),
						fill(cb.sec7ColNetYear, { year: planTarget.fiscal_year }),
						fill(cb.sec7ColExpensesYear, { year: actTarget.fiscal_year }),
						fill(cb.sec7ColIncomeYear, { year: actTarget.fiscal_year }),
						fill(cb.sec7ColNetYear, { year: actTarget.fiscal_year }),
						cb.sec7ColPage,
					],
					subset.map((r) => [
						r.code || dash,
						r.isArea ? `**${r.label}**` : r.label,
						fmtEuro(r.pExp, locale, dash),
						fmtEuro(r.pInc, locale, dash),
						fmtNet(r.pExp, r.pInc, locale, dash),
						fmtEuro(r.aExp, locale, dash),
						fmtEuro(r.aInc, locale, dash),
						fmtNet(r.aExp, r.aInc, locale, dash),
						prefix && r.path.startsWith(prefix) && r.path.endsWith("/") && !r.path.includes(";")
							? r.path.slice(prefix.length, -1)
							: r.path,
					]),
					dash,
				),
			);
		} else {
			out.push(
				fill(cb.sec7SingleNote, { year: planTarget.fiscal_year, status: ctx.planStatus }),
				"",
				...renderTable(
					[cb.sec7ColCode, cb.sec7ColName, cb.sec7ColExpenses, cb.sec7ColIncome, cb.sec7ColNet, cb.sec7ColPage],
					subset.map((r) => [
						r.code || dash,
						r.isArea ? `**${r.label}**` : r.label,
						fmtEuro(r.pExp, locale, dash),
						fmtEuro(r.pInc, locale, dash),
						fmtNet(r.pExp, r.pInc, locale, dash),
						r.path,
					]),
					dash,
				),
			);
		}
		return out;
	});
}

// ── File 4: Curated everyday topics ──

function renderTopicsFile(ctx: BriefCtx): CompactBriefFile {
	const { locale, cb, dash, navYears, planByYear } = ctx;
	const { budget, snapshots, accountsByYear, detailsByPlanYear, topics, taxOverview } = ctx.inp;
	const missing = cb.notReported;
	const taxesPath = briefTopicRoute(locale, "taxes");
	const lines: string[] = [`## ${cb.sec8Heading}`, ""];

	if (!topics.length) {
		lines.push(cb.sec8NoTopicsNote);
	} else {
		lines.push(cb.sec8Intro, "");
		for (const topic of topics) {
			const synonyms = locale === "de" ? topic.synonymsDe : topic.synonymsEn;
			const topicYears = prepareTopicYears(topic, budget, snapshots, locale, "neutral", {
				accountsByYear,
				detailsByPlanYear,
				taxOverview,
			});
			const droppedByYear = new Map<number, { row: number; label: string; amount: number }[]>();
			const pageYears: number[] = [];
			let newestFy: FiscalYear | null = null;

			for (const fy of navYears) {
				const idx = snapshots.get(fy.best.plan_year)?.taskIndex ?? null;
				if (!idx) continue;
				const col: ColumnRef = { fiscalYear: fy.fiscal_year, role: fy.best.role };
				const res = resolveTopicParts(topic, idx, col);
				if (!res.parts.length) continue;
				pageYears.push(fy.fiscal_year);
				const dets = detailsByPlanYear.get(fy.best.plan_year);
				const accParts =
					isTopicItemsMode(topic) && dets?.size
						? extractTopicAccountParts({
								topic,
								resolved: res,
								taskIndex: idx,
								detailsBySlug: dets,
								col,
								locale,
								taxOverview,
							})
						: null;
				if (accParts && (accParts.mode === "rows-fallback" || accParts.mode === "partial-dropped")) {
					const rowSums =
						accParts.mode === "rows-fallback"
							? accParts.entries
									.filter((e) => e.row !== null)
									.map((e) => ({ row: e.row as number, label: normalizePrintedLabel(e.label), amount: e.amount }))
							: [...new Set(accParts.droppedOriginalItems.map((d) => d.row))]
									.sort((a, b) => a - b)
									.flatMap((rowNo) => {
										const rep = extractReplacedRow(
											collectTopicLeafUnits(res, idx),
											dets as ReadonlyMap<string, UnitDetail>,
											rowNo,
											col,
											locale,
										);
										return rep.inForceRowSum !== null && rep.rowLabel
											? [{ row: rowNo, label: rep.rowLabel, amount: rep.inForceRowSum }]
											: [];
									});
					if (rowSums.length) {
						droppedByYear.set(fy.fiscal_year, rowSums);
						continue;
					}
				}
				if (!newestFy) newestFy = fy;
			}

			lines.push(`### ${topicDisplayName(topic, locale)}`);
			if (synonyms.length) lines.push(`- ${cb.sec8SynonymsLabel}: ${synonyms.join(", ")}`);
			if (newestFy && !isTopicItemsMode(topic)) {
				const res = resolveTopicParts(topic, snapshots.get(newestFy.best.plan_year)?.taskIndex ?? null, {
					fiscalYear: newestFy.fiscal_year,
					role: newestFy.best.role,
				});
				const status = fyStatus(newestFy, planByYear, locale);
				const summary =
					topic.measure === "interest"
						? fill(cb.sec8NewestSummaryInterest, {
								year: newestFy.fiscal_year,
								status,
								paid: fmtEuro(res.totalExpenses, locale, missing),
								received: fmtEuro(res.totalIncome, locale, missing),
								net: fmtEuro(res.totalResult, locale, missing, true),
							})
						: topic.measure === "income"
							? fill(cb.sec8NewestSummaryIncome, {
									year: newestFy.fiscal_year,
									status,
									income: fmtEuro(res.totalIncome, locale, missing),
								})
							: fill(cb.sec8NewestSummaryExpenses, {
									year: newestFy.fiscal_year,
									status,
									expenses: fmtEuro(res.totalExpenses, locale, missing),
									income: fmtEuro(res.totalIncome, locale, missing),
									subsidy: fmtEuro(res.totalSubsidy, locale, missing, true),
								});
				lines.push(`- ${summary}`);
			}

			let hasPlanning = false;
			const course = topicYears.rows.flatMap((r) => {
				if (r.isMissing || droppedByYear.has(r.year)) return [];
				const amt = r.isPlanning ? r.planningExact : (r.actualExact ?? r.plannedExact);
				if (!amt) return [];
				if (r.isPlanning) hasPlanning = true;
				const tag = r.isPlanning ? cb.sec8TagPlanning : r.actualExact ? cb.sec8TagActual : cb.sec8TagPlanned;
				return [`${r.year} (${tag}): ${clean(amt)}`];
			});
			if (course.length) {
				const lbl =
					topic.measure === "interest"
						? cb.sec8CourseLabelInterest
						: topic.measure === "income"
							? cb.sec8CourseLabelIncome
							: cb.sec8CourseLabelExpenses;
				lines.push(`- ${lbl}: ${course.join("; ")}`);
			}
			for (const [yr, sums] of [...droppedByYear.entries()].sort((a, b) => a[0] - b[0])) {
				const rowSums = sums
					.map((s) => fill(cb.sec5RowSumEntry, { label: s.label, row: s.row, amount: fmtEuro(s.amount, locale, dash) }))
					.join(", ");
				lines.push(`- ${fill(cb.sec8SupplementDroppedNote, { year: yr, rowSums, taxesPath })}`);
			}
			if (pageYears.length) {
				const pattern = topicRoute(locale, SENTINEL_YEAR, topic.id).replace(String(SENTINEL_YEAR), cb.yearPlaceholder);
				lines.push(
					`- ${fill(hasPlanning ? cb.sec8PagePattern : cb.sec8PagePatternNoPlanning, { pattern, years: formatYearRanges(pageYears), trendPath: trendRoute(locale) })}`,
				);
			}
			lines.push("");
		}
	}

	return wrapBriefFile(ctx, {
		topic: "topics",
		part: briefTopicPart.topics[locale],
		...cb.files.topics,
		bodyLines: lines,
	});
}

// ── File 5: Single facilities / units (splittable by main area when > 9,000 characters) ──

function renderUnitsFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, dash, planTarget, planIdx, planCol, planStatus } = ctx;
	const units: (AreaTag & { name: string; code: string; exp: number | null; inc: number | null; slug: string })[] = [];
	if (planIdx) {
		const seen = new Set<string>();
		for (const node of planIdx.byId.values()) {
			if (
				node.kind !== "unit" ||
				!node.unit ||
				(planIdx.childrenByParent.get(node.id)?.length ?? 0) > 0 ||
				seen.has(node.unit.slug)
			)
				continue;
			seen.add(node.unit.slug);
			const fig = getColumnFigure(node.figures, planCol);
			units.push({
				...resolveMainArea(node, planIdx, locale, cb.unassignedAreaLabel),
				name: normalizePrintedLabel(node.unit.name || node.label),
				code: (node.unit.code ?? node.code ?? "").trim(),
				exp: fig?.expenses ?? null,
				inc: fig?.income ?? null,
				slug: node.unit.slug,
			});
		}
		units.sort((a, b) => (b.exp ?? -Infinity) - (a.exp ?? -Infinity) || a.name.localeCompare(b.name, "de-DE"));
	}
	const heading = `## ${fill(cb.sec9Heading, { year: planTarget.fiscal_year, status: planStatus })}`;
	return buildAreaSplittableFiles(ctx, "units", units, (subset) => {
		if (!subset.length) return [heading, "", cb.sec9NoUnitsNote];
		const sorted = [...subset].sort(
			(a, b) => (b.exp ?? -Infinity) - (a.exp ?? -Infinity) || a.name.localeCompare(b.name, "de-DE"),
		);
		const pfx = commonPrefix(
			sorted.map((u) => u.slug),
			"-",
		);
		const pathPattern = unitRoute(locale, planTarget.fiscal_year, SENTINEL_SLUG, "default").replace(
			SENTINEL_SLUG,
			`${pfx}${cb.slugPlaceholder}`,
		);
		return [
			heading,
			"",
			fill(cb.sec9Intro, { pathPattern }),
			"",
			...renderTable(
				[cb.sec9ColName, cb.sec9ColCode, cb.sec9ColExpenses, cb.sec9ColIncome, cb.sec9ColNet, cb.sec9ColSlug],
				sorted.map((u) => [
					u.name,
					u.code || dash,
					fmtEuro(u.exp, locale, dash),
					fmtEuro(u.inc, locale, dash),
					fmtNet(u.exp, u.inc, locale, dash),
					pfx ? u.slug.slice(pfx.length) : u.slug,
				]),
				dash,
			),
		];
	});
}

// ── File 6: Investments (splittable by main area when > 9,000 characters) ──

function renderInvestmentsFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, dash, planTarget, planIdx, planCol, planStatus } = ctx;
	const fin = resolveRootFinancial(planTarget, "default", planIdx?.root ?? null, planCol).figures;
	const invPath = investmentsRoute(locale, planTarget.fiscal_year, "default");
	const invUnits = planIdx
		? prepareInvestmentUnits({
				index: planIdx,
				col: planCol,
				fiscalYear: planTarget.fiscal_year,
				sourcePlanYear: planTarget.best.plan_year,
				unitView: "default",
				pageTotal: fin?.investing_out ?? null,
				isAccountsFallback: false,
				isProvisionalPlan: hasPlanActualColumn(planTarget),
				locale,
			})
		: null;
	const codeByLabel = new Map(
		(planIdx?.childrenByParent.get(planIdx.root.id) ?? []).map((a) => [
			displayNodeLabel(a, locale, planIdx as LensIndex).label,
			(a.code ?? "").trim(),
		]),
	);
	const items = (invUnits ? [...invUnits.major, ...invUnits.minor] : []).map((it) => {
		const areaLabel = it.areaLabel ?? cb.unassignedAreaLabel;
		return { ...it, areaCode: codeByLabel.get(areaLabel) ?? "", areaLabel };
	});
	const heading = `## ${fill(cb.sec10Heading, { year: planTarget.fiscal_year, status: planStatus })}`;
	const summary = fin
		? [
				fill(cb.sec10SummaryLine, {
					investingIn: fmtEuro(fin.investing_in, locale, dash),
					investingOut: fmtEuro(fin.investing_out, locale, dash),
					investing: fmtEuro(fin.investing, locale, dash, true),
					borrowing: fmtEuro(fin.borrowing, locale, dash),
					repayment: fmtEuro(fin.repayment, locale, dash),
					path: invPath,
				}),
				"",
			]
		: [];
	return buildAreaSplittableFiles(ctx, "investments", items, (subset) => {
		if (!subset.length) return [heading, "", ...summary, cb.sec10NoInvestmentsNote];
		return [
			heading,
			"",
			...summary,
			...renderTable(
				[cb.sec10ColUnit, cb.sec10ColArea, cb.sec10ColAmount, cb.sec10ColShare, cb.sec10ColPage],
				subset.map((it) => [
					it.label,
					it.areaLabel || dash,
					clean(it.amountExact),
					clean(it.shareLabel),
					it.href ? it.href.split("#")[0] : invPath,
				]),
				dash,
			),
		];
	});
}

// ── File 7: Supplementary budgets (before and after) ──

function renderSupplementsFile(ctx: BriefCtx): CompactBriefFile {
	const { locale, cb, dash } = ctx;
	const lines: string[] = [`## ${cb.sec11Heading}`, ""];
	const models = ctx.inp.supplementBundles
		.filter((b) => b.plan.supplements?.length)
		.map((b) => prepareSupplementPageModel({ ...b, locale }));

	if (!models.length) {
		lines.push(cb.sec11NoSupplementsNote);
	} else {
		for (const m of models) {
			const suppPath = supplementRoute(locale, m.planYear);
			const sub = m.latestSupplement.dateFormatted
				? fill(cb.sec11Subheading, {
						docLabel: m.latestSupplement.label,
						date: m.latestSupplement.dateFormatted,
						path: suppPath,
					})
				: fill(cb.sec11SubheadingNoDate, { docLabel: m.latestSupplement.label, path: suppPath });
			lines.push(`### ${sub}`, "");
			const overall = [...m.resultRows, ...m.financialRows]
				.filter((r) => r.changed || r.key === "income" || r.key === "expenses" || r.key === "result")
				.map((r) => [r.label, clean(r.originalExact), clean(r.inForceExact), clean(r.diffExact), r.sourceNote ?? dash]);
			if (overall.length) {
				lines.push(
					`#### ${cb.sec11OverallHeading}`,
					"",
					...renderTable(
						[cb.sec11ColItem, cb.sec11ColOriginal, cb.sec11ColInForce, cb.sec11ColDiff, cb.sec11ColNote],
						overall,
						dash,
					),
					"",
				);
			}
			if (m.changedUnits.length) {
				const shown = m.changedUnits.slice(0, MAX_SUPPLEMENT_CHANGED_UNITS);
				const rest = m.changedUnits.length - shown.length;
				const rawPaths = shown.map((u) => u.href.split("#")[0]);
				const pfx = dominantPathPrefix(rawPaths);
				lines.push(`#### ${cb.sec11UnitsHeading}`, "");
				if (pfx)
					lines.push(fill(cb.sec11UnitsPathPrefixNote, { prefix: pfx, slugPlaceholder: cb.slugPlaceholder }), "");
				lines.push(
					...renderTable(
						[cb.sec11ColUnit, cb.sec11ColChanges, cb.sec11ColPage],
						shown.map((u, i) => [
							u.name,
							u.changes
								.map((c) =>
									fill(cb.sec11ChangeEntry, {
										measure: c.measure,
										original: clean(c.originalExact),
										inForce: clean(c.inForceExact),
										diff: clean(c.diffExact),
									}),
								)
								.join("; "),
							pfx && rawPaths[i].startsWith(pfx) && rawPaths[i].endsWith("/")
								? rawPaths[i].slice(pfx.length, -1)
								: rawPaths[i],
						]),
						dash,
					),
					"",
				);
				if (rest > 0) lines.push(fill(cb.sec11MoreUnitsNote, { count: rest, path: suppPath }), "");
			}
		}
	}

	return wrapBriefFile(ctx, {
		topic: "supplements",
		part: briefTopicPart.supplements[locale],
		...cb.files.supplements,
		bodyLines: lines,
	});
}

// ── File 8: Key budget terms (one-sentence glossary definitions) ──

function renderTermsFile(ctx: BriefCtx): CompactBriefFile {
	const { locale, cb, t } = ctx;
	const lines = [
		`## ${cb.sec3Heading}`,
		"",
		...t.pages.glossary.terms.map((entry) =>
			entry.germanTerm
				? `- **${entry.term} (${entry.germanTerm})**: ${entry.short}`
				: `- **${entry.term}**: ${entry.short}`,
		),
		"",
		`- ${cb.metaGlossary}: ${routes.glossary[locale]}`,
	];
	return wrapBriefFile(ctx, {
		topic: "terms",
		part: briefTopicPart.terms[locale],
		...cb.files.terms,
		bodyLines: lines,
	});
}

// ── Public builders & cached loader ──

/** Pure builder producing all self-contained topic brief files (overview first, each <= 9,000 characters). */
export function renderCompactBriefs(inputs: CompactBriefInputs): CompactBriefFile[] {
	const { locale, site, budget, snapshots, population, financeStats, maxChars = MAX_BRIEF_FILE_CHARS } = inputs;
	const t = copy[locale];
	const cb = t.compactBrief;
	const highlights = selectOverviewHighlights(budget);
	const navYears = getNavigableYears(budget);
	const navYearsAsc = [...navYears].reverse();
	const planningYears = getPlanningYears(budget);
	const planByYear = new Map(budget.plans.map((p) => [p.plan_year, p]));
	const planTarget = highlights.newestPlan ?? highlights.featuredYear;
	const planIdx = snapshots.get(planTarget.best.plan_year)?.taskIndex ?? null;
	const planCol: ColumnRef = { fiscalYear: planTarget.fiscal_year, role: planTarget.best.role };

	const ctx: BriefCtx = {
		inp: inputs,
		locale,
		t,
		cb,
		dash: cb.dash,
		maxChars,
		baseUrl: site ? site.origin : "/",
		documentsUrl: site ? new URL(dataDocumentsRoute(locale), site).href : dataDocumentsRoute(locale),
		releaseDate: formatDate(budget.release.released_at, locale),
		highlights,
		navYears,
		navYearsAsc,
		planningYears,
		allYearsAsc: [...navYearsAsc, ...planningYears].sort((a, b) => a.fiscal_year - b.fiscal_year),
		planByYear,
		planTarget,
		planIdx,
		planCol,
		planStatus: fyStatus(planTarget, planByYear, locale),
		fsModel: financeStats ? prepareFinanceStatsPageModel(financeStats, population, locale) : null,
	};

	const others: CompactBriefFile[] = [
		renderTaxesFile(ctx),
		...renderTasksFiles(ctx),
		renderTopicsFile(ctx),
		...renderUnitsFiles(ctx),
		...renderInvestmentsFiles(ctx),
		renderSupplementsFile(ctx),
		renderTermsFile(ctx),
	];
	return [renderOverviewFile(ctx, others), ...others];
}

const briefCache = new Map<string, Promise<CompactBriefFile[]>>();

/** Load frozen API datasets and render all brief files for `locale`, memoized per release configuration. */
export async function loadAndRenderCompactBriefs(
	locale: Locale,
	site: URL | undefined,
	maxChars = MAX_BRIEF_FILE_CHARS,
): Promise<CompactBriefFile[]> {
	const selected = await resolveMunicipality();
	const ars = selected.area.ars;
	const [population, financeStats, topics, taxOverview] = await Promise.all([
		getPopulation(ars, selected.area.name),
		getFinanceStats(ars, selected.area.name),
		loadTopics(ars),
		getTaxOverview(ars),
	]);
	const key = [
		locale,
		site?.origin ?? "",
		String(maxChars),
		ars,
		selected.release.label,
		selected.plan_years.join(","),
		population?.release.label ?? "",
		financeStats?.release.label ?? "",
		topics.map((tp) => tp.id).join(","),
		taxOverview ? `to:${taxOverview.years.join(",")}` : "to:none",
	].join("|");
	const cached = briefCache.get(key);
	if (cached) return cached;

	const promise = (async () => {
		const [budget, docList] = await Promise.all([getBudget(ars), listDocuments(ars)]);
		const snapshots = await loadPlanSnapshots(ars, budget);
		if (topics.length) {
			const trees = new Map<number, LensIndex>();
			for (const [py, snap] of snapshots) if (snap.taskIndex) trees.set(py, snap.taskIndex);
			validateTopicsAgainstTrees(topics, trees);
		}
		const accountsByYear = new Map<number, AnnualAccounts>();
		await Promise.all(
			(budget.years ?? []).filter(hasAccountsResult).map(async (fy) => {
				accountsByYear.set(fy.fiscal_year, await getAccounts(ars, fy.fiscal_year));
			}),
		);
		const detailsByPlanYear = new Map<number, Map<string, UnitDetail>>();
		for (const p of budget.plans) {
			const idx = snapshots.get(p.plan_year)?.taskIndex;
			if (!idx) continue;
			const map = await loadGeneralFinanceUnitDetails(ars, p.plan_year, findGeneralFinanceUnits(idx).allUnits);
			const extra = new Set<string>();
			for (const topic of topics) {
				if (!isTopicItemsMode(topic)) continue;
				for (const c of idx.root.figures) {
					for (const leaf of collectTopicLeafUnits(
						resolveTopicParts(topic, idx, { fiscalYear: c.fiscal_year, role: c.role }),
						idx,
					)) {
						if (leaf.unit?.slug && !map.has(leaf.unit.slug)) extra.add(leaf.unit.slug);
					}
				}
			}
			for (const detail of await Promise.all([...extra].map((slug) => getUnit(ars, p.plan_year, slug)))) {
				map.set(detail.unit.slug, detail);
			}
			detailsByPlanYear.set(p.plan_year, map);
		}
		const supplementBundles: SupplementBundle[] = [];
		for (const p of [...budget.plans].filter((x) => x.supplements?.length).sort((a, b) => b.plan_year - a.plan_year)) {
			const plan = await getPlan(ars, p.plan_year);
			const [originalPlan, taskTree, originalTaskTree, deptTree, originalDeptTree] = await Promise.all([
				getOriginalPlan(ars, p.plan_year).catch(() => null),
				plan.lenses.includes("task") ? getLens(ars, p.plan_year, "task") : Promise.resolve(null),
				plan.lenses.includes("task")
					? getOriginalLens(ars, p.plan_year, "task").catch(() => null)
					: Promise.resolve(null),
				plan.lenses.includes("department") ? getLens(ars, p.plan_year, "department") : Promise.resolve(null),
				plan.lenses.includes("department")
					? getOriginalLens(ars, p.plan_year, "department").catch(() => null)
					: Promise.resolve(null),
			]);
			supplementBundles.push({ plan, originalPlan, taskTree, originalTaskTree, deptTree, originalDeptTree });
		}
		return renderCompactBriefs({
			locale,
			site,
			budget,
			documents: docList.documents,
			snapshots,
			accountsByYear,
			detailsByPlanYear,
			supplementBundles,
			population,
			financeStats,
			topics,
			taxOverview,
			maxChars,
		});
	})().catch((err) => {
		briefCache.delete(key);
		throw err;
	});
	briefCache.set(key, promise);
	return promise;
}
