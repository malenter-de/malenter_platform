// Regression tests for the nine hh-ui-errors defects. Each requirement starts
// red in its own test commit before the corresponding fix commit.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getBudget } from "../src/lib/api/index.ts";
import { resolveYearContext } from "../src/lib/budget.ts";
import { buildTopicContext } from "../src/lib/plan-header.ts";
import { buildSiteCached } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const accountsFixtureRoot = path.join(pkgRoot, "tests/fixture-accounts");
const ARS = "999990000000";

test("Req 1 (Bar lengths): in bar mode every track has the same width at 375 px and 1280 px, with and without a note, and a larger amount never has a shorter bar", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req1-"));
	const fixtureCopy = path.join(tmpBase, "fixture");
	await cp(accountsFixtureRoot, fixtureCopy, { recursive: true });

	const acc2025Path = path.join(fixtureCopy, `api/v1/budget/${ARS}/accounts/2025.json`);
	const acc2025 = JSON.parse(await readFile(acc2025Path, "utf8"));
	const staffRow = acc2025.result.find((r) => r.slug_de === "personal");
	assert.ok(staffRow, "fixture-accounts must contain personal row");
	const items = [
		{
			item: "5012000",
			label: "Dienstaufwendungen Arbeitnehmer",
			page: 76,
			amounts: [4_100_000, 4_200_000, 4_300_000, 0],
			display_label: "Dienstaufwendungen Arbeitnehmer",
			label_truncated: false,
			cash_effect: null,
			cash_effect_code: null,
			chart_source: null,
		},
		{
			item: "5021000",
			label: "Beiträge Versorgungskasse Beamte",
			page: 76,
			amounts: [250_000, 260_000, 270_000, 0],
			display_label: "Beiträge Versorgungskasse Beamte",
			label_truncated: false,
			cash_effect: null,
			cash_effect_code: null,
			chart_source: null,
		},
		{
			item: "5051000",
			label: "Zuführungen zu Pensionsrückstellungen Beamte",
			page: 77,
			amounts: [130_000, 135_000, 139_000, 0],
			display_label: "Zuführungen zu Pensionsrückstellungen Beamte",
			label_truncated: false,
			cash_effect: "non_cash",
			cash_effect_code: "alloc_pension_provisions",
			chart_source: "test",
		},
		{
			item: "5021010",
			label: "Beiträge Versorgungskasse Pensionäre",
			page: 76,
			amounts: [115_000, 118_000, 121_000, 0],
			display_label: "Beiträge Versorgungskasse Pensionäre",
			label_truncated: false,
			cash_effect: null,
			cash_effect_code: null,
			chart_source: null,
		},
	];
	staffRow.items = items;
	staffRow.netted_items = items.map((it) => ({
		item: it.item,
		label: it.label,
		display_label: it.display_label,
		label_truncated: it.label_truncated,
		cash_effect: it.cash_effect,
		cash_effect_code: it.cash_effect_code,
		chart_source: it.chart_source,
		amount_eur: it.amounts[2],
		merged_items: [it.item],
	}));
	staffRow.amounts = [4_595_000, 4_713_000, 4_830_000, null];
	staffRow.items_actual_sum_eur = 4_830_000;
	staffRow.items_updated_plan_sum_eur = 4_713_000;
	await writeFile(acc2025Path, JSON.stringify(acc2025, null, 2), "utf8");

	const buildRes = buildSiteCached(path.join(fixtureCopy, "api"));
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		for (const route of ["/2025/ausgaben/personal/", "/en/2025/expenses/staff/"]) {
			for (const width of [375, 1280]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${srv.origin}${route}`);

				const data = await browser.eval(`(() => {
					const barsRadio = document.querySelector('input[type="radio"][data-picture-choice][value="bars"]');
					if (!barsRadio) return { error: "missing bars radio" };
					barsRadio.click();
					return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => {
						const rows = [...document.querySelectorAll("[data-level-explorer] [data-bar-row]")].map((row) => {
							const track = row.querySelector(".bar-track-wrap");
							const fill = row.querySelector(".bar-fill-scaled");
							const note = row.querySelector("[data-cash-effect-note]");
							const exact = row.querySelector(".bar-amount .sr-only")?.textContent?.trim() ?? "";
							const digits = exact.replace(/[^0-9]/g, "");
							const trackRect = track ? track.getBoundingClientRect() : null;
							const fillRect = fill ? fill.getBoundingClientRect() : null;
							const noteRect = note ? note.getBoundingClientRect() : null;
							const valRect = row.querySelector(".bar-values")?.getBoundingClientRect() ?? null;
							return {
								label: row.querySelector(".bar-name, .bar-link")?.textContent?.trim() ?? "",
								amount: digits ? Number(digits) : 0,
								hasNote: Boolean(note),
								trackW: trackRect ? Number(trackRect.width.toFixed(2)) : 0,
								trackRight: trackRect ? Number(trackRect.right.toFixed(2)) : 0,
								trackBottom: trackRect ? Number(trackRect.bottom.toFixed(2)) : 0,
								fillW: fillRect ? Number(fillRect.width.toFixed(2)) : 0,
								noteTop: noteRect ? Number(noteRect.top.toFixed(2)) : null,
								noteBottom: noteRect ? Number(noteRect.bottom.toFixed(2)) : null,
								valLeft: valRect ? Number(valRect.left.toFixed(2)) : 0,
							};
						});
						resolve({ rows });
					})));
				})()`);

				assert.equal(data.error, undefined, `${route} @${width}px: ${data.error}`);
				assert.ok(data.rows.length >= 4, `${route} @${width}px: expected >= 4 rows, got ${data.rows.length}`);
				const withNote = data.rows.filter((r) => r.hasNote);
				const withoutNote = data.rows.filter((r) => !r.hasNote);
				assert.ok(withNote.length >= 1, `${route} @${width}px: expected at least one row with note`);
				assert.ok(withoutNote.length >= 2, `${route} @${width}px: expected rows without note`);

				const trackWidths = data.rows.map((r) => r.trackW);
				const minTrack = Math.min(...trackWidths);
				const maxTrack = Math.max(...trackWidths);
				assert.ok(
					maxTrack - minTrack <= 0.5,
					`${route} @${width}px: all bar tracks must share one width, got ${JSON.stringify(
						data.rows.map((r) => ({ label: r.label, amount: r.amount, hasNote: r.hasNote, trackW: r.trackW })),
					)}`,
				);

				for (let i = 0; i < data.rows.length; i += 1) {
					for (let j = i + 1; j < data.rows.length; j += 1) {
						const a = data.rows[i];
						const b = data.rows[j];
						if (a.amount > b.amount) {
							assert.ok(
								a.fillW >= b.fillW,
								`${route} @${width}px: larger amount ${a.amount} (${a.fillW}px) must not have a shorter bar than ${b.amount} (${b.fillW}px)`,
							);
						}
					}
				}

				for (const r of withNote) {
					assert.ok(
						r.noteTop !== null && r.noteTop >= r.trackBottom - 1,
						`${route} @${width}px: note must stand below the track (noteTop=${r.noteTop}, trackBottom=${r.trackBottom})`,
					);
				}
			}
		}
	} finally {
		await browser.close();
		await srv.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 2 (Topic basis note): missing-figures sentence appears only when the other state has no figure; both cases and both directions (plan, result)", async () => {
	const prevEnv = process.env.HAUSHALT_API_DIR;
	process.env.HAUSHALT_API_DIR = path.join(fixtureRoot, "api");

	const makeTopic = (id, year2024Overrides) => ({
		id,
		name_de: "Feuerwehr",
		name_en: "Fire service",
		description_de: "",
		description_en: "",
		synonyms_de: [],
		synonyms_en: [],
		measure: "expenses",
		featured: true,
		link_development: false,
		codes: ["1.2"],
		unit_names: [],
		items: [],
		years: [
			{
				fiscal_year: 2024,
				is_planning: false,
				is_missing: false,
				in_course: true,
				has_page: true,
				source_plan_year: 2026,
				source_role: "actual",
				supplement: null,
				best_basis: "actual",
				missing_reason_kind: null,
				missing_reason_plan_year: null,
				missing_reason_supplement: null,
				restated_from_plan_year: null,
				amount_eur: 944_000,
				original_amount_eur: null,
				unit_total_eur: null,
				actual_eur: 944_000,
				planned_eur: 910_400,
				planning_eur: null,
				own_income_eur: 0,
				subsidy_eur: 944_000,
				actual_own_income_eur: 0,
				actual_subsidy_eur: 944_000,
				planned_own_income_eur: 0,
				planned_subsidy_eur: 910_400,
				planning_own_income_eur: null,
				planning_subsidy_eur: null,
				interest_paid_eur: null,
				interest_income_eur: null,
				net_interest_eur: null,
				actual_interest_income_eur: null,
				actual_net_interest_eur: null,
				planned_interest_income_eur: null,
				planned_net_interest_eur: null,
				planning_interest_income_eur: null,
				planning_net_interest_eur: null,
				parts: [],
				accounts: null,
				composition_changed: false,
				added_parts: [],
				removed_parts: [],
				...year2024Overrides,
			},
		],
		core_series: null,
		items_course: null,
	});

	try {
		const budget = await getBudget(ARS);
		const ctxResult = resolveYearContext(budget, 2024, "default");
		const ctxPlan = resolveYearContext(budget, 2024, "plan");

		for (const locale of ["de", "en"]) {
			const missingPhrase = locale === "de" ? "keine eigenen Zahlen" : "holds no figures of its own";
			const expectedPlanAmt = locale === "de" ? "910.400\u00A0€" : "€910,400";
			const expectedResultAmt = locale === "de" ? "944.000\u00A0€" : "€944,000";

			// 1. Showing result, plan HAS a figure -> must name the planned amount and NEVER say missing.
			const resHasPlan = buildTopicContext(budget, ctxResult, makeTopic("t1", { planned_eur: 910_400 }), locale);
			assert.equal(resHasPlan.basisControl.kind, "note");
			assert.ok(
				!resHasPlan.basisControl.textBefore.includes(missingPhrase),
				`${locale} (result -> plan present): must not claim missing figures, got "${resHasPlan.basisControl.textBefore}"`,
			);
			assert.ok(
				resHasPlan.basisControl.textBefore.includes(expectedPlanAmt),
				`${locale} (result -> plan present): must name planned figure "${expectedPlanAmt}", got "${resHasPlan.basisControl.textBefore}"`,
			);

			// 2. Showing result, plan has NO figure -> must say plan has no figures of its own.
			const resNoPlan = buildTopicContext(budget, ctxResult, makeTopic("t2", { planned_eur: null }), locale);
			assert.equal(resNoPlan.basisControl.kind, "note");
			assert.ok(
				resNoPlan.basisControl.textBefore.includes(missingPhrase),
				`${locale} (result -> plan absent): must keep missing-figures sentence, got "${resNoPlan.basisControl.textBefore}"`,
			);

			// 3. Showing plan, result HAS a figure -> must name the actual amount and NEVER say missing.
			const planHasRes = buildTopicContext(budget, ctxPlan, makeTopic("t3", { actual_eur: 944_000 }), locale);
			assert.equal(planHasRes.basisControl.kind, "note");
			assert.ok(
				!planHasRes.basisControl.textBefore.includes(missingPhrase),
				`${locale} (plan -> result present): must not claim missing figures, got "${planHasRes.basisControl.textBefore}"`,
			);
			assert.ok(
				planHasRes.basisControl.textBefore.includes(expectedResultAmt),
				`${locale} (plan -> result present): must name actual figure "${expectedResultAmt}", got "${planHasRes.basisControl.textBefore}"`,
			);

			// 4. Showing plan, result has NO figure -> must say result has no figures of its own.
			const planNoRes = buildTopicContext(budget, ctxPlan, makeTopic("t4", { actual_eur: null }), locale);
			assert.equal(planNoRes.basisControl.kind, "note");
			assert.ok(
				planNoRes.basisControl.textBefore.includes(missingPhrase),
				`${locale} (plan -> result absent): must keep missing-figures sentence, got "${planNoRes.basisControl.textBefore}"`,
			);
		}
	} finally {
		if (prevEnv === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevEnv;
	}

	// Built-site verification on the fixture with a topic whose 2024 plan has figures.
	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req2-"));
	try {
		const topicsToml = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsToml,
			`[[topics]]
id = "sicherheit"
name_de = "Sicherheit und Ordnung"
name_en = "Public safety"
measure = "expenses"
codes = ["1.2"]
`,
			"utf8",
		);
		const buildRes = buildSiteCached(path.join(fixtureRoot, "api"), { HAUSHALT_TOPICS_FILE: topicsToml });
		for (const [route, missingPhrase] of [
			["/2024/themen/sicherheit/", "keine eigenen Zahlen"],
			["/en/2024/topics/sicherheit/", "holds no figures of its own"],
		]) {
			const html = await readFile(path.join(buildRes.distDir, route.replace(/^\/+/, ""), "index.html"), "utf8");
			const noteMatch = html.match(/<p\b[^>]*data-basis-note="fallback"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${route}: expected data-basis-note="fallback"`);
			assert.ok(
				!noteMatch[1].includes(missingPhrase),
				`${route}: rendered topic page must not carry false sentence "${missingPhrase}" when 2024 plan has figures: ${noteMatch[1]}`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
