// Pure builder and cached loader for the topic-split plain-text budget briefs:
//   - German:  /haushalt-kompakt.txt (overview) + /haushalt-{schulden,steuern,aufgaben,themen,einheiten,investitionen,nachtrag,begriffe}.txt
//   - English: /en/budget-brief.txt  (overview) + /en/budget-{debt,taxes,tasks,topics,units,investments,supplements,terms}.txt
//
// Each file is self-contained, starts with a shared head (<= 900 characters),
// ends with "Ende der Datei" / "End of file", and stays <= 9,000 characters.
// Lists too long for one file divide automatically by main area; any file still
// above the limit fails the build loudly naming the file and its exact size.

import { resolveLicence } from "web-shared/licences";
import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { type Copy, copy } from "../copy/index.ts";
import {
	type BriefTopicId,
	briefPartRoute,
	briefTopicPart,
	briefTopicRoute,
	dataDocumentsRoute,
	incomeKindRoute,
	incomeRoute,
	investmentsRoute,
	type KindRouteRef,
	lensRoute,
	routes,
	statisticsRoute,
	supplementRoute,
	topicRoute,
	trendRoute,
	unitRoute,
	yearRoute,
} from "../i18n/routes.ts";
import { prepareCarryoverModel } from "./accounts-cash-flows.ts";
import { formatApiAccountLabel } from "./accounts-chart.ts";
import {
	type AnnualAccounts,
	type Budget,
	type Caveats,
	type Document,
	type DocumentHeldBackSummary,
	type FinanceStats,
	type FiscalYear,
	getAccounts,
	getBudget,
	getCaveats,
	getFinanceStats,
	getInvestments,
	getPopulation,
	getSchedules,
	getSeries,
	getSupplements,
	getTaxOverview,
	getTopics,
	type Income,
	type IncomeView,
	type Investments,
	listDocuments,
	type Node,
	type Population,
	resolveMunicipality,
	type SeriesList,
	type StatutorySchedules,
	type Supplements,
	type TaxOverview,
	type Topic,
	type WholeBudgetInterestYear,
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
import { loadCashHistoryInputs, prepareCashHistoryModel } from "./cash.ts";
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
import { findDocumentHeldBack, heldBackBreakdownFromSummary } from "./held-back.ts";
import { findIncomeKindBySlug, loadIncomeByYear, positiveIncomeKinds } from "./income.ts";
import { prepareInvestmentUnits } from "./investments.ts";
import { computePerCapitaAmount, resolvePopulationDenominator } from "./population.ts";
import { KIND_SLUG_TAXES, KIND_SLUG_TRANSFERS } from "./row-blocks.ts";
import {
	buildCoreDebtSummary,
	extractScheduleDebtData,
	formatEnterpriseFootnotes,
	prepareDebtMaturityModel,
	prepareReservesSectionModel,
	prepareScheduleDebtSection,
	prepareThirdPartyCashNote,
} from "./schedules.ts";
import type { CashHistoryModel } from "./statement.ts";
import { formatSupplementAwareDocLabel, formatSupplementPageModel, getLatestSupplement } from "./supplements.ts";
import { normalizePrintedLabel } from "./text.ts";
import { findTopicYear, isTopicItemsMode, prepareTopicYears, topicDisplayName } from "./topics.ts";
import { displayNodeLabel } from "./view-helpers.ts";

/** Hard character limit for every plain-text brief file. */
export const MAX_BRIEF_FILE_CHARS = 9_000;

/** Hard character limit for the shared head of every plain-text brief file. */
export const MAX_BRIEF_HEAD_CHARS = 900;

/** Maximum number of changed units listed per supplementary budget. */
export const MAX_SUPPLEMENT_CHANGED_UNITS = 10;

const SENTINEL_YEAR = 9999;
const SENTINEL_SLUG = "__UNIT_SLUG__";

export interface CompactBriefInputs {
	locale: Locale;
	site: URL | undefined;
	budget: Budget;
	documents: readonly Document[];
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	accountsByYear: ReadonlyMap<number, AnnualAccounts>;
	incomeByYear?: ReadonlyMap<number, Income>;
	series?: SeriesList | null;
	planTargetInvestments?: Investments | null;
	supplements?: Supplements | null;
	caveats?: Caveats | null;
	population: Population | null;
	financeStats: FinanceStats | null;
	topics: readonly Topic[];
	wholeBudgetInterest?: readonly WholeBudgetInterestYear[];
	taxOverview?: TaxOverview | null;
	cashModel?: CashHistoryModel | null;
	schedules?: StatutorySchedules | null;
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
	/** Content tags describing which sections or topics this chunk holds (e.g. rates, levies, topic:<id>). */
	contentTags?: readonly string[];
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
	wholeBudgetInterest: readonly WholeBudgetInterestYear[] | undefined,
): { paid: number | null; received: number | null; net: number | null } {
	const row = wholeBudgetInterest?.find((w) => w.fiscal_year === fy.fiscal_year);
	if (!row) return { paid: null, received: null, net: null };
	return { paid: row.paid_eur, received: row.received_eur, net: row.net_eur };
}

function formatHeldBack(doc: Document, locale: Locale, summary: DocumentHeldBackSummary | null | undefined): string {
	const t = copy[locale];
	const ov = t.overview;
	const bd = heldBackBreakdownFromSummary(summary, doc.held_back);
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
	const tables = summary?.tables ?? [];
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
		contentTags?: readonly string[];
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
		...(spec.areaCodes?.length ? { areaCodes: spec.areaCodes } : {}),
		...(spec.contentTags?.length ? { contentTags: spec.contentTags } : {}),
		...(spec.isIndex ? { isIndex: true } : {}),
	};
}

/**
 * Join a list of area/section labels for a split-chunk head description so the full
 * brief head stays within MAX_BRIEF_HEAD_CHARS (hh-ask-short F2). Unchanged when the
 * full list already fits; otherwise shortens with "+ N weitere" / "+ N more".
 */
function fitSplitDescriptionForHead(
	ctx: BriefCtx,
	routePath: string,
	title: string,
	labels: readonly string[],
	formatDesc: (joined: string) => string,
	fallbackDesc: string,
): string {
	const headFits = (description: string): boolean => {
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
		return head.length <= MAX_BRIEF_HEAD_CHARS;
	};

	const fullDesc = formatDesc(labels.join(", "));
	if (headFits(fullDesc)) return fullDesc;

	for (let keep = labels.length - 1; keep >= 1; keep -= 1) {
		const suffix = fill(ctx.cb.splitMoreSuffix, { count: labels.length - keep });
		const candidate = formatDesc(`${labels.slice(0, keep).join(", ")}, ${suffix}`);
		if (headFits(candidate)) return candidate;
	}

	if (labels.length >= 1) {
		const suffix = labels.length > 1 ? `, ${fill(ctx.cb.splitMoreSuffix, { count: labels.length - 1 })}` : "";
		const first = labels[0];
		for (let len = first.length - 1; len >= 12; len -= 1) {
			const candidate = formatDesc(`${first.slice(0, len).trimEnd()}…${suffix}`);
			if (headFits(candidate)) return candidate;
		}
	}

	if (headFits(fallbackDesc)) return fallbackDesc;
	throw new Error(
		`Brief head for ${routePath} exceeds ${MAX_BRIEF_HEAD_CHARS} characters even with fallback description.`,
	);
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
		const labels = gs.map((g) => g.label);
		const areas = labels.join(", ");
		const part = `${basePart}-${idx}`;
		const title = fill(ctx.cb.splitTitle, { title: meta.title, partNum: idx });
		const description = fitSplitDescriptionForHead(
			ctx,
			briefPartRoute(ctx.locale, part),
			title,
			labels,
			(joined) => fill(ctx.cb.splitDescription, { areas: joined }),
			meta.description,
		);
		return wrapBriefFile(
			ctx,
			{
				topic,
				part,
				title,
				description,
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

interface SectionBlock {
	label: string;
	/** Body lines when rendered after another block inside a part. */
	lines: readonly string[];
	/** Optional override when this block begins a new numbered part (e.g. promoting ### to ##). */
	standaloneLines?: readonly string[];
	/** Optional main-area codes covered by this block (e.g. for curated topics). */
	areaCodes?: readonly string[];
	/** Optional semantic content tags describing what figures this block holds (e.g. rates, levies, years, debt). */
	contentTags?: readonly string[];
}

/**
 * Pack ordered logical section blocks into <= maxChars numbered parts plus a short
 * base index file at `<base>.txt` (`isIndex: true`) linking the parts (and any extra
 * links such as other brief files for the overview index).
 */
function buildSectionSplittableFiles(
	ctx: BriefCtx,
	topic: BriefTopicId,
	blocks: readonly SectionBlock[],
	opts?: {
		extraIndexLines?: readonly string[];
		metaOverride?: { title: string; description: string; promptLabel: string };
		promptLabelForPart?: (partNum: number, sectionLabels: readonly string[]) => string;
		descriptionForPart?: (partNum: number, sectionLabels: readonly string[]) => string;
	},
): CompactBriefFile[] {
	const meta = opts?.metaOverride ?? ctx.cb.files[topic];
	const basePart = briefTopicPart[topic][ctx.locale];
	const renderBlockSet = (subset: readonly SectionBlock[]): string[] =>
		subset.flatMap((blk, idx) => (idx === 0 && blk.standaloneLines ? blk.standaloneLines : blk.lines));

	const single = wrapBriefFile(ctx, { topic, part: basePart, ...meta, bodyLines: renderBlockSet(blocks) }, false);
	if (single.chars <= ctx.maxChars) return [single];
	if (blocks.length <= 1) {
		throw new Error(`Brief file ${single.path} exceeds ${ctx.maxChars} characters: ${single.chars} characters.`);
	}

	const makeChunk = (subset: readonly SectionBlock[], idx: number, enforce: boolean) => {
		const labels = subset.map((b) => b.label);
		const sections = labels.join(", ");
		const part = `${basePart}-${idx}`;
		const title = fill(ctx.cb.splitTitle, { title: meta.title, partNum: idx });
		const promptLabel = opts?.promptLabelForPart
			? opts.promptLabelForPart(idx, labels)
			: fill(ctx.cb.sectionSplitPromptLabel, { partNum: idx, sections });
		const description = opts?.descriptionForPart
			? opts.descriptionForPart(idx, labels)
			: fitSplitDescriptionForHead(
					ctx,
					briefPartRoute(ctx.locale, part),
					title,
					labels,
					(joined) => fill(ctx.cb.sectionSplitDescription, { sections: joined }),
					meta.description,
				);
		const areaCodes = [...new Set(subset.flatMap((b) => b.areaCodes ?? []))];
		const contentTags = [...new Set(subset.flatMap((b) => b.contentTags ?? []))];
		return wrapBriefFile(
			ctx,
			{
				topic,
				part,
				title,
				description,
				promptLabel,
				bodyLines: renderBlockSet(subset),
				...(areaCodes.length > 0 ? { areaCodes } : {}),
				...(contentTags.length > 0 ? { contentTags } : {}),
			},
			enforce,
		);
	};

	const chunks: CompactBriefFile[] = [];
	let cur: SectionBlock[] = [blocks[0]];
	for (let i = 1; i < blocks.length; i += 1) {
		if (makeChunk([...cur, blocks[i]], chunks.length + 1, false).chars <= ctx.maxChars) {
			cur.push(blocks[i]);
		} else {
			chunks.push(makeChunk(cur, chunks.length + 1, true));
			cur = [blocks[i]];
		}
	}
	chunks.push(makeChunk(cur, chunks.length + 1, true));

	const indexBody = [
		`## ${ctx.cb.sectionSplitIndexHeading}`,
		"",
		fill(ctx.cb.sectionSplitIndexIntro, {
			count: chunks.length,
			limit: formatInteger(ctx.maxChars, ctx.locale),
		}),
		"",
		...chunks.map((c) => `- ${c.promptLabel}: ${ctx.inp.site ? new URL(c.path, ctx.inp.site).href : c.path}`),
		...(opts?.extraIndexLines?.length ? ["", ...opts.extraIndexLines] : []),
	];
	const indexFile = wrapBriefFile(ctx, { topic, part: basePart, ...meta, bodyLines: indexBody, isIndex: true }, true);
	return [...chunks, indexFile];
}

/** The licence and attribution lines of every release a brief quotes. */
function renderLicenceLines(ctx: BriefCtx): string[] {
	const { locale, cb } = ctx;
	const { budget, population, financeStats } = ctx.inp;
	const lic = resolveLicence(budget.release.licence);
	const lines: string[] = [
		`- ${cb.metaLicence}: ${fill(cb.metaLicenceLine, { licence: lic.name[locale], url: lic.url, municipality: budget.area.name, releaseLabel: budget.release.label })}`,
	];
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
	return lines;
}

// ── File 1: Overview (all fiscal years, cash balance, one-sentence debt/equity summary, gaps, sources, links; stays ONE file) ──

function renderOverviewFiles(ctx: BriefCtx, otherFiles: readonly CompactBriefFile[]): CompactBriefFile[] {
	const { locale, cb, dash, allYearsAsc, planByYear } = ctx;
	const { population, financeStats, documents, budget, site, wholeBudgetInterest } = ctx.inp;
	const missing = cb.notReported;
	const hasPop = Boolean(population?.figures.length);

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
			fmtEuro(yearInterest(fy, wholeBudgetInterest).net, locale, dash, true),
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
	const hasAnyAccountsYear = allYearsAsc.some((fy) => hasAccountsResult(fy));
	const hasAnyProvisionalYear = allYearsAsc.some((fy) => fy.status === "actual" && !hasAccountsResult(fy));
	const sec4Intro =
		hasAnyAccountsYear && hasAnyProvisionalYear
			? cb.sec4IntroMixed
			: hasAnyAccountsYear
				? cb.sec4Intro
				: cb.sec4IntroProvisional;
	const yearsBlockLines: string[] = [
		`## ${cb.sec4Heading}`,
		"",
		sec4Intro,
		"",
		...renderTable(yearHeaders, yearRows, dash),
		"",
		hasPop && population ? cb.sec4PopulationNote : cb.sec4NoPopulationNote,
		fill(cb.sec4TrendLink, { path: trendRoute(locale) }),
		"",
	];

	const scheduleDebtSummary = buildCoreDebtSummary(ctx.inp.schedules, locale, budget.area.name);
	const reservesModel = prepareReservesSectionModel(ctx.inp.schedules, documents, locale);
	const thirdPartyCashNote = prepareThirdPartyCashNote(ctx.inp.schedules, locale);
	const hasReserves = Boolean(reservesModel);
	const overviewMeta = hasReserves ? cb.files.overview : cb.filesOverviewNoReserves;

	const debtRoute = briefTopicRoute(locale, "debt");
	const debtUrl = site ? new URL(debtRoute, site).href : debtRoute;
	const debtSummaryLines: string[] = [
		`## ${hasReserves ? cb.secOverviewDebtSummaryHeading : cb.secOverviewDebtOnlySummaryHeading}`,
		"",
		...(scheduleDebtSummary ? [clean(scheduleDebtSummary.sentence), ""] : []),
		...(reservesModel ? [clean(reservesModel.answerSentence), ""] : []),
		fill(hasReserves ? cb.secOverviewDebtMoreLink : cb.secOverviewDebtOnlyMoreLink, { path: debtUrl }),
		"",
	];

	const cashModel = ctx.inp.cashModel ?? null;
	const effectiveThirdParty = cashModel?.thirdPartyNote ?? thirdPartyCashNote;
	const cashBlock: SectionBlock[] =
		cashModel && cashModel.rows.length > 0
			? [
					{
						label: cb.overviewSections.cash,
						lines: [
							`## ${cb.secCashHeading}`,
							"",
							...(cashModel.answerSentence ? [clean(cashModel.answerSentence), ""] : []),
							...(cashModel.negativePlanNote ? [clean(cashModel.negativePlanNote), ""] : []),
							...(effectiveThirdParty ? [clean(effectiveThirdParty), ""] : []),
							...renderTable(
								[cb.secCashColYear, cb.secCashColStatus, cb.secCashColClosing, cb.secCashColNote],
								cashModel.rows.map((r) => [
									`${r.year}`,
									r.seriesKind === "accounts" ? r.docLabel : r.statusLabel,
									r.closingBalance !== null ? fmtEuro(r.closingBalance, locale, dash) : dash,
									r.note ?? dash,
								]),
								dash,
							),
							"",
							fill(cb.secCashPath, { path: `${trendRoute(locale)}#kasse` }),
							"",
						],
						contentTags: ["cash"],
					},
				]
			: [];

	const gapsBlockLines: string[] = [`## ${cb.sec12Heading}`, ""];
	const heldBackDocs = documents.filter((d) => d.held_back > 0);
	if (heldBackDocs.length) {
		gapsBlockLines.push(`### ${cb.sec12HeldBackHeading}`, "");
		for (const doc of heldBackDocs) {
			const hbSummary = findDocumentHeldBack(ctx.inp.caveats, doc.sha256);
			gapsBlockLines.push(
				`- ${fill(cb.sec12HeldBackDocLine, { docLabel: formatSupplementAwareDocLabel(doc.kind, doc.plan_year, locale, doc.supplement), detail: formatHeldBack(doc, locale, hbSummary) })}`,
			);
		}
		gapsBlockLines.push("");
	}
	const noAccYears = ctx.navYears
		.filter((fy) => !hasAccountsResult(fy))
		.map((fy) => fy.fiscal_year)
		.sort((a, b) => a - b);
	if (noAccYears.length) gapsBlockLines.push(`- ${fill(cb.sec12NoAccountsYears, { years: noAccYears.join(", ") })}`);
	if (ctx.planningYears.length)
		gapsBlockLines.push(
			`- ${fill(cb.sec12PlanningYears, { years: ctx.planningYears.map((fy) => fy.fiscal_year).join(", ") })}`,
		);
	if (!hasPop) gapsBlockLines.push(`- ${cb.sec12MissingPopulation}`);
	if (!financeStats) gapsBlockLines.push(`- ${cb.sec12MissingFinanceStats}`);
	for (const l of cb.sec12FixedLimits) gapsBlockLines.push(`- ${l}`);
	gapsBlockLines.push(
		"",
		fill(cb.sec12WhomToAsk, { municipality: budget.area.name, documentsUrl: ctx.documentsUrl }),
		"",
	);

	const otherFileLinksLines: string[] = [
		`## ${cb.otherFilesHeading}`,
		"",
		...otherFiles
			.filter((file) => !file.isIndex)
			.map((f) => `- ${f.promptLabel}: ${site ? new URL(f.path, site).href : f.path}`),
	];

	const sourcesBlockLines: string[] = [
		`## ${cb.sourcesHeading}`,
		"",
		`- ${cb.metaStatus}: ${fill(cb.metaStatusText, { municipality: budget.area.name, documentsUrl: ctx.documentsUrl })}`,
		...renderLicenceLines(ctx),
	];
	sourcesBlockLines.push(`- ${cb.metaGlossary}: ${routes.glossary[locale]}`, "", ...otherFileLinksLines);

	const blocks: SectionBlock[] = [
		{ label: cb.overviewSections.years, lines: yearsBlockLines, contentTags: ["years"] },
		{
			label: hasReserves ? cb.overviewSections.debtSummary : cb.overviewSections.debtOnlySummary,
			lines: debtSummaryLines,
			contentTags: hasReserves ? ["debt", "reserves"] : ["debt"],
		},
		...cashBlock,
		{ label: cb.overviewSections.gaps, lines: gapsBlockLines, contentTags: ["gaps"] },
		{ label: cb.overviewSections.sources, lines: sourcesBlockLines, contentTags: ["sources"] },
	];

	const single = wrapBriefFile(
		ctx,
		{
			topic: "overview",
			part: briefTopicPart.overview[locale],
			...overviewMeta,
			bodyLines: blocks.flatMap((b) => b.lines),
		},
		false,
	);
	if (single.chars <= ctx.maxChars) return [single];

	return buildSectionSplittableFiles(ctx, "overview", blocks, {
		extraIndexLines: otherFileLinksLines,
		metaOverride: overviewMeta,
	});
}

// ── File 1b: Debt, new loans, repayment, interest and reserves (S3) ──

function renderDebtFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, t, dash, allYearsAsc, planByYear, fsModel } = ctx;
	const { financeStats, documents, budget, wholeBudgetInterest, series } = ctx.inp;

	const invTrendByYear = new Map((series?.investments_years ?? []).map((entry) => [entry.fiscal_year, entry]));
	const loanRows = allYearsAsc.map((fy) => {
		const fin = invTrendByYear.get(fy.fiscal_year)?.figures ?? null;
		const intr = yearInterest(fy, wholeBudgetInterest);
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
	const loansBodyLines: string[] = [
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
	];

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
	const debtHist = financeStats?.history?.debt ?? null;
	const debtSeriesNames: Record<string, string> = {};
	if (debtHist?.total_code) debtSeriesNames[debtHist.total_code] = flatLabel(cb.sec6DebtColTotal);
	if (debtHist?.non_public_code) {
		debtSeriesNames[debtHist.non_public_code] = flatLabel(cb.sec6DebtColNonPublic);
	}
	if (debtHist?.per_resident_code) {
		debtSeriesNames[debtHist.per_resident_code] = flatLabel(cb.sec6DebtColPerResPrimary);
	}
	if (debtHist?.per_resident_alt_code) {
		debtSeriesNames[debtHist.per_resident_alt_code] = flatLabel(cb.sec6DebtColPerResStat);
	}
	const debtCodes = new Set(Object.keys(debtSeriesNames));

	const buildOfficialDebtBody = (opts: { compactIntro?: boolean }): string[] => {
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
								`${bn.year} (${flatLabel(cb.sec6DebtColPerResPrimary)}): ${summarizeCompactBreak(bn.kind, bn.text)}`,
						)
						.join(" | ");
		const srcList = [
			...new Set((debtSources.length > 0 ? debtSources : financeStats.sources).map((s) => s.publisher)),
		].join("; ");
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
				devPath: `${trendRoute(locale)}#schulden`,
			}),
			"",
		];
	};

	const scheduleDebtSummary = buildCoreDebtSummary(ctx.inp.schedules, locale, budget.area.name);
	const extractedSchedDebt = extractScheduleDebtData(ctx.inp.schedules);
	const maturityModel = prepareDebtMaturityModel(ctx.inp.schedules, documents, locale);
	const reservesModel = prepareReservesSectionModel(ctx.inp.schedules, documents, locale);

	const buildScheduleDebtBody = (): string[] | null => {
		if (!scheduleDebtSummary || !extractedSchedDebt) return null;
		const debtSec = prepareScheduleDebtSection({
			schedules: ctx.inp.schedules,
			financeStats,
			documents,
			municipality: budget.area.name,
			yearsAsc: [],
			locale,
		});
		const sourceLabels = (debtSec?.scheduleSources ?? []).map((s) => s.label);
		const headers = [
			cb.sec6DebtColYear,
			cb.sec6ScheduleDebtColCoreLoans,
			cb.sec6ScheduleDebtColCashLoans,
			cb.sec6ScheduleDebtColCoreSum,
			...(extractedSchedDebt.hasPublicInst ? [cb.sec6ScheduleDebtColPublicInst] : []),
			...(extractedSchedDebt.hasMunicipalEnt ? [cb.sec6ScheduleDebtColEnterprises] : []),
		];
		const rows = extractedSchedDebt.years.map((rec) => [
			`${rec.year}${rec.kind === "planned" ? " (Plan)" : ""}`,
			fmtEuro(rec.coreLoansEur, locale, dash),
			fmtEuro(rec.cashLoansEur, locale, dash),
			fmtEuro(rec.coreSumEur, locale, dash),
			...(extractedSchedDebt.hasPublicInst ? [fmtEuro(rec.publicInstEur, locale, dash)] : []),
			...(extractedSchedDebt.hasMunicipalEnt ? [fmtEuro(rec.municipalEntEur, locale, dash)] : []),
		]);
		const maturityNotes = maturityModel?.diffDisclosure?.plainNotes ?? [];
		const shownScheduleYears = new Set(extractedSchedDebt.years.map((rec) => rec.year));
		const formattedFootnotes = formatEnterpriseFootnotes(extractedSchedDebt, locale, shownScheduleYears);
		return [
			clean(scheduleDebtSummary.sentence),
			"",
			...(sourceLabels.length > 0 ? [fill(cb.sec6ScheduleDebtSources, { sources: sourceLabels.join(", ") }), ""] : []),
			...(maturityModel ? [clean(maturityModel.sentence), ""] : []),
			...(maturityNotes.length > 0 ? [...maturityNotes.map((n) => clean(n)), ""] : []),
			...renderTable(headers, rows, dash),
			...(formattedFootnotes.length > 0 ? ["", ...formattedFootnotes.map((fn) => clean(fn))] : []),
			"",
			fill(cb.sec6ScheduleDebtPage, { devPath: `${trendRoute(locale)}#schulden` }),
			"",
		];
	};

	const scheduleDebtBody = buildScheduleDebtBody();
	const hasOfficialDebtStats = Boolean(fsModel?.debtChart?.tableRows.length && financeStats);
	const reservesBlock: SectionBlock[] = reservesModel
		? [
				{
					label: cb.overviewSections.reserves,
					lines: [
						`## ${cb.secReservesHeading}`,
						"",
						clean(reservesModel.answerSentence),
						clean(reservesModel.explainerSentence),
						...(reservesModel.provisionsSentence ? ["", clean(reservesModel.provisionsSentence)] : []),
						"",
						...renderTable(
							[cb.secReservesColYear, ...reservesModel.columns.map((c) => c.label)],
							reservesModel.tableRows.map((r) => [
								`${r.year}`,
								...r.cells.map((c) => (c.state === "value" ? clean(c.formatted.exact) : dash)),
							]),
							dash,
						),
						"",
						fill(cb.secReservesPath, { path: `${trendRoute(locale)}#ruecklagen` }),
						"",
					],
					contentTags: ["reserves"],
				},
			]
		: [];

	const makeDebtBlocks = (opts: { compactIntro?: boolean }): SectionBlock[] => {
		const blocks: SectionBlock[] = [];
		if (scheduleDebtBody) {
			blocks.push({
				label: cb.overviewSections.scheduleDebt,
				lines: [`## ${cb.sec6Heading}`, "", `### ${cb.sec6ScheduleDebtHeading}`, "", ...scheduleDebtBody],
				standaloneLines: [`## ${cb.sec6Heading}`, "", `### ${cb.sec6ScheduleDebtHeading}`, "", ...scheduleDebtBody],
				contentTags: ["debt"],
			});
			blocks.push({
				label: cb.overviewSections.loans,
				lines: [`### ${cb.sec6LoansHeading}`, "", ...loansBodyLines],
				standaloneLines: [`## ${cb.sec6LoansHeading}`, "", ...loansBodyLines],
				contentTags: ["loans", "interest", "debt"],
			});
			if (hasOfficialDebtStats) {
				blocks.push({
					label: cb.overviewSections.debt,
					lines: [`### ${cb.sec6DebtHeading}`, "", ...buildOfficialDebtBody(opts)],
					standaloneLines: [`## ${cb.sec6DebtHeading}`, "", ...buildOfficialDebtBody(opts)],
					contentTags: ["debt"],
				});
			}
		} else {
			blocks.push({
				label: cb.overviewSections.loans,
				lines: [`## ${cb.sec6Heading}`, "", `### ${cb.sec6LoansHeading}`, "", ...loansBodyLines],
				standaloneLines: [`## ${cb.sec6Heading}`, "", `### ${cb.sec6LoansHeading}`, "", ...loansBodyLines],
				contentTags: ["loans", "interest", "debt"],
			});
			blocks.push({
				label: cb.overviewSections.debt,
				lines: [`### ${cb.sec6DebtHeading}`, "", ...buildOfficialDebtBody(opts)],
				standaloneLines: [`## ${cb.sec6DebtHeading}`, "", ...buildOfficialDebtBody(opts)],
				contentTags: ["debt"],
			});
		}
		blocks.push(...reservesBlock, {
			label: cb.overviewSections.sources,
			lines: [`## ${cb.sourcesHeading}`, "", ...renderLicenceLines(ctx), ""],
			contentTags: ["sources"],
		});
		return blocks;
	};

	const hasScheduleDebt = Boolean(scheduleDebtBody);
	const hasReserves = Boolean(reservesModel);
	const debtMeta =
		hasScheduleDebt && hasReserves
			? cb.files.debt
			: hasScheduleDebt
				? cb.filesDebtScheduleNoReserves
				: hasReserves
					? cb.filesDebtNoScheduleWithReserves
					: cb.filesDebtNoSchedules;

	const fullBlocks = makeDebtBlocks({});
	const fullSingle = wrapBriefFile(
		ctx,
		{
			topic: "debt",
			part: briefTopicPart.debt[locale],
			...debtMeta,
			bodyLines: fullBlocks.flatMap((b) => b.lines),
		},
		false,
	);
	if (fullSingle.chars <= ctx.maxChars) return [fullSingle];

	if (hasOfficialDebtStats) {
		const compactBlocks = makeDebtBlocks({ compactIntro: true });
		const compactSingle = wrapBriefFile(
			ctx,
			{
				topic: "debt",
				part: briefTopicPart.debt[locale],
				...debtMeta,
				bodyLines: compactBlocks.flatMap((b) => b.lines),
			},
			false,
		);
		if (compactSingle.chars <= ctx.maxChars) return [compactSingle];
	}

	return buildSectionSplittableFiles(ctx, "debt", fullBlocks, {
		metaOverride: debtMeta,
		promptLabelForPart: (_partNum, sections) =>
			fill(cb.splitPromptLabel, { label: debtMeta.promptLabel, areas: sections.join(", ") }),
	});
}

// ── File 2: Taxes, levies and grants (splits by section if > maxChars) ──

function renderTaxesFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, t, dash, navYearsAsc, planByYear, fsModel } = ctx;
	const { taxOverview } = ctx.inp;
	const blocks: SectionBlock[] = [];
	const ratesLines: string[] = [];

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
			const flatRateLabel = (s: string) => s.replace(/[()]/g, "").replace(/\s+/g, " ").trim();
			for (const ind of ctx.inp.financeStats?.indicators ?? []) {
				if (!ind.subject?.endsWith("_rate")) continue;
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
			ratesLines.push(
				`## ${cb.sec5RatesHeading}`,
				"",
				fill(cb.sec5RatesPathNote, {
					path: statisticsRoute(locale),
					devPath: `${trendRoute(locale)}#steuersaetze`,
				}),
				...(rateBreakParts.length > 0
					? ["", fill(cb.sec5RatesBreaksNote, { breaks: rateBreakParts.join(" | ") })]
					: []),
				"",
				...renderTable([cb.sec5ColKind, cb.sec5ColRate], rateRows, dash),
				"",
			);
			blocks.push({ label: cb.sec5RatesHeading, lines: ratesLines, contentTags: ["rates"] });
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

	const incomeByYear = ctx.inp.incomeByYear ?? new Map<number, Income>();

	const addDet = (
		vals: Map<string, number>,
		cat: Cat,
		item: string,
		label: string,
		displayLabel: string | null | undefined,
		labelTruncated: boolean | undefined,
		amt: number,
	) => {
		const nl =
			item || label.trim().length > 0
				? formatApiAccountLabel({ item, label, display_label: displayLabel, label_truncated: labelTruncated }, locale)
						.label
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
		const income = incomeByYear.get(fy.fiscal_year);
		if (!income) continue;
		const accOnly = hasAccountsResult(fy) && !hasPlanActualColumn(fy);
		const src = accOnly ? fy.planned : fy.best;
		const view = accOnly
			? income.planned
			: income.default.source_basis === "accounts"
				? income.plan_actual
				: income.default;
		if (!src || !view) continue;

		const taxesKind = findIncomeKindBySlug(view, KIND_SLUG_TAXES);
		const transfersKind = findIncomeKindBySlug(view, KIND_SLUG_TRANSFERS);
		const levies = view.levies;
		if (taxesKind) taxKindRouteRef = taxesKind;
		if (transfersKind) transferKindRouteRef = transfersKind;

		const tovMeta =
			taxesKind?.tax_overview_source ?? transfersKind?.tax_overview_source ?? levies?.transfers.tax_overview_source;

		const fillFromOriginalView = (target: Map<string, number>, origView: IncomeView): void => {
			const origTax = findIncomeKindBySlug(origView, KIND_SLUG_TAXES);
			const origTr = findIncomeKindBySlug(origView, KIND_SLUG_TRANSFERS);
			const origLev = origView.levies?.transfers;
			for (const l of origTax?.accounts ?? []) {
				if (!l.is_row_fallback && l.item) {
					addDet(target, "tax", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
				}
			}
			for (const l of origTr?.accounts ?? []) {
				if (!l.is_row_fallback && l.item) {
					addDet(target, "transfer", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
				}
			}
			for (const l of origLev?.accounts ?? []) {
				if (l.item) {
					addDet(target, "levy", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
				}
			}
		};

		// When a partial preliminary-report overview covers some accounts of a row while
		// other accounts remain dropped (R2 L1 / R3 D1), keep an explicit original-plan
		// column sourced from `income.original_plan` alongside the in-force rounded column.
		let partialOrigVals: Map<string, number> | null = null;
		if (
			tovMeta &&
			(Boolean(income.original_plan) ||
				(taxesKind?.dropped_original_accounts.length ?? 0) > 0 ||
				(transfersKind?.dropped_original_accounts.length ?? 0) > 0)
		) {
			const origVals = new Map<string, number>();
			if (income.original_plan) {
				fillFromOriginalView(origVals, income.original_plan);
			}
			if (!origVals.size) {
				for (const l of taxesKind?.all_dropped_original_accounts ?? [])
					addDet(origVals, "tax", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
				for (const l of transfersKind?.all_dropped_original_accounts ?? [])
					addDet(origVals, "transfer", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
				for (const l of levies?.transfers.dropped_original_accounts ?? [])
					addDet(origVals, "levy", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
			}
			if (origVals.size) {
				partialOrigVals = origVals;
			}
		}

		if (tovMeta) {
			const rowSums = (
				[
					[taxesKind?.row ?? null, taxesKind?.label ?? null, taxesKind?.check.printed_row_eur ?? null],
					[transfersKind?.row ?? null, transfersKind?.label ?? null, transfersKind?.check.printed_row_eur ?? null],
					[
						levies?.transfers.row ?? null,
						levies?.transfers.row_label ?? (levies?.transfers.accounts[0] ? cb.sec5CatLevy : null),
						levies?.transfers.check.printed_row_eur ?? null,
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
			const inForceColHeader = fill(
				src.role === "actual"
					? src.figure_kind === "preliminary_result"
						? cb.sec5YearColProvisional
						: cb.sec5YearColActual
					: cb.sec5YearColPlan,
				{
					year: fy.fiscal_year,
				},
			);
			const origColHeader = fill(cb.sec5YearColOrigPlan, { year: fy.fiscal_year });
			suppNotes.push(
				partialOrigVals?.size && rowSums.length
					? fill(cb.sec5TaxOverviewTwoColsNote, {
							year: fy.fiscal_year,
							inForceCol: inForceColHeader,
							origCol: origColHeader,
							ordinal: formatOrdinal(tovMeta.supplement, locale),
							sourcePlanYear: tovMeta.source_plan_year,
							page: tovMeta.page,
							rowSums: rowSums.join(", "),
						})
					: rowSums.length
						? fill(cb.sec5TaxOverviewRowSumsNote, {
								year: fy.fiscal_year,
								ordinal: formatOrdinal(tovMeta.supplement, locale),
								sourcePlanYear: tovMeta.source_plan_year,
								page: tovMeta.page,
								rowSums: rowSums.join(", "),
							})
						: fill(t.income.taxOverviewSourceNote, {
								year: fy.fiscal_year,
								ordinal: formatOrdinal(tovMeta.supplement, locale),
								sourcePlanYear: tovMeta.source_plan_year,
								page: tovMeta.page,
							}),
			);
		}

		const vals = new Map<string, number>();
		for (const l of taxesKind?.accounts ?? []) {
			if (!l.is_row_fallback && l.item) {
				addDet(vals, "tax", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
			}
		}
		for (const l of transfersKind?.accounts ?? []) {
			if (!l.is_row_fallback && l.item) {
				addDet(vals, "transfer", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
			} else if (l.is_row_fallback && transfersKind?.tax_overview_source && l.amount_eur > 0) {
				addDet(vals, "transfer", "__remainder__", cb.sec5PartialRemainderRowLabel, null, false, l.amount_eur);
			}
		}
		for (const l of levies?.transfers.accounts ?? []) {
			if (l.item) {
				addDet(vals, "levy", l.item, l.label, l.display_label, l.label_truncated, l.amount_eur);
			}
		}

		let origFallback = false;
		if (!vals.size) {
			if (income.original_plan) {
				fillFromOriginalView(vals, income.original_plan);
			}
			if (!vals.size) {
				for (const l of taxesKind?.all_dropped_original_accounts ?? [])
					addDet(vals, "tax", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
				for (const l of transfersKind?.all_dropped_original_accounts ?? [])
					addDet(vals, "transfer", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
				for (const l of levies?.transfers.dropped_original_accounts ?? [])
					addDet(vals, "levy", l.item, l.label, l.display_label, l.label_truncated, l.original_amount_eur);
			}
			if (vals.size) {
				origFallback = true;
				const sums = (
					[
						[taxesKind?.row ?? null, taxesKind?.check.printed_row_eur ?? null, taxesKind?.label ?? null],
						[transfersKind?.row ?? null, transfersKind?.check.printed_row_eur ?? null, transfersKind?.label ?? null],
						[
							levies?.transfers.row ?? null,
							levies?.transfers.check.printed_row_eur ?? null,
							levies?.transfers.row_label ?? null,
						],
					] as const
				)
					.filter(([rn, sum, lbl]) => rn !== null && sum !== null && lbl)
					.map(([rn, sum, lbl]) =>
						fill(cb.sec5RowSumEntry, {
							label: normalizePrintedLabel(lbl as string),
							row: rn as number,
							amount: fmtEuro(sum, locale, dash),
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
			const hasT = Boolean(taxesKind?.has_drilldown);
			const hasTr = Boolean(transfersKind?.has_drilldown);
			const hasL = Boolean(levies?.transfers.accounts.some((l) => l.amount_eur !== 0));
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
				? src.figure_kind === "preliminary_result"
					? cb.sec5YearColProvisional
					: cb.sec5YearColActual
				: cb.sec5YearColPlan;
		dCols.push({ year: fy.fiscal_year, header: fill(hTpl, { year: fy.fiscal_year }), values: vals });
	}

	const catOrd: Record<Cat, number> = { tax: 0, transfer: 1, levy: 2 };
	const catLbl: Record<Cat, string> = { tax: cb.sec5CatTax, transfer: cb.sec5CatTransfer, levy: cb.sec5CatLevy };
	const metas = [...dMeta.values()]
		.filter((m) => dCols.some((c) => (c.values.get(m.key) ?? 0) !== 0))
		.sort((a, b) => catOrd[a.cat] - catOrd[b.cat] || b.latest - a.latest || a.label.localeCompare(b.label, "de-DE"));

	const detailsLines: string[] = [];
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
		detailsLines.push(`## ${cb.sec5DetailsHeading}`, "");
		if (segs.length) detailsLines.push(`${cb.sec5DetailsPathPrefix} ${segs.join(", ")}.`);
		detailsLines.push(...planPathLines);
		if (accOnlyYears.length)
			detailsLines.push(fill(cb.sec5DetailsAccountsOnlyNote, { years: formatYearRanges(accOnlyYears) }));
		detailsLines.push(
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
		detailsLines.push(cb.sec5NoDetailsNote, "");
	}
	blocks.push({
		label: cb.sec5DetailsHeading,
		lines: detailsLines,
		contentTags: ["taxes", "transfers", "levies"],
	});

	const kindCols: { year: number; header: string; supp: boolean; byRow: Map<number, number> }[] = [];
	const kindLabels = new Map<number, string>();
	for (const fy of navYearsAsc) {
		const income = incomeByYear.get(fy.fiscal_year);
		if (!income || positiveIncomeKinds(income.default).length === 0) continue;
		const supp = suppNumber(fy, planByYear) !== null;
		const header = fill(
			fy.status === "actual"
				? income.default.figure_kind === "preliminary_result"
					? cb.sec5YearColProvisional
					: cb.sec5YearColActual
				: supp
					? cb.sec5YearColPlanSupp
					: cb.sec5YearColPlan,
			{ year: fy.fiscal_year },
		);
		const byRow = new Map<number, number>();
		for (const it of income.default.kinds) {
			if (it.amount_eur === null || it.amount_eur === 0) continue;
			byRow.set(it.row, it.amount_eur);
			kindLabels.set(it.row, normalizePrintedLabel(it.label));
		}
		kindCols.push({ year: fy.fiscal_year, header, supp, byRow });
	}
	const kindsLines: string[] = [];
	if (kindCols.length && kindLabels.size) {
		const newest = kindCols[kindCols.length - 1];
		const rows = [...kindLabels.entries()]
			.sort((a, b) => (newest.byRow.get(b[0]) ?? -Infinity) - (newest.byRow.get(a[0]) ?? -Infinity) || a[0] - b[0])
			.map(([r, label]) => [
				label,
				...kindCols.map((c) => (c.byRow.has(r) ? fmtEuro(c.byRow.get(r), locale, dash) : dash)),
			]);
		const pat = incomeRoute(locale, SENTINEL_YEAR, "default").replace(String(SENTINEL_YEAR), cb.yearPlaceholder);
		kindsLines.push(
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
		kindsLines.push(cb.sec5NoDataNote);
	}
	blocks.push({ label: cb.sec5KindsHeading, lines: kindsLines, contentTags: ["income-kinds"] });

	return buildSectionSplittableFiles(ctx, "taxes", blocks, {
		promptLabelForPart: (_partNum, sections) =>
			fill(cb.splitPromptLabel, { label: cb.files.taxes.promptLabel, areas: sections.join(", ") }),
	});
}

// ── File 3: Tasks (areas and product groups, splittable by main area) ──

function collectAreasAndGroups(
	idx: LensIndex,
	col: ColumnRef,
	year: number,
	locale: Locale,
	unassigned: string,
	samePlanActCol?: ColumnRef | null,
) {
	const out: (AreaTag & {
		id: string;
		kind: Node["kind"];
		isArea: boolean;
		code: string;
		label: string;
		exp: number | null;
		inc: number | null;
		samePlanActExp: number | null;
		samePlanActInc: number | null;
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
			const samePlanActFig = samePlanActCol ? getColumnFigure(node.figures, samePlanActCol) : undefined;
			out.push({
				areaCode: aCode,
				areaLabel: aLabel,
				id: node.id,
				kind: node.kind,
				isArea,
				code,
				label,
				exp: fig?.expenses ?? null,
				inc: fig?.income ?? null,
				samePlanActExp: samePlanActFig?.expenses ?? null,
				samePlanActInc: samePlanActFig?.income ?? null,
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

	const samePlanActual = Boolean(actTarget && actTarget.best.plan_year === planTarget.best.plan_year);
	const samePlanActCol: ColumnRef | null =
		samePlanActual && actTarget ? { fiscalYear: actTarget.fiscal_year, role: actTarget.best.role } : null;
	const planRows = planIdx
		? collectAreasAndGroups(planIdx, planCol, planTarget.fiscal_year, locale, cb.unassignedAreaLabel, samePlanActCol)
		: [];

	// Read cross-year actual figures strictly from the API's `getSeries` (matched by node ID in Python);
	// never join two plans by kind:code in TypeScript and never pair `unassigned` across different plans.
	const actSeriesRows: {
		areaCode: string;
		areaLabel: string;
		id: string;
		kind: "area" | "group";
		isArea: boolean;
		code: string;
		label: string;
		exp: number | null;
		inc: number | null;
		path: string;
	}[] = [];
	const actById = new Map<string, { exp: number | null; inc: number | null; path: string | undefined }>();
	if (actTarget && ctx.inp.series) {
		for (const sn of ctx.inp.series.nodes) {
			if (sn.kind !== "area" && sn.kind !== "group") continue;
			const yr = sn.years.find((y) => y.fiscal_year === actTarget.fiscal_year);
			const bp = yr?.actual ?? null;
			if (!bp) continue;
			const actPath =
				yr?.level_target && !yr.level_target.is_root_fallback
					? lensRoute(locale, actTarget.fiscal_year, "task", sn.id, "default")
					: yearRoute(locale, actTarget.fiscal_year, "default");
			actById.set(sn.id, { exp: bp.expenses_eur, inc: bp.income_eur, path: actPath });
			const areaTrail = sn.trail.find((tr) => tr.kind === "area");
			actSeriesRows.push({
				areaCode: (areaTrail?.code ?? sn.code ?? "").trim(),
				areaLabel: areaTrail?.label ?? sn.label,
				id: sn.id,
				kind: sn.kind,
				isArea: sn.kind === "area",
				code: (sn.code ?? "").trim(),
				label: sn.label,
				exp: bp.expenses_eur,
				inc: bp.income_eur,
				path: actPath,
			});
		}
	}

	const combined = Boolean(planRows.length && actTarget && (actById.size > 0 || samePlanActual));
	const seenIds = new Set<string>();
	const mergePath = (p?: string, a?: string) => {
		if (!p || !a || !actTarget) return p ?? a ?? "";
		const np = p.replace(`/${planTarget.fiscal_year}/`, `/${cb.yearPlaceholder}/`);
		const na = a.replace(`/${actTarget.fiscal_year}/`, `/${cb.yearPlaceholder}/`);
		return np === na ? np : `${p}; ${a}`;
	};
	const entries = [
		...planRows.map((p) => {
			seenIds.add(p.id);
			if (!combined || !actTarget) {
				return { ...p, pExp: p.exp, pInc: p.inc, aExp: null, aInc: null };
			}
			if (p.kind === "area" || p.kind === "group") {
				const a = actById.get(p.id);
				const actPath = a
					? samePlanActual
						? p.path.replace(`/${planTarget.fiscal_year}/`, `/${actTarget.fiscal_year}/`)
						: a.path
					: undefined;
				return {
					...p,
					pExp: p.exp,
					pInc: p.inc,
					aExp: a?.exp ?? null,
					aInc: a?.inc ?? null,
					path: mergePath(p.path, actPath),
				};
			}
			// `unassigned` is never paired across two different plans; same-plan actual column lives on the node itself.
			if (samePlanActual && (p.samePlanActExp !== null || p.samePlanActInc !== null)) {
				const actPath = p.path.replace(`/${planTarget.fiscal_year}/`, `/${actTarget.fiscal_year}/`);
				return {
					...p,
					pExp: p.exp,
					pInc: p.inc,
					aExp: p.samePlanActExp,
					aInc: p.samePlanActInc,
					path: mergePath(p.path, actPath),
				};
			}
			return { ...p, pExp: p.exp, pInc: p.inc, aExp: null, aInc: null };
		}),
		...(combined
			? actSeriesRows
					.filter((a) => !seenIds.has(a.id))
					.map((a) => ({
						...a,
						samePlanActExp: null,
						samePlanActInc: null,
						pExp: null,
						pInc: null,
						aExp: a.exp,
						aInc: a.inc,
					}))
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

// ── File 4: Curated everyday topics (splits by topic if > maxChars) ──

function renderTopicsFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, dash, navYears, planByYear } = ctx;
	const { topics } = ctx.inp;
	const missing = cb.notReported;
	const rawTaxesPath = briefTopicRoute(locale, "taxes");
	const taxesPath = ctx.inp.site ? new URL(rawTaxesPath, ctx.inp.site).href : rawTaxesPath;

	if (!topics.length) {
		return [
			wrapBriefFile(ctx, {
				topic: "topics",
				part: briefTopicPart.topics[locale],
				...cb.files.topics,
				bodyLines: [`## ${cb.sec8Heading}`, "", cb.sec8NoTopicsNote],
			}),
		];
	}

	const headerLines = [`## ${cb.sec8Heading}`, "", cb.sec8Intro, ""];
	const blocks: SectionBlock[] = topics.map((topic, idx) => {
		const topicLines: string[] = [];
		const synonyms = locale === "de" ? topic.synonyms_de : topic.synonyms_en;
		const topicYears = prepareTopicYears(topic, locale, "neutral");
		const droppedByYear = new Map<number, { row: number; label: string; amount: number }[]>();
		const pageYears: number[] = [];
		let newestFy: FiscalYear | null = null;

		for (const fy of navYears) {
			const yearData = findTopicYear(topic, fy.fiscal_year);
			if (!yearData?.has_page || yearData.parts.length === 0) continue;
			pageYears.push(fy.fiscal_year);
			const accParts = yearData.accounts;
			if (accParts && (accParts.mode === "rows-fallback" || accParts.mode === "partial-dropped")) {
				const rowSums = accParts.dropped_row_summaries.map((s) => ({
					row: s.row,
					label: normalizePrintedLabel(s.label),
					amount: s.amount_eur,
				}));
				if (rowSums.length) {
					droppedByYear.set(fy.fiscal_year, rowSums);
					continue;
				}
			}
			if (!newestFy) newestFy = fy;
		}

		const displayName = topicDisplayName(topic, locale);
		topicLines.push(`### ${displayName}`);
		if (synonyms.length) topicLines.push(`- ${cb.sec8SynonymsLabel}: ${synonyms.join(", ")}`);
		if (newestFy && !isTopicItemsMode(topic)) {
			const newestData = findTopicYear(topic, newestFy.fiscal_year);
			const status = fyStatus(newestFy, planByYear, locale);
			const summary =
				topic.measure === "interest"
					? fill(cb.sec8NewestSummaryInterest, {
							year: newestFy.fiscal_year,
							status,
							paid: fmtEuro(newestData?.interest_paid_eur ?? null, locale, missing),
							received: fmtEuro(newestData?.interest_income_eur ?? null, locale, missing),
							net: fmtEuro(newestData?.net_interest_eur ?? null, locale, missing, true),
						})
					: topic.measure === "income"
						? fill(cb.sec8NewestSummaryIncome, {
								year: newestFy.fiscal_year,
								status,
								income: fmtEuro(newestData?.amount_eur ?? null, locale, missing),
							})
						: fill(cb.sec8NewestSummaryExpenses, {
								year: newestFy.fiscal_year,
								status,
								expenses: fmtEuro(newestData?.amount_eur ?? null, locale, missing),
								income: fmtEuro(newestData?.own_income_eur ?? null, locale, missing),
								subsidy: fmtEuro(newestData?.subsidy_eur ?? null, locale, missing, true),
							});
			topicLines.push(`- ${summary}`);
		}

		let hasPlanning = false;
		const course = topicYears.rows.flatMap((r) => {
			if (r.isMissing || droppedByYear.has(r.year)) return [];
			const amt = r.isPlanning ? r.planningExact : (r.actualExact ?? r.plannedExact);
			if (!amt) return [];
			if (r.isPlanning) hasPlanning = true;
			const tag = r.isPlanning
				? cb.sec8TagPlanning
				: r.actualExact
					? r.actualIsProvisional
						? cb.sec8TagProvisional
						: cb.sec8TagActual
					: cb.sec8TagPlanned;
			return [`${r.year} (${tag}): ${clean(amt)}`];
		});
		if (course.length) {
			const lbl =
				topic.measure === "interest"
					? cb.sec8CourseLabelInterest
					: topic.measure === "income"
						? cb.sec8CourseLabelIncome
						: cb.sec8CourseLabelExpenses;
			topicLines.push(`- ${lbl}: ${course.join("; ")}`);
		}
		for (const [yr, sums] of [...droppedByYear.entries()].sort((a, b) => a[0] - b[0])) {
			const rowSums = sums
				.map((s) => fill(cb.sec5RowSumEntry, { label: s.label, row: s.row, amount: fmtEuro(s.amount, locale, dash) }))
				.join(", ");
			topicLines.push(`- ${fill(cb.sec8SupplementDroppedNote, { year: yr, rowSums, taxesPath })}`);
		}
		if (pageYears.length) {
			const pattern = topicRoute(locale, SENTINEL_YEAR, topic.id).replace(String(SENTINEL_YEAR), cb.yearPlaceholder);
			topicLines.push(
				`- ${fill(hasPlanning ? cb.sec8PagePattern : cb.sec8PagePatternNoPlanning, { pattern, years: formatYearRanges(pageYears), trendPath: trendRoute(locale) })}`,
			);
		}
		topicLines.push("");

		const topicAreaCodes = new Set<string>();
		for (const code of topic.codes ?? []) {
			const lead = code.trim().split(".")[0];
			if (/^\d+$/.test(lead)) topicAreaCodes.add(lead);
		}
		for (const yr of topic.years ?? []) {
			for (const part of yr.parts ?? []) {
				const rawCode = ("area_code" in part && typeof part.area_code === "string" ? part.area_code : part.code) ?? "";
				const lead = rawCode.trim().split(".")[0];
				if (/^\d+$/.test(lead)) topicAreaCodes.add(lead);
			}
		}
		const topicContentTags: string[] = [`topic:${topic.id}`];
		if (topic.measure === "interest") topicContentTags.push("interest");
		if (topic.measure === "income") topicContentTags.push("taxes");
		if ((topic.items?.length ?? 0) > 0) topicContentTags.push("levies", "taxes");

		return {
			label: displayName,
			lines: idx === 0 ? [...headerLines, ...topicLines] : topicLines,
			standaloneLines: [...headerLines, ...topicLines],
			...(topicAreaCodes.size > 0 ? { areaCodes: [...topicAreaCodes] } : {}),
			contentTags: topicContentTags,
		};
	});

	return buildSectionSplittableFiles(ctx, "topics", blocks, {
		promptLabelForPart: (_partNum, names) =>
			fill(cb.splitPromptLabel, { label: cb.files.topics.promptLabel, areas: names.join(", ") }),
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
		// A full address, so an assistant only inserts the slug; `baseUrl` is "/" without a site.
		const pathPattern = `${ctx.baseUrl === "/" ? "" : ctx.baseUrl}${unitRoute(
			locale,
			planTarget.fiscal_year,
			SENTINEL_SLUG,
			"default",
		).replace(SENTINEL_SLUG, `${pfx}${cb.slugPlaceholder}`)}`;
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
	const { inp, locale, cb, dash, planTarget, planIdx, planStatus } = ctx;
	const invView = inp.planTargetInvestments?.default ?? null;
	const fin = invView?.figures ?? null;
	const invPath = investmentsRoute(locale, planTarget.fiscal_year, "default");
	const invUnits =
		invView && invView.has_units_breakdown
			? prepareInvestmentUnits({
					view: invView,
					index: planIdx,
					fiscalYear: planTarget.fiscal_year,
					unitView: "default",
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
	const carryoverLines: string[] = [];
	const sortedAccYears = [...inp.accountsByYear.keys()].sort((a, b) => a - b);
	for (const yr of sortedAccYears) {
		const acc = inp.accountsByYear.get(yr);
		const coModel = acc ? prepareCarryoverModel(acc, locale, { statementFilter: "all" }) : null;
		if (!coModel || coModel.authorisationCount === 0) continue;
		const distinctEntries = [
			...coModel.investingEntries,
			...coModel.financingEntries,
			...(coModel.operatingResultEntries.length > 0
				? coModel.operatingResultEntries
				: coModel.operatingFinancialEntries),
		];
		const listed = distinctEntries.map((e) => `${e.label}: ${clean(e.amountExact)}`).join("; ");
		carryoverLines.push(
			`- ${fill(cb.secCarryoverYearLine, { year: yr, path: `${investmentsRoute(locale, yr, "default")}#${ctx.t.carryover.sectionId}`, items: listed })}`,
		);
	}
	const carryoverTail =
		carryoverLines.length > 0
			? ["", `### ${cb.secCarryoverHeading}`, "", cb.secCarryoverIntro, "", ...carryoverLines]
			: [];

	return buildAreaSplittableFiles(ctx, "investments", items, (subset) => {
		if (!subset.length) return [heading, "", ...summary, cb.sec10NoInvestmentsNote, ...carryoverTail];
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
			...carryoverTail,
		];
	});
}

// ── File 7: Supplementary budgets (before and after; splits by plan year if > 9,000 chars) ──

function renderSupplementsFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, dash } = ctx;
	const models = (ctx.inp.supplements?.plans ?? [])
		.filter((p) => p.supplements.length > 0)
		.map((p) => formatSupplementPageModel(p, locale));

	if (!models.length) {
		return [
			wrapBriefFile(ctx, {
				topic: "supplements",
				part: briefTopicPart.supplements[locale],
				...cb.files.supplements,
				bodyLines: [`## ${cb.sec11Heading}`, "", cb.sec11NoSupplementsNote],
			}),
		];
	}

	const renderPlanModelLines = (m: (typeof models)[number]): string[] => {
		const out: string[] = [];
		const suppPath = supplementRoute(locale, m.planYear);
		const sub = m.latestSupplement.dateFormatted
			? fill(cb.sec11Subheading, {
					docLabel: m.latestSupplement.label,
					date: m.latestSupplement.dateFormatted,
					path: suppPath,
				})
			: fill(cb.sec11SubheadingNoDate, { docLabel: m.latestSupplement.label, path: suppPath });
		out.push(`### ${sub}`, "");
		const overall = [...m.resultRows, ...m.financialRows]
			.filter((r) => r.changed || r.key === "income" || r.key === "expenses" || r.key === "result")
			.map((r) => [r.label, clean(r.originalExact), clean(r.inForceExact), clean(r.diffExact), r.sourceNote ?? dash]);
		if (overall.length) {
			out.push(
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
			out.push(`#### ${cb.sec11UnitsHeading}`, "");
			if (pfx) out.push(fill(cb.sec11UnitsPathPrefixNote, { prefix: pfx, slugPlaceholder: cb.slugPlaceholder }), "");
			out.push(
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
			if (rest > 0) out.push(fill(cb.sec11MoreUnitsNote, { count: rest, path: suppPath }), "");
		}
		return out;
	};

	const blocks: SectionBlock[] = models.map((m, idx) => {
		const modelLines = renderPlanModelLines(m);
		return {
			label: String(m.planYear),
			lines: idx === 0 ? [`## ${cb.sec11Heading}`, "", ...modelLines] : modelLines,
			standaloneLines: [`## ${cb.sec11Heading}`, "", ...modelLines],
		};
	});

	return buildSectionSplittableFiles(ctx, "supplements", blocks, {
		promptLabelForPart: (_partNum, years) =>
			fill(cb.splitPromptLabel, { label: cb.files.supplements.promptLabel, areas: years.join(", ") }),
	});
}

// ── File 8: Key budget terms (one-sentence glossary definitions; splits cleanly if > maxChars) ──

function renderTermsFiles(ctx: BriefCtx): CompactBriefFile[] {
	const { locale, cb, t } = ctx;
	const entries = t.pages.glossary.terms.map((entry) =>
		entry.germanTerm
			? `- **${entry.term} (${entry.germanTerm})**: ${entry.short}`
			: `- **${entry.term}**: ${entry.short}`,
	);
	const footer = ["", `- ${cb.metaGlossary}: ${routes.glossary[locale]}`];
	const single = wrapBriefFile(
		ctx,
		{
			topic: "terms",
			part: briefTopicPart.terms[locale],
			...cb.files.terms,
			bodyLines: [`## ${cb.sec3Heading}`, "", ...entries, ...footer],
		},
		false,
	);
	if (single.chars <= ctx.maxChars) return [single];

	// Pack glossary terms into alphabetical chunks when a tight maxChars forces a split.
	const blocks: SectionBlock[] = entries.map((line, idx) => ({
		label: t.pages.glossary.terms[idx]?.term ?? String(idx + 1),
		lines: idx === 0 ? [`## ${cb.sec3Heading}`, "", line] : [line],
		standaloneLines: [`## ${cb.sec3Heading}`, "", line],
	}));
	blocks[blocks.length - 1] = {
		...blocks[blocks.length - 1],
		lines: [...blocks[blocks.length - 1].lines, ...footer],
		standaloneLines: [...(blocks[blocks.length - 1].standaloneLines ?? []), ...footer],
	};
	return buildSectionSplittableFiles(ctx, "terms", blocks, {
		promptLabelForPart: (partNum) => fill(cb.splitTitle, { title: cb.files.terms.promptLabel, partNum }),
		descriptionForPart: () => cb.files.terms.description,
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
		...renderDebtFiles(ctx),
		...renderTaxesFiles(ctx),
		...renderTasksFiles(ctx),
		...renderTopicsFiles(ctx),
		...renderUnitsFiles(ctx),
		...renderInvestmentsFiles(ctx),
		...renderSupplementsFiles(ctx),
		...renderTermsFiles(ctx),
	];
	return [...renderOverviewFiles(ctx, others), ...others];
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
	const [population, financeStats, topicsList, taxOverview] = await Promise.all([
		getPopulation(ars, selected.area.name),
		getFinanceStats(ars, selected.area.name),
		getTopics(ars),
		getTaxOverview(ars),
	]);
	const topics = topicsList.topics;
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
		const [budget, docList, series, supplements, caveats, schedules] = await Promise.all([
			getBudget(ars),
			listDocuments(ars),
			getSeries(ars),
			getSupplements(ars),
			getCaveats(ars),
			getSchedules(ars),
		]);
		const snapshots = await loadPlanSnapshots(ars, budget);
		const highlights = selectOverviewHighlights(budget);
		const planTargetYear = (highlights.newestPlan ?? highlights.featuredYear).fiscal_year;
		const [accountsByYear, incomeByYear, planTargetInvestments, cashInputs] = await Promise.all([
			(async () => {
				const map = new Map<number, AnnualAccounts>();
				await Promise.all(
					(budget.years ?? []).filter(hasAccountsResult).map(async (fy) => {
						map.set(fy.fiscal_year, await getAccounts(ars, fy.fiscal_year));
					}),
				);
				return map;
			})(),
			loadIncomeByYear(
				ars,
				(budget.years ?? []).map((fy) => fy.fiscal_year),
			),
			getInvestments(ars, planTargetYear),
			loadCashHistoryInputs(ars, budget),
		]);
		const cashModel = prepareCashHistoryModel({ ...cashInputs, schedules }, locale);
		return renderCompactBriefs({
			locale,
			site,
			budget,
			documents: docList.documents,
			snapshots,
			accountsByYear,
			incomeByYear,
			series,
			planTargetInvestments,
			supplements,
			caveats,
			population,
			financeStats,
			topics,
			wholeBudgetInterest: topicsList.whole_budget_interest,
			taxOverview,
			cashModel,
			schedules,
			maxChars,
		});
	})().catch((err) => {
		briefCache.delete(key);
		throw err;
	});
	briefCache.set(key, promise);
	return promise;
}
