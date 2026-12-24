// Regression tests for the nine hh-ui-errors defects. Each requirement starts
// red in its own test commit before the corresponding fix commit.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeFiscalYears } from "../scripts/gen-fixture-years.mjs";
import { getBudget } from "../src/lib/api/index.ts";
import { resolveYearContext } from "../src/lib/budget.ts";
import { buildTopicContext } from "../src/lib/plan-header.ts";
import { buildSiteCached, buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";
import { enrichApiDir } from "./helpers/row-meta.mjs";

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
								trackMidY: trackRect ? Number(((trackRect.top + trackRect.bottom) / 2).toFixed(2)) : 0,
								valLeft: valRect ? Number(valRect.left.toFixed(2)) : 0,
								valMidY: valRect ? Number(((valRect.top + valRect.bottom) / 2).toFixed(2)) : 0,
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

				// L4: values must stay beside the track on the same line (both 375 px and 1280 px).
				for (const r of data.rows) {
					assert.ok(
						r.valLeft >= r.trackRight - 1 && Math.abs(r.valMidY - r.trackMidY) <= 14,
						`${route} @${width}px: values must stand beside track on the same line for "${r.label}" (trackRight=${r.trackRight}, valLeft=${r.valLeft}, trackMidY=${r.trackMidY}, valMidY=${r.valMidY})`,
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

	const makeTopic = (id, year2024Overrides, measure = "expenses") => ({
		id,
		name_de: "Feuerwehr",
		name_en: "Fire service",
		description_de: "",
		description_en: "",
		synonyms_de: [],
		synonyms_en: [],
		measure,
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

			// 5. L1: every measure (expenses, income, interest) names its measure in both directions
			//    and avoids calling the topic figure "tatsächliche Ergebnis" / "actual result".
			const measureLabels =
				locale === "de"
					? { expenses: "Ausgaben", income: "Einnahmen", interest: "Zinsen" }
					: { expenses: "expenses", income: "income", interest: "interest" };
			for (const [measure, label] of Object.entries(measureLabels)) {
				const rPlan = buildTopicContext(
					budget,
					ctxResult,
					makeTopic(`m-p-${measure}`, { planned_eur: 910_400 }, measure),
					locale,
				);
				assert.ok(
					rPlan.basisControl.textBefore.includes(label),
					`${locale} (${measure}, result -> plan): note must name "${label}", got "${rPlan.basisControl.textBefore}"`,
				);
				const pRes = buildTopicContext(
					budget,
					ctxPlan,
					makeTopic(`m-a-${measure}`, { actual_eur: 944_000 }, measure),
					locale,
				);
				assert.ok(
					pRes.basisControl.textBefore.includes(label),
					`${locale} (${measure}, plan -> result): note must name "${label}", got "${pRes.basisControl.textBefore}"`,
				);
				assert.ok(
					!pRes.basisControl.textBefore.includes(locale === "de" ? "tatsächliche Ergebnis" : "actual result"),
					`${locale} (${measure}, plan -> result): note must not call ${label} "result/Ergebnis", got "${pRes.basisControl.textBefore}"`,
				);
			}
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
		for (const [route, missingPhrase, measureWord] of [
			["/2024/themen/sicherheit/", "keine eigenen Zahlen", "Ausgaben"],
			["/en/2024/topics/sicherheit/", "holds no figures of its own", "expenses"],
		]) {
			const html = await readFile(path.join(buildRes.distDir, route.replace(/^\/+/, ""), "index.html"), "utf8");
			const noteMatch = html.match(/<p\b[^>]*data-basis-note="fallback"[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${route}: expected data-basis-note="fallback"`);
			assert.ok(
				!noteMatch[1].includes(missingPhrase),
				`${route}: rendered topic page must not carry false sentence "${missingPhrase}" when 2024 plan has figures: ${noteMatch[1]}`,
			);
			assert.ok(
				noteMatch[1].includes(measureWord),
				`${route}: rendered topic basis note must name measure "${measureWord}", got: ${noteMatch[1]}`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 3 (Year charts): narrow version >= 12 px at 320, 375 and 1280 px without overlap or clipping; start-page year amounts in folded table; income vs expenditure differs beyond colour", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req3-"));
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

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureRoot, "population/api"),
		FINANZSTATISTIK_API_DIR: path.join(fixtureRoot, "finanzstatistik/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		const measureVisibleCharts = async (route, width) => {
			await browser.setViewport(width, 900);
			await browser.goto(`${srv.origin}${route}`);
			return browser.eval(`(() => {
				const svgs = [...document.querySelectorAll("[data-years-chart] svg, [data-investments-years-chart] svg, [data-step-series-chart] svg, [data-history-chart] svg")]
					.filter((svg) => {
						const r = svg.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && getComputedStyle(svg).display !== "none" && !svg.classList.contains("leg-swatch");
					});
				return svgs.map((svg, idx) => {
					const sr = svg.getBoundingClientRect();
					const vbW = svg.viewBox?.baseVal?.width || sr.width;
					const scale = vbW > 0 ? sr.width / vbW : 1;
					const cls = svg.getAttribute("class") ?? "";
					const isAligned = svg.hasAttribute("data-aligned-year-svg") && (svg.closest("[data-history-chart]") !== null || vbW >= 600);
					const texts = [...svg.querySelectorAll("text")]
						.filter((el) => {
							const cs = getComputedStyle(el);
							if (cs.display === "none" || cs.visibility === "hidden") return false;
							const r = el.getBoundingClientRect();
							return r.width > 0 && r.height > 0 && (el.textContent ?? "").trim().length > 0;
						})
						.map((el) => {
							const r = el.getBoundingClientRect();
							const fs = Number.parseFloat(getComputedStyle(el).fontSize);
							return {
								text: (el.textContent ?? "").trim(),
								cls: el.getAttribute("class") ?? "",
								renderedPx: Number((fs * scale).toFixed(2)),
								l: Number(r.left.toFixed(1)),
								r: Number(r.right.toFixed(1)),
								t: Number(r.top.toFixed(1)),
								b: Number(r.bottom.toFixed(1)),
							};
						});
					const yearTicks = texts
						.filter((tx) => tx.cls.includes("year-tick") && /^\\d{4}$/.test(tx.text))
						.map((tx) => Number(tx.text));
					const outOfBounds = texts.filter(
						(tx) => tx.l < sr.left - 2 || tx.r > sr.right + 2 || tx.t < sr.top - 2 || tx.b > sr.bottom + 2,
					);
					const overlaps = [];
					for (let i = 0; i < texts.length; i += 1) {
						for (let j = i + 1; j < texts.length; j += 1) {
							const a = texts[i];
							const b = texts[j];
							if (a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 1 && b.t < a.b - 1) {
								overlaps.push(a.text + " / " + b.text);
							}
						}
					}
					return {
						idx,
						cls,
						isAligned,
						isNarrow: cls.includes("-narrow"),
						isDesktop: cls.includes("-desktop"),
						yearTicks,
						minPx: texts.length ? Math.min(...texts.map((x) => x.renderedPx)) : null,
						maxPx: texts.length ? Math.max(...texts.map((x) => x.renderedPx)) : null,
						smallTexts: texts.filter((x) => x.renderedPx < 12),
						oversizedNarrow: texts.filter((x) => x.renderedPx > 19),
						outOfBounds,
						overlaps,
						textCount: texts.length,
					};
				});
			})()`);
		};

		// 1. H2 + M1: narrow version starts below 700 px on ALL year charts (/statistik/ and topic included);
		//    rendered text >= 12 px at 320, 375, 560, 600, 660, 699, 700, 768, 800, 1280 px; zero overlap/clipping;
		//    from 768 px up no chart is smaller than main (/entwicklung/ included).
		const widths = [320, 375, 560, 600, 660, 699, 700, 768, 800, 1280];
		const routes = [
			"/",
			"/2024/themen/sicherheit/",
			"/verlauf/aufgabe/",
			"/statistik/",
			"/entwicklung/",
			"/en/development/",
		];
		for (const route of routes) {
			for (const width of widths) {
				const report = await measureVisibleCharts(route, width);
				assert.ok(report.length >= 1, `${route} @${width}px: expected at least one visible year chart SVG`);
				for (const chart of report) {
					assert.ok(chart.textCount > 0, `${route} @${width}px chart#${chart.idx}: expected visible text labels`);
					assert.deepEqual(
						chart.smallTexts,
						[],
						`${route} @${width}px chart#${chart.idx}: chart text rendered below 12 px (min=${chart.minPx}px)`,
					);
					if (width < 700) {
						assert.deepEqual(
							chart.oversizedNarrow,
							[],
							`${route} @${width}px chart#${chart.idx}: narrow chart text rendered above 19 px (max=${chart.maxPx}px)`,
						);
						assert.equal(
							chart.isNarrow,
							true,
							`${route} @${width}px chart#${chart.idx}: below 700 px must render narrow SVG (got class="${chart.cls}")`,
						);
					} else {
						assert.equal(
							chart.isDesktop,
							true,
							`${route} @${width}px chart#${chart.idx}: from 700 px up must render desktop SVG (got class="${chart.cls}")`,
						);
					}
					assert.deepEqual(
						chart.outOfBounds,
						[],
						`${route} @${width}px chart#${chart.idx}: chart text leaves SVG bounds`,
					);
					assert.deepEqual(chart.overlaps, [], `${route} @${width}px chart#${chart.idx}: chart text overlaps`);
					// H2 tick labelling: 4/5-year charts label every year when there is room (including 320/375 px).
					if ((route === "/" || route === "/2024/themen/sicherheit/") && chart.idx === 0) {
						assert.deepEqual(
							chart.yearTicks,
							[2023, 2024, 2025, 2026, 2027],
							`${route} @${width}px: 5-year chart has room for every year label`,
						);
					}
					// M1: from 768 px up, no year chart's text is smaller than main.
					if (route === "/entwicklung/" && width === 768) {
						assert.ok(
							chart.minPx >= 12.5,
							`/entwicklung/ @768px chart#${chart.idx}: text shrank below main (${chart.minPx}px < 12.5px)`,
						);
					}
					if (route === "/entwicklung/" && width === 800) {
						assert.ok(
							chart.minPx >= 13.0,
							`/entwicklung/ @800px chart#${chart.idx}: text shrank below main (${chart.minPx}px < 13.0px)`,
						);
					}
					if (route === "/entwicklung/" && width === 1280) {
						assert.ok(
							chart.minPx >= 15.8,
							`/entwicklung/ @1280px chart#${chart.idx}: text shrank below main (${chart.minPx}px < 15.8px)`,
						);
					}
					if (route === "/" && width === 1280 && chart.idx === 0) {
						assert.ok(
							chart.minPx >= 18.5,
							`/ @1280px chart#0: desktop year-tick shrank below main (${chart.minPx}px < 18.5px)`,
						);
					}
				}
			}
		}

		// 1a. M1 (topic phone tick gap >= 3 px on DE & EN at 320, 375, 415 px) and L1 (closed narrow bar paths).
		for (const topicRoute of [
			"/2026/themen/sicherheit/",
			"/2024/themen/sicherheit/",
			"/en/2026/topics/sicherheit/",
			"/en/2024/topics/sicherheit/",
		]) {
			for (const width of [320, 375, 415]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${srv.origin}${topicRoute}`);
				const tickAudit = await browser.eval(`(() => {
					const svgs = [...document.querySelectorAll("figure.years-chart svg")].filter(
						(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
					);
					return svgs.map((svg, idx) => {
						const sr = svg.getBoundingClientRect();
						const ticks = [...svg.querySelectorAll(".year-tick")]
							.filter((el) => getComputedStyle(el).display !== "none")
							.map((el) => {
								const r = el.getBoundingClientRect();
								return { text: el.textContent?.trim() ?? "", l: r.left, r: r.right, top: r.top, bot: r.bottom };
							})
							.sort((a, b) => a.l - b.l);
						const gaps = [];
						for (let i = 1; i < ticks.length; i += 1) {
							gaps.push({
								pair: ticks[i - 1].text + "-" + ticks[i].text,
								gap: Math.round((ticks[i].l - ticks[i - 1].r) * 10) / 10,
							});
						}
						const clipped = ticks.filter((t) => t.l < sr.left - 1 || t.r > sr.right + 1);
						return { idx, tickCount: ticks.length, gaps, clipped };
					});
				})()`);
				assert.ok(tickAudit.length >= 1, `${topicRoute} @${width}px: expected visible year chart`);
				for (const c of tickAudit) {
					assert.ok(c.tickCount >= 2, `${topicRoute} @${width}px chart#${c.idx}: expected >= 2 year ticks`);
					assert.deepEqual(c.clipped, [], `${topicRoute} @${width}px chart#${c.idx}: year ticks must stay inside SVG`);
					const tight = c.gaps.filter((g) => g.gap < 3);
					assert.deepEqual(
						tight,
						[],
						`${topicRoute} @${width}px chart#${c.idx}: neighbouring .year-tick boxes must keep >= 3 px gap`,
					);
				}
			}
		}

		// L1: batched narrow bar paths must close every subpath with Z so outlined bars keep their left edge.
		await browser.setViewport(375, 900);
		await browser.goto(`${srv.origin}/statistik/`);
		const unclosedPaths = await browser.eval(`(() => {
			const bad = [];
			for (const p of document.querySelectorAll("svg.years-svg-narrow path.year-bar")) {
				const d = p.getAttribute("d") ?? "";
				const subpaths = d.split("M").slice(1);
				if (subpaths.some((sp) => !/[zZ]\\s*$/.test(sp))) {
					bad.push(d.slice(0, 80));
				}
			}
			return bad;
		})()`);
		assert.deepEqual(unclosedPaths, [], "/statistik/: narrow batched bar subpaths must close with Z");

		// 1b. L2 & L3: /entwicklung/ keeps main desktop SVG heights & all y-ticks at 375 px, and aligns shared year axis at 320 & 375 px.
		await browser.setViewport(1280, 900);
		await browser.goto(`${srv.origin}/entwicklung/`);
		const devDesktop = await browser.eval(`(() => {
			const svgs = [...document.querySelectorAll("[data-aligned-year-svg]")].filter(
				(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
			);
			return svgs.map((svg) => ({
				viewBox: svg.getAttribute("viewBox"),
				yTicks: [...svg.querySelectorAll(".y-tick")].filter((t) => getComputedStyle(t).display !== "none").length,
			}));
		})()`);
		await browser.setViewport(375, 900);
		const devPhone = await browser.eval(`(() => {
			const svgs = [...document.querySelectorAll("[data-aligned-year-svg]")].filter(
				(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
			);
			return svgs.map((svg) => ({
				viewBox: svg.getAttribute("viewBox"),
				yTicks: [...svg.querySelectorAll(".y-tick")].filter((t) => getComputedStyle(t).display !== "none").length,
			}));
		})()`);
		assert.equal(devPhone.length, devDesktop.length, "/entwicklung/: phone and desktop aligned SVG count must match");
		assert.deepEqual(
			devPhone.map((c) => c.yTicks),
			devDesktop.map((c) => c.yTicks),
			"/entwicklung/ @375px: must keep all y-axis ticks visible (same count as desktop)",
		);
		assert.equal(
			devDesktop[0]?.viewBox,
			"0 0 620 452",
			`/entwicklung/ @1280px chart#0: must preserve main desktop 2-panel viewBox 0 0 620 452 (got ${devDesktop[0]?.viewBox})`,
		);

		for (const width of [320, 375]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${srv.origin}/entwicklung/`);
			const axisAlign = await browser.eval(`(() => {
				const svgs = [...document.querySelectorAll("[data-aligned-year-svg]")]
					.filter((svg) => svg.getBoundingClientRect().width > 0 && getComputedStyle(svg).display !== "none");
				return svgs.map((svg, idx) => {
					const posOf = (yr) => {
						const el = svg.querySelector('[data-axis-year="' + yr + '"]');
						if (!el || getComputedStyle(el).display === "none") return null;
						const r = el.getBoundingClientRect();
						return Number((r.left + r.width / 2).toFixed(1));
					};
					return { idx, x2006: posOf(2006), x2024: posOf(2024) };
				});
			})()`);
			assert.ok(axisAlign.length >= 3, `/entwicklung/ @${width}px: expected >= 3 aligned year SVGs`);
			for (const yrKey of ["x2006", "x2024"]) {
				const xs = axisAlign.map((a) => a[yrKey]).filter((v) => v !== null);
				assert.equal(
					xs.length,
					axisAlign.length,
					`/entwicklung/ @${width}px: missing ${yrKey} tick in ${JSON.stringify(axisAlign)}`,
				);
				assert.ok(
					Math.max(...xs) - Math.min(...xs) <= 1.0,
					`/entwicklung/ @${width}px: ${yrKey} misaligned across charts (${JSON.stringify(axisAlign)})`,
				);
			}
		}

		// 1b. H2 (11-year synthetic budget): >= 12 px at 320, 375, 560, 600, 660, 699, 700, 768, 800 px;
		//     labels every second year + first and last when narrow, and every year when room permits.
		const api11 = path.join(tmpBase, "api11");
		const out11 = path.join(tmpBase, "dist11");
		const ars11 = "999990000001";
		const area11 = { ars: ars11, name: "Testdorf" };
		const rel11 = { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "CC-BY-4.0" };
		await mkdir(path.join(api11, "v1/budget", ars11), { recursive: true });
		const specs11 = [];
		for (let py = 2018; py <= 2026; py += 1) {
			specs11.push({
				planYear: py,
				columns: [
					{ fiscalYear: py - 2, role: "actual", expenses: 9_000_000 + (py - 2018) * 100_000 },
					{ fiscalYear: py - 1, role: "previous_plan", expenses: 9_200_000 + (py - 2018) * 100_000 },
					{ fiscalYear: py, role: "plan", expenses: 9_500_000 + (py - 2018) * 100_000 },
				],
			});
		}
		const sorted11 = [...specs11].sort((a, b) => b.planYear - a.planYear);
		await writeFile(
			path.join(api11, "v1/budget.json"),
			JSON.stringify({ release: rel11, budgets: [{ area: area11, plan_years: sorted11.map((s) => s.planYear) }] }),
			"utf8",
		);
		const plans11 = [];
		const docs11 = [];
		for (const spec of sorted11) {
			const py = spec.planYear;
			const doc = {
				plan_year: py,
				kind: "budget_plan",
				title: `Haushaltsplan ${py} der Gemeinde Testdorf`,
				official_url: `https://example.invalid/testdorf/haushalt-${py}.pdf`,
				sha256: String(py).padStart(64, "0"),
				pages: 40,
				fetched_at: `${py}-01-10T08:00:00Z`,
				tables: 10,
				held_back: 0,
			};
			docs11.push(doc);
			const cols = spec.columns.map((c, idx) => ({
				column: idx + 1,
				kind: c.role === "actual" ? "result" : "plan",
				role: c.role,
				fiscal_year: c.fiscalYear,
			}));
			const totals = spec.columns.map((c) => ({
				fiscal_year: c.fiscalYear,
				role: c.role,
				income: c.expenses + 500_000,
				expenses: c.expenses,
				result: 500_000,
			}));
			plans11.push({ plan_year: py, document: doc, units: 1, totals });
			const pDir = path.join(api11, "v1/budget", ars11, "plans", String(py));
			await mkdir(path.join(pDir, "lenses"), { recursive: true });
			await mkdir(path.join(pDir, "units"), { recursive: true });
			const unitRef = {
				slug: "produktbudget-11101",
				level: "Produktbudget",
				key: "11101",
				code: "1.1.1",
				name: "Verwaltung",
			};
			await writeFile(
				path.join(api11, "v1/budget", ars11, "plans", `${py}.json`),
				JSON.stringify({
					release: rel11,
					area: area11,
					plan_year: py,
					document: doc,
					units: 1,
					columns: cols,
					totals,
					lenses: ["task"],
				}),
				"utf8",
			);
			await writeFile(
				path.join(pDir, "lenses/task.json"),
				JSON.stringify({
					release: rel11,
					area: area11,
					plan_year: py,
					lens: "task",
					nodes: [
						{
							id: "root",
							parent: null,
							kind: "root",
							label: "Gesamthaushalt",
							code: null,
							unit: null,
							figures: totals,
						},
						{
							id: "area-1",
							parent: "root",
							kind: "area",
							label: "Innere Verwaltung",
							code: "1",
							unit: null,
							figures: totals,
						},
						{
							id: "unit-produktbudget-11101",
							parent: "area-1",
							kind: "unit",
							label: "Verwaltung",
							code: "1.1.1",
							unit: unitRef,
							figures: totals,
						},
					],
				}),
				"utf8",
			);
			await writeFile(
				path.join(pDir, "units/produktbudget-11101.json"),
				JSON.stringify({
					release: rel11,
					area: area11,
					plan_year: py,
					document: doc,
					unit: unitRef,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
							{ id: "unit-produktbudget-11101", kind: "unit", label: "Verwaltung" },
						],
					},
					children: [],
					tables: [
						{
							statement: "result",
							part: 1,
							detailed: false,
							pages: [10],
							check: "exact",
							columns: cols,
							lines: [
								{
									row: 18,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Summe der Aufwendungen",
									page: 10,
									amounts: totals.map((x) => x.expenses),
								},
							],
						},
					],
				}),
				"utf8",
			);
		}
		await writeFile(
			path.join(api11, "v1/budget", `${ars11}.json`),
			JSON.stringify({ release: rel11, area: area11, plans: plans11, years: computeFiscalYears(plans11) }),
			"utf8",
		);
		await writeFile(
			path.join(api11, "v1/budget", ars11, "documents.json"),
			JSON.stringify({ release: rel11, area: area11, documents: docs11 }),
			"utf8",
		);
		await enrichApiDir(api11);
		buildSiteToOutDir(api11, out11);
		const srv11 = await startDistServer(out11);
		try {
			for (const width of [320, 375, 560, 600, 660, 699, 700, 768, 800]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${srv11.origin}/`);
				const report11 = await browser.eval(`(() => {
					const svg = [...document.querySelectorAll("[data-years-chart] svg")].find(
						(s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none",
					);
					if (!svg) return null;
					const sr = svg.getBoundingClientRect();
					const vbW = svg.viewBox?.baseVal?.width || sr.width;
					const scale = vbW > 0 ? sr.width / vbW : 1;
					const texts = [...svg.querySelectorAll("text")]
						.filter((el) => {
							const cs = getComputedStyle(el);
							const r = el.getBoundingClientRect();
							return cs.display !== "none" && r.width > 0 && r.height > 0 && (el.textContent ?? "").trim().length > 0;
						})
						.map((el) => {
							const r = el.getBoundingClientRect();
							const fs = Number.parseFloat(getComputedStyle(el).fontSize);
							return {
								text: (el.textContent ?? "").trim(),
								renderedPx: Number((fs * scale).toFixed(2)),
								l: Number(r.left.toFixed(1)),
								r: Number(r.right.toFixed(1)),
								t: Number(r.top.toFixed(1)),
								b: Number(r.bottom.toFixed(1)),
							};
						});
					const overlaps = [];
					for (let i = 0; i < texts.length; i += 1) {
						for (let j = i + 1; j < texts.length; j += 1) {
							const a = texts[i];
							const b = texts[j];
							if (a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 1 && b.t < a.b - 1) overlaps.push(a.text + " / " + b.text);
						}
					}
					return {
						cls: svg.getAttribute("class") ?? "",
						minPx: Math.min(...texts.map((x) => x.renderedPx)),
						maxPx: Math.max(...texts.map((x) => x.renderedPx)),
						smallTexts: texts.filter((x) => x.renderedPx < 12),
						oversizedNarrow: texts.filter((x) => x.renderedPx > 19),
						overlaps,
						yearTicks: texts.filter((x) => /^\\d{4}$/.test(x.text)).map((x) => Number(x.text)),
					};
				})()`);
				assert.ok(report11, `11-year / @${width}px: expected visible year chart SVG`);
				assert.deepEqual(
					report11.smallTexts,
					[],
					`11-year / @${width}px: chart text rendered below 12 px (min=${report11.minPx}px)`,
				);
				assert.deepEqual(report11.overlaps, [], `11-year / @${width}px: chart text overlaps`);
				if (width < 700) {
					assert.ok(
						report11.cls.includes("-narrow"),
						`11-year / @${width}px: must use narrow SVG (got "${report11.cls}")`,
					);
					assert.deepEqual(
						report11.oversizedNarrow,
						[],
						`11-year / @${width}px: narrow chart text above 19 px (max=${report11.maxPx}px)`,
					);
					assert.deepEqual(
						report11.yearTicks,
						[2016, 2018, 2020, 2022, 2024, 2026],
						`11-year / @${width}px: narrow chart must label every second year plus first and last`,
					);
				} else {
					assert.ok(
						report11.cls.includes("-desktop"),
						`11-year / @${width}px: must use desktop SVG (got "${report11.cls}")`,
					);
					assert.equal(report11.yearTicks.length, 11, `11-year / @${width}px: desktop chart must label all 11 years`);
				}
			}
		} finally {
			await srv11.close();
		}

		// 1c. M1 (review 1): /statistik/ indicator charts at 1280 px keep per-year <title> hover amounts on every present year slot.
		await browser.setViewport(1280, 900);
		await browser.goto(`${srv.origin}/statistik/`);
		const statsTitles = await browser.eval(`(() => {
			const charts = [...document.querySelectorAll("[data-years-chart]")];
			return charts.map((fig, idx) => {
				const svg = [...fig.querySelectorAll("svg")].find((s) => s.getBoundingClientRect().width > 0);
				if (!svg) return { idx, presentCount: 0, missingTitles: ["no visible svg"] };
				const present = [...svg.querySelectorAll('g[data-year-slot][data-year-present="true"]')];
				const missingTitles = present
					.filter((g) => {
						const title = g.querySelector("title")?.textContent?.trim() ?? "";
						return title.length === 0 || !/[0-9]/.test(title);
					})
					.map((g) => g.getAttribute("data-year-slot"));
				return { idx, presentCount: present.length, missingTitles };
			});
		})()`);
		assert.ok(statsTitles.length >= 7, `/statistik/: expected >= 7 year charts, got ${statsTitles.length}`);
		for (const c of statsTitles) {
			assert.ok(c.presentCount > 0, `/statistik/ chart#${c.idx}: expected present year slots`);
			assert.deepEqual(
				c.missingTitles,
				[],
				`/statistik/ chart#${c.idx}: every present year must keep a <title> hover amount`,
			);
		}

		// 1c. L5: narrow SVG year link hrefs match desktop SVG year link hrefs on / and /verlauf/aufgabe/.
		for (const route of ["/", "/verlauf/aufgabe/"]) {
			const html = await readFile(path.join(buildRes.distDir, route.replace(/^\/+/, ""), "index.html"), "utf8");
			const fig = html.match(/<figure\b[^>]*data-years-chart[^>]*>([\s\S]*?)<\/figure>/i)?.[1] ?? "";
			const deskSvg = fig.match(/<svg\b[^>]*years-svg-desktop[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const narrowSvg = fig.match(/<svg\b[^>]*years-svg-narrow[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
			const hrefsOf = (s) => [...s.matchAll(/<a\b[^>]*href="([^"]+)"/gi)].map((m) => m[1]);
			assert.ok(narrowSvg.length > 0, `${route}: expected narrow SVG`);
			assert.deepEqual(
				hrefsOf(narrowSvg),
				hrefsOf(deskSvg),
				`${route}: narrow SVG year link hrefs must match desktop SVG year link hrefs`,
			);
		}

		// 2. Start page carries the amounts of every year shown in a folded table (both DE and EN),
		//    including held-back marks and text matching the chart (L2).
		for (const route of ["/", "/en/"]) {
			const html = await readFile(path.join(buildRes.distDir, route.replace(/^\/+/, ""), "index.html"), "utf8");
			const chartHeldBackYears = [
				...new Set(
					[...html.matchAll(/<g\b[^>]*data-year-slot="(\d{4})"[^>]*data-held-back="true"[^>]*>/gi)].map((m) => m[1]),
				),
			];
			assert.ok(chartHeldBackYears.length >= 1, `${route}: expected at least one held-back year in the overview chart`);
			for (const kind of ["total", "per-capita"]) {
				const fold = html.match(
					new RegExp(`<details\\b([^>]*data-overview-years-details="${kind}"[^>]*)>([\\s\\S]*?)<\\/details>`, "i"),
				);
				assert.ok(fold, `${route}: expected closed <details data-overview-years-details="${kind}"> on start page`);
				assert.doesNotMatch(fold[1], /\bopen\b/i, `${route}: start-page years table fold (${kind}) must start closed`);
				assert.match(fold[2], /<table\b/i, `${route}: start-page years fold (${kind}) must contain a <table>`);
				for (const yr of ["2023", "2024", "2025", "2026"]) {
					assert.ok(fold[2].includes(yr), `${route}: start-page years table (${kind}) must list year ${yr}`);
				}
				assert.match(fold[2], /€/, `${route}: start-page years table (${kind}) must show euro amounts`);
				const rows = [...fold[2].matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) => m[0]);
				for (const yr of chartHeldBackYears) {
					const row = rows.find((r) => new RegExp(`>${yr}<`).test(r));
					assert.ok(row, `${route} (${kind}): expected table row for held-back year ${yr}`);
					assert.match(
						row,
						/data-held-back-mark/i,
						`${route} (${kind}): held-back year ${yr} row must carry data-held-back-mark`,
					);
					assert.match(
						row,
						/class="sr-only"[^>]*>[^<]*[a-zäöü]{4,}/i,
						`${route} (${kind}): held-back year ${yr} row must carry accessible held-back text`,
					);
				}
			}
		}

		// 3. Income and expenditure differ by more than colour on /verlauf/aufgabe/ (bars and legend swatch).
		await browser.setViewport(1280, 900);
		await browser.goto(`${srv.origin}/verlauf/aufgabe/`);
		const incomeDistinction = await browser.eval(`(() => {
			const chart = document.querySelector("[data-years-chart]");
			const incPatternMarks = chart ? chart.querySelectorAll("[data-income-pattern]").length : 0;
			const incSwatch = chart?.querySelector(".leg-swatch.is-income-series");
			const expSwatch = chart?.querySelector(".leg-swatch:not(.is-income-series).is-actual");
			return {
				incPatternMarks,
				incSwatchBgImg: incSwatch ? getComputedStyle(incSwatch).backgroundImage : "none",
				expSwatchBgImg: expSwatch ? getComputedStyle(expSwatch).backgroundImage : "none",
			};
		})()`);
		assert.ok(
			incomeDistinction.incPatternMarks > 0,
			`/verlauf/aufgabe/: income bars must carry a non-colour pattern mark, got ${incomeDistinction.incPatternMarks}`,
		);
		assert.notEqual(
			incomeDistinction.incSwatchBgImg,
			incomeDistinction.expSwatchBgImg,
			`/verlauf/aufgabe/: income and expenditure legend swatches must differ beyond colour (inc=${incomeDistinction.incSwatchBgImg}, exp=${incomeDistinction.expSwatchBgImg})`,
		);
		const investmentLegend = await browser.eval(`(() => {
			const img = (sel) => [...document.querySelectorAll(sel)].map((el) => getComputedStyle(el).backgroundImage);
			return { incoming: img("main .leg-swatch.leg-in.is-actual"), outgoing: img("main .leg-swatch.leg-out.is-actual") };
		})()`);
		assert.ok(investmentLegend.incoming.length > 0, "/verlauf/aufgabe/: expected the investment chart's legend");
		assert.ok(
			investmentLegend.incoming.every((img) => img !== "none"),
			"/verlauf/aufgabe/: the key for hatched incoming bars must be hatched too",
		);
		assert.ok(
			investmentLegend.outgoing.every((img) => img === "none"),
			"/verlauf/aufgabe/: the key for solid outgoing bars must stay solid",
		);
	} finally {
		await browser.close();
		await srv.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 4 (Money flow when selected): only bands fade, never lettering; tooltip stays when hovered and closes on Escape", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"));
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		await browser.setViewport(1280, 900);
		await browser.goto(`${srv.origin}/2026/`);

		// Scroll flow into view and find first desktop band's bar center.
		const target = await browser.eval(`(() => {
			const wrap = document.querySelector("[data-flow-wrap]");
			if (!wrap) return null;
			wrap.scrollIntoView({ block: "center" });
			const svg = wrap.querySelector(".flow-svg-desktop");
			const firstBand = svg?.querySelector("[data-flow-band]");
			const bar = firstBand?.querySelector(".flow-bar") ?? firstBand?.querySelector(".flow-ribbon");
			if (!bar) return null;
			const r = bar.getBoundingClientRect();
			return { x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2), id: firstBand.dataset.flowId };
		})()`);
		assert.ok(target, "/2026/: expected desktop flow band");

		// Move real pointer onto the band to activate selection and open the tooltip.
		await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: target.x, y: target.y });
		await browser.eval(`new Promise((r) => setTimeout(r, 180))`);

		const afterHover = await browser.eval(`(() => {
			const wrap = document.querySelector("[data-flow-wrap]");
			const svg = wrap.querySelector(".flow-svg-desktop");
			const tip = wrap.querySelector("[data-flow-tip]");
			const effOpacity = (el) => {
				let op = 1;
				let cur = el;
				while (cur && cur !== svg) {
					op *= Number.parseFloat(getComputedStyle(cur).opacity || "1");
					cur = cur.parentElement;
				}
				return Number(op.toFixed(3));
			};
			const bands = [...svg.querySelectorAll("[data-flow-band]")];
			const inactive = bands.filter((b) => !b.classList.contains("is-active"));
			const inactiveRibbonOpacities = inactive.map((b) => effOpacity(b.querySelector(".flow-ribbon")));
			const inactiveBarOpacities = inactive.map((b) => effOpacity(b.querySelector(".flow-bar")));
			const allLabelOpacities = [...svg.querySelectorAll(".flow-lbl, .flow-lbl-amt")].map((el) => ({
				text: (el.textContent ?? "").trim().slice(0, 30),
				op: effOpacity(el),
			}));
			const tipRect = tip.getBoundingClientRect();
			return {
				hasActive: wrap.classList.contains("has-active"),
				inactiveCount: inactive.length,
				inactiveRibbonOpacities,
				inactiveBarOpacities,
				fadedLabels: allLabelOpacities.filter((x) => x.op < 0.99),
				tipHidden: tip.hidden,
				tipText: tip.textContent?.trim() ?? "",
				tipPointerEvents: getComputedStyle(tip).pointerEvents,
				tipCenterX: Math.round(tipRect.left + tipRect.width / 2),
				tipCenterY: Math.round(tipRect.top + tipRect.height / 2),
			};
		})()`);

		assert.equal(afterHover.hasActive, true, "hovering a band must set .has-active on flow wrap");
		assert.ok(afterHover.inactiveCount > 0, "expected inactive sibling bands");
		assert.ok(
			afterHover.inactiveRibbonOpacities.every((o) => o < 0.5),
			`inactive ribbons must fade, got ${JSON.stringify(afterHover.inactiveRibbonOpacities)}`,
		);
		assert.ok(
			afterHover.inactiveBarOpacities.every((o) => o < 0.5),
			`inactive bars must fade, got ${JSON.stringify(afterHover.inactiveBarOpacities)}`,
		);
		assert.deepEqual(
			afterHover.fadedLabels,
			[],
			`only bands may fade, never lettering: ${JSON.stringify(afterHover.fadedLabels)}`,
		);
		assert.equal(afterHover.tipHidden, false, "tooltip must be visible after hovering a band");
		assert.ok(afterHover.tipText.length > 0, "tooltip must hold band text");
		assert.notEqual(
			afterHover.tipPointerEvents,
			"none",
			"tooltip must accept pointer events so pointer can rest on it",
		);

		// Move pointer onto the tooltip itself -> tooltip must remain open and readable.
		await browser.send("Input.dispatchMouseEvent", {
			type: "mouseMoved",
			x: afterHover.tipCenterX,
			y: afterHover.tipCenterY,
		});
		await browser.eval(`new Promise((r) => setTimeout(r, 80))`);
		const onTip = await browser.eval(`(() => {
			const wrap = document.querySelector("[data-flow-wrap]");
			const tip = wrap.querySelector("[data-flow-tip]");
			return {
				hasActive: wrap.classList.contains("has-active"),
				tipHidden: tip.hidden,
				tipText: tip.textContent?.trim() ?? "",
			};
		})()`);
		assert.equal(onTip.tipHidden, false, "tooltip must stay open when pointer moves onto it");
		assert.equal(onTip.hasActive, true, "selection must stay active when pointer rests on tooltip");
		assert.equal(onTip.tipText, afterHover.tipText, "tooltip text must remain intact while hovered");

		// Press Escape -> tooltip closes and selection clears, and stays so while the pointer rests: the browser
		// reports the band uncovered by the closed tooltip as hovered although nothing moved.
		await browser.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape" });
		await browser.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape" });
		await browser.eval(`new Promise((r) => setTimeout(r, 350))`);
		const afterEsc = await browser.eval(`(() => {
			const wrap = document.querySelector("[data-flow-wrap]");
			const tip = wrap.querySelector("[data-flow-tip]");
			return {
				hasActive: wrap.classList.contains("has-active"),
				tipHidden: tip.hidden,
			};
		})()`);
		assert.equal(afterEsc.tipHidden, true, "Escape must close the tooltip");
		assert.equal(afterEsc.hasActive, false, "Escape must clear the flow selection");

		// H1: for every desktop a[data-flow-link], approach in steps from the upper left,
		// move 30 px along inside the band, click, and verify the page navigates to that link's href.
		const linkCount = await browser.eval(`document.querySelectorAll(".flow-svg-desktop a[data-flow-link]").length`);
		assert.ok(linkCount >= 4, `/2026/: expected >= 4 desktop a[data-flow-link] bands, got ${linkCount}`);

		for (let i = 0; i < linkCount; i += 1) {
			await browser.goto(`${srv.origin}/2026/`);
			const probe = await browser.eval(`(() => {
				const wrap = document.querySelector("[data-flow-wrap]");
				wrap.scrollIntoView({ block: "center" });
				const link = wrap.querySelectorAll(".flow-svg-desktop a[data-flow-link]")[${i}];
				const href = link.getAttribute("href");
				const r = link.getBoundingClientRect();
				let best = null;
				for (let y = Math.ceil(r.top + 3); y <= Math.floor(r.bottom - 3); y += 3) {
					let runStart = null;
					for (let x = Math.ceil(r.left + 2); x <= Math.floor(r.right - 2); x += 3) {
						const el = document.elementFromPoint(x, y);
						const inside = Boolean(el && el.closest("a[data-flow-link]") === link);
						if (inside) {
							if (runStart === null) runStart = x;
							const runLen = x - runStart;
							if (!best || runLen > best.len) {
								best = { entryX: runStart + 2, clickX: Math.min(x - 2, runStart + 32), y, len: runLen };
							}
						} else {
							runStart = null;
						}
					}
				}
				let clickY = best ? best.y : 0;
				if (best) {
					for (const dy of [8, 6, 4, 2, 0]) {
						const el = document.elementFromPoint(best.clickX, best.y + dy);
						if (el && el.closest("a[data-flow-link]") === link) {
							clickY = best.y + dy;
							break;
						}
					}
				}
				return { href, best: best ? { ...best, clickY } : null };
			})()`);
			assert.ok(
				probe.best && probe.best.len >= 30,
				`a[data-flow-link]#${i} (${probe.href}): expected >= 30 px hit span`,
			);
			const { entryX, clickX, y, clickY } = probe.best;
			const startX = Math.max(2, entryX - 40);
			const startY = Math.max(2, y - 40);
			for (let s = 0; s <= 5; s += 1) {
				const mx = Math.round(startX + ((entryX - startX) * s) / 5);
				const my = Math.round(startY + ((y - startY) * s) / 5);
				await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: mx, y: my });
			}
			// Move 30 px along inside the band in steps, then click.
			for (let s = 1; s <= 4; s += 1) {
				const mx = Math.round(entryX + ((clickX - entryX) * s) / 4);
				const my = Math.round(y + ((clickY - y) * s) / 4);
				await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: mx, y: my });
			}
			await browser.send("Input.dispatchMouseEvent", {
				type: "mousePressed",
				x: clickX,
				y: clickY,
				button: "left",
				clickCount: 1,
			});
			await browser.send("Input.dispatchMouseEvent", {
				type: "mouseReleased",
				x: clickX,
				y: clickY,
				button: "left",
				clickCount: 1,
			});
			// Wait up to 1.5 s for navigation to the link's href.
			let landed = "";
			for (let attempt = 0; attempt < 15; attempt += 1) {
				await new Promise((r) => setTimeout(r, 100));
				landed = await browser.eval("window.location.pathname + window.location.hash");
				if (landed !== "/2026/") break;
			}
			assert.equal(
				landed,
				probe.href,
				`H1: clicking a[data-flow-link]#${i} after upper-left approach + 30 px move must navigate to ${probe.href}, stayed at ${landed}`,
			);
		}

		// Review 1 H1 (viewport visibility): tooltip must be visible inside the viewport for every band
		// at 1280x800 (diagram top at window top) and on touch phones 375x700 & 320x640 (tapped band).
		await browser.setViewport(1280, 800);
		await browser.goto(`${srv.origin}/2026/`);
		await browser.eval(`document.querySelector("[data-flow-stage]").scrollIntoView({ block: "start" })`);
		const desktopBands = await browser.eval(`(() => {
			const wrap = document.querySelector("[data-flow-wrap]");
			const bands = [...wrap.querySelectorAll(".flow-svg-desktop [data-flow-id]")];
			return bands.map((el, idx) => {
				const r = el.getBoundingClientRect();
				for (let y = Math.ceil(r.top + 3); y <= Math.floor(r.bottom - 3); y += 4) {
					for (let x = Math.ceil(r.left + 3); x <= Math.floor(r.right - 3); x += 8) {
						const hit = document.elementFromPoint(x, y);
						if (hit && hit.closest("[data-flow-id]") === el) {
							return { idx, id: el.dataset.flowId, x, y };
						}
					}
				}
				return { idx, id: el.dataset.flowId, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
			});
		})()`);
		assert.ok(desktopBands.length >= 8, `expected >= 8 desktop flow bands/nodes, got ${desktopBands.length}`);

		for (const band of desktopBands) {
			await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: band.x, y: band.y });
			await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);
			const vis = await browser.eval(`(() => {
				const tip = document.querySelector("[data-flow-tip]");
				const stage = document.querySelector("[data-flow-stage]");
				const tr = tip.getBoundingClientRect();
				const sr = stage.getBoundingClientRect();
				return {
					hidden: tip.hidden,
					text: tip.textContent?.trim() ?? "",
					top: Math.round(tr.top),
					bottom: Math.round(tr.bottom),
					left: Math.round(tr.left),
					right: Math.round(tr.right),
					stageBottom: Math.round(sr.bottom),
				};
			})()`);
			assert.equal(vis.hidden, false, `H1 1280x800 band ${band.id}: tooltip must be visible`);
			assert.ok(vis.text.length > 0, `H1 1280x800 band ${band.id}: tooltip must have text`);
			assert.ok(
				vis.top >= 0 && vis.bottom <= 800,
				`H1 1280x800 band ${band.id}: tooltip [${vis.top}, ${vis.bottom}] must stay inside 800 px viewport`,
			);
			assert.ok(
				vis.bottom <= vis.stageBottom + 2,
				`H1 1280x800 band ${band.id}: tooltip bottom (${vis.bottom}) must stay within stage (${vis.stageBottom})`,
			);
		}

		// Touch phone viewport visibility at 375x700 and 320x640.
		for (const [vw, vh] of [
			[375, 700],
			[320, 640],
		]) {
			await browser.setViewport(vw, vh);
			await browser.goto(`${srv.origin}/2026/`);
			const mobCount = await browser.eval(`document.querySelectorAll(".flow-svg-mobile [data-flow-id]").length`);
			assert.ok(mobCount >= 8, `H1 ${vw}x${vh}: expected >= 8 mobile flow bands/nodes, got ${mobCount}`);
			for (let idx = 0; idx < mobCount; idx += 1) {
				const pt = await browser.eval(`(() => {
					const el = document.querySelectorAll(".flow-svg-mobile [data-flow-id]")[${idx}];
					el.scrollIntoView({ block: "center" });
					const r = el.getBoundingClientRect();
					for (let y = Math.ceil(r.top + 2); y <= Math.floor(r.bottom - 2); y += 3) {
						for (let x = Math.ceil(r.left + 2); x <= Math.floor(r.right - 2); x += 6) {
							const hit = document.elementFromPoint(x, y);
							if (hit && hit.closest("[data-flow-id]") === el) {
								return { id: el.dataset.flowId, x, y };
							}
						}
					}
					return { id: el.dataset.flowId, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
				})()`);
				await browser.send("Input.dispatchTouchEvent", {
					type: "touchStart",
					touchPoints: [{ x: pt.x, y: pt.y, id: 1 }],
				});
				await browser.send("Input.dispatchTouchEvent", { type: "touchEnd", touchPoints: [] });
				await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);
				const vis = await browser.eval(`(() => {
					const tip = document.querySelector("[data-flow-tip]");
					const tr = tip.getBoundingClientRect();
					return { hidden: tip.hidden, top: Math.round(tr.top), bottom: Math.round(tr.bottom), text: tip.textContent?.trim() ?? "" };
				})()`);
				assert.equal(vis.hidden, false, `H1 ${vw}x${vh} touch band ${pt.id}: tooltip must open`);
				assert.ok(
					vis.top >= 0 && vis.bottom <= vh,
					`H1 ${vw}x${vh} touch band ${pt.id}: tooltip [${vis.top}, ${vis.bottom}] must stay inside ${vh} px viewport`,
				);
				// Escape to clear before testing the next band so tapping the same/next band is fresh.
				await browser.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape" });
				await browser.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape" });
			}
		}

		// Review 1 H2 (WCAG 1.4.13 Hoverable): moving pointer in 6 px steps along a straight line
		// from every desktop band to the tooltip centre must keep the exact same tooltip text open.
		for (const [vw, vh] of [
			[1280, 800],
			[1280, 900],
			[768, 900],
		]) {
			await browser.setViewport(vw, vh);
			await browser.goto(`${srv.origin}/2026/`);
			await browser.eval(`document.querySelector("[data-flow-stage]").scrollIntoView({ block: "center" })`);
			const bands = await browser.eval(`(() => {
				const wrap = document.querySelector("[data-flow-wrap]");
				return [...wrap.querySelectorAll(".flow-svg-desktop [data-flow-id]")].map((el) => {
					const r = el.getBoundingClientRect();
					for (let y = Math.ceil(r.top + 3); y <= Math.floor(r.bottom - 3); y += 4) {
						for (let x = Math.ceil(r.left + 3); x <= Math.floor(r.right - 3); x += 8) {
							const hit = document.elementFromPoint(x, y);
							if (hit && hit.closest("[data-flow-id]") === el) {
								return { id: el.dataset.flowId, x, y };
							}
						}
					}
					return { id: el.dataset.flowId, x: Math.round(r.left + r.width / 2), y: Math.round(r.top + r.height / 2) };
				});
			})()`);
			assert.ok(bands.length >= 8, `H2 ${vw}x${vh}: expected >= 8 bands`);

			for (const band of bands) {
				// Clear any prior hover first by moving outside wrap.
				await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 2, y: 2 });
				await browser.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape" });
				await browser.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape" });
				// Hover band.
				await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: band.x, y: band.y });
				await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);
				const initial = await browser.eval(`(() => {
					const tip = document.querySelector("[data-flow-tip]");
					const tr = tip.getBoundingClientRect();
					return {
						hidden: tip.hidden,
						text: tip.textContent?.trim() ?? "",
						tx: Math.round(tr.left + tr.width / 2),
						ty: Math.round(tr.top + tr.height / 2),
					};
				})()`);
				assert.equal(initial.hidden, false, `H2 ${vw}x${vh} band ${band.id}: tooltip must open on hover`);
				assert.ok(initial.text.length > 0, `H2 ${vw}x${vh} band ${band.id}: tooltip must have text`);

				// Step in 6 px increments along a straight line from (band.x, band.y) to (tx, ty).
				const dist = Math.hypot(initial.tx - band.x, initial.ty - band.y);
				const steps = Math.max(2, Math.ceil(dist / 6));
				for (let s = 1; s <= steps; s += 1) {
					const mx = Math.round(band.x + ((initial.tx - band.x) * s) / steps);
					const my = Math.round(band.y + ((initial.ty - band.y) * s) / steps);
					await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: mx, y: my });
				}
				const arrived = await browser.eval(`(() => {
					const wrap = document.querySelector("[data-flow-wrap]");
					const tip = document.querySelector("[data-flow-tip]");
					return {
						hasActive: wrap.classList.contains("has-active"),
						hidden: tip.hidden,
						text: tip.textContent?.trim() ?? "",
					};
				})()`);
				assert.equal(
					arrived.hidden,
					false,
					`H2 ${vw}x${vh} band ${band.id}: tooltip closed during 6 px pointer travel from (${band.x},${band.y}) to (${initial.tx},${initial.ty})`,
				);
				assert.equal(
					arrived.text,
					initial.text,
					`H2 ${vw}x${vh} band ${band.id}: tooltip text changed during 6 px pointer travel`,
				);
			}

			// Resting on another band describes that band: travel towards the tooltip must not
			// leave the amount of the band the pointer came from standing. One window size: 20 pairs take seconds.
			if (vw !== 1280 || vh !== 900) continue;
			let rested = 0;
			for (const [i, from] of bands.entries()) {
				for (const to of [bands[i - 1], bands[i + 1]]) {
					if (!to || to.id === from.id) continue;
					await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: 2, y: 2 });
					await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: from.x, y: from.y });
					const steps = Math.max(2, Math.ceil(Math.hypot(to.x - from.x, to.y - from.y) / 12));
					for (let s = 1; s <= steps; s += 1) {
						const mx = Math.round(from.x + ((to.x - from.x) * s) / steps);
						const my = Math.round(from.y + ((to.y - from.y) * s) / steps);
						await browser.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: mx, y: my });
					}
					const rest = await browser.eval(`new Promise((done) => setTimeout(() => {
						const tip = document.querySelector("[data-flow-tip]");
						const hit = document.elementFromPoint(${to.x}, ${to.y})?.closest("[data-flow-id]");
						const active = [...document.querySelectorAll(".flow-svg-desktop [data-flow-id].is-active")];
						done({
							under: hit?.dataset.flowId ?? null,
							expected: hit?.dataset.flowDetail?.trim() ?? "",
							text: tip.hidden ? "" : tip.textContent.trim(),
							marked: active.some((el) => el.dataset.flowId === hit?.dataset.flowId),
						});
					}, 350))`);
					// The tooltip itself may cover the target; then nothing else is under the pointer.
					if (rest.under !== to.id) continue;
					rested += 1;
					const where = `${vw}x${vh} from ${from.id} to ${to.id}`;
					assert.equal(rest.text, rest.expected, `${where}: tooltip must describe the band the pointer rests on`);
					assert.ok(rest.marked, `${where}: the band the pointer rests on must be highlighted`);
				}
			}
			assert.ok(rested >= 8, `${vw}x${vh}: expected >= 8 pairs of bands to rest on, got ${rested}`);
		}
	} finally {
		await browser.close();
		await srv.close();
	}
});

test("Req 5 (Printing): printing opens folded notes on supplements, corrections and scope (not only tables) and restores state afterwards", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"));
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		await browser.setViewport(1280, 900);

		// 1. /2026/ has folded supplement entry notice ([data-supplement-entry-fold]) and scope note ([data-ring-basis-details]).
		await browser.goto(`${srv.origin}/2026/`);
		await browser.send("Emulation.setEmulatedMedia", { media: "print" });
		await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);
		const yearPrint = await browser.eval(`(() => {
			const checkFold = (sel, childSel) => {
				const d = document.querySelector(sel);
				if (!d) return null;
				const child = d.querySelector(childSel);
				return {
					open: d.open,
					height: Math.round(d.getBoundingClientRect().height),
					visible: child ? child.checkVisibility({ contentVisibilityAuto: true }) : false,
					hasPrintOpen: d.hasAttribute("data-print-expand"),
				};
			};
			return {
				suppFold: checkFold("[data-supplement-entry-fold]", ".supplement-fold-body"),
				ringBasis: checkFold("[data-ring-basis-details]", ".ring-basis-note"),
				termNotes: checkFold("details.term-notes", "dl"),
			};
		})()`);
		await browser.send("Emulation.setEmulatedMedia", { media: "screen" });

		assert.ok(yearPrint.suppFold, "/2026/: expected [data-supplement-entry-fold]");
		assert.equal(
			yearPrint.suppFold.visible,
			true,
			"/2026/: folded supplement note must be visible in print without script",
		);
		assert.ok(yearPrint.ringBasis, "/2026/: expected [data-ring-basis-details]");
		assert.equal(
			yearPrint.ringBasis.visible,
			true,
			"/2026/: folded 'what counts here' note must be visible in print without script",
		);
		if (yearPrint.termNotes) {
			assert.equal(yearPrint.termNotes.visible, false, "/2026/: glossary .term-notes stays closed in print");
		}

		// Fallback JS beforeprint/afterprint must open both table folds AND note folds, then restore exact prior state.
		const fallback = await browser.eval(`(() => {
			const origSupports = CSS.supports.bind(CSS);
			CSS.supports = () => false;
			const supp = document.querySelector("[data-supplement-entry-fold]");
			const ringBasis = document.querySelector("[data-ring-basis-details]");
			const terms = document.querySelector("details.term-notes");
			const wasOpen = ringBasis.open;
			window.dispatchEvent(new Event("beforeprint"));
			window.dispatchEvent(new Event("beforeprint"));
			const during = {
				suppOpen: supp.open,
				ringBasisOpen: ringBasis.open,
				termsClosed: terms ? !terms.open : true,
			};
			window.dispatchEvent(new Event("afterprint"));
			const after = {
				suppRestored: !supp.open,
				ringBasisRestored: ringBasis.open === wasOpen,
			};
			CSS.supports = origSupports;
			return { during, after };
		})()`);
		assert.equal(fallback.during.suppOpen, true, "/2026/: beforeprint must open folded supplement note");
		assert.equal(fallback.during.ringBasisOpen, true, "/2026/: beforeprint must open folded scope note");
		assert.equal(fallback.during.termsClosed, true, "/2026/: beforeprint must leave glossary closed");
		assert.equal(fallback.after.suppRestored, true, "/2026/: afterprint must close supplement note again");
		assert.equal(fallback.after.ringBasisRestored, true, "/2026/: afterprint must restore scope note state");

		// 2. /daten/ has folded document correction/held-back notes ([data-doc-detail-fold]).
		await browser.goto(`${srv.origin}/daten/`);
		await browser.send("Emulation.setEmulatedMedia", { media: "print" });
		await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);
		const dataPrint = await browser.eval(`(() => {
			const folds = [...document.querySelectorAll("[data-doc-detail-fold]")];
			return folds.map((d) => ({
				height: Math.round(d.getBoundingClientRect().height),
				visible: Boolean(d.querySelector(".doc-detail-body")?.checkVisibility({ contentVisibilityAuto: true })),
			}));
		})()`);
		await browser.send("Emulation.setEmulatedMedia", { media: "screen" });
		assert.ok(dataPrint.length >= 1, "/daten/: expected at least one [data-doc-detail-fold]");
		assert.ok(
			dataPrint.every((f) => f.visible),
			`/daten/: every folded document correction/held-back note must print, got ${JSON.stringify(dataPrint)}`,
		);
	} finally {
		await browser.close();
		await srv.close();
	}
});

test("Req 6 (Large text spacing, WCAG 1.4.12): at 320 px nothing overlaps or is cut on / and on a topic page", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req6-"));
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

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureRoot, "population/api"),
		FINANZSTATISTIK_API_DIR: path.join(fixtureRoot, "finanzstatistik/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		await browser.setViewport(320, 900);
		for (const route of ["/", "/2026/themen/sicherheit/", "/2024/themen/sicherheit/"]) {
			await browser.goto(`${srv.origin}${route}`);

			const audit = await browser.eval(`(() => {
				const style = document.createElement("style");
				style.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
				document.head.appendChild(style);
				return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => {
					const vw = document.documentElement.clientWidth;
					const sw = document.documentElement.scrollWidth;
					const overlaps = [];
					const clipped = [];
					const rectOf = (el) => {
						const r = el.getBoundingClientRect();
						return { l: r.left, r: r.right, t: r.top, b: r.bottom, w: r.width, h: r.height };
					};
					const rectsOverlap = (a, b) =>
						a.w > 0 && b.w > 0 && a.h > 0 && b.h > 0 && a.l < b.r - 1 && b.l < a.r - 1 && a.t < b.b - 1 && b.t < a.b - 1;

					// 1. Check sibling overlaps in key header/card/list containers.
					const pairChecks = [
						[".brand-cluster", ".brand", ".phone-actions"],
						[".header-context", ".plan-years", ".header-basis"],
						[".card-fig", "dt", ".card-amount, .card-missing"],
						[".card-fig", ".card-original", ".card-per-capita"],
						[".areas-head", "h2", ".areas-year-link"],
						[".card-head", ".card-heading", ".card-year-link"],
						[".bar-row", ".bar-label", ".bar-values"],
						[".fig-card", "dt", ".fig-amount, .fig-missing"],
					];
					for (const [parentSel, selA, selB] of pairChecks) {
						for (const parent of document.querySelectorAll(parentSel)) {
							const a = parent.querySelector(selA);
							const b = parent.querySelector(selB);
							if (!a || !b) continue;
							const ra = rectOf(a);
							const rb = rectOf(b);
							if (rectsOverlap(ra, rb)) {
								overlaps.push(parentSel + ": " + (a.textContent ?? "").trim().slice(0, 28) + " / " + (b.textContent ?? "").trim().slice(0, 28));
							}
						}
					}

					// 2. Check clipping in fixed-height or overflow-hidden containers and viewport edge spillover.
					const checkEls = document.querySelectorAll(
						".brand-cluster, .header-context, .header-basis, .overview-card, .card-fig, .areas-head, .bar-row, .fig-card, .stats-home-card, .source-box, .supplement-notice"
					);
					for (const el of checkEls) {
						const cs = getComputedStyle(el);
						const r = el.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						if (r.right > vw + 2) {
							clipped.push("right-edge(" + el.className + "): right=" + Math.round(r.right) + " > " + vw);
						}
						if ((cs.overflowX === "hidden" || cs.overflowX === "clip") && el.scrollWidth > el.clientWidth + 2) {
							clipped.push("overflowX(" + el.className + "): " + el.scrollWidth + " > " + el.clientWidth);
						}
						if ((cs.overflowY === "hidden" || cs.overflowY === "clip") && el.scrollHeight > el.clientHeight + 2) {
							clipped.push("overflowY(" + el.className + "): " + el.scrollHeight + " > " + el.clientHeight);
						}
					}

					// Check header-context does not clip its children vertically (e.g. fixed max-height: 3rem).
					const hc = document.querySelector(".header-context");
					if (hc) {
						const hcr = hc.getBoundingClientRect();
						for (const child of hc.children) {
							const cr = child.getBoundingClientRect();
							if (cr.height > 0 && (cr.bottom > hcr.bottom + 2 || cr.top < hcr.top - 2 || cr.right > vw + 2)) {
								clipped.push("header-context child(" + child.className + "): bottom=" + Math.round(cr.bottom) + "/" + Math.round(hcr.bottom) + " right=" + Math.round(cr.right));
							}
						}
					}

					resolve({ vw, sw, overlaps, clipped });
				})));
			})()`);

			assert.ok(
				audit.sw <= audit.vw,
				`${route} @320px WCAG 1.4.12: horizontal overflow (scrollWidth=${audit.sw} > clientWidth=${audit.vw})`,
			);
			assert.deepEqual(audit.overlaps, [], `${route} @320px WCAG 1.4.12: overlapping elements`);
			assert.deepEqual(audit.clipped, [], `${route} @320px WCAG 1.4.12: clipped or overflowing elements`);
		}

		// M2: normal 375 px layout on / must not wrap .card-year-link onto 2 lines or drop .bar-values below .bar-label.
		await browser.setViewport(375, 900);
		await browser.goto(`${srv.origin}/`);
		const normal375 = await browser.eval(`(() => {
			const yearLinks = [...document.querySelectorAll(".overview-card .card-year-link")].map((a) => {
				const range = document.createRange();
				range.selectNodeContents(a);
				const lineBoxes = [...range.getClientRects()].filter((r) => r.width > 1 && r.height > 1);
				const tops = [];
				for (const box of lineBoxes) {
					if (!tops.some((t) => Math.abs(t - box.top) < 4)) tops.push(box.top);
				}
				return { text: a.textContent?.trim() ?? "", lines: tops.length, height: Math.round(a.getBoundingClientRect().height) };
			});
			const areaRows = [...document.querySelectorAll(".areas-section .bar-row")].map((row) => {
				const label = row.querySelector(".bar-label");
				const vals = row.querySelector(".bar-values");
				const lr = label.getBoundingClientRect();
				const vr = vals.getBoundingClientRect();
				return {
					label: label.textContent?.trim() ?? "",
					valsBesideLabel: vr.left >= lr.right - 2 && vr.top < lr.bottom - 1 && vr.bottom > lr.top + 1,
					lr: { l: Math.round(lr.left), r: Math.round(lr.right), t: Math.round(lr.top), b: Math.round(lr.bottom) },
					vr: { l: Math.round(vr.left), r: Math.round(vr.right), t: Math.round(vr.top), b: Math.round(vr.bottom) },
				};
			});
			return { yearLinks, areaRows };
		})()`);
		assert.ok(normal375.yearLinks.length >= 2, "/ @375px: expected at least 2 .card-year-link elements");
		assert.deepEqual(
			normal375.yearLinks.filter((l) => l.lines !== 1),
			[],
			"/ @375px normal spacing: every .card-year-link must render on a single line",
		);
		assert.ok(normal375.areaRows.length >= 2, "/ @375px: expected at least 2 area rows");
		assert.deepEqual(
			normal375.areaRows.filter((r) => !r.valsBesideLabel),
			[],
			"/ @375px normal spacing: every area row's amount must stay beside its label",
		);
	} finally {
		await browser.close();
		await srv.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 7 (Forced colours): one shared forced-colors block puts chart lettering in system colours and keeps swatches and areas coloured with an edge", async (t) => {
	// 1. Static check: exactly one @media (forced-colors: active) block across src/, inside chart-colours.css.
	const { readdir } = await import("node:fs/promises");
	const walk = async (dir) => {
		const out = [];
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) out.push(...(await walk(full)));
			else if (/\.(?:css|astro|svelte)$/i.test(entry.name)) out.push(full);
		}
		return out;
	};
	const srcFiles = await walk(path.join(pkgRoot, "src"));
	const matches = [];
	for (const file of srcFiles) {
		const content = await readFile(file, "utf8");
		const count = (content.match(/@media[^{]*forced-colors\s*:\s*active/gi) ?? []).length;
		if (count > 0) matches.push({ file: path.relative(pkgRoot, file), count });
	}
	assert.deepEqual(
		matches,
		[{ file: "src/styles/chart-colours.css", count: 1 }],
		`expected exactly one shared @media (forced-colors: active) block in src/styles/chart-colours.css, got ${JSON.stringify(matches)}`,
	);

	// 1b. L3: every class selector inside @media (forced-colors: active) must exist in src/.
	const chartColoursCss = await readFile(path.join(pkgRoot, "src/styles/chart-colours.css"), "utf8");
	const forcedBlock = chartColoursCss.slice(chartColoursCss.indexOf("@media (forced-colors: active)"));
	const otherSrcCorpus = (
		await Promise.all(srcFiles.filter((f) => !f.endsWith("chart-colours.css")).map((f) => readFile(f, "utf8")))
	).join("\n");
	const forcedClasses = [...new Set([...forcedBlock.matchAll(/\.([a-zA-Z0-9_-]+)/g)].map((m) => m[1]))];
	const missingClasses = forcedClasses.filter(
		(cls) => !new RegExp(`(?<![a-zA-Z0-9_-])${cls}(?![a-zA-Z0-9_-])`).test(otherSrcCorpus),
	);
	assert.deepEqual(missingClasses, [], `forced-colors block in chart-colours.css must not name nonexistent classes`);

	// 2. Runtime Chromium check comparing normal mode against forced-colors: active across 9 kinds of page.
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req7-"));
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

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureRoot, "population/api"),
		FINANZSTATISTIK_API_DIR: path.join(fixtureRoot, "finanzstatistik/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	const forcedRoutes = [
		"/",
		"/2026/",
		"/2024/",
		"/2026/aufgabe/area-1/",
		"/2026/einheit/produktbudget-11101/",
		"/2026/themen/sicherheit/",
		"/2026/investitionen/",
		"/2026/nachtrag/",
		"/verlauf/aufgabe/",
		"/statistik/",
	];

	try {
		await browser.setViewport(1280, 900);

		let totalBridgeBars = 0;
		let totalHollow = 0;
		let totalAxes = 0;
		let totalCheckedMarks = 0;
		for (const route of forcedRoutes) {
			// Step A: load in normal mode and tag every visible coloured HTML mark and SVG area mark.
			await browser.send("Emulation.setEmulatedMedia", {
				features: [
					{ name: "forced-colors", value: "none" },
					{ name: "prefers-color-scheme", value: "light" },
				],
			});
			await browser.goto(`${srv.origin}${route}`);

			const normalCount = await browser.eval(`(() => {
				const parseRgb = (str) => {
					const m = str && str.match(/rgba?\\((\\d+),\\s*(\\d+),\\s*(\\d+)(?:,\\s*([\\d.]+))?\\)/);
					if (!m) return null;
					return { r: Number(m[1]), g: Number(m[2]), b: Number(m[3]), a: m[4] === undefined ? 1 : Number(m[4]) };
				};
				const isChromatic = (rgb) => {
					if (!rgb || rgb.a < 0.05) return false;
					return Math.max(rgb.r, rgb.g, rgb.b) - Math.min(rgb.r, rgb.g, rgb.b) >= 15;
				};
				const main = document.querySelector("main");
				if (!main) return { htmlMarks: 0, svgMarks: 0 };

				let htmlMarks = 0;
				for (const el of main.querySelectorAll("*")) {
					if (el.closest("svg") || el.tagName === "SVG") continue;
					const r = el.getBoundingClientRect();
					if (r.width <= 0 || r.height <= 0) continue;
					const cs = getComputedStyle(el);
					if (cs.visibility === "hidden" || cs.display === "none") continue;
					// Identify decorative/data colour marks (swatches, dots, inline bars, small empty coloured boxes):
					// exclude large containers, interactive controls, and text badges that have visible text content.
					const hasText = (el.textContent ?? "").trim().length > 0;
					if (hasText) continue;
					const cls = typeof el.className === "string" ? el.className : "";
					const bg = parseRgb(cs.backgroundColor);
					const hasBgImg = cs.backgroundImage && cs.backgroundImage !== "none";
					const isKnownMark =
						/\\b(?:[a-z-]*swatch|bar-mark|leg-dot|leg-accounts-dot|leg-plan-dot|leg-hollow|bar-dots|bar-stripes|leg-expense-tasks)\\b/.test(
							cls,
						);
					const isSmallColouredBox = r.width <= 48 && r.height <= 48 && (isChromatic(bg) || hasBgImg);
					if (isKnownMark || isSmallColouredBox) {
						el.setAttribute("data-fc-normal-mark", "1");
						htmlMarks += 1;
					}
				}

				let svgMarks = 0;
				for (const el of main.querySelectorAll("svg path, svg rect, svg circle, svg polygon")) {
					const svg = el.closest("svg");
					if (!svg || getComputedStyle(svg).display === "none") continue;
					const r = el.getBoundingClientRect();
					if (r.width <= 0 || r.height <= 0) continue;
					const cls = el.getAttribute("class") ?? "";
					if (/\\b(?:year-hit|flow-hit|ring-hit|bar-track|bridge-track|chart-grid|chart-axis)\\b/.test(cls)) continue;
					const cs = getComputedStyle(el);
					const fill = parseRgb(cs.fill);
					const isKnownSvgArea =
						/(?:^|\\s)(?:ring-seg|ring-hl|ring-rest|bar-fill|year-bar|iy-bar|inv-bar|bar-inc|bar-exp|flow-ribbon|flow-bar|flow-middle-bar|flow-middle-box|flow-middle-surplus|bridge-bar|step-marker|history-marker)(?:\\s|$)/.test(
							cls,
						);
					if (isKnownSvgArea || isChromatic(fill)) {
						el.setAttribute("data-fc-normal-svg", "1");
						svgMarks += 1;
					}
				}
				return { htmlMarks, svgMarks };
			})()`);

			// Step B: switch the SAME live page to forced-colors: active (dark high-contrast) and compare every tagged mark.
			await browser.send("Emulation.setEmulatedMedia", {
				features: [
					{ name: "forced-colors", value: "active" },
					{ name: "prefers-color-scheme", value: "dark" },
				],
			});
			await browser.eval(`new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)))`);

			const res = await browser.eval(`(() => {
				const probeP = document.createElement("p");
				probeP.style.color = "CanvasText";
				const probeA = document.createElement("a");
				probeA.href = "#";
				probeA.style.color = "LinkText";
				const probeCanvas = document.createElement("div");
				probeCanvas.style.backgroundColor = "Canvas";
				document.body.append(probeP, probeA, probeCanvas);
				const canvasText = getComputedStyle(probeP).color;
				const linkText = getComputedStyle(probeA).color;
				const canvasBg = getComputedStyle(probeCanvas).backgroundColor;
				probeP.remove();
				probeA.remove();
				probeCanvas.remove();

				const badTexts = [];
				for (const svg of document.querySelectorAll("main svg")) {
					const sr = svg.getBoundingClientRect();
					if (sr.width <= 0 || sr.height <= 0 || getComputedStyle(svg).display === "none") continue;
					for (const tx of svg.querySelectorAll("text")) {
						if (!(tx.textContent ?? "").trim()) continue;
						const fill = getComputedStyle(tx).fill;
						if (fill !== canvasText && fill !== linkText) {
							badTexts.push({ cls: tx.getAttribute("class"), fill, text: tx.textContent.trim().slice(0, 24) });
						}
					}
				}

				const badSwatches = [];
				let swatchCount = 0;
				for (const sw of document.querySelectorAll("[data-fc-normal-mark='1']")) {
					const r = sw.getBoundingClientRect();
					if (r.width <= 0 || r.height <= 0) continue;
					swatchCount += 1;
					const cs = getComputedStyle(sw);
					const hasEdge =
						(cs.borderTopStyle !== "none" && Number.parseFloat(cs.borderTopWidth) >= 1) ||
						(cs.outlineStyle !== "none" && Number.parseFloat(cs.outlineWidth) >= 1);
					const vanished = cs.backgroundColor === canvasBg && cs.backgroundImage === "none" && !hasEdge;
					if (cs.forcedColorAdjust !== "none" || !hasEdge || vanished) {
						badSwatches.push({
							tag: sw.tagName.toLowerCase(),
							cls: sw.className,
							fca: cs.forcedColorAdjust,
							bg: cs.backgroundColor,
							border: cs.borderTopWidth + " " + cs.borderTopStyle,
							outline: cs.outlineWidth + " " + cs.outlineStyle,
						});
					}
				}

				const badAreas = [];
				let areaCount = 0;
				let bridgeBarCount = 0;
				let hollowCount = 0;
				for (const area of document.querySelectorAll("[data-fc-normal-svg='1']")) {
					const r = area.getBoundingClientRect();
					if (r.width <= 0 || r.height <= 0) continue;
					areaCount += 1;
					if (area.classList.contains("bridge-bar")) bridgeBarCount += 1;
					const cs = getComputedStyle(area);
					const hasStroke = cs.stroke && cs.stroke !== "none" && Number.parseFloat(cs.strokeWidth) >= 1;
					// A hollow bar carries its series colour in the stroke alone.
					const lostColour = cs.fill === "none" && cs.stroke === canvasText;
					if (cs.fill === "none") hollowCount += 1;
					if (cs.forcedColorAdjust !== "none" || !hasStroke || lostColour) {
						badAreas.push({
							tag: area.tagName.toLowerCase(),
							cls: area.getAttribute("class"),
							fca: cs.forcedColorAdjust,
							stroke: cs.stroke,
							strokeW: cs.strokeWidth,
						});
					}
				}

				const badAxes = [];
				let axisCount = 0;
				for (const ln of document.querySelectorAll("main svg .chart-axis, main svg .census-break-line")) {
					const r = ln.getBoundingClientRect();
					if (r.width <= 0 && r.height <= 0) continue;
					const svg = ln.closest("svg");
					if (!svg || getComputedStyle(svg).display === "none") continue;
					axisCount += 1;
					const stroke = getComputedStyle(ln).stroke;
					if (stroke !== canvasText) {
						badAxes.push({ cls: ln.getAttribute("class"), stroke, expected: canvasText });
					}
				}

				return { canvasText, linkText, badTexts, swatchCount, badSwatches, areaCount, bridgeBarCount, hollowCount, badAreas, axisCount, badAxes };
			})()`);

			totalBridgeBars += res.bridgeBarCount;
			totalHollow += res.hollowCount;
			totalAxes += res.axisCount;
			totalCheckedMarks += res.swatchCount + res.areaCount;
			assert.ok(
				normalCount.htmlMarks + normalCount.svgMarks > 0,
				`${route}: expected at least one visible coloured mark in normal mode`,
			);
			assert.deepEqual(
				res.badTexts,
				[],
				`${route}: chart SVG text must use system CanvasText (${res.canvasText}) or LinkText (${res.linkText})`,
			);
			assert.deepEqual(
				res.badSwatches,
				[],
				`${route}: every coloured HTML mark/swatch from normal mode must keep forced-color-adjust: none and a visible edge under forced colours`,
			);
			assert.deepEqual(
				res.badAreas,
				[],
				`${route}: every coloured SVG area/marker from normal mode must keep forced-color-adjust: none and a visible stroke edge under forced colours`,
			);
			assert.deepEqual(
				res.badAxes,
				[],
				`${route}: .chart-axis and .census-break-line must use system CanvasText (${res.canvasText}) under forced colours`,
			);
		}
		assert.ok(
			totalCheckedMarks >= 40,
			`expected >= 40 coloured marks checked across 9 page kinds, got ${totalCheckedMarks}`,
		);
		assert.ok(totalHollow > 0, "expected at least one visible hollow bar tested under forced colours");
		assert.ok(totalBridgeBars > 0, "expected at least one visible .bridge-bar tested under forced colours");
		assert.ok(
			totalAxes > 0,
			"expected at least one visible .chart-axis / .census-break-line tested under forced colours",
		);
	} finally {
		await browser.close();
		await srv.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 8 (Feedback link): footer of every DE and EN page carries 'Fehler oder Hürde melden' / 'Report an error or barrier' pointing to externalLinks.feedback", async () => {
	const { externalLinks, urlHost } = await import("../src/i18n/routes.ts");
	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"));
	const { readdir } = await import("node:fs/promises");

	const walkHtml = async (dir, prefix = "") => {
		const out = [];
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) out.push(...(await walkHtml(full, rel)));
			else if (entry.name.endsWith(".html")) out.push(rel);
		}
		return out;
	};

	const htmlFiles = await walkHtml(buildRes.distDir);
	const expectedByLocale = {
		de: {
			href: externalLinks.feedback.de,
			text: `Fehler oder Hürde melden (${urlHost(externalLinks.feedback.de)})`,
		},
		en: {
			href: externalLinks.feedback.en,
			text: `Report an error or barrier (${urlHost(externalLinks.feedback.en)})`,
		},
	};

	let checkedPages = 0;
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(buildRes.distDir, rel), "utf8");
		if (!html.includes('id="footer-nav"')) continue;
		checkedPages += 1;
		const locale = rel.startsWith("en/") ? "en" : "de";
		const projectList = html.match(/<ul\b[^>]*aria-labelledby="foot-project"[^>]*>([\s\S]*?)<\/ul>/i);
		assert.ok(projectList, `${rel}: missing foot-project list`);
		const anchors = [...projectList[1].matchAll(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => ({
			href: m[1],
			text: m[2]
				.replace(/<[^>]+>/g, "")
				.replace(/\s+/g, " ")
				.trim(),
		}));
		const exp = expectedByLocale[locale];
		assert.ok(
			anchors.some((a) => a.href === exp.href && a.text === exp.text),
			`${rel}: foot-project must contain "${exp.text}" -> ${exp.href} (got ${JSON.stringify(anchors)})`,
		);
	}
	assert.ok(checkedPages > 50, `expected > 50 layout pages checked, got ${checkedPages}`);
});

test("Req 9 (375 px blemishes on 2026 expense topic page): no lone '·' separator line in source/supplement links, and figure-card label never squeezes into a narrow column", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-err-req9-"));
	const topicsToml = path.join(tmpBase, "topics.toml");
	await writeFile(
		topicsToml,
		`[[topics]]
id = "sicherheit"
name_de = "Baden und Schwimmen"
name_en = "Swimming and lakes"
measure = "expenses"
codes = ["1.2"]
`,
		"utf8",
	);

	const buildRes = buildSiteCached(path.join(fixtureRoot, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureRoot, "population/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const srv = await startDistServer(buildRes.distDir);
	const browser = await launchCdpBrowser(chromeBin);

	try {
		for (const width of [375, 320]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${srv.origin}/2026/themen/sicherheit/`);

			const res = await browser.eval(`(() => {
				// 9a: check for any lone or line-edge "·" separator inside source/supplement link rows,
				//     and verify the link rows themselves use wrapping flex layout with gap and non-overlapping links (L5).
				const badDots = [];
				const rowLayoutIssues = [];
				let checkedLinkRows = 0;
				const rowSelectors = ".source-method, .source-supplements, .supplement-links, .compare-supplement-links";
				for (const container of document.querySelectorAll(rowSelectors)) {
					const cs = getComputedStyle(container);
					const links = [...container.querySelectorAll("a")].map((a) => ({
						text: a.textContent?.trim() ?? "",
						r: a.getBoundingClientRect(),
					}));
					if (links.length >= 2) {
						checkedLinkRows += 1;
						const colGap = Number.parseFloat(cs.columnGap) || 0;
						if (cs.display !== "flex" || cs.flexWrap !== "wrap" || colGap <= 0) {
							rowLayoutIssues.push({
								cls: container.className,
								display: cs.display,
								flexWrap: cs.flexWrap,
								columnGap: cs.columnGap,
							});
						}
						for (let i = 0; i < links.length; i += 1) {
							for (let j = i + 1; j < links.length; j += 1) {
								const a = links[i].r;
								const b = links[j].r;
								if (a.left < b.right - 1 && b.left < a.right - 1 && a.top < b.bottom - 1 && b.top < a.bottom - 1) {
									rowLayoutIssues.push({ cls: container.className, overlap: [links[i].text, links[j].text] });
								}
							}
						}
					}
					const linkRects = links.map((l) => l.r);
					const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
					let node;
					while ((node = walker.nextNode())) {
						if ((node.textContent ?? "").trim() !== "·") continue;
						const range = document.createRange();
						range.selectNodeContents(node);
						const r = range.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						const midY = r.top + r.height / 2;
						const onLineLeft = linkRects.some((lr) => lr.width > 0 && midY >= lr.top - 2 && midY <= lr.bottom + 2 && lr.right <= r.left + 4);
						const onLineRight = linkRects.some((lr) => lr.width > 0 && midY >= lr.top - 2 && midY <= lr.bottom + 2 && lr.left >= r.right - 4);
						if (!onLineLeft || !onLineRight) {
							badDots.push({
								container: container.className,
								dotRect: { l: Math.round(r.left), t: Math.round(r.top), w: Math.round(r.width) },
								onLineLeft,
								onLineRight,
							});
						}
					}
				}

				// 9b: check every TotalsStrip figure card's <dt> width and line count.
				const cards = [...document.querySelectorAll("[data-totals-strip] .fig-card")].map((card) => {
					const dt = card.querySelector("dt");
					const cr = card.getBoundingClientRect();
					const dr = dt ? dt.getBoundingClientRect() : null;
					const lh = dt ? Number.parseFloat(getComputedStyle(dt).lineHeight) : 16;
					return {
						text: dt ? dt.textContent.replace(/\\s+/g, " ").trim() : "",
						cardW: Math.round(cr.width),
						dtW: dr ? Math.round(dr.width) : 0,
						dtLines: dr && lh > 0 ? Math.round(dr.height / lh) : 0,
					};
				});

				return { badDots, checkedLinkRows, rowLayoutIssues, cards };
			})()`);

			assert.ok(
				res.checkedLinkRows >= 1,
				`/2026/themen/sicherheit/ @${width}px: expected at least one multi-link source/supplement row`,
			);
			assert.deepEqual(
				res.rowLayoutIssues,
				[],
				`/2026/themen/sicherheit/ @${width}px: source/supplement link rows must wrap with flex gap and zero link overlap`,
			);
			assert.deepEqual(
				res.badDots,
				[],
				`/2026/themen/sicherheit/ @${width}px: no '·' separator may stand alone or dangle at a line break between source links`,
			);
			assert.ok(res.cards.length >= 2, `/2026/themen/sicherheit/ @${width}px: expected figure cards`);
			for (const c of res.cards) {
				assert.ok(
					c.dtW >= 150,
					`/2026/themen/sicherheit/ @${width}px: figure-card label "${c.text}" squeezed into ${c.dtW}px (lines=${c.dtLines}, cardW=${c.cardW})`,
				);
				assert.ok(
					c.dtLines <= 2,
					`/2026/themen/sicherheit/ @${width}px: figure-card label "${c.text}" wrapped into ${c.dtLines} lines (dtW=${c.dtW}px)`,
				);
			}
		}
	} finally {
		await browser.close();
		await srv.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
