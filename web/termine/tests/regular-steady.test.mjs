// Nothing the reader has already seen moves when the data file arrives: the switch, the
// regular block and the day list keep their place on phone, tablet and desktop widths.
// More than 60 other dates, so the count changes its wording from "60 von 90 ..." to "90 ...".

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor, waitForSearch } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");
const MAX_SHIFT = 0.01;

function addDays(dateKey, delta) {
	const [y, m, d] = dateKey.split("-").map(Number);
	return new Date(Date.UTC(y, m - 1, d + delta)).toISOString().slice(0, 10);
}

function crowdedFixture() {
	const bundle = generateFixture(FIXTURE_NOW);
	const sample = bundle.dates.dates[0];
	const entry = (event, title, startsOn, regular) => ({
		...sample,
		event,
		title,
		summary: null,
		starts_on: startsOn,
		starts_at: `${startsOn}T17:00:00+02:00`,
		ends_at: null,
		ends_on: null,
		series: regular,
		regular,
		status: "confirmed",
		change: null,
	});
	bundle.dates.dates = [];
	for (let i = 0; i < 90; i += 1) {
		const id = `42000000-0000-4000-8000-${String(i).padStart(12, "0")}`;
		bundle.dates.dates.push(entry(id, `Vortrag ${i + 1}`, addDays("2026-05-15", Math.floor(i / 3)), false));
	}
	for (const [n, title] of ["Wochenmarkt Seedorf", "Frühlings-Lauftreff"].entries()) {
		for (let i = 0; i < 12; i += 1) {
			const id = `43000000-0000-4000-8000-00000000000${n}`;
			bundle.dates.dates.push(entry(id, title, addDays("2026-05-15", n + 7 * i), true));
		}
	}
	return bundle;
}

const POSITIONS = `(() => {
	const box = (s) => {
		const e = document.querySelector(s);
		if (!e || e.getClientRects().length === 0) return null;
		const r = e.getBoundingClientRect();
		return [Math.round(r.x), Math.round(r.y)];
	};
	return {
		count: document.querySelector('[data-hit-count]')?.textContent?.replace(/\\s+/g, ' ').trim() ?? '',
		switch: box('.cal-regular-switch'),
		block: box('[data-regular-block]'),
		list: box('[data-day-list]'),
	};
})()`;

test("switch, block and day list keep their place when the data file arrives", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-regular-steady-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		writeFixtureBundle(apiDir, crowdedFixture());
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		const srv = await startTermineServer(outDir, {
			liveDatesFile: path.join(apiDir, "dates.json"),
			liveDatesDelayMs: 500,
			webFonts: false,
		});
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.send("Page.addScriptToEvaluateOnNewDocument", {
				source: `window.__shifts = []; new PerformanceObserver((list) => {
					for (const e of list.getEntries()) {
						if (e.hadRecentInput) continue;
						const moved = e.sources.map((s) => {
							const n = s.node?.nodeType === 1 ? s.node : s.node?.parentElement;
							const at = (r) => Math.round(r.x) + "," + Math.round(r.y);
							return (n?.className || n?.tagName) + " " + at(s.previousRect) + " > " + at(s.currentRect);
						});
						window.__shifts.push({ value: e.value, moved });
					}
				}).observe({ type: 'layout-shift', buffered: true });`,
			});
			// The fallback font differs from machine to machine; a monospace one is about the widest.
			const wideFont = `new MutationObserver((_, observer) => {
				if (!document.head) return;
				const style = document.createElement('style');
				style.textContent = ':root { --body: monospace !important; }';
				document.head.append(style);
				observer.disconnect();
			}).observe(document, { childList: true, subtree: true });`;
			for (const width of [320, 360, 390, 700, 1280, "320 wide", "360 wide", "390 wide"]) {
				if (width === "320 wide") {
					await browser.send("Page.addScriptToEvaluateOnNewDocument", { source: wideFont });
				}
				await browser.setViewport(Number.parseInt(width, 10), 800);
				for (const [route, before, after] of [
					["/", "60 von 90 Terminen und 2 regelmäßige Angebote", "90 Termine und 2 regelmäßige Angebote"],
					["/en/", "60 of 90 dates and 2 regular events", "90 dates and 2 regular events"],
					["/?regelmaessig=1", /^\d+ von 114 Terminen$/, "114 Termine"],
					["/?zeit=heute", "3 Termine und 1 regelmäßiges Angebot", "3 Termine und 1 regelmäßiges Angebot"],
				]) {
					const at = `${route} at ${width} px`;
					await browser.goto(`${srv.origin}${route}`);
					await waitFor(
						browser,
						`document.querySelector('[data-reset-filters]') !== null === ${route.includes("?")} && document.querySelector('[data-toggle-regular]') !== null`,
					);
					const early = await browser.eval(POSITIONS);
					if (typeof before === "string") assert.equal(early.count, before, at);
					else assert.match(early.count, before, at);
					await waitFor(browser, `!document.querySelector('[data-more-months]')`);
					await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
					const late = await browser.eval(POSITIONS);
					assert.equal(late.count, after, at);
					assert.ok(early.switch && early.list, `${at}: switch and list must be on the page`);
					assert.deepEqual({ ...late, count: "" }, { ...early, count: "" }, `${at}: something moved`);
					const shifts = await browser.eval("window.__shifts");
					const total = shifts.reduce((sum, s) => sum + s.value, 0);
					const moved = shifts.flatMap((s) => s.moved).join("; ");
					assert.ok(total < MAX_SHIFT, `${at}: layout shift ${total.toFixed(4)} (${moved})`);
				}
			}
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("keyboard focus stays on its card when the data file arrives, also with a new day before it", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-steady-focus-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = crowdedFixture();
		// Built without the dates of the third day, which the live file brings back.
		const live = structuredClone(bundle.dates);
		bundle.dates.dates = bundle.dates.dates.filter((d) => d.starts_on !== "2026-05-17");
		writeFixtureBundle(apiDir, bundle);
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		let sendLive = () => {};
		let gate = Promise.resolve();
		const srv = await startTermineServer(outDir, {
			liveDatesPayload: live,
			// Asked at every request: each page below waits at a gate of its own.
			liveDatesGate: () => gate,
		});
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.send("Page.addScriptToEvaluateOnNewDocument", {
				source: `const plainFetch = window.fetch; window.fetch = async (...args) => {
					const res = await plainFetch(...args);
					if (String(args[0]).includes('/api/v1/dates.json')) setTimeout(() => { window.__liveSeen = true; }, 300);
					return res;
				};`,
			});
			for (const [route, link] of [
				["/", '[data-day-list] [data-event-id="42000000-0000-4000-8000-000000000015"] a'],
				["/?regelmaessig=1", '[data-day-list] [data-event-id="42000000-0000-4000-8000-000000000015"] a'],
				["/?zeit=heute", '[data-day-list] [data-event-id="43000000-0000-4000-8000-000000000000"] a'],
				[
					"/?ansicht=monat&monat=2026-05&tag=2026-05-20",
					'[data-selected-day-panel] [data-event-id="42000000-0000-4000-8000-000000000015"] a',
				],
			]) {
				gate = new Promise((resolve) => {
					sendLive = resolve;
				});
				await browser.goto(`${srv.origin}${route}`);
				await waitForSearch(browser);
				await waitFor(browser, `Boolean(document.querySelector(${JSON.stringify(link)}))`);
				const focus = `document.activeElement === window.__link && window.__link.isConnected`;
				await browser.eval(`(() => {
					window.__link = document.querySelector(${JSON.stringify(link)});
					window.__link.focus();
				})()`);
				assert.equal(await browser.eval(focus), true, `${route}: the link takes the focus`);
				sendLive();
				await waitFor(browser, `window.__liveSeen === true`);
				await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
				assert.equal(await browser.eval(focus), true, `${route}: the focus was lost when the data arrived`);
			}
		} finally {
			sendLive();
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
