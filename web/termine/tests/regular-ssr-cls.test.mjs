// Reproduction and regression tests for M4:
// 1. /?zeit=heute and /?regelmaessig=1 keep regular dates available before dates.json loads
//    and when both data files are unavailable (no missing today's regular event or dropped market cards).
// 2. /?zeit=heute and /?regelmaessig=1 hydrate with negligible layout shift (CLS < 0.01).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

function addDays(dateKey, delta) {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
}

function buildM4Fixture() {
	const bundle = generateFixture(FIXTURE_NOW);
	for (const d of bundle.dates.dates) {
		d.regular = false;
	}
	const sample = bundle.dates.dates[0];
	const makeEntry = (id, title, startsOn, startTime, endTime, extra = {}) => ({
		...sample,
		event: id,
		title,
		summary: null,
		starts_on: startsOn,
		starts_at: startTime ? `${startsOn}T${startTime}:00+02:00` : null,
		ends_at: endTime ? `${startsOn}T${endTime}:00+02:00` : null,
		ends_on: null,
		series: true,
		regular: true,
		status: extra.status ?? "confirmed",
		change: extra.change ?? null,
	});

	// Weekly market: 10 Thursdays starting 2026-05-21 (8 inside 60d window; 1 cancelled, 1 moved within 14d).
	const marketId = "41000000-0000-4000-8000-000000000001";
	for (let i = 0; i < 10; i += 1) {
		const day = addDays("2026-05-21", 7 * i);
		bundle.dates.dates.push(
			makeEntry(marketId, "Wochenmarkt Seedorf", day, "08:00", "12:00", {
				status: i === 0 ? "cancelled" : "confirmed",
				change:
					i === 1
						? { at: "2026-05-14T12:00:00Z", starts_on: null, starts_at: `${day}T07:30:00+02:00`, place: null }
						: null,
			}),
		);
	}

	// Regular event occurring TODAY (2026-05-15) and next Fridays.
	const todayRegId = "41000000-0000-4000-8000-000000000002";
	for (let i = 0; i < 6; i += 1) {
		bundle.dates.dates.push(
			makeEntry(todayRegId, "Frühlings-Lauftreff", addDays("2026-05-15", 7 * i), "17:00", "18:00"),
		);
	}

	return { bundle, marketId, todayRegId };
}

test("M4: /?zeit=heute and /?regelmaessig=1 show regular dates without data files or while delayed, with CLS < 0.01", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-regular-m4-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	const offlineDistDir = path.join(tmp, "dist-offline");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const { bundle, marketId, todayRegId } = buildM4Fixture();
		writeFixtureBundle(apiDir, bundle);

		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		// Offline copy: remove built /_data/ snapshot so both live and built data fetches fail.
		await cp(outDir, offlineDistDir, { recursive: true });
		await rm(path.join(offlineDistDir, "_data"), { recursive: true, force: true });

		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);

			// 1. Both data files unavailable: /?zeit=heute must still show today's regular event,
			//    and /?regelmaessig=1 must show all market dates in the 60-day SSR window (>= 6, not just 2 exceptions).
			const offlineSrv = await startTermineServer(offlineDistDir, { liveDatesStatus: 500 });
			try {
				await browser.goto(`${offlineSrv.origin}/?zeit=heute`);
				await waitFor(
					browser,
					`document.querySelector('[data-time-filter="heute"]')?.getAttribute('aria-pressed') === 'true'`,
				);
				const heuteOffline = await browser.eval(`({
					hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
					hasTodayRegular: Boolean(document.querySelector('[data-compact-regular][data-event-id="${todayRegId}"]')),
				})`);
				assert.equal(
					heuteOffline.hasTodayRegular,
					true,
					`/?zeit=heute offline must include today's regular series (hitCount="${heuteOffline.hitCount}")`,
				);
				assert.match(heuteOffline.hitCount, /1 regelmäßiges Angebot$/);

				await browser.goto(`${offlineSrv.origin}/?regelmaessig=1`);
				await waitFor(browser, `document.querySelector('[data-toggle-regular]')?.checked === true`);
				const switchOffline = await browser.eval(`({
					marketCards: document.querySelectorAll('[data-day-list] .cal-card[data-event-id="${marketId}"]').length,
					hasBlock: Boolean(document.querySelector('[data-regular-block]')),
					hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
					cards: document.querySelectorAll('[data-day-list] .cal-card').length,
				})`);
				assert.equal(switchOffline.hasBlock, false);
				const upcoming = bundle.dates.dates.filter((d) => (d.ends_on ?? d.starts_on) >= "2026-05-15").length;
				assert.ok(switchOffline.cards < upcoming, "the fixture must hold dates beyond the window");
				assert.equal(
					switchOffline.hitCount,
					`${switchOffline.cards} von ${upcoming} Terminen`,
					"the build's window must not be counted as if it were all",
				);
				assert.ok(
					switchOffline.marketCards >= 6,
					`/?regelmaessig=1 offline must show the 60-day market dates (>= 6), got ${switchOffline.marketCards}`,
				);
			} finally {
				await offlineSrv.close();
			}

			// 2. Delayed data file (4 s): /?zeit=heute must immediately include today's regular series before fetch finishes.
			const slowSrv = await startTermineServer(outDir, { liveDatesStatus: 404, builtDataDelayMs: 4000 });
			try {
				await browser.goto(`${slowSrv.origin}/?zeit=heute`);
				await waitFor(
					browser,
					`document.querySelector('[data-time-filter="heute"]')?.getAttribute('aria-pressed') === 'true'`,
				);
				const heuteSlow = await browser.eval(`({
					hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
					hasTodayRegular: Boolean(document.querySelector('[data-compact-regular][data-event-id="${todayRegId}"]')),
				})`);
				assert.equal(
					heuteSlow.hasTodayRegular,
					true,
					`/?zeit=heute while dates.json is delayed must already show today's regular series (hitCount="${heuteSlow.hitCount}")`,
				);
			} finally {
				await slowSrv.close();
			}

			// 3. Layout shift (CLS < 0.01) on /?zeit=heute and /?regelmaessig=1 when live data loads normally.
			await browser.send("Page.addScriptToEvaluateOnNewDocument", {
				source: `window.__cls = 0; new PerformanceObserver((list) => {
					for (const e of list.getEntries()) {
						if (!e.hadRecentInput) window.__cls += e.value;
					}
				}).observe({ type: 'layout-shift', buffered: true });`,
			});
			const fastSrv = await startTermineServer(outDir, {
				liveDatesFile: path.join(apiDir, "dates.json"),
				webFonts: false,
			});
			try {
				for (const route of ["/?zeit=heute", "/?regelmaessig=1"]) {
					await browser.goto(`${fastSrv.origin}${route}`);
					await waitFor(browser, `Boolean(document.querySelector('[data-day-list] .cal-card'))`);
					await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
					const cls = await browser.eval("window.__cls");
					assert.ok(cls < 0.01, `${route}: expected CLS < 0.01 on hydration, got ${cls.toFixed(4)}`);
				}
			} finally {
				await fastSrv.close();
			}
		} finally {
			await browser.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
