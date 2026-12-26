// Built & browser tests for F1 (no-script whole-day cut & full reachability),
// F2 (hashed static dates.json fallback + loading state), and F3 (browser refusal of malformed live file).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

function stripPropsAndScripts(html) {
	return html.replace(/<astro-island[^>]*>/g, "").replace(/<script[\s\S]*?<\/script>/g, "");
}

async function waitForCondition(browser, expr, timeoutMs = 5000) {
	return browser.eval(`new Promise((resolve, reject) => {
		const start = Date.now();
		const tick = () => {
			const val = (${expr});
			if (val) return resolve(val);
			if (Date.now() - start > ${timeoutMs}) return reject(new Error("Timed out waiting for: " + ${JSON.stringify(expr)}));
			setTimeout(tick, 20);
		};
		tick();
	})`);
}

test("F1 + F2 + F3: whole-day SSR cut reaches every date without script, hashed built copy backs up failed/corrupt live file, and loading state avoids false empty", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-window-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const fx = generateFixture(FIXTURE_NOW);
		const base = fx.dates.dates.find((d) => d.starts_on === "2026-05-15" && d.starts_at);
		assert.ok(base);
		const day = (n) => new Date(Date.UTC(2026, 4, 15 + n)).toISOString().slice(0, 10);

		// 100 dates inside the first 50 days (3 per day so a non-whole-day cut would split a day)
		// plus one far date in September 2026.
		const extra = [];
		for (let i = 0; i < 100; i += 1) {
			const on = day(1 + Math.floor(i / 3));
			extra.push({
				...base,
				event: `20000000-0000-4000-8000-${String(i).padStart(12, "0")}`,
				title: `Probetermin ${String(i).padStart(3, "0")}`,
				starts_on: on,
				starts_at: `${on}T${String(10 + (i % 3) * 3).padStart(2, "0")}:00:00+02:00`,
				ends_at: null,
				ends_on: null,
				change: null,
				series: false,
				status: "confirmed",
			});
		}
		extra.push({
			...extra[0],
			event: "30000000-0000-4000-8000-000000000001",
			title: "Zeppelinfest im Herbst",
			starts_on: "2026-09-20",
			starts_at: "2026-09-20T15:00:00+02:00",
		});
		fx.dates.dates = [...fx.dates.dates, ...extra].sort((a, b) => a.starts_on.localeCompare(b.starts_on));
		writeFixtureBundle(apiDir, fx);

		const buildRes = runTermineBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

		// F1: Every upcoming date must exist in rendered markup (NOT hydration props) of index.html or a linked month page.
		const startHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const visibleStart = stripPropsAndScripts(startHtml);
		const daySections = [...visibleStart.matchAll(/data-day="(\d{4}-\d{2}-\d{2})"/g)].map((m) => m[1]);
		assert.ok(daySections.length >= 2, "start page must render multiple day sections");
		const lastStartDay = daySections[daySections.length - 1];
		const expectedOnLastDay = fx.dates.dates.filter(
			(d) =>
				d.starts_on === lastStartDay ||
				(d.starts_on <= lastStartDay && (d.ends_on ?? d.starts_on) >= lastStartDay && lastStartDay === "2026-05-15"),
		);
		for (const d of expectedOnLastDay) {
			assert.ok(
				visibleStart.includes(d.title),
				`F1: cut must be at a whole day — missing "${d.title}" on ${lastStartDay}`,
			);
		}

		// Start page says in words that more dates follow and links every remaining month.
		assert.match(visibleStart, /data-more-months/);
		const monthLinks = [...visibleStart.matchAll(/href="(\/monat\/\d{4}-\d{2}\/)"/g)].map((m) => m[1]);
		assert.ok(monthLinks.includes("/monat/2026-09/"), `missing Sept link in ${monthLinks.join(", ")}`);

		let combinedVisible = visibleStart;
		for (const link of new Set(monthLinks)) {
			const mHtml = await readFile(path.join(outDir, link.slice(1), "index.html"), "utf8");
			combinedVisible += stripPropsAndScripts(mHtml);
		}
		const missingTitles = extra.filter((d) => !combinedVisible.includes(d.title));
		assert.deepEqual(
			missingTitles.map((d) => `${d.title} (${d.starts_on})`),
			[],
			"F1: every upcoming date must be reachable in rendered markup without script",
		);

		// F2: Build wrote a hashed static copy of dates.json.
		const dataDir = path.join(outDir, "_data");
		const dataFiles = await readdir(dataDir);
		const hashedDatesFile = dataFiles.find((f) => /^dates\.[0-9a-f]{8,}\.json$/.test(f));
		assert.ok(hashedDatesFile, `F2: expected hashed dates.<hash>.json in _data/, got ${dataFiles.join(", ")}`);
		const builtCopy = JSON.parse(await readFile(path.join(dataDir, hashedDatesFile), "utf8"));
		assert.equal(builtCopy.dates.length, fx.dates.dates.length);

		const chromeBin = findHeadlessChrome();
		if (!chromeBin) return;

		// F2: Live file HTTP 500 -> falls back to built hashed copy, so Sept search, month view & full count work.
		const browser = await launchCdpBrowser(chromeBin);
		try {
			const srv500 = await startTermineServer(outDir, { liveDatesStatus: 500 });
			try {
				await browser.setViewport(1280, 900);
				await browser.goto(`${srv500.origin}/?q=zeppelin`);
				const hitAfter500 = await waitForCondition(
					browser,
					`(() => { const t = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? ''; return t === '1 Termin' ? t : null; })()`,
				);
				assert.equal(hitAfter500, "1 Termin");
				assert.match(
					await browser.eval("document.querySelector('[data-day-list]')?.textContent ?? ''"),
					/Zeppelinfest im Herbst/,
				);

				await browser.goto(`${srv500.origin}/?ansicht=monat&monat=2026-09`);
				const septCount = await waitForCondition(
					browser,
					`document.querySelector('[data-cell-date="2026-09-20"] .cal-day-count')?.textContent?.trim() || null`,
				);
				assert.equal(septCount, "1");

				await browser.goto(`${srv500.origin}/`);
				const totalExpected = fx.dates.dates.filter((d) => (d.ends_on ?? d.starts_on) >= "2026-05-15").length;
				const fullHit = await waitForCondition(
					browser,
					`(() => { const t = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? ''; return t.includes('${totalExpected}') ? t : null; })()`,
				);
				assert.ok(fullHit.includes(String(totalExpected)));
			} finally {
				await srv500.close();
			}

			// F3: Live file missing further_sources on one date -> refused as a whole, built copy stays & search works.
			const badLive = structuredClone(fx.dates);
			delete badLive.dates.find((d) => d.starts_on === "2026-05-15").further_sources;
			const srvBad = await startTermineServer(outDir, { liveDatesPayload: badLive });
			try {
				await browser.goto(`${srvBad.origin}/`);
				await waitForCondition(
					browser,
					`(() => { const t = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? ''; return t.includes('142') ? t : null; })()`,
				);
				await browser.eval(`(() => {
					const input = document.getElementById('cal-search');
					input.value = 'zeppelin';
					input.dispatchEvent(new Event('input', { bubbles: true }));
				})()`);
				const hitBad = await waitForCondition(
					browser,
					`(() => { const t = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? ''; return t === '1 Termin' ? t : null; })()`,
				);
				assert.equal(hitBad, "1 Termin");
			} finally {
				await srvBad.close();
			}

			// F2 loading state: while live + built fetch are delayed, page says loading instead of "Keine Termine".
			const srvSlow = await startTermineServer(outDir, {
				liveDatesStatus: 500,
				liveDatesDelayMs: 400,
				builtDataDelayMs: 400,
			});
			try {
				await browser.goto(`${srvSlow.origin}/?q=zeppelin`);
				const loadingSeen = await waitForCondition(
					browser,
					`(() => {
						const el = document.querySelector('[data-loading-dates]');
						const noHits = document.querySelector('[data-no-hits]');
						const hit = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '';
						return el && !noHits && !hit.includes('Keine Termine') ? hit : null;
					})()`,
					1500,
				);
				assert.ok(loadingSeen, "must show loading indicator instead of Keine Termine before data arrives");
				await waitForCondition(
					browser,
					`(() => { const t = document.querySelector('[data-hit-count]')?.textContent?.trim() ?? ''; return t === '1 Termin' ? t : null; })()`,
				);
			} finally {
				await srvSlow.close();
			}
		} finally {
			await browser.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
