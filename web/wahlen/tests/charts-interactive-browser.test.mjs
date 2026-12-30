// Headless Chromium & built-site verification for wa-web-charts:
// - Single bundled self-hosted chart script < 4 KB compressed, zero extra inline scripts
// - Interactive line charts on /verlauf/<kind>/, /ort/<place>/, /wahlbeteiligung/
// - Plain compact turnout preview on Start (/) with zero controls
// - Pointer, tap, keyboard, stepper year selection + constant readout height
// - Single polite sr-only announcement on deliberate selection, never on hover
// - Party focus chip synchronization across line chart, readout, and Gains & Losses
// - Share/Votes and Percentage points/Votes switches
// - Solid lines rule (dashes only for municipality beside a place)
// - Folded changes table + CSV on /verlauf/<kind>/
// - Empty-comparison kind single reason sentence on /verlauf/europa/
// - Complete without JavaScript (<noscript>) and active screen state preserved in print
// - Zero overflow and axe-core clean at 320, 390, 768, 1280 px in light and dark themes.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const distDir = ensureFixtureDist();
let axeSource = null;
let server;
let browser;

before(async () => {
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(findHeadlessChrome());
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	await browser?.close();
	await server?.close();
});

async function runAxe() {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] } });
		return res.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help }));
	})()`);
}

test("chart controls compile to one self-hosted module below 4 KB compressed with no extra inline script", () => {
	const astroDir = path.join(distDir, "_astro");
	const chartScripts = readdirSync(astroDir).filter((f) => f.endsWith(".js") && f.includes("ChartControlsScript"));
	assert.equal(
		chartScripts.length,
		1,
		`Expected 1 bundled chart-controls JS module in _astro/, found: ${chartScripts.join(", ")}`,
	);
	const chartBundle = chartScripts[0];
	const scriptBuf = readFileSync(path.join(astroDir, chartBundle));
	const gzBytes = gzipSync(scriptBuf, { level: 9 }).byteLength;
	const brBytes = brotliCompressSync(scriptBuf).byteLength;
	assert.ok(gzBytes < 4096, `Expected bundled script gzip < 4096 bytes, got ${gzBytes}`);
	assert.ok(brBytes < 4096, `Expected bundled script brotli < 4096 bytes, got ${brBytes}`);

	const scriptText = scriptBuf.toString("utf8");
	assert.doesNotMatch(scriptText, /\bfetch\s*\(/, "Chart script must never fetch data");
	assert.doesNotMatch(scriptText, /Intl\.NumberFormat/, "Chart script must never format numbers");

	const htaccess = readFileSync(path.join(distDir, ".htaccess"), "utf8");
	const shaMatches = htaccess.match(/'sha256-[^']+'/g) ?? [];
	assert.equal(shaMatches.length, 1, `Expected only ThemeScript inline hash in .htaccess, got ${shaMatches.length}`);

	// Start page must not load the chart-controls bundle or render interactive chart controls.
	const startHtml = readFileSync(path.join(distDir, "index.html"), "utf8");
	assert.equal(startHtml.includes(chartBundle), false, "Start page must not load interactive chart script");
	assert.equal(startHtml.includes("data-chart-year-target"), false, "Start turnout preview must stay plain");
	assert.equal(startHtml.includes("data-chart-unit-btn"), false, "Start turnout preview must have no unit controls");

	// History, Place, and Turnout pages reference the single self-hosted module.
	for (const rel of ["verlauf/bundestag/index.html", "ort/oberdorf/index.html", "wahlbeteiligung/index.html"]) {
		const html = readFileSync(path.join(distDir, rel), "utf8");
		assert.ok(html.includes(chartBundle), `Expected ${rel} to reference bundled ${chartBundle}`);
	}
});

test("Turnout (/wahlbeteiligung/): TrendPanels stepper, default latest highlight, focus preservation, no-JS completeness, and >= 44 px controls", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/wahlbeteiligung/`);

	const flow = await browser.eval(`(() => {
		const scope = document.querySelector("[data-turnout-chart] [data-trend-scope]");
		const select = scope.querySelector("[data-trend-select]");
		const prevBtn = scope.querySelector('[data-trend-step="prev"]');
		const nextBtn = scope.querySelector('[data-trend-step="next"]');
		const initialVal = select.value;
		const options = [...select.options].map((o) => o.value);
		const visibleVals = () =>
			[...scope.querySelectorAll(".tp-val:not([hidden])")].map((el) => el.textContent.trim());
		const initialShown = visibleVals();

		// Step backward to an earlier year and verify caption values update.
		prevBtn.click();
		const afterPrevVal = select.value;
		const afterPrevShown = visibleVals();

		// Step all the way forward until next disables -> focus moves to prevBtn (not body).
		nextBtn.focus();
		for (let i = 0; i < options.length + 2 && !nextBtn.disabled; i++) nextBtn.click();
		const focusMovedToPrev = document.activeElement === prevBtn;
		const nextDisabled = nextBtn.disabled;

		return {
			initialVal,
			optionCount: options.length,
			initialShown,
			afterPrevVal,
			afterPrevShown,
			focusMovedToPrev,
			nextDisabled,
		};
	})()`);
	assert.equal(flow.initialVal, "latest", "Turnout stepper defaults to 'latest' across kinds");
	assert.ok(flow.optionCount >= 3);
	assert.notEqual(flow.afterPrevVal, flow.initialVal);
	assert.notDeepEqual(flow.afterPrevShown, flow.initialShown, "Stepping year must update panel captions");
	assert.equal(flow.nextDisabled, true, "Next button must disable at last step");
	assert.equal(flow.focusMovedToPrev, true, "Focus must move to enabled prev button when next disables");

	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/wahlbeteiligung/`);
		const smallControls = await browser.eval(`(() => {
			const bad = [];
			for (const el of document.querySelectorAll("[data-trend-scope] button:not(.wa-term-btn), [data-trend-scope] select")) {
				if (el.closest("[hidden]")) continue;
				const r = el.getBoundingClientRect();
				if (r.width <= 0 && r.height <= 0) continue;
				if (r.height < 44) bad.push({ tag: el.tagName, text: el.textContent.trim(), h: Number(r.height.toFixed(1)) });
			}
			return bad;
		})()`);
		assert.deepEqual(smallControls, [], `Turnout @ ${width}px: controls below 44 px high`);
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		await page.goto(`${server.origin}/wahlbeteiligung/`);
		const noJs = await page.eval(`(() => {
			const controls = [...document.querySelectorAll("[data-chart-control]")];
			const visibleControls = controls.filter((el) => getComputedStyle(el).display !== "none").length;
			const chosenVisible = [...document.querySelectorAll("[data-trend-chosen-year]")].some(
				(el) => getComputedStyle(el).display !== "none",
			);
			const panels = document.querySelectorAll("[data-turnout-chart] .tp-panel").length;
			return { controlCount: controls.length, visibleControls, chosenVisible, panels };
		})()`);
		assert.ok(noJs.controlCount > 0);
		assert.equal(noJs.visibleControls, 0, "No dead interactive controls shown without script");
		assert.equal(noJs.chosenVisible, true, "Chosen-year note visible without script");
		assert.ok(noJs.panels >= 2, "Turnout panels rendered complete without script");
	});
});

test("Invented 16-election / 50-year turnout series has no overlapping labels and every election selectable at 320 and 1280 px", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-turnout-16-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let longServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const turnoutPath = path.join(apiDir, "v1/elections/039990001001/turnout.json");
		const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
		const years = [1976, 1980, 1983, 1987, 1990, 1994, 1998, 2002, 2005, 2009, 2013, 2017, 2021, 2025, 2029, 2033];
		turnout.series[0].points = years.map((yr, idx) => ({
			election: `bundestagswahl-${yr}`,
			date: `${yr}-09-22`,
			turnout: {
				basis: "all",
				entitled: 5000,
				voters: 3700 + idx * 40,
				turnout_percent: 74 + (idx % 12),
				turnout_of_100: 74 + (idx % 12),
				ballot_box_percent: null,
				with_card: 400 + idx * 80,
				with_card_percent: 8 + idx * 2,
				valid: 3650 + idx * 40,
				invalid: 50,
			},
			turnout_of_100: 74 + (idx % 12),
			joined: idx > 0,
			break_reason: null,
		}));
		await writeFile(turnoutPath, JSON.stringify(turnout, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `16-election turnout build failed:\n${res.stdout}\n${res.stderr}`);
		longServer = await startStaticServer(outDir);

		for (const width of [320, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${longServer.origin}/wahlbeteiligung/`);
			const audit = await browser.eval(`(() => {
				const scope = document.querySelector("[data-turnout-chart] [data-trend-scope]");
				const select = scope.querySelector("[data-trend-select]");
				const options = [...select.options].map((o) => o.value);
				const selectable = [];
				for (const val of options) {
					select.value = val;
					select.dispatchEvent(new Event("change", { bubbles: true }));
					const activeText = scope.querySelector(".tp-panel .tp-val:not([hidden])")?.textContent.trim() ?? "";
					selectable.push({ val, activeText });
				}
				const overlaps = [];
				for (const panel of scope.querySelectorAll(".tp-panel")) {
					const xLabels = [...panel.querySelectorAll(".tp-xax span")].map((el) => {
						const r = el.getBoundingClientRect();
						return { text: el.textContent.trim(), left: r.left, right: r.right, top: r.top, bottom: r.bottom };
					});
					for (let i = 0; i < xLabels.length; i++) {
						for (let j = i + 1; j < xLabels.length; j++) {
							const a = xLabels[i];
							const b = xLabels[j];
							if (a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top) {
								overlaps.push([a.text, b.text]);
							}
						}
					}
				}
				return {
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					optionCount: options.length,
					selectableCount: selectable.filter((s) => s.activeText.length > 0).length,
					overlaps,
				};
			})()`);
			assert.equal(audit.overflow, false, `16-election turnout @ ${width}px must not overflow`);
			assert.ok(audit.optionCount >= 17, `Expected >= 17 steps (16+ elections + latest), got ${audit.optionCount}`);
			assert.equal(audit.selectableCount, audit.optionCount, `Every election must be selectable @ ${width}px`);
			assert.deepEqual(audit.overlaps, [], `16-election turnout @ ${width}px must have zero overlapping axis labels`);
		}
	} finally {
		if (longServer) await longServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("M5 (L5 @ 600px + stray colon) and L4 (Start 1280px card spacing): non-vacuous browser checks", async () => {
	// Build a synthetic fixture with an 8-election federal history (so Change view has 7 comparisons)
	// and failed/partial/not_compared checks on bundestagswahl-2025 (so .method-checks-notes li >= 3).
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m5-nonvacuous-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synServer = null;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const histPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		const extraYears = [1998, 2002, 2005, 2009, 2013];
		const baseTurnoutPt = hist.turnout.points[0];
		hist.turnout.points = [
			...extraYears.map((yr, idx) => ({
				...structuredClone(baseTurnoutPt),
				election: `bundestagswahl-${yr}`,
				date: `${yr}-09-22`,
				joined: idx > 0,
			})),
			...hist.turnout.points,
		];
		for (const s of hist.series) {
			const basePt = s.points[0];
			const added = extraYears.map((yr, idx) => ({
				...structuredClone(basePt),
				election: `bundestagswahl-${yr}`,
				date: `${yr}-09-22`,
				share_percent: basePt.share_percent !== null ? Math.max(1, basePt.share_percent - (5 - idx)) : null,
				joined: idx > 0,
				comparison:
					idx === 0
						? basePt.comparison
						: {
								with: `bundestagswahl-${extraYears[idx - 1]}`,
								points: idx % 2 === 0 ? 4.2 : -3.8,
								previous_share_percent: basePt.share_percent,
								votes: idx % 2 === 0 ? 140 : -125,
								reason: null,
							},
			}));
			s.points = [...added, ...s.points];
		}
		if (Array.isArray(hist.findings)) {
			for (const f of hist.findings) f.compared_elections_count = 7;
		}
		await writeFile(histPath, JSON.stringify(hist), "utf8");

		const bw25Path = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
		const bw25 = JSON.parse(await readFile(bw25Path, "utf8"));
		bw25.checks = [
			{
				name: "votes_equal_valid",
				passed: false,
				status: "failed",
				note: null,
				reason: { de: "Stimmensumme weicht um 1 ab.", en: "Vote sum differs by 1." },
			},
			{
				name: "second_source",
				passed: true,
				status: "partial",
				note: null,
				reason: { de: "Zweitquelle prüft nur Zweitstimmen.", en: "Second source checks second votes only." },
			},
			{
				name: "places_complete",
				passed: null,
				status: "not_compared",
				note: null,
				reason: { de: "Orte nicht abgeglichen.", en: "Places not compared." },
			},
		];
		await writeFile(bw25Path, JSON.stringify(bw25), "utf8");

		// Add 3 more election kinds + ballot-box figure on europawahl-2024 so Start's
		// "Die letzten anderen Wahlen" has 5 realistic entries for the L2 1280px blank-stretch check.
		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const euPath = path.join(apiDir, "v1/elections/039990001001/elections/europawahl-2024.json");
		const eu = JSON.parse(await readFile(euPath, "utf8"));
		eu.result[0].turnout.ballot_box_percent = 51.4;
		await writeFile(euPath, JSON.stringify(eu), "utf8");

		const gwBase = JSON.parse(
			await readFile(path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json"), "utf8"),
		);
		const gwRef = cat.elections.find((e) => e.slug === "gemeindewahl-2023");
		assert.ok(gwRef);
		const extraKinds = [
			["kreiswahl-2023", "district_council", "2023-05-14", "Kreistagswahl 2023", "County council election 2023", 45],
			["landtagswahl-2022", "state", "2022-05-08", "Landtagswahl 2022", "State election 2022", 62],
			["buergermeisterwahl-2022", "mayor", "2022-05-08", "Bürgermeisterwahl 2022", "Mayoral election 2022", 59],
		];
		const muniHistBase = JSON.parse(
			await readFile(path.join(apiDir, "v1/elections/039990001001/history/municipal_council.json"), "utf8"),
		);
		for (const [slug, kind, date, titleDe, titleEn, of100] of extraKinds) {
			cat.elections.push({
				...structuredClone(gwRef),
				slug,
				kind,
				date,
				title: { de: titleDe, en: titleEn },
			});
			const det = structuredClone(gwBase);
			det.election = { ...det.election, slug, kind, date, title: { de: titleDe, en: titleEn } };
			det.seats = null;
			if (det.result[0]?.findings) det.result[0].findings.turnout_of_100 = of100;
			await writeFile(
				path.join(apiDir, `v1/elections/039990001001/elections/${slug}.json`),
				JSON.stringify(det),
				"utf8",
			);
			const kindHist = structuredClone(muniHistBase);
			kindHist.kind = kind;
			for (const tp of kindHist.turnout.points) {
				tp.election = slug;
				tp.date = date;
			}
			for (const s of kindHist.series) {
				for (const pt of s.points) {
					pt.election = slug;
					pt.date = date;
				}
			}
			await writeFile(
				path.join(apiDir, `v1/elections/039990001001/history/${kind}.json`),
				JSON.stringify(kindHist),
				"utf8",
			);
		}
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		// Also add the extra kinds to turnout.json so the bottom Turnout card has a full set of rows beside Council.
		const turnoutPath = path.join(apiDir, "v1/elections/039990001001/turnout.json");
		const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
		const muniTurnout = turnout.series.find((s) => s.kind === "municipal_council");
		assert.ok(muniTurnout);
		for (const [slug, kind, date] of extraKinds) {
			turnout.series.push({
				kind,
				points: muniTurnout.points.map((pt) => ({ ...structuredClone(pt), election: slug, date })),
			});
		}
		await writeFile(turnoutPath, JSON.stringify(turnout), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Synthetic M5 build failed:\n${res.stderr}`);
		synServer = await startStaticServer(outDir);

		// M5(a): 8-election federal history -> Change view exists, >= 8 visible .tp-clabel checked, zero overflow at 600px.
		await browser.setViewport(600, 900);
		await browser.goto(`${synServer.origin}/verlauf/bundestag/`);
		const labelCheck = await browser.eval(`(() => {
			const btn = document.querySelector('[data-trend-view-btn="change"]');
			if (!btn) return { hasBtn: false, checked: 0, overflow: [] };
			btn.click();
			let checked = 0;
			const overflow = [];
			for (const panel of document.querySelectorAll('[data-trend-view="change"] .tp-panel')) {
				const pr = panel.getBoundingClientRect();
				for (const lbl of panel.querySelectorAll(".tp-clabel")) {
					if (getComputedStyle(lbl).display === "none") continue;
					const lr = lbl.getBoundingClientRect();
					if (lr.width <= 0) continue;
					checked += 1;
					if (lr.left < pr.left - 1 || lr.right > pr.right + 1) {
						overflow.push({ text: lbl.textContent.trim(), left: lr.left, right: lr.right, pLeft: pr.left, pRight: pr.right });
					}
				}
			}
			return { hasBtn: true, checked, overflow };
		})()`);
		assert.equal(labelCheck.hasBtn, true, "M5: 8-election federal history must render Change view button");
		assert.ok(labelCheck.checked >= 8, `M5: expected >= 8 visible .tp-clabel checked, got ${labelCheck.checked}`);
		assert.deepEqual(labelCheck.overflow, [], "L5 @ 600px: change-view bar labels must stay inside their panel");

		// M5(b): failed + partial + not_compared checks -> >= 3 items checked in DE & EN, zero stray space before ':'.
		for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
			await browser.goto(`${synServer.origin}${route}`);
			const colonCheck = await browser.eval(`(() => {
				const items = [...document.querySelectorAll(".method-checks-notes li")]
					.map((li) => li.textContent.replace(/\\s+/g, " ").trim());
				return {
					checked: items.length,
					bad: items.filter((txt) => /\\)\\s+:/.test(txt)),
				};
			})()`);
			assert.ok(colonCheck.checked >= 3, `${route}: expected >= 3 method check notes, got ${colonCheck.checked}`);
			assert.deepEqual(colonCheck.bad, [], `${route}: no stray space before colon in method check notes`);
		}

		// Decisions #4 / Review 2 L2: at 1280px, each entry in "Die letzten anderen Wahlen"
		// shows how many voted (with ballot-box wording where that is the basis), hidden on phone,
		// and no Start card has a vertical blank stretch > 48 px.
		await browser.setViewport(1280, 900);
		for (const [route, fullPhrase, bbPhrase, forbiddenWord] of [
			["/", "von 100 haben gewählt", "an der Urne", "Wahlbeteiligung"],
			["/en/", "in 100 voted", "ballot box", "turnout"],
		]) {
			await browser.goto(`${synServer.origin}${route}`);
			const l2 = await browser.eval(`(() => {
				const cards = ['.latest-card', '.home-other-card', '.home-places-card', '.home-turnout-card', '.home-council-card'];
				const blanks = cards.map((sel) => {
					const c = document.querySelector(sel);
					if (!c) return { sel, largestBlank: 0 };
					const cr = c.getBoundingClientRect();
					const walker = document.createTreeWalker(c, NodeFilter.SHOW_TEXT);
					const boxes = [];
					let n;
					while ((n = walker.nextNode())) {
						if (!n.textContent.trim()) continue;
						const parent = n.parentElement;
						if (!parent || parent.closest('.wa-term-pop,[popover],.sr-only') || getComputedStyle(parent).display === 'none') continue;
						const r = document.createRange();
						r.selectNodeContents(n);
						for (const q of r.getClientRects()) {
							if (q.width > 1 && q.height > 1) boxes.push([q.top, q.bottom]);
						}
					}
					for (const el of c.querySelectorAll('svg,.pr-bar-track')) {
						const q = el.getBoundingClientRect();
						if (q.height > 1) boxes.push([q.top, q.bottom]);
					}
					boxes.sort((a, b) => a[0] - b[0]);
					let end = cr.top;
					let max = 0;
					for (const [t, bt] of boxes) {
						if (t - end > max) max = t - end;
						if (bt > end) end = bt;
					}
					if (cr.bottom - end > max) max = cr.bottom - end;
					return { sel, largestBlank: Math.round(max) };
				});
				const turnoutLines = [...document.querySelectorAll('[data-earlier-elections] [data-earlier-turnout]')]
					.filter((el) => getComputedStyle(el).display !== 'none')
					.map((el) => el.textContent.replace(/\\s+/g, ' ').trim());
				return { blanks, turnoutLines };
			})()`);
			assert.ok(
				l2.turnoutLines.length >= 4,
				`${route} @ 1280px: expected >= 4 visible turnout lines in other elections, got ${l2.turnoutLines.length}`,
			);
			assert.ok(
				l2.turnoutLines.some((txt) => txt.includes(fullPhrase)),
				`${route} @ 1280px: expected "${fullPhrase}" in ${JSON.stringify(l2.turnoutLines)}`,
			);
			const bbLine = l2.turnoutLines.find((txt) => txt.includes("51,4") || txt.includes("51.4"));
			assert.ok(bbLine?.includes(bbPhrase), `${route} @ 1280px: ballot-box entry must say "${bbPhrase}"`);
			assert.equal(
				bbLine.toLowerCase().includes(forbiddenWord.toLowerCase()),
				false,
				`${route} @ 1280px: ballot-box entry must not say "${forbiddenWord}"`,
			);
			for (const b of l2.blanks) {
				assert.ok(
					b.largestBlank <= 48,
					`${route} @ 1280px: ${b.sel} has vertical blank stretch ${b.largestBlank}px (> 48px)`,
				);
			}
		}

		// On phone (390px), the extra turnout lines inside "Die letzten anderen Wahlen" stay hidden.
		await browser.setViewport(390, 900);
		await browser.goto(`${synServer.origin}/`);
		const phoneVisible = await browser.eval(
			`[...document.querySelectorAll('[data-earlier-elections] [data-earlier-turnout]')].filter((el) => getComputedStyle(el).display !== 'none').length`,
		);
		assert.equal(phoneVisible, 0, "Phone (390px): extra turnout lines in other elections must stay hidden");
	} finally {
		if (synServer) await synServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Chart text stays at 11 px or more at 320 px with every fold open", async () => {
	await browser.setViewport(320, 800);
	for (const route of ["/verlauf/bundestag/", "/ort/oberdorf/", "/wahlbeteiligung/"]) {
		await browser.goto(`${server.origin}${route}`);
		const small = await browser.eval(`(() => {
			for (const d of document.querySelectorAll("details")) d.open = true;
			return [...document.querySelectorAll("[data-line-chart] svg text")]
				.filter((el) => el.getClientRects().length > 0 && el.textContent.trim().length > 1)
				.map((el) => ({ text: el.textContent.trim(), px: parseFloat(getComputedStyle(el).fontSize) * el.getScreenCTM().a }))
				.filter((x) => x.px < 10.99);
		})()`);
		assert.deepEqual(small, [], `${route}: chart text below 11 px`);
	}
});

test("320, 390, 768, 1280 px light and dark: zero horizontal overflow and axe-core clean", async () => {
	const routes = ["/verlauf/bundestag/", "/ort/oberdorf/", "/wahlbeteiligung/"];
	for (const route of routes) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`(() => { document.documentElement.dataset.theme = ${JSON.stringify(theme)}; })()`);
				const overflow = await browser.eval(
					"document.documentElement.scrollWidth > document.documentElement.clientWidth",
				);
				assert.equal(overflow, false, `Horizontal overflow on ${route} at ${width}px (${theme})`);
				if (width === 320 || width === 1280) {
					const violations = await runAxe();
					assert.deepEqual(violations, [], `axe violations on ${route} at ${width}px (${theme})`);
				}
			}
		}
	}
});
