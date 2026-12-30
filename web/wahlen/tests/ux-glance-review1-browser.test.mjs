// Browser regression tests for wa-ux-glance review_1 findings (M3, L1, L2).
// Runs against the built fixture site in headless Chromium.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

let server = null;
let browser = null;
let distDir = "";

before(async () => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		throw new Error("No headless Chromium binary available for ux-glance-review1 browser tests");
	}
	distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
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
