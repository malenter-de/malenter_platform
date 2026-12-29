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

test("Decisions #6 / Review 2 L1 (browser): every seat segment shows its count, and its mark wherever both fit (including 1280 px)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const readSegments = async (route, selector, countSel) => {
		await browser.goto(`${server.origin}${route}`);
		return browser.eval(`(() => {
			const segs = [...document.querySelectorAll(${JSON.stringify(selector)})];
			return segs.map((seg) => {
				const svg = seg.querySelector("svg[data-marker-shape]");
				const svgRect = svg ? svg.getBoundingClientRect() : null;
				const iconVisible = Boolean(
					svg &&
					getComputedStyle(svg).display !== "none" &&
					svg.closest(".seg-icon, .seat-seg-icon")
						? getComputedStyle(svg.closest(".seg-icon, .seat-seg-icon")).display !== "none" && svgRect.width > 0
						: svg && svgRect.width > 0,
				);
				return {
					width: Math.round(seg.getBoundingClientRect().width * 10) / 10,
					countText: seg.querySelector(${JSON.stringify(countSel)})?.textContent?.trim() ?? "",
					iconVisible,
				};
			});
		})()`);
	};

	// At 320 px every segment that holds a mark beside its number shows it, so two grey groups of equal size differ.
	await browser.setViewport(320, 900);
	for (const [route, selector, countSel] of [
		["/wahl/gemeindewahl-2023/", "[data-seats-summary] .seat-segment", ".seat-seg-count"],
		["/gemeindevertretung/", '[data-council-strip="2008"] .seat-strip-seg', ".seg-count"],
	]) {
		const segments = await readSegments(route, selector, countSel);
		assert.equal(segments.length, 6);
		for (const seg of segments) {
			assert.equal(seg.iconVisible, seg.width >= 22, `${route} at 320 px: ${JSON.stringify(seg)}`);
		}
		assert.ok(segments[2].iconVisible, `${route}: a group of three seats must keep its mark at 320 px`);
	}

	// At 390 px: segments from 22 px on show mark + number; narrower segments show the number only.
	await browser.setViewport(390, 900);
	const bar390 = await readSegments(
		"/wahl/gemeindewahl-2023/",
		"[data-seats-summary] .seat-segment",
		".seat-seg-count",
	);
	assert.equal(bar390.length, 6, `Expected 6 segments on election seat bar, got ${bar390.length}`);
	assert.deepEqual(
		bar390.map((s) => s.countText),
		["12", "7", "3", "2", "2", "1"],
		"Every election seat bar segment must display its seat number at 390 px",
	);
	assert.deepEqual(
		bar390.map((s) => s.iconVisible),
		[true, true, true, true, true, false],
		`At 390 px, mark appears beside number only where both fit: ${JSON.stringify(bar390)}`,
	);

	const strip390 = await readSegments(
		"/gemeindevertretung/",
		'[data-council-strip="2008"] .seat-strip-seg',
		".seg-count",
	);
	assert.equal(strip390.length, 6, `Expected 6 segments on 2008 council strip, got ${strip390.length}`);
	assert.deepEqual(
		strip390.map((s) => s.countText),
		["12", "7", "3", "2", "2", "1"],
		"Every council strip segment must display its seat number at 390 px",
	);
	assert.deepEqual(
		strip390.map((s) => s.iconVisible),
		[true, true, true, true, true, false],
		`At 390 px, council strip mark appears only where both fit: ${JSON.stringify(strip390)}`,
	);

	// At 1280 px: every segment wider than mark + number (>= 32 px, including 2/27 and 1/27) shows its mark too.
	await browser.setViewport(1280, 900);
	const bar1280 = await readSegments(
		"/wahl/gemeindewahl-2023/",
		"[data-seats-summary] .seat-segment",
		".seat-seg-count",
	);
	for (const seg of bar1280) {
		assert.ok(seg.width >= 32, `Expected 1280 px seat bar segment '${seg.countText}' width >= 32, got ${seg.width}`);
		assert.equal(
			seg.iconVisible,
			true,
			`At 1280 px, election seat bar segment '${seg.countText}' (width ${seg.width}px) has room for mark + number`,
		);
	}

	const strip1280 = await readSegments(
		"/gemeindevertretung/",
		'[data-council-strip="2008"] .seat-strip-seg',
		".seg-count",
	);
	for (const seg of strip1280) {
		if (seg.width >= 32) {
			assert.equal(
				seg.iconVisible,
				true,
				`At 1280 px, council strip segment '${seg.countText}' (width ${seg.width}px) has room for mark + number`,
			);
		}
	}
	assert.ok(
		strip1280.filter((s) => s.width >= 32).length >= 5,
		`Expected >= 5 wide segments at 1280 px, got ${JSON.stringify(strip1280)}`,
	);
});

test("Review 2 L3 (browser): every link inside [data-council-page] outside running text is at least 24 px high", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 390, 768, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of ["/gemeindevertretung/", "/en/municipal-council/"]) {
			await browser.goto(`${server.origin}${route}`);
			const tooShort = await browser.eval(`(() => {
				return [...document.querySelectorAll("[data-council-page] a")]
					.filter((a) => {
						if (a.classList.contains("source-inline-link")) return false;
						if (a.closest("[hidden], .wa-term-pop")) return false;
						const r = a.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && r.height < 23.9;
					})
					.map((a) => ({
						cls: a.className,
						text: a.textContent.trim().slice(0, 32),
						height: Math.round(a.getBoundingClientRect().height * 10) / 10,
					}));
			})()`);
			assert.deepEqual(
				tooShort,
				[],
				`${route} @ ${width}px has links < 24 px outside running text: ${JSON.stringify(tooShort)}`,
			);
		}
	}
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
