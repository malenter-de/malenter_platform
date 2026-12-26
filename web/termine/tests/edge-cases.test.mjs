// Built & browser tests for review_1 M1 (past dates in month view must not say "new since build")
// and M2 (two dates of one event at the same day & time must not crash Svelte hydration).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

async function waitFor(browser, expr, timeoutMs = 5000) {
	return browser.eval(`new Promise((resolve, reject) => {
		const start = Date.now();
		const tick = () => {
			const val = (${expr});
			if (val) return resolve(val);
			if (Date.now() - start > ${timeoutMs}) {
				return reject(new Error("Timed out waiting for: " + ${JSON.stringify(expr)}));
			}
			setTimeout(tick, 20);
		};
		tick();
	})`);
}

test("M1 + M2: past dates in month view are never marked new-since-build, and twin same-slot dates hydrate and filter cleanly", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-m1-m2-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const fx = generateFixture(FIXTURE_NOW);
		const sample = fx.dates.dates.find((d) => d.starts_on === "2026-05-15" && d.starts_at && d.place);
		assert.ok(sample);

		// M2: two dates of the same event on the exact same day and start time (e.g. two rooms or moved override).
		const twinEventId = "60000000-0000-4000-8000-000000000001";
		fx.dates.dates.push(
			{
				...sample,
				event: twinEventId,
				title: "Zwillingstreffen Halle Nord",
				starts_on: "2026-05-20",
				starts_at: "2026-05-20T18:00:00+02:00",
				ends_at: null,
				ends_on: null,
				series: true,
				change: null,
				place: { ...sample.place, name: "Halle Nord" },
			},
			{
				...sample,
				event: twinEventId,
				title: "Zwillingstreffen Halle Süd",
				starts_on: "2026-05-20",
				starts_at: "2026-05-20T18:00:00+02:00",
				ends_at: null,
				ends_on: null,
				series: true,
				change: null,
				place: { ...sample.place, name: "Halle Süd" },
			},
		);

		writeFixtureBundle(apiDir, fx);
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		const srv = await startTermineServer(outDir, { liveDatesFile: path.join(apiDir, "dates.json") });
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);

			// M2: hydration must NOT fail with each_key_duplicate; search must narrow to both twin dates.
			await browser.goto(`${srv.origin}/`);
			await waitFor(browser, `document.querySelectorAll('[data-day-list] .cal-card').length >= 40`);
			await browser.eval(`(() => {
				const input = document.getElementById('cal-search');
				input.value = 'zwillingstreffen';
				input.dispatchEvent(new Event('input', { bubbles: true }));
			})()`);
			await waitFor(
				browser,
				`location.search.includes('q=zwillingstreffen') && document.querySelector('[data-hit-count]')?.textContent?.trim() === '2 Termine'`,
			);
			const twinCards = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			assert.equal(twinCards, 2, "both twin dates must render in filtered list");

			// M2 in month view selected-day list too.
			await browser.goto(`${srv.origin}/?ansicht=monat&monat=2026-05&tag=2026-05-20`);
			await waitFor(
				browser,
				`document.querySelector('[data-selected-day-panel]')?.textContent?.includes('Zwillingstreffen Halle Süd')`,
			);

			// M1: past one-off date in month view must NOT render [data-new-since-build] or "Neu seit dem letzten Seitenbau".
			await browser.goto(`${srv.origin}/?ansicht=monat&monat=2026-05&tag=2026-05-10`);
			await waitFor(
				browser,
				`document.querySelector('[data-selected-day-panel]')?.textContent?.includes('Vergangene Sitzung Bauausschuss')`,
			);
			const pastCheck = await browser.eval(`({
				newSinceCount: document.querySelectorAll('[data-selected-day-panel] [data-new-since-build]').length,
				text: document.querySelector('[data-selected-day-panel]')?.textContent ?? '',
			})`);
			assert.equal(pastCheck.newSinceCount, 0, "M1: past date must not carry data-new-since-build");
			assert.doesNotMatch(pastCheck.text, /Neu seit dem letzten Seitenbau/);
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
