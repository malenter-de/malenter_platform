// Live headless Chromium + axe-core verification for wa-web-places routes
// (Requirement 9):
// - Zero horizontal overflow at 320 px, 375 px, and 1280 px in light and dark
// - Zero axe-core accessibility violations across places, place, history, turnout
// - Full functionality without JavaScript (using withoutScript helper):
//   place switcher, folded small parties, kind switch, 320 px narrow SVG chart
// - Print media and forced-colors emulation (light + dark schemes).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const NEW_ROUTES = [
	"/orte/",
	"/en/places/",
	"/ort/oberdorf/",
	"/ort/erlenhagen-mitte/",
	"/en/place/oberdorf/",
	"/verlauf/bundestag/",
	"/en/history/federal/",
	"/wahlbeteiligung/",
	"/en/turnout/",
];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label, { skip = [] } = {}) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const result = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
			rules: ${JSON.stringify(Object.fromEntries(skip.map((rule) => [rule, { enabled: false }])))},
		});
		return r.violations.map(v => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map(n => n.html)
		}));
	})()`);
	assert.deepEqual(result, [], `${label}: axe-core found violations:\n${JSON.stringify(result, null, 2)}`);
}

test("new views have zero horizontal overflow and zero axe violations at 320, 375 and 1280 px in light & dark", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 375, 1280]) {
			await browser.setViewport(width, 900);
			const routes =
				width === 375 ? ["/orte/", "/ort/oberdorf/", "/verlauf/bundestag/", "/wahlbeteiligung/"] : NEW_ROUTES;
			for (const route of routes) {
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`(() => {
					document.documentElement.dataset.theme = ${JSON.stringify(theme)};
					return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
				})()`);

				const metrics = await browser.eval(`(() => ({
					scrollWidth: document.documentElement.scrollWidth,
					clientWidth: document.documentElement.clientWidth
				}))()`);
				assert.ok(
					metrics.scrollWidth <= metrics.clientWidth,
					`${route} (${theme} @ ${width}px): horizontal overflow (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);

				await runAxe(`${route} (${theme} @ ${width}px)`);
			}
		}
	}
});

test("places, charts, folded parties, and place switcher work without JavaScript (including 320 px narrow SVG)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		// 1. At 320 px on /ort/oberdorf/ without JS: narrow SVG is visible, wide SVG hidden, zero overflow.
		await page.setViewport(320, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const placeNoJs = await page.eval(`(() => {
			const wide = document.querySelector("[data-place-series-card] .chart-svg-wide");
			const narrow = document.querySelector("[data-place-series-card] .chart-svg-narrow");
			const switcher = document.querySelector("[data-place-switcher]");
			const switcherClosedBefore = Boolean(switcher) && !switcher.open;
			if (switcher) switcher.querySelector("summary").click();
			const switcherLinks = switcher ? switcher.querySelectorAll("a").length : 0;

			const folded = document.querySelector("[data-place-series-card] [data-folded-series]");
			const foldedClosedBefore = Boolean(folded) && !folded.open;
			if (folded) folded.querySelector("summary").click();
			const foldedOpenAfter = Boolean(folded?.open);

			const sourcesFold = document.querySelector("[data-sources-fold]");
			const sourcesClosedBefore = Boolean(sourcesFold) && !sourcesFold.open;
			if (sourcesFold) sourcesFold.querySelector("summary").click();
			const sourcesOpenAfter = Boolean(sourcesFold?.open);

			const breaksText = document.querySelector("[data-place-series-card] [data-chart-breaks]")?.textContent?.trim() ?? "";

			return {
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				wideHidden: Boolean(wide) && getComputedStyle(wide).display === "none",
				narrowVisible: Boolean(narrow) && getComputedStyle(narrow).display !== "none",
				switcherClosedBefore,
				switcherOpenAfter: Boolean(switcher?.open),
				switcherLinks,
				foldedClosedBefore,
				foldedOpenAfter,
				sourcesClosedBefore,
				sourcesOpenAfter,
				breaksText,
			};
		})()`);

		assert.equal(placeNoJs.overflow, false, "/ort/oberdorf/ @ 320px must not overflow without JS");
		assert.equal(placeNoJs.wideHidden, true, "Wide SVG must be hidden at 320px");
		assert.equal(placeNoJs.narrowVisible, true, "Narrow SVG must be visible at 320px");
		assert.equal(placeNoJs.switcherClosedBefore, true);
		assert.equal(placeNoJs.switcherOpenAfter, true, "Place switcher must open without JS");
		assert.equal(placeNoJs.switcherLinks, 3);
		assert.equal(placeNoJs.foldedClosedBefore, true);
		assert.equal(placeNoJs.foldedOpenAfter, true, "Folded parties <details> must open without JS");
		assert.equal(placeNoJs.sourcesClosedBefore, true, "Sources <details> must start closed");
		assert.equal(placeNoJs.sourcesOpenAfter, true, "Sources <details> must open without JS");
		assert.match(placeNoJs.breaksText, /Seefeld/, "Break reason must be readable without hover or JS");

		// 2. Kind switch link navigates to municipal council without JS.
		await page.goto(`${server.origin}/ort/oberdorf/gemeinde/`);
		const activeKind = await page.eval(
			`document.querySelector('[data-place-kind-switch] a[aria-current="page"]')?.textContent?.trim()`,
		);
		assert.equal(activeKind, "Gemeinde");
	});
});

test("print media and forced-colors mode work cleanly on place, history, and turnout views", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);

	// Print media hides switchers and CSV bar, keeps wide SVG visible, and opens folded sources.
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	const printMetrics = await browser.eval(`(() => ({
		switcherHidden: getComputedStyle(document.querySelector("[data-place-switcher]")).display === "none",
		kindSwitchHidden: getComputedStyle(document.querySelector("[data-place-kind-switch]")).display === "none",
		wideSvgVisible: getComputedStyle(document.querySelector("[data-place-series-card] .chart-svg-wide")).display !== "none",
		sourcesPrintVisible: (document.querySelector("[data-sources-fold] .source-item")?.getBoundingClientRect().height ?? 0) > 0,
	}))()`);
	assert.deepEqual(printMetrics, {
		switcherHidden: true,
		kindSwitchHidden: true,
		wideSvgVisible: true,
		sourcesPrintVisible: true,
	});

	// Forced-colors emulation (light + dark): axe-core clean & lines/markers rendered.
	for (const route of ["/ort/oberdorf/", "/verlauf/bundestag/", "/wahlbeteiligung/"]) {
		await browser.goto(`${server.origin}${route}`);
		for (const scheme of ["light", "dark"]) {
			await browser.send("Emulation.setEmulatedMedia", {
				media: "screen",
				features: [
					{ name: "forced-colors", value: "active" },
					{ name: "prefers-color-scheme", value: scheme },
				],
			});
			await runAxe(`${route} (forced-colors ${scheme})`, { skip: ["color-contrast"] });
			const fcCheck = await browser.eval(`(() => {
				const probe = document.createElement("span");
				probe.style.color = "CanvasText";
				probe.style.backgroundColor = "Canvas";
				document.body.append(probe);
				const canvasText = getComputedStyle(probe).color;
				const canvasBg = getComputedStyle(probe).backgroundColor;
				probe.remove();

				const lines = [...document.querySelectorAll(".line-chart-svg .series-line")];
				const lineStrokes = [...new Set(lines.map((el) => getComputedStyle(el).stroke))];
				const solidMarkers = [...document.querySelectorAll(".line-chart-svg .chart-marker:not(.is-hollow)")];
				const markerFills = [...new Set(solidMarkers.map((el) => getComputedStyle(el).fill))];
				const endLabels = [...document.querySelectorAll(".line-chart-svg .end-label")];
				const labelFills = [...new Set(endLabels.map((el) => getComputedStyle(el).fill))];
				return {
					canvasText,
					canvasBg,
					svgCount: lines.length,
					lineStrokes,
					markerFills,
					labelFills,
				};
			})()`);
			assert.ok(fcCheck.svgCount > 0, `${route}: expected rendered chart lines in forced-colors (${scheme})`);
			assert.deepEqual(
				fcCheck.lineStrokes,
				[fcCheck.canvasText],
				`${route} (forced-colors ${scheme}): .series-line stroke must equal CanvasText`,
			);
			assert.deepEqual(
				fcCheck.markerFills,
				[fcCheck.canvasText],
				`${route} (forced-colors ${scheme}): solid .chart-marker fill must equal CanvasText`,
			);
			assert.deepEqual(
				fcCheck.labelFills,
				[fcCheck.canvasText],
				`${route} (forced-colors ${scheme}): .end-label fill must equal CanvasText`,
			);
		}
	}
	await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
});

test("Decision 5: wrapped text links keep their trailing arrow with the last word", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/`);
		const checks = await browser.eval(`(() => {
			const out = [];
			for (const link of document.querySelectorAll("a.text-link")) {
				const arrow = link.querySelector("span[aria-hidden='true']");
				if (!arrow) continue;
				const textNode = [...link.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
				if (!textNode) continue;
				const range = document.createRange();
				range.selectNodeContents(textNode);
				const textRects = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0);
				const lastRect = textRects.at(-1);
				const arrowRect = arrow.getBoundingClientRect();
				out.push({
					text: link.textContent.trim(),
					lines: textRects.length,
					sameLine: Math.abs(arrowRect.top - lastRect.top) < 8 && Math.abs(arrowRect.bottom - lastRect.bottom) < 8,
					gapPx: arrowRect.left - lastRect.right,
					arrowDisplay: getComputedStyle(arrow).display,
				});
			}
			return out;
		})()`);

		assert.ok(checks.length >= 3, `Expected >= 3 arrow links on /, got ${checks.length}`);
		for (const item of checks) {
			assert.equal(item.sameLine, true, `@ ${width}px "${item.text}": arrow must stay on same line as last word`);
			assert.ok(
				item.gapPx >= -2 && item.gapPx < 16,
				`@ ${width}px "${item.text}": arrow must sit beside last word, got gap ${item.gapPx}px`,
			);
		}
		// Fonts set the same words a little wider or narrower from device to device, so
		// some width always holds the text and not the arrow: try them all.
		const lostArrows = await browser.eval(`(() => {
			const out = [];
			for (const link of document.querySelectorAll("a.text-link")) {
				const arrow = link.querySelector("span[aria-hidden='true']");
				const textNode = [...link.childNodes].find((n) => n.nodeType === Node.TEXT_NODE && n.textContent.trim().length > 0);
				if (!arrow || !textNode) continue;
				const range = document.createRange();
				range.selectNodeContents(textNode);
				for (let w = 140; w <= 420; w += 0.5) {
					link.style.width = w + "px";
					const last = [...range.getClientRects()].filter((r) => r.width > 0 && r.height > 0).at(-1);
					if (Math.abs(arrow.getBoundingClientRect().top - last.top) >= 8) {
						out.push(link.textContent.trim() + " @ " + w + "px");
						break;
					}
				}
				link.style.width = "";
			}
			return out;
		})()`);
		assert.deepEqual(lostArrows, [], `@ ${width}px: an arrow stands alone on a line`);
		const turnoutLink = checks.find((c) => c.text.includes("Wahlbeteiligung und Briefwahl im Verlauf"));
		assert.ok(turnoutLink, "Expected Wahlbeteiligung und Briefwahl im Verlauf link on /");
		if (width === 320) {
			assert.ok(turnoutLink.lines >= 2, "Expected turnout link to wrap at 320px so wrapping behavior is exercised");
		}
	}
});

test("Decision 7: district number never breaks away from its word in the membership table even when column is squeezed", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	for (const route of ["/ort/oberdorf/", "/ort/erlenhagen-mitte/"]) {
		await browser.goto(`${server.origin}${route}`);
		const cells = await browser.eval(`(() => {
			const out = [];
			for (const td of document.querySelectorAll("[data-place-membership] td.col-districts")) {
				const textNode = td.firstChild;
				if (!textNode || textNode.nodeType !== Node.TEXT_NODE) continue;
				const text = textNode.textContent;
				const match = text.match(/^(Wahlbezirke?\\s+\\d+)/);
				if (!match) continue;

				// Squeeze a probe cell to 5.5rem (narrow enough that a breaking ASCII space wraps).
				const probe = document.createElement("div");
				probe.style.width = "5.5rem";
				probe.style.font = getComputedStyle(td).font;
				probe.textContent = text;
				document.body.append(probe);
				const rActual = document.createRange();
				rActual.setStart(probe.firstChild, 0);
				rActual.setEnd(probe.firstChild, match[1].length);
				const actualLines = [...rActual.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;

				probe.textContent = text.replace(/\\s+/g, " ");
				const rControl = document.createRange();
				rControl.setStart(probe.firstChild, 0);
				rControl.setEnd(probe.firstChild, match[1].length);
				const controlLines = [...rControl.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;
				probe.remove();

				const rLive = document.createRange();
				rLive.setStart(textNode, 0);
				rLive.setEnd(textNode, match[1].length);
				const liveLines = [...rLive.getClientRects()].filter((r) => r.width > 0 && r.height > 0).length;

				out.push({ text, token: match[1], liveLines, actualLines, controlLines });
			}
			return out;
		})()`);
		assert.ok(cells.length > 0, `${route}: expected district cells`);
		for (const cell of cells) {
			assert.ok(cell.controlLines >= 2, `${route}: squeezed control with ASCII space must wrap to prove test validity`);
			assert.equal(
				cell.actualLines,
				1,
				`${route}: "${cell.token}" broke across ${cell.actualLines} lines when squeezed`,
			);
			assert.equal(cell.liveLines, 1, `${route}: "${cell.token}" broke across ${cell.liveLines} lines at 1280 px`);
		}
	}
});

test("Decision 8: /ort/<key>/ election rows stay compact on a 375 px phone with all figures intact", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(375, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const metrics = await browser.eval(`(() => {
		const rows = [...document.querySelectorAll(".place-election-row")];
		const heights = rows.map((r) => Math.round(r.getBoundingClientRect().height));
		const maxRow = Math.max(...heights);
		const allComplete = rows.every(
			(r) =>
				r.querySelector(".pe-link") &&
				r.querySelector(".pe-open") &&
				r.querySelectorAll(".pe-stat").length === 2 &&
				r.querySelectorAll(".top-chip").length === 3,
		);
		return {
			scrollHeight: document.documentElement.scrollHeight,
			overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
			rowCount: rows.length,
			maxRow,
			allComplete,
		};
	})()`);

	assert.equal(metrics.overflow, false, "/ort/oberdorf/ @ 375px must not overflow");
	assert.equal(metrics.allComplete, true, "Every election row must retain title, link, stats, and strongest three");
	assert.ok(
		metrics.maxRow <= 210,
		`Expected compact election row height <= 210 px at 375 px, got ${metrics.maxRow} px`,
	);
	// L5: measured 9930 px at 375 px + 5% (10427 px), including interactive year
	// readout, 6-party "Gewinne und Verluste" cards, folded place changes table,
	// and "So verschieden haben die Orte gewählt" strip chart with folded table.
	assert.ok(
		metrics.scrollHeight <= 10427,
		`Expected fixture /ort/oberdorf/ <= 10427 px at 375 px, got ${metrics.scrollHeight} px`,
	);
});

test("F1: opening folded-parties table (> 8 folded parties, 7 years) does not overflow at 320 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-f1-folded-table-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synthServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const extraYears = [
			{ election: "bundestagswahl-2002", date: "2002-09-22" },
			{ election: "bundestagswahl-2005", date: "2005-09-18" },
			{ election: "bundestagswahl-2009", date: "2009-09-27" },
			{ election: "bundestagswahl-2013", date: "2013-09-22" },
		];
		const widenSeriesContainer = (container) => {
			const sampleTurnout = container.turnout.points[0];
			container.turnout.points = [
				...extraYears.map((y) => ({
					...structuredClone(sampleTurnout),
					election: y.election,
					date: y.date,
				})),
				...container.turnout.points,
			];
			const templateFolded = container.series.find((s) => s.contest === "second_vote" && s.folded);
			for (let i = 1; i <= 5; i++) {
				const clone = structuredClone(templateFolded);
				clone.party = {
					...clone.party,
					key: `synth_small_${i}`,
					short_name: `Kleinliste ${i}`,
					name: `Kleine Partei ${i}`,
				};
				const samplePt = clone.points[0];
				clone.points = [
					...extraYears.map((y) => ({ ...structuredClone(samplePt), election: y.election, date: y.date })),
					...clone.points,
				];
				container.series.push(clone);
			}
		};

		const histPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		widenSeriesContainer(hist);
		await writeFile(histPath, JSON.stringify(hist));

		const placePath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		widenSeriesContainer(place.kinds.find((k) => k.kind === "federal"));
		await writeFile(placePath, JSON.stringify(place));

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Synthetic F1 build failed:\n${res.stderr}`);
		synthServer = await startStaticServer(outDir);

		await withoutScript(browser, async (page) => {
			await page.setViewport(320, 900);
			for (const route of ["/ort/oberdorf/", "/verlauf/bundestag/"]) {
				await page.goto(`${synthServer.origin}${route}`);
				const metrics = await page.eval(`(() => {
					const fold = document.querySelector("[data-folded-series]");
					if (fold) fold.querySelector("summary").click();
					const tableWrap = fold?.querySelector(".folded-table-wrap");
					return {
						hasTable: Boolean(tableWrap),
						open: Boolean(fold?.open),
						scrollWidth: document.documentElement.scrollWidth,
						clientWidth: document.documentElement.clientWidth,
					};
				})()`);
				assert.equal(metrics.hasTable, true, `${route}: expected folded table when > 8 folded parties`);
				assert.equal(metrics.open, true, `${route}: folded <details> must open without script`);
				assert.ok(
					metrics.scrollWidth <= metrics.clientWidth,
					`${route} @ 320px with folded table open overflows (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);
			}
		});
	} finally {
		if (synthServer) await synthServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("F2: every line chart with a break badge holds or references via aria-describedby its break reason", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const charts = await browser.eval(`(() => {
		const out = [];
		for (const block of document.querySelectorAll("[data-line-chart]")) {
			const badges = [...block.querySelectorAll(".chart-svg-wide .break-badge-text")].map((b) =>
				b.textContent.trim(),
			);
			if (badges.length === 0) continue;
			const svg = block.querySelector(".chart-svg-wide");
			const descId = svg?.getAttribute("aria-describedby") ?? "";
			const descEl = descId ? document.getElementById(descId) : null;
			const localPanel = block.querySelector("[data-chart-breaks]");
			const reasonText = (descEl?.textContent ?? localPanel?.textContent ?? "").trim();
			out.push({
				ariaLabel: svg?.getAttribute("aria-label") ?? "",
				badges,
				descId,
				hasDescEl: Boolean(descEl),
				reasonText,
			});
		}
		return out;
	})()`);

	assert.ok(charts.length >= 7, `Expected main chart + 6 paired charts with break badges, got ${charts.length}`);
	for (const c of charts) {
		assert.ok(
			c.hasDescEl,
			`${c.ariaLabel}: SVG with break badge must reference a break-reason element via aria-describedby`,
		);
		assert.match(c.reasonText, /Seefeld/, `${c.ariaLabel}: referenced break reason must explain the break`);
	}
});

test("Places M1: phone layout at 375 px preserves every unfolded party after the sixth via narrow extra fold", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m1-seven-unfolded-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let sevenServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const histPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		const seventh = hist.series.find((s) => s.contest === "second_vote" && s.party.key === "bsw");
		assert.ok(seventh, "Expected BSW in federal history fixture");
		seventh.folded = false;
		await writeFile(histPath, JSON.stringify(hist), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `7-unfolded build failed:\n${res.stderr}`);
		sevenServer = await startStaticServer(outDir);

		await withoutScript(browser, async (page) => {
			await page.setViewport(375, 900);
			await page.goto(`${sevenServer.origin}/verlauf/bundestag/`);
			const result = await page.eval(`(() => {
				const wideIds = [
					...document.querySelectorAll(
						"[data-history-chart] [data-line-chart] [data-chart-unit-panel='share'] .chart-svg-wide [data-series-id]",
					),
				].map((el) => el.dataset.seriesId);
				const primaryIds = [
					...document.querySelectorAll(
						"[data-history-chart] [data-line-chart] [data-chart-unit-panel='share'] .chart-svg-narrow [data-series-id]",
					),
				].map((el) => el.dataset.seriesId);
				const extraFold = document.querySelector("[data-history-chart] [data-narrow-extra-series]");
				if (extraFold) extraFold.querySelector("summary").click();
				const extraIds = extraFold
					? [...extraFold.querySelectorAll(".chart-svg-narrow-extra [data-series-id]")].map(
							(el) => el.dataset.seriesId,
						)
					: [];
				return {
					wideIds,
					primaryIds,
					extraIds,
					extraOpen: Boolean(extraFold?.open),
					extraVisible: Boolean(extraFold) && getComputedStyle(extraFold).display !== "none",
				};
			})()`);
			assert.equal(result.wideIds.length, 7, "Expected 7 unfolded series in wide chart");
			assert.equal(result.primaryIds.length, 6, "Phone primary SVG holds the first 6 parties");
			assert.equal(result.extraVisible, true, "Phone extra-parties fold must be visible at 375 px");
			assert.equal(result.extraOpen, true, "Phone extra-parties fold must open without script");
			assert.deepEqual(
				[...result.primaryIds, ...result.extraIds],
				result.wideIds,
				"Phone primary + extra chart must contain every unfolded party without dropping the 7th",
			);
		});
	} finally {
		if (sevenServer) await sevenServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
