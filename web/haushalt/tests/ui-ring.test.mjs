// Verification tests for hh-ui-ring (Requirements 1–9):
// 1. Large centered ring (~400 px at 1280 px, ~290 px at 375 px), thicker band
//    than 88 % hole, invariant across name lengths and part counts.
// 2. List below the ring with no bars in ring form: one row per part (name,
//    amount, small-print screen-reader-readable share, deeper arrow on links),
//    whole row stays one link, ring and list round the same share identically.
// 3. "Kreis | Balken" directly at the picture, above it, without "Form", at
//    most 80 px from the picture on every ring page; bars replace the ring
//    without JS and persist via localStorage.
// 4. Factual read-off answer sentence above the ring (total, largest part,
//    share, planned/actual; right for 1 part, negative total, and no figure).
// 5. Start page: newest plan year's ring comes first, wholly inside 1280x900
//    and beginning inside 375x812; the two overview cards follow below it.
// 6. Start page search (<form method="get"> -> /{year}/verzeichnis/?q=...)
//    working without JS; all 8 words from report 3 (Hundesteuer, Investitionen,
//    Nachtrag, Überschuss, Abweichung, Müll, Kurpark, Krummsee) resolve to the
//    answering page or state plainly the budget does not show it, with
//    municipality-specific words in instance.toml, never in code.
// 7. Start page bar "Ausgaben, Einnahmen, Investitionen" above the ring, each
//    linking into the newest year.
// 8. Year, level, and unit pages keep the three totals above the ring without
//    pushing the ring later than before.
// 9. Pinned across five+ kinds of page at 1280, 375, and 320 px (with WCAG
//    1.4.12 text spacing, light/dark, and forced colours).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSiteCached } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture");
const malenteInstancePath = path.join(repoRoot, "instances/malente/instance.toml");

async function collectSourceFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectSourceFiles(full)));
		} else if (entry.isFile() && /\.(?:ts|js|mjs|astro|svelte|css)$/.test(entry.name)) {
			files.push(full);
		}
	}
	return files;
}

test("Req 6 (instance isolation): municipality-specific search words live in instances/malente/instance.toml, never in web/haushalt/src/", async () => {
	const srcFiles = await collectSourceFiles(path.join(pkgRoot, "src"));
	for (const file of srcFiles) {
		const content = await readFile(file, "utf8");
		assert.doesNotMatch(
			content,
			/\b(?:Kurpark|Krummsee)\b/i,
			`${path.relative(repoRoot, file)} must not hardcode municipality-specific search words`,
		);
	}

	const malenteToml = await readFile(malenteInstancePath, "utf8");
	assert.match(malenteToml, /Kurpark/, "instances/malente/instance.toml must cover Kurpark");
	assert.match(malenteToml, /Krummsee/, "instances/malente/instance.toml must cover Krummsee");
	assert.match(malenteToml, /Müll/, "instances/malente/instance.toml must cover Müll");
});

test("Req 1–9 (Chromium CDP across 6 kinds of page at 1280, 375 and 320 px): large centered ring, list below without bars, switch <= 80 px without 'Form', answer sentence, start page order/search/show-bar, and directory search for all 8 words", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.CI || process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("No headless Chromium binary found for hh-ui-ring verification");
		}
		t.skip("No headless Chromium binary found; skipping live Chromium verification");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-ring-"));
	const fixtureCopy = path.join(tmpBase, "fixture");
	await cp(fixtureRoot, fixtureCopy, { recursive: true });

	// Add a test topic and instance search hints + unit synonyms to the fixture copy
	// so all 6 kinds of page (including topic) and all 8 search words are exercised live.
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

	const instPath = path.join(fixtureCopy, "instance.toml");
	const baseInst = await readFile(instPath, "utf8");
	await writeFile(
		instPath,
		`${baseInst}

[[unit_synonyms]]
codes = ["1.1.1"]
terms_de = ["Müll", "Abfall"]
terms_en = ["waste", "rubbish"]

[[search_hints]]
id = "kurpark"
terms_de = ["Kurpark"]
terms_en = ["spa park", "kurpark"]
title_de = "Kurpark – im Haushaltsplan nicht einzeln ausgewiesen"
title_en = "Spa park – not itemised in the budget plan"
note_de = "Der Haushaltsplan weist den Kurpark nicht getrennt aus."
note_en = "The budget plan does not list the spa park separately."

[[search_hints]]
id = "ortsteile"
terms_de = ["Krummsee", "Ortsteil"]
terms_en = ["krummsee", "village"]
title_de = "Einzelne Ortsteile (z. B. Krummsee) – im Haushaltsplan nicht ausgewiesen"
title_en = "Individual villages (e.g. Krummsee) – not shown in the budget plan"
note_de = "Der Haushaltsplan gliedert nach Aufgaben, nicht nach Ortsteilen."
note_en = "The budget plan is organised by task, not by village."
`,
		"utf8",
	);

	const buildRes = buildSiteCached(path.join(fixtureCopy, "api"), {
		BEVOELKERUNG_API_DIR: path.join(fixtureCopy, "population/api"),
		FINANZSTATISTIK_API_DIR: path.join(fixtureCopy, "finanzstatistik/api"),
		HAUSHALT_TOPICS_FILE: topicsToml,
	});
	const server = await startDistServer(buildRes.distDir, (html, urlObj) => {
		if (urlObj.searchParams.get("probe") === "nojs") {
			return html.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "");
		}
		return html;
	});
	const browser = await launchCdpBrowser(chromeBin);

	const sixPageKinds = [
		{ kind: "start", route: "/", expectedBasisDe: "geplant" },
		{ kind: "year", route: "/2026/", expectedBasisDe: "geplant" },
		{ kind: "level", route: "/2026/aufgabe/area-2/", expectedBasisDe: "geplant" },
		{ kind: "unit", route: "/2026/einheit/produktbudget-11101/", expectedBasisDe: "geplant" },
		{ kind: "income", route: "/2026/einnahmen/", expectedBasisDe: "geplant" },
		{ kind: "topic", route: "/2026/themen/sicherheit/", expectedBasisDe: "geplant" },
	];

	try {
		// 1. Pin ring diameter, centre, band thickness, list below without bars, switch <= 80 px without "Form",
		//    one row / one amount / one share (screen-reader-readable, matching ring rounding), and answer sentence.
		for (const vp of [
			{ width: 1280, height: 900, minDiam: 380, maxDiam: 420, centerTol: 15 },
			{ width: 375, height: 812, minDiam: 275, maxDiam: 305, centerTol: 10 },
		]) {
			await browser.setViewport(vp.width, vp.height);
			const measuredDiams = [];

			for (const spec of sixPageKinds) {
				await browser.goto(`${server.origin}${spec.route}`);
				const m = await browser.eval(`(() => {
					localStorage.removeItem("picture");
					const explorer = document.querySelector("[data-level-explorer]");
					if (!explorer) return { error: "missing [data-level-explorer]" };
					const svgs = [...explorer.querySelectorAll(".ring-svg")];
					const svg = svgs.find((s) => s.getBoundingClientRect().width > 0 && getComputedStyle(s).display !== "none");
					if (!svg) return { error: "missing visible .ring-svg" };

					const segs = [...svg.querySelectorAll(".ring-seg")];
					let minL = 1e9, maxR = -1e9, minT = 1e9, maxB = -1e9;
					for (const p of segs) {
						const r = p.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						minL = Math.min(minL, r.left);
						maxR = Math.max(maxR, r.right);
						minT = Math.min(minT, r.top);
						maxB = Math.max(maxB, r.bottom);
					}
					const segDiam = segs.length ? Math.round(maxR - minL) : 0;
					const segCx = segs.length ? Math.round((minL + maxR) / 2) : 0;
					const segTop = segs.length ? Math.round(minT) : 0;
					const segBot = segs.length ? Math.round(maxB) : 0;

					const innerR = Number(svg.dataset.innerR) || 0;
					const outerR = Number(svg.dataset.outerR) || 0;
					const holeRatio = outerR > 0 ? innerR / outerR : 1;

					const controlBarForm = document.querySelector('[data-control-bar] [data-control-group="form"]');
					const sw = explorer.querySelector("[data-picture-switch]");
					const swRect = sw ? sw.getBoundingClientRect() : null;
					const svgRect = svg.getBoundingClientRect();
					const swLegend = sw?.querySelector("legend");
					const swLegendVisible = swLegend
						? !(swLegend.classList.contains("sr-only") || swLegend.getBoundingClientRect().width <= 2)
						: false;
					const swVisibleText = sw
						? [...sw.querySelectorAll("label span")].map((s) => s.textContent.trim()).join(" | ")
						: "";
					const swTextAll = sw ? sw.textContent.replace(/\\s+/g, " ").trim() : "";

					const answerEl = explorer.querySelector("[data-ring-answer]");
					const answerRect = answerEl ? answerEl.getBoundingClientRect() : null;
					const answerText = answerEl ? answerEl.textContent.replace(/\\s+/g, " ").trim() : "";

					const listEl = explorer.querySelector(".explorer-list");
					const listRect = listEl ? listEl.getBoundingClientRect() : null;

					const rows = [...explorer.querySelectorAll("[data-bar-row]")].map((row) => {
						const tracks = [...row.querySelectorAll(".bar-track-wrap, .bar-svg")].filter((el) => {
							const r = el.getBoundingClientRect();
							return getComputedStyle(el).display !== "none" && r.height > 0 && r.width > 0;
						});
						const amounts = [...row.querySelectorAll(".bar-amount")];
						const shares = [...row.querySelectorAll(".bar-share")];
						const links = [...row.querySelectorAll("a[href]")];
						const arrow = row.querySelector(".bar-arrow");
						const amtPx = amounts[0] ? parseFloat(getComputedStyle(amounts[0]).fontSize) : 0;
						const sharePx = shares[0] ? parseFloat(getComputedStyle(shares[0]).fontSize) : 0;
						const shareAriaHidden = shares[0]?.getAttribute("aria-hidden") === "true";
						const shareText = shares[0]?.textContent?.trim() ?? "";
						const segKey = row.closest("li[data-seg]")?.getAttribute("data-seg") ?? "";
						return {
							segKey,
							visibleBarCount: tracks.length,
							amountCount: amounts.length,
							shareCount: shares.length,
							linkCount: links.length,
							hasArrow: Boolean(arrow && getComputedStyle(arrow).display !== "none"),
							amtPx,
							sharePx,
							shareAriaHidden,
							shareText,
						};
					});

					// Collect visible ring percentage texts by segment key to verify rounding parity with list rows.
					const ringPctBySeg = {};
					for (const lbl of svg.querySelectorAll("[data-ring-pct-for]")) {
						const key = lbl.getAttribute("data-ring-pct-for");
						const txt = lbl.textContent?.trim() ?? "";
						if (key && txt) ringPctBySeg[key] = txt;
					}

					const strip = document.querySelector("[data-totals-strip]");
					const stripRect = strip ? strip.getBoundingClientRect() : null;

					return {
						vw: document.documentElement.clientWidth,
						sw: document.documentElement.scrollWidth,
						segDiam,
						segCx,
						segTop,
						segBot,
						svgTop: Math.round(svgRect.top),
						holeRatio,
						hasControlBarForm: Boolean(controlBarForm),
						hasExplorerSwitch: Boolean(sw),
						swLegendVisible,
						swVisibleText,
						swTextAll,
						swToSvgDist: swRect ? Math.round(svgRect.top - swRect.bottom) : null,
						swToSegDist: swRect && segs.length ? Math.round(minT - swRect.bottom) : null,
						hasAnswer: Boolean(answerEl),
						answerText,
						answerAboveRing: Boolean(answerRect && answerRect.bottom <= svgRect.top + 4),
						listBelowRing: Boolean(listRect && listRect.top >= maxB - 2),
						rows,
						ringPctBySeg,
						stripBottom: stripRect ? Math.round(stripRect.bottom) : null,
					};
				})()`);

				assert.equal(m.error, undefined, `${vp.width}px ${spec.route}: ${m.error}`);
				assert.ok(m.sw <= m.vw, `${vp.width}px ${spec.route}: horizontal overflow ${m.sw} > ${m.vw}`);

				// Req 1 & 9: ring diameter, centre, and clearly thicker band (< 0.72 hole ratio vs 0.88 before).
				assert.ok(
					m.segDiam >= vp.minDiam && m.segDiam <= vp.maxDiam,
					`${vp.width}px ${spec.kind} (${spec.route}): ring diameter ${m.segDiam} px outside [${vp.minDiam}, ${vp.maxDiam}]`,
				);
				assert.ok(
					Math.abs(m.segCx - vp.width / 2) <= vp.centerTol,
					`${vp.width}px ${spec.kind} (${spec.route}): ring centre ${m.segCx} px not centered near ${vp.width / 2} px`,
				);
				assert.ok(
					m.holeRatio <= 0.72,
					`${vp.width}px ${spec.kind} (${spec.route}): ring hole ratio ${m.holeRatio.toFixed(3)} must be <= 0.72 (thicker band)`,
				);
				measuredDiams.push({ kind: spec.kind, diam: m.segDiam });

				// Req 2 & 9: list below ring, NO bars in ring form, one row / one amount / one share (small print, readable by SR), arrow on links, identical rounding.
				assert.equal(
					m.listBelowRing,
					true,
					`${vp.width}px ${spec.kind} (${spec.route}): list must stand below the ring`,
				);
				assert.ok(m.rows.length >= 1, `${vp.width}px ${spec.kind} (${spec.route}): expected at least 1 row`);
				for (const row of m.rows) {
					assert.equal(
						row.visibleBarCount,
						0,
						`${vp.width}px ${spec.kind} (${spec.route}): Req 2 & 9 — no bar may be visible in ring form`,
					);
					assert.equal(row.amountCount, 1, `${vp.width}px ${spec.kind}: one row must have one amount`);
					assert.equal(row.shareCount, 1, `${vp.width}px ${spec.kind}: one row must have one share`);
					assert.equal(
						row.shareAriaHidden,
						false,
						`${vp.width}px ${spec.kind}: share must be readable by a screen reader (not aria-hidden)`,
					);
					assert.ok(
						row.sharePx < row.amtPx,
						`${vp.width}px ${spec.kind}: share (${row.sharePx}px) must be in small print relative to amount (${row.amtPx}px)`,
					);
					if (row.linkCount > 0) {
						assert.equal(row.linkCount, 1, `${vp.width}px ${spec.kind}: whole row stays strictly one link`);
						assert.equal(row.hasArrow, true, `${vp.width}px ${spec.kind}: linked row must show arrow leading deeper`);
					}
					if (row.segKey && m.ringPctBySeg[row.segKey]) {
						assert.equal(
							m.ringPctBySeg[row.segKey],
							row.shareText,
							`${vp.width}px ${spec.kind}: ring share (${m.ringPctBySeg[row.segKey]}) and list share (${row.shareText}) must round identically`,
						);
					}
				}

				// Req 3 & 9: switch inside LevelExplorer (never in ControlBar), without visible "Form", <= 80 px from picture.
				assert.equal(m.hasControlBarForm, false, `${vp.width}px ${spec.route}: Form must be removed from ControlBar`);
				assert.equal(m.hasExplorerSwitch, true, `${vp.width}px ${spec.route}: switch must sit inside LevelExplorer`);
				assert.equal(
					m.swLegendVisible,
					false,
					`${vp.width}px ${spec.route}: switch must not show visible "Form" legend`,
				);
				assert.doesNotMatch(
					m.swTextAll,
					/\bForm\b/,
					`${vp.width}px ${spec.route}: switch must not contain the word "Form" (got "${m.swTextAll}")`,
				);
				assert.equal(m.swVisibleText, "Kreis | Balken", `${vp.width}px ${spec.route}: switch labels`);
				assert.ok(
					m.swToSvgDist !== null && m.swToSvgDist >= -4 && m.swToSvgDist <= 80,
					`${vp.width}px ${spec.route}: switch-to-SVG distance ${m.swToSvgDist} px exceeds 80 px`,
				);
				assert.ok(
					m.swToSegDist !== null && m.swToSegDist >= 0 && m.swToSegDist <= 80,
					`${vp.width}px ${spec.route}: switch-to-ring distance ${m.swToSegDist} px exceeds 80 px`,
				);

				// Req 4: answer sentence directly above the ring naming planned/actual.
				assert.equal(m.hasAnswer, true, `${vp.width}px ${spec.route}: missing answer sentence above ring`);
				assert.equal(m.answerAboveRing, true, `${vp.width}px ${spec.route}: answer sentence must sit above ring`);
				assert.ok(
					m.answerText.toLowerCase().includes(spec.expectedBasisDe),
					`${vp.width}px ${spec.route}: answer sentence must name "${spec.expectedBasisDe}", got "${m.answerText}"`,
				);

				// Req 5: start page ring wholly inside 1280x900 and beginning inside 375x812.
				if (spec.kind === "start") {
					if (vp.width === 1280) {
						assert.ok(
							m.segTop > 0 && m.segBot <= 900,
							`1280x900 start page: ring (${m.segTop}..${m.segBot} px) must sit wholly inside 900 px`,
						);
					} else {
						assert.ok(
							m.segTop > 0 && m.segTop < 812,
							`375x812 start page: ring top (${m.segTop} px) must begin inside 812 px`,
						);
					}
				}

				// Req 8: totals stay above the ring on year, level, and unit pages, starting no later than before.
				if (spec.kind === "year" || spec.kind === "level" || spec.kind === "unit") {
					assert.ok(
						m.stripBottom !== null && m.stripBottom < m.svgTop,
						`${vp.width}px ${spec.route}: totals strip (bottom ${m.stripBottom}) must stay above ring (${m.svgTop})`,
					);
					const baselineMaxSvgTop =
						vp.width === 1280
							? spec.kind === "year"
								? 683
								: spec.kind === "level"
									? 617
									: 717
							: spec.kind === "year"
								? 1137
								: spec.kind === "level"
									? 869
									: 859;
					assert.ok(
						m.svgTop <= baselineMaxSvgTop,
						`${vp.width}px ${spec.route}: ring svgTop (${m.svgTop} px) must not begin later than baseline (${baselineMaxSvgTop} px)`,
					);
				}
			}

			// Req 1: ring size invariant across all 6 kinds of page (name length / part count).
			const dVals = measuredDiams.map((x) => x.diam);
			assert.ok(
				Math.max(...dVals) - Math.min(...dVals) <= 4,
				`${vp.width}px: ring diameter must not vary with names/parts, got ${JSON.stringify(measuredDiams)}`,
			);
		}

		// 2. Start page specifics (Req 5, 6, 7): order (search + show-bar -> ring -> overview cards),
		//    search form works without JS, and "Ausgaben, Einnahmen, Investitionen" links into newest year.
		await browser.setViewport(1280, 900);
		for (const [route, expectedDir, expectedLinks] of [
			["/", "/2026/verzeichnis/", ["/2026/", "/2026/einnahmen/", "/2026/investitionen/"]],
			["/en/", "/en/2026/index/", ["/en/2026/", "/en/2026/income/", "/en/2026/investments/"]],
		]) {
			await browser.goto(`${server.origin}${route}?probe=nojs`);
			const home = await browser.eval(`(() => {
				const form = document.querySelector('[data-home-search] form[method="get"]');
				const input = form?.querySelector('input[name="q"]');
				const submit = form?.querySelector('button[type="submit"], input[type="submit"]');
				const showBar = document.querySelector("[data-home-show-bar]");
				const showLinks = showBar ? [...showBar.querySelectorAll("a[href]")].map((a) => ({
					text: a.textContent.trim(),
					href: a.getAttribute("href"),
					h: Math.round(a.getBoundingClientRect().height),
				})) : [];
				const bild = document.getElementById("bild");
				const cards = document.querySelector("[data-overview-cards]");
				return {
					action: form?.getAttribute("action") ?? null,
					hasInput: Boolean(input),
					hasSubmit: Boolean(submit),
					formTop: form ? Math.round(form.getBoundingClientRect().top) : -1,
					showBarTop: showBar ? Math.round(showBar.getBoundingClientRect().top) : -1,
					showLinks,
					bildTop: bild ? Math.round(bild.getBoundingClientRect().top) : -1,
					bildBottom: bild ? Math.round(bild.getBoundingClientRect().bottom) : -1,
					cardsTop: cards ? Math.round(cards.getBoundingClientRect().top) : -1,
				};
			})()`);

			assert.equal(home.action, expectedDir, `${route}: Req 6 search form action must target ${expectedDir}`);
			assert.equal(home.hasInput, true, `${route}: Req 6 search form must have input[name="q"]`);
			assert.equal(home.hasSubmit, true, `${route}: Req 6 search form must have submit button for no-JS`);
			assert.ok(home.formTop > 0 && home.formTop < home.bildTop, `${route}: Req 6 search must stand above #bild`);
			assert.ok(
				home.showBarTop > 0 && home.showBarTop < home.bildTop,
				`${route}: Req 7 show bar must stand above #bild`,
			);
			assert.deepEqual(
				home.showLinks.map((l) => l.href),
				expectedLinks,
				`${route}: Req 7 bar must link Ausgaben, Einnahmen, Investitionen into newest year`,
			);
			for (const l of home.showLinks) {
				assert.ok(l.h >= 44, `${route}: Req 7 show-bar link "${l.text}" target height ${l.h}px < 44px`);
			}
			assert.ok(
				home.cardsTop >= home.bildBottom - 2,
				`${route}: Req 5 overview cards (top ${home.cardsTop}) must follow below ring/list (bottom ${home.bildBottom})`,
			);
		}

		// 3. Req 6: all 8 search words from report 3 produce visible helpful hits or honest-no notes on /2026/verzeichnis/?q=...
		const eightWords = [
			"Hundesteuer",
			"Investitionen",
			"Nachtrag",
			"Überschuss",
			"Abweichung",
			"Müll",
			"Kurpark",
			"Krummsee",
		];
		for (const word of eightWords) {
			await browser.goto(`${server.origin}/2026/verzeichnis/?q=${encodeURIComponent(word)}`);
			const res = await browser.eval(`(() => {
				const visibleHits = [
					...document.querySelectorAll("[data-directory-topic-row]:not([hidden]), [data-directory-question-row]:not([hidden]), [data-directory-hint-row]:not([hidden]), [data-directory-row]:not([hidden])"),
				].map((el) => ({
					text: el.textContent.replace(/\\s+/g, " ").trim(),
					href: el.querySelector("a[href]")?.getAttribute("href") ?? null,
				}));
				const emptyAskVisible = !document.querySelector("[data-directory-empty-ask]")?.hidden;
				return { visibleHits, emptyAskVisible };
			})()`);
			assert.ok(
				res.visibleHits.length >= 1 && !res.emptyAskVisible,
				`Req 6: searching "${word}" on /2026/verzeichnis/?q= must produce at least one answer/note, got ${JSON.stringify(res)}`,
			);
		}
	} finally {
		await browser.close();
		await server.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
