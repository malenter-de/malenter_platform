// Headless Chromium E2E & axe-core accessibility tests for Requirements 6, 7, 8, 9, 10, 18
// plus Second-run F10 (keyboard, real forced-colors delta), F11 (deterministic waits), and Item 2 (375x812).

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";
import { waitFor, waitForSearch } from "./helpers/wait.mjs";

const VIEWPORTS = Object.freeze({
	narrowPhone: Object.freeze({ width: 320, height: 568 }),
	phone: Object.freeze({ width: 375, height: 812 }),
	tablet: Object.freeze({ width: 768, height: 1024 }),
	laptop: Object.freeze({ width: 1024, height: 900 }),
	desktop: Object.freeze({ width: 1280, height: 900 }),
	wide: Object.freeze({ width: 1440, height: 900 }),
});

const astroTmp = path.join(pkgRoot, ".astro");

async function pressKey(browser, key, code, windowsVirtualKeyCode, text = "") {
	await browser.send("Input.dispatchKeyEvent", {
		type: "rawKeyDown",
		key,
		code,
		windowsVirtualKeyCode,
		nativeVirtualKeyCode: windowsVirtualKeyCode,
		...(text ? { text, unmodifiedText: text } : {}),
	});
	if (text) {
		await browser.send("Input.dispatchKeyEvent", { type: "char", text, unmodifiedText: text });
	}
	await browser.send("Input.dispatchKeyEvent", {
		type: "keyUp",
		key,
		code,
		windowsVirtualKeyCode,
		nativeVirtualKeyCode: windowsVirtualKeyCode,
	});
}

test("Browser E2E: filters, URL state, no cookies/storage, month grid, keyboard, 375x812 & 320px, dark/print/forced-colors & axe-core", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	const axeBundle = await loadAxeCoreSource();
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-e2e-"));
	const outDir = path.join(tmp, "dist");

	const buildRes = runTermineBuild(fixtureApiDir, outDir);
	assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

	const fixture = generateFixture(FIXTURE_NOW);
	const changedEventId = fixture.dates.dates.find((d) => d.change !== null)?.event;
	assert.ok(changedEventId);

	// 1. Live file unavailable (HTTP 500): built data stays and nothing looks broken (Requirement 8).
	const browser = await launchCdpBrowser(chromeBin);
	try {
		const fallbackSrv = await startTermineServer(outDir, { liveDatesStatus: 500 });
		try {
			await browser.setViewport(1280, 900);
			await browser.goto(`${fallbackSrv.origin}/`);
			const fallbackCount = await waitFor(
				browser,
				'document.querySelectorAll("[data-day-list] .cal-card").length >= 25 ? document.querySelectorAll("[data-day-list] .cal-card").length : 0',
			);
			assert.ok(fallbackCount >= 25, `built list must stay intact on 500 live fetch (got ${fallbackCount})`);
		} finally {
			await fallbackSrv.close();
		}

		// 2. Live file available with a brand-new event not present in the build (Requirements 8 & 9).
		const newerPayload = JSON.parse(await readFile(path.join(fixtureApiDir, "dates.json"), "utf8"));
		const newEventUuid = "99999999-0000-4000-8000-000000000099";
		newerPayload.written_at = "2026-05-15T11:45:00+02:00";
		newerPayload.dates.unshift({
			...newerPayload.dates.find((d) => d.starts_on === "2026-05-15"),
			event: newEventUuid,
			title: "Spontanes Nachbarschaftstreffen nach Seitenbau",
			summary: "Kurzfristig angekündigter Termin.",
			starts_on: "2026-05-15",
			starts_at: "2026-05-15T16:00:00+02:00",
			ends_at: null,
			ends_on: null,
			series: false,
			status: "confirmed",
			change: null,
			source: {
				id: "buergerforum",
				name: "Bürgerforum Waldhausen",
				url: "https://quellen.seedorf.invalid/forum/spontan",
			},
		});

		const liveSrv = await startTermineServer(outDir, { liveDatesPayload: newerPayload });
		try {
			await browser.setViewport(1280, 900);
			await browser.goto(`${liveSrv.origin}/`);
			await waitFor(browser, `document.querySelector('[data-last-updated]')?.textContent?.includes('11:45')`);

			// Desktop: all 3 select filters are visible without clicking.
			const desktopSelectsVisible = await browser.eval(
				`['cal-filter-village', 'cal-filter-category', 'cal-filter-source'].every((id) => (document.getElementById(id)?.offsetHeight ?? 0) > 0)`,
			);
			assert.equal(desktopSelectsVisible, true, "desktop >= 640px must show all three select filters immediately");

			// Verify new-since-build event renders inline details and NEVER links to missing /termin/<newEventUuid>/.
			const newEventCheck = await browser.eval(`(() => {
				const card = document.querySelector('[data-event-id="${newEventUuid}"]');
				if (!card) return null;
				return {
					hasBrokenLink: Boolean(card.querySelector('a[href*="/termin/${newEventUuid}/"]')),
					hasDetails: Boolean(card.querySelector('details[data-new-since-build]')),
					hasSrcLink: Boolean(card.querySelector('a[href="https://quellen.seedorf.invalid/forum/spontan"]')),
				};
			})()`);
			assert.deepEqual(newEventCheck, { hasBrokenLink: false, hasDetails: true, hasSrcLink: true });

			// Requirement 6: umlaut search, time/village/category/source filters, URL persistence, zero cookies/storage.
			await waitForSearch(browser);
			await browser.eval(`(() => {
				const input = document.getElementById('cal-search');
				input.value = 'kuesten';
				input.dispatchEvent(new Event('input', { bubbles: true }));
			})()`);
			await waitFor(browser, `location.search.includes('q=kuesten')`);
			const afterUmlaut = await browser.eval(`({
				search: location.search,
				cards: document.querySelectorAll('[data-day-list] .cal-card').length,
				cookie: document.cookie,
				lsLen: localStorage.length,
				ssLen: sessionStorage.length,
			})`);
			assert.match(afterUmlaut.search, /q=kuesten/);
			assert.ok(afterUmlaut.cards >= 4);
			assert.equal(afterUmlaut.cookie, "");
			assert.equal(afterUmlaut.lsLen, 0);
			assert.equal(afterUmlaut.ssLen, 0);

			// Exercise time, category and source filters interactively.
			await browser.eval(`document.querySelector('[data-reset-filters]')?.click()`);
			await waitFor(browser, `!location.search`);
			await browser.eval(`document.querySelector('[data-time-filter="heute"]')?.click()`);
			await waitFor(browser, `location.search.includes('zeit=heute')`);
			const todayCards = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			assert.ok(todayCards >= 3 && todayCards <= 10, `Heute filter should narrow to today's dates (got ${todayCards})`);

			await browser.eval(`(() => {
				document.querySelector('[data-time-filter="all"]')?.click();
				const cat = document.getElementById('cal-filter-category');
				cat.value = 'rathaus';
				cat.dispatchEvent(new Event('change', { bubbles: true }));
				const src = document.getElementById('cal-filter-source');
				src.value = 'gemeinde';
				src.dispatchEvent(new Event('change', { bubbles: true }));
			})()`);
			await waitFor(browser, `location.search.includes('art=rathaus') && location.search.includes('quelle=gemeinde')`);
			const rathausCards = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			assert.ok(rathausCards >= 1 && rathausCards < 20);

			// Reload with narrow URL query -> restores state & covering feed reports holdsMore disclosure.
			await browser.goto(`${liveSrv.origin}/?ort=waldhausen&art=rathaus`);
			await waitFor(
				browser,
				`document.getElementById('cal-filter-village')?.value === 'waldhausen' && document.getElementById('cal-filter-category')?.value === 'rathaus'`,
			);
			const subBoxText = await browser.eval('document.querySelector("[data-subscribe-box]")?.textContent ?? ""');
			assert.match(subBoxText, /enthält außerdem weitere Termine/, "SubscribeBox must disclose holdsMore");

			// No-hit state shows sentence and reset button that restores full list.
			await waitForSearch(browser);
			await browser.eval(`(() => {
				const input = document.getElementById('cal-search');
				input.value = 'zzzz-keine-treffer';
				input.dispatchEvent(new Event('input', { bubbles: true }));
			})()`);
			await waitFor(browser, `Boolean(document.querySelector('[data-no-hits]'))`);
			await browser.eval('document.querySelector("[data-no-hits] button")?.click()');
			await waitFor(
				browser,
				`!document.querySelector('[data-no-hits]') && document.querySelectorAll('[data-day-list] .cal-card').length >= 25`,
			);

			// F10 + F11: Keyboard navigation covers view switch, month navigation, and choosing a day.
			await browser.goto(`${liveSrv.origin}/`);
			await waitFor(browser, `document.querySelector('[data-last-updated]')?.textContent?.includes('11:45')`);
			await browser.eval(`document.querySelector('[data-view-month]')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `Boolean(document.querySelector('[data-month-table]'))`);

			const monthInfo = await browser.eval(`(() => {
				const ths = [...document.querySelectorAll('[data-month-table] thead th')].map(el => el.textContent.trim());
				const more = document.querySelector('[data-cell-date="2026-05-21"] .cal-day-more')?.textContent?.trim();
				return { firstTh: ths[0], countTh: ths.length, more };
			})()`);
			assert.equal(monthInfo.countTh, 7);
			assert.match(monthInfo.firstTh, /^Mo/);
			assert.equal(monthInfo.more, "+2");

			// Choose day 2026-05-21 by keyboard (Enter).
			await browser.eval(`document.querySelector('[data-cell-date="2026-05-21"] button')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `document.querySelectorAll('[data-selected-day-panel] .cal-card').length === 5`);

			// Navigate next month twice by keyboard (June -> July 2026 empty month), then back once to June.
			await browser.eval(`document.querySelector('[data-month-next]')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `document.querySelector('[data-month-heading]')?.textContent?.includes('Juni 2026')`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(
				browser,
				`document.querySelector('[data-month-heading]')?.textContent?.includes('Juli 2026') && Boolean(document.querySelector('[data-empty-month]'))`,
			);
			await browser.eval(`document.querySelector('[data-month-prev]')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `document.querySelector('[data-month-heading]')?.textContent?.includes('Juni 2026')`);

			// Item 2: Small screens (< 640px) fold the 3 selects into a closed <details> "Filter",
			// open it with active count when any select is set, and show first day heading + first date at 375x812.
			await browser.setViewport(VIEWPORTS.phone.width, VIEWPORTS.phone.height);
			await browser.goto(`${liveSrv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('details[data-mobile-filters]'))`);
			const mobileStart = await browser.eval(`(() => {
				const details = document.querySelector('details[data-mobile-filters]');
				const summary = details?.querySelector('summary')?.textContent?.trim() ?? '';
				const headingRect = document.querySelector('[data-day] .cal-day-heading')?.getBoundingClientRect();
				const cardRect = document.querySelector('[data-day] .cal-card')?.getBoundingClientRect();
				return {
					hasDetails: Boolean(details),
					isOpen: details ? details.open : null,
					summary,
					headingTop: headingRect ? Math.round(headingRect.top) : null,
					headingBottom: headingRect ? Math.round(headingRect.bottom) : null,
					cardTop: cardRect ? Math.round(cardRect.top) : null,
					cardBottom: cardRect ? Math.round(cardRect.bottom) : null,
				};
			})()`);
			assert.equal(mobileStart.hasDetails, true);
			assert.equal(mobileStart.isOpen, false);
			assert.match(mobileStart.summary, /^Filter$/);
			assert.ok(
				mobileStart.headingTop !== null && mobileStart.headingTop >= 0 && mobileStart.headingBottom <= 812,
				`first day heading must be visible at 375x812 (top=${mobileStart.headingTop}, bottom=${mobileStart.headingBottom})`,
			);
			assert.ok(
				mobileStart.cardTop !== null && mobileStart.cardTop >= 0 && mobileStart.cardBottom <= 812,
				`first date card must be visible at 375x812 (top=${mobileStart.cardTop}, bottom=${mobileStart.cardBottom})`,
			);

			await browser.goto(`${liveSrv.origin}/?ort=kuestenblick&art=sport`);
			await waitFor(browser, `document.querySelector('details[data-mobile-filters]')?.open === true`);
			const mobileSummary = await browser.eval(
				`document.querySelector('details[data-mobile-filters] summary')?.textContent?.trim() ?? ''`,
			);
			assert.match(mobileSummary, /2/);

			// Requirement 7 & 18: 320px month count-only cells & zero horizontal overflow across DE and EN routes.
			await browser.setViewport(320, 720);
			await browser.goto(`${liveSrv.origin}/?ansicht=monat`);
			await waitFor(browser, `Boolean(document.querySelector('[data-month-table]'))`);
			const mobileMonth = await browser.eval(`(() => {
				const entry = document.querySelector('[data-cell-date="2026-05-21"] .cal-day-entries');
				const badge = document.querySelector('[data-cell-date="2026-05-21"] .cal-day-count');
				return {
					entryDisplay: entry ? getComputedStyle(entry).display : null,
					badgeDisplay: badge ? getComputedStyle(badge).display : null,
					overflow: document.documentElement.scrollWidth > window.innerWidth,
				};
			})()`);
			assert.equal(mobileMonth.entryDisplay, "none");
			assert.notEqual(mobileMonth.badgeDisplay, "none");
			assert.equal(mobileMonth.overflow, false);

			for (const route of ["/", "/en/", `/termin/${changedEventId}/`, "/abonnieren/", "/quellen/", "/en/sources/"]) {
				await browser.goto(`${liveSrv.origin}${route}`);
				const overflow = await browser.eval("document.documentElement.scrollWidth > window.innerWidth");
				assert.equal(overflow, false, `${route}: must not overflow horizontally at 320px`);
			}

			// Print & F10 real forced-colors delta checks (Requirement 18).
			await browser.setViewport(1280, 900);
			await browser.goto(`${liveSrv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('[data-view-list]'))`);
			const borderBeforeForced = await browser.eval(
				'getComputedStyle(document.querySelector("[data-view-list]")).borderTopWidth',
			);
			assert.equal(borderBeforeForced, "1px", "active view button starts with 1px border in normal mode");

			await browser.send("Emulation.setEmulatedMedia", { media: "print" });
			const printCheck = await browser.eval(`({
				controls: getComputedStyle(document.querySelector('[data-calendar-controls]')).display,
				printMeta: getComputedStyle(document.querySelector('[data-print-meta]')).display,
			})`);
			assert.equal(printCheck.controls, "none");
			assert.notEqual(printCheck.printMeta, "none");

			await browser.send("Emulation.setEmulatedMedia", {
				media: "screen",
				features: [{ name: "forced-colors", value: "active" }],
			});
			const borderInForced = await browser.eval(
				'getComputedStyle(document.querySelector("[data-view-list]")).borderTopWidth',
			);
			assert.equal(
				borderInForced,
				"2px",
				"F10: @media (forced-colors: active) must switch active button border to 2px",
			);
			await browser.send("Emulation.setEmulatedMedia", { media: "screen", features: [] });

			// axe-core accessibility audit in light and dark themes across all views (Requirement 18).
			if (axeBundle) {
				const auditRoutes = [
					"/",
					"/?ansicht=monat",
					`/termin/${changedEventId}/`,
					"/abonnieren/",
					"/quellen/",
					"/en/",
					"/en/subscribe/",
					"/en/sources/",
				];
				for (const theme of ["light", "dark"]) {
					for (const route of auditRoutes) {
						await browser.goto(`${liveSrv.origin}${route}`);
						if (route.includes("ansicht=monat")) {
							await waitFor(browser, `Boolean(document.querySelector('[data-month-table]'))`);
						}
						await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
						await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
						await browser.eval(axeBundle.source);
						const violations = await browser.eval(
							`(async () => { const r = await axe.run(); return r.violations.map(v => ({ id: v.id, impact: v.impact, nodes: v.nodes.slice(0, 2).map(n => n.html) })); })()`,
						);
						assert.deepEqual(
							violations,
							[],
							`axe violations on ${route} (${theme}): ${JSON.stringify(violations, null, 2)}`,
						);
					}
				}
			}
		} finally {
			await liveSrv.close();
		}
	} finally {
		await browser.close();
		await rm(tmp, { recursive: true, force: true });
	}
});
