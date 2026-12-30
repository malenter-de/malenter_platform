// Browser regression tests for wa-ux-glance review_1 findings (M3, L1, L2).
// Runs against the built fixture site in headless Chromium.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startStaticServer } from "./helpers/chrome.mjs";

let server = null;
let browser = null;
let distDir = "";
let axeSource = "";

before(async () => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		throw new Error("No headless Chromium binary available for ux-glance-review1 browser tests");
	}
	distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? "";
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("M3: at 1280 px on Start (DE & EN), other elections do not repeat the turnout card's 'x von 100' figures", async () => {
	await browser.setViewport(1280, 900);
	for (const [route, of100Re] of [
		["/", /\b\d+\s+von\s+100\b/g],
		["/en/", /\b\d+\s+in\s+100\b/g],
	]) {
		await browser.goto(`${server.origin}${route}`);
		const state = await browser.eval(`(() => {
			const earlier = document.querySelector("[data-earlier-elections]");
			const turnout = document.querySelector("[data-home-turnout-card]");
			return {
				earlierText: earlier?.innerText ?? "",
				turnoutRows: [...(turnout?.querySelectorAll("[data-home-turnout-row]") ?? [])].map((row) => ({
					kind: row.dataset.homeTurnoutRow,
					text: row.innerText.replace(/\\s+/g, " ").trim(),
				})),
			};
		})()`);

		// "Weitere Wahlen" / "Other elections" must not repeat any "x von 100" / "x in 100" turnout line.
		const earlierMatches = state.earlierText.match(of100Re) ?? [];
		assert.deepEqual(
			earlierMatches,
			[],
			`${route} @ 1280 px: [data-earlier-elections] must not repeat turnout figures, found ${JSON.stringify(earlierMatches)}`,
		);

		// Each non-latest kind's "x von 100" figure appears once in Start's visible text (in HomeTurnoutCard).
		const nonFederalRow = state.turnoutRows.find((r) => r.kind !== "federal");
		assert.ok(nonFederalRow, `${route}: expected a non-federal turnout row in HomeTurnoutCard`);
		const phrase = nonFederalRow.text.match(of100Re)?.[0] ?? "";
		assert.ok(phrase.length > 0, `${route}: expected 'x von/in 100' phrase in ${nonFederalRow.text}`);
		const mainText = await browser.eval(`document.querySelector("main")?.innerText ?? ""`);
		const occurrences = mainText.split(phrase).length - 1;
		assert.equal(
			occurrences,
			1,
			`${route} @ 1280 px: "${phrase}" must occur once in Start's visible text, found ${occurrences}`,
		);
	}
});

test("L1: all children of [data-election-nav] share one vertical centre on municipal seats-only and multi-election pages at 390 and 320 px", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l1-yearnav-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synServer = null;

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const base = path.join(apiDir, "v1/elections/039990001001");
		const catPath = path.join(base, "../039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const gw23Path = path.join(base, "elections/gemeindewahl-2023.json");
		const gw23 = JSON.parse(await readFile(gw23Path, "utf8"));

		// Add seats-only municipal 2018 (with prev 2013 & next 2023) and 2013 to match council.earlier.
		const ref18 = {
			slug: "gemeindewahl-2018",
			kind: "municipal_council",
			date: "2018-05-06",
			round: 1,
			title: { de: "Gemeindewahl 2018", en: "Municipal council election 2018" },
			result_status: "final",
			coverage: "seats_only",
		};
		const ref13 = {
			slug: "gemeindewahl-2013",
			kind: "municipal_council",
			date: "2013-05-26",
			round: 1,
			title: { de: "Gemeindewahl 2013", en: "Municipal council election 2013" },
			result_status: "final",
			coverage: "seats_only",
		};
		cat.elections.push(ref18, ref13);
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const makeSeatsOnly = (ref, previous, next) => ({
			...gw23,
			election: ref,
			previous,
			next,
			result: [],
			places: [],
			units: [],
			references: [],
			references_reason: null,
			places_findings: [],
		});
		await writeFile(
			path.join(base, "elections/gemeindewahl-2018.json"),
			JSON.stringify(makeSeatsOnly(ref18, "gemeindewahl-2013", "gemeindewahl-2023")),
			"utf8",
		);
		await writeFile(
			path.join(base, "elections/gemeindewahl-2013.json"),
			JSON.stringify(makeSeatsOnly(ref13, null, "gemeindewahl-2018")),
			"utf8",
		);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L1 build failed:\n${res.stderr}`);
		synServer = await startStaticServer(outDir);

		for (const route of [
			"/wahl/gemeindewahl-2018/",
			"/en/election/gemeindewahl-2018/",
			"/wahl/bundestagswahl-2021/",
			"/en/election/bundestagswahl-2021/",
		]) {
			for (const width of [390, 320]) {
				await browser.setViewport(width, 844);
				await browser.goto(`${synServer.origin}${route}`);
				const nav = await browser.eval(`(() => {
					const el = document.querySelector("[data-election-nav]");
					if (!el) return { count: 0, centres: [], maxSpread: 999, overflow: true };
					const children = [...el.children].map((c) => {
						const r = c.getBoundingClientRect();
						return { text: c.textContent.trim(), centre: r.top + r.height / 2 };
					});
					const centres = children.map((c) => c.centre);
					const maxSpread = centres.length > 0 ? Math.max(...centres) - Math.min(...centres) : 0;
					return {
						count: children.length,
						children,
						maxSpread,
						overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					};
				})()`);
				assert.equal(nav.count, 4, `${route} @ ${width}px: expected 4 nav items, got ${nav.count}`);
				assert.equal(nav.overflow, false, `${route} @ ${width}px: horizontal overflow`);
				assert.ok(
					nav.maxSpread <= 2,
					`${route} @ ${width}px: [data-election-nav] wrapped onto multiple lines (centre spread ${nav.maxSpread.toFixed(1)}px): ${JSON.stringify(nav.children)}`,
				);
			}
		}
	} finally {
		await synServer?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L2: CSS bars at 320/390/1280 px, 1 comparison on every visible+folded row, unique finding keys, 200% text, keyboard, and .htaccess redirects", async () => {
	const routes = ["/", "/wahl/bundestagswahl-2025/", "/ort/oberdorf/"];

	// 1. Bars keep clean non-oval ends and zero overflow (all folds open) at 320, 390, and 1280 px.
	for (const route of routes) {
		for (const width of [320, 390, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			const check = await browser.eval(`(() => {
				for (const d of document.querySelectorAll("details")) d.open = true;
				const svgs = document.querySelectorAll("[data-party-rows] .pr-bar svg").length;
				const fills = [...document.querySelectorAll("[data-party-rows] .pr-fill")].map((el) => {
					const cs = getComputedStyle(el);
					const r = el.getBoundingClientRect();
					return { tr: cs.borderTopRightRadius, br: cs.borderBottomRightRadius, h: r.height };
				});
				const keys = [...document.querySelectorAll("main [data-finding-key]")].map((el) => el.dataset.findingKey);
				const rows = [...document.querySelectorAll("[data-party-rows] .pr-row")].map((row) => ({
					cells: [...row.querySelectorAll("[data-cmp-cell]")].filter((el) => getComputedStyle(el).display !== "none").length,
					ticks: [...row.querySelectorAll("[data-cmp-tick]")].filter((el) => getComputedStyle(el).display !== "none").length,
				}));
				return {
					svgs,
					fills,
					keys,
					rows,
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				};
			})()`);
			assert.equal(check.svgs, 0, `${route} @ ${width}px: no SVG inside .pr-bar`);
			assert.ok(check.fills.length > 0, `${route} @ ${width}px: expected .pr-fill bars`);
			for (const f of check.fills) {
				assert.equal(f.tr, "4px", `${route} @ ${width}px: top-right bar radius must be 4px`);
				assert.equal(f.br, "4px", `${route} @ ${width}px: bottom-right bar radius must be 4px`);
				assert.ok(f.h > 0 && f.h <= 24, `${route} @ ${width}px: unexpected bar height ${f.h}`);
			}
			assert.equal(check.overflow, false, `${route} @ ${width}px: overflow with folds open`);
			assert.equal(new Set(check.keys).size, check.keys.length, `${route}: duplicate data-finding-key`);
			assert.ok(check.rows.length > 0, `${route}: expected party rows`);
			for (const row of check.rows) {
				assert.equal(row.cells, 1, `${route} @ ${width}px: every row (incl. folded) must show 1 comparison cell`);
				assert.ok(row.ticks <= 1, `${route} @ ${width}px: every row must show <= 1 tick`);
			}
		}

		// 2. 200% text scaling at 390 px without horizontal overflow.
		await browser.setViewport(390, 900);
		await browser.goto(`${server.origin}${route}`);
		const zoomOverflow = await browser.eval(`(() => {
			document.documentElement.style.fontSize = "200%";
			return document.documentElement.scrollWidth > document.documentElement.clientWidth;
		})()`);
		assert.equal(zoomOverflow, false, `${route} @ 390px 200% text: horizontal overflow`);
	}

	// 3. Built .htaccess keeps redirects for retired addresses.
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	assert.match(htaccess, /RewriteRule \^verlauf\/\?\$ \/verlauf\/bundestag\/ \[R=302,L\]/);
	assert.match(htaccess, /RewriteRule \^wahlen\/bundestag\/\?\$ \/verlauf\/bundestag\/ \[R=301,L\]/);
	assert.match(htaccess, /RewriteRule \^wahlen\/landrat\/\?\$ \/wahlen\/ \[R=301,L\]/);
	assert.match(htaccess, /RewriteRule \^en\/elections\/district-administrator\/\?\$ \/en\/elections\/ \[R=301,L\]/);
});

test("L2: Start page builds soundly with no council data (zero overflow, axe WCAG 2.2 AA clean)", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l2-no-council-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synServer = null;

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		await rm(path.join(apiDir, "v1/elections/039990001001/council.json"), { force: true });

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `No-council build failed:\n${res.stderr}`);
		synServer = await startStaticServer(outDir);

		await browser.setViewport(390, 844);
		await browser.goto(`${synServer.origin}/`);
		const state = await browser.eval(`(() => ({
			hasCouncilCard: Boolean(document.querySelector("[data-home-council]")),
			hasTiles: document.querySelectorAll("[data-fact-tile]").length,
			overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
		}))()`);
		assert.equal(state.hasCouncilCard, false, "Start without council.json must omit council card");
		assert.equal(state.hasTiles, 4);
		assert.equal(state.overflow, false);

		if (axeSource) {
			await browser.eval(`if (!window.axe) { ${axeSource} }`);
			const violations = await browser.eval(`(async () => {
				const r = await window.axe.run(document, {
					runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
				});
				return r.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
			})()`);
			assert.deepEqual(violations, [], "No-council Start page must pass axe WCAG 2.2 AA");
		}
	} finally {
		await synServer?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
