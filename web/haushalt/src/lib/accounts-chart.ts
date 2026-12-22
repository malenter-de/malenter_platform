// Single state chart-of-accounts table (Schleswig-Holstein GemHVO-Doppik SH /
// VV-Kontenrahmen SH, Anlage 2) deciding:
// 1. Non-cash accounts (release of provisions, special items, write-ups,
//    depreciation, capitalised own work, allocations to provisions) and
//    internal charges (rent booked within the administration, internal
//    cost allocations), each with an explicit statutory and chart-of-accounts
//    citation (Req 4, review_1 L5).
// 2. Expansions for known abbreviated or 50-character-truncated printed labels
//    (including "EÖB Korrektur") from the same table; unknown accounts stay as
//    printed (Req 5, review_1 L7).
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
	/** Matches the known abbreviated or truncated printed label (or prefix). */
	match: RegExp;
	/** Replacement text writing out the abbreviation or truncated ending. */
	replacement: string;
}

export interface AccountChartEntry {
	/** Account number or leading digits in the Schleswig-Holstein chart of accounts. */
	prefix: string;
	/** Authoritative statutory & chart-of-accounts citation (document, annex, group/account, §). */
	source: string;
	/** Cash-effect classification when the account brings in/pays out no external cash. */
	cashEffect?: AccountCashEffect;
	/** Key into `copy[locale].accountsChart.notes` for the plain-language explanation. */
	cashEffectNoteKey?: AccountCashEffectNoteKey;
	/** Known printed truncations or abbreviations for this account number/prefix. */
	labelExpansions?: readonly AccountLabelExpansion[];
}

const EOB_CORRECTION_EXPANSION: AccountLabelExpansion = {
	match: /\bEÖB\s+Korrektur\b/,
	replacement: "Eröffnungsbilanz-Korrektur",
};

/**
 * Single authoritative table of Schleswig-Holstein chart-of-accounts entries.
 * Every entry cites its concrete document, annex, Kontengruppe/Kontenart, and
 * (for cash-effect entries) the governing section of GemHVO-Doppik SH; never
 * names a municipality.
 */
export const ACCOUNT_CHART_ENTRIES: readonly AccountChartEntry[] = [
	// --- Income: grants and allocations (41xx) ---
	{
		prefix: "4146",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4146 (Zuweisungen und Zuschüsse für laufende Zwecke von sonstigen öffentlichen Sonderrechnungen); § 38 Abs. 1 Nr. 2 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Zuweisungen u\.?\s*Zuschüsse für lfd\.?\s*Zwecke von sonst\.?$/i,
				replacement: "Zuweisungen und Zuschüsse für laufende Zwecke von sonstigen öffentlichen Sonderrechnungen",
			},
		],
	},
	{
		prefix: "4148",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4148 (Zuweisungen und Zuschüsse für laufende Zwecke von übrigen Bereichen); § 38 Abs. 1 Nr. 2 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Zuweisungen u\.?\s*Zuschüsse für lfd\.?\s*Zwecke von übrig\.?$/i,
				replacement: "Zuweisungen und Zuschüsse für laufende Zwecke von übrigen Bereichen",
			},
		],
	},
	{
		prefix: "416",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 416 (Erträge aus der Auflösung von Sonderposten aus Zuwendungen); § 40 Abs. 5 GemHVO-Doppik SH (nicht zahlungswirksame Ertragsauflösung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialGrants",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},

	// --- Income: public-law fees & contributions (43xx) ---
	{
		prefix: "43113",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4311 (Verwaltungsgebühren, Unterkonto Bürgerbüro/Personalausweise); § 38 Abs. 1 Nr. 4 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /\bP\.-Ausweise\b/,
				replacement: "Personalausweise",
			},
		],
	},
	{
		prefix: "437",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 437 (Erträge aus der Auflösung von Sonderposten aus Beiträgen); § 40 Abs. 5 GemHVO-Doppik SH (nicht zahlungswirksame Ertragsauflösung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialContributions",
	},

	// --- Income: private-law charges & internal rent (44xx) ---
	{
		prefix: "4411009",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4411 (Mieten und Pachten; Unterkonto 4411009 verwaltungsinterne Vermietung); § 15 GemHVO-Doppik SH (interne Verrechnung ohne Außenwirkung)",
		cashEffect: "internal",
		cashEffectNoteKey: "internalRentIncome",
	},
	{
		prefix: "4482",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4482 (Erträge aus Kostenerstattungen und Kostenumlagen von Gemeinden und Gemeindeverbänden); § 38 Abs. 1 Nr. 6 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Erträge aus Kostenerstattungen u\.?\s*Kostenumlagen vo$/i,
				replacement: "Erträge aus Kostenerstattungen und Kostenumlagen von Gemeinden und Gemeindeverbänden",
			},
		],
	},
	{
		prefix: "4484",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4484 (Erträge aus Kostenerstattungen und Kostenumlagen von gesetzlichen Sozialversicherungen); § 38 Abs. 1 Nr. 6 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Erträge aus Kostenerstattungen u\.?\s*Kostenumlagen vo$/i,
				replacement: "Erträge aus Kostenerstattungen und Kostenumlagen von gesetzlichen Sozialversicherungen",
			},
		],
	},
	{
		prefix: "4485",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4485 (Erträge aus Kostenerstattungen von verbundenen Unternehmen, Beteiligungen und Sondervermögen); § 38 Abs. 1 Nr. 6 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4541 (Erträge aus der Veräußerung von Grundstücken und Gebäuden); § 38 Abs. 1 Nr. 7 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Ertr(?:äge|\.) aus der Veräußer\.?\s*von Gru\.?stücken u\.?\s*Gebäu\.?$/i,
				replacement: "Erträge aus der Veräußerung von Grundstücken und Gebäuden",
			},
		],
	},
	{
		prefix: "4542",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4542 (Erträge aus der Veräußerung von beweglichen Sachen über der Wertgrenze); § 38 Abs. 1 Nr. 7 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b/i,
				replacement: "Erträge aus der Veräußerung von beweglichen Sachen",
			},
		],
	},
	{
		prefix: "4543",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4543 (Erträge aus der Veräußerung von beweglichen Sachen unter der Wertgrenze); § 38 Abs. 1 Nr. 7 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Ertr\.\s*aus der Veräußer\.\s*von bew\.\s*Sachen\b/i,
				replacement: "Erträge aus der Veräußerung von beweglichen Sachen",
			},
		],
	},
	{
		prefix: "4551",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4551 (Erträge aus der Veräußerung von Finanzanlagen); § 38 Abs. 1 Nr. 7 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Erträge aus dem Abgang von Finanzanlage$/i,
				replacement: "Erträge aus dem Abgang von Finanzanlagen",
			},
			{
				match: /^Erträge aus der Veräußer\.\s*von Finanzanlagen$/i,
				replacement: "Erträge aus der Veräußerung von Finanzanlagen",
			},
		],
	},
	{
		prefix: "4565",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4565 (Verzinsung von Steuernachforderungen und Steuererstattungen); § 38 Abs. 1 Nr. 7 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Verzinsung von Steuernachforderungen u\.?\s*Steuererst\.?$/i,
				replacement: "Verzinsung von Steuernachforderungen und Steuererstattungen",
			},
		],
	},
	{
		prefix: "457",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 457 (Erträge aus der Auflösung von sonstigen Sonderposten); § 40 Abs. 5 GemHVO-Doppik SH",
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseSpecialOther",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},
	{
		prefix: "4581",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4581 (Erträge aus Zuschreibungen); § 43 Abs. 7 GemHVO-Doppik SH (nicht zahlungswirksame Wertaufholung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "writeUpAssets",
		labelExpansions: [EOB_CORRECTION_EXPANSION],
	},
	{
		prefix: "4582",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4582 (Erträge aus der Auflösung oder Herabsetzung von Rückstellungen); § 24 GemHVO-Doppik SH (nicht zahlungswirksame Auflösung)",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontenart 4583 (Erträge aus der Auflösung von Wertberichtigungen); § 43 GemHVO-Doppik SH (nicht zahlungswirksame Auflösung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "releaseAllowances",
	},

	// --- Income: capitalised own work, inventory, internal allocations (47xx, 48xx) ---
	{
		prefix: "471",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 471 (Aktivierte Eigenleistungen); § 41 Abs. 3 GemHVO-Doppik SH (nicht zahlungswirksame Aktivierung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "capitalisedOwnWork",
	},
	{
		prefix: "472",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 472 (Bestandsveränderungen); § 38 Abs. 1 Nr. 9 GemHVO-Doppik SH (nicht zahlungswirksame Bestandsänderung)",
		cashEffect: "non_cash",
		cashEffectNoteKey: "inventoryChange",
	},
	{
		prefix: "48",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 4), Kontengruppe 48 (Erträge aus internen Leistungsbeziehungen); § 15 GemHVO-Doppik SH",
		cashEffect: "internal",
		cashEffectNoteKey: "internalGeneral",
	},

	// --- Expenses: non-cash provisions (505x-507x) ---
	{
		prefix: "505",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 505 (Zuführungen zu Pensionsrückstellungen); § 24 Abs. 1 Nr. 1 GemHVO-Doppik SH",
		cashEffect: "non_cash",
		cashEffectNoteKey: "allocPensionProvisions",
	},
	{
		prefix: "506",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 506 (Zuführungen zu Beihilferückstellungen); § 24 Abs. 1 Nr. 2 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 507 (Zuführungen zu Rückstellungen für Altersteilzeit); § 24 Abs. 1 Nr. 3 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5231 (Mieten und Pachten; Unterkonto 5231009 verwaltungsinterne Anmietung); § 15 GemHVO-Doppik SH (interne Verrechnung ohne Außenwirkung)",
		cashEffect: "internal",
		cashEffectNoteKey: "internalRentExpense",
	},
	{
		prefix: "5261",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5261 (Besondere Aufwendungen für Beschäftigte, Dienst- und Schutzkleidung); § 38 Abs. 1 Nr. 13 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /\bDienst-u\.\s*Schutzkleidung\b/,
				replacement: "Dienst- und Schutzkleidung",
			},
		],
	},
	{
		prefix: "5262",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5262 (Aus- und Fortbildung); § 38 Abs. 1 Nr. 13 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /\bInhouse-Sem\.$/,
				replacement: "Inhouse-Seminare",
			},
		],
	},
	{
		prefix: "5291",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5291 (Aufwendungen für sonstige Dienstleistungen); § 38 Abs. 1 Nr. 13 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5429 (Sonstige Aufwendungen für die Inanspruchnahme von Rechten und Diensten); § 38 Abs. 1 Nr. 16 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5452 (Erstattungen von Aufwendungen an Gemeinden und Gemeindeverbände); § 38 Abs. 1 Nr. 16 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Erstattungen Aufwendungen an Kreis\/Gem\.(?:\s+|$)/,
				replacement: "Erstattungen von Aufwendungen an Kreis und Gemeinden ",
			},
		],
	},
	{
		prefix: "547",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 547 (Wertveränderungen); § 43 GemHVO-Doppik SH (nicht zahlungswirksame Buchwertanpassung)",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5494 (Aufwendungen aus der Zuführung zu sonstigen Rückstellungen); § 24 GemHVO-Doppik SH",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5498 (Aufwendungen aus der Zuführung zu Sonderposten); § 40 Abs. 5 GemHVO-Doppik SH",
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

	// --- Expenses: interest (55xx) ---
	{
		prefix: "5516",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontenart 5516 (Zinsaufwendungen an sonstige öffentliche Sonderrechnungen); § 38 Abs. 1 Nr. 20 GemHVO-Doppik SH",
		labelExpansions: [
			{
				match: /^Zinsaufwendungen an sonstigen öffentlichen Sonderr\.?$/i,
				replacement: "Zinsaufwendungen an sonstige öffentliche Sonderrechnungen",
			},
		],
	},

	// --- Expenses: depreciation & amortisation (57xx) ---
	{
		prefix: "57",
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 57 (Bilanzielle Abschreibungen); § 43 Abs. 1–6 GemHVO-Doppik SH (nicht zahlungswirksamer Werteverzehr)",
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
		source:
			"VV-Kontenrahmen SH, Anlage 2 (Kontenklasse 5), Kontengruppe 58 (Aufwendungen aus internen Leistungsbeziehungen); § 15 GemHVO-Doppik SH",
		cashEffect: "internal",
		cashEffectNoteKey: "internalGeneral",
	},
];

export interface ResolvedAccountChartInfo {
	cashEffect: AccountCashEffect | null;
	cashEffectNote: string | null;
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
				source: entry.source,
			};
		}
	}
	return {
		cashEffect: null,
		cashEffectNote: null,
		source: matches[0]?.source ?? null,
	};
}

export interface FormattedAccountLabel {
	label: string;
	/** `"de"` for printed German labels on English pages; `undefined` for localized fallback labels. */
	labelLang?: string;
	isUnnamed: boolean;
	wasExpanded: boolean;
}

/**
 * Format an account's display label using `ACCOUNT_CHART_ENTRIES`:
 * - Empty printed labels become `"Konto {item} (im Plan ohne Namen)"` (DE) or
 *   `"Account {item} (unnamed in plan)"` (EN), never a blank row.
 * - Known abbreviated or cut printed labels are written out from the table.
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
		};
	}

	const dataLang = locale === "de" ? undefined : "de";
	const matches = matchingChartEntries(code);
	let current = trimmed;
	let wasExpanded = false;
	for (const entry of matches) {
		if (!entry.labelExpansions) continue;
		for (const exp of entry.labelExpansions) {
			if (exp.match.test(current)) {
				current = current.replace(exp.match, exp.replacement).trim();
				wasExpanded = true;
			}
		}
	}

	return {
		label: normalizePrintedLabel(current),
		labelLang: dataLang,
		isUnnamed: false,
		wasExpanded,
	};
}

export interface CashEffectDominanceSummary {
	kind: "internal" | "non_cash" | "mixed";
	internalAmount: number;
	nonCashAmount: number;
	totalAffectedAmount: number;
	line: string;
}

/**
 * Check whether internal charges or non-cash accounts make up more than half
 * of a kind's total (`> 50 %`) and return a one-line plain-language explanation
 * for the overview and kind page (Req 4).
 */
export function summarizeCashEffectDominance(params: {
	items: readonly { item: string; amount: number | null }[];
	rowTotal: number | null;
	side: "income" | "expenses";
	locale: Locale;
}): CashEffectDominanceSummary | null {
	const { items, rowTotal, side, locale } = params;
	if (rowTotal === null || rowTotal <= 0 || items.length === 0) return null;

	let internalAmount = 0;
	let nonCashAmount = 0;
	for (const entry of items) {
		if (entry.amount === null || entry.amount <= 0) continue;
		const info = lookupAccountChart(entry.item, locale);
		if (info.cashEffect === "internal") {
			internalAmount += entry.amount;
		} else if (info.cashEffect === "non_cash") {
			nonCashAmount += entry.amount;
		}
	}

	const totalAffectedAmount = internalAmount + nonCashAmount;
	if (totalAffectedAmount <= rowTotal * 0.5) return null;

	const dom = copy[locale].accountsChart.dominance;
	const fmt = (val: number) => formatEuroShort(val, locale);

	if (internalAmount > rowTotal * 0.5) {
		const amount = fmt(internalAmount);
		const line = fill(side === "income" ? dom.internalIncome : dom.internalExpenses, { amount });
		return { kind: "internal", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	if (nonCashAmount > rowTotal * 0.5) {
		const amount = fmt(nonCashAmount);
		const isAll = nonCashAmount >= rowTotal - items.length;
		const template =
			side === "income"
				? isAll
					? dom.nonCashIncomeAll
					: dom.nonCashIncomePart
				: isAll
					? dom.nonCashExpensesAll
					: dom.nonCashExpensesPart;
		const line = fill(template, { amount });
		return { kind: "non_cash", internalAmount, nonCashAmount, totalAffectedAmount, line };
	}

	const amount = fmt(totalAffectedAmount);
	const line = fill(side === "income" ? dom.mixedIncome : dom.mixedExpenses, { amount });
	return { kind: "mixed", internalAmount, nonCashAmount, totalAffectedAmount, line };
}
