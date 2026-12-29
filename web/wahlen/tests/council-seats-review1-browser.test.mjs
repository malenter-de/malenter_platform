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

test("Decisions #6 (browser): every segment in a seat bar or council strip shows its seat number, and its mark beside it only where both fit", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(390, 900);
	await browser.goto(`${server.origin}/wahl/gemeindewahl-2023/`);
	const electionBar = await browser.eval(`(() => {
		const segs = [...document.querySelectorAll("[data-seats-summary] .seat-segment")];
		return segs.map((seg) => ({
			shape: seg.getAttribute("data-seat-bar-shape"),
			countText: seg.querySelector(".seat-seg-count")?.textContent?.trim() ?? "",
			hasSvg: Boolean(seg.querySelector("svg[data-marker-shape]")),
		}));
	})()`);
	assert.equal(electionBar.length, 6, `Expected 6 segments on election seat bar, got ${electionBar.length}`);
	assert.deepEqual(
		electionBar.map((s) => s.countText),
		["12", "7", "3", "2", "2", "1"],
		"Every election seat bar segment must display its seat number",
	);
	assert.deepEqual(
		electionBar.map((s) => s.hasSvg),
		[true, true, true, false, false, false],
		"Mark appears beside number only on segments wide enough for both",
	);

	await browser.goto(`${server.origin}/gemeindevertretung/`);
	const strip2008 = await browser.eval(`(() => {
		const strip = document.querySelector('[data-council-strip="2008"]');
		if (!strip) return [];
		return [...strip.querySelectorAll(".seat-strip-seg")].map((seg) => ({
			shape: seg.getAttribute("data-strip-shape"),
			countText: seg.querySelector(".seg-count")?.textContent?.trim() ?? "",
			hasSvg: Boolean(seg.querySelector("svg[data-marker-shape]")),
		}));
	})()`);
	assert.equal(strip2008.length, 6, `Expected 6 segments on 2008 council strip, got ${strip2008.length}`);
	assert.deepEqual(
		strip2008.map((s) => s.countText),
		["12", "7", "3", "2", "2", "1"],
		"Every council strip segment must display its seat number",
	);
	assert.deepEqual(
		strip2008.map((s) => s.hasSvg),
		[true, true, true, false, false, false],
		"Council strip mark appears beside number only where both fit",
	);
});

test("Review 2 L4 (browser): in print media every council strip that has a source link on screen stays visible", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	try {
		for (const route of ["/gemeindevertretung/", "/en/municipal-council/"]) {
			await browser.send("Emulation.setEmulatedMedia", { media: "screen" });
			await browser.goto(`${server.origin}${route}`);
			const screenCount = await browser.eval(`(() => {
				return [...document.querySelectorAll("[data-council-strip] .strip-source-link")]
					.filter((el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().height > 0).length;
			})()`);
			assert.ok(screenCount >= 1, `${route}: expected >= 1 visible strip source link on screen, got ${screenCount}`);

			await browser.send("Emulation.setEmulatedMedia", { media: "print" });
			const printCount = await browser.eval(`(() => {
				return [...document.querySelectorAll("[data-council-strip] .strip-source-link")]
					.filter((el) => getComputedStyle(el).display !== "none" && el.getBoundingClientRect().height > 0).length;
			})()`);
			assert.equal(
				printCount,
				screenCount,
				`${route}: every strip source link visible on screen (${screenCount}) must remain visible in print (got ${printCount})`,
			);
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "screen" });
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
