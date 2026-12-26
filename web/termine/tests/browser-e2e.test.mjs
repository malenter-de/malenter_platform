// Headless Chromium E2E & axe-core accessibility tests for Requirements 6, 7, 8, 9, 10, 18.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

test("Browser E2E: filters, URL state, no cookies/storage, month grid, live refresh & fallback, 320px, dark/print/forced-colors & axe-core", async (t) => {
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
	const fallbackSrv = await startTermineServer(outDir, { liveDatesStatus: 500 });
	const browser = await launchCdpBrowser(chromeBin);
	try {
		await browser.setViewport(1280, 900);
		await browser.goto(`${fallbackSrv.origin}/`);
		const fallbackCount = await browser.eval('document.querySelectorAll("[data-day-list] .cal-card").length');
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
		// Wait for live refresh timestamp.
		await browser.eval(`new Promise((resolve, reject) => {
			const start = Date.now();
			const check = () => {
				if (document.querySelector('[data-last-updated]')?.textContent?.includes('11:45')) return resolve(true);
				if (Date.now() - start > 5000) return reject(new Error('live refresh timed out'));
				setTimeout(check, 25);
			};
			check();
		})`);

		// Verify new-since-build event renders inline details and NEVER links to missing /termin/<newEventUuid>/.
		const newEventCheck = await browser.eval(`(() => {
			const card = document.querySelector('[data-event-id="${newEventUuid}"]');
			if (!card) return null;
			const brokenLink = card.querySelector('a[href*="/termin/${newEventUuid}/"]');
			const details = card.querySelector('details[data-new-since-build]');
			const srcLink = card.querySelector('a[href="https://quellen.seedorf.invalid/forum/spontan"]');
			return { hasBrokenLink: Boolean(brokenLink), hasDetails: Boolean(details), hasSrcLink: Boolean(srcLink) };
		})()`);
		assert.deepEqual(newEventCheck, { hasBrokenLink: false, hasDetails: true, hasSrcLink: true });

		// Requirement 6: umlaut search, filters, URL persistence, no cookies/storage, empty-hit recovery.
		await browser.eval(`(() => {
			const input = document.getElementById('cal-search');
			input.value = 'kuesten';
			input.dispatchEvent(new Event('input', { bubbles: true }));
		})()`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		const afterUmlaut = await browser.eval(`({
			search: location.search,
			hits: document.querySelector('[data-hit-count]')?.textContent?.trim(),
			cards: document.querySelectorAll('[data-day-list] .cal-card').length,
			cookie: document.cookie,
			lsLen: localStorage.length,
			ssLen: sessionStorage.length,
		})`);
		assert.match(afterUmlaut.search, /q=kuesten/);
		assert.ok(afterUmlaut.cards >= 4, `umlaut search should match Küstenblick dates (got ${afterUmlaut.cards})`);
		assert.equal(afterUmlaut.cookie, "", "no cookies set");
		assert.equal(afterUmlaut.lsLen, 0, "no localStorage set by filters");
		assert.equal(afterUmlaut.ssLen, 0, "no sessionStorage set by filters");

		// Reload with URL query -> selection comes back!
		await browser.goto(`${liveSrv.origin}/?q=kuesten&ort=kuestenblick`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		const restored = await browser.eval(`({
			q: document.getElementById('cal-search')?.value,
			ort: document.getElementById('cal-filter-village')?.value,
		})`);
		assert.deepEqual(restored, { q: "kuesten", ort: "kuestenblick" });

		// Subscribe box reports "holds more" when narrow filter is active.
		const subBoxText = await browser.eval('document.querySelector("[data-subscribe-box]")?.textContent ?? ""');
		assert.match(subBoxText, /Küstenblick/);

		// No-hit state shows sentence and reset button that restores full list.
		await browser.eval(`(() => {
			const input = document.getElementById('cal-search');
			input.value = 'zzzz-keine-treffer';
			input.dispatchEvent(new Event('input', { bubbles: true }));
		})()`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		assert.equal(await browser.eval('Boolean(document.querySelector("[data-no-hits]"))'), true);
		await browser.eval('document.querySelector("[data-no-hits] button")?.click()');
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		assert.equal(await browser.eval('Boolean(document.querySelector("[data-no-hits]"))'), false);
		assert.ok((await browser.eval('document.querySelectorAll("[data-day-list] .cal-card").length')) >= 25);

		// Requirement 7: Month view (?ansicht=monat) — real <table>, Monday first, +N overflow, day click, empty July, mobile count-only.
		await browser.goto(`${liveSrv.origin}/?ansicht=monat`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		const monthInfo = await browser.eval(`(() => {
			const ths = [...document.querySelectorAll('[data-month-table] thead th')].map(el => el.textContent.trim());
			const more = document.querySelector('[data-cell-date="2026-05-21"] .cal-day-more')?.textContent?.trim();
			return { firstTh: ths[0], countTh: ths.length, more };
		})()`);
		assert.equal(monthInfo.countTh, 7);
		assert.match(monthInfo.firstTh, /^Mo/);
		assert.equal(monthInfo.more, "+2", "busy day with 5 dates shows +2 after 3 visible entries");

		// Click busy day -> selected day list beneath shows all 5 dates.
		await browser.eval("document.querySelector('[data-cell-date=\"2026-05-21\"] button')?.click()");
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		assert.equal(await browser.eval('document.querySelectorAll("[data-selected-day-panel] .cal-card").length'), 5);

		// Navigate next month twice (June -> July 2026) -> empty month note shown cleanly!
		await browser.eval('document.querySelector("[data-month-next]")?.click()');
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		await browser.eval('document.querySelector("[data-month-next]")?.click()');
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		assert.equal(await browser.eval('Boolean(document.querySelector("[data-empty-month]"))'), true);

		// Item 2: Small screens (< 640px) fold the 3 selects into a closed <details> "Filter",
		// open it with active count when any select is set, and show first day heading + first date at 375x812.
		await browser.setViewport(375, 812);
		await browser.goto(`${liveSrv.origin}/`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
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
		assert.equal(mobileStart.hasDetails, true, "mobile must wrap the 3 selects in <details data-mobile-filters>");
		assert.equal(mobileStart.isOpen, false, "mobile filter <details> must be closed when no select is active");
		assert.match(mobileStart.summary, /^Filter$/);
		assert.ok(
			mobileStart.headingTop !== null && mobileStart.headingTop >= 0 && mobileStart.headingBottom <= 812,
			`first day heading must be visible without scrolling at 375x812 (got top=${mobileStart.headingTop}, bottom=${mobileStart.headingBottom})`,
		);
		assert.ok(
			mobileStart.cardTop !== null && mobileStart.cardTop >= 0 && mobileStart.cardBottom <= 812,
			`first date card must be visible without scrolling at 375x812 (got top=${mobileStart.cardTop}, bottom=${mobileStart.cardBottom})`,
		);

		await browser.goto(`${liveSrv.origin}/?ort=kuestenblick&art=sport`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
		const mobileFiltered = await browser.eval(`(() => {
			const details = document.querySelector('details[data-mobile-filters]');
			const summary = details?.querySelector('summary')?.textContent?.trim() ?? '';
			return { isOpen: details ? details.open : null, summary };
		})()`);
		assert.equal(mobileFiltered.isOpen, true, "mobile filter <details> must open when a select filter is active");
		assert.match(mobileFiltered.summary, /2/, `summary must state active count 2 (got "${mobileFiltered.summary}")`);

		// Requirement 7 & 18: Below 640px (320px!) day cells hide inline titles and show count badge only; zero horizontal overflow.
		await browser.setViewport(320, 720);
		await browser.goto(`${liveSrv.origin}/?ansicht=monat`);
		await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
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
		assert.equal(mobileMonth.overflow, false, "month view must not overflow horizontally at 320px");

		// Check zero horizontal overflow at 320px across all key routes.
		for (const route of ["/", `/termin/${changedEventId}/`, "/abonnieren/", "/quellen/"]) {
			await browser.goto(`${liveSrv.origin}${route}`);
			const overflow = await browser.eval("document.documentElement.scrollWidth > window.innerWidth");
			assert.equal(overflow, false, `${route}: must not overflow horizontally at 320px`);
		}

		// Print & forced-colors checks (Requirement 18).
		await browser.setViewport(1280, 900);
		await browser.goto(`${liveSrv.origin}/`);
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
		const forcedBorder = await browser.eval(
			'getComputedStyle(document.querySelector("[data-view-list]")).borderTopStyle',
		);
		assert.notEqual(forcedBorder, "none");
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
		await browser.close();
		await liveSrv.close();
		await rm(tmp, { recursive: true, force: true });
	}
});
