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
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile as svelteCompile } from "svelte/compiler";
import { render as svelteRender } from "svelte/server";
import { renderCompactBriefs } from "../src/lib/compact-brief.ts";
import { prepareDevelopmentPageModel } from "../src/lib/development.ts";
import { resolveLicence } from "../src/lib/licences.ts";
import { prepareQuestionsPageModel } from "../src/lib/questions.ts";
import {
	buildCoreDebtSummary,
	prepareDebtMaturityModel,
	prepareReservesSectionModel,
	prepareScheduleDebtSection,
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
			document_sha256: "b".repeat(64),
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
			document_sha256: "b".repeat(64),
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
			document_sha256: "b".repeat(64),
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
			document_sha256: "b".repeat(64),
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
							document_sha256: "b".repeat(64),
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
								printed_label: "792 Tilgung Sonderkredit ZZZ",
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
										amount_eur: 777_123,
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
		// Review 2 L1: explicitly assert planned total AND the plan condition clause in both languages
		assert.ok(summary.sentence.includes(locale === "de" ? "67,1" : "67.1"), `${locale}: names planned total (67.1M)`);
		assert.ok(
			summary.sentence
				.toLowerCase()
				.includes(
					locale === "de"
						? "alles so gebaut und geliehen wie geplant"
						: "if everything is built and borrowed as planned",
				),
			`${locale}: states plan condition clause`,
		);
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
	assert.ok(devEmpty.debt, "empty schedules still builds legacy statistics #schulden section");
	const legacyColKeys = devEmpty.debt.columns.map((c) => c.key);
	assert.deepEqual(
		legacyColKeys,
		["total", "non_public", "wegweiser_per_resident", "stat_office_per_resident"],
		"F7: empty schedules keeps legacy official-statistics columns on #schulden",
	);
	assert.equal(devEmpty.debt.scheduleSources, undefined, "F7: empty schedules has no scheduleSources");
	assert.equal(devEmpty.debt.maturity, undefined, "F7: empty schedules has no maturity block");
	assert.equal(devEmpty.debt.enterpriseFootnotes, undefined, "F7: empty schedules has no enterpriseFootnotes");
	assert.equal(devEmpty.debt.columnGroups, undefined, "F7: empty schedules has no enterprise column groups");
	assert.equal(
		devEmpty.debt.chart.panels.some((p) =>
			p.series.some((s) => s.seriesKind === "accounts" || s.seriesKind === "plan"),
		),
		false,
		"F7: empty schedules chart contains only official statistics series",
	);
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
	assert.equal(devPop.lastYear, 2024, "L2: shared axis for taxes/rates/district stays at its own end year");
	assert.equal(devPop.debt.chart.years.at(-1), 2029, "L2: debt chart's own axis extends to last planned debt year");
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

	// M3: verify per-series years, line styles, series kinds, and planned table sums (2026..2029)
	const statSeries = debtPanel.series.find((s) => s.seriesKind === "stat");
	const auditedSeries = debtPanel.series.find((s) => s.seriesKind === "accounts");
	const plannedSeries = debtPanel.series.find((s) => s.seriesKind === "plan");
	assert.ok(statSeries, "expected official statistics series before firstAuditedYear");
	assert.ok(auditedSeries, "expected audited schedule series");
	assert.ok(plannedSeries, "expected planned schedule series");
	const statPlottedYears = statSeries.points.filter((p) => p.value !== null).map((p) => p.year);
	const auditedPlottedYears = auditedSeries.points.filter((p) => p.value !== null).map((p) => p.year);
	const plannedPlottedPoints = plannedSeries.points.filter((p) => p.value !== null);
	const plannedPlottedYears = plannedPlottedPoints.map((p) => p.year);
	assert.ok(
		statPlottedYears.length > 0 && statPlottedYears.every((yr) => yr < 2023),
		`statistics line must stop strictly before firstAuditedYear (2023), got ${statPlottedYears.join(",")}`,
	);
	assert.deepEqual(auditedPlottedYears, [2024, 2025], "audited series plots only audited years with complete sum");
	assert.equal(auditedSeries.lineStyle, "solid");
	assert.deepEqual(plannedPlottedYears, [2026, 2027, 2028, 2029], "planned series plots every planned year 2026..2029");
	assert.equal(plannedSeries.lineStyle, "dashed", "planned series must be drawn dashed");
	assert.ok(
		plannedPlottedPoints.every((p) => p.isPlan === true),
		"every planned point must carry isPlan=true",
	);

	// Missing part in 2023 => no sum cell in table!
	const sumColIdx = devPop.debt.columns.findIndex((c) => c.key === "core_sum");
	assert.ok(sumColIdx >= 0, "expected core_sum column");
	const row2023 = devPop.debt.tableRows.find((r) => r.year === 2023);
	assert.ok(row2023);
	assert.notEqual(row2023.cells[sumColIdx]?.state, "value", "2023 missing cash_loans must show no core sum");

	// 2024..2029 core sums in table (enterprises NEVER added!)
	const expectedSums = {
		2024: "19.659.196",
		2025: "17.906.829",
		2026: "22.240.000",
		2027: "32.580.000",
		2028: "53.260.000",
		2029: "67.050.000",
	};
	for (const [yrStr, exactSub] of Object.entries(expectedSums)) {
		const row = devPop.debt.tableRows.find((r) => r.year === Number(yrStr));
		assert.equal(row?.cells[sumColIdx]?.state, "value", `year ${yrStr} must have core sum`);
		assert.ok(
			row?.cells[sumColIdx]?.formatted.exact.includes(exactSub),
			`year ${yrStr} expected ${exactSub}, got ${row?.cells[sumColIdx]?.formatted.exact}`,
		);
	}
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
		const allBriefText = briefs.map((b) => b.text).join("\n");
		assert.ok(
			!allBriefText.includes("redemption_investment_loans") &&
				!allBriefText.includes("Sonderkredit ZZZ") &&
				!allBriefText.includes("777.123") &&
				!allBriefText.includes("777,123") &&
				!allBriefText.includes("777123"),
			`${locale}: Req 7 / F7 must omit cash_flow_memo redemptions (key, printed label, and amount)`,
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

test("Review 1 M1 (unit): sub-row and vertical printed_sum checks must not trigger maturity notice or remove bar shares", () => {
	const sched = makePopulatedSchedules({ maturityMismatch: false });
	sched.checks.push(
		{
			schedule: "liabilities_maturity",
			check_kind: "printed_sum",
			subject: "horizontal_sum:investment_loans_private:horizontal",
			fiscal_year: 2025,
			as_of_date: null,
			status: "failed",
			expected_amount: "17218613.05",
			observed_amount: "17200613.05",
			diff_amount: "18000",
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
			note: "Privatsektor-Unterzeile weicht um 18.000 ab.",
			note_en: "Private-lender sub-row differs by 18,000.",
		},
		{
			schedule: "liabilities_maturity",
			check_kind: "printed_sum",
			subject: "vertical_sum:investment_loans:maturity_gt_5y",
			fiscal_year: 2025,
			as_of_date: null,
			status: "failed",
			expected_amount: "11958145",
			observed_amount: "11940145",
			diff_amount: "18000",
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
			note: "Vertikale Summe der Unterzeilen weicht ab.",
			note_en: "Vertical sub-row sum differs.",
		},
	);
	const maturity = prepareDebtMaturityModel(sched, [], "de");
	assert.ok(maturity);
	assert.equal(
		maturity.diffDisclosure,
		null,
		"sub-row/vertical checks must not fire maturity horizontal-sum disclosure",
	);
	assert.ok(
		maturity.buckets.every((b) => b.share !== null && b.shareLabel !== null),
		"bar shares must stay populated when horizontal_sum:investment_loans is exact",
	);
});

test("Review 1 M2 (unit): compact overview briefs retain official debt statistics (pre-audited years & publisher) and maturity discrepancy note alongside schedules", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	);
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const topicsList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/topics.json"), "utf8"),
	);
	const populated = makePopulatedSchedules({ maturityMismatch: true });

	const briefsDe = renderCompactBriefs({
		locale: "de",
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
	// Verify Review 1 M2: debt brief (moved from overview under S3) retains pre-audited official statistics & maturity discrepancy
	const debtBriefText = briefsDe
		.filter((b) => (b.topic === "debt" || b.topic === "overview") && !b.isIndex)
		.map((b) => b.text)
		.join("\n");
	assert.ok(debtBriefText.includes("2009"), "briefs must retain pre-audited official statistics year 2009");
	assert.ok(
		debtBriefText.includes(financeStats.sources[0].publisher),
		`briefs must keep official statistics publisher (${financeStats.sources[0].publisher})`,
	);
	assert.ok(
		debtBriefText.includes("18001") || debtBriefText.includes("17906829"),
		"briefs must carry the maturity printed-sum discrepancy note",
	);
});

test("Review 1 L1 (unit): Q2 body does not repeat the planned total already shown in Q2 figure", () => {
	const populated = makePopulatedSchedules();
	for (const locale of ["de", "en"]) {
		const summary = buildCoreDebtSummary(populated, locale, "Musterstadt");
		assert.ok(summary?.plannedShort);
		assert.ok(summary.questionFigure.includes(summary.plannedShort), `${locale}: Q2 figure states planned total`);
		assert.doesNotMatch(summary.questionFigure, /Einw\.|per res\./, `${locale}: Q2 figure abbreviates nothing`);
		assert.ok(
			!summary.questionBody.includes(summary.plannedShort),
			`${locale}: Q2 body must not repeat planned total ${summary.plannedShort} already in Q2 figure`,
		);
	}
});

test("Review 1 L3 & L4 (unit): enterprise CSV names its own document, municipal_enterprises adds source, footnote mark matches its own column, and withdrawn cells say withdrawn", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));

	// Build fixture where:
	// - 2025 core debt is from annual_accounts 2025 ("a".repeat(64)) while public_institutions_gt50 is from 1. Nachtrag 2026 ("b".repeat(64))
	// - municipal_enterprises has a distinct document sha ("d".repeat(64)) and is withdrawn in 2024
	// - footnote sits ONLY on public_institutions_gt50 (not on municipal_enterprises)
	const sched = makePopulatedSchedules();
	const debtSched = sched.schedules.find((s) => s.key === "total_debt_nr17");
	const pubSer = debtSched.series.find((s) => s.row_key === "public_institutions_gt50");
	const munSer = debtSched.series.find((s) => s.row_key === "municipal_enterprises");
	for (const pt of pubSer.points) {
		pt.document_sha256 = "b".repeat(64);
	}
	pubSer.points[0].footnote = "* Hinweis nur zu Kommunalunternehmen";
	for (const pt of munSer.points) {
		pt.document_sha256 = "d".repeat(64);
		pt.source_kind = "budget_plan";
		pt.source_plan_year = 2024;
		pt.supplement = null;
		pt.footnote = null;
	}

	const dev = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: sched,
	});
	assert.ok(dev.debt);

	// L3: CSV row for 2025 must explicitly name the enterprise figure's own document ("1. Nachtrag 2026")
	const csvText = decodeURIComponent(dev.debt.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	const csvRow2025 = csvText.split(/\r?\n/).find((line) => line.startsWith("2025,"));
	assert.ok(csvRow2025, "expected 2025 CSV row");
	assert.ok(
		csvRow2025.includes("1. Nachtrag 2026"),
		`2025 CSV row must name the enterprise figure's own document (1. Nachtrag 2026), got: ${csvRow2025}`,
	);

	// L4a: municipal_enterprises distinct document ("d".repeat(64)) must appear in scheduleSources
	assert.ok(
		dev.debt.scheduleSources?.some((s) => s.sha256 === "d".repeat(64)),
		"municipal_enterprises document must be included in scheduleSources",
	);

	// L4b: footnote mark "*" belongs ONLY on public_institutions_gt50, NOT on municipal_enterprises
	const pubCol = dev.debt.columns.find((c) => c.key === "public_institutions_gt50");
	const munCol = dev.debt.columns.find((c) => c.key === "municipal_enterprises");
	assert.ok(pubCol?.label.includes("*"), `public_institutions_gt50 should carry footnote mark, got: ${pubCol?.label}`);
	assert.ok(
		!munCol?.label.includes("*"),
		`municipal_enterprises must not carry footnote mark when footnote came from public_institutions_gt50, got: ${munCol?.label}`,
	);

	// L4c: withdrawn enterprise cell in 2024 carries withdrawn alt text instead of generic "nicht erhoben"
	const munIdx = dev.debt.columns.findIndex((c) => c.key === "municipal_enterprises");
	const row2024 = dev.debt.tableRows.find((r) => r.year === 2024);
	assert.ok(row2024);
	assert.equal(row2024.cells[munIdx]?.state, "not_collected");
	assert.match(
		row2024.cells[munIdx]?.alt ?? "",
		/entfallen|aufgelöst|weggefallen/i,
		"withdrawn enterprise cell must carry withdrawn accessible wording",
	);
});

test("Review 1 L5 (unit): reserves honor ScheduleSeries.breaks and non-actual status, and third-party cash words non-actual points as planned", () => {
	// Case A: equity_total has a documented break at 2024 => chart records break and answerSentence does not compare 2023 to 2025 across it.
	const withBreak = makePopulatedSchedules();
	const eqSched = withBreak.schedules.find((s) => s.key === "equity_reserves_5yr");
	const eqTotal = eqSched.series.find((s) => s.row_key === "equity_total");
	eqTotal.breaks = [
		{
			fiscal_year: 2024,
			kind: "opening_balance_break",
			note: "Neubewertung der Eröffnungsbilanz 2024.",
			note_en: "Revaluation of opening balance sheet in 2024.",
		},
	];
	const resBreakDe = prepareReservesSectionModel(withBreak, [], "de");
	assert.ok(resBreakDe);
	assert.ok(
		resBreakDe.chart.panels[0].breaks.some((b) => b.year === 2024),
		"reserves chart must mark documented break at 2024",
	);
	assert.ok(
		resBreakDe.chart.panels[0].series[0].breakYears.includes(2024),
		"reserves chart series must interrupt line at 2024",
	);
	assert.ok(
		!resBreakDe.answerSentence.includes("2023"),
		`reserves answer must not compare across 2024 break back to 2023: ${resBreakDe.answerSentence}`,
	);

	// Case B: equity_total has ONLY a planned/non-actual point => must not say "laut Jahresabschluss" / "annual accounts"
	const plannedOnly = makePopulatedSchedules();
	const eqPlanned = plannedOnly.schedules
		.find((s) => s.key === "equity_reserves_5yr")
		.series.find((s) => s.row_key === "equity_total");
	eqPlanned.points = [
		makePoint({
			fiscal_year: 2026,
			status: "plan",
			basis: "plan",
			amount_eur: 6_500_000,
			source_schedule: "equity_reserves_5yr",
			source_kind: "budget_plan",
			source_plan_year: 2026,
			page: 45,
		}),
	];
	const resPlanDe = prepareReservesSectionModel(plannedOnly, [], "de");
	assert.ok(resPlanDe);
	assert.doesNotMatch(
		resPlanDe.answerSentence,
		/Jahresabschluss/i,
		"non-actual equity point must not be called laut Jahresabschluss",
	);

	// Case C: third_party_closing has ONLY a planned/non-actual point => must not say "waren das" / "this stood at"
	const tpPlanned = makePopulatedSchedules();
	const tpSeries = tpPlanned.schedules
		.find((s) => s.key === "third_party_funds_memo")
		.series.find((s) => s.row_key === "third_party_closing");
	tpSeries.points = [
		makePoint({
			fiscal_year: 2026,
			status: "plan",
			basis: "plan",
			amount_eur: 120_000,
			source_schedule: "third_party_funds_memo",
			source_kind: "budget_plan",
			source_plan_year: 2026,
			page: 89,
		}),
	];
	const tpDe = prepareThirdPartyCashNote(tpPlanned, "de");
	const tpEn = prepareThirdPartyCashNote(tpPlanned, "en");
	assert.ok(tpDe && tpEn);
	assert.doesNotMatch(tpDe, /waren das/i, "DE planned third-party cash must not use past actuals wording");
	assert.doesNotMatch(tpEn, /stood at/i, "EN planned third-party cash must not use past actuals wording");
});

test("Session H1 (unit): reserves gap adapts when #ruecklagen exists, Q12 answers with #ruecklagen sentence & link, and empty schedules stay unchanged", async () => {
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
	const topicsList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/topics.json"), "utf8"),
	);
	const populated = makePopulatedSchedules();

	for (const locale of ["de", "en"]) {
		const reserves = prepareReservesSectionModel(populated, docList.documents, locale);
		assert.ok(reserves);
		const qModelPop = prepareQuestionsPageModel({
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
		const q12Pop = qModelPop.items.find((it) => it.id === "ruecklagen-gemeindewerke");
		assert.ok(q12Pop);
		assert.equal(
			q12Pop.figure,
			reserves.answerSentence,
			`${locale}: Q12 must answer reserves with the exact #ruecklagen sentence`,
		);
		assert.ok(
			q12Pop.links.some((l) => l.href.endsWith("#ruecklagen")),
			`${locale}: Q12 must link to #ruecklagen`,
		);
		assert.ok(
			q12Pop.body.startsWith(reserves.explainerSentence),
			`${locale}: Q12 must say that equity is no money in the bank`,
		);
		assert.doesNotMatch(
			q12Pop.body,
			/Rücklagen und Eigenkapital stehen in der Bilanz|Reserves and equity are in the closing balance sheet/i,
			`${locale}: Q12 must not claim reserves are missing when #ruecklagen exists`,
		);
		const resGapPop = qModelPop.dataGaps.find((g) => g.id === "reserves");
		assert.ok(resGapPop);
		assert.doesNotMatch(
			resGapPop.title,
			/^Rücklagen und Bilanz$|^Reserves and balance sheet$/i,
			`${locale}: with #ruecklagen, gap title names only the full balance sheet`,
		);
	}
});

test("Session M1 (unit): enterprise debt before firstAuditedYear stands in table & CSV with its footnotes", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const sched = makePopulatedSchedules();
	const debtSched = sched.schedules.find((s) => s.key === "total_debt_nr17");
	const pubSer = debtSched.series.find((s) => s.row_key === "public_institutions_gt50");
	// Add a pre-audited 2022 enterprise point with its own footnote (firstAuditedYear in makePopulatedSchedules is 2023)
	pubSer.points.unshift(
		makePoint({
			fiscal_year: 2022,
			status: "unstated",
			basis: "unstated",
			amount_eur: 2_760_000,
			source_schedule: "total_debt_nr17",
			source_kind: "budget_plan",
			source_plan_year: 2024,
			document_sha256: "f".repeat(64),
			page: 19,
			footnote: "* Vorjahres-Fußnote 2022",
		}),
	);

	const dev = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: sched,
	});
	assert.ok(dev.debt);
	const pubIdx = dev.debt.columns.findIndex((c) => c.key === "public_institutions_gt50");
	const row2022 = dev.debt.tableRows.find((r) => r.year === 2022);
	assert.ok(row2022, "expected 2022 row");
	assert.equal(row2022.cells[pubIdx]?.state, "value", "2022 pre-audited enterprise debt must have state=value");
	assert.ok(row2022.cells[pubIdx]?.formatted.exact.includes("2.760.000"));
	assert.ok(
		dev.debt.enterpriseFootnotes?.some((f) => f.includes("Vorjahres-Fußnote 2022")),
		"pre-audited enterprise footnote must be retained",
	);
	const csvText = decodeURIComponent(dev.debt.csvHref.replace(/^data:text\/csv;charset=utf-8,/, ""));
	const csvRow2022 = csvText.split(/\r?\n/).find((l) => l.startsWith("2022,"));
	assert.ok(csvRow2022?.includes("2760000"), `2022 CSV row must include 2760000, got: ${csvRow2022}`);
});

test("Session M2 (unit): breaks and definition_change on debt schedules produce chart markers, notes, interrupted line, and prevent comparing across breaks", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));

	const sched = makePopulatedSchedules();
	const debtSched = sched.schedules.find((s) => s.key === "total_debt_nr17");
	const coreSer = debtSched.series.find((s) => s.row_key === "core_loans");
	coreSer.breaks = [
		{
			fiscal_year: 2025,
			kind: "scope_change",
			note: "Änderung des Berichtskreises 2025.",
			note_en: "Scope change in 2025.",
		},
	];
	const pt2027 = coreSer.points.find((p) => p.fiscal_year === 2027);
	pt2027.definition_change = {
		kind: "definition_change",
		note: "Neue Abgrenzung ab 2027.",
		note_en: "New definition from 2027.",
	};

	const dev = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: sched,
	});
	assert.ok(dev.debt);
	const panel = dev.debt.chart.panels[0];
	assert.ok(
		panel.breaks.some((b) => b.year === 2025),
		"chart must mark core_loans break at 2025",
	);
	assert.ok(
		panel.breaks.some((b) => b.year === 2027),
		"chart must mark definition_change at 2027",
	);
	assert.ok(dev.debt.chart.breakNotes.some((n) => n.text.includes("Berichtskreises 2025")));
	assert.ok(dev.debt.chart.breakNotes.some((n) => n.text.includes("Abgrenzung ab 2027")));
	const auditedSer = panel.series.find((s) => s.seriesKind === "accounts");
	const plannedSer = panel.series.find((s) => s.seriesKind === "plan");
	assert.ok(auditedSer?.breakYears.includes(2025), "audited series must interrupt at 2025 break");
	assert.ok(plannedSer?.breakYears.includes(2027), "planned series must interrupt at 2027 break");

	// Sentence must not compare audited 2025 against planned 2029 across the 2027 break!
	const summary = buildCoreDebtSummary(sched, "de", "Musterstadt");
	assert.ok(summary);
	assert.equal(summary.plannedYear, null, "sentence must not compare across a break in planned stretch");
	assert.ok(!summary.sentence.includes("2029"), `sentence must not compare across 2027 break: ${summary.sentence}`);
});

test("Session L2 (unit): taxes, taxRates and districtState charts keep their own end year and do not stretch to 2029", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const series = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/series.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const populated = makePopulatedSchedules();

	const devWithout = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
	});
	const devWith = prepareDevelopmentPageModel({
		financeStats,
		population,
		budget,
		series,
		accountingSwitch: null,
		locale: "de",
		schedules: populated,
	});
	assert.equal(Math.max(...devWith.debt.chart.years), 2029, "debt chart extends to 2029");
	if (devWithout.taxes && devWith.taxes) {
		assert.deepEqual(devWith.taxes.chart.years, devWithout.taxes.chart.years, "taxes axis unchanged");
	}
	if (devWithout.taxRates && devWith.taxRates) {
		assert.deepEqual(devWith.taxRates.chart.years, devWithout.taxRates.chart.years, "taxRates axis unchanged");
	}
	if (devWithout.districtState && devWith.districtState) {
		assert.deepEqual(
			devWith.districtState.chart.years,
			devWithout.districtState.chart.years,
			"districtState axis unchanged",
		);
	}
});

test("Session L5, L6, L7 (unit): incomplete last planned year, pension-less provisions, and mixed audited/planned equity", () => {
	// L5: last planned year (2029) lacks cash_loans => omit plan half rather than silently claiming 2028 is end of plan
	const incomplete2029 = makePopulatedSchedules();
	const debtSched = incomplete2029.schedules.find((s) => s.key === "total_debt_nr17");
	const cashSer = debtSched.series.find((s) => s.row_key === "cash_loans");
	cashSer.points = cashSer.points.filter((p) => p.fiscal_year !== 2029);
	const sumL5De = buildCoreDebtSummary(incomplete2029, "de", "Musterstadt");
	assert.ok(sumL5De);
	assert.ok(
		!sumL5De.sentence.includes("2028"),
		`L5 must not silently present 2028 as end of plan: ${sumL5De.sentence}`,
	);

	// L6: without pensions figure, neither audited nor planned provisionsTotalOnly claims "vor allem für Pensionen" / "above all for pensions"
	const noPensions = makePopulatedSchedules();
	const provSched = noPensions.schedules.find((s) => s.key === "reserves_provisions_nr4");
	provSched.series = provSched.series.filter((s) => s.row_key !== "provisions_pensions");
	const resNoPenDe = prepareReservesSectionModel(noPensions, [], "de");
	const resNoPenEn = prepareReservesSectionModel(noPensions, [], "en");
	assert.ok(resNoPenDe?.provisionsSentence && resNoPenEn?.provisionsSentence);
	assert.doesNotMatch(resNoPenDe.provisionsSentence, /Pension/i, "DE L6 drops pensions clause when no pension figure");
	assert.doesNotMatch(resNoPenEn.provisionsSentence, /pension/i, "EN L6 drops pensions clause when no pension figure");

	// L7: mixed audited (2023-2025) + planned (2026) equity keeps audited solid and puts 2026 in separate dashed plan series
	const mixedEq = makePopulatedSchedules();
	const eqTotal = mixedEq.schedules
		.find((s) => s.key === "equity_reserves_5yr")
		.series.find((s) => s.row_key === "equity_total");
	eqTotal.points.push(
		makePoint({
			fiscal_year: 2026,
			status: "plan",
			basis: "plan",
			amount_eur: 5_000_000,
			source_schedule: "equity_reserves_5yr",
			source_kind: "budget_plan",
			source_plan_year: 2026,
			page: 45,
		}),
	);
	const resMixed = prepareReservesSectionModel(mixedEq, [], "de");
	assert.ok(resMixed);
	const eqSeries = resMixed.chart.panels[0].series;
	const audEqSer = eqSeries.find((s) => s.seriesKind === "accounts");
	const planEqSer = eqSeries.find((s) => s.seriesKind === "plan");
	assert.ok(audEqSer && audEqSer.lineStyle === "solid", "L7: audited equity years stay solid accounts series");
	assert.ok(planEqSer && planEqSer.lineStyle === "dashed", "L7: planned equity year sits in dashed plan series");
	assert.match(resMixed.tableCaption, /Plan|Haushaltsplan/i, "L7: mixed table caption names plan alongside accounts");
});

test("Session S3 (unit): dedicated haushalt-schulden.txt / en/budget-debt.txt topic brief keeps overview as ONE file with >= 500 chars spare", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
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
		const overviews = briefs.filter((b) => b.topic === "overview");
		assert.equal(overviews.length, 1, `${locale}: overview must stay ONE single file (never split -1/-2)`);
		assert.ok(
			overviews[0].chars <= 8_500,
			`${locale}: overview must keep >= 500 chars spare below 9000 (got ${overviews[0].chars})`,
		);
		const debtPath = locale === "de" ? "/haushalt-schulden.txt" : "/en/budget-debt.txt";
		const debtFile = briefs.find((b) => b.path === debtPath);
		assert.ok(debtFile, `${locale}: must emit dedicated debt brief ${debtPath}`);
		assert.ok(overviews[0].text.includes(debtPath), `${locale}: overview must link to ${debtPath}`);
		const resSentence = prepareReservesSectionModel(populated, docList.documents, locale).answerSentence.replaceAll(
			"\u00a0",
			" ",
		);
		assert.ok(overviews[0].text.includes(resSentence), `${locale}: overview keeps one sentence on equity`);
		assert.ok(
			debtFile.text.includes("67.050.000") || debtFile.text.includes("67,050,000"),
			`${locale}: debt brief holds schedule table`,
		);
		assert.ok(
			debtFile.text.includes("7.299.543") || debtFile.text.includes("7,299,543"),
			`${locale}: debt brief holds reserves table`,
		);
		for (const [source, licence] of [
			["budget", budget.release.licence],
			["population", population.source.licence],
			...financeStats.sources.map((source) => ["finance statistics", source.licence]),
		]) {
			assert.ok(
				debtFile.text.includes(resolveLicence(licence).name[locale]),
				`${locale}: debt brief names the licence of the ${source} figures`,
			);
		}
	}
});

test("Req 1–11 & Review 1–2 / Session H1/H2/S1/S2/S3 (built site & browser): populated schedules render /verlauf/, /fragen/, /methode/, /haushalt-schulden.txt cleanly at 360/375/1280px", async (t) => {
	const tmpBase = path.join(pkgRoot, ".astro");
	await mkdir(tmpBase, { recursive: true });
	const tmpRoot = await mkdtemp(path.join(tmpBase, "test-hh-debt-ui-"));
	const apiPop = path.join(tmpRoot, "api");
	const distPop = path.join(tmpRoot, "dist");
	const distEmpty = path.join(tmpRoot, "dist-empty");

	try {
		await cp(accountsApiRoot, apiPop, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture-accounts/instance.toml"), path.join(tmpRoot, "instance.toml"));
		await cp(path.join(pkgRoot, "tests/fixture-accounts/manifest.json"), path.join(tmpRoot, "manifest.json"));
		const populated = makePopulatedSchedules({ includeMissingPartYear: true, includeCustomEquityRow: true });
		// Add a second neighbouring break at 2024 on core_loans (beside source break at 2023) to test S1 & S2!
		const coreSer = populated.schedules
			.find((s) => s.key === "total_debt_nr17")
			.series.find((s) => s.row_key === "core_loans");
		coreSer.breaks = [
			{
				fiscal_year: 2024,
				kind: "scope_change",
				note: "Testbruch 2024 neben Quellenwechsel 2023.",
				note_en: "Test break 2024 next to source change 2023.",
			},
		];
		await writeFile(
			path.join(apiPop, "v1/budget/999990000000/schedules.json"),
			JSON.stringify(populated, null, 2),
			"utf8",
		);

		buildSiteToOutDir(apiPop, distPop, {
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: statsApiRoot,
		});
		// M3 & H1: also build empty schedules fixture to verify no empty #ruecklagen and unchanged /methode/ + /fragen/
		buildSiteToOutDir(accountsApiRoot, distEmpty, {
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: statsApiRoot,
		});

		const verlaufDe = await readFile(path.join(distPop, "verlauf/index.html"), "utf8");
		const verlaufEn = await readFile(path.join(distPop, "en/trend/index.html"), "utf8");
		const fragenDe = await readFile(path.join(distPop, "fragen/index.html"), "utf8");
		const methodeDe = await readFile(path.join(distPop, "methode/index.html"), "utf8");
		const methodeEmptyDe = await readFile(path.join(distEmpty, "methode/index.html"), "utf8");
		const statistikDe = await readFile(path.join(distPop, "statistik/index.html"), "utf8");
		const statistikEmptyDe = await readFile(path.join(distEmpty, "statistik/index.html"), "utf8");
		const statistikEn = await readFile(path.join(distPop, "en/statistics/index.html"), "utf8");
		const statistikEmptyEn = await readFile(path.join(distEmpty, "en/statistics/index.html"), "utf8");
		const verlaufEmptyDe = await readFile(path.join(distEmpty, "verlauf/index.html"), "utf8");
		const debtBriefDe = await readFile(path.join(distPop, "haushalt-schulden.txt"), "utf8");
		const debtBriefEn = await readFile(path.join(distPop, "en/budget-debt.txt"), "utf8");

		assert.ok(!verlaufEmptyDe.includes('id="ruecklagen"'), "empty schedules must not render #ruecklagen");
		assert.ok(!verlaufEmptyDe.includes("data-debt-maturity"), "empty schedules must not render maturity block");
		assert.ok(methodeEmptyDe.includes("Rücklagen und Bilanz"), "empty schedules keeps original /methode/ gap");
		assert.ok(
			!methodeDe.includes("Rücklagen und Bilanz"),
			"H1: populated schedules removes reserves from /methode/ gap",
		);
		assert.ok(debtBriefDe.includes("67.050.000"), "S3: /haushalt-schulden.txt is built and holds schedule debt");

		// H2: explanation sentence below #schulden heading mentions interruption between accounts and plan
		assert.match(
			verlaufDe,
			/zwischen Abschluss und Plan unterbrochen/i,
			"H2: DE #schulden must explain line is interrupted between annual accounts and plan",
		);
		assert.match(
			verlaufEn,
			/between annual accounts and plan/i,
			"H2: EN #schulden must explain line is interrupted between annual accounts and plan",
		);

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
		for (const artifact of [verlaufDe, verlaufEn, fragenDe, debtBriefDe, debtBriefEn]) {
			assert.ok(
				!artifact.includes("redemption_investment_loans") &&
					!artifact.includes("Sonderkredit ZZZ") &&
					!artifact.includes("777.123") &&
					!artifact.includes("777,123") &&
					!artifact.includes("777123"),
				"Req 7 / F7: cash_flow_memo redemption key, label, and amount must never appear",
			);
		}
		assert.ok(fragenDe.includes("67,1"), "DE /fragen/ Q2 includes planned 2029 figure");
		assert.ok(statistikDe.includes("Wegweiser"), "/statistik/ keeps Wegweiser series");
		const extractMain = (html) => {
			const m = html.match(/<main\b[\s\S]*?<\/main>/);
			assert.ok(m, "expected <main> element in HTML");
			return m[0];
		};
		assert.equal(
			extractMain(statistikDe),
			extractMain(statistikEmptyDe),
			"Req 8 / F7: /statistik/ <main> must be byte-identical with and without schedules",
		);
		assert.equal(
			extractMain(statistikEn),
			extractMain(statistikEmptyEn),
			"Req 8 / F7: /en/statistics/ <main> must be byte-identical with and without schedules",
		);

		// Browser checks at 360px, 375px and 1280px (if Chromium starts in sandbox)
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("No headless Chromium available in sandbox");
			return;
		}
		const server = await startDistServer(distPop);
		const browser = await launchCdpBrowser(chromeBin);
		try {
			for (const width of [360, 1280]) {
				for (const route of ["/verlauf/", "/en/trend/", "/fragen/", "/en/questions/"]) {
					await browser.setViewport(width, 800);
					await browser.goto(`${server.origin}${route}`);
					const overflow = await browser.eval(
						"document.documentElement.scrollWidth - document.documentElement.clientWidth",
					);
					assert.ok(
						overflow <= 1,
						`${route} at ${width}px must have zero sideways scroll outside tables (overflow=${overflow}px)`,
					);
				}
			}

			// S1: at 375px, neighbouring break numbers (2023 and 2024) must sit on two different heights (no touching)
			await browser.setViewport(375, 900);
			await browser.goto(`${server.origin}/verlauf/`);
			const s1Labels = await browser.eval(`(() => {
				return [...document.querySelectorAll('#schulden .history-svg-narrow .history-break-label')].map((el) => ({
					text: el.textContent?.trim(),
					x: Number(el.getAttribute('x')),
					y: Number(el.getAttribute('y')),
				}));
			})()`);
			assert.ok(s1Labels.length >= 2, `S1: expected >= 2 neighbouring break labels, got ${JSON.stringify(s1Labels)}`);
			assert.notEqual(
				s1Labels[0].y,
				s1Labels[1].y,
				`S1: neighbouring break labels at 375px must stagger onto two heights, got ${JSON.stringify(s1Labels)}`,
			);

			// L1, L2, L6, S2 live DOM checks on /verlauf/ at 1280px and 360px
			for (const width of [360, 1280]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${server.origin}/verlauf/`);
				await browser.eval(`document.querySelector('#schulden details[data-dev-table="debt"]').open = true`);
				const checks = await browser.eval(`(() => {
					const debtSrc = document.querySelector('[data-section-source="debt"]')?.innerText ?? "";
					const resSrc = document.querySelector('[data-section-source="reserves"]')?.innerText ?? "";
					const matText = document.querySelector('[data-debt-maturity]')?.innerText ?? "";
					const statusLinkHeights = [...document.querySelectorAll('#schulden .dev-table .source-col a')].map(
						(a) => Math.round(a.getBoundingClientRect().height * 10) / 10,
					);
					const debtWrap = document.querySelector('#schulden .dev-table-wrap');
					const tableOverflow = debtWrap ? debtWrap.scrollWidth - debtWrap.clientWidth : 0;
					const breakCell2023 = document.querySelector('#schulden tr[data-dev-debt-year="2023"] td:last-child')?.innerText?.trim() ?? "";
					return { debtSrc, resSrc, matText, statusLinkHeights, tableOverflow, breakCell2023 };
				})()`);
				// S2: break column holds only compact "Bruch 1", and at 1280px the table fits its card without horizontal scrolling
				assert.match(
					checks.breakCell2023,
					/^Bruch \d+$/,
					`S2: break cell must be compact 'Bruch N', got: ${checks.breakCell2023}`,
				);
				if (width === 1280) {
					assert.ok(
						checks.tableOverflow <= 1,
						`S2: #schulden table must fit its card at 1280px without scrolling (overflow=${checks.tableOverflow}px)`,
					);
				}
				// L2: no space before comma in rendered source lines
				assert.ok(
					!checks.debtSrc.includes(" ,"),
					`L2 (${width}px): debt source line must have no space before comma, got: ${checks.debtSrc}`,
				);
				assert.ok(
					!checks.resSrc.includes(" ,"),
					`L2 (${width}px): reserves source line must have no space before comma, got: ${checks.resSrc}`,
				);
				// L1: each maturity bucket amount appears only once in visible maturity block text
				for (const bucketAmt of ["1,3\u00a0Mio.\u00a0€", "4,7\u00a0Mio.\u00a0€", "12,0\u00a0Mio.\u00a0€"]) {
					const normalizedMat = checks.matText.replaceAll("\u00a0", " ");
					const normalizedAmt = bucketAmt.replaceAll("\u00a0", " ");
					const count = normalizedMat.split(normalizedAmt).length - 1;
					assert.equal(
						count,
						1,
						`L1 (${width}px): maturity amount "${normalizedAmt}" must appear once, got ${count} in: ${normalizedMat}`,
					);
				}
				// L6: status column links must meet 44 px target height
				assert.ok(checks.statusLinkHeights.length > 0, "expected status column links in #schulden table");
				for (const h of checks.statusLinkHeights) {
					assert.ok(h >= 44, `L6 (${width}px): status link height must be >= 44px, got ${h}px`);
				}
			}
		} finally {
			await browser.close();
			await server.close();
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});

test("Review 3 F1 (unit): enterprise footnotes name the exact years they concern and briefs omit footnotes for unshown years", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const topicsList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/topics.json"), "utf8"),
	);

	const sched = makePopulatedSchedules();
	const debtSched = sched.schedules.find((s) => s.key === "total_debt_nr17");
	const pubSer = debtSched.series.find((s) => s.row_key === "public_institutions_gt50");
	const munSer = debtSched.series.find((s) => s.row_key === "municipal_enterprises");

	// Pre-audited 2016-2018 cameral accounting footnote on BOTH enterprise series (as in real release)
	for (const yr of [2016, 2017, 2018]) {
		pubSer.points.unshift(
			makePoint({
				fiscal_year: yr,
				status: "unstated",
				basis: "unstated",
				amount_eur: 2_500_000,
				source_schedule: "total_debt_nr17",
				source_kind: "budget_plan",
				source_plan_year: 2024,
				page: 19,
				footnote: "1) Zahlen gem. kameralistischem Haushalt",
			}),
		);
		munSer.points.unshift(
			makePoint({
				fiscal_year: yr,
				status: "unstated",
				basis: "unstated",
				amount_eur: 900_000,
				source_schedule: "total_debt_nr17",
				source_kind: "budget_plan",
				source_plan_year: 2024,
				page: 19,
				footnote: "1) Zahlen gem. kameralistischem Haushalt",
			}),
		);
	}

	for (const locale of ["de", "en"]) {
		const sec = prepareScheduleDebtSection({
			schedules: sched,
			municipality: "Musterstadt",
			yearsAsc: [],
			locale,
		});
		assert.ok(sec);
		const cameralNotes = (sec.enterpriseFootnotes ?? []).filter((n) => n.includes("kameral"));
		assert.equal(cameralNotes.length, 2, `${locale}: expected one cameral footnote per enterprise column`);
		for (const note of cameralNotes) {
			assert.ok(
				note.includes("2016–2018"),
				`${locale}: cameral footnote must name its exact years 2016–2018, got: ${note}`,
			);
		}
		const dissolutionNotes = (sec.enterpriseFootnotes ?? []).filter((n) => n.includes("Kurbetrieb"));
		assert.ok(dissolutionNotes.length >= 1, `${locale}: expected dissolution footnote`);
		for (const note of dissolutionNotes) {
			assert.match(note, /202\d/, `${locale}: dissolution footnote must also name the years it concerns, got: ${note}`);
		}

		// Compact debt brief renders only audited/planned years (2024–2029), NOT 2016–2018:
		// it must NOT print the unshown 2016–2018 cameral footnote beneath a 2024–2029 table,
		// and every printed footnote must name its exact years.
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
			schedules: sched,
		});
		const debtPath = locale === "de" ? "/haushalt-schulden.txt" : "/en/budget-debt.txt";
		const debtText = briefs.find((b) => b.path === debtPath)?.text ?? "";
		assert.ok(
			!debtText.includes("kameralistischem Haushalt"),
			`${locale}: debt brief must not attach unshown 2016–2018 cameral footnote to a 2024–2029 table`,
		);
		assert.match(
			debtText,
			/202\d.*Kurbetrieb/,
			`${locale}: debt brief footnote must name its years alongside the dissolution remark`,
		);
	}
});

test("Review 3 F2 (unit): chart altSentence names the planned line whenever plan points are plotted, even if summary omits the plan half", () => {
	// Case A: last planned year (2029) lacks cash_loans (L5 drops summary.plannedShort, but 2026–2028 are plotted dashed)
	const missing2029 = makePopulatedSchedules();
	const cashSerA = missing2029.schedules
		.find((s) => s.key === "total_debt_nr17")
		.series.find((s) => s.row_key === "cash_loans");
	cashSerA.points = cashSerA.points.filter((p) => p.fiscal_year !== 2029);

	for (const locale of ["de", "en"]) {
		const sec = prepareScheduleDebtSection({
			schedules: missing2029,
			municipality: "Musterstadt",
			yearsAsc: [],
			locale,
		});
		assert.ok(sec);
		const plannedSer = sec.chart.panels[0].series.find((s) => s.seriesKind === "plan");
		const plottedYears = (plannedSer?.points ?? []).filter((p) => p.value !== null).map((p) => p.year);
		assert.deepEqual(plottedYears, [2026, 2027, 2028]);
		assert.match(
			sec.chart.altSentence,
			locale === "de" ? /gestrichelt|Plan/ : /dashed|Planned/,
			`${locale}: altSentence must name the drawn planned line even when summary omits plan half`,
		);
		assert.ok(sec.chart.altSentence.includes("2028"), `${locale}: altSentence must name last drawn planned year 2028`);
		assert.ok(
			sec.chart.altSentence.includes(locale === "de" ? "53,3" : "53.3"),
			`${locale}: altSentence must name 2028 plotted sum (53.3M), got: ${sec.chart.altSentence}`,
		);
	}

	// Case B: documented break sits inside planned years (M2 drops summary.plannedShort, but 2026–2029 are plotted dashed)
	const breakInPlan = makePopulatedSchedules();
	const coreSerB = breakInPlan.schedules
		.find((s) => s.key === "total_debt_nr17")
		.series.find((s) => s.row_key === "core_loans");
	coreSerB.breaks = [
		{
			fiscal_year: 2027,
			kind: "scope_change",
			note: "Änderung ab 2027.",
			note_en: "Scope change from 2027.",
		},
	];
	for (const locale of ["de", "en"]) {
		const sec = prepareScheduleDebtSection({
			schedules: breakInPlan,
			municipality: "Musterstadt",
			yearsAsc: [],
			locale,
		});
		assert.ok(sec);
		assert.match(
			sec.chart.altSentence,
			locale === "de" ? /gestrichelt|Plan/ : /dashed|Planned/,
			`${locale}: altSentence must still name planned line when a break sits in planned years`,
		);
		assert.ok(sec.chart.altSentence.includes("2029"), `${locale}: altSentence must name last drawn planned year 2029`);
	}
});

test("Review 3 F3 (unit): prepareThirdPartyCashNote returns null when balance is zero or negative", () => {
	for (const amount of [0, -25_000]) {
		const sched = makePopulatedSchedules();
		const ser = sched.schedules
			.find((s) => s.key === "third_party_funds_memo")
			.series.find((s) => s.row_key === "third_party_closing");
		for (const pt of ser.points) pt.amount_eur = amount;
		for (const locale of ["de", "en"]) {
			assert.equal(
				prepareThirdPartyCashNote(sched, locale),
				null,
				`${locale}: third_party_closing=${amount} must not claim part of the money belongs to others`,
			);
		}
	}
});

test("Review 3 F4 (unit): chart title and altSentence start at the first plotted core-budget year, not a pre-audited enterprise year", () => {
	const sched = makePopulatedSchedules();
	const debtSched = sched.schedules.find((s) => s.key === "total_debt_nr17");
	const pubSer = debtSched.series.find((s) => s.row_key === "public_institutions_gt50");
	pubSer.points.unshift(
		makePoint({
			fiscal_year: 2016,
			status: "unstated",
			basis: "unstated",
			amount_eur: 2_500_000,
			source_schedule: "total_debt_nr17",
			source_kind: "budget_plan",
			source_plan_year: 2024,
			page: 19,
		}),
	);

	// No official finance statistics => first plotted core-budget year is 2023 (NOT 2016)
	for (const locale of ["de", "en"]) {
		const sec = prepareScheduleDebtSection({
			schedules: sched,
			municipality: "Musterstadt",
			yearsAsc: [],
			locale,
		});
		assert.ok(sec);
		const firstPlotted = Math.min(
			...sec.chart.panels[0].series.flatMap((s) => s.points.filter((p) => p.value !== null).map((p) => p.year)),
		);
		assert.equal(firstPlotted, 2023);
		assert.ok(
			sec.chart.captionTitle.includes("2023") && !sec.chart.captionTitle.includes("2016"),
			`${locale}: chart title must start at first plotted year 2023, got: ${sec.chart.captionTitle}`,
		);
		assert.ok(
			sec.chart.altSentence.includes("2023") && !sec.chart.altSentence.includes("2016"),
			`${locale}: chart altSentence must start at first plotted year 2023, got: ${sec.chart.altSentence}`,
		);
		// Meanwhile, the foldable table still keeps the 2016 pre-audited enterprise row (M1)
		assert.ok(
			sec.tableRows.some((r) => r.year === 2016),
			`${locale}: table must still retain pre-audited enterprise row 2016`,
		);
	}
});

test("Review 3 F5 (unit): without schedules, haushalt-schulden.txt / en/budget-debt.txt and overview links do not promise reserves or accounts/plan debt", async () => {
	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const docList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	);
	const population = JSON.parse(await readFile(path.join(popApiRoot, "v1/population/999990000000.json"), "utf8"));
	const financeStats = JSON.parse(
		await readFile(path.join(statsApiRoot, "v1/finance-stats/999990000000.json"), "utf8"),
	);
	const topicsList = JSON.parse(
		await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/topics.json"), "utf8"),
	);

	for (const locale of ["de", "en"]) {
		const briefsEmpty = renderCompactBriefs({
			locale,
			site: new URL("https://haushalt.example.invalid"),
			budget,
			documents: docList.documents,
			snapshots: new Map(),
			accountsByYear: new Map(),
			population,
			financeStats,
			topics: topicsList.topics,
			schedules: null,
		});
		const overviewEmpty = briefsEmpty.find((b) => b.topic === "overview");
		const debtEmpty = briefsEmpty.find((b) => b.topic === "debt");
		assert.ok(overviewEmpty && debtEmpty);
		assert.doesNotMatch(
			debtEmpty.title,
			/Rücklagen|reserves/i,
			`${locale}: debt file title without reserves must not name reserves: ${debtEmpty.title}`,
		);
		assert.doesNotMatch(
			debtEmpty.text,
			/Eigenkapital|Rücklagen|Abschluss\/Plan|equity|reserves|accounts\/plan/i,
			`${locale}: debt file without schedules must not promise reserves/equity or accounts/plan debt`,
		);
		assert.doesNotMatch(
			overviewEmpty.text,
			/Eigenkapital|Rücklagen|equity|reserves/i,
			`${locale}: overview without reserves must not promise reserves/equity`,
		);

		// With populated schedules, reserves & accounts/plan debt ARE named honestly
		const briefsPop = renderCompactBriefs({
			locale,
			site: new URL("https://haushalt.example.invalid"),
			budget,
			documents: docList.documents,
			snapshots: new Map(),
			accountsByYear: new Map(),
			population,
			financeStats,
			topics: topicsList.topics,
			schedules: makePopulatedSchedules(),
		});
		const debtPop = briefsPop.find((b) => b.topic === "debt");
		assert.ok(debtPop);
		assert.match(
			debtPop.title,
			locale === "de" ? /Rücklagen/ : /reserves/i,
			`${locale}: debt file title with reserves names reserves`,
		);
	}
});

test("Review 3 F6 (unit): carried_forward_deficit column label names both deficit and surplus in DE and EN", () => {
	const deLabel = resolveScheduleRowLabel("carried_forward_deficit", "vorgetragener Jahresfehlbetrag", "de").label;
	const enLabel = resolveScheduleRowLabel("carried_forward_deficit", "vorgetragener Jahresfehlbetrag", "en").label;
	assert.match(deLabel, /Fehlbetrag/i, `DE label must mention deficit: ${deLabel}`);
	assert.match(
		deLabel,
		/Überschuss/i,
		`DE label must also mention surplus so minus is not a double negative: ${deLabel}`,
	);
	assert.match(enLabel, /deficit/i, `EN label must mention deficit: ${enLabel}`);
	assert.match(enLabel, /surplus/i, `EN label must also mention surplus so minus is not a double negative: ${enLabel}`);
});

test("Review 3 F7 (unit): StepSeriesChart and CashHistoryChart stagger colliding break labels onto two heights and keep wide ones on one", async () => {
	const tmpBase = path.join(pkgRoot, ".astro");
	await mkdir(tmpBase, { recursive: true });
	const tmpDir = await mkdtemp(path.join(tmpBase, "test-s1-charts-"));
	const libUrl = pathToFileURL(path.join(pkgRoot, "src/lib")).href;

	const renderSvelteChart = async (fileName, props) => {
		const src = await readFile(path.join(pkgRoot, "src/components", fileName), "utf8");
		const { js } = svelteCompile(src, { generate: "server", filename: fileName });
		const patched = js.code.replaceAll('"../lib/', `"${libUrl}/`).replaceAll("'../lib/", `'${libUrl}/`);
		const outPath = path.join(tmpDir, `${fileName}-${Math.random().toString(36).slice(2)}.mjs`);
		await writeFile(outPath, patched, "utf8");
		const mod = await import(pathToFileURL(outPath).href);
		return svelteRender(mod.default, { props }).body;
	};

	try {
		const years = Array.from({ length: 21 }, (_, i) => 2006 + i);

		// 1. CashHistoryChart.svelte: neighbouring breaks at 2020 & 2021
		const cashHtml = await renderSvelteChart("CashHistoryChart.svelte", {
			idPrefix: "cash-s1-test",
			model: {
				years,
				yMin: 0,
				yMax: 1000,
				yTicks: [
					{ value: 0, label: "0 €" },
					{ value: 1000, label: "1.000 €" },
				],
				series: [
					{
						id: "cash",
						label: "Kasse",
						seriesKind: "accounts",
						lineStyle: "solid",
						points: [{ year: 2015, value: 500, display: "500 €", exact: "500 €", markAlt: "500 €" }],
					},
				],
				breakYears: [2020, 2021],
				breaks: [
					{ number: 1, fromYear: 2019, toYear: 2020, text: "Bruch 1" },
					{ number: 2, fromYear: 2020, toYear: 2021, text: "Bruch 2" },
				],
				hasPlanSeries: false,
				hasAccountsSeries: true,
				captionTitle: "Kasse",
				description: "Test",
				altSentence: "Test",
			},
			fixedWidth: 720,
			fixedPadLeft: 64,
			fixedPadRight: 20,
			accountsLegendLabel: "Abschluss",
			planLegendLabel: "Plan",
			breakLegendLabel: "Bruch",
		});
		const cashLabels = [
			...cashHtml.matchAll(/<text class="break-num[^"]*" x="([^"]+)" y="([^"]+)"[^>]*>([^<]+)<\/text>/g),
		].map((m) => ({ x: Number(m[1]), y: Number(m[2]), text: m[3].trim() }));
		assert.equal(
			cashLabels.length,
			4,
			`expected 2 wide + 2 narrow CashHistoryChart break labels, got ${cashLabels.length}`,
		);
		// Wide SVG (indices 0, 1): far enough apart to share one height
		assert.equal(cashLabels[0].y, cashLabels[1].y, "wide CashHistoryChart non-colliding breaks stay on one row");
		// Narrow SVG (indices 2, 3): close together, must stagger onto two heights
		assert.notEqual(
			cashLabels[2].y,
			cashLabels[3].y,
			`narrow CashHistoryChart neighbouring breaks must stagger onto two heights, got ${JSON.stringify(cashLabels.slice(2))}`,
		);

		// 2. StepSeriesChart.svelte: neighbouring breaks at 2020 & 2021
		const stepHtml = await renderSvelteChart("StepSeriesChart.svelte", {
			idPrefix: "step-s1-test",
			captionTitle: "Hebesätze",
			description: "Test",
			altSentence: "Test",
			years: years.slice(0, 19),
			yTicks: [
				{ value: 0, label: "0 %" },
				{ value: 400, label: "400 %" },
			],
			unitLabel: "%",
			fixedWidth: 720,
			fixedPadLeft: 64,
			fixedPadRight: 20,
			breakLegendLabel: "Bruch",
			series: [
				{
					id: "grundsteuer",
					label: "Grundsteuer B",
					colorSlot: "neutral",
					colorShade: "mid",
					points: [{ year: 2020, value: 380, display: "380 %", exact: "380 %", markAlt: "380 %" }],
				},
			],
			breaks: [
				{ year: 2020, label: "Bruch", kind: "definition" },
				{ year: 2021, label: "Bruch", kind: "definition" },
			],
			breakNotes: [
				{ year: 2020, kind: "definition", label: "Bruch", text: "Erster Bruch 2020." },
				{ year: 2021, kind: "definition", label: "Bruch", text: "Zweiter Bruch 2021." },
			],
		});
		const stepLabels = [
			...stepHtml.matchAll(
				/<text[^>]*class="step-break-label[^"]*"[^>]*x="([^"]+)"[^>]*y="([^"]+)"[^>]*>([^<]+)<\/text>/g,
			),
		].map((m) => ({ x: Number(m[1]), y: Number(m[2]), text: m[3].trim() }));
		assert.equal(
			stepLabels.length,
			4,
			`expected 2 wide + 2 narrow StepSeriesChart break labels, got ${stepLabels.length}`,
		);
		assert.equal(stepLabels[0].y, stepLabels[1].y, "wide StepSeriesChart non-colliding breaks stay on one row");
		assert.notEqual(
			stepLabels[2].y,
			stepLabels[3].y,
			`narrow StepSeriesChart neighbouring breaks must stagger onto two heights, got ${JSON.stringify(stepLabels.slice(2))}`,
		);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
