// Built-site and browser layout tests for hh-ui-leftovers (Brief items 3, 4, 5, 6 and open findings).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { startStaticServer } from "../scripts/check-llms-urls.mjs";
import { buildHtaccessRules } from "../scripts/live-build.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const financeStatsApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

let tmpDir = "";
let distDir = "";
let server = null;
let browser = null;
let chromeBin = null;

before(async () => {
	tmpDir = await mkdtemp(path.join(os.tmpdir(), "hh-ui-leftovers-"));
	distDir = path.join(tmpDir, "dist");
	buildSiteToOutDir(fixtureApiRoot, distDir, {
		BEVOELKERUNG_API_DIR: popApiRoot,
		FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
	});
	chromeBin = findHeadlessChrome();
	if (chromeBin) {
		server = await startDistServer(distDir);
		browser = await launchCdpBrowser(chromeBin);
	}
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpDir) await rm(tmpDir, { recursive: true, force: true });
});

test("Brief 3 (browser): punctuation immediately after a Term popover never starts a new line", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	await browser.setViewport(1280, 900);
	const routesToCheck = [
		"/2024/einheit/produktbudget-11101/",
		"/2024/aufgabe/area-1/",
		"/en/2024/unit/produktbudget-11101/",
	];

	for (const route of routesToCheck) {
		await browser.goto(`${server.origin}${route}`);
		const failures = await browser.eval(`(() => {
			const bad = [];
			const inlineTerms = [...document.querySelectorAll(".term-inline")];
			for (const ti of inlineTerms) {
				const parent = ti.closest("p, li, dt, dd, td, th, figcaption");
				if (!parent) continue;
				const trig = ti.querySelector(".term-trigger");
				if (!trig || getComputedStyle(trig).display === "none") continue;
				// Check both attached .term-punct (in .term-punct-wrap) and any immediately following text node starting with closing punctuation.
				const punctHost = ti.closest(".term-punct-wrap") ?? ti;
				const internalPunct = punctHost.querySelectorAll(".term-punct");
				const trailingInternal = [...internalPunct].filter((el) => {
					const txt = (el.textContent || "").trim();
					return /^[.,;:!?)\\]“”"]/.test(txt);
				});
				const nextNode = punctHost.nextSibling;
				const hasExternalTrailingPunct =
					nextNode &&
					nextNode.nodeType === Node.TEXT_NODE &&
					/^[.,;:!?)\\]“”"]/.test(nextNode.textContent || "");

				if (trailingInternal.length === 0 && !hasExternalTrailingPunct) continue;

				// Sweep the container width across realistic line-wrap boundaries and verify punctuation stays on the button's last line.
				const origWidth = parent.style.width;
				const origFlex = parent.style.flex;
				const origMaxWidth = parent.style.maxWidth;
				const naturalW = Math.max(220, Math.min(720, Math.round(parent.getBoundingClientRect().width)));
				for (let w = Math.max(220, naturalW - 260); w <= naturalW + 40; w += 3) {
					parent.style.width = w + "px";
					parent.style.maxWidth = w + "px";
					parent.style.flex = "none";
					const trigRects = [...trig.getClientRects()];
					if (trigRects.length === 0) continue;
					const lastTrig = trigRects[trigRects.length - 1];

					for (const el of trailingInternal) {
						const r = el.getBoundingClientRect();
						if (r.width > 0 && r.left < lastTrig.right - 5) {
							bad.push({ route: location.pathname, term: ti.dataset.term, w, punct: el.textContent, kind: "internal" });
							break;
						}
					}
					if (hasExternalTrailingPunct) {
						const range = document.createRange();
						range.setStart(nextNode, 0);
						range.setEnd(nextNode, 1);
						const r = range.getBoundingClientRect();
						if (r.width > 0 && r.left < lastTrig.right - 5) {
							bad.push({ route: location.pathname, term: ti.dataset.term, w, punct: (nextNode.textContent || "").slice(0, 3), kind: "external" });
							break;
						}
					}
					if (bad.length >= 3) break;
				}
				parent.style.width = origWidth;
				parent.style.flex = origFlex;
				parent.style.maxWidth = origMaxWidth;
				if (bad.length >= 3) break;
			}
			return bad;
		})()`);
		assert.deepEqual(failures, [], `${route}: punctuation broke onto a new line after Term popover`);
	}
});

test("Brief 4 (browser): long ring labels fit cleanly from 320 to 1280 px without premature cuts or collisions", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	// Build a temporary copy of the fixture with long department and colliding area names
	// (mirroring real names like "Sachbereich 3 – Bauen und Umwelt" and "Allgemeine Finanzwirtschaft").
	const longApiDir = path.join(tmpDir, "long-names-api");
	const longDistDir = path.join(tmpDir, "long-names-dist");
	await cp(fixtureApiRoot, longApiDir, { recursive: true });

	const taskPath = path.join(longApiDir, "v1/budget/999990000000/plans/2026/lenses/task.json");
	const taskData = JSON.parse(await readFile(taskPath, "utf8"));
	const renameMap = new Map([
		["area-1", "Allgemeine Finanzwirtschaft"],
		["area-2", "Sachbereich 3 – Bauen und Umwelt"],
		[
			"group-1-1",
			"Unterhaltung und Erneuerung kommunaler Gemeindestraßen im Ortsteil Malkwitz einschließlich aller Brücken und Durchlässe",
		],
		[
			"group-1-2",
			"Unterhaltung und Erneuerung kommunaler Gemeindestraßen im Ortsteil Kreuzfeld einschließlich aller Brücken und Durchlässe",
		],
	]);
	for (const node of taskData.nodes) {
		const next = renameMap.get(node.id);
		if (next) {
			node.label = next;
			if (node.name) node.name = next;
		}
	}
	await writeFile(taskPath, JSON.stringify(taskData));

	// Add a curated topic with colliding long part labels so Brief 4 is measured on a topic chart too.
	const topicsPath = path.join(longApiDir, "v1/budget/999990000000/topics.json");
	const topicsData = JSON.parse(await readFile(topicsPath, "utf8"));
	topicsData.topics = [
		{
			id: "strassen-test",
			name_de: "Gemeindestraßen und Brücken",
			name_en: "Municipal roads and bridges",
			description_de: "Unterhaltung der Gemeindestraßen.",
			description_en: "Maintenance of municipal roads.",
			measure: "expenses",
			featured: true,
			synonyms_de: [],
			synonyms_en: [],
			codes: ["1.1", "1.2"],
			unit_names: [],
			link_development: false,
			items: [],
			items_group_rest: false,
			has_any_planning: false,
			has_part_count_variation: false,
			has_composition_change: false,
			core_series: null,
			items_course: null,
			years: [
				{
					fiscal_year: 2026,
					has_page: true,
					is_missing: false,
					missing_reason: null,
					amount_eur: 2_000_000,
					own_income_eur: 200_000,
					subsidy_eur: 1_800_000,
					unit_total_eur: 2_000_000,
					figure_kind: "plan",
					covered_node_ids: ["group-1-1", "group-1-2"],
					leaf_unit_slugs: ["produktbudget-11101", "produktbudget-12101"],
					parts: [
						{
							id: "group-1-1",
							kind: "group",
							label: renameMap.get("group-1-1"),
							code: "1.1",
							slug: null,
							expenses_eur: 1_200_000,
							income_eur: 120_000,
						},
						{
							id: "group-1-2",
							kind: "group",
							label: renameMap.get("group-1-2"),
							code: "1.2",
							slug: null,
							expenses_eur: 800_000,
							income_eur: 80_000,
						},
					],
					accounts: null,
				},
			],
		},
	];
	await writeFile(topicsPath, JSON.stringify(topicsData));

	buildSiteToOutDir(longApiDir, longDistDir, {
		BEVOELKERUNG_API_DIR: popApiRoot,
		FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
	});

	const longServer = await startDistServer(longDistDir);
	try {
		const routesToMeasure = ["/2026/", "/2026/aufgabe/area-1/", "/2026/themen/strassen-test/"];
		const widths = [320, 375, 480, 640, 768, 960, 1024, 1280];

		for (const route of routesToMeasure) {
			await browser.goto(`${longServer.origin}${route}`);
			for (const w of widths) {
				await browser.setViewport(w, 900);
				const report = await browser.eval(`(() => {
					const overflow = Math.max(0, Math.round(document.documentElement.scrollWidth - document.documentElement.clientWidth));
					const svgs = [...document.querySelectorAll(".ring-svg")].filter((s) => {
						const r = s.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && getComputedStyle(s).display !== "none";
					});
					const issues = [];
					const visibleFullLabels = [];
					for (const svg of svgs) {
						const svgRect = svg.getBoundingClientRect();
						const texts = [...svg.querySelectorAll("text[data-ring-label]")];
						const rects = [];
						for (const el of texts) {
							const r = el.getBoundingClientRect();
							if (r.width === 0 || r.height === 0) continue;
							if (r.left < svgRect.left - 2 || r.right > svgRect.right + 2 || r.top < svgRect.top - 2 || r.bottom > svgRect.bottom + 2) {
								issues.push({ kind: "clip", text: el.textContent?.trim(), r: { left: r.left, right: r.right }, svg: { left: svgRect.left, right: svgRect.right } });
							}
							for (const prev of rects) {
								const overlapX = Math.min(r.right, prev.r.right) - Math.max(r.left, prev.r.left);
								const overlapY = Math.min(r.bottom, prev.r.bottom) - Math.max(r.top, prev.r.top);
								if (overlapX > 2 && overlapY > 2) {
									issues.push({ kind: "overlap", a: prev.text, b: el.textContent?.trim() });
								}
							}
							rects.push({ r, text: el.textContent?.trim() });
							if (el.dataset.ringLabel === "full") {
								const nameSpans = [...el.querySelectorAll("tspan.ring-label-name")].map((s) => s.textContent?.trim()).filter(Boolean);
								if (nameSpans.length > 0) visibleFullLabels.push(nameSpans.join(" "));
							}
						}
					}
					return { overflow, issues, visibleFullLabels };
				})()`);
				assert.equal(report.overflow, 0, `${route} @ ${w}px: horizontal overflow ${report.overflow}px`);
				assert.deepEqual(report.issues, [], `${route} @ ${w}px: ring label clip/overlap`);
				if (w >= 960) {
					assert.equal(
						new Set(report.visibleFullLabels).size,
						report.visibleFullLabels.length,
						`${route} @ ${w}px: ring labels collided: ${JSON.stringify(report.visibleFullLabels)}`,
					);
					if (route === "/2026/") {
						assert.ok(
							report.visibleFullLabels.some((l) => l === "Allgemeine Finanzwirtschaft"),
							`${route} @ ${w}px: Allgemeine Finanzwirtschaft must stay uncut, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
						assert.ok(
							report.visibleFullLabels.some((l) => l === "Sachbereich 3 – Bauen und Umwelt"),
							`${route} @ ${w}px: Sachbereich 3 – Bauen und Umwelt must stay uncut, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
					}
					if (route === "/2026/aufgabe/area-1/" || route === "/2026/themen/strassen-test/") {
						assert.ok(
							report.visibleFullLabels.some((l) => l.includes("Malkwitz")),
							`${route} @ ${w}px: distinguishing part Malkwitz must stay visible, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
						assert.ok(
							report.visibleFullLabels.some((l) => l.includes("Kreuzfeld")),
							`${route} @ ${w}px: distinguishing part Kreuzfeld must stay visible, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
					}
				}
			}
		}
	} finally {
		await longServer.close();
	}
});

test("Brief 5 (browser): at 375 px no middot separator stands alone on a line and figure card labels never crush into a narrow column", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	// Build a temporary copy of fixture-taxes with two curated topics:
	// 1) an items topic whose accounts come from two units (two source links in .topic-provenance),
	// 2) an expense topic whose TotalsStrip carries "Zuschuss der Gemeinde · 2026, geplant".
	const topicApiDir = path.join(tmpDir, "topic-wrap-api");
	const topicDistDir = path.join(tmpDir, "topic-wrap-dist");
	await cp(taxesApiRoot, topicApiDir, { recursive: true });

	const topicsPath = path.join(topicApiDir, "v1/budget/999990000000/topics.json");
	const topicsJson = JSON.parse(await readFile(topicsPath, "utf8"));
	topicsJson.topics = [
		{
			id: "abgaben-test",
			name_de: "Abgaben und Umlagen",
			name_en: "Levies and contributions",
			description_de: "Laufende Abgaben an Kreis und Land.",
			description_en: "Ongoing levies to county and state.",
			measure: "expenses",
			featured: true,
			synonyms_de: [],
			synonyms_en: [],
			codes: [],
			unit_names: [],
			link_development: false,
			items: ["531100", "531200"],
			items_group_rest: false,
			has_any_planning: false,
			has_part_count_variation: false,
			has_composition_change: false,
			core_series: null,
			items_course: null,
			years: [
				{
					fiscal_year: 2026,
					is_planning: false,
					is_missing: false,
					in_course: false,
					has_page: true,
					source_plan_year: 2026,
					source_role: "plan",
					supplement: null,
					best_basis: "plan",
					missing_reason_kind: null,
					missing_reason_plan_year: null,
					missing_reason_supplement: null,
					restated_from_plan_year: null,
					amount_eur: 2_400_000,
					original_amount_eur: null,
					own_income_eur: null,
					subsidy_eur: null,
					actual_eur: null,
					planned_eur: 2_400_000,
					planning_eur: null,
					actual_own_income_eur: null,
					actual_subsidy_eur: null,
					planned_own_income_eur: null,
					planned_subsidy_eur: null,
					interest_paid_eur: null,
					interest_income_eur: null,
					net_interest_eur: null,
					unit_total_eur: 2_400_000,
					figure_kind: "planned",
					part_count: 2,
					covered_node_ids: [],
					leaf_unit_slugs: ["produktbudget-61100", "produktbudget-61200"],
					composition_changed: false,
					added_parts: [],
					removed_parts: [],
					parts: [
						{
							id: "unit-produktbudget-61100",
							kind: "unit",
							label: "Allgemeine Finanzwirtschaft",
							code: "6.1.1",
							slug: "produktbudget-61100",
							expenses_eur: 1_900_000,
							income_eur: 0,
						},
						{
							id: "unit-produktbudget-61200",
							kind: "unit",
							label: "Sonstige allgemeine Finanzwirtschaft",
							code: "6.1.2",
							slug: "produktbudget-61200",
							expenses_eur: 500_000,
							income_eur: 0,
						},
					],
					accounts: {
						mode: "items",
						total_eur: 2_400_000,
						original_total_eur: null,
						cut_to_zero_by_supplement: false,
						dropped_supplement_number: null,
						dropped_original_items: [],
						dropped_rows: [],
						has_tax_overview_filled_rows: false,
						tax_overview_source: null,
						entries: [
							{
								id: "acc-1",
								item: "531100",
								label: "Kreisumlage",
								display_label: "Kreisumlage",
								label_truncated: false,
								amount_eur: 1_900_000,
								is_other_group: false,
								grouped_count: 1,
								is_row_fallback: false,
							},
							{
								id: "acc-2",
								item: "531200",
								label: "Gewerbesteuerumlage",
								display_label: "Gewerbesteuerumlage",
								label_truncated: false,
								amount_eur: 500_000,
								is_other_group: false,
								grouped_count: 1,
								is_row_fallback: false,
							},
						],
						sources: [
							{
								slug: "produktbudget-61100",
								code: "6.1.1",
								name: "Allgemeine Finanzwirtschaft, Steuern und allgemeine Zuweisungen",
								pages: [],
								has_null_page: false,
							},
							{
								slug: "produktbudget-61200",
								code: "6.1.2",
								name: "Sonstige allgemeine Finanzwirtschaft und allgemeine Umlagen",
								pages: [105, 106],
								has_null_page: false,
							},
						],
					},
				},
			],
		},
		{
			id: "kitas-test",
			name_de: "Kitas und Betreuung",
			name_en: "Daycare",
			description_de: "Laufende Kosten der Kinderbetreuung.",
			description_en: "Ongoing daycare expenses.",
			measure: "expenses",
			featured: true,
			synonyms_de: [],
			synonyms_en: [],
			codes: ["2.1.1"],
			unit_names: [],
			link_development: false,
			items: [],
			items_group_rest: false,
			has_any_planning: false,
			has_part_count_variation: false,
			has_composition_change: false,
			core_series: null,
			items_course: null,
			years: [
				{
					fiscal_year: 2026,
					is_planning: false,
					is_missing: false,
					in_course: false,
					has_page: true,
					source_plan_year: 2026,
					source_role: "plan",
					supplement: null,
					best_basis: "plan",
					missing_reason_kind: null,
					missing_reason_plan_year: null,
					missing_reason_supplement: null,
					restated_from_plan_year: null,
					amount_eur: 4_200_000,
					original_amount_eur: null,
					own_income_eur: 4_200_000,
					subsidy_eur: 0,
					actual_eur: null,
					planned_eur: 4_200_000,
					planning_eur: null,
					actual_own_income_eur: null,
					actual_subsidy_eur: null,
					planned_own_income_eur: 4_200_000,
					planned_subsidy_eur: 0,
					interest_paid_eur: null,
					interest_income_eur: null,
					net_interest_eur: null,
					unit_total_eur: 4_200_000,
					figure_kind: "planned",
					part_count: 1,
					covered_node_ids: ["unit-produktbudget-21101"],
					leaf_unit_slugs: ["produktbudget-21101"],
					composition_changed: false,
					added_parts: [],
					removed_parts: [],
					parts: [
						{
							id: "unit-produktbudget-21101",
							kind: "unit",
							label: "Grundschule",
							code: "2.1.1.01",
							slug: "produktbudget-21101",
							expenses_eur: 4_200_000,
							income_eur: 4_200_000,
						},
					],
					accounts: null,
				},
			],
		},
	];
	await writeFile(topicsPath, JSON.stringify(topicsJson));

	buildSiteToOutDir(topicApiDir, topicDistDir, {
		BEVOELKERUNG_API_DIR: popApiRoot,
		FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
	});

	const topicServer = await startDistServer(topicDistDir);
	try {
		await browser.setViewport(375, 812);

		// 1. Two-source topic page: no lone "·" separator on its own line at 375 px or across any narrow width (220-360 px).
		await browser.goto(`${topicServer.origin}/2026/themen/abgaben-test/`);
		await browser.setViewport(375, 812);
		const loneSeps = await browser.eval(`(() => {
			const bad = [];
			const findLoneSepsIn = (el) => {
				const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
				let node;
				while ((node = walker.nextNode())) {
					const text = node.textContent || "";
					for (let idx = text.indexOf("·"); idx !== -1; idx = text.indexOf("·", idx + 1)) {
						const sepRange = document.createRange();
						sepRange.setStart(node, idx);
						sepRange.setEnd(node, idx + 1);
						const sepRect = sepRange.getBoundingClientRect();
						if (sepRect.width === 0 || sepRect.height === 0) continue;
						const block = node.parentElement?.closest("p, li, dt, dd, div, h1, h2, h3, summary") || el;
						const bw = document.createTreeWalker(block, NodeFilter.SHOW_TEXT);
						let sameLineOther = false;
						let other;
						while ((other = bw.nextNode())) {
							const t = other.textContent || "";
							for (let j = 0; j < t.length; j += 1) {
								if (/\\s|·/.test(t[j])) continue;
								const r = document.createRange();
								r.setStart(other, j);
								r.setEnd(other, j + 1);
								const rect = r.getBoundingClientRect();
								if (rect.width === 0 || rect.height === 0) continue;
								const midSep = (sepRect.top + sepRect.bottom) / 2;
								if (midSep >= rect.top - 4 && midSep <= rect.bottom + 4) {
									sameLineOther = true;
									break;
								}
							}
							if (sameLineOther) break;
						}
						if (!sameLineOther) {
							return { blockText: block.textContent?.trim().slice(0, 120), sepTop: Math.round(sepRect.top) };
						}
					}
				}
				return null;
			};
			const mainHit = findLoneSepsIn(document.querySelector("main") || document.body);
			if (mainHit) bad.push({ w: 375, ...mainHit });
			const prov = document.querySelector("[data-topic-provenance]");
			const hasProv = Boolean(prov);
			if (prov) {
				const origW = prov.style.width;
				for (let w = 220; w <= 360; w += 4) {
					prov.style.width = w + "px";
					const hit = findLoneSepsIn(prov);
					if (hit) {
						bad.push({ w, ...hit });
						break;
					}
				}
				prov.style.width = origW;
			}
			return { hasProv, bad };
		})()`);
		assert.equal(loneSeps.hasProv, true, "expected [data-topic-provenance] on two-source topic page");
		assert.deepEqual(loneSeps.bad, [], "no middot separator may stand alone on a line on a two-source topic page");

		// 2. Expense topic page: figure card dt ("Zuschuss der Gemeinde · 2026, geplant") must not crush into a narrow column.
		await browser.setViewport(375, 812);
		await browser.goto(`${topicServer.origin}/2026/themen/kitas-test/`);
		const cardCheck = await browser.eval(`(() => {
			const card = document.querySelector(".fig-card[data-totals-item='result']");
			if (!card) return null;
			const dt = card.querySelector("dt");
			const dtRect = dt.getBoundingClientRect();
			const cardRect = card.getBoundingClientRect();
			const range = document.createRange();
			range.selectNodeContents(dt);
			return {
				dtText: dt.textContent?.trim(),
				dtW: Math.round(dtRect.width),
				cardW: Math.round(cardRect.width),
				dtLines: range.getClientRects().length,
			};
		})()`);
		assert.ok(cardCheck, "expected subsidy figure card on topic page");
		assert.ok(
			cardCheck.dtW >= 220,
			`subsidy figure card dt must not wrap into a narrow column at 375 px (got dtW=${cardCheck.dtW}px, lines=${cardCheck.dtLines}, text="${cardCheck.dtText}")`,
		);
		assert.equal(
			cardCheck.dtLines,
			1,
			`subsidy figure card dt "${cardCheck.dtText}" should sit cleanly on 1 line at 375 px (got ${cardCheck.dtLines})`,
		);
	} finally {
		await topicServer.close();
	}
});

test("Brief 6 & hh-ui-years L1 (browser): wrapped per-resident panel titles do not clip at 320 px WCAG 1.4.12 and /statistik/ narrow charts keep >= 4 year labels", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const WCAG_SPACING_CSS =
		"* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";

	// 1. Brief 6: /verlauf/ at 320 px with WCAG 1.4.12 text spacing renders "Je Einwohnerin und Einwohner" without clipping or overlap.
	await browser.setViewport(320, 812);
	await browser.goto(`${server.origin}/verlauf/`);
	const verlaufCheck = await browser.eval(`(() => {
		const style = document.createElement("style");
		style.textContent = ${JSON.stringify(WCAG_SPACING_CSS)};
		document.head.appendChild(style);
		const found = [];
		const issues = [];
		for (const svg of document.querySelectorAll(".history-svg-narrow")) {
			const svgRect = svg.getBoundingClientRect();
			if (svgRect.width === 0 || svgRect.height === 0) continue;
			for (const pt of svg.querySelectorAll("text.panel-title")) {
				const txt = (pt.textContent || "").replace(/\\s+/g, " ").trim();
				found.push(txt);
				const r = pt.getBoundingClientRect();
				if (r.left < svgRect.left - 1 || r.right > svgRect.right + 1 || r.top < svgRect.top - 1) {
					issues.push({ kind: "clip", txt, left: Math.round(r.left), right: Math.round(r.right), svgRight: Math.round(svgRect.right) });
				}
				const panel = pt.closest(".history-panel");
				if (panel) {
					for (const other of panel.querySelectorAll("text.y-tick, text.history-break-label, text.history-gap-label")) {
						const or = other.getBoundingClientRect();
						if (or.width === 0 || or.height === 0) continue;
						const ox = Math.min(r.right, or.right) - Math.max(r.left, or.left);
						const oy = Math.min(r.bottom, or.bottom) - Math.max(r.top, or.top);
						if (ox > 1 && oy > 1) {
							issues.push({ kind: "overlap", txt, other: other.textContent?.trim() });
						}
					}
				}
			}
		}
		return { found, issues };
	})()`);
	assert.ok(
		verlaufCheck.found.some((txt) => txt.includes("Je Einwohnerin") && txt.includes("und Einwohner")),
		`expected "Je Einwohnerin und Einwohner" panel title on /verlauf/, got ${JSON.stringify(verlaufCheck.found)}`,
	);
	assert.equal(
		verlaufCheck.found.some((txt) => txt.includes("Einwohner/in")),
		false,
		"slashed Einwohner/in must not appear on /verlauf/",
	);
	assert.deepEqual(verlaufCheck.issues, [], "wrapped panel titles must not clip or overlap at 320 px WCAG 1.4.12");

	// 2. hh-ui-years L1: /statistik/ long-series charts (>12 years) show >= 4 year labels at 320 px (WCAG 1.4.12) and 699 px with zero overlap.
	for (const [w, withSpacing] of [
		[320, true],
		[699, false],
	]) {
		await browser.setViewport(w, 900);
		await browser.goto(`${server.origin}/statistik/`);
		const statsCheck = await browser.eval(`(() => {
			if (${withSpacing}) {
				const style = document.createElement("style");
				style.textContent = ${JSON.stringify(WCAG_SPACING_CSS)};
				document.head.appendChild(style);
			}
			const longCharts = [];
			const overlaps = [];
			for (const scroll of document.querySelectorAll(".chart-scroll")) {
				const svg = scroll.querySelector(".years-svg-narrow");
				if (!svg) continue;
				const svgRect = svg.getBoundingClientRect();
				if (svgRect.width === 0 || svgRect.height === 0) continue;
				const slotCount = scroll.querySelectorAll(".years-svg-desktop [data-year-slot]").length;
				if (slotCount <= 12) continue;
				const ticks = [...svg.querySelectorAll("text.year-tick")];
				const tickRects = ticks.map((el) => ({ txt: el.textContent?.trim(), r: el.getBoundingClientRect() }));
				longCharts.push({ bars: slotCount, tickCount: ticks.length, ticks: tickRects.map((t) => t.txt) });
				for (let i = 1; i < tickRects.length; i += 1) {
					const a = tickRects[i - 1];
					const b = tickRects[i];
					if (a.r.right > b.r.left - 1) {
						overlaps.push({ a: a.txt, b: b.txt, aRight: Math.round(a.r.right), bLeft: Math.round(b.r.left) });
					}
				}
			}
			return { longCharts, overlaps };
		})()`);
		assert.ok(
			statsCheck.longCharts.length > 0,
			`/statistik/ @ ${w}px: expected at least one long-series (>12 years) narrow chart`,
		);
		assert.deepEqual(statsCheck.overlaps, [], `/statistik/ @ ${w}px: narrow year ticks must not overlap`);
		for (const c of statsCheck.longCharts) {
			assert.ok(
				c.tickCount >= 4,
				`/statistik/ @ ${w}px: long-series chart (${c.bars} years) should show >= 4 year labels, got ${c.tickCount} (${JSON.stringify(c.ticks)})`,
			);
		}
	}
});

test("hh-ui-notices L1 & hh-questions-2 F4 (browser): /en/glossary/ has zero overflow at 320 px WCAG 1.4.12 and EN directory shortcuts tag German names with lang=de", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const WCAG_SPACING_CSS =
		"* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";

	await browser.setViewport(320, 812);
	await browser.goto(`${server.origin}/en/glossary/`);
	const overflow = await browser.eval(`(() => {
		const style = document.createElement("style");
		style.textContent = ${JSON.stringify(WCAG_SPACING_CSS)};
		document.head.appendChild(style);
		return Math.max(0, Math.round(document.documentElement.scrollWidth - document.documentElement.clientWidth));
	})()`);
	assert.equal(overflow, 0, `/en/glossary/ @ 320px WCAG 1.4.12 must not overflow horizontally (got ${overflow}px)`);

	// hh-questions-2 F4 & Review 1 L1: build a fixture whose [questions] resolves German unit/group names
	// ("Steuerung und Service", "Gremien und Verwaltung") and assert EVERY occurrence inside EN directory
	// shortcuts (.dir-topic-desc) sits inside a [lang="de"] span (fails if lang="de" is removed from Directory.astro).
	const qTmp = await mkdtemp(path.join(os.tmpdir(), "hh-dir-lang-de-"));
	let qServer = null;
	try {
		const qApi = path.join(qTmp, "api");
		await cp(fixtureApiRoot, qApi, { recursive: true });
		const topicsPath = path.join(qApi, "v1/budget/999990000000/topics.json");
		const topicsPayload = JSON.parse(await readFile(topicsPath, "utf8"));
		topicsPayload.question_targets = [
			{
				slot: "administration",
				codes: ["1.1"],
				years: [{ fiscal_year: 2026, top_node_id: "group-1-1", top_unit_id: "unit-produktbudget-11101" }],
			},
			{
				slot: "council",
				codes: ["1.1.1"],
				years: [
					{ fiscal_year: 2026, top_node_id: "unit-produktbudget-11101", top_unit_id: "unit-produktbudget-11101" },
				],
			},
		];
		await writeFile(topicsPath, JSON.stringify(topicsPayload, null, 2), "utf8");
		const baseInst = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
		const qInst = path.join(qTmp, "instance.toml");
		await writeFile(
			qInst,
			`${baseInst}\n[questions]\nadministration = { codes = ["1.1"] }\ncouncil = { codes = ["1.1.1"] }\n`,
			"utf8",
		);
		const qDist = path.join(qTmp, "dist");
		buildSiteToOutDir(qApi, qDist, {
			HAUSHALT_INSTANCE_FILE: qInst,
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
		});
		qServer = await startDistServer(qDist);
		await browser.goto(`${qServer.origin}/en/2026/index/`);
		const shortcutCheck = await browser.eval(`(() => {
			const rows = [...document.querySelectorAll("[data-directory-question-row]")];
			return rows.map((r) => {
				const desc = r.querySelector(".dir-topic-desc");
				const fullText = desc?.textContent?.trim() ?? "";
				const deSpans = [...(desc?.querySelectorAll('[lang="de"]') ?? [])].map((s) => s.textContent?.trim() ?? "");
				// Remove text inside [lang="de"] to verify no German unit/group name leaks untagged.
				const clone = desc?.cloneNode(true);
				if (clone) {
					for (const el of clone.querySelectorAll('[lang="de"]')) el.remove();
				}
				const untaggedText = clone?.textContent?.trim() ?? "";
				return {
					id: r.getAttribute("data-directory-question-row"),
					fullText,
					deSpans,
					untaggedText,
				};
			});
		})()`);
		const adminRow = shortcutCheck.find((r) => r.id === "verwaltung-personal");
		assert.ok(adminRow, `L1: expected verwaltung-personal shortcut row, got ${JSON.stringify(shortcutCheck)}`);
		for (const germanName of ["Steuerung und Service", "Gremien und Verwaltung"]) {
			assert.ok(
				adminRow.deSpans.some((s) => s.includes(germanName)),
				`L1: "${germanName}" must sit inside .dir-topic-desc [lang="de"], got deSpans=${JSON.stringify(adminRow.deSpans)}`,
			);
			assert.equal(
				adminRow.untaggedText.includes(germanName),
				false,
				`L1: "${germanName}" must not appear outside [lang="de"] in EN directory shortcut: "${adminRow.untaggedText}"`,
			);
		}
	} finally {
		if (qServer) await qServer.close();
		await rm(qTmp, { recursive: true, force: true });
	}
});

function rawHttpGet(baseUrl, rawPath) {
	const u = new URL(baseUrl);
	return new Promise((resolve, reject) => {
		const req = http.request(
			{
				hostname: u.hostname,
				port: Number(u.port),
				method: "GET",
				path: rawPath,
			},
			(res) => {
				const chunks = [];
				res.on("data", (c) => chunks.push(c));
				res.on("end", () =>
					resolve({
						status: res.statusCode ?? 0,
						headers: res.headers,
						body: Buffer.concat(chunks).toString("utf8"),
					}),
				);
			},
		);
		req.on("error", reject);
		req.end();
	});
}

test("hh-web-latest F1 & F2 (servers): startDistServer and startStaticServer pass raw req.url, handle alternate /aktuell/ spellings and 404 no-cache", async () => {
	const srvTmp = await mkdtemp(path.join(os.tmpdir(), "hh-web-latest-srv-"));
	try {
		const releaseDir = path.join(srvTmp, "daten", "2026-01-15.1");
		await mkdir(releaseDir, { recursive: true });
		await writeFile(path.join(releaseDir, "manifest.json"), '{"ok":true}\n', "utf8");
		await writeFile(path.join(srvTmp, "404.html"), "<!doctype html><title>404</title>\n", "utf8");

		const generated = buildHtaccessRules({
			host: "haushalt.malenter.de",
			scriptHashes: [],
			rootMachineFiles: ["llms.txt"],
			releaseLabels: { budget: "2026-01-15.1" },
		});
		const fullHtaccess = `ErrorDocument 404 /404.html\n\n${generated}`;
		await writeFile(path.join(srvTmp, ".htaccess"), fullHtaccess, "utf8");

		for (const [name, startFn] of [
			["startDistServer", () => startDistServer(srvTmp)],
			["startStaticServer", () => startStaticServer(srvTmp)],
		]) {
			const srv = await startFn();
			const baseUrl = srv.origin ?? srv.baseUrl;
			try {
				for (const rawPath of [
					"/daten/aktuell/manifest.json",
					"/daten//aktuell/manifest.json",
					"//daten/aktuell/manifest.json",
					"/daten/%61ktuell/manifest.json",
				]) {
					const res = await rawHttpGet(baseUrl, rawPath);
					assert.equal(res.status, 200, `${name} ${rawPath}: expected 200, got ${res.status}`);
					assert.equal(
						res.headers["cache-control"],
						"public, max-age=300",
						`${name} ${rawPath}: expected max-age=300, got ${res.headers["cache-control"]}`,
					);
				}
				const missing = await rawHttpGet(baseUrl, "/daten/aktuell/missing.json");
				assert.equal(missing.status, 404, `${name}: missing file must return 404`);
				assert.equal(missing.headers["cache-control"], "no-cache", `${name}: 404 ErrorDocument must carry no-cache`);
				assert.equal(missing.headers["access-control-allow-origin"], undefined, `${name}: 404 must not leak CORS`);
			} finally {
				await srv.close();
			}
		}

		// Verify raw req.url transparency: if .htaccess uses broken %{THE_REQUEST} matching instead of REDIRECT_latest,
		// both test servers pass the raw wire target so /daten/%61ktuell/ surfaces immutable instead of hiding the defect.
		const brokenHtaccess = `ErrorDocument 404 /404.html
<IfModule mod_rewrite.c>
RewriteEngine On
RewriteRule ^daten/aktuell/(.+)$ /daten/2026-01-15.1/$1 [L]
</IfModule>
<IfModule mod_headers.c>
<If "%{REQUEST_URI} =~ m#^/daten/[0-9]{4}-[0-9]{2}-[0-9]{2}\\.[0-9]+/#">
Header set Cache-Control "public, max-age=31536000, immutable"
</If>
<If "%{REQUEST_URI} =~ m#^/daten/# && %{THE_REQUEST} =~ m#^[A-Z]+ /daten/aktuell/#">
Header set Cache-Control "public, max-age=300"
</If>
</IfModule>
`;
		await writeFile(path.join(srvTmp, ".htaccess"), brokenHtaccess, "utf8");
		for (const [name, startFn] of [
			["startDistServer", () => startDistServer(srvTmp)],
			["startStaticServer", () => startStaticServer(srvTmp)],
		]) {
			const srv = await startFn();
			const baseUrl = srv.origin ?? srv.baseUrl;
			try {
				const res = await rawHttpGet(baseUrl, "/daten/%61ktuell/manifest.json");
				assert.equal(res.status, 200, `${name} broken .htaccess: expected 200`);
				assert.equal(
					res.headers["cache-control"],
					"public, max-age=31536000, immutable",
					`${name} broken .htaccess: raw req.url must expose broken %{THE_REQUEST} rule`,
				);
			} finally {
				await srv.close();
			}
		}
	} finally {
		await rm(srvTmp, { recursive: true, force: true });
	}
});

test("Review 1 H2 & M1 (built + browser): zero double spaces before middot and no lone middot line on .source-line across 320–480 px in 1 px steps", async (t) => {
	// M1: scan every built HTML file for ordinary whitespace immediately preceding U+00A0 + middot.
	const htmlFiles = (await readdir(distDir, { recursive: true })).map(String).filter((f) => f.endsWith(".html"));
	const doubleSpaceHits = [];
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		// Keep inline text structure while stripping tags; collapse normal ASCII spaces as HTML rendering does.
		const plain = html
			.replace(/<script\b[\s\S]*?<\/script>/gi, "")
			.replace(/<style\b[\s\S]*?<\/style>/gi, "")
			.replace(/<[^>]+>/g, "")
			.replaceAll("&nbsp;", "\u00a0")
			.replaceAll("&#160;", "\u00a0")
			.replace(/[ \t\r\n]+/g, " ");
		const m = plain.match(/.{0,25} \u00a0·.{0,25}/);
		if (m) {
			doubleSpaceHits.push({ rel, snippet: m[0] });
		}
	}
	assert.deepEqual(
		doubleSpaceHits.slice(0, 5),
		[],
		`M1: built pages must not render a breakable space before U+00A0 middot (found ${doubleSpaceHits.length} pages)`,
	);

	// H2: sweep .source-line across 320..480 px in 1 px steps and assert no visual line holds only "·".
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const routesToSweep = [
		"/",
		"/2025/einheit/produktbudget-21101/",
		"/2026/einnahmen/",
		"/2024/einheit/produktbudget-11101/",
		"/2026/",
		"/en/2025/unit/produktbudget-21101/",
	];
	for (const route of routesToSweep) {
		await browser.setViewport(480, 900);
		await browser.goto(`${server.origin}${route}`);
		const bad = await browser.eval(`(() => {
			const el = document.querySelector(".source-line");
			if (!el) return [];
			const origW = el.style.width;
			const origMaxW = el.style.maxWidth;
			const origBox = el.style.boxSizing;
			el.style.boxSizing = "border-box";
			const hits = [];
			for (let w = 280; w <= 460; w += 1) {
				el.style.width = w + "px";
				el.style.maxWidth = w + "px";
				// Collect every rendered character grouped by visual line top.
				const lines = new Map();
				const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
				let node;
				while ((node = walker.nextNode())) {
					if (node.parentElement?.closest("[popover], .sr-only, .term-fallback-link")) continue;
					const txt = node.nodeValue || "";
					for (let i = 0; i < txt.length; i += 1) {
						const ch = txt[i];
						if (!ch.trim()) continue;
						const range = document.createRange();
						range.setStart(node, i);
						range.setEnd(node, i + 1);
						const r = range.getBoundingClientRect();
						if (r.width === 0 && r.height === 0) continue;
						const lineKey = Math.round(r.top / 4);
						const existing = lines.get(lineKey) ?? "";
						lines.set(lineKey, existing + ch);
					}
				}
				for (const [, lineText] of lines) {
					if (lineText === "·") {
						hits.push({ w, lines: [...lines.values()] });
						break;
					}
				}
				if (hits.length >= 3) break;
			}
			el.style.width = origW;
			el.style.maxWidth = origMaxW;
			el.style.boxSizing = origBox;
			return hits;
		})()`);
		assert.deepEqual(
			bad,
			[],
			`H2: ${route} .source-line must never leave a lone "·" on a visual line across 280–460 px`,
		);
	}
});

test("Review 2 M2 (browser): no built page across all fixtures leaves a lone or line-leading middot at 320–600 px", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const setWidthFast = (width) =>
		browser.send("Emulation.setDeviceMetricsOverride", {
			width,
			height: 900,
			deviceScaleFactor: 1,
			mobile: true,
		});
	const gotoFast = async (url) => {
		const loaded = browser.nextEvent("Page.loadEventFired");
		await browser.send("Page.navigate", { url });
		await loaded;
	};
	const seenBodies = new Set();
	const sweepDist = async (label, dir, activeServer) => {
		const htmlFiles = (await readdir(dir, { recursive: true }))
			.map(String)
			.filter((f) => f.endsWith(".html"))
			.sort();
		const hits = [];
		let checkedPages = 0;
		let fontsWarmed = false;
		const widths = [320, 336, 352, 360, 375, 384, 400, 416, 432, 448, 464, 480, 512, 544, 576, 600];
		await setWidthFast(600);
		for (const rel of htmlFiles) {
			const html = await readFile(path.join(dir, rel), "utf8");
			if (!html.includes("·") && !html.includes("&middot;") && !html.includes("&#183;")) continue;
			if (/<meta\s+http-equiv=["']refresh["']/i.test(html)) continue;
			// Whatever the font: a space before the glued dot, also inside a closing tag, lets the line break there.
			const loose = html.match(
				/.{0,60}\s(?:<\/\w+>|<span\b[^>]*\bsr-only\b[^>]*>[^<]*<\/span>)*<span class="inline-sep[ "]/,
			);
			assert.equal(loose, null, `${label} ${rel}: breakable space before the separator: ${loose?.[0]}`);
			const bodyMatch = html.match(/<body\b[^>]*>([\s\S]*)<\/body>/i);
			const bodyKey = bodyMatch ? bodyMatch[1] : html;
			if (seenBodies.has(bodyKey)) continue;
			seenBodies.add(bodyKey);

			const route = rel === "index.html" ? "/" : `/${rel.replace(/(?:^|\/)index\.html$/, "/").replace(/^\/+/, "")}`;
			checkedPages += 1;
			await gotoFast(`${activeServer.origin}${route}`);
			if (!fontsWarmed) {
				await browser.waitForFonts();
				fontsWarmed = true;
			}

			const found = await browser.eval(`(() => {
				if (!document.body) return null;
				const SKIP = "[popover], .sr-only, .term-fallback-link, script, style, svg";
				const BLOCK = "p, li, dt, dd, td, th, figcaption, footer, nav, h1, h2, h3, h4, summary, header, div, section";
				const byHost = new Map();
				const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
				let node;
				while ((node = walker.nextNode())) {
					const val = node.nodeValue || "";
					if (!val.includes("·")) continue;
					const parent = node.parentElement;
					if (!parent || parent.closest(SKIP)) continue;
					const host = parent.closest(BLOCK) || document.body;
					let list = byHost.get(host);
					if (!list) {
						list = [];
						byHost.set(host, list);
					}
					for (let i = 0; i < val.length; i += 1) {
						if (val[i] === "·") list.push({ node, idx: i });
					}
				}
				if (byHost.size === 0) return null;

				const origW = document.body.style.width;
				const origMaxW = document.body.style.maxWidth;
				const rDot = document.createRange();
				const rNode = document.createRange();
				const rChar = document.createRange();
				const checkHost = (host, dots) => {
					const hr = host.getBoundingClientRect();
					if (hr.width === 0 || hr.height === 0) return null;
					// Fast path: if the whole host sits on a single visual line (no wrapping), no middot can stand alone.
					const cs = getComputedStyle(host);
					const lh = Number.parseFloat(cs.lineHeight) || Number.parseFloat(cs.fontSize) * 1.4 || 20;
					if (hr.height <= lh * 1.6) return null;
					for (const { node: dn, idx } of dots) {
						rDot.setStart(dn, idx);
						rDot.setEnd(dn, idx + 1);
						const dr = rDot.getBoundingClientRect();
						if (dr.width === 0 || dr.height === 0) continue;
						const dotMidY = (dr.top + dr.bottom) / 2;
						const tol = Math.max(dr.height, 10) * 0.6;
						let hasLeftPeer = false;
						const w2 = document.createTreeWalker(host, NodeFilter.SHOW_TEXT);
						let tn;
						while ((tn = w2.nextNode())) {
							const txt = tn.nodeValue || "";
							if (!txt.trim()) continue;
							if (tn.parentElement?.closest(SKIP)) continue;
							rNode.selectNodeContents(tn);
							let overlaps = false;
							for (const nr of rNode.getClientRects()) {
								if (nr.width === 0 || nr.height === 0) continue;
								if (nr.top - tol <= dotMidY && dotMidY <= nr.bottom + tol && nr.left < dr.left + 2) {
									overlaps = true;
									break;
								}
							}
							if (!overlaps) continue;
							for (let j = 0; j < txt.length; j += 1) {
								const ch = txt[j];
								if (!ch.trim() || ch === "·") continue;
								rChar.setStart(tn, j);
								rChar.setEnd(tn, j + 1);
								const cr = rChar.getBoundingClientRect();
								if (cr.width === 0 || cr.height === 0) continue;
								const cMidY = (cr.top + cr.bottom) / 2;
								if (Math.abs(cMidY - dotMidY) <= tol && cr.right <= dr.left + 3) {
									hasLeftPeer = true;
									break;
								}
							}
							if (hasLeftPeer) break;
						}
						if (!hasLeftPeer) {
							return {
								tag: host.tagName.toLowerCase(),
								cls: host.className || "",
								text: (host.textContent || "").replace(/\\s+/g, " ").trim().slice(0, 120),
							};
						}
					}
					return null;
				};
				let hit = null;
				let activeHosts = [...byHost.entries()];
				for (const w of ${JSON.stringify(widths)}) {
					if (activeHosts.length === 0) break;
					document.body.style.width = w + "px";
					document.body.style.maxWidth = w + "px";
					const stillWrapping = [];
					for (const entry of activeHosts) {
						const [host, dots] = entry;
						const hr = host.getBoundingClientRect();
						if (hr.width === 0 || hr.height === 0) continue;
						const cs = getComputedStyle(host);
						const lh = Number.parseFloat(cs.lineHeight) || Number.parseFloat(cs.fontSize) * 1.4 || 20;
						if (hr.height <= lh * 1.6) continue;
						stillWrapping.push(entry);
						const bad = checkHost(host, dots);
						if (bad) {
							hit = { w, ...bad };
							break;
						}
					}
					if (hit) break;
					activeHosts = stillWrapping;
				}
				document.body.style.width = origW;
				document.body.style.maxWidth = origMaxW;
				return hit;
			})()`);
			if (found) {
				hits.push({ fixture: label, route, ...found });
			}
		}
		assert.ok(checkedPages > 0, `${label}: expected > 0 unique built HTML pages checked`);
		return hits;
	};

	const allHits = [...(await sweepDist("fixture", distDir, server))];
	for (const [label, apiDir] of [
		["fixture-accounts", accountsApiRoot],
		["fixture-taxes", taxesApiRoot],
	]) {
		const extraTmp = await mkdtemp(path.join(os.tmpdir(), `hh-m2-${label}-`));
		let extraSrv = null;
		try {
			const extraDist = path.join(extraTmp, "dist");
			buildSiteToOutDir(apiDir, extraDist, {
				BEVOELKERUNG_API_DIR: popApiRoot,
				FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
			});
			extraSrv = await startDistServer(extraDist);
			allHits.push(...(await sweepDist(label, extraDist, extraSrv)));
		} finally {
			if (extraSrv) await extraSrv.close();
			await rm(extraTmp, { recursive: true, force: true });
		}
	}
	assert.deepEqual(
		allHits.slice(0, 15),
		[],
		`M2: found ${allHits.length} built page(s) with a lone or line-leading "·" separator across 320–600 px`,
	);
});

test("Session S3 (browser): all cards in one mobile TotalsStrip share the same label/amount arrangement across 320–480 px", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const routes = [
		"/2026/",
		"/2026/aufgabe/area-1/",
		"/2026/aufgabe/area-2/",
		"/2026/einheit/produktbudget-11101/",
		"/2025/",
		"/2024/",
		"/en/2026/",
		"/en/2026/task/area-1/",
		"/en/2025/",
		"/en/2024/",
	];
	const widths = [320, 375, 390, 480];
	const mismatches = [];
	let checkedStrips = 0;

	for (const route of routes) {
		await browser.setViewport(390, 844);
		await browser.goto(`${server.origin}${route}`);
		for (const width of widths) {
			await browser.setViewport(width, 844);
			const res = await browser.eval(`(() => {
				const out = [];
				for (const strip of document.querySelectorAll("[data-totals-strip]")) {
					const cards = [...strip.querySelectorAll(".fig-card")];
					if (cards.length < 2) continue;
					const rows = cards.map((card) => {
						const cr = card.getBoundingClientRect();
						const dt = card.querySelector("dt");
						const amt = card.querySelector(".fig-amount, .fig-missing");
						const orig = card.querySelector(".fig-original");
						const dr = dt ? dt.getBoundingClientRect() : null;
						const ar = amt ? amt.getBoundingClientRect() : null;
						const or = orig && (orig.textContent || "").trim() ? orig.getBoundingClientRect() : null;
						const placement = dr && ar && ar.top < dr.bottom - 2 ? "beside" : "below";
						const xAlign = ar && ar.left - cr.left <= 24 ? "left" : "right";
						const origPlacement = ar && or ? (or.top < ar.bottom - 2 ? "beside-amt" : "below-amt") : null;
						return {
							kind: card.getAttribute("data-totals-item"),
							placement,
							xAlign,
							origPlacement,
							dt: (dt?.textContent || "").replace(/\\s+/g, " ").trim(),
							amt: (amt?.textContent || "").replace(/\\s+/g, " ").trim(),
						};
					});
					out.push({ hasOriginal: strip.hasAttribute("data-has-original"), rows });
				}
				return out;
			})()`);
			for (const strip of res) {
				checkedStrips += 1;
				const placements = new Set(strip.rows.map((r) => r.placement));
				const xAligns = new Set(strip.rows.map((r) => r.xAlign));
				const origPlacements = new Set(strip.rows.map((r) => r.origPlacement).filter(Boolean));
				if (placements.size > 1 || xAligns.size > 1 || origPlacements.size > 1) {
					mismatches.push({
						route,
						width,
						hasOriginal: strip.hasOriginal,
						rows: strip.rows.map(
							(r) => `${r.kind}:${r.placement}/${r.xAlign}${r.origPlacement ? `/${r.origPlacement}` : ""}`,
						),
					});
				}
			}
		}
	}

	assert.ok(checkedStrips >= routes.length * widths.length, "expected multi-card TotalsStrip on all checked routes");
	assert.deepEqual(
		mismatches,
		[],
		`S3: cards inside the same TotalsStrip mixed arrangements across mobile widths: ${JSON.stringify(mismatches.slice(0, 6))}`,
	);
});

test("Review 4 F1 (browser): links on neighbouring lines never share a strip and are at least 24 px high", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	const found = [];
	let measured = 0;
	for (const route of ["/", "/daten/", "/en/data/", "/statistik/", "/en/statistics/", "/verlauf/", "/2026/nachtrag/"]) {
		await browser.setViewport(320, 900);
		await browser.goto(`${server.origin}${route}`);
		for (const width of [320, 390, 1280]) {
			await browser.setViewport(width, 900);
			const res = await browser.eval(`(() => {
				for (const d of document.querySelectorAll("details")) d.open = true;
				const links = [...document.querySelectorAll(
					".source-link, .source-doc-link, .table-source .inline-link, .foot-link-pair a, .foot-population a",
				)].filter((a) => a.checkVisibility());
				const boxes = links.map((a) => [...a.getClientRects()].filter((r) => r.width > 1));
				const name = (i) => links[i].textContent.trim().slice(0, 40);
				const bad = [];
				for (let i = 0; i < links.length; i += 1) {
					if (Math.max(...boxes[i].map((r) => r.height)) < 24) bad.push("low: " + name(i));
					for (let j = i + 1; j < links.length; j += 1) {
						for (const p of boxes[i]) for (const q of boxes[j]) {
							const across = Math.min(p.right, q.right) - Math.max(p.left, q.left);
							const down = Math.min(p.bottom, q.bottom) - Math.max(p.top, q.top);
							if (across > 2 && down > 2) bad.push(Math.round(down) + " px: " + name(i) + " / " + name(j));
						}
					}
				}
				return { measured: links.length, bad };
			})()`);
			measured += res.measured;
			for (const entry of res.bad) found.push(`${route} @${width} ${entry}`);
		}
	}
	assert.ok(measured > 60, `expected inline links on the checked pages, measured ${measured}`);
	assert.deepEqual(found.slice(0, 8), [], `${found.length} findings`);
});
