// Every portal page and its address in each language, plus the external
// footer addresses (project site, source repository, legal pages). The
// navigation, language switch and hreflang tags read this module; files in
// src/pages/ must sit where it says.

import { type LensId, loadPortalConfigSync, type Statement } from "../lib/api/index.ts";
import { KIND_SLUG_TAXES, KIND_SLUG_TRANSFERS, type RowMetaLike, rowSlug } from "../lib/row-blocks.ts";
import type { Locale } from "./locales.ts";

export const routes = {
	home: { de: "/", en: "/en/" },
	questions: { de: "/fragen/", en: "/en/questions/" },
	data: { de: "/daten/", en: "/en/data/" },
	method: { de: "/methode/", en: "/en/method/" },
	glossary: { de: "/glossar/", en: "/en/glossary/" },
	askAi: { de: "/ki-fragen/", en: "/en/ask-ai/" },
} as const satisfies Record<string, Record<Locale, string>>;

/** Stable anchor ids for the questions on /fragen/ and /en/questions/. */
export const questionIds = [
	"haushalt-fehlbetrag",
	"schulden",
	"kassenbestand",
	"steuer-euro",
	"nachtrag",
	"groesste-ausgaben",
	"kitas-schulen",
	"investitionen",
	"grundsteuer-hebesaetze",
	"kreis-land-zinsen",
	"verwaltung-personal",
	"feuerwehr-strassen-sport-kultur",
	"ruecklagen-gemeindewerke",
	"gemeindevergleich",
	"fehler-mitreden",
] as const;

export type QuestionId = (typeof questionIds)[number];

/** Address of a specific question anchor on /fragen/ or /en/questions/. */
export function questionAnchor(locale: Locale, id: QuestionId): string {
	return `${routes.questions[locale]}#${id}`;
}

/** Topic identifiers for the split plain-text budget briefs. */
export type BriefTopicId =
	| "overview"
	| "debt"
	| "taxes"
	| "tasks"
	| "topics"
	| "units"
	| "investments"
	| "supplements"
	| "terms";

/** Plain route slug per brief topic and language (after `haushalt-` / `budget-`). */
export const briefTopicPart = {
	overview: { de: "kompakt", en: "brief" },
	debt: { de: "schulden", en: "debt" },
	taxes: { de: "steuern", en: "taxes" },
	tasks: { de: "aufgaben", en: "tasks" },
	topics: { de: "themen", en: "topics" },
	units: { de: "einheiten", en: "units" },
	investments: { de: "investitionen", en: "investments" },
	supplements: { de: "nachtrag", en: "supplements" },
	terms: { de: "begriffe", en: "terms" },
} as const satisfies Record<BriefTopicId, Record<Locale, string>>;

/** Root-relative address for a brief file part slug (`kompakt`, `steuern`, `einheiten-1`, ...). */
export function briefPartRoute(locale: Locale, part: string): string {
	return locale === "de" ? `/haushalt-${part}.txt` : `/en/budget-${part}.txt`;
}

/** Root-relative address for a brief topic (optionally with a 1-based main-area split index). */
export function briefTopicRoute(locale: Locale, topic: BriefTopicId, chunkIndex?: number): string {
	const base = briefTopicPart[topic][locale];
	const part = chunkIndex !== undefined ? `${base}-${chunkIndex}` : base;
	return briefPartRoute(locale, part);
}

/** Overview plain-text compact budget brief routes per language. */
export const compactBriefRoutes = {
	de: briefTopicRoute("de", "overview"),
	en: briefTopicRoute("en", "overview"),
} as const satisfies Record<Locale, string>;

/** Everyday AI web apps linked as plain external links on /ki-fragen/ and /en/ask-ai/ (no logos, no ?q= prefill). */
export const aiAppLinks = [
	{ id: "chatgpt", name: "ChatGPT", url: "https://chatgpt.com/" },
	{ id: "gemini", name: "Gemini", url: "https://gemini.google.com/" },
	{ id: "claude", name: "Claude", url: "https://claude.ai/" },
] as const;

export type PageKey = keyof typeof routes;

/** Whether a fiscal year route shows its default (`best`) view or its explicit `/plan/` view. */
export type YearViewMode = "default" | "plan";

export const lensPathSegment = {
	task: { de: "aufgabe", en: "task" },
	department: { de: "amt", en: "department" },
} as const satisfies Record<LensId, Record<Locale, string>>;

export const unitPathSegment = {
	de: "einheit",
	en: "unit",
} as const satisfies Record<Locale, string>;

export const incomePathSegment = {
	de: "einnahmen",
	en: "income",
} as const satisfies Record<Locale, string>;

export const expensesPathSegment = {
	de: "ausgaben",
	en: "expenses",
} as const satisfies Record<Locale, string>;

export const investmentsPathSegment = {
	de: "investitionen",
	en: "investments",
} as const satisfies Record<Locale, string>;

export const supplementPathSegment = {
	de: "nachtrag",
	en: "supplement",
} as const satisfies Record<Locale, string>;

export const directoryPathSegment = {
	de: "verzeichnis",
	en: "index",
} as const satisfies Record<Locale, string>;

export const topicPathSegment = {
	de: "themen",
	en: "topics",
} as const satisfies Record<Locale, string>;

export const trendPathSegment = {
	de: "verlauf",
	en: "trend",
} as const satisfies Record<Locale, string>;

export const cashSectionAnchor = "kasse";

/** Address of the cash-balance history section on the unified trend page. */
export function trendCashRoute(locale: Locale): string {
	return `${trendRoute(locale)}#${cashSectionAnchor}`;
}

export const reservesSectionAnchor = "ruecklagen";

/** Address of the equity & reserves history section on the unified trend page. */
export function trendReservesRoute(locale: Locale): string {
	return `${trendRoute(locale)}#${reservesSectionAnchor}`;
}

export const statisticsPathSegment = {
	de: "statistik",
	en: "statistics",
} as const satisfies Record<Locale, string>;

export const glossaryTermIds = [
	"haushaltsplan",
	"nachtragshaushalt",
	"ergebnisplan",
	"finanzplan",
	"ordentlicher-haushalt",
	"ertraege",
	"aufwendungen",
	"ergebnis",
	"fehlbetrag-ueberschuss",
	"ansatz",
	"ist-ergebnis",
	"vorlaeufiges-ergebnis",
	"finanzplanung",
	"teilplan",
	"produkt",
	"produktbereich-produktgruppe",
	"interne-leistungsbeziehungen",
	"verpflichtungsermaechtigung",
	"einwohner-amtlich",
	"kernhaushalt",
	"hebesatz",
	"umlage",
	"schulden-kredite",
	"kassenbestand",
	"kassenkredit",
	"uebertragene-ermaechtigungen",
	"investition",
	"zuweisung",
	"doppik",
	"kameralistik",
	"bruch-zeitreihe",
] as const;

export type GlossaryTermId = (typeof glossaryTermIds)[number];

function localePrefix(locale: Locale): string {
	return locale === "de" ? "" : "/en";
}

function yearPrefix(locale: Locale, fiscalYear: number, view: YearViewMode = "default"): string {
	return `${localePrefix(locale)}/${fiscalYear}${view === "plan" ? "/plan" : ""}`;
}

/** Address of a fiscal year's start page: /{year}/, /{year}/plan/ (de) or /en/{year}/, /en/{year}/plan/ (en). */
export function yearRoute(locale: Locale, fiscalYear: number, view: YearViewMode = "default"): string {
	return `${yearPrefix(locale, fiscalYear, view)}/`;
}

/** Alternate addresses in all locales for a fiscal year's start page. */
export function yearAlternates(fiscalYear: number, view: YearViewMode = "default"): Record<Locale, string> {
	return {
		de: yearRoute("de", fiscalYear, view),
		en: yearRoute("en", fiscalYear, view),
	};
}

/** Address of a lens root or a node with children under that lens.
 * The root of the task lens lives directly at /{year}/ (or /{year}/plan/),
 * never at /{year}/aufgabe/ (which is only a redirect stub). */
export function lensRoute(
	locale: Locale,
	fiscalYear: number,
	lens: LensId,
	nodeId?: string,
	view: YearViewMode = "default",
): string {
	if (lens === "task" && (!nodeId || nodeId === "root")) {
		return yearRoute(locale, fiscalYear, view);
	}
	const base = `${yearPrefix(locale, fiscalYear, view)}/${lensPathSegment[lens][locale]}/`;
	if (!nodeId || nodeId === "root") {
		return base;
	}
	return `${base}${nodeId}/`;
}

/** Alternate addresses in all locales for a lens root or node page. */
export function lensAlternates(
	fiscalYear: number,
	lens: LensId,
	nodeId?: string,
	view: YearViewMode = "default",
): Record<Locale, string> {
	return {
		de: lensRoute("de", fiscalYear, lens, nodeId, view),
		en: lensRoute("en", fiscalYear, lens, nodeId, view),
	};
}

/** Address of a budget unit detail page. */
export function unitRoute(locale: Locale, fiscalYear: number, slug: string, view: YearViewMode = "default"): string {
	return `${yearPrefix(locale, fiscalYear, view)}/${unitPathSegment[locale]}/${slug}/`;
}

/** Alternate addresses in all locales for a unit detail page. */
export function unitAlternates(
	fiscalYear: number,
	slug: string,
	view: YearViewMode = "default",
): Record<Locale, string> {
	return {
		de: unitRoute("de", fiscalYear, slug, view),
		en: unitRoute("en", fiscalYear, slug, view),
	};
}

/** Metadata identifying one statement kind for localized URL and CSV filename generation. */
export type KindRouteRef = RowMetaLike;

function requireKindSlug(kind: KindRouteRef, locale: Locale, fnName: string): string {
	const apiSlug = rowSlug(kind, locale);
	if (apiSlug) return apiSlug;
	const field = locale === "de" ? "slug_de" : "slug_en";
	const rowInfo = kind.row !== undefined ? ` row ${kind.row}` : "";
	throw new Error(
		`${fnName}: missing required API field "${field}" for kind${rowInfo}. ` +
			"Re-release and re-freeze the budget dataset (`haushalt release` then `haushalt freeze`) before building the portal.",
	);
}

/** Localized readable URL slug for an annual-accounts expense-kind drill-down page. */
export function expenseKindSlug(kind: KindRouteRef, locale: Locale): string {
	return requireKindSlug(kind, locale, "expenseKindSlug");
}

/** Address of an annual-accounts expense-kind drill-down page: /{year}/ausgaben/{slug}/ or /en/{year}/expenses/{slug}/. */
export function expenseKindRoute(locale: Locale, fiscalYear: number, kind: KindRouteRef): string {
	return `${yearPrefix(locale, fiscalYear, "default")}/${expensesPathSegment[locale]}/${expenseKindSlug(kind, locale)}/`;
}

/** Alternate addresses in all locales for an annual-accounts expense-kind drill-down page. */
export function expenseKindAlternates(fiscalYear: number, kind: KindRouteRef): Record<Locale, string> {
	return {
		de: expenseKindRoute("de", fiscalYear, kind),
		en: expenseKindRoute("en", fiscalYear, kind),
	};
}

/** File name for an annual-accounts income-kind or expense-kind breakdown CSV download. */
export function accountsKindItemsCsvFileName(
	locale: Locale,
	fiscalYear: number,
	side: "income" | "expenses",
	kind: KindRouteRef,
): string {
	if (side === "income") {
		const slug = incomeKindSlug(kind, locale);
		return locale === "de"
			? `jahresabschluss-${fiscalYear}-einnahmen-${slug}.csv`
			: `annual-accounts-${fiscalYear}-income-${slug}.csv`;
	}
	const slug = expenseKindSlug(kind, locale);
	return locale === "de"
		? `jahresabschluss-${fiscalYear}-ausgaben-${slug}.csv`
		: `annual-accounts-${fiscalYear}-expenses-${slug}.csv`;
}

/** Derive a stable, URL-safe ASCII slug from an income-kind label (e.g. "sonstige Erträge" -> "sonstige-ertraege"). */
export function slugifyIncomeKindLabel(label: string): string {
	return label
		.replace(/\s*\([^)]*\)\s*/g, " ")
		.trim()
		.toLowerCase()
		.replaceAll("ä", "ae")
		.replaceAll("ö", "oe")
		.replaceAll("ü", "ue")
		.replaceAll("ß", "ss")
		.normalize("NFKD")
		.replace(/[\u0300-\u036f]/g, "")
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/^-+|-+$/g, "");
}

/** Legacy row-number slug (`zeile-{row}` / `row-{row}`) emitted only as a noindex redirect stub for kinds without pre-existing fixed slugs. */
export function legacyIncomeKindSlug(kind: KindRouteRef, locale: Locale): string | null {
	if (kind.row === undefined) return null;
	if (kind.slug_en === KIND_SLUG_TAXES || kind.slug_en === KIND_SLUG_TRANSFERS) return null;
	return locale === "de" ? `zeile-${kind.row}` : `row-${kind.row}`;
}

/** Previously published income-kind slugs replaced by plain everyday names; emitted as < 3 KB noindex redirects. */
const RETIRED_INCOME_KIND_SLUGS: Record<Locale, Record<string, readonly string[]>> = {
	de: {
		"mieten-und-verkaeufe": ["entgelte"],
		erstattungen: ["kostenerstattungen"],
		sonstiges: ["sonstige-ertraege"],
	},
	en: {
		"rents-and-sales": ["charges"],
		reimbursements: ["cost-reimbursements"],
		"inventory-changes": ["changes-in-inventory"],
	},
};

/** All retired/legacy slugs for an income kind that must emit noindex redirect stubs to the canonical slug. */
export function legacyIncomeKindSlugs(kind: KindRouteRef, locale: Locale): string[] {
	const slugs: string[] = [];
	const rowSlugLegacy = legacyIncomeKindSlug(kind, locale);
	if (rowSlugLegacy) slugs.push(rowSlugLegacy);
	const canonical = incomeKindSlug(kind, locale);
	for (const retired of RETIRED_INCOME_KIND_SLUGS[locale][canonical] ?? []) {
		if (!slugs.includes(retired)) slugs.push(retired);
	}
	return slugs;
}

/** Localized readable URL slug for an income-kind drill-down page, taken from the API's address part. */
export function incomeKindSlug(kind: KindRouteRef, locale: Locale): string {
	return requireKindSlug(kind, locale, "incomeKindSlug");
}

/** Anchor id for an income-kind row on the income overview page (used by flow bands without a subpage). */
export function incomeKindAnchorId(kind: KindRouteRef, locale: Locale): string {
	return `${incomePathSegment[locale]}-${incomeKindSlug(kind, locale)}`;
}

/** Address of a fiscal year's income overview page: /{year}/einnahmen/ (de) or /en/{year}/income/ (en). */
export function incomeRoute(locale: Locale, fiscalYear: number, view: YearViewMode = "default"): string {
	return `${yearPrefix(locale, fiscalYear, view)}/${incomePathSegment[locale]}/`;
}

/** Alternate addresses in all locales for a fiscal year's income overview page. */
export function incomeAlternates(fiscalYear: number, view: YearViewMode = "default"): Record<Locale, string> {
	return {
		de: incomeRoute("de", fiscalYear, view),
		en: incomeRoute("en", fiscalYear, view),
	};
}

/** Address of an income-kind account drill-down page: /{year}/einnahmen/{slug}/ or /en/{year}/income/{slug}/. */
export function incomeKindRoute(
	locale: Locale,
	fiscalYear: number,
	kind: KindRouteRef,
	view: YearViewMode = "default",
): string {
	return `${incomeRoute(locale, fiscalYear, view)}${incomeKindSlug(kind, locale)}/`;
}

/** Alternate addresses in all locales for an income-kind account drill-down page. */
export function incomeKindAlternates(
	fiscalYear: number,
	kind: KindRouteRef,
	view: YearViewMode = "default",
): Record<Locale, string> {
	return {
		de: incomeKindRoute("de", fiscalYear, kind, view),
		en: incomeKindRoute("en", fiscalYear, kind, view),
	};
}

/** Address of a fiscal year's investments and loans page: /{year}/investitionen/ (de) or /en/{year}/investments/ (en). */
export function investmentsRoute(locale: Locale, fiscalYear: number, view: YearViewMode = "default"): string {
	return `${yearPrefix(locale, fiscalYear, view)}/${investmentsPathSegment[locale]}/`;
}

/** Alternate addresses in all locales for a fiscal year's investments and loans page. */
export function investmentsAlternates(fiscalYear: number, view: YearViewMode = "default"): Record<Locale, string> {
	return {
		de: investmentsRoute("de", fiscalYear, view),
		en: investmentsRoute("en", fiscalYear, view),
	};
}

/** Address of a fiscal year's supplementary budget comparison page: /{year}/nachtrag/ (de) or /en/{year}/supplement/ (en). */
export function supplementRoute(locale: Locale, fiscalYear: number): string {
	return `${yearPrefix(locale, fiscalYear, "default")}/${supplementPathSegment[locale]}/`;
}

/** Alternate addresses in all locales for a fiscal year's supplementary budget page. */
export function supplementAlternates(fiscalYear: number): Record<Locale, string> {
	return {
		de: supplementRoute("de", fiscalYear),
		en: supplementRoute("en", fiscalYear),
	};
}

/** The file name a supplement page's overall totals comparison table is saved under as CSV. */
export function supplementTotalsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `nachtrag-${fiscalYear}-gesamt.csv` : `supplement-${fiscalYear}-totals.csv`;
}

/** The file name a supplement page's changed-units table is saved under as CSV. */
export function supplementUnitsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `nachtrag-${fiscalYear}-einheiten.csv` : `supplement-${fiscalYear}-units.csv`;
}

/** Address of a fiscal year's alphabetical A–Z directory: /{year}/verzeichnis/ (de) or /en/{year}/index/ (en). */
export function directoryRoute(locale: Locale, fiscalYear: number): string {
	return `${yearPrefix(locale, fiscalYear, "default")}/${directoryPathSegment[locale]}/`;
}

/** Alternate addresses in all locales for a fiscal year's alphabetical A–Z directory. */
export function directoryAlternates(fiscalYear: number): Record<Locale, string> {
	return {
		de: directoryRoute("de", fiscalYear),
		en: directoryRoute("en", fiscalYear),
	};
}

/** Address of a curated everyday topic page for one fiscal year: /{year}/themen/{topic}/ (de) or /en/{year}/topics/{topic}/ (en). */
export function topicRoute(locale: Locale, fiscalYear: number, topicId: string): string {
	return `${yearPrefix(locale, fiscalYear, "default")}/${topicPathSegment[locale]}/${topicId}/`;
}

/** Alternate addresses in all locales for a curated topic page. */
export function topicAlternates(fiscalYear: number, topicId: string): Record<Locale, string> {
	return {
		de: topicRoute("de", fiscalYear, topicId),
		en: topicRoute("en", fiscalYear, topicId),
	};
}

/** Address of the unified "Over the years" page (/verlauf/ or /en/trend/) or
 * a per-task trend page under the lens by task (/verlauf/aufgabe/{id}/ or
 * /en/trend/task/{id}/). */
export function trendRoute(locale: Locale, nodeId?: string): string {
	if (!nodeId || nodeId === "root") {
		return `${localePrefix(locale)}/${trendPathSegment[locale]}/`;
	}
	return `${localePrefix(locale)}/${trendPathSegment[locale]}/${lensPathSegment.task[locale]}/${nodeId}/`;
}

/** Alternate addresses in all locales for a task-lens trend page. */
export function trendAlternates(nodeId?: string): Record<Locale, string> {
	return {
		de: trendRoute("de", nodeId),
		en: trendRoute("en", nodeId),
	};
}

/** Address of the official finance-statistics page: /statistik/ (de) or /en/statistics/ (en). */
export function statisticsRoute(locale: Locale): string {
	return `${localePrefix(locale)}/${statisticsPathSegment[locale]}/`;
}

/** Alternate addresses in all locales for the official finance-statistics page. */
export function statisticsAlternates(): Record<Locale, string> {
	return {
		de: statisticsRoute("de"),
		en: statisticsRoute("en"),
	};
}

/** The file name a long-term development table is saved under when downloaded as CSV. */
export function developmentCsvFileName(
	locale: Locale,
	section: "debt" | "taxes" | "tax-rates" | "district-state",
): string {
	const names: Record<typeof section, Record<Locale, string>> = {
		debt: { de: "entwicklung-schulden.csv", en: "development-debt.csv" },
		taxes: { de: "entwicklung-steuern.csv", en: "development-taxes.csv" },
		"tax-rates": { de: "entwicklung-hebesaetze.csv", en: "development-tax-rates.csv" },
		"district-state": { de: "entwicklung-kreis-und-land.csv", en: "development-district-and-state.csv" },
	};
	return names[section][locale];
}

/** The file name a unit's table is saved under when a reader downloads it as CSV. */
export function tableCsvFileName(planYear: number, slug: string, statement: Statement, part: number): string {
	return `${planYear}-${slug}-${statement}-${part}.csv`;
}

/** The file name the overview years table is saved under when downloaded as CSV. */
export function overviewYearsCsvFileName(locale: Locale): string {
	return locale === "de" ? "haushalt-jahre.csv" : "budget-years.csv";
}

/** The file name a trend page's fiscal-years table is saved under when downloaded as CSV. */
export function trendYearsCsvFileName(locale: Locale, nodeId: string): string {
	const prefix = locale === "de" ? "haushalt-verlauf" : "budget-trend";
	return nodeId === "root" ? `${prefix}.csv` : `${prefix}-${nodeId}.csv`;
}

/** The file name an annual accounts by-kind statement table is saved under when downloaded as CSV. */
export function accountsKindsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `jahresabschluss-${fiscalYear}-arten.csv` : `annual-accounts-${fiscalYear}-kinds.csv`;
}

/** The file name a budget plan's by-kind result statement table is saved under when downloaded as CSV. */
export function planKindsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `ergebnisplan-${fiscalYear}-arten.csv` : `result-plan-${fiscalYear}-kinds.csv`;
}

/** The file name a level page's parts comparison table is saved under when downloaded as CSV. */
export function comparePartsCsvFileName(locale: Locale, fiscalYear: number, nodeId: string): string {
	const prefix = locale === "de" ? `vergleich-${fiscalYear}` : `comparison-${fiscalYear}`;
	return nodeId === "root" ? `${prefix}.csv` : `${prefix}-${nodeId}.csv`;
}

/** The file name a fiscal year's investments and loans table is saved under when downloaded as CSV. */
export function investmentsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `investitionen-${fiscalYear}.csv` : `investments-${fiscalYear}.csv`;
}

/** The file name the root trend page's task areas table is saved under as CSV. */
export function trendTasksCsvFileName(locale: Locale): string {
	return locale === "de" ? "haushalt-aufgaben-verlauf.csv" : "budget-tasks-trend.csv";
}

/** The file name the root trend page's investments and loans over the years table is saved under as CSV. */
export function trendInvestmentsCsvFileName(locale: Locale): string {
	return locale === "de" ? "investitionen-verlauf.csv" : "investments-trend.csv";
}

/** The file name the cash balance over the years table is saved under as CSV. */
export function cashHistoryCsvFileName(locale: Locale): string {
	return locale === "de" ? "kassenbestand-verlauf.csv" : "cash-balance-trend.csv";
}

/** The file name the equity & reserves over the years table is saved under as CSV. */
export function reservesHistoryCsvFileName(locale: Locale): string {
	return locale === "de" ? "eigenkapital-ruecklagen-verlauf.csv" : "equity-reserves-trend.csv";
}

/** The file name a fiscal year's operating payments table (rows 1–17 & 36) is saved under as CSV. */
export function operatingPaymentsCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de" ? `laufende-zahlungen-${fiscalYear}.csv` : `operating-payments-${fiscalYear}.csv`;
}

/** The file name a fiscal year's carried-over authorisations table is saved under as CSV. */
export function carryoverCsvFileName(locale: Locale, fiscalYear: number): string {
	return locale === "de"
		? `uebertragene-ermaechtigungen-${fiscalYear}.csv`
		: `carried-over-authorisations-${fiscalYear}.csv`;
}

/** The file name an annual-accounts whole-budget statement table is saved under as CSV. */
export function accountsWholeStatementCsvFileName(locale: Locale, fiscalYear: number, statement: Statement): string {
	return locale === "de"
		? `jahresabschluss-${fiscalYear}-${statement === "result" ? "ergebnisrechnung" : "finanzrechnung"}.csv`
		: `annual-accounts-${fiscalYear}-${statement}.csv`;
}

/** The file name a curated topic's multi-year table is saved under as CSV. */
export function topicYearsCsvFileName(locale: Locale, topicId: string): string {
	return locale === "de" ? `thema-${topicId}-verlauf.csv` : `topic-${topicId}-trend.csv`;
}

/** The file name a curated topic's per-account multi-year table is saved under as CSV. */
export function topicItemsCsvFileName(locale: Locale, topicId: string): string {
	return locale === "de" ? `thema-${topicId}-posten-verlauf.csv` : `topic-${topicId}-items-trend.csv`;
}

/** The file name a curated topic's original single accounts table (before a supplement) is saved under as CSV. */
export function topicOriginalItemsCsvFileName(locale: Locale, fiscalYear: number, topicId: string): string {
	return locale === "de"
		? `thema-${topicId}-${fiscalYear}-urspruenglicher-plan.csv`
		: `topic-${topicId}-${fiscalYear}-original-plan.csv`;
}

/** The file name an income-kind drill-down multi-year table is saved under as CSV. */
export function incomeKindYearsCsvFileName(locale: Locale, kind: KindRouteRef): string {
	const slug = incomeKindSlug(kind, locale);
	return locale === "de" ? `einnahmen-${slug}-verlauf.csv` : `income-${slug}-trend.csv`;
}

/** The file name an income-kind drill-down original single accounts table (before a supplement) is saved under as CSV. */
export function incomeKindOriginalItemsCsvFileName(locale: Locale, fiscalYear: number, kind: KindRouteRef): string {
	const slug = incomeKindSlug(kind, locale);
	return locale === "de"
		? `einnahmen-${slug}-${fiscalYear}-urspruenglicher-plan.csv`
		: `income-${slug}-${fiscalYear}-original-plan.csv`;
}

/** The file name an official finance-statistics CSV download is saved under. */
export function financeStatsCsvFileName(locale: Locale, kind: "debt" | "all"): string {
	if (kind === "debt") {
		return locale === "de" ? "finanzstatistik-schulden.csv" : "finance-statistics-debt.csv";
	}
	return locale === "de" ? "finanzstatistik-alle-kennzahlen.csv" : "finance-statistics-all-indicators.csv";
}

/**
 * A table's CSV as the address of a download link. The text travels inside
 * the page, so a table needs no file of its own on the server and the link
 * works without JavaScript. Keeps RFC 2397 safe delimiters (`,`, `;`, `:`,
 * `/`, `(`, `)`, `+`) unencoded to avoid 3x percent-encoding bloat while
 * staying 100% decodeURIComponent()-compatible. The elections portal keeps a
 * copy (`csvDataHref` in web/wahlen/src/lib/csv.ts): a fix belongs in both.
 */
export function tableCsvDataHref(csv: string): string {
	return `data:text/csv;charset=utf-8,${encodeURIComponent(csv).replace(/%(?:2C|3B|3A|2F|28|29|2B)/g, (m) =>
		String.fromCharCode(Number.parseInt(m.slice(1), 16)),
	)}`;
}

/** Address of the glossary page or a specific term anchor on it. */
export function glossaryAnchor(locale: Locale, termId: GlossaryTermId): string {
	return `${routes.glossary[locale]}#${termId}`;
}

/** Fixed path segment rewritten internally to the newest release of each dataset. */
export const LATEST_RELEASE_SEGMENT = "aktuell";

/** Root-relative prefix of a released budget dataset folder (with trailing slash). */
export function datasetPrefixRoute(releaseLabel: string): string {
	return `/daten/${releaseLabel}/`;
}

/** Root-relative fixed prefix of the newest budget dataset folder (with trailing slash). */
export function latestDatasetPrefixRoute(): string {
	return datasetPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Address of a released dataset file deployed beside the portal. */
export function datasetFileRoute(releaseLabel: string, fileName: string): string {
	return `/daten/${releaseLabel}/${fileName}`;
}

/** Fixed address of a file in the newest budget release (internally rewritten by the server). */
export function latestDatasetFileRoute(fileName: string): string {
	return datasetFileRoute(LATEST_RELEASE_SEGMENT, fileName);
}

/** Root-relative frozen read-API prefix for the budget dataset (no trailing slash). */
export function frozenApiPrefixRoute(releaseLabel: string): string {
	return `/daten/${releaseLabel}/api`;
}

/** Root-relative fixed frozen read-API prefix for the newest budget release (no trailing slash). */
export function latestFrozenApiPrefixRoute(): string {
	return frozenApiPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Full absolute frozen read-API prefix for the budget dataset when site origin is known. */
export function frozenApiPrefixUrl(site: URL | undefined, releaseLabel: string): string {
	const route = frozenApiPrefixRoute(releaseLabel);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed frozen read-API prefix for the newest budget release when site origin is known. */
export function latestFrozenApiPrefixUrl(site: URL | undefined): string {
	return frozenApiPrefixUrl(site, LATEST_RELEASE_SEGMENT);
}

/** Root-relative address of a frozen read-API JSON file deployed beside the portal. */
export function frozenApiRoute(releaseLabel: string, apiPath: string): string {
	const normalized = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
	const withJson = normalized.endsWith(".json") ? normalized : `${normalized}.json`;
	return `${frozenApiPrefixRoute(releaseLabel)}${withJson}`;
}

/** Root-relative fixed address of a frozen read-API JSON file in the newest budget release. */
export function latestFrozenApiRoute(apiPath: string): string {
	return frozenApiRoute(LATEST_RELEASE_SEGMENT, apiPath);
}

/** Full absolute address of a frozen read-API JSON file when site origin is known. */
export function frozenApiUrl(site: URL | undefined, releaseLabel: string, apiPath: string): string {
	const route = frozenApiRoute(releaseLabel, apiPath);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed address of a frozen read-API JSON file in the newest budget release. */
export function latestFrozenApiUrl(site: URL | undefined, apiPath: string): string {
	return frozenApiUrl(site, LATEST_RELEASE_SEGMENT, apiPath);
}

/** Root-relative prefix of a released population dataset folder (with trailing slash). */
export function populationDatasetPrefixRoute(releaseLabel: string): string {
	return `/daten/bevoelkerung/${releaseLabel}/`;
}

/** Root-relative fixed prefix of the newest population dataset folder (with trailing slash). */
export function populationLatestDatasetPrefixRoute(): string {
	return populationDatasetPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Address of a released population dataset file deployed beside the portal. */
export function populationDatasetFileRoute(releaseLabel: string, fileName: string): string {
	return `/daten/bevoelkerung/${releaseLabel}/${fileName}`;
}

/** Fixed address of a file in the newest population release. */
export function populationLatestDatasetFileRoute(fileName: string): string {
	return populationDatasetFileRoute(LATEST_RELEASE_SEGMENT, fileName);
}

/** Root-relative frozen read-API prefix for the population dataset (no trailing slash). */
export function populationFrozenApiPrefixRoute(releaseLabel: string): string {
	return `/daten/bevoelkerung/${releaseLabel}/api`;
}

/** Root-relative fixed frozen read-API prefix for the newest population release. */
export function populationLatestFrozenApiPrefixRoute(): string {
	return populationFrozenApiPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Full absolute frozen read-API prefix for the population dataset when site origin is known. */
export function populationFrozenApiPrefixUrl(site: URL | undefined, releaseLabel: string): string {
	const route = populationFrozenApiPrefixRoute(releaseLabel);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed frozen read-API prefix for the newest population release. */
export function populationLatestFrozenApiPrefixUrl(site: URL | undefined): string {
	return populationFrozenApiPrefixUrl(site, LATEST_RELEASE_SEGMENT);
}

/** Root-relative address of a frozen population read-API JSON file deployed beside the portal. */
export function populationFrozenApiRoute(releaseLabel: string, apiPath: string): string {
	const normalized = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
	const withJson = normalized.endsWith(".json") ? normalized : `${normalized}.json`;
	return `${populationFrozenApiPrefixRoute(releaseLabel)}${withJson}`;
}

/** Root-relative fixed address of a frozen population read-API JSON file in the newest release. */
export function populationLatestFrozenApiRoute(apiPath: string): string {
	return populationFrozenApiRoute(LATEST_RELEASE_SEGMENT, apiPath);
}

/** Full absolute address of a frozen population read-API JSON file when site origin is known. */
export function populationFrozenApiUrl(site: URL | undefined, releaseLabel: string, apiPath: string): string {
	const route = populationFrozenApiRoute(releaseLabel, apiPath);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed address of a frozen population read-API JSON file in the newest release. */
export function populationLatestFrozenApiUrl(site: URL | undefined, apiPath: string): string {
	return populationFrozenApiUrl(site, LATEST_RELEASE_SEGMENT, apiPath);
}

/** Root-relative prefix of a released finance-statistics dataset folder (with trailing slash). */
export function financeStatsDatasetPrefixRoute(releaseLabel: string): string {
	return `/daten/finanzstatistik/${releaseLabel}/`;
}

/** Root-relative fixed prefix of the newest finance-statistics dataset folder (with trailing slash). */
export function financeStatsLatestDatasetPrefixRoute(): string {
	return financeStatsDatasetPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Address of a released finance-statistics dataset file deployed beside the portal. */
export function financeStatsDatasetFileRoute(releaseLabel: string, fileName: string): string {
	return `/daten/finanzstatistik/${releaseLabel}/${fileName}`;
}

/** Fixed address of a file in the newest finance-statistics release. */
export function financeStatsLatestDatasetFileRoute(fileName: string): string {
	return financeStatsDatasetFileRoute(LATEST_RELEASE_SEGMENT, fileName);
}

/** Root-relative frozen read-API prefix for the official finance-statistics dataset (no trailing slash). */
export function financeStatsFrozenApiPrefixRoute(releaseLabel: string): string {
	return `/daten/finanzstatistik/${releaseLabel}/api`;
}

/** Root-relative fixed frozen read-API prefix for the newest official finance-statistics release. */
export function financeStatsLatestFrozenApiPrefixRoute(): string {
	return financeStatsFrozenApiPrefixRoute(LATEST_RELEASE_SEGMENT);
}

/** Full absolute frozen read-API prefix for the official finance-statistics dataset when site origin is known. */
export function financeStatsFrozenApiPrefixUrl(site: URL | undefined, releaseLabel: string): string {
	const route = financeStatsFrozenApiPrefixRoute(releaseLabel);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed frozen read-API prefix for the newest official finance-statistics release. */
export function financeStatsLatestFrozenApiPrefixUrl(site: URL | undefined): string {
	return financeStatsFrozenApiPrefixUrl(site, LATEST_RELEASE_SEGMENT);
}

/** Root-relative address of a frozen finance-statistics read-API JSON file deployed beside the portal. */
export function financeStatsFrozenApiRoute(releaseLabel: string, apiPath: string): string {
	const normalized = apiPath.startsWith("/") ? apiPath : `/${apiPath}`;
	const withJson = normalized.endsWith(".json") ? normalized : `${normalized}.json`;
	return `${financeStatsFrozenApiPrefixRoute(releaseLabel)}${withJson}`;
}

/** Root-relative fixed address of a frozen finance-statistics read-API JSON file in the newest release. */
export function financeStatsLatestFrozenApiRoute(apiPath: string): string {
	return financeStatsFrozenApiRoute(LATEST_RELEASE_SEGMENT, apiPath);
}

/** Full absolute address of a frozen finance-statistics read-API JSON file when site origin is known. */
export function financeStatsFrozenApiUrl(site: URL | undefined, releaseLabel: string, apiPath: string): string {
	const route = financeStatsFrozenApiRoute(releaseLabel, apiPath);
	return site ? new URL(route, site).toString() : route;
}

/** Full absolute fixed address of a frozen finance-statistics read-API JSON file in the newest release. */
export function financeStatsLatestFrozenApiUrl(site: URL | undefined, apiPath: string): string {
	return financeStatsFrozenApiUrl(site, LATEST_RELEASE_SEGMENT, apiPath);
}

/** Published OpenAPI document routes at the webroot beside `/openapi.yaml`. */
export const openApiRoutes = {
	haushalt: "/openapi.yaml",
	bevoelkerung: "/bevoelkerung.openapi.yaml",
	finanzstatistik: "/finanzstatistik.openapi.yaml",
} as const;

/** Machine-readable JSON endpoints published at the webroot. */
export const machineJsonRoutes = {
	glossary: "/glossar.json",
	topics: "/themen.json",
} as const;

/** Address of the data page's official source documents section. */
export function dataDocumentsRoute(locale: Locale): string {
	return `${routes.data[locale]}#documents`;
}

/** Anchor id of one official source document entry on the data page. */
export function documentAnchorId(sha256: string): string {
	return `doc-${sha256.toLowerCase()}`;
}

/** Address of one official source document entry on the data page. */
export function dataDocumentRoute(locale: Locale, sha256: string): string {
	return `${routes.data[locale]}#${documentAnchorId(sha256)}`;
}

/** Hostname of an external URL, for visible host disclosure in link text. */
export function urlHost(url: string): string {
	try {
		return new URL(url).hostname || url;
	} catch {
		return url;
	}
}

/** Schema.org JSON-LD context IRI used by structured Dataset metadata on the data page. */
export const schemaOrgContext = "https://schema.org";

/**
 * Portal configuration read from the active instance's `instance.toml` (`[portal]`).
 * Every external footer address, project name and site origin flows from here.
 */
export const portalConfig = loadPortalConfigSync();

/**
 * Instance configuration for every external footer address: the project site,
 * source code repository and legal pages. Every external footer link reads
 * this single object; no component holds a literal address.
 */
export const externalLinks = {
	project: portalConfig.project,
	sourceCode: portalConfig.sourceCode,
	imprint: portalConfig.imprint,
	privacy: portalConfig.privacy,
	accessibility: portalConfig.accessibility,
	// The portal is a prototype: corrections and suggestions go to the
	// landing page's feedback block (mail and GitHub) or straight to an issue.
	feedback: portalConfig.feedback,
	issues: `${portalConfig.sourceCode.replace(/\/+$/, "")}/issues/new`,
} as const satisfies {
	project: Record<Locale, string>;
	sourceCode: string;
	imprint: Record<Locale, string>;
	privacy: Record<Locale, string>;
	accessibility: Record<Locale, string>;
	feedback: Record<Locale, string>;
	issues: string;
};
