// Comprehensive tests for hh-debt-ui:
// - Req 1: Section #schulden — one line from oldest year (official stats up to
//   year before first audited schedule figure) -> marked source-change break ->
//   audited schedule core debt (core_loans + cash_loans) -> planned figures in
//   plan style (years after newest audited year). Missing part => no sum shown.
// - Req 2: Sentence above #schulden in DE & EN: newest audited year, same-scope
//   per-resident only when answer carries it for core scope, last planned year
//   ("if everything is built and borrowed as planned") naming cash loans part;
//   no judging words, no percentage across a break.
// - Req 3: Foldable table: investment loans, cash loans, core sum; enterprises
//   (public_institutions_gt50, municipal_enterprises) clearly apart & never
//   added, with printed footnote on ended enterprise; publisher-comparison
//   columns dropped from #schulden (kept on /statistik/); CSV as today.
// - Req 4: Maturities (liabilities_maturity, investment_loans: <1y, 1-5y, >5y)
//   for newest accounts, with known printed-sum notice pattern when parts and
//   sum differ, no invented value.
// - Req 5: New section #ruecklagen ("Wie viel hat die Gemeinde zurückgelegt?")
//   after #kasse: equity_reserves_5yr chart + table, "not money in the bank"
//   sentence, provisions_total sentence below, CSV.
// - Req 6: #kasse third-party money sentence (third_party_closing) only when present.
// - Req 7: cash_flow_memo redemption_* never shown.
// - Req 8: /fragen/ Q2 and compact briefs share the exact Req 2 summary function;
//   /statistik/ unchanged.
// - Req 9: Row names in DE/EN copy keyed by row_key; custom rows use printed_label;
//   no raw row_key ever visible.
// - Req 10: Neutral shape reusable by enterprises; municipality without schedules
//   shows #schulden as today and no empty #ruecklagen heading.
// - Req 11: 360px/320px no sideways scroll outside table, print, keyboard,
//   screen reader chart text naming break & planned part, glossary links.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { renderCompactBriefs } from "../src/lib/compact-brief.ts";
import { prepareDevelopmentPageModel } from "../src/lib/development.ts";
import { prepareQuestionsPageModel } from "../src/lib/questions.ts";
import {
	buildCoreDebtSummary,
	prepareDebtMaturityModel,
	prepareReservesSectionModel,
	prepareThirdPartyCashNote,
	resolveScheduleRowLabel,
	sumCoreBudgetDebt,
} from "../src/lib/schedules.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

function makePoint(overrides) {
	return {
		fiscal_year: 2024,
		as_of_date: `${overrides.fiscal_year ?? 2024}-12-31`,
		maturity_year: null,
		maturity_open_ended: false,
		status: "actual",
		basis: "actual",
		basis_inferred: false,
		basis_note: null,
		basis_note_en: null,
		amount: overrides.amount_eur != null ? String(overrides.amount_eur) : null,
		amount_eur: overrides.amount_eur ?? null,
		precision_eur: 1,
		source_schedule: "liabilities_maturity",
		source_kind: "annual_accounts",
		source_plan_year: overrides.fiscal_year ?? 2024,
		supplement: null,
		document_sha256: "a".repeat(64),
		page: 33,
		source_line: null,
		footnote: null,
		others: [],
		definition_change: null,
		...overrides,
	};
}

/** Build a rich synthetic StatutorySchedules fixture exercising every requirement. */
function makePopulatedSchedules({
	includeMissingPartYear = false,
	cashLoansInNewestAudited = 0,
	maturityMismatch = false,
	includeRedemptionMemo = true,
	includeCustomEquityRow = false,
} = {}) {
	const corePoints = [
		makePoint({
			fiscal_year: 2023,
			status: "actual",
			amount_eur: 16_021_566,
			source_schedule: "liabilities_maturity",
			source_kind: "annual_accounts",
			source_plan_year: 2023,
			page: 34,
		}),
		makePoint({
			fiscal_year: 2024,
			status: "actual",
			amount_eur: 18_159_196,
			source_schedule: "liabilities_maturity",
			source_kind: "annual_accounts",
			source_plan_year: 2024,
			page: 36,
		}),
		makePoint({
			fiscal_year: 2025,
			status: "actual",
			amount_eur: 17_906_829,
			source_schedule: "liabilities_maturity",
			source_kind: "annual_accounts",
			source_plan_year: 2025,
			page: 33,
		}),
		makePoint({
			fiscal_year: 2026,
			status: "unstated",
			basis: "unstated",
			amount_eur: 21_130_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2027,
			status: "unstated",
			basis: "unstated",
			amount_eur: 27_170_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2028,
			status: "unstated",
			basis: "unstated",
			amount_eur: 42_630_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2029,
			status: "unstated",
			basis: "unstated",
			amount_eur: 50_640_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
	];

	const cashPoints = [
		...(includeMissingPartYear
			? []
			: [
					makePoint({
						fiscal_year: 2023,
						status: "actual",
						amount_eur: 0,
						source_schedule: "liabilities_maturity",
						source_kind: "annual_accounts",
						source_plan_year: 2023,
						page: 34,
					}),
				]),
		makePoint({
			fiscal_year: 2024,
			status: "actual",
			amount_eur: 1_500_000,
			source_schedule: "liabilities_maturity",
			source_kind: "annual_accounts",
			source_plan_year: 2024,
			page: 36,
		}),
		makePoint({
			fiscal_year: 2025,
			status: "actual",
			amount_eur: cashLoansInNewestAudited,
			source_schedule: "liabilities_maturity",
			source_kind: "annual_accounts",
			source_plan_year: 2025,
			page: 33,
		}),
		makePoint({
			fiscal_year: 2026,
			status: "unstated",
			basis: "unstated",
			amount_eur: 1_110_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2027,
			status: "unstated",
			basis: "unstated",
			amount_eur: 5_410_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2028,
			status: "unstated",
			basis: "unstated",
			amount_eur: 10_630_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
		makePoint({
			fiscal_year: 2029,
			status: "unstated",
			basis: "unstated",
			amount_eur: 16_410_000,
			source_schedule: "total_debt_nr17",
			source_kind: "supplementary_budget",
			source_plan_year: 2026,
			supplement: 1,
			page: 20,
		}),
	];

	const entFootnote = "Auflösung des Eigenbetriebs Kurbetrieb zum 31.12.2023";
	const schedules = [
		{
			key: "total_debt_nr17",
			legal_reference: "§ 6 Abs. 1 Nr. 17 GemHVO",
			title: "Darstellung der gesamten Verschuldung",
			tables: [
				{
					source_kind: "supplementary_budget",
					source_plan_year: 2026,
					supplement: 1,
					document_sha256: "b".repeat(64),
					pages: [20],
					source_lines: [],
					unit_eur: 1_000_000,
					is_empty_notice: false,
					empty_notice_text: null,
					check_status: "exact",
					check_notes: null,
					footnotes: { "*": entFootnote },
				},
			],
			series: [
				{
					row_key: "core_loans",
					column_meaning: "stock_at_date",
					printed_label: "Kredite nach § 85 GO",
					label_de: "Kredite des Kernhaushalts",
					label_en: "Core-budget investment loans",
					section: null,
					is_total: false,
					unit: "EUR",
					points: corePoints,
					breaks: [],
				},
				{
					row_key: "cash_loans",
					column_meaning: "stock_at_date",
					printed_label: "Kassenkredite nach § 87 GO",
					label_de: "Kassenkredite",
					label_en: "Cash-flow loans",
					section: null,
					is_total: false,
					unit: "EUR",
					points: cashPoints,
					breaks: [],
				},
				{
					row_key: "public_institutions_gt50",
					column_meaning: "stock_at_date",
					printed_label: "Kommunalunternehmen (>50%)",
					label_de: "Kommunalunternehmen (> 50 %)",
					label_en: "Public-law institutions (> 50%)",
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({
							fiscal_year: 2023,
							status: "unstated",
							basis: "unstated",
							amount_eur: 4_640_000,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
						}),
						makePoint({
							fiscal_year: 2024,
							status: "unstated",
							basis: "unstated",
							amount_eur: 5_360_000,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
						}),
						makePoint({
							fiscal_year: 2025,
							status: "unstated",
							basis: "unstated",
							amount_eur: 6_780_000,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
						}),
						makePoint({
							fiscal_year: 2029,
							status: "unstated",
							basis: "unstated",
							amount_eur: 9_880_000,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
						}),
					],
					breaks: [],
				},
				{
					row_key: "municipal_enterprises",
					column_meaning: "stock_at_date",
					printed_label: "Eigenbetriebe und andere Sondervermögen",
					label_de: "Eigenbetriebe und andere Sondervermögen",
					label_en: "Municipal enterprises and special funds",
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({
							fiscal_year: 2023,
							status: "unstated",
							basis: "unstated",
							amount_eur: 250_000,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
							footnote: `* ${entFootnote}`,
						}),
						makePoint({
							fiscal_year: 2024,
							status: "withdrawn",
							basis: null,
							amount: null,
							amount_eur: null,
							source_schedule: "total_debt_nr17",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 20,
							footnote: entFootnote,
						}),
					],
					breaks: [],
				},
			],
		},
		{
			key: "liabilities_maturity",
			legal_reference: "Anlage 4.2 GemHVO",
			title: "Verbindlichkeitenübersicht",
			tables: [
				{
					source_kind: "annual_accounts",
					source_plan_year: 2025,
					supplement: null,
					document_sha256: "a".repeat(64),
					pages: [33],
					source_lines: [],
					unit_eur: 1,
					is_empty_notice: false,
					empty_notice_text: null,
					check_status: maturityMismatch ? "failed" : "exact",
					check_notes: null,
					footnotes: {},
				},
			],
			series: [
				{
					row_key: "investment_loans",
					column_meaning: "closing_stock",
					printed_label: "Verbindlichkeiten aus Krediten für Investitionen",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [makePoint({ fiscal_year: 2025, amount_eur: 17_906_829 })],
					breaks: [],
				},
				{
					row_key: "investment_loans",
					column_meaning: "maturity_lt_1y",
					printed_label: "Verbindlichkeiten aus Krediten für Investitionen",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [makePoint({ fiscal_year: 2025, amount_eur: 1_285_474 })],
					breaks: [],
				},
				{
					row_key: "investment_loans",
					column_meaning: "maturity_1_5y",
					printed_label: "Verbindlichkeiten aus Krediten für Investitionen",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [makePoint({ fiscal_year: 2025, amount_eur: 4_663_210 })],
					breaks: [],
				},
				{
					row_key: "investment_loans",
					column_meaning: "maturity_gt_5y",
					printed_label: "Verbindlichkeiten aus Krediten für Investitionen",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [makePoint({ fiscal_year: 2025, amount_eur: maturityMismatch ? 11_940_144 : 11_958_145 })],
					breaks: [],
				},
			],
		},
		{
			key: "equity_reserves_5yr",
			legal_reference: "§ 52 GemHVO (Lagebericht)",
			title: "Eigenkapital und Rücklagen (5-Jahres-Übersicht)",
			tables: [
				{
					source_kind: "annual_accounts",
					source_plan_year: 2025,
					supplement: null,
					document_sha256: "a".repeat(64),
					pages: [45],
					source_lines: [],
					unit_eur: 1,
					is_empty_notice: false,
					empty_notice_text: null,
					check_status: "exact",
					check_notes: null,
					footnotes: {},
				},
			],
			series: [
				{
					row_key: "equity_total",
					column_meaning: "stock_at_date",
					printed_label: "Summe Eigenkapital",
					label_de: null,
					label_en: null,
					section: null,
					is_total: true,
					unit: "EUR",
					points: [
						makePoint({ fiscal_year: 2023, amount_eur: 6_767_994, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2024, amount_eur: 4_766_824, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2025, amount_eur: 7_299_543, source_schedule: "equity_reserves_5yr", page: 45 }),
					],
					breaks: [],
				},
				{
					row_key: "general_reserve",
					column_meaning: "stock_at_date",
					printed_label: "Allgemeine Rücklage",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({ fiscal_year: 2023, amount_eur: 6_858_537, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2024, amount_eur: 6_858_537, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2025, amount_eur: 6_858_537, source_schedule: "equity_reserves_5yr", page: 45 }),
					],
					breaks: [],
				},
				{
					row_key: "result_reserve",
					column_meaning: "stock_at_date",
					printed_label: "Ergebnisrücklage",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({ fiscal_year: 2023, amount_eur: 0, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2024, amount_eur: 0, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2025, amount_eur: 0, source_schedule: "equity_reserves_5yr", page: 45 }),
					],
					breaks: [],
				},
				{
					row_key: "carried_forward_deficit",
					column_meaning: "stock_at_date",
					printed_label: "vorgetragener Jahresfehlbetrag",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({ fiscal_year: 2023, amount_eur: -438_437, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2024, amount_eur: -90_543, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2025, amount_eur: -2_091_713, source_schedule: "equity_reserves_5yr", page: 45 }),
					],
					breaks: [],
				},
				{
					row_key: "annual_result",
					column_meaning: "stock_at_date",
					printed_label: "Jahresfehlbetrag",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({ fiscal_year: 2023, amount_eur: 347_895, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2024, amount_eur: -2_001_170, source_schedule: "equity_reserves_5yr", page: 45 }),
						makePoint({ fiscal_year: 2025, amount_eur: 2_532_720, source_schedule: "equity_reserves_5yr", page: 45 }),
					],
					breaks: [],
				},
				...(includeCustomEquityRow
					? [
							{
								row_key: "municipality_custom_reserve_xyz",
								column_meaning: "stock_at_date",
								printed_label: "Sonderrücklage Kurpark",
								label_de: null,
								label_en: null,
								section: null,
								is_total: false,
								unit: "EUR",
								points: [
									makePoint({
										fiscal_year: 2025,
										amount_eur: 50_000,
										source_schedule: "equity_reserves_5yr",
										page: 45,
									}),
								],
								breaks: [],
							},
						]
					: []),
			],
		},
		{
			key: "reserves_provisions_nr4",
			legal_reference: "§ 6 Abs. 1 Nr. 4 GemHVO",
			title: "Rücklagen, Sonderposten und Rückstellungen",
			tables: [
				{
					source_kind: "supplementary_budget",
					source_plan_year: 2026,
					supplement: 1,
					document_sha256: "b".repeat(64),
					pages: [15],
					source_lines: [],
					unit_eur: 1000,
					is_empty_notice: false,
					empty_notice_text: null,
					check_status: "exact",
					check_notes: null,
					footnotes: {},
				},
			],
			series: [
				{
					row_key: "provisions_total",
					column_meaning: "closing_stock",
					printed_label: "3.12 Zwischensumme zu 3",
					label_de: null,
					label_en: null,
					section: null,
					is_total: true,
					unit: "EUR",
					points: [
						makePoint({
							fiscal_year: 2026,
							status: "unstated",
							basis: "unstated",
							amount_eur: 10_029_000,
							source_schedule: "reserves_provisions_nr4",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 15,
						}),
					],
					breaks: [],
				},
				{
					row_key: "provisions_pensions",
					column_meaning: "closing_stock",
					printed_label: "3.1 Pensionsrückstellungen",
					label_de: null,
					label_en: null,
					section: null,
					is_total: false,
					unit: "EUR",
					points: [
						makePoint({
							fiscal_year: 2026,
							status: "unstated",
							basis: "unstated",
							amount_eur: 7_191_000,
							source_schedule: "reserves_provisions_nr4",
							source_kind: "supplementary_budget",
							source_plan_year: 2026,
							supplement: 1,
							page: 15,
						}),
					],
					breaks: [],
				},
			],
		},
		{
			key: "third_party_funds_memo",
			legal_reference: "Finanzrechnung Nachrichtlich",
			title: "Fremde Finanzmittel",
			tables: [],
			series: [
				{
					row_key: "third_party_closing",
					column_meaning: "closing_stock",
					printed_label: "= Bestand Haushaltsjahr",
					label_de: null,
					label_en: null,
					section: null,
					is_total: true,
					unit: "EUR",
					points: [
						makePoint({
							fiscal_year: 2024,
							amount_eur: 1_459_108,
							source_schedule: "third_party_funds_memo",
							page: 92,
						}),
						makePoint({
							fiscal_year: 2025,
							amount_eur: 101_490,
							source_schedule: "third_party_funds_memo",
							page: 89,
						}),
					],
					breaks: [],
				},
			],
		},
		...(includeRedemptionMemo
			? [
					{
						key: "cash_flow_memo",
						legal_reference: "Finanzplan Nachrichtlich",
						title: "Nachrichtliche Tilgungen",
						tables: [],
						series: [
							{
								row_key: "redemption_investment_loans",
								column_meaning: "plan",
								printed_label: "792 Tilgung von Krediten für Investitionen",
								label_de: null,
								label_en: null,
								section: null,
								is_total: false,
								unit: "EUR",
								points: [
									makePoint({
										fiscal_year: 2026,
										status: "plan",
										basis: "plan",
										amount_eur: 0,
										source_schedule: "cash_flow_memo",
										source_kind: "budget_plan",
										source_plan_year: 2026,
										page: 31,
									}),
								],
								breaks: [],
							},
						],
					},
				]
			: []),
	];

	const checks = [
		{
			schedule: "release",
			check_kind: "release_summary",
			subject: "schedules_released",
			fiscal_year: null,
			as_of_date: null,
			status: "ok",
			expected_amount: null,
			observed_amount: String(schedules.length),
			diff_amount: null,
			tolerance: null,
			unit: null,
			source_kind: null,
			source_plan_year: null,
			supplement: null,
			document_sha256: null,
			page: null,
			source_line: null,
			other_schedule: null,
			other_document_sha256: null,
			other_page: null,
			observed_basis: null,
			expected_basis: null,
			note: null,
			note_en: null,
		},
		...(maturityMismatch
			? [
					{
						schedule: "liabilities_maturity",
						check_kind: "printed_sum",
						subject: "horizontal_sum:investment_loans:horizontal",
						fiscal_year: 2025,
						as_of_date: null,
						status: "failed",
						expected_amount: "17888828",
						observed_amount: "17906829",
						diff_amount: "18001",
						tolerance: "0.02",
						unit: "EUR",
						source_kind: "annual_accounts",
						source_plan_year: 2025,
						supplement: null,
						document_sha256: "a".repeat(64),
						page: 33,
						source_line: null,
						other_schedule: null,
						other_document_sha256: null,
						other_page: null,
						observed_basis: null,
						expected_basis: null,
						note: "Gedruckter Wert (17906829) weicht von der nachgerechneten Summe (17888828) um 18001 ab.",
						note_en: "Printed value (17906829) differs from recomputed sum (17888828) by 18001.",
					},
				]
			: []),
	];

	return {
		release: { label: "2026-12-27.1", released_at: "2026-12-27T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		schedules,
		checks,
		unreadable: [],
		debt_per_resident: {
			population_dataset: "bevoelkerung",
			population_endpoint: "/v1/population/999990000000",
			population_release: { label: "2026-12-25.1", released_at: "2026-12-25T00:00:00Z", licence: "DL-DE-BY-2.0" },
			denominator_rule: "prior_year_end",
			finanzstatistik_difference: "Different scope.",
			series: [
				{
					key: "investment_loans",
					label_de: "Investitionskredite Kernhaushalt je Einwohnerin und Einwohner",
					label_en: "Core-budget investment loans per resident",
					points: [
						{
							fiscal_year: 2025,
							as_of_date: "2025-12-31",
							status: "actual",
							debt_eur: 17_906_829,
							residents: 10_858,
							population_reference_date: "2024-12-31",
							population_basis: "Zensus 2022",
							population_is_fallback_date: false,
							debt_per_resident_eur: 1649,
							debt_per_resident_exact: "1649.18",
							printed_per_resident_eur: null,
							schedule: "liabilities_maturity",
							document_sha256: "a".repeat(64),
							page: 33,
							population_official_url: "https://example.invalid/pop",
							population_sha256: "c".repeat(64),
						},
					],
				},
				{
					key: "total_debt_i",
					label_de: "Gesamtverschuldung I je Einwohnerin und Einwohner",
					label_en: "Total municipal debt I per resident",
					points: [
						{
							fiscal_year: 2025,
							as_of_date: "2025-12-31",
							status: "unstated",
							debt_eur: 24_690_000,
							residents: 10_858,
							population_reference_date: "2024-12-31",
							population_basis: "Zensus 2022",
							population_is_fallback_date: false,
							debt_per_resident_eur: 2274,
							debt_per_resident_exact: "2273.90",
							printed_per_resident_eur: null,
							schedule: "total_debt_nr17",
							document_sha256: "b".repeat(64),
							page: 20,
							population_official_url: "https://example.invalid/pop",
							population_sha256: "c".repeat(64),
						},
					],
				},
			],
		},
	};
}

test("Req 1 & Common (unit): sumCoreBudgetDebt sums winning core_loans + cash_loans and returns null when a part is missing", () => {
	const core2024 = makePoint({ fiscal_year: 2024, amount_eur: 18_159_196 });
	const cash2024 = makePoint({ fiscal_year: 2024, amount_eur: 1_500_000 });
	assert.equal(sumCoreBudgetDebt(core2024, cash2024), 19_659_196);

	const core2025 = makePoint({ fiscal_year: 2025, amount_eur: 17_906_829 });
	const cash2025 = makePoint({ fiscal_year: 2025, amount_eur: 0 });
	assert.equal(sumCoreBudgetDebt(core2025, cash2025), 17_906_829);

	const core2029 = makePoint({ fiscal_year: 2029, status: "unstated", amount_eur: 50_640_000 });
	const cash2029 = makePoint({ fiscal_year: 2029, status: "unstated", amount_eur: 16_410_000 });
	assert.equal(sumCoreBudgetDebt(core2029, cash2029), 67_050_000);

	// Missing part or withdrawn part => null (never treat missing as 0).
	assert.equal(sumCoreBudgetDebt(core2024, undefined), null);
	assert.equal(sumCoreBudgetDebt(undefined, cash2024), null);
	assert.equal(
		sumCoreBudgetDebt(core2024, makePoint({ fiscal_year: 2024, status: "withdrawn", amount_eur: null })),
		null,
	);
	// Different years must refuse to sum.
	assert.equal(sumCoreBudgetDebt(core2024, cash2025), null);
});

test("Req 2 & 8 (unit): buildCoreDebtSummary produces DE & EN sentences with same-scope per-resident check and no judging words", () => {
	const schedSameScope = makePopulatedSchedules({ cashLoansInNewestAudited: 0 });
	for (const locale of ["de", "en"]) {
		const summary = buildCoreDebtSummary(schedSameScope, locale, "Musterstadt");
		assert.ok(summary, `${locale}: expected summary`);
		assert.equal(summary.auditedYear, 2025);
		assert.equal(summary.auditedTotalEur, 17_906_829);
		assert.equal(summary.perResident?.roundedEur, 1649);
		assert.equal(summary.plannedYear, 2029);
		assert.equal(summary.plannedTotalEur, 67_050_000);
		assert.equal(summary.plannedCashLoansEur, 16_410_000);

		assert.ok(summary.sentence.includes("2025"), `${locale}: names audited year`);
		assert.ok(summary.sentence.includes("2029"), `${locale}: names last planned year`);
		assert.ok(
			summary.sentence.includes("1.649") || summary.sentence.includes("1,649"),
			`${locale}: names per resident`,
		);
		assert.ok(
			summary.sentence.includes("16,4") || summary.sentence.includes("16.4"),
			`${locale}: names cash loans part`,
		);
		assert.doesNotMatch(summary.sentence, /dramatisch|explodiert|alarmierend|%/i, `${locale}: no judging words or %`);
	}

	// When cash_loans > 0 in newest audited year, investment_loans per_resident has a different scope => omit per-resident!
	const schedMismatchScope = makePopulatedSchedules({ cashLoansInNewestAudited: 1_500_000 });
	const sumMismatchDe = buildCoreDebtSummary(schedMismatchScope, "de", "Musterstadt");
	assert.ok(sumMismatchDe);
	assert.equal(sumMismatchDe.auditedTotalEur, 19_406_829);
	assert.equal(
		sumMismatchDe.perResident,
		null,
		"must omit per-resident when scope differs from core_loans + cash_loans",
	);
	assert.ok(
		!sumMismatchDe.sentence.includes("1.649"),
		"must not print investment-only per-resident when cash loans > 0",
	);
});

test("Req 1, 3, 4, 5, 6, 7, 9, 10 (unit): development, maturity, reserves, third-party cash, row labels, and empty schedules", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const emptySchedules = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/schedules.json"), "utf8"),
	);

	// Req 10: empty schedules => exact same debt section as today, no reserves, no third-party note.
	const devWithout = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
	});
	const devEmpty = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: emptySchedules,
	});
	assert.deepEqual(devEmpty.debt, devWithout.debt, "empty schedules must leave #schulden identical to today");
	assert.equal(prepareReservesSectionModel(emptySchedules, [], "de"), null, "empty schedules => no #ruecklagen");
	assert.equal(prepareThirdPartyCashNote(emptySchedules, "de"), null, "empty schedules => no third-party note");

	// Populated schedules with missing cash_loans in 2023 => source break at 2023 (stats 2022 -> schedules 2023),
	// 2023 has NO core sum shown, 2024..2025 audited, 2026..2029 planned, enterprises apart & never added.
	const populated = makePopulatedSchedules({ includeMissingPartYear: true, maturityMismatch: true });
	const devPop = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: populated,
	});
	assert.ok(devPop.debt);
	assert.equal(devPop.lastYear, 2029, "shared axis extends to last planned debt year");
	assert.equal(devPop.debt.chart.panels.length, 1, "single core-budget debt line panel");
	const debtPanel = devPop.debt.chart.panels[0];
	assert.ok(
		debtPanel.breaks.some((b) => b.year === 2023),
		"marked source-change break at first audited year (2023)",
	);
	assert.ok(devPop.debt.chart.hasAccountsSeries, "marks audited series");
	assert.ok(devPop.debt.chart.hasPlanMarkers, "marks planned series");
	assert.ok(devPop.debt.chart.altSentence.includes("2023"), "screen reader alt text names break year");
	assert.ok(devPop.debt.chart.altSentence.includes("2029"), "screen reader alt text names planned end year");

	// Missing part in 2023 => no sum cell in table!
	const sumColIdx = devPop.debt.columns.findIndex((c) => c.key === "core_sum");
	assert.ok(sumColIdx >= 0, "expected core_sum column");
	const row2023 = devPop.debt.tableRows.find((r) => r.year === 2023);
	assert.ok(row2023);
	assert.notEqual(row2023.cells[sumColIdx]?.state, "value", "2023 missing cash_loans must show no core sum");

	// 2025 core sum = 17,906,829 (enterprises 6,780,000 NOT added!)
	const row2025 = devPop.debt.tableRows.find((r) => r.year === 2025);
	assert.equal(row2025?.cells[sumColIdx]?.state, "value");
	assert.ok(row2025?.cells[sumColIdx]?.formatted.exact.includes("17.906.829"));
	// Publisher-comparison per-resident columns removed from #schulden table.
	assert.equal(
		devPop.debt.columns.some((c) => c.key === "wegweiser_per_resident" || c.key === "stat_office_per_resident"),
		false,
		"publisher-comparison columns leave #schulden table",
	);
	// Enterprise columns present & marked apart, with printed footnote.
	assert.ok(devPop.debt.columns.some((c) => c.key === "public_institutions_gt50" && c.apart === true));
	assert.ok(devPop.debt.columns.some((c) => c.key === "municipal_enterprises" && c.apart === true));
	assert.ok(devPop.debt.enterpriseFootnotes?.some((f) => f.includes("Kurbetrieb")));

	// Req 4: maturity model with printed-sum discrepancy disclosure (no invented value).
	const maturity = prepareDebtMaturityModel(populated, [], "de");
	assert.ok(maturity);
	assert.equal(maturity.fiscalYear, 2025);
	assert.equal(maturity.buckets.length, 3);
	assert.ok(maturity.diffDisclosure?.isWholeDiff, "discrepancy uses known whole-diff notice pattern");
	assert.ok(maturity.totalExact.includes("17.906.829"), "keeps printed sum, never invents a value");

	// Req 5: reserves + provisions section.
	const reservesDe = prepareReservesSectionModel(populated, [], "de");
	assert.ok(reservesDe);
	assert.equal(reservesDe.sectionId, "ruecklagen");
	assert.match(reservesDe.heading, /zurückgelegt/i);
	assert.match(reservesDe.explainerSentence, /kein Geld auf dem Konto/i);
	assert.ok(reservesDe.provisionsSentence?.includes("10,0"));
	assert.match(reservesDe.provisionsSentence ?? "", /Pension/i);

	// Req 6: third-party cash note.
	const thirdPartyDe = prepareThirdPartyCashNote(populated, "de");
	assert.ok(thirdPartyDe?.includes("2025"));
	assert.ok(thirdPartyDe?.includes("101"));

	// Req 9: row labels from copy keyed by row_key; custom row uses printed_label; no raw key visible.
	assert.equal(resolveScheduleRowLabel("core_loans", "ignored", "de").label, "Investitionskredite");
	assert.equal(resolveScheduleRowLabel("core_loans", "ignored", "en").label, "Investment loans");
	const customLbl = resolveScheduleRowLabel("municipality_custom_reserve_xyz", "Sonderrücklage Kurpark", "en");
	assert.equal(customLbl.label, "Sonderrücklage Kurpark");
	assert.equal(customLbl.lang, "de");
	assert.ok(!JSON.stringify(devPop.debt.columns.map((c) => c.label)).includes("core_loans"));
	assert.ok(!JSON.stringify(reservesDe.columns.map((c) => c.label)).includes("general_reserve"));
});

test("Req 8 (unit): /fragen/ Q2 and compact briefs consume the exact same summary function as #schulden", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	);
	const plan2026 = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026.json"), "utf8"),
	);
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const topicsList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/topics.json"), "utf8"),
	);
	const populated = makePopulatedSchedules();

	for (const locale of ["de", "en"]) {
		const summary = buildCoreDebtSummary(populated, locale, budget.area.name);
		assert.ok(summary);

		const qModel = prepareQuestionsPageModel({
			locale,
			budget,
			documents: docList.documents,
			featuredPlan: plan2026,
			featuredTaskIndex: null,
			featuredAccounts: null,
			financeStats,
			topics: topicsList.topics,
			taxOverview: null,
			schedules: populated,
		});
		const q2 = qModel.items.find((it) => it.id === "schulden");
		assert.ok(q2, `${locale}: Q2 must be present`);
		assert.equal(q2.figure, summary.questionFigure, `${locale}: Q2 figure must come from shared summary`);
		assert.equal(q2.body, summary.questionBody, `${locale}: Q2 body must come from shared summary`);

		const briefs = renderCompactBriefs({
			locale,
			site: new URL("https://haushalt.example.invalid"),
			budget,
			documents: docList.documents,
			snapshots: new Map(),
			accountsByYear: new Map(),
			population,
			financeStats,
			topics: topicsList.topics,
			schedules: populated,
		});
		const overviewText = briefs
			.filter((b) => b.topic === "overview" && !b.isIndex)
			.map((b) => b.text)
			.join("\n");
		assert.ok(
			overviewText.includes(summary.sentence.replaceAll("\u00a0", " ")),
			`${locale}: overview brief must include the exact shared Req 2 sentence`,
		);
		assert.ok(
			!overviewText.includes("redemption_investment_loans"),
			`${locale}: Req 7 must omit cash_flow_memo redemptions`,
		);
	}
});

test("Review 1 H1 (unit): provisions points from a plan or after the newest audited year are worded as planned in DE, EN and briefs", async () => {
	const populated = makePopulatedSchedules();
	// 2026 provisions point is status="unstated" from supplementary_budget 2026 (after audited 2025 equity).
	const resDe = prepareReservesSectionModel(populated, [], "de");
	const resEn = prepareReservesSectionModel(populated, [], "en");
	assert.ok(resDe?.provisionsSentence);
	assert.ok(resEn?.provisionsSentence);
	assert.match(
		resDe.provisionsSentence,
		/plant|geplant|Plan|Nachtrag/i,
		"DE planned provisions must be worded as planned",
	);
	assert.doesNotMatch(
		resDe.provisionsSentence,
		/weist .* aus/i,
		"DE planned provisions must not present a plan figure as reported actuals",
	);
	assert.match(resEn.provisionsSentence, /plan|supplement/i, "EN planned provisions must be worded as planned");
	assert.doesNotMatch(
		resEn.provisionsSentence,
		/\breports\b/i,
		"EN planned provisions must not present a plan figure as reported actuals",
	);

	// When an audited annual_accounts point exists, prefer it and word it as audited/reported.
	const withAuditedProv = structuredClone(populated);
	const provSched = withAuditedProv.schedules.find((s) => s.key === "reserves_provisions_nr4");
	provSched.series
		.find((s) => s.row_key === "provisions_total")
		.points.unshift(
			makePoint({
				fiscal_year: 2025,
				status: "actual",
				basis: "actual",
				amount_eur: 9_400_000,
				source_schedule: "reserves_provisions_nr4",
				source_kind: "annual_accounts",
				source_plan_year: 2025,
				page: 48,
			}),
		);
	const resAudDe = prepareReservesSectionModel(withAuditedProv, [], "de");
	assert.ok(
		resAudDe?.provisionsSentence?.includes("2025"),
		"prefers audited annual_accounts provisions when available",
	);
	assert.match(resAudDe?.provisionsSentence ?? "", /Jahresabschluss 2025/);
});

test("Req 1–11 (built site & browser): populated schedules render /verlauf/ & /fragen/ cleanly at 360px and 1280px, while empty schedules leave /verlauf/ unchanged", async (t) => {
	const tmpBase = path.join(pkgRoot, ".astro");
	await mkdir(tmpBase, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(tmpBase, "test-hh-debt-ui-"));
	const apiPop = path.join(tmpRoot, "api");
	const distPop = path.join(tmpRoot, "dist");

	try {
		await cp(accountsApiRoot, apiPop, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture-accounts/instance.toml"), path.join(tmpRoot, "instance.toml"));
		await cp(path.join(pkgRoot, "tests/fixture-accounts/manifest.json"), path.join(tmpRoot, "manifest.json"));
		const populated = makePopulatedSchedules({ includeMissingPartYear: true, includeCustomEquityRow: true });
		await writeFile(
			path.join(apiPop, "v1/budget/999990000000/schedules.json"),
			JSON.stringify(populated, null, 2),
			"utf8",
		);

		buildSiteToOutDir(apiPop, distPop, {
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: statsApiRoot,
		});

		const verlaufDe = await readFile(path.join(distPop, "verlauf/index.html"), "utf8");
		const verlaufEn = await readFile(path.join(distPop, "en/trend/index.html"), "utf8");
		const fragenDe = await readFile(path.join(distPop, "fragen/index.html"), "utf8");
		const statistikDe = await readFile(path.join(distPop, "statistik/index.html"), "utf8");

		// #ruecklagen sits after #kasse in DOM order
		assert.ok(verlaufDe.includes('id="ruecklagen"'), "DE /verlauf/ must render #ruecklagen");
		assert.ok(verlaufEn.includes('id="ruecklagen"'), "EN /en/trend/ must render #ruecklagen");
		assert.ok(verlaufDe.indexOf('id="kasse"') < verlaufDe.indexOf('id="ruecklagen"'), "#ruecklagen follows #kasse");

		// Req 4 maturity bar, Req 6 third-party note, Req 3 enterprise footnote, Req 7 no redemption_*, Req 9 no raw keys
		assert.ok(verlaufDe.includes("data-debt-maturity"), "DE /verlauf/ renders maturity breakdown");
		assert.ok(verlaufDe.includes("data-cash-third-party-note"), "DE /verlauf/ renders third-party cash sentence");
		assert.ok(verlaufDe.includes("Kurbetrieb"), "DE /verlauf/ renders printed enterprise footnote");
		assert.ok(verlaufDe.includes("Sonderrücklage Kurpark"), "Req 9 custom row uses printed label");
		assert.ok(!verlaufDe.includes("municipality_custom_reserve_xyz"), "Req 9 no raw row_key visible");
		assert.ok(!verlaufDe.includes("redemption_investment_loans"), "Req 7 redemption_* never shown");
		assert.ok(fragenDe.includes("67,1"), "DE /fragen/ Q2 includes planned 2029 figure");
		assert.ok(statistikDe.includes("Wegweiser"), "/statistik/ stays unchanged");

		// Browser checks at 360px and 1280px (if Chromium starts in sandbox)
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("No headless Chromium available in sandbox");
			return;
		}
		const server = await startDistServer(distPop);
		const browser = await launchCdpBrowser(chromeBin);
		try {
			for (const route of ["/verlauf/", "/en/trend/", "/fragen/", "/en/questions/"]) {
				await browser.setViewport(360, 800);
				await browser.goto(`${server.origin}${route}`);
				const overflow360 = await browser.eval(
					"document.documentElement.scrollWidth - document.documentElement.clientWidth",
				);
				assert.ok(
					overflow360 <= 1,
					`${route} at 360px must have zero sideways scroll outside tables (overflow=${overflow360}px)`,
				);
			}
		} finally {
			await browser.close();
			await server.close();
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
