// Unit tests for hh-ui-notices: provisional figure labels, grouped foldable
// corrections, method headings, glossary terms, and assistant brief splitting.
// (Ring print layout and punctuation spacing are verified live on built pages
// in Chromium CDP inside tests/ui-notices.test.mjs.)

import assert from "node:assert/strict";
import { test } from "node:test";
import { copy } from "../src/copy/index.ts";
import { buildAskAiPrompt, buildExampleQuestionPrompt } from "../src/lib/ask-ai.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS, renderCompactBriefs } from "../src/lib/compact-brief.ts";
import * as corrMod from "../src/lib/corrections.ts";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { sumSentence } from "../src/lib/sum-sentence.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";
import { buildTotalsStripItems } from "../src/lib/view-helpers.ts";

test("hh-ui-notices Req 5 (vorläufig): glossary term, TotalsStrip, ring answer, and chart textures name provisional results in both languages", () => {
	for (const locale of ["de", "en"]) {
		const term = copy[locale].pages.glossary.terms.find((entry) => entry.id === "vorlaeufiges-ergebnis");
		assert.ok(term, `${locale}: glossary must define vorlaeufiges-ergebnis`);
		assert.ok(term.short.length > 20, `${locale}: vorlaeufiges-ergebnis must have a one-sentence explanation`);

		const tracker = createSectionTermTracker(locale, `prov-${locale}`);
		const strip = buildTotalsStripItems({
			income: 10_000_000,
			expenses: 11_000_000,
			result: -1_000_000,
			fiscalYear: 2024,
			isActual: true,
			isProvisional: true,
			locale,
			termTracker: tracker,
		});
		const expectedWord = locale === "de" ? "vorläufiges Ergebnis" : "provisional result";
		const forbiddenWord = locale === "de" ? /\btatsächlich\b/i : /\bactual\b/i;
		for (const item of strip.items) {
			assert.ok(
				item.label.includes(`2024, ${expectedWord}`),
				`${locale} TotalsStrip ${item.kind}: expected "2024, ${expectedWord}", got "${item.label}"`,
			);
			assert.doesNotMatch(
				item.label,
				forbiddenWord,
				`${locale} TotalsStrip ${item.kind}: must not say actual/tatsächlich`,
			);
		}
		const hasProvPopover = strip.items.some((item) =>
			item.labelSegments?.some((seg) => seg.kind === "term" && seg.term.termId === "vorlaeufiges-ergebnis"),
		);
		assert.ok(hasProvPopover, `${locale}: provisional word in TotalsStrip must open its one-sentence glossary popover`);

		const answer = buildRingAnswerSentence({
			locale,
			fiscalYear: 2024,
			isActual: true,
			isProvisional: true,
			measure: "expenses",
			total: 11_000_000,
			parts: [
				{ label: "Schule und Kultur", amount: 6_000_000, share: 6 / 11, shareLabel: "55\u00a0%", reported: true },
				{ label: "Verwaltung", amount: 5_000_000, share: 5 / 11, shareLabel: "45\u00a0%", reported: true },
			],
		});
		assert.ok(answer.text.includes(expectedWord), `${locale} ring answer must say "${expectedWord}": ${answer.text}`);
		assert.doesNotMatch(
			answer.text,
			forbiddenWord,
			`${locale} ring answer must not say actual/tatsächlich: ${answer.text}`,
		);

		const annTracker = createSectionTermTracker(locale, `ann-${locale}`);
		const segs = annotateTextWithTerms(`2024, ${expectedWord}`, annTracker);
		assert.ok(
			segs.some((s) => s.kind === "term" && s.term.termId === "vorlaeufiges-ergebnis"),
			`${locale}: annotateTextWithTerms must link "${expectedWord}" to vorlaeufiges-ergebnis`,
		);
		assert.ok(copy[locale].chartTextures.provisional, `${locale}: chartTextures.provisional must be defined`);
		assert.ok(copy[locale].chartTextures.actualMixed, `${locale}: chartTextures.actualMixed must be defined`);
	}
});

test("hh-ui-notices Reqs 1–3 (corrections): single-cause group collapses to one foldable line below unless headline changes", async () => {
	const corrMod = await import("../src/lib/corrections.ts");
	assert.equal(
		typeof corrMod.buildFoldableCorrectionDisclosure,
		"function",
		"corrections.ts must export buildFoldableCorrectionDisclosure",
	);
	const doc = {
		sha256: "a".repeat(64),
		kind: "budget_plan",
		plan_year: 2024,
		official_url: "https://example.org/plan-2024.pdf",
		held_back: 0,
	};
	const mkAmend = (row, label, printed, corrected) => ({
		kind: "amend",
		group_id: "g-50k",
		unit: { slug: "gesamthaushalt", name: "Gesamthaushalt", level: "gesamt", key: null, is_whole_budget: true },
		statement: "result",
		part: 1,
		page: 85,
		row,
		item: null,
		label,
		column: 3,
		column_kind: "year",
		fiscal_year: 2024,
		printed_eur: printed,
		corrected_eur: corrected,
		total: row === 10 || row === 18,
		note: "Im Druck 50.000 EUR zu hoch.",
		note_en: "Printed 50,000 EUR too high.",
	});
	const corrections = [
		mkAmend(5, "privatrechtliche Leistungsentgelte", 2_079_100, 2_029_100),
		mkAmend(10, "ordentliche Erträge", 27_211_900, 27_161_900),
		mkAmend(13, "Aufwendungen für Sach- und Dienstleistungen", 6_550_000, 6_500_000),
		mkAmend(18, "ordentliche Aufwendungen", 30_201_800, 30_151_800),
	];
	const caveats = {
		documents: [
			{
				sha256: doc.sha256,
				plan_year: 2024,
				kind: "budget_plan",
				supplement: null,
				correction_count: 4,
				corrections,
				groups: [
					{
						id: "g-50k",
						title_de: "Gesamtergebnisplan: 50.000 € zu hoch",
						title_en: "Overall result plan: €50,000 too high",
						reason_de:
							"Der Plan druckt Einnahmen und Ausgaben je 50.000 € zu hoch. Das zeigen seine eigenen Teilpläne.",
						reason_en: "The plan prints income and expenses €50,000 too high each, as its own unit plans show.",
						explicit: true,
						changes_any_total: true,
						unused_rows_only: false,
						corrections,
					},
				],
				unused_row_corrections: [],
			},
		],
	};
	const measuresNoShortChange = [
		{
			measure: "income",
			printed_eur: 27_211_900,
			shown_eur: 27_161_900,
			diff_eur: -50_000,
			changes_short_form: false,
			group_ids: ["g-50k"],
		},
		{
			measure: "expenses",
			printed_eur: 30_201_800,
			shown_eur: 30_151_800,
			diff_eur: -50_000,
			changes_short_form: false,
			group_ids: ["g-50k"],
		},
	];

	for (const locale of ["de", "en"]) {
		const below = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections }],
			caveats,
			measures: measuresNoShortChange,
			anyShortFormChanged: false,
			locale,
		});
		assert.ok(below, `${locale}: disclosure must be built`);
		assert.equal(below.placement, "below", `${locale}: must be placed below when headline short form is unchanged`);
		assert.equal(below.groups.length, 1, `${locale}: 4 rows with one group_id must collapse to 1 group`);
		assert.equal(below.groups[0].rows.length, 4, `${locale}: opened table must list all 4 rows`);
		assert.ok(
			below.summary.toLowerCase().includes(locale === "de" ? "berichtigt" : "corrected"),
			`${locale}: summary must always contain berichtigt/corrected: ${below.summary}`,
		);
		assert.ok(
			below.summary.includes(locale === "de" ? "50.000" : "50,000"),
			`${locale}: summary should show the 50,000 € amount: ${below.summary}`,
		);
		assert.ok(below.groups[0].rows[0].pageHref.endsWith("#page=85"), `${locale}: PDF page link must point to #page=85`);
		assert.ok(below.dataLinks.length === 1, `${locale}: must link to /daten/`);

		const above = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections }],
			caveats,
			measures: [{ ...measuresNoShortChange[1], changes_short_form: true }],
			anyShortFormChanged: true,
			locale,
		});
		assert.equal(above.placement, "above", `${locale}: must be placed above when headline short form changes`);
	}
});

test("Req 9 & 14 (unit): method copy defines linkable section ids and sumSentence omits Stage 3 share-rounding text", () => {
	const requiredMethodIds = [
		"internal-charges",
		"investments-loans",
		"explain",
		"units-across-years",
		"rounding",
		"truncated-labels",
	];
	for (const locale of ["de", "en"]) {
		const sectionIds = new Set(copy[locale].pages.method.sections.map((s) => s.id));
		for (const id of requiredMethodIds) {
			assert.ok(sectionIds.has(id), `${locale}: Method page must define dedicated section "${id}"`);
		}
		assert.equal(copy[locale].pages.method.perCapitaSection.id, "per-capita");

		// Req 9: "Anteile sind gerundet" / "shares are rounded" must not appear in sumSentence outputs.
		const exactDetail = sumSentence([100, 200], 300, locale);
		assert.doesNotMatch(
			exactDetail,
			/Anteile sind gerundet|shares are rounded/i,
			`${locale}: sumSentence must omit Stage 3 share-rounding text: ${exactDetail}`,
		);
		const roundedDetail = sumSentence([100, 200], 300, locale, {
			roundedParts: { totalIsExactPrinted: false },
		});
		assert.doesNotMatch(
			roundedDetail,
			/Anteile sind gerundet|shares are rounded/i,
			`${locale}: rounded sumSentence must omit Stage 3 share-rounding text: ${roundedDetail}`,
		);
	}
});

test("Req 11 (unit): source copy defines specialist fold labels for both languages", () => {
	assert.equal(copy.de.source.specialistsSummary, "Für Fachleute");
	assert.equal(copy.en.source.specialistsSummary, "For specialists");
});

test("Req 12 & 13: Nachtrag maps to glossary term, Saldo becomes Differenz, and TotalsStrip/cards omit bracketed official names", () => {
	// Req 12a: "Nachtrag" / "supplement" maps to nachtragshaushalt on first appearance.
	const deTracker = createSectionTermTracker("de", "req12-de");
	const deSegs = annotateTextWithTerms("inkl. 1. Nachtrag", deTracker);
	const deTerm = deSegs.find((s) => s.kind === "term" && s.term.termId === "nachtragshaushalt");
	assert.ok(deTerm, `DE "inkl. 1. Nachtrag" must trigger nachtragshaushalt popover: ${JSON.stringify(deSegs)}`);

	const enTracker = createSectionTermTracker("en", "req12-en");
	const enSegs = annotateTextWithTerms("incl. 1st supplement", enTracker);
	const enTerm = enSegs.find((s) => s.kind === "term" && s.term.termId === "nachtragshaushalt");
	assert.ok(enTerm, `EN "incl. 1st supplement" must trigger nachtragshaushalt popover: ${JSON.stringify(enSegs)}`);

	// Req 12b: no visible "Saldo" in DE user-facing copy strings.
	assert.doesNotMatch(copy.de.investments.labelInvestingBalance, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.investments.lowerLevelSummary, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.investments.trendColInvestingBalance, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.explain.coverage.internalLabel, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureOperating, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureInvesting, /\bSaldo\b/);
	assert.doesNotMatch(copy.de.supplements.page.measureBalance, /saldo/i);

	// Req 13: main-path strip & card labels do not put official accounting names in brackets beside everyday names.
	assert.doesNotMatch(copy.de.totalsStrip.incomeLabel, /ordentliche Erträge/i);
	assert.doesNotMatch(copy.de.totalsStrip.expensesLabel, /ordentliche Aufwendungen/i);
	assert.doesNotMatch(copy.de.overview.planCardIncomeLabel, /ordentliche Erträge/i);
	assert.doesNotMatch(copy.de.overview.planCardExpensesLabel, /ordentliche Aufwendungen/i);
	assert.doesNotMatch(copy.en.totalsStrip.incomeLabel, /ordinary income/i);
	assert.doesNotMatch(copy.en.totalsStrip.expensesLabel, /ordinary expenses/i);
	assert.doesNotMatch(copy.en.overview.planCardIncomeLabel, /ordinary income/i);
	assert.doesNotMatch(copy.en.overview.planCardExpensesLabel, /ordinary expenses/i);
});

test("Req 16: overview splits cleanly into numbered parts + base index when growing past limit, keeps headroom, and keeps Q5/Q10 prompts within 1–2 files", () => {
	const ars = "999990000016";
	const area = { ars, name: "Musterstadt" };
	const release = { label: "2026-12-24.1", released_at: "2026-12-24T10:00:00Z", licence: "CC-BY-4.0" };
	const site = new URL("https://haushalt.example.invalid/");
	const years = [];
	const plans = [];
	const documents = [];
	const snapshots = new Map();
	const allYears = [2019, 2020, 2021, 2022, 2023, 2024, 2025, 2026, 2027, 2028, 2029, 2030, 2031];
	for (const fy of allYears) {
		const isPlanning = fy >= 2029;
		const isPlan = fy >= 2026 && fy <= 2028;
		const exp = 20_000_000 + (fy - 2019) * 800_000;
		const inc = exp - 400_000;
		const tot = {
			fiscal_year: fy,
			role: isPlanning ? "planning" : isPlan ? "plan" : "actual",
			income: inc,
			expenses: exp,
			result: inc - exp,
		};
		if (fy >= 2020 && fy <= 2028) {
			const doc = {
				plan_year: fy,
				kind: "budget_plan",
				supplement: null,
				title: `Haushaltsplan ${fy}`,
				official_url: `https://example.invalid/plan-${fy}.pdf`,
				sha256: `${fy}`.padEnd(64, "a"),
				pages: 320,
				fetched_at: `${fy}-01-10T08:00:00Z`,
				tables: 20,
				held_back: 0,
				held_back_tables: [],
			};
			documents.push(doc);
			const hasSupp = fy >= 2026;
			const supplements = hasSupp
				? [
						{
							number: 1,
							title: `1. Nachtragshaushalt ${fy}`,
							official_url: `https://example.invalid/n1-${fy}.pdf`,
							sha256: `${fy}`.padEnd(64, "b"),
							pages: 120,
							source_date: `${fy}-09-01`,
						},
					]
				: undefined;
			if (hasSupp) {
				documents.push({ ...doc, supplement: 1, title: `1. Nachtragshaushalt ${fy}`, sha256: `${fy}`.padEnd(64, "b") });
			}
			const nodes = [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [tot] },
				{
					id: "area-1",
					parent: "root",
					kind: "area",
					label: "Innere Verwaltung",
					code: "1",
					unit: null,
					figures: [tot],
				},
				{
					id: "group-1-1",
					parent: "area-1",
					kind: "group",
					label: "Verwaltung",
					code: "1.1",
					unit: null,
					figures: [tot],
				},
				{
					id: "unit-11101",
					parent: "group-1-1",
					kind: "unit",
					label: "Rathaus",
					code: "1.1.1",
					unit: { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", code: "1.1.1", name: "Rathaus" },
					figures: [tot],
				},
			];
			snapshots.set(fy, {
				planYear: fy,
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: fy }],
				heldBack: 0,
				document: doc,
				taskIndex: indexLensTree({ release, area, plan_year: fy, lens: "task", nodes }),
			});
			plans.push({ plan_year: fy, document: doc, supplements, units: 1, totals: [tot] });
		}
		years.push({
			fiscal_year: fy,
			status: isPlanning ? "planning" : isPlan ? "plan" : "actual",
			best: { plan_year: isPlanning ? 2028 : fy, role: tot.role, ...(isPlan ? { supplement: 1 } : {}), totals: tot },
			planned: !isPlanning ? { plan_year: fy, role: "plan", totals: tot } : null,
			accounts: null,
		});
	}
	const population = {
		release: { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "DL-DE-BY-2.0" },
		area,
		source: {
			publisher: "Statistisches Amt",
			title: "Bevölkerung",
			licence: "DL-DE-BY-2.0",
			official_url: "https://example.invalid/pop",
		},
		figures: Array.from({ length: 18 }, (_, i) => ({
			reference_date: `${2011 + i}-12-31`,
			residents: 10_500 + i * 25,
			census_basis: null,
		})),
	};
	const financeStats = {
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area,
		sources: [
			{
				key: "stat",
				publisher: "Statistisches Amt",
				title: "Schulden Kernhaushalte",
				licence: "DL-DE-BY-2.0",
				official_url: "https://example.invalid/debt",
			},
			{
				key: "wk",
				publisher: "Bertelsmann Stiftung",
				title: "Wegweiser Kommune",
				licence: "CC-BY-4.0",
				official_url: "https://example.invalid/wk",
			},
		],
		indicators: [
			{
				code: "wegweiser_debt_core_per_resident",
				label_de: "Schulden Kernhaushalt je Einwohner",
				label_en: "Core budget debt per resident",
				unit: "EUR_per_resident",
				source_key: "wk",
				values: Array.from({ length: 22 }, (_, i) => ({ fiscal_year: 2006 + i, value: 400 + i * 75 })),
			},
			{
				code: "debt_core_total",
				label_de: "Schulden Kernhaushalt gesamt",
				label_en: "Total core budget debt",
				unit: "EUR",
				source_key: "stat",
				values: Array.from({ length: 10 }, (_, i) => ({ fiscal_year: 2018 + i, value: 12_000_000 + i * 700_000 })),
			},
		],
		history: {
			year_span: { first_year: 2006, last_year: 2027, years: Array.from({ length: 22 }, (_, i) => 2006 + i) },
			key_indicators: [],
			debt: {
				total_code: "debt_core_total",
				per_resident_code: "wegweiser_debt_core_per_resident",
				per_resident_other_source_code: "wegweiser_debt_core_per_resident",
				non_public_only_years: [],
				yoy_blocked_years: [],
			},
		},
	};

	const baseInput = {
		site,
		budget: { release, area, plans, years },
		documents,
		snapshots,
		accountsByYear: new Map(),
		detailsByPlanYear: new Map(),
		supplements: null,
		population,
		financeStats,
		topics: [],
	};

	for (const locale of ["de", "en"]) {
		// 1. With tight maxChars (3,500), overview must split cleanly into numbered parts + short base index instead of throwing.
		const splitFiles = renderCompactBriefs({ ...baseInput, locale, maxChars: 3_500 });
		const ovData = splitFiles.filter((f) => f.topic === "overview" && !f.isIndex);
		const ovIndex = splitFiles.find((f) => f.topic === "overview" && f.isIndex);
		assert.ok(ovData.length >= 2, `${locale}: expected overview to split into >= 2 data parts, got ${ovData.length}`);
		assert.ok(ovIndex, `${locale}: split overview must keep a stable base index file (isIndex: true)`);
		for (const f of splitFiles) {
			assert.ok(f.chars <= 3_500, `${locale} ${f.path}: exceeded 3,500 chars (${f.chars})`);
			assert.ok(f.headChars <= MAX_BRIEF_HEAD_CHARS, `${locale} ${f.path}: head exceeded ${MAX_BRIEF_HEAD_CHARS}`);
		}
		for (const chunk of ovData) {
			assert.ok(
				ovIndex.text.includes(`${site.origin}${chunk.path}`),
				`${locale}: overview index must link ${chunk.path}`,
			);
		}

		// Zero figures lost compared with unsplit overview.
		const whole = renderCompactBriefs({ ...baseInput, locale, maxChars: 500_000 }).find((f) => f.topic === "overview");
		const figsWhole = new Set(whole.text.match(/(?:[+−-])?(?:€\s?\d[\d.,]*|\d[\d.,]*\s?€)/g) ?? []);
		const combinedSplit = ovData.map((f) => f.text).join("\n");
		for (const fig of figsWhole) {
			assert.ok(combinedSplit.includes(fig), `${locale}: overview figure "${fig}" lost during split`);
		}

		// Main prompt stays <= 1,500 chars and Q10 (["overview", "supplements"]) keeps BOTH overview-1 AND supplements!
		const mainPrompt = buildAskAiPrompt(locale, "Musterstadt", site, splitFiles);
		assert.ok(mainPrompt.length <= 1_500, `${locale}: main prompt with split overview exceeded 1,500 chars`);
		const q10 = copy[locale].askAi.questionGroups.flatMap((g) => g.questions).at(-1);
		const q10Prompt = buildExampleQuestionPrompt(
			locale,
			"Musterstadt",
			site,
			splitFiles,
			q10.files,
			q10.text,
			q10.areaCodes,
			q10.contentTags,
		);
		const q10Urls = [...q10Prompt.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
		assert.equal(
			q10Urls.length,
			2,
			`${locale}: Q10 must pick 2 files even when overview splits: ${q10Urls.join(", ")}`,
		);
		assert.ok(
			q10Urls.some((u) => u.includes(locale === "de" ? "nachtrag" : "supplements")),
			`${locale}: Q10 must still include the supplements brief when overview splits: ${q10Urls.join(", ")}`,
		);

		// 2. Under standard 9,000-char cap, all files fit cleanly with room to spare.
		const stdFiles = renderCompactBriefs({ ...baseInput, locale });
		for (const f of stdFiles) {
			assert.ok(f.chars <= MAX_BRIEF_FILE_CHARS, `${locale} ${f.path}: exceeded ${MAX_BRIEF_FILE_CHARS} (${f.chars})`);
		}
	}
});

test("Review 1 M1, M2, L3, L4 (unit): impact suffix scoping, uncorrected discrepancy summary, expenses-only home filter, and API diff_eur", () => {
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "b".repeat(64),
		pages: 100,
		fetched_at: "2026-01-10T00:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const amendCorr = {
		kind: "amend",
		group_id: "grp-amend",
		unit: { slug: "u1", level: "Produktbudget", key: "11101", name: "Verwaltung" },
		statement: "result",
		part: 1,
		page: 40,
		printed_unit: null,
		row: 11,
		item: null,
		label: "Personalaufwendungen",
		column: 3,
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: 100000,
		corrected_eur: 150000,
		note: "Zeile 11 wurde im Original um 50.000 EUR zu niedrig gedruckt.",
		note_en: "Row 11 was printed EUR 50,000 too low in the original.",
	};
	const refileCorr = {
		kind: "refile",
		group_id: "grp-refile",
		unit: { slug: "u2", level: "Produktbudget", key: "11201", name: "Bürgerbüro" },
		statement: "result",
		part: 1,
		page: 42,
		printed_unit: { level: "Produktbudget", key: "11101", name: "Verwaltung" },
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Tabelle stand unter falscher Überschrift.",
		note_en: "Table stood under the wrong heading.",
	};
	const caveats = {
		documents: [
			{
				sha256: doc.sha256,
				plan_year: 2026,
				kind: "budget_plan",
				title: doc.title,
				groups: [
					{
						id: "grp-amend",
						reason_de: amendCorr.note,
						reason_en: amendCorr.note_en,
					},
					{
						id: "grp-refile",
						reason_de: refileCorr.note,
						reason_en: refileCorr.note_en,
					},
				],
			},
		],
	};

	for (const locale of ["de", "en"]) {
		// M1: measures names ONLY grp-amend (changes_short_form: true); grp-refile must NOT receive the headline-changed suffix.
		const multi = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections: [amendCorr, refileCorr] }],
			caveats,
			measures: [
				{
					measure: "expenses",
					printed_eur: 100000,
					shown_eur: 150000,
					diff_eur: 50000,
					changes_short_form: true,
					group_ids: ["grp-amend"],
				},
			],
			anyShortFormChanged: true,
			locale,
		});
		assert.ok(multi, `${locale}: expected disclosure`);
		const gAmend = multi.groups.find((g) => g.id === "grp-amend");
		const gRefile = multi.groups.find((g) => g.id === "grp-refile");
		assert.ok(gAmend && gRefile, `${locale}: expected both groups`);
		assert.equal(
			gAmend.impactSuffix,
			copy[locale].corrections.foldHeadlineChanged,
			`${locale}: M1 — grp-amend must carry headline-changed suffix`,
		);
		assert.notEqual(
			gRefile.impactSuffix,
			copy[locale].corrections.foldHeadlineChanged,
			`${locale}: M1 — unrelated grp-refile must NOT carry headline-changed suffix: "${gRefile.impactSuffix}"`,
		);

		// M2: plainNotes-only discrepancy (nothing corrected) must NOT carry "berichtigt" / "corrected".
		const wholeDiff = corrMod.buildFoldableCorrectionDisclosure({
			entries: [],
			plainNotes: ["Die Teilpläne weichen vom gedruckten Gesamthaushalt ab."],
			anyShortFormChanged: false,
			locale,
		});
		assert.ok(wholeDiff, `${locale}: expected plainNotes disclosure`);
		assert.doesNotMatch(
			wholeDiff.summary,
			/berichtigt|corrected/i,
			`${locale}: M2 — uncorrected whole-budget discrepancy summary must not say berichtigt/corrected: "${wholeDiff.summary}"`,
		);

		// L4: uniform delta in summary reads API measures[].diff_eur even when correction.printed_eur is null.
		const nullPrintedAmend = { ...amendCorr, printed_eur: null, corrected_eur: 50000 };
		const fromApiDiff = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections: [nullPrintedAmend] }],
			caveats,
			measures: [
				{
					measure: "expenses",
					printed_eur: null,
					shown_eur: 50000,
					diff_eur: 50000,
					changes_short_form: true,
					group_ids: ["grp-amend"],
				},
			],
			anyShortFormChanged: true,
			locale,
		});
		assert.ok(fromApiDiff, `${locale}: expected api diff_eur disclosure`);
		assert.match(
			fromApiDiff.summary,
			/50[.,]000/,
			`${locale}: L4 — summary must use API measures[].diff_eur (50,000): "${fromApiDiff.summary}"`,
		);
	}

	// L3: Home ring filter includes ONLY corrections touching the requested measure ("expenses"), ignoring income-only corrections.
	assert.equal(
		typeof corrMod.selectMeasureCorrections,
		"function",
		"L3 — corrections.ts must export selectMeasureCorrections(col, measure)",
	);
	const incomeOnlyCol = {
		fiscal_year: 2026,
		role: "plan",
		figure_kind: "planned",
		any_short_form_changed: false,
		direct_corrections: [],
		descendant_corrections: [amendCorr],
		descendant_unit_slugs: ["u1"],
		measures: [
			{
				measure: "income",
				printed_eur: 100000,
				shown_eur: 150000,
				diff_eur: 50000,
				changes_short_form: true,
				group_ids: ["grp-amend"],
			},
		],
	};
	const expFromIncomeOnly = corrMod.selectMeasureCorrections(incomeOnlyCol, "expenses");
	assert.equal(
		expFromIncomeOnly.corrections.length,
		0,
		"L3 — income-only area correction must not leak into expenses ring",
	);
	const mixedCol = {
		...incomeOnlyCol,
		descendant_corrections: [amendCorr, refileCorr],
		measures: [
			{
				measure: "income",
				printed_eur: 100000,
				shown_eur: 150000,
				diff_eur: 50000,
				changes_short_form: false,
				group_ids: ["grp-refile"],
			},
			{
				measure: "expenses",
				printed_eur: 100000,
				shown_eur: 150000,
				diff_eur: 50000,
				changes_short_form: true,
				group_ids: ["grp-amend"],
			},
		],
	};
	const expFromMixed = corrMod.selectMeasureCorrections(mixedCol, "expenses");
	assert.deepEqual(
		expFromMixed.corrections.map((c) => c.group_id),
		["grp-amend"],
		"L3 — only corrections belonging to expenses measures are returned",
	);
});

test("Review 2 H1 & L1 (unit): collectPageCorrections merges causes across tables/years, emits no computed delta without measures, and never infers result-unchanged", () => {
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "c".repeat(64),
		pages: 100,
		fetched_at: "2026-01-10T00:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const c1 = {
		kind: "amend",
		group_id: "grp-shared",
		unit: { slug: "u1", level: "Produktbudget", key: "11101", name: "Verwaltung" },
		statement: "result",
		part: 1,
		page: 38,
		printed_unit: null,
		row: 11,
		item: null,
		label: "Personalaufwendungen",
		column: 3,
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: 100000,
		corrected_eur: 150000,
		note: "Druckfehler in Ergebnis- und Finanzplan.",
		note_en: "Printing error in result and financial plan.",
	};
	const c2 = {
		...c1,
		statement: "financial",
		page: 41,
		row: 19,
		label: "Auszahlungen",
		fiscal_year: 2025,
	};
	const caveats = {
		documents: [
			{
				sha256: doc.sha256,
				plan_year: 2026,
				kind: "budget_plan",
				title: doc.title,
				groups: [
					{
						id: "grp-shared",
						reason_de: c1.note,
						reason_en: c1.note_en,
					},
				],
			},
		],
	};

	for (const locale of ["de", "en"]) {
		// L1a: without API measures, summary must NOT compute a euro amount from |corrected - printed|.
		const noMeasures = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections: [c1] }],
			caveats,
			anyShortFormChanged: false,
			locale,
		});
		assert.ok(noMeasures, `${locale}: expected disclosure`);
		assert.doesNotMatch(
			noMeasures.summary,
			/50[.,]000|€/,
			`${locale}: L1 — without API measures, summary must not compute an amount: "${noMeasures.summary}"`,
		);

		// L1b: when measures has income + expenses (no result entry), portal must NOT infer "Das Ergebnis ändert sich nicht".
		const noResultMeasure = corrMod.buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections: [c1] }],
			caveats,
			measures: [
				{
					measure: "income",
					printed_eur: 100000,
					shown_eur: 150000,
					diff_eur: 50000,
					changes_short_form: false,
					group_ids: ["grp-shared"],
				},
				{
					measure: "expenses",
					printed_eur: 100000,
					shown_eur: 150000,
					diff_eur: 50000,
					changes_short_form: false,
					group_ids: ["grp-shared"],
				},
			],
			anyShortFormChanged: false,
			locale,
		});
		assert.ok(noResultMeasure, `${locale}: expected disclosure`);
		assert.doesNotMatch(
			noResultMeasure.groups[0].explanation,
			/Das Ergebnis ändert sich nicht|overall result stays unchanged/i,
			`${locale}: L1 — must not infer result-unchanged from absence of a result measure`,
		);

		// H1: collectPageCorrections merges the same group_id across two tables and two years into ONE group with both rows.
		assert.equal(
			typeof corrMod.collectPageCorrections,
			"function",
			"H1 — corrections.ts must export collectPageCorrections",
		);
		const collected = corrMod.collectPageCorrections({
			sources: [
				{ doc, year: 2026, corrections: [c1], anyShortFormChanged: false },
				{ doc, year: 2025, corrections: [c2], anyShortFormChanged: false },
			],
			caveats,
			locale,
		});
		assert.equal(collected.above, null, `${locale}: no short-form change -> nothing above`);
		assert.ok(collected.below, `${locale}: expected single below disclosure`);
		assert.equal(
			collected.below.groups.length,
			1,
			`${locale}: shared group_id across tables/years must merge into 1 group`,
		);
		assert.equal(
			collected.below.groups[0].rows.length,
			2,
			`${locale}: merged group must hold rows from both tables/years`,
		);
	}
});

test("Review 2 live-build polish #3 (unit): subCompareYear keeps year label glued to amount with NBSP", () => {
	for (const locale of ["de", "en"]) {
		assert.match(
			copy[locale].explorer.subCompareYear,
			/:\u00A0\{amount\}/,
			`${locale}: subCompareYear must join year and amount with NBSP: "${copy[locale].explorer.subCompareYear}"`,
		);
		assert.match(
			copy[locale].explorer.subCompareYearWithBasis,
			/:\u00A0\{amount\}/,
			`${locale}: subCompareYearWithBasis must join year/basis and amount with NBSP: "${copy[locale].explorer.subCompareYearWithBasis}"`,
		);
	}
});

test("Review 3 H1, L1 & L2 (unit): ungrouped comparison correction merges with caveat group_id, unchanged headline says so, and EN suffix stays outside lang='de'", () => {
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "0".repeat(63) + "1",
		pages: 100,
		fetched_at: "2026-01-10T00:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const refileBase = {
		kind: "refile",
		unit: { slug: "produktbudget-11201", level: "Produktbudget", key: "11201", name: "Bürgerbüro und Wahlen" },
		statement: "result",
		part: 1,
		page: 42,
		printed_unit: { level: "Produktbudget", key: "11101", name: "Gremien und Verwaltung" },
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Im Druck steht diese Tabelle unter 11101, gehört aber zu Bürgerbüro und Wahlen.",
	};
	const refileWithGid = { ...refileBase, group_id: "single-00000000-1" };
	const refileWithoutGid = { ...refileBase };
	const caveats = {
		documents: [
			{
				sha256: doc.sha256,
				plan_year: 2026,
				kind: "budget_plan",
				title: doc.title,
				corrections: [refileWithGid],
				groups: [
					{
						id: "single-00000000-1",
						reason_de: refileBase.note,
						corrections: [refileWithGid],
					},
				],
			},
		],
	};

	// H1: same correction from caveats (with group_id) and comparisons (without group_id) must merge into ONE above group.
	const merged = corrMod.collectPageCorrections({
		sources: [
			{
				doc,
				corrections: [refileWithGid],
				measures: [
					{
						measure: "expenses",
						printed_eur: 0,
						shown_eur: 500000,
						diff_eur: 500000,
						changes_short_form: true,
						group_ids: ["single-00000000-1"],
					},
				],
				anyShortFormChanged: true,
			},
			{
				doc,
				corrections: [refileWithoutGid],
				anyShortFormChanged: false,
			},
		],
		caveats,
		locale: "en",
	});
	assert.ok(merged.above, "H1: expected above disclosure");
	assert.equal(
		merged.below,
		null,
		"H1: duplicate correction without group_id must not create a second below disclosure",
	);
	assert.equal(merged.above.groups.length, 1, "H1: must merge into 1 group");
	assert.equal(merged.above.groups[0].rows.length, 1, "H1: must hold 1 deduplicated row");

	// L2: on EN with German fallback note (explanationLang === "de"), English impact suffix must NOT be embedded in explanation.
	assert.equal(merged.above.groups[0].explanationLang, "de", "L2: German fallback explanation keeps lang='de'");
	assert.doesNotMatch(
		merged.above.groups[0].explanation,
		/This changes the headline figure shown/i,
		"L2: English impact suffix must not be appended inside the German-marked explanation string",
	);
	assert.match(
		merged.above.groups[0].impactSuffix ?? "",
		/This changes the headline figure shown/i,
		"L2: English impact suffix must be exposed separately so it renders outside lang='de'",
	);

	// L1: when API measures say changes_short_form === false, impactSuffix must state the rounded headline is unchanged.
	const unchanged = corrMod.collectPageCorrections({
		sources: [
			{
				doc,
				corrections: [refileWithGid],
				measures: [
					{
						measure: "expenses",
						printed_eur: 1000000,
						shown_eur: 1000300,
						diff_eur: 300,
						changes_short_form: false,
						group_ids: ["single-00000000-1"],
					},
				],
				anyShortFormChanged: false,
			},
		],
		caveats,
		locale: "de",
	});
	assert.ok(unchanged.below, "L1: expected below disclosure");
	assert.match(
		unchanged.below.groups[0].impactSuffix ?? "",
		/Die gerundete Hauptzahl ändert sich nicht/,
		"L1: changes_short_form=false must state that the rounded headline figure does not change",
	);

	// A reason that fills three sentences by itself gets no fourth one, unless the headline changes.
	const reason = "Der Gesamtplan nennt 50.000 € mehr. Das zeigen seine Teilpläne. Das Ergebnis bleibt gleich.";
	for (const [changes, expected] of [
		[false, undefined],
		[true, "Dadurch ändert sich die angezeigte Hauptzahl."],
	]) {
		const long = corrMod.collectPageCorrections({
			sources: [
				{
					doc,
					corrections: [{ ...refileWithGid, note: reason }],
					measures: [
						{
							measure: "expenses",
							printed_eur: 1000000,
							shown_eur: 1050000,
							diff_eur: 50000,
							changes_short_form: changes,
							group_ids: ["single-00000000-1"],
						},
					],
					anyShortFormChanged: changes,
				},
			],
			caveats: {
				documents: caveats.documents.map((d) => ({
					...d,
					groups: d.groups.map((g) => ({ ...g, reason_de: reason })),
				})),
			},
			locale: "de",
		});
		assert.equal((long.below ?? long.above).groups[0].impactSuffix, expected, `headline changes: ${changes}`);
	}
});

test("a cause names only the units it touches, the line counts every entry, and equal rows tell year and unit", async () => {
	const { buildFoldableCorrectionDisclosure } = await import("../src/lib/corrections.ts");
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "d".repeat(64),
		pages: 100,
		fetched_at: "2026-01-10T00:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const unit = (slug, name) => ({ slug, level: "Produktbudget", key: slug, name });
	const amend = (gid, u, year, page) => ({
		kind: "amend",
		group_id: gid,
		unit: u,
		statement: "result",
		part: 1,
		page,
		printed_unit: null,
		row: 4,
		item: null,
		label: "Entgelte",
		column: year,
		fiscal_year: year,
		column_kind: "plan",
		printed_eur: 100,
		corrected_eur: 0,
		note: "Grund.",
		note_en: "Reason.",
	});
	const [park, tax] = [unit("park", "Parken"), unit("tax", "Steuern")];
	const refile = {
		...amend("moved", park, null, 9),
		kind: "refile",
		printed_unit: { level: tax.level, key: tax.key, name: tax.name },
		row: null,
		label: null,
	};
	const link = (u) => ({ label: u.name, href: `/${u.slug}/`, unit: { slug: u.slug, level: u.level, key: u.key } });
	const build = (corrections) =>
		buildFoldableCorrectionDisclosure({
			entries: [{ doc, corrections, unitLinks: [link(park), link(tax)] }],
			locale: "de",
		});
	const linked = (group) => (group.unitLinks ?? []).map((l) => l.label);

	const two = build([amend("a", park, 2026, 5), amend("a", park, 2027, 5), amend("b", tax, 2026, 7)]);
	assert.deepEqual(two.groups.map(linked), [["Parken"], ["Steuern"]]);
	assert.equal(two.summary, "3 Angaben im Plan sind berichtigt");
	assert.deepEqual(
		two.groups.map((g) => g.rows.map((r) => r.rowLabel)),
		[["Zeile 4: Entgelte · 2026", "Zeile 4: Entgelte · 2027"], ["Zeile 4: Entgelte"]],
	);

	const shared = build([amend("a", park, 2026, 5), amend("a", tax, 2026, 7)]);
	assert.deepEqual(linked(shared.groups[0]), ["Parken", "Steuern"]);
	assert.deepEqual(
		shared.groups[0].rows.map((r) => r.rowLabel),
		["Zeile 4: Entgelte · Parken", "Zeile 4: Entgelte · Steuern"],
	);

	assert.deepEqual(linked(build([refile]).groups[0]), ["Parken", "Steuern"], "a moved table touches both units");
	assert.equal(build([amend("b", tax, 2026, 7)]).summary, "Eine Angabe im Plan ist berichtigt");
});

test("no line calls a correction a misprint: a plan may hold two sets of figures", async () => {
	const { copy } = await import("../src/copy/index.ts");
	for (const locale of ["de", "en"]) {
		assert.doesNotMatch(JSON.stringify(copy[locale].corrections), /Druckfehler|printing error|misprint/i, locale);
	}
});

test("Review 4 H1 & L4 (unit): collectPageSupplements merges all page sections into one grouped table with short summary", async () => {
	const suppMod = await import("../src/lib/supplements.ts");
	assert.equal(
		typeof suppMod.collectPageSupplements,
		"function",
		"H1: supplements.ts must export collectPageSupplements",
	);

	const origDoc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: "0000000000000000000000000000000000000000000000000000000000000001",
		pages: 120,
		fetched_at: "2026-01-10T08:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-1-2026.pdf",
		sha256: "0000000000000000000000000000000000000000000000000000000000000003",
		pages: 28,
		source_date: "2026-07-15",
	};
	const planSummary = {
		plan_year: 2026,
		original_document: origDoc,
		supplements: [suppRef],
		latest_supplement: suppRef,
	};

	const mkChange = (overrides) => ({
		key: overrides.key,
		label: overrides.label,
		measure_key: overrides.measure_key ?? null,
		node_id: overrides.node_id ?? null,
		row: overrides.row ?? null,
		block: overrides.block ?? null,
		original_eur: overrides.original_eur,
		in_force_eur: overrides.in_force_eur,
		diff_eur: overrides.in_force_eur - overrides.original_eur,
		abs_delta_eur: Math.abs(overrides.in_force_eur - overrides.original_eur),
		signed: overrides.signed ?? false,
		derived: overrides.derived ?? false,
		supplement_number: 1,
		supplement_document_sha256: suppRef.sha256,
		supplement_page: overrides.supplement_page ?? 5,
		original_page: overrides.original_page ?? 7,
	});

	const tasksNotice = suppMod.formatChildrenSupplementNotice({
		planSummary,
		group: {
			supplement_number: 1,
			supplement_document_sha256: suppRef.sha256,
			supplement_page: null,
			original_page: null,
			any_derived: true,
			all_derived: true,
			changes: [
				mkChange({
					key: "area-1",
					label: "Innere Verwaltung",
					original_eur: 6800000,
					in_force_eur: 7000000,
					derived: true,
				}),
			],
		},
		locale: "de",
	});
	const kindsNotice = suppMod.formatChangeGroupSupplementNotice({
		planSummary,
		group: {
			supplement_number: 1,
			supplement_document_sha256: suppRef.sha256,
			supplement_page: 5,
			original_page: 7,
			any_derived: false,
			all_derived: false,
			changes: [
				mkChange({
					key: "11",
					label: "Personalaufwendungen",
					block: "ordinary_expenses",
					original_eur: 9925000,
					in_force_eur: 9875000,
				}),
				mkChange({
					key: "2",
					label: "Zuwendungen und allgemeine Umlagen",
					block: "ordinary_income",
					original_eur: 6000000,
					in_force_eur: 6100000,
				}),
			],
		},
		locale: "de",
	});
	const invNotice = suppMod.formatTotalsSupplementNotice({
		planSummary,
		group: {
			supplement_number: 1,
			supplement_document_sha256: suppRef.sha256,
			supplement_page: 6,
			original_page: 9,
			any_derived: false,
			all_derived: false,
			changes: [
				mkChange({
					key: "investing_out",
					label: "investing_out",
					measure_key: "investing_out",
					original_eur: 450000,
					in_force_eur: 300000,
					supplement_page: 6,
					original_page: 9,
				}),
			],
		},
		locale: "de",
	});

	const merged = suppMod.collectPageSupplements({
		sections: [
			{ heading: "Aufgaben", notice: tasksNotice },
			{ heading: "Wofür das Geld ausgegeben wird", notice: kindsNotice },
			{ heading: "Investitionen und Kredite", notice: invNotice },
			{ heading: "Leer", notice: null },
		],
		locale: "de",
	});
	assert.ok(merged, "H1: merged supplement disclosure must be returned");
	assert.equal(merged.groups?.length, 3, "H1: empty sections must be omitted, leaving 3 groups");
	assert.equal(
		merged.groups.reduce((n, g) => n + g.rows.length, 0),
		4,
		"H1: all 4 changed rows across tasks, kinds, and investments must appear",
	);
	assert.ok(
		merged.groups.some((g) => g.rows.some((r) => r.originalText.includes("9.925.000"))),
		"H1: original expense kind 9.925.000 € must be present in merged table",
	);
	assert.ok(
		merged.groups.some((g) => g.rows.some((r) => r.originalText.includes("450.000"))),
		"H1: original investment figure 450.000 € must be present in merged table",
	);
	// L4: summary states what the reader gets without repeating the full lead sentence.
	assert.match(
		merged.foldSummary ?? "",
		/1\. Nachtrag 2026: 4 Beträge auf dieser Seite sind geändert/,
		`L4: foldSummary must state count cleanly (got "${merged.foldSummary}")`,
	);
	assert.notEqual(merged.foldSummary, merged.lead, "L4: summary must not duplicate the inner lead sentence");
});

test("Review 5 M2 & M3: collectPageSupplements deduplicates by API measure across hero/chart/table with DE/EN parity and names every multi-year row", async () => {
	const suppMod = await import("../src/lib/supplements.ts");
	const suppRef = {
		number: 1,
		title: "1. Nachtragshaushalt 2026",
		official_url: "https://example.invalid/nachtrag-1-2026.pdf",
		sha256: "b".repeat(64),
		pages: 14,
		source_date: "2026-09-15",
		fetched_at: "2026-09-16T10:00:00Z",
	};
	const planSummary = {
		plan_year: 2026,
		original_document: {
			plan_year: 2026,
			kind: "budget_plan",
			title: "Haushaltsplan 2026",
			official_url: "https://example.invalid/haushalt-2026.pdf",
			sha256: "a".repeat(64),
			pages: 120,
			fetched_at: "2026-01-10T10:00:00Z",
			tables: 10,
			held_back: 0,
		},
		supplements: [suppRef],
		latest_supplement: suppRef,
		result_changed: true,
		financial_changed: false,
		investments_changed: false,
		loans_changed: false,
		commitments_changed: false,
		result_changed_columns: [{ fiscal_year: 2026, role: "plan" }],
		check: {
			status: "checked",
			result_overall_status: "checked",
			financial_overall_status: "checked",
			commitment_status: "checked",
			changed_units_count: 1,
			derived_units_count: 0,
		},
		result_totals: {
			supplement_number: 1,
			supplement_document_sha256: suppRef.sha256,
			supplement_page: 5,
			original_page: 7,
			derived: false,
			rows: [],
		},
		financial_totals: null,
		commitment: null,
		changed_units: [],
		node_changes: [],
		units: [],
	};

	const countsByLocale = {};
	for (const locale of ["de", "en"]) {
		const heroNotice = suppMod.formatTotalsSupplementNotice({
			planSummary,
			group: {
				supplement_number: 1,
				supplement_document_sha256: suppRef.sha256,
				supplement_page: 14,
				original_page: 12,
				any_derived: false,
				all_derived: false,
				changes: [
					{
						key: "income",
						label: "income",
						measure_key: "income",
						node_id: null,
						row: null,
						block: null,
						original_eur: 500000,
						in_force_eur: 600000,
						diff_eur: 100000,
						abs_delta_eur: 100000,
						signed: false,
						derived: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						key: "expenses",
						label: "expenses",
						measure_key: "expenses",
						node_id: null,
						row: null,
						block: null,
						original_eur: 2800000,
						in_force_eur: 3000000,
						diff_eur: 200000,
						abs_delta_eur: 200000,
						signed: false,
						derived: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						key: "result",
						label: "result",
						measure_key: "result",
						node_id: null,
						row: null,
						block: null,
						original_eur: -2300000,
						in_force_eur: -2400000,
						diff_eur: -100000,
						abs_delta_eur: 100000,
						signed: true,
						derived: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
				],
			},
			locale,
		});
		const chartNotice = suppMod.formatUnitChartSupplementNotice({
			planSummary,
			chartChanges: {
				supplement_number: 1,
				supplement_document_sha256: suppRef.sha256,
				supplement_page: 14,
				original_page: 12,
				any_derived: false,
				all_derived: false,
				changes: [
					{
						measure_key: "income",
						fiscal_year: 2026,
						figure_kind: "planned",
						original_eur: 500000,
						in_force_eur: 600000,
						diff_eur: 100000,
						abs_delta_eur: 100000,
						derived: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						measure_key: "expenses",
						fiscal_year: 2026,
						figure_kind: "planned",
						original_eur: 2800000,
						in_force_eur: 3000000,
						diff_eur: 200000,
						abs_delta_eur: 200000,
						derived: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
				],
			},
			locale,
		});
		const tableNotice = suppMod.formatUnitTableSupplementNotice({
			planSummary,
			tableChanges: {
				statement: "result",
				part: 1,
				supplement_number: 1,
				supplement_document_sha256: suppRef.sha256,
				supplement_page: 14,
				original_page: 12,
				any_derived: false,
				all_derived: false,
				changes: [
					{
						row: 10,
						block: "ordinary_income",
						item: null,
						label: "Summe der Erträge",
						display_label: "Summe der Erträge",
						label_truncated: false,
						total: true,
						signed: false,
						fiscal_year: 2026,
						role: "plan",
						figure_kind: "planned",
						original_eur: 500000,
						in_force_eur: 600000,
						diff_eur: 100000,
						abs_delta_eur: 100000,
						dropped: false,
						derived: false,
						is_tax_overview_rounded: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						row: 11,
						block: "ordinary_expenses",
						item: null,
						label: "Personalaufwendungen",
						display_label: "Personalaufwendungen",
						label_truncated: false,
						total: false,
						signed: false,
						fiscal_year: 2026,
						role: "plan",
						figure_kind: "planned",
						original_eur: 2100000,
						in_force_eur: 2200000,
						diff_eur: 100000,
						abs_delta_eur: 100000,
						dropped: false,
						derived: false,
						is_tax_overview_rounded: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						row: 18,
						block: "ordinary_expenses",
						item: null,
						label: "Summe der Aufwendungen",
						display_label: "Summe der Aufwendungen",
						label_truncated: false,
						total: true,
						signed: false,
						fiscal_year: 2026,
						role: "plan",
						figure_kind: "planned",
						original_eur: 2800000,
						in_force_eur: 3000000,
						diff_eur: 200000,
						abs_delta_eur: 200000,
						dropped: false,
						derived: false,
						is_tax_overview_rounded: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
					{
						row: 26,
						block: "result",
						item: null,
						label: "Ergebnis",
						display_label: "Ergebnis",
						label_truncated: false,
						total: true,
						signed: true,
						fiscal_year: 2026,
						role: "plan",
						figure_kind: "planned",
						original_eur: -2300000,
						in_force_eur: -2400000,
						diff_eur: -100000,
						abs_delta_eur: 100000,
						dropped: false,
						derived: false,
						is_tax_overview_rounded: false,
						supplement_number: 1,
						supplement_document_sha256: suppRef.sha256,
						supplement_page: 14,
						original_page: 12,
					},
				],
			},
			locale,
		});
		const merged = suppMod.collectPageSupplements({
			sections: [
				{ heading: "Totals", notice: heroNotice },
				{ heading: "Table", notice: tableNotice },
				{ heading: "Chart", notice: chartNotice },
			],
			locale,
		});
		assert.ok(merged);
		const rows = merged.groups?.flatMap((g) => g.rows) ?? [];
		countsByLocale[locale] = rows.length;
		assert.equal(
			rows.length,
			4,
			`M2 (${locale}): expected 4 distinct changes (income, expenses, result, Personalaufwendungen), got ${rows.length}: ${rows.map((r) => r.label).join(", ")}`,
		);
	}
	assert.equal(countsByLocale.de, countsByLocale.en, "M2: DE and EN row counts must match");

	// M3: formatMultiYearSupplementEntries with defaultMeasureKey must name the measure instead of bare "2026 (1.)"
	const multiDe = suppMod.formatMultiYearSupplementEntries(
		[
			{
				fiscal_year: 2026,
				plan_year: 2026,
				figure_kind: "planned",
				supplement_number: 1,
				supplement_document_sha256: suppRef.sha256,
				measure_key: null,
				item: null,
				label: null,
				display_label: null,
				label_truncated: false,
				original_eur: 6800000,
				in_force_eur: 7000000,
				diff_eur: 200000,
				signed: false,
				derived: false,
				is_tax_overview_rounded: false,
				supplement_page: 5,
				original_page: 7,
			},
		],
		{ plans: [planSummary] },
		"de",
		{ defaultMeasureKey: "expenses" },
	);
	assert.ok(multiDe);
	const rowLabel = (multiDe.allChanges[0] ?? multiDe.topChanges[0])?.label ?? "";
	assert.match(rowLabel, /Ausgaben/, `M3: multi-year entry without API label must name measure, got "${rowLabel}"`);
	assert.doesNotMatch(
		rowLabel,
		/^\d{4}\s*\(\d+\.\)$/,
		`M3: row label must not be bare year+ordinal, got "${rowLabel}"`,
	);
});

test("Review 5 L1 & L4 (unit): collectPageCorrections separates table-only causes into belowByTag and directory picks provisional deviation description", async () => {
	const { collectPageCorrections } = await import("../src/lib/corrections.ts");
	const dirMod = await import("../src/lib/directory.ts");
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026",
		official_url: "https://example.invalid/plan-2026.pdf",
		sha256: `${"0".repeat(63)}9`,
		pages: 100,
		fetched_at: "2026-01-10T00:00:00Z",
		tables: 10,
		held_back: 0,
	};
	const unitRef = { slug: "produktbudget-11101", level: "Produktbudget", key: "11101", name: "Gremien und Verwaltung" };
	const heroCorr = {
		kind: "amend",
		group_id: "g-hero",
		unit: unitRef,
		statement: "result",
		part: 1,
		page: 38,
		printed_unit: null,
		row: 24,
		item: null,
		label: "Interne Leistungsbeziehungen",
		column: "Ansatz 2026",
		fiscal_year: 2026,
		column_kind: "plan",
		printed_eur: -300,
		corrected_eur: 0,
		note: "Interne Verrechnung berichtigt.",
	};
	const finTableCorr = {
		kind: "amend",
		group_id: "g-fin",
		unit: unitRef,
		statement: "financial",
		part: 1,
		page: 13,
		printed_unit: null,
		row: 26,
		item: null,
		label: "Verpflichtungsermächtigungen",
		column: "VE",
		fiscal_year: null,
		column_kind: "commitment",
		printed_eur: 500000,
		corrected_eur: 50000,
		note: "Verpflichtungsermächtigung berichtigt.",
	};
	const collected = collectPageCorrections({
		sources: [
			{ doc, corrections: [heroCorr], year: 2026, tag: "hero", anyShortFormChanged: false },
			{ doc, corrections: [heroCorr], year: 2026, tag: "table-result-1", anyShortFormChanged: false },
			{ doc, corrections: [finTableCorr], year: 2026, tag: "table-financial-1", anyShortFormChanged: false },
		],
		exclusiveBelowTagPrefix: "table-",
		locale: "de",
	});
	assert.ok(collected.below, "L1: shared hero/result-table cause stays in page below");
	assert.deepEqual(
		collected.below.groups.map((g) => g.id),
		["g-hero"],
		"L1: only hero cause stays in page below",
	);
	assert.ok(collected.belowByTag instanceof Map, "L1: collectPageCorrections must expose belowByTag Map");
	const finBelow = collected.belowByTag.get("table-financial-1");
	assert.ok(finBelow, "L1: table-only financial cause must land in belowByTag.get('table-financial-1')");
	assert.deepEqual(
		finBelow.groups.map((g) => g.id),
		["g-fin"],
		"L1: table-financial-1 carries only g-fin",
	);
	assert.equal(
		collected.belowByTag.get("table-result-1"),
		undefined,
		"L1: cause already shown in hero below must not duplicate under table-result-1",
	);

	const provDir = dirMod.prepareDirectory({
		taskIndex: null,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "de",
		hasAnyAccounts: false,
		hasAnyProvisional: true,
	});
	const provHint = provDir.hints.find((h) => h.id === "shortcut-deviation");
	assert.ok(provHint);
	assert.match(provHint.description, /vorläufigen Ergebnissen/, `L4: got "${provHint.description}"`);
	assert.doesNotMatch(provHint.description, /tatsächlichen Ergebnissen/, `L4: got "${provHint.description}"`);

	const acctDir = dirMod.prepareDirectory({
		taskIndex: null,
		deptIndex: null,
		col: { fiscalYear: 2026, role: "plan" },
		fiscalYear: 2026,
		locale: "en",
		hasAnyAccounts: true,
		hasAnyProvisional: false,
	});
	const acctHint = acctDir.hints.find((h) => h.id === "shortcut-deviation");
	assert.ok(acctHint);
	assert.match(acctHint.description, /\bactual results\b/, `L4: got "${acctHint.description}"`);
});
