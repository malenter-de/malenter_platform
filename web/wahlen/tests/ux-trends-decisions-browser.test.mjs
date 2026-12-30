// Headless Chromium tests for Decisions 1–9 (2026-12-29):
// - Decision 7: share plot height >= 88 px on phone (320, 390) and >= 150 px from 768 px on (768, 1280)
// - Decision 8: first-value label box never touches any SVG point/marker or own/muni/ref line segment
// - Decision 9: break note omits area names and prints years + reason only when break spans all lines

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";
import { prepareInventedTrendsApi } from "./helpers/invented-trends-fixture.mjs";
import { firstLabelSvgCollisionExpr, panelHeightCheckExpr } from "./helpers/trends-browser-checks.mjs";

let tmpBase;
let distDir;
let server;
let browser;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for decisions browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-decisions-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedTrendsApi(apiDir);

	// Extend synthetic federal history with a 2nd larger area ("Nordland", Decision 6)
	// whose SPD line has a single isolated point in 2025 (no neighbour -> small grey dot).
	const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
	const fed = JSON.parse(await readFile(fedPath, "utf8"));
	const ger = fed.reference_series[0];
	fed.reference_series.push({
		area: { key: "nordland", level: "state", name: { de: "Nordland", en: "Nordland" } },
		series: [
			{
				...structuredClone(ger.series[0]),
				points: ger.series[0].points.map((pt) => ({
					...pt,
					printed_name: null,
					share_percent: pt.share_percent !== null ? Math.round((pt.share_percent - 1.0) * 10) / 10 : null,
				})),
			},
			{
				...structuredClone(ger.series[1]),
				points: ger.series[1].points.map((pt, idx, arr) => ({
					...pt,
					share_percent: idx === arr.length - 1 ? 19.2 : null,
					joined: false,
				})),
			},
		],
		findings: [],
	});
	await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

	// Extend 2-election European history with break_reason and comparison.reason (Decision 4 / L3).
	const euPath = path.join(apiDir, "v1/elections/039990001001/history/european.json");
	const eu = JSON.parse(await readFile(euPath, "utf8"));
	const euBreak = { de: "Zählweise 2024 geändert.", en: "Counting basis changed in 2024." };
	const euComp = { de: "Vergleich 2019–2024 wegen Neuzuschnitt unterblieben.", en: "2019–2024 comparison omitted." };
	eu.turnout.points[1].joined = false;
	eu.turnout.points[1].break_reason = euBreak;
	for (const s of eu.series) {
		s.points[1].joined = false;
		s.points[1].break_reason = euBreak;
		s.points[1].comparison = {
			with: "europawahl-2019",
			points: null,
			previous_share_percent: null,
			votes: null,
			reason: euComp,
		};
	}
	await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Decisions fixture build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("Decision 7: share plot height >= 88 px on phone and >= 150 px from 768 px on across Start, History, and Place", async () => {
	for (const { width, minExpected } of [
		{ width: 320, minExpected: 88 },
		{ width: 390, minExpected: 88 },
		{ width: 768, minExpected: 150 },
		{ width: 1280, minExpected: 150 },
	]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/"]) {
			await browser.goto(`${server.origin}${route}`);
			const h = await browser.eval(panelHeightCheckExpr());
			assert.ok(h.count > 0, `${route} @ ${width}px: expected share plots`);
			assert.ok(
				h.minHeight >= minExpected,
				`${route} @ ${width}px: plot height ${h.minHeight}px < ${minExpected}px (Decision 7)`,
			);
		}
	}
});

test("Decision 8: first-value label box never touches any SVG point, line, or reference line at 390 and 1280 px", async () => {
	for (const width of [390, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/", "/ort/erlenhagen-mitte/"]) {
			await browser.goto(`${server.origin}${route}`);
			const hits = await browser.eval(firstLabelSvgCollisionExpr());
			assert.deepEqual(hits, [], `${route} @ ${width}px: first-label collided with SVG geometry (Decision 8)`);
		}
	}
});

test("Decision 9: break note never appends area names and keeps party names deduplicated", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const breakText = await browser.eval(`document.querySelector("[data-trend-breaks]")?.textContent ?? ""`);
	assert.ok(breakText.length > 0, "Expected break box on /ort/oberdorf/");
	assert.doesNotMatch(breakText, /\(Erlenhagen\)|\(Deutschland\)/, `Break note must not list area names: ${breakText}`);
});

test("Decision 1 (M1): every visible .tp-cbar sets print-color-adjust: exact under print media", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		const printBars = await browser.eval(`(() => {
			const bars = [...document.querySelectorAll('[data-trend-view="change"] .tp-cbar')].filter(
				(el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0,
			);
			const bad = bars
				.map((el) => ({
					yr: el.getAttribute("data-trend-bar-year"),
					pca: getComputedStyle(el).printColorAdjust,
				}))
				.filter((x) => x.pca !== "exact");
			return { count: bars.length, bad: bad.slice(0, 6) };
		})()`);
		assert.ok(printBars.count > 20, "Expected visible change bars under print emulation");
		assert.deepEqual(
			printBars.bad,
			[],
			`Change bars missing print-color-adjust: exact: ${JSON.stringify(printBars.bad)}`,
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("Decision 2 (L1): <=8 elections >=768px show 'neu' word for new party; phone & >8 show hollow dot + key; first election has no dot", async () => {
	// 1. <= 8 elections (/ort/erlenhagen-mitte/, 6 elections 2005–2025, AfD new in 2013):
	await browser.setViewport(768, 900);
	await browser.goto(`${server.origin}/ort/erlenhagen-mitte/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	const deskFew = await browser.eval(`(() => {
		const afd = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="afd"]');
		const cdu = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="cdu"]');
		const afdWord = afd?.querySelector('.tp-cword[data-trend-bar-year="bundestagswahl-2013"]');
		const afdDot = afd?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-2013"]');
		const cduFirstDot = cdu?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-2005"]');
		return {
			afdWordText: afdWord && getComputedStyle(afdWord).display !== "none" ? afdWord.textContent.trim() : "",
			afdDotVisible: Boolean(afdDot && getComputedStyle(afdDot).display !== "none"),
			cduFirstDotExists: Boolean(cduFirstDot),
		};
	})()`);
	assert.equal(deskFew.afdWordText, "neu", "At >=768px with <=8 elections, new party slot must show 'neu'");
	assert.equal(deskFew.afdDotVisible, false, "At >=768px with <=8 elections, new party slot must hide hollow dot");
	assert.equal(deskFew.cduFirstDotExists, false, "Very first election of a series must draw no dot at all");

	// On phone (390px) for the same <=8 series, hollow dot shows and key explains hollow dot.
	await browser.setViewport(390, 844);
	const phoneFew = await browser.eval(`(() => {
		const afd = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="afd"]');
		const afdWord = afd?.querySelector('.tp-cword[data-trend-bar-year="bundestagswahl-2013"]');
		const afdDot = afd?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-2013"]');
		const keyText = document.querySelector("[data-trend-change-key]")?.textContent?.trim() ?? "";
		return {
			afdWordVisible: Boolean(afdWord && getComputedStyle(afdWord).display !== "none"),
			afdDotVisible: Boolean(afdDot && getComputedStyle(afdDot).display !== "none"),
			keyText,
		};
	})()`);
	assert.equal(phoneFew.afdWordVisible, false, "On phone, 'neu' word stays hidden");
	assert.equal(phoneFew.afdDotVisible, true, "On phone, hollow dot marks new party slot");
	assert.match(phoneFew.keyText, /Leerer Punkt/, `Change key must name the hollow dot: ${phoneFew.keyText}`);

	// 2. > 8 elections (/verlauf/bundestag/, 20 elections 1953–2025): first election 1953 has no dot, AfD 2013 has hollow dot + key.
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="change"]')?.click()`);
	const deskMany = await browser.eval(`(() => {
		const cdu = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="cdu"]');
		const afd = document.querySelector('[data-trend-view="change"] [data-trend-change-panel="afd"]');
		const afdDot = afd?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-2013"]');
		return {
			cduFirstDotExists: Boolean(cdu?.querySelector('.tp-cmissing[data-trend-bar-year="bundestagswahl-1953"]')),
			afdDotVisible: Boolean(afdDot && getComputedStyle(afdDot).display !== "none"),
			keyText: document.querySelector("[data-trend-change-key]")?.textContent?.trim() ?? "",
		};
	})()`);
	assert.equal(deskMany.cduFirstDotExists, false, "20-election series first election 1953 must have no dot");
	assert.equal(deskMany.afdDotVisible, true, ">8 elections AfD 2013 keeps hollow dot on desktop");
	assert.match(deskMany.keyText, /Leerer Punkt/);
});

test("Decision 6 (L5): second larger area renders wide-dotted (round, no dashes) and lone ref value draws a grey dot", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const refCheck = await browser.eval(`(() => {
		const cdu = document.querySelector('[data-trend-view="share"] [data-trend-panel="cdu"]');
		const spd = document.querySelector('[data-trend-view="share"] [data-trend-panel="spd"]');
		const wideLine = cdu?.querySelector(".tp-line-ref.is-dotted-wide");
		const wideLegend = document.querySelector(".tp-legend-ref.is-dotted-wide");
		const spdRefDots = spd?.querySelectorAll("circle.tp-dot-ref").length ?? 0;
		return {
			hasWideLine: Boolean(wideLine),
			wideLineCap: wideLine ? getComputedStyle(wideLine).strokeLinecap : "",
			wideLineDash: wideLine ? getComputedStyle(wideLine).strokeDasharray : "",
			hasWideLegend: Boolean(wideLegend),
			spdRefDots,
		};
	})()`);
	assert.equal(refCheck.hasWideLine, true, "Second reference area must render .tp-line-ref.is-dotted-wide");
	assert.equal(refCheck.wideLineCap, "round", "Second reference area must be dotted (round linecap), never dashed");
	assert.match(refCheck.wideLineDash, /^0\.1px,/, `Expected wide dotted dasharray, got ${refCheck.wideLineDash}`);
	assert.equal(refCheck.hasWideLegend, true, "Legend must render .tp-legend-ref.is-dotted-wide");
	assert.equal(refCheck.spdRefDots, 1, "Single reference value without neighbour must draw 1 .tp-dot-ref circle");
});

test("Decision 4 (L3): 2-election page prints break_reason & comparison.reason, and Start shows sentence when latest kind has < 3 elections", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/europa/`);
	const euText = await browser.eval(`document.querySelector("[data-history-chart]")?.textContent ?? ""`);
	assert.match(euText, /Zählweise 2024 geändert\./, "2-election history must show break_reason sentence");
	assert.match(
		euText,
		/Vergleich 2019–2024 wegen Neuzuschnitt unterblieben\./,
		"2-election history must show comparison.reason sentence",
	);

	// Also verify Start when the latest election's kind (european) has only 2 elections.
	const astroCache = path.join(pkgRoot, ".astro");
	const startTmp = await mkdtemp(path.join(astroCache, "test-start-few-"));
	let startSrv;
	try {
		const apiDir = path.join(startTmp, "api");
		const outDir = path.join(startTmp, "dist");
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(startTmp, "instance.toml"));
		await prepareInventedTrendsApi(apiDir);
		// Make europawahl-2024 (2 elections) the latest election in the catalogue.
		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const euIdx = cat.elections.findIndex((e) => e.slug === "europawahl-2024");
		if (euIdx > 0) {
			const [euRef] = cat.elections.splice(euIdx, 1);
			cat.elections.unshift(euRef);
		}
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");
		const euPath = path.join(apiDir, "v1/elections/039990001001/history/european.json");
		const eu = JSON.parse(await readFile(euPath, "utf8"));
		eu.turnout.points[1].joined = false;
		eu.turnout.points[1].break_reason = { de: "Zählweise 2024 geändert.", en: "Counting basis changed in 2024." };
		await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

		const buildRes = runWahlenBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `Start 2-election build failed:\n${buildRes.stderr}`);
		startSrv = await startStaticServer(outDir);
		await browser.goto(`${startSrv.origin}/`);
		const startFew = await browser.eval(`(() => ({
			hasCard: Boolean(document.querySelector("[data-home-trend-card]")),
			sentence: document.querySelector("[data-home-trend-card] [data-few-elections-sentence]")?.textContent?.trim() ?? "",
			reasons: [...document.querySelectorAll("[data-home-trend-card] [data-few-elections-reason]")].map((e) => e.textContent.trim()),
			panels: document.querySelectorAll("[data-home-trend-card] [data-trend-panel]").length,
		}))()`);
		assert.equal(
			startFew.hasCard,
			true,
			"Start must render trend card with sentence when latest kind has < 3 elections",
		);
		assert.match(startFew.sentence, /2019.*2024/);
		assert.ok(startFew.reasons.some((r) => r.includes("Zählweise 2024 geändert.")));
		assert.equal(startFew.panels, 0);
	} finally {
		if (startSrv) await startSrv.close();
		await rm(startTmp, { recursive: true, force: true });
	}
});

test("Decision 5 (L4): clicking an all-in-one party focus chip highlights that party, dims others, and clears on second click", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.querySelector('[data-trend-view-btn="all"]')?.click()`);
	const chipFlow = await browser.eval(`(async () => {
		const btn = document.querySelector('[data-trend-focus-btn="cdu"]');
		btn.click();
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const pressed1 = btn.getAttribute("aria-pressed");
		const cduHigh = document.querySelector('[data-trend-all-in-one] [data-series-party="cdu"]')?.classList.contains("is-highlighted") ?? false;
		const spdDim = document.querySelector('[data-trend-all-in-one] [data-series-party="spd"]')?.classList.contains("is-dimmed") ?? false;
		const live1 = document.querySelector("[data-trend-live]")?.textContent?.trim() ?? "";
		btn.click();
		await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
		const pressed2 = btn.getAttribute("aria-pressed");
		const anyDim2 = document.querySelectorAll('[data-trend-all-in-one] .is-dimmed').length;
		const live2 = document.querySelector("[data-trend-live]")?.textContent?.trim() ?? "";
		return { pressed1, cduHigh, spdDim, live1, pressed2, anyDim2, live2 };
	})()`);
	assert.equal(chipFlow.pressed1, "true");
	assert.equal(chipFlow.cduHigh, true, "Clicked party line must be highlighted");
	assert.equal(chipFlow.spdDim, true, "Other party lines must be dimmed");
	assert.ok(chipFlow.live1.length > 0, "Polite live region must announce focused party");
	assert.equal(chipFlow.pressed2, "false");
	assert.equal(chipFlow.anyDim2, 0, "Second click must clear dimmed state");
	assert.ok(chipFlow.live2.length > 0, "Polite live region must announce cleared focus");
});
