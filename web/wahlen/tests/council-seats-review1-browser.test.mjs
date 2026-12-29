// Browser regression tests reproducing Review 1 M4 (small neutral seat segments
// in rendered SeatsSummary & Council strips) and L3 (stray spaces in
// "Neu besetzte Sitze" / "Seats filled anew").

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();
let tmpBase = null;
let server = null;
let browser = null;

before(async () => {
	if (!chromeBin) return;
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-review1-council-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

	// Inject a 27-seat municipal election with two small neutral groups (2/27 and 1/27)
	// into both gemeindewahl-2023.json (SeatsSummary) and council.json (Council strips).
	const seats27 = {
		total: 27,
		majority: 14,
		groups: [
			{ name: "CDU", party_key: "cdu", seats: 12, direct_seats: 8 },
			{ name: "SPD", party_key: "spd", seats: 7, direct_seats: 4 },
			{ name: "FDP", party_key: "fdp", seats: 3, direct_seats: 0 },
			{ name: "UBE", party_key: "ube", seats: 2, direct_seats: 1 },
			{ name: "GRÜNE", party_key: "gruene", seats: 2, direct_seats: 0 },
			{ name: "ZfE", party_key: "zukunft_erlen", seats: 1, direct_seats: 0 },
		],
	};

	const gwPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
	const gw = JSON.parse(await readFile(gwPath, "utf8"));
	gw.seats = seats27;
	await writeFile(gwPath, JSON.stringify(gw), "utf8");

	const councilPath = path.join(apiDir, "v1/elections/039990001001/council.json");
	const council = JSON.parse(await readFile(councilPath, "utf8"));
	council.earlier.push({
		election: "gemeindewahl-2008",
		date: "2008-05-25",
		source_url: council.earlier[0]?.source_url ?? "https://erlenhagen.example/wahlen/2008",
		seats: seats27,
	});
	await writeFile(councilPath, JSON.stringify(council), "utf8");

	const res = runWahlenBuild(apiDir, outDir);
	assert.equal(res.status, 0, `Synthetic council/seats build failed:\n${res.stderr}`);
	server = await startStaticServer(outDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("M4 (browser): every neutral segment in a seat bar or council strip with >= 2 neutral groups renders svg[data-marker-shape]", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(390, 900);
	await browser.goto(`${server.origin}/wahl/gemeindewahl-2023/`);
	const electionBar = await browser.eval(`(() => {
		const segs = [...document.querySelectorAll("[data-seats-summary] .seat-segment.is-neutral")];
		return segs.map((seg) => {
			const svg = seg.querySelector("svg[data-marker-shape]");
			const rect = svg ? svg.getBoundingClientRect() : null;
			return {
				shape: seg.getAttribute("data-seat-bar-shape"),
				hasSvg: Boolean(svg),
				svgWidth: rect ? rect.width : 0,
			};
		});
	})()`);
	assert.ok(electionBar.length >= 2, `Expected >= 2 neutral segments on election seat bar, got ${electionBar.length}`);
	for (const seg of electionBar) {
		assert.equal(
			seg.hasSvg,
			true,
			`Election seat bar neutral segment (${seg.shape}) must render svg[data-marker-shape]`,
		);
		assert.ok(seg.svgWidth >= 7, `Election seat bar neutral segment (${seg.shape}) svg must be visible`);
	}

	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const councilStrips = await browser.eval(`(() => {
		const out = [];
		for (const strip of document.querySelectorAll("[data-council-strip]")) {
			const neutrals = [...strip.querySelectorAll(".seat-strip-seg.is-neutral")];
			if (neutrals.length < 2) continue;
			out.push({
				year: strip.getAttribute("data-council-strip"),
				segments: neutrals.map((seg) => {
					const svg = seg.querySelector("svg[data-marker-shape]");
					const rect = svg ? svg.getBoundingClientRect() : null;
					return {
						shape: seg.getAttribute("data-strip-shape"),
						hasSvg: Boolean(svg),
						svgWidth: rect ? rect.width : 0,
					};
				}),
			});
		}
		return out;
	})()`);
	assert.ok(councilStrips.length >= 1, "Expected at least one council strip with >= 2 neutral segments");
	for (const strip of councilStrips) {
		for (const seg of strip.segments) {
			assert.equal(
				seg.hasSvg,
				true,
				`Council strip ${strip.year} neutral segment (${seg.shape}) must render svg[data-marker-shape]`,
			);
			assert.ok(seg.svgWidth >= 7, `Council strip ${strip.year} neutral segment (${seg.shape}) svg must be visible`);
		}
	}
});

test("L3 (browser): 'Neu besetzte Sitze' lines have no stray spaces before ':', inside '(...)', or orphaned '(' at line end", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 390, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of ["/gemeindevertretung/", "/en/municipal-council/"]) {
			await browser.goto(`${server.origin}${route}`);
			const lines = await browser.eval(`(() => {
				const rectOf = (el) => {
					if (!el) return null;
					const r = el.getBoundingClientRect();
					return { top: r.top, bottom: r.bottom, height: r.height };
				};
				return [...document.querySelectorAll("[data-council-change]")].map((li) => ({
					rawInnerText: li.innerText,
					flat: li.innerText.replace(/\\s+/g, " ").trim(),
					wrapRect: rectOf(li.querySelector(".change-notice-wrap")),
					linkRect: rectOf(li.querySelector(".change-notice-link")),
				}));
			})()`);
			assert.ok(lines.length >= 2, `${route}: expected >= 2 council change lines`);
			for (const line of lines) {
				assert.doesNotMatch(line.flat, /\s:/, `${route} @ ${width}px: stray space before ':' in "${line.flat}"`);
				assert.doesNotMatch(line.flat, /\(\s/, `${route} @ ${width}px: stray space after '(' in "${line.flat}"`);
				assert.doesNotMatch(line.flat, /\s\)/, `${route} @ ${width}px: stray space before ')' in "${line.flat}"`);
				assert.doesNotMatch(
					line.rawInnerText,
					/\(\s*$/m,
					`${route} @ ${width}px: orphaned '(' at line end in ${JSON.stringify(line.rawInnerText)}`,
				);
				if (line.wrapRect && line.linkRect) {
					assert.match(
						line.flat,
						/\([^\s)][^)]*[^\s(]\)/,
						`${route} @ ${width}px: expected tight '(Notice)' without inner spaces in "${line.flat}"`,
					);
					assert.ok(
						Math.abs(line.wrapRect.top - line.linkRect.top) < 4,
						`${route} @ ${width}px: notice '(' broke onto a different line than link`,
					);
				}
			}
		}
	}
});
