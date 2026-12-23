// Single state chart-of-accounts table (Schleswig-Holstein chart of accounts,
// `02_Kontenrahmen_2023_S-H.pdf`, named in `docs/research/sources-2026-12.md`;
// the PDF itself is not in this repository, so group titles in `source` are not
// yet checked against that document) deciding:
// 1. Non-cash accounts (release of provisions, special items, write-ups,
//    depreciation, capitalised own work, allocations to provisions) and
//    internal charges (rent booked within the administration, internal
//    cost allocations), each carrying a `source` string that names the chart
//    file and explicitly notes that the group title is unchecked against it
//    (no statutory § citations, no municipality names).
// 2. Expansions for unambiguous printed abbreviations (such as "EÖB Korrektur",
//    "P.-Ausweise", "Umlaufverm.", "Aufl. o. Herabs. ..."). Truncated
//    50-character strings whose missing endings require the chart PDF
//    (such as 4146, 4148, 4482, 4484, 4541, 4565, 5516) stay as printed until
//    that PDF is added under `docs/research/`.
// 3. Empty printed labels (e.g. unnamed 2020 accounts) rendered in plain words
//    ("Konto 4162001 (im Plan ohne Namen)"), never as blank rows.
//
// Strictly keyed by state chart-of-accounts number/prefix — never names a
// municipality, a year, a page, or a unit. All user-facing localized notes live
// in `src/copy/de.ts` and `src/copy/en.ts`.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { formatEuroShort } from "./format.ts";
import { fill, normalizePrintedLabel } from "./text.ts";

export type AccountCashEffect = "non_cash" | "internal";

export type AccountCashEffectNoteKey = keyof typeof copy.de.accountsChart.notes;

export interface AccountLabelExpansion {
	/** Matches an unambiguous printed abbreviation for this account prefix. */
	match: RegExp;
	/** Replacement text writing out the abbreviation. */
	replacement: string;
}

export interface AccountChartEntry {
	/** Account number or leading digits in the Schleswig-Holstein chart of accounts. */
	prefix: string;
	/** Chart-of-accounts reference naming `02_Kontenrahmen_2023_S-H.pdf` and noting that the group title is not yet checked against that PDF. */
	source: string;
	/** Cash-effect classification when the account brings in/pays out no external cash. */
	cashEffect?: AccountCashEffect;
	/** Key into `copy[locale].accountsChart.notes` for the plain-language explanation. */
	cashEffectNoteKey?: AccountCashEffectNoteKey;
	/** Unambiguous printed abbreviations to write out for this account prefix. */
	labelExpansions?: readonly AccountLabelExpansion[];
	/** Matches a label printed cut off at the 50-character field limit (marked with "…", never guessed). */
	truncatedLabelPattern?: RegExp;
}

const CHART_DOC = "Kontenrahmen SH (02_Kontenrahmen_2023_S-H.pdf — Gruppentitel nicht am Dokument geprüft)";

const EOB_CORRECTION_EXPANSION: AccountLabelExpansion = {
	match: /\bEÖB\s+Korrektur\b/,
	replacement: "Eröffnungsbilanz-Korrektur",
};

/**
 * Single table of Schleswig-Holstein chart-of-accounts entries.
 * Every entry names `02_Kontenrahmen_2023_S-H.pdf` and states that its group
 * title is not yet checked against that PDF, without statutory section numbers
 * or municipality names.
 */
export const ACCOUNT_CHART_ENTRIES: readonly AccountChartEntry[] = [
	// --- Income: grants and allocations (41xx) ---
	{
		prefix: "4146",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4146 (Zuweisungen und Zuschüsse für laufende Zwecke, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bvon sonst$/,
	},
	{
		prefix: "4148",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4148 (Zuweisungen und Zuschüsse für laufende Zwecke, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bvon übrig$/,
	},
	{
		prefix: "416",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 416 (Erträge aus der Auflösung von Sonderposten aus Zuwendungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialGrants",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},

	// --- Income: public-law fees & contributions (43xx) ---
	{
		prefix: "43113",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4311 (Verwaltungsgebühren, Unterkonto Bürgerbüro/Personalausweise)`,
		labelExpansions: [
			{
				match: /\bP\.-Ausweise\b/,
				replacement: "Personalausweise",
			},
		],
	},
	{
		prefix: "437",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 437 (Erträge aus der Auflösung von Sonderposten aus Beiträgen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialContributions",
	},

	// --- Income: private-law charges & internal rent (44xx) ---
	{
		prefix: "4411009",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4411 (Mieten und Pachten; Unterkonto 4411009 verwaltungsinterne Vermietung — interne Verrechnung)`,
		cashEffect: "internal",
		cashEffectNoteKey: "internalRentIncome",
	},
	{
		prefix: "4482",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4482 (Erträge aus Kostenerstattungen und Kostenumlagen, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bKostenumlagen vo$/,
	},
	{
		prefix: "4484",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4484 (Erträge aus Kostenerstattungen und Kostenumlagen, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bKostenumlagen vo$/,
	},
	{
		prefix: "4485",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4485 (Erstattungen verbundener Unternehmen)`,
		labelExpansions: [
			{
				match: /^Erstattung Verb\.?\s*Unternehmen\b/i,
				replacement: "Erstattung verbundener Unternehmen",
			},
		],
	},

	// --- Income: other ordinary income (45xx) ---
	{
		prefix: "4541",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4541 (Erträge aus der Veräußerung von Grundstücken und Gebäuden, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bu\.\s*Gebäu$/,
	},
	{
		prefix: "4542",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4542 (Erträge aus der Veräußerung von beweglichen Sachen)`,
		labelExpansions: [
			{
				match: /^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b/i,
				replacement: "Erträge aus der Veräußerung von beweglichen Sachen",
			},
		],
	},
	{
		prefix: "4543",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4543 (Erträge aus der Veräußerung von beweglichen Sachen)`,
		labelExpansions: [
			{
				match: /^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b/i,
				replacement: "Erträge aus der Veräußerung von beweglichen Sachen",
			},
		],
	},
	{
		prefix: "4551",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4551 (Erträge aus der Veräußerung von Finanzanlagen)`,
		labelExpansions: [
			{
				match: /^Erträge aus der Veräußer\.\s*von Finanzanlagen$/i,
				replacement: "Erträge aus der Veräußerung von Finanzanlagen",
			},
		],
	},
	{
		prefix: "4565",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4565 (Verzinsung von Steuernachforderungen und Steuererstattungen, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /\bu\.\s*Steuererst$/,
	},
	{
		prefix: "457",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 457 (Erträge aus der Auflösung von sonstigen Sonderposten — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialOther",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},
	{
		prefix: "4581",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4581 (Erträge aus Zuschreibungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "writeUpAssets",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},
	{
		prefix: "4582",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4582 (Erträge aus der Auflösung oder Herabsetzung von Rückstellungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseProvisions",
		labelExpansions: [
			{
				match:
					/^Erträge aus der Aufl\.\s*o\.\s*Herabs\.\s*v\.\s*Verb\.\s*für im HJ empf\.\s*Lief\.?\s*u\.\s*Leist\.?$/i,
				replacement:
					"Erträge aus der Auflösung oder Herabsetzung von Verbindlichkeiten für im Haushaltsjahr empfangene Lieferungen und Leistungen",
			},
			{
				match: /^Erträge aus der Auflösung oder Herabsetzung der ATZ$/i,
				replacement: "Erträge aus der Auflösung oder Herabsetzung der Altersteilzeitrückstellung",
			},
		],
	},
	{
		prefix: "4583",
		source: `${CHART_DOC}: Kontenklasse 4, Kontenart 4583 (Erträge aus der Auflösung von Wertberichtigungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseAllowances",
	},

	// --- Income: capitalised own work, inventory, internal allocations (47xx, 48xx) ---
	{
		prefix: "471",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 471 (Aktivierte Eigenleistungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "capitalisedOwnWork",
	},
	{
		prefix: "472",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 472 (Bestandsveränderungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "inventoryChange",
	},
	{
		prefix: "48",
		source: `${CHART_DOC}: Kontenklasse 4, Kontengruppe 48 (Erträge aus internen Leistungsbeziehungen — interne Verrechnung)`,
		cashEffect: "internal",
		cashEffectNoteKey: "internalGeneral",
	},

	// --- Expenses: non-cash provisions (505x-507x) ---
	{
		prefix: "505",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 505 (Zuführungen zu Pensionsrückstellungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocPensionProvisions",
	},
	{
		prefix: "506",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 506 (Zuführungen zu Beihilferückstellungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocMedicalProvisions",
		labelExpansions: [
			{
				match: /\bfür Besch\.$/,
				replacement: "für Beschäftigte",
			},
		],
	},
	{
		prefix: "507",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 507 (Zuführungen zu Altersteilzeitrückstellungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocRetirementProvisions",
		labelExpansions: [
			{
				match: /\bfür Besch\.$/,
				replacement: "für Beschäftigte",
			},
		],
	},

	// --- Expenses: goods & services, internal rent (52xx) ---
	{
		prefix: "5231009",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5231 (Mieten und Pachten; Unterkonto 5231009 verwaltungsinterne Anmietung — interne Verrechnung)`,
		cashEffect: "internal",
		cashEffectNoteKey: "internalRentExpense",
	},
	{
		prefix: "5261",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5261 (Besondere Aufwendungen für Beschäftigte, Dienst- und Schutzkleidung)`,
		labelExpansions: [
			{
				match: /\bDienst-u\.\s*Schutzkleidung\b/,
				replacement: "Dienst- und Schutzkleidung",
			},
		],
	},
	{
		prefix: "5262",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5262 (Aus- und Fortbildung)`,
		labelExpansions: [
			{
				match: /\bInhouse-Sem\.$/,
				replacement: "Inhouse-Seminare",
			},
		],
	},
	{
		prefix: "5291",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5291 (Aufwendungen für sonstige Dienstleistungen)`,
		labelExpansions: [
			{
				match: /\bSchul-\s*u\.\s*Lehrausflüge\b/,
				replacement: "Schul- und Lehrausflüge",
			},
		],
	},

	// --- Expenses: other ordinary expenses (54xx) ---
	{
		prefix: "5429",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5429 (Sonstige Aufwendungen)`,
		labelExpansions: [
			{
				match: /\bSonst\.\s*Mitgliedsbeiträge\b/,
				replacement: "Sonstige Mitgliedsbeiträge",
			},
			{
				match: /\bext\.\s*Begleitung\b/,
				replacement: "externe Begleitung",
			},
			{
				match: /\bWohn-u\.\s*Zuzugsinitiative\b/,
				replacement: "Wohn- und Zuzugsinitiative",
			},
		],
	},
	{
		prefix: "5452",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5452 (Erstattungen von Aufwendungen an Kreis/Gemeinden)`,
		labelExpansions: [
			{
				match: /^Erstattungen Aufwendungen an Kreis\/Gem\.(?:\s+|$)/,
				replacement: "Erstattungen von Aufwendungen an Kreis und Gemeinden ",
			},
		],
	},
	{
		prefix: "547",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 547 (Wertveränderungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "assetValueAdjustment",
		labelExpansions: [
			{
				match: /\bUmlaufverm\.$/,
				replacement: "Umlaufvermögen",
			},
			EOB_CORRECTION_EXPANSION,
		],
	},
	{
		prefix: "5494",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5494 (Aufwendungen aus der Zuführung zu Rückstellungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocProvisions",
		labelExpansions: [
			{
				match: /^Aufw\.\s*aus der Zuführung\b/,
				replacement: "Aufwendungen aus der Zuführung",
			},
		],
	},
	{
		prefix: "5498",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5498 (Aufwendungen aus der Zuführung zu Sonderposten — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocSpecialItems",
		labelExpansions: [
			{
				match: /^Aufw\.\s*aus der Zuführung\b/,
				replacement: "Aufwendungen aus der Zuführung",
			},
			EOB_CORRECTION_EXPANSION,
		],
	},

	// --- Expenses: financial interest (55xx) ---
	{
		prefix: "5516",
		source: `${CHART_DOC}: Kontenklasse 5, Kontenart 5516 (Zinsaufwendungen an sonstige öffentliche Sonderrechnungen, im Plan bei 50 Zeichen abgeschnitten)`,
		truncatedLabelPattern: /(?:^|\s)öffentlichen Sonderr$/,
	},

	// --- Expenses: depreciation & amortisation (57xx) ---
	{
		prefix: "57",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 57 (Bilanzielle Abschreibungen — nicht zahlungswirksam)`,
		cashEffect: "non_cash",
		cashEffectNoteKey: "depreciation",
		labelExpansions: [
			{
				match: /^Abschreibungen auf geleist\.\s*Zuwendungen \(ARAP\)$/i,
				replacement: "Abschreibungen auf geleistete Zuwendungen (aktiver Rechnungsabgrenzungsposten)",
			},
			EOB_CORRECTION_EXPANSION,
		],
	},

	// --- Expenses: internal cost allocations (58xx) ---
	{
		prefix: "58",
		source: `${CHART_DOC}: Kontenklasse 5, Kontengruppe 58 (Aufwendungen aus internen Leistungsbeziehungen — interne Verrechnung)`,
		cashEffect: "internal",
		cashEffectNoteKey: "internalGeneral",
	},
];

export interface ResolvedAccountChartInfo {
	cashEffect: AccountCashEffect | null;
	cashEffectNote: string | null;
	cashEffectNoteKey: AccountCashEffectNoteKey | null;
	source: string | null;
}

function matchingChartEntries(itemCode: string): AccountChartEntry[] {
	const clean = itemCode.trim();
	if (!clean) return [];
	return ACCOUNT_CHART_ENTRIES.filter((entry) => clean.startsWith(entry.prefix)).sort(
		(a, b) => b.prefix.length - a.prefix.length,
	);
}

/** Look up cash-effect classification and source by account number (longest matching prefix). */
export function lookupAccountChart(itemCode: string, locale: Locale): ResolvedAccountChartInfo {
	const notes = copy[locale].accountsChart.notes;
	const matches = matchingChartEntries(itemCode);
	for (const entry of matches) {
		if (entry.cashEffect) {
			return {
				cashEffect: entry.cashEffect,
				cashEffectNote: entry.cashEffectNoteKey ? notes[entry.cashEffectNoteKey] : null,
				cashEffectNoteKey: entry.cashEffectNoteKey ?? null,
				source: entry.source,
			};
		}
	}
	return {
		cashEffect: null,
		cashEffectNote: null,
		cashEffectNoteKey: null,
		source: matches[0]?.source ?? null,
	};
}

export interface FormattedAccountLabel {
	label: string;
	/** `"de"` for printed German labels on English pages; `undefined` for localized fallback labels. */
	labelLang?: string;
	isUnnamed: boolean;
	wasExpanded: boolean;
	/** True when the printed label was cut off in the original document and ends with "…". */
	isTruncatedInPlan: boolean;
}

/**
 * Format an account's display label using `ACCOUNT_CHART_ENTRIES`:
 * - Empty printed labels become `"Konto {item} (im Plan ohne Namen)"` (DE) or
 *   `"Account {item} (unnamed in plan)"` (EN), never a blank row.
 * - Known unambiguous abbreviations are written out from the table.
 * - Labels printed cut off at the 50-character field limit end with `"…"`
 *   without completing missing words by guess (`isTruncatedInPlan: true`).
 * - Unknown accounts and unabbreviated labels stay as printed (with spacing normalized).
 */
export function formatChartAccountLabel(itemCode: string, printedLabel: string, locale: Locale): FormattedAccountLabel {
	const trimmed = printedLabel.trim();
	const code = itemCode.trim();
	const chartCopy = copy[locale].accountsChart;
	if (!trimmed) {
		const fallback = code ? fill(chartCopy.unnamedWithCode, { code }) : chartCopy.unnamedPlain;
		return {
			label: fallback,
			labelLang: undefined,
			isUnnamed: true,
			wasExpanded: false,
			isTruncatedInPlan: false,
		};
	}

	const dataLang = locale === "de" ? undefined : "de";
	const matches = matchingChartEntries(code);
	let current = trimmed;
	let wasExpanded = false;
	let isTruncatedInPlan = false;
	for (const entry of matches) {
		if (entry.labelExpansions) {
			for (const exp of entry.labelExpansions) {
				if (exp.match.test(current)) {
					current = current.replace(exp.match, exp.replacement).trim();
					wasExpanded = true;
				}
			}
		}
		if (!isTruncatedInPlan && entry.truncatedLabelPattern?.test(current)) {
			isTruncatedInPlan = true;
		}
	}

	const normalized = normalizePrintedLabel(current);
	const finalLabel = isTruncatedInPlan && !normalized.endsWith("…") ? `${normalized}…` : normalized;

	return {
		label: finalLabel,
		labelLang: dataLang,
		isUnnamed: false,
		wasExpanded,
		isTruncatedInPlan,
	};
}

export interface CashEffectDominanceSummary {
	kind: "internal" | "non_cash" | "mixed";
	internalAmount: number;
	nonCashAmount: number;
	totalAffectedAmount: number;
	line: string;
}

const CORRECTION_LABEL_SUFFIX_RE =
	/\s*(?:[–—-]\s*)?(?:EÖB[\s-]+Korrektur|Eröffnungsbilanz[\s-]+Korrektur|Korrektur|Berichtigung|Storno)\s*$/i;

export interface NettableAccountItem {
	item: string;
	label: string;
	amount: number | null;
}

export interface NettedAccountEntry<T extends NettableAccountItem> {
	/** Representative (base) item carrying the netted amount. */
	base: T;
	/** Netted amount across the base account and any paired correction accounts. */
	amount: number | null;
	/** Account numbers folded into this matter (single element when unmerged). */
	mergedItems: string[];
}

function commonPrefixLength(a: string, b: string): number {
	const len = Math.min(a.length, b.length);
	let i = 0;
	while (i < len && a[i] === b[i]) i += 1;
	return i;
}

function normalizedMatterLabel(label: string): string {
	return normalizePrintedLabel(label).trim().toLowerCase();
}

/**
 * Net an account together with its explicitly marked correction account into one
 * matter by a general rule on account numbers and labels (never by a fixed list
 * of municipal account numbers):
 * - An item whose label ends with a correction marker (`EÖB Korrektur`,
 *   `Eröffnungsbilanz-Korrektur`, `Korrektur`, `Berichtigung`, `Storno`) is
 *   netted into the base account in the same 4-digit `Kontenart` whose label
 *   matches the stripped base label (preferring the longest shared digit prefix).
 * - Accounts without an explicit correction marker (even when sharing a label
 *   and numeric stem, e.g. a separate refund sub-account) stay separate so no
 *   unprinted netted sum is invented.
 */
export function netAccountCorrectionPairs<T extends NettableAccountItem>(items: readonly T[]): NettedAccountEntry<T>[] {
	const entries: NettedAccountEntry<T>[] = items.map((it) => ({
		base: it,
		amount: it.amount,
		mergedItems: [it.item],
	}));
	const consumed = new Set<number>();

	for (let j = 0; j < entries.length; j += 1) {
		if (consumed.has(j)) continue;
		const corr = entries[j];
		if (corr.amount === null) continue;
		const corrCode = corr.base.item.trim();
		if (!/^\d{4,}$/.test(corrCode)) continue;
		const corrLabel = corr.base.label.trim();
		if (!CORRECTION_LABEL_SUFFIX_RE.test(corrLabel)) continue;
		const strippedBase = normalizedMatterLabel(corrLabel.replace(CORRECTION_LABEL_SUFFIX_RE, ""));
		if (!strippedBase) continue;
		const kontenart = corrCode.slice(0, 4);

		let bestIdx = -1;
		let bestPrefix = -1;
		for (let i = 0; i < entries.length; i += 1) {
			if (i === j || consumed.has(i)) continue;
			const cand = entries[i];
			if (cand.amount === null) continue;
			const candCode = cand.base.item.trim();
			if (!/^\d{4,}$/.test(candCode) || candCode.slice(0, 4) !== kontenart) continue;
			const candLabel = cand.base.label.trim();
			if (CORRECTION_LABEL_SUFFIX_RE.test(candLabel)) continue;
			if (normalizedMatterLabel(candLabel) !== strippedBase) continue;
			const prefLen = commonPrefixLength(candCode, corrCode);
			if (prefLen > bestPrefix) {
				bestPrefix = prefLen;
				bestIdx = i;
			}
		}
		if (bestIdx !== -1) {
			entries[bestIdx].amount = (entries[bestIdx].amount ?? 0) + corr.amount;
			entries[bestIdx].mergedItems.push(corrCode);
			consumed.add(j);
		}
	}

	return entries.filter((_, idx) => !consumed.has(idx));
}

/**
 * Check whether internal charges or non-cash accounts make up more than half
 * of a kind's total (`> 50 %`) using signed/netted per-matter amounts, and
 * return a one-line plain-language explanation for the overview and kind page.
 */
export function summarizeCashEffectDominance(params: {
	items: readonly { item: string; label?: string; amount: number | null }[];
	rowTotal: number | null;
	side: "income" | "expenses";
	locale: Locale;
}): CashEffectDominanceSummary | null {
	const { items, rowTotal, side, locale } = params;
	if (rowTotal === null || rowTotal <= 0 || items.length === 0) return null;

	const netted = netAccountCorrectionPairs(
		items.map((it) => ({ item: it.item, label: it.label ?? "", amount: it.amount })),
	);

	const reasonAmounts = new Map<string, number>();
	const reasonLabels = copy[locale].accountsChart.reasonLabels;
	let internalSigned = 0;
	let nonCashSigned = 0;
	let hasCashItem = false;
	for (const entry of netted) {
		if (entry.amount === null || entry.amount === 0) continue;
		const info = lookupAccountChart(entry.base.item, locale);
		if (info.cashEffect === "internal") {
			internalSigned += entry.amount;
		} else if (info.cashEffect === "non_cash") {
			nonCashSigned += entry.amount;
			if (info.cashEffectNoteKey) {
				const lbl = reasonLabels[info.cashEffectNoteKey];
				reasonAmounts.set(lbl, (reasonAmounts.get(lbl) ?? 0) + entry.amount);
			}
		} else {
			hasCashItem = true;
		}
	}

	const internalAmount = Math.max(0, internalSigned);
	const nonCashAmount = Math.max(0, nonCashSigned);
	const totalAffectedAmount = internalAmount + nonCashAmount;
	if (totalAffectedAmount <= rowTotal * 0.5) return null;

	const dom = copy[locale].accountsChart.dominance;
	const fmt = (val: number) => formatEuroShort(val, locale);
	const formatReasons = (amounts: Map<string, number>): string => {
		const ordered = [...amounts.entries()]
			.filter(([, amt]) => amt > 0)
			.sort((a, b) => b[1] - a[1])
			.map(([lbl]) => lbl);
		if (ordered.length <= 1) return ordered[0] ?? "";
		if (ordered.length === 2) return `${ordered[0]}${dom.reasonAnd}${ordered[1]}`;
		return `${ordered.slice(0, -1).join(", ")}${dom.reasonAnd}${ordered[ordered.length - 1]}`;
	};

	if (internalAmount > rowTotal * 0.5) {
		const amount = fmt(internalAmount);
		const line = fill(side === "income" ? dom.internalIncome : dom.internalExpenses, { amount });
		return { kind: "internal", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	if (nonCashAmount > rowTotal * 0.5) {
		const amount = fmt(nonCashAmount);
		const reasons = formatReasons(reasonAmounts);
		const isAll = !hasCashItem && nonCashAmount >= rowTotal - netted.length;
		const template =
			side === "income"
				? isAll
					? dom.nonCashIncomeAll
					: dom.nonCashIncomePart
				: isAll
					? dom.nonCashExpensesAll
					: dom.nonCashExpensesPart;
		const line = fill(template, { amount, reasons });
		return { kind: "non_cash", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	const amount = fmt(totalAffectedAmount);
	const line = fill(side === "income" ? dom.mixedIncome : dom.mixedExpenses, { amount });
	return { kind: "mixed", internalAmount, nonCashAmount, totalAffectedAmount, line };
}
