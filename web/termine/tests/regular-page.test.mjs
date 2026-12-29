// Built-site and headless Chromium E2E tests for Requirements 2, 4, 6, 7, 8, 9, 10, 11, 13, 15, 17:
// Regular events block (SSR without script + hydration with zero CLS), 14-day exceptions,
// Heute/Wochenende compact lines, Month grid & archive ordering/quieter/"+n", search 3 dates,
// only-regular empty list state, switch + URL + counts, topics (incl. regular-only topic),
// subscribe page beside Alles, old dates.json compatibility, keyboard, 320px and axe-core light/dark.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor, waitForAllDates, waitForSearch } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

function addDays(dateKey, delta) {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	const dt = new Date(Date.UTC(y, m - 1, d + delta));
	return dt.toISOString().slice(0, 10);
}

function buildRegularMunicipalityBundle() {
	const bundle = generateFixture(FIXTURE_NOW);
	// Add a topic carried ONLY by a regular event (Requirement 17) without mutating shared TAG_DEFS.
	bundle.dates.tags = [
		...bundle.dates.tags,
		{
			slug: "fuehrungen-natur",
			name: { de: "Führungen und Natur", en: "Guided tours and nature" },
		},
	];
	// Add ohne-regelmaessiges directly after alles in group "all" (Requirement 13).
	const alles = bundle.feeds.feeds[0];
	bundle.feeds.feeds.splice(1, 0, {
		slug: "ohne-regelmaessiges",
		group: "all",
		title: { de: "Alles ohne Regelmäßiges", en: "All but the regular dates" },
		description: {
			de: "Alle öffentlichen Termine in Seedorf ohne den Kreistag und ohne wöchentliche Reihen.",
			en: "All public dates in Seedorf excluding district council and weekly series.",
		},
		ics: "https://kalender.seedorf.invalid/abo/ohne-regelmaessiges.ics",
		rss: "https://kalender.seedorf.invalid/abo/ohne-regelmaessiges.xml",
		ahead: alles.ahead,
	});
	for (const d of bundle.dates.dates) {
		d.regular = false;
		if (d.feeds.includes("alles")) {
			d.feeds = ["alles", "ohne-regelmaessiges", ...d.feeds.filter((f) => f !== "alles")];
		}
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
		regular: extra.regular ?? true,
		status: extra.status ?? "confirmed",
		place: extra.place ?? sample.place,
		category: extra.category ?? "veranstaltungen",
		tags: extra.tags ?? [],
		feeds: extra.regular === false ? ["alles", "ohne-regelmaessiges", "veranstaltungen"] : ["alles", "veranstaltungen"],
		change: extra.change ?? null,
	});

	// 1. Weekly market (Thursdays 8-12, starting 2026-05-21 for 16 weeks so it also reaches /monat/2026-08/;
	// 2026-05-21 cancelled within 14d, 2026-05-28 moved within 14d).
	const marketId = "40000000-0000-4000-8000-000000000001";
	for (let i = 0; i < 16; i += 1) {
		const day = addDays("2026-05-21", 7 * i);
		const isCancelled = i === 0;
		const isMoved = i === 1;
		bundle.dates.dates.push(
			makeEntry(marketId, "Wochenmarkt Seedorf", day, "08:00", "12:00", {
				tags: ["essen-maerkte"],
				status: isCancelled ? "cancelled" : "confirmed",
				change: isMoved
					? { at: "2026-05-14T12:00:00Z", starts_on: null, starts_at: `${day}T07:30:00+02:00`, place: null }
					: null,
			}),
		);
	}
	// Non-regular evening event on the same August Thursday (2026-08-20) to prove month-archive ordering!
	bundle.dates.dates.push(
		makeEntry("40000000-0000-4000-8000-000000000005", "Sommerkonzert im August", "2026-08-20", "19:00", "21:00", {
			regular: false,
			tags: ["musik"],
		}),
	);

	// 2. Tour on two weekdays (Wed + Sat 14:30-15:30, starting today/Saturday 2026-05-16 -> appears on Wochenende!).
	// Carries regular-only topic "fuehrungen-natur".
	const tourId = "40000000-0000-4000-8000-000000000002";
	for (let w = 0; w < 6; w += 1) {
		bundle.dates.dates.push(
			makeEntry(tourId, "Seeführung zu Fuß", addDays("2026-05-16", 7 * w), "14:30", "15:30", {
				tags: ["fuehrungen-natur"],
			}),
		);
		bundle.dates.dates.push(
			makeEntry(tourId, "Seeführung zu Fuß", addDays("2026-05-20", 7 * w), "14:30", "15:30", {
				tags: ["fuehrungen-natur"],
			}),
		);
	}

	// 3. Running-out regular series (Fridays 17:00, starting TODAY 2026-05-15 -> appears on Heute!; 2nd date withdrawn).
	const runoutId = "40000000-0000-4000-8000-000000000003";
	for (let i = 0; i < 3; i += 1) {
		bundle.dates.dates.push(
			makeEntry(runoutId, "Frühlings-Lauftreff", addDays("2026-05-15", 7 * i), "17:00", "18:00", {
				tags: ["sport-gesundheit"],
				status: i === 1 ? "withdrawn" : "confirmed",
			}),
		);
	}

	// 4. Fortnightly course & monthly club evening (NOT regular -> stay in day list).
	const fortnightId = "40000000-0000-4000-8000-000000000004";
	for (let i = 0; i < 4; i += 1) {
		bundle.dates.dates.push(
			makeEntry(fortnightId, "Töpferkurs vierzehntägig", addDays("2026-05-19", 14 * i), "18:00", "20:00", {
				regular: false,
				tags: ["kultur"],
			}),
		);
	}
	const monthlyId = "40000000-0000-4000-8000-000000000006";
	for (const day of ["2026-05-25", "2026-06-22", "2026-07-27", "2026-08-24"]) {
		bundle.dates.dates.push(
			makeEntry(monthlyId, "Vereinsabend monatlich", day, "19:30", "21:30", {
				regular: false,
				tags: ["kultur"],
			}),
		);
	}

	return { bundle, marketId, tourId, runoutId, fortnightId, monthlyId };
}

test("Requirement 2: older dates.json without regular field builds and renders unchanged without block or switch", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-regular-old-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = generateFixture(FIXTURE_NOW);
		for (const d of bundle.dates.dates) delete d.regular;
		writeFixtureBundle(apiDir, bundle);

		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);
		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.doesNotMatch(homeHtml, /data-regular-block/);
		assert.doesNotMatch(homeHtml, /data-toggle-regular/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("M1: ended regular event with all coming dates withdrawn is omitted from block and shown as withdrawn cards in list", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-regular-m1-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const { bundle, marketId } = buildRegularMunicipalityBundle();
		// Organiser ends the market: every coming market date is withdrawn, while regular remains true from past dates.
		for (const d of bundle.dates.dates) {
			if (d.event === marketId) {
				d.status = "withdrawn";
			}
		}
		writeFixtureBundle(apiDir, bundle);
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);
		const html = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.doesNotMatch(html, new RegExp(`data-regular-event="${marketId}"`));
		// Every coming market date inside the 60-day SSR window (at least 6 Thursdays, not just 2 within 14d) stands as a card.
		const withdrawnCards = html.match(new RegExp(`data-event-id="${marketId}"[^>]*data-status="withdrawn"`, "g")) ?? [];
		assert.ok(
			withdrawnCards.length >= 6,
			`expected all withdrawn market dates in SSR window as cards, got ${withdrawnCards.length}`,
		);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Requirements 4–11, 13, 15, 17: SSR without script, interactive block/exceptions/compact/search/switch/month/topics/subscribe/axe/320px/zero-CLS", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-regular-page-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const { bundle, marketId, tourId, runoutId, fortnightId, monthlyId } = buildRegularMunicipalityBundle();
		writeFixtureBundle(apiDir, bundle);

		const buildRes = runTermineBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

		// 1. Static HTML without script (Req 4, 6, 8, 11, 13, 17).
		const deHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.match(deHtml, /data-regular-block/);
		assert.match(deHtml, /Regelmäßig in Seedorf/);
		assert.match(deHtml, /donnerstags 8–12 Uhr/);
		assert.match(deHtml, /mittwochs und samstags 14:30–15:30 Uhr/);
		assert.match(deHtml, /nächster:/);
		// Regular-only topic is offered in Thema filter without script and shown as plain span on regular block line.
		assert.match(deHtml, /data-topic-filter="fuehrungen-natur"/);
		assert.match(deHtml, /<span[^>]*data-event-tag="fuehrungen-natur"[^>]*>Führungen und Natur<\/span>/);
		// Cancelled (market), moved (market), and withdrawn (runout) within 14d stand as cards in the day list too!
		assert.match(deHtml, new RegExp(`data-event-id="${marketId}"[^>]*data-status="cancelled"`));
		assert.match(deHtml, new RegExp(`data-event-id="${runoutId}"[^>]*data-status="withdrawn"`));
		// Fortnightly course and monthly club evening stay in the day list, NOT in the regular block.
		assert.doesNotMatch(deHtml, new RegExp(`data-regular-event="${fortnightId}"`));
		assert.match(deHtml, new RegExp(`data-event-id="${fortnightId}"`));
		assert.doesNotMatch(deHtml, new RegExp(`data-regular-event="${monthlyId}"`));
		assert.match(deHtml, new RegExp(`data-event-id="${monthlyId}"`));

		const enHtml = await readFile(path.join(outDir, "en/index.html"), "utf8");
		assert.match(enHtml, /Regularly in Seedorf/);
		assert.match(enHtml, /Thursdays 8 am–12 pm/);
		assert.match(enHtml, /Wednesdays and Saturdays 2:30–3:30 pm/);

		// Subscribe page shows ohne-regelmaessiges beside Alles in Seedorf with its one-sentence note (Req 13).
		const subHtml = await readFile(path.join(outDir, "abonnieren/index.html"), "utf8");
		assert.match(subHtml, /data-feed-card="alles"[\s\S]*data-feed-card="ohne-regelmaessiges"/);
		assert.match(subHtml, /Alles ohne Regelmäßiges/);
		assert.match(subHtml, /ohne wöchentliche Reihen/);

		// Month archive page puts non-regular cards before regular cards on a shared day (2026-08-20 has both).
		const augArchive = await readFile(path.join(outDir, "monat/2026-08/index.html"), "utf8");
		const day20Match = augArchive.match(/data-day="2026-08-20"[\s\S]*?<\/section>/);
		assert.ok(day20Match, "2026-08-20 must appear in August archive");
		const day20Cards = [...day20Match[0].matchAll(/<li class="cal-card([^"]*)"/g)].map((m) =>
			m[1].includes("is-regular"),
		);
		assert.ok(day20Cards.includes(false) && day20Cards.includes(true));
		assert.ok(day20Cards.lastIndexOf(false) < day20Cards.indexOf(true), "non-regular cards must precede regular cards");

		// 2. Headless Chromium interactive & accessibility verification.
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) return;
		const axeBundle = await loadAxeCoreSource();
		const srv = await startTermineServer(outDir, { liveDatesFile: path.join(apiDir, "dates.json") });
		const fontlessSrv = await startTermineServer(outDir, {
			liveDatesFile: path.join(apiDir, "dates.json"),
			webFonts: false,
		});
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);
			// Install CLS observer before navigating via Page.addScriptToEvaluateOnNewDocument.
			await browser.send("Page.addScriptToEvaluateOnNewDocument", {
				source: `window.__cls = 0; window.__clsSources = []; new PerformanceObserver((list) => {
					for (const e of list.getEntries()) {
						if (!e.hadRecentInput) {
							window.__cls += e.value;
							for (const s of e.sources || []) {
								window.__clsSources.push({ tag: s.node?.tagName, cls: s.node?.className, val: e.value });
							}
						}
					}
				}).observe({ type: 'layout-shift', buffered: true });`,
			});
			await browser.goto(`${fontlessSrv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('[data-regular-block] a[data-event-tag]'))`);
			await waitForAllDates(browser);
			await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");

			const initialState = await browser.eval(`({
				cls: window.__cls,
				clsSources: window.__clsSources,
				hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
				cardCount: document.querySelectorAll('[data-day-list] .cal-card').length,
				regularEvents: [...document.querySelectorAll('[data-regular-event]')].map(el => el.getAttribute('data-regular-event')),
				switchChecked: document.querySelector('[data-toggle-regular]')?.checked ?? null,
			})`);
			assert.ok(
				initialState.cls < 0.01,
				`expected negligible layout shift on hydration (got CLS=${initialState.cls}, sources=${JSON.stringify(initialState.clsSources)})`,
			);
			const shiftedRegularOrList = initialState.clsSources.filter(
				(s) => typeof s.cls === "string" && (s.cls.includes("cal-regular") || s.cls.includes("cal-day")),
			);
			assert.deepEqual(shiftedRegularOrList, [], "regular block and day list must not shift on hydration");
			assert.equal(
				initialState.hitCount,
				`${initialState.cardCount} Termine und 3 regelmäßige Angebote`,
				"L3: displayed hit count must agree with the rendered list cards when exception cards are present",
			);
			assert.deepEqual(initialState.regularEvents, [runoutId, tourId, marketId]);
			assert.equal(initialState.switchChecked, false);
			await browser.goto(`${srv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('[data-regular-block] a[data-event-tag]'))`);
			await waitForAllDates(browser);

			// Req 7: "Heute" and "Wochenende" have NO block on top; regular dates appear as compact lines after cards.
			await browser.eval(`document.querySelector('[data-time-filter="heute"]')?.click()`);
			await waitFor(browser, `location.search.includes('zeit=heute')`);
			const heuteState = await browser.eval(`({
				hasBlock: Boolean(document.querySelector('[data-regular-block]')),
				compactCount: document.querySelectorAll('[data-compact-regular]').length,
				orderOk: (() => {
					const items = [...document.querySelectorAll('[data-day="2026-05-15"] .cal-date-list > li')];
					const firstCompact = items.findIndex(el => el.hasAttribute('data-compact-regular'));
					const lastCard = items.findLastIndex(el => el.classList.contains('cal-card'));
					return firstCompact > lastCard && firstCompact > 0;
				})(),
			})`);
			assert.equal(heuteState.hasBlock, false);
			assert.equal(heuteState.compactCount, 1);
			assert.equal(heuteState.orderOk, true);

			await browser.eval(`document.querySelector('[data-time-filter="wochenende"]')?.click()`);
			await waitFor(browser, `location.search.includes('zeit=wochenende')`);
			const weekendState = await browser.eval(`({
				hasBlock: Boolean(document.querySelector('[data-regular-block]')),
				compactEvents: [...document.querySelectorAll('[data-compact-regular]')].map(el => el.getAttribute('data-event-id')),
			})`);
			assert.equal(weekendState.hasBlock, false);
			assert.deepEqual(weekendState.compactEvents, [tourId]);

			// Req 9: search hitting only a regular event gives ONE line with its next 3 dates + "no other dates" notice.
			await browser.eval(`document.querySelector('[data-time-filter="all"]')?.click()`);
			await waitForSearch(browser);
			await browser.eval(`(() => {
				const input = document.getElementById('cal-search');
				input.value = 'Seeführung';
				input.dispatchEvent(new Event('input', { bubbles: true }));
			})()`);
			await waitFor(browser, `Boolean(document.querySelector('[data-no-other-dates]'))`);
			const searchState = await browser.eval(`({
				regularRows: document.querySelectorAll('[data-regular-event]').length,
				nextText: document.querySelector('[data-regular-next]')?.textContent?.trim() ?? '',
				hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
				hasNoOther: Boolean(document.querySelector('[data-no-other-dates]')),
			})`);
			assert.equal(searchState.regularRows, 1);
			assert.equal(searchState.nextText.split("·").length, 3, `expected 3 dates in "${searchState.nextText}"`);
			assert.equal(searchState.hitCount, "1 regelmäßiges Angebot");
			assert.equal(searchState.hasNoOther, true);

			// Req 17: topic filter carried ONLY by a regular event works and clicking topic link in block filters.
			await browser.eval(`document.querySelector('[data-reset-filters]')?.click()`);
			await waitFor(browser, `!location.search`);
			await browser.eval(
				`document.querySelector('[data-regular-event="${tourId}"] a[data-event-tag="fuehrungen-natur"]')?.click()`,
			);
			await waitFor(browser, `location.search === '?thema=fuehrungen-natur'`);
			const topicState = await browser.eval(`({
				regularRows: document.querySelectorAll('[data-regular-event]').length,
				hasNoOther: Boolean(document.querySelector('[data-no-other-dates]')),
			})`);
			assert.equal(topicState.regularRows, 1);
			assert.equal(topicState.hasNoOther, true);

			// Req 10 & 11: keyboard (Space) toggles switch ON, puts all regular dates individually in list, keeps ?regelmaessig=1 in URL.
			await browser.goto(`${srv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('[data-toggle-regular]'))`);
			await waitForAllDates(browser);
			const cardsBeforeSwitch = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			await browser.eval(`document.querySelector('[data-toggle-regular]')?.focus()`);
			await browser.send("Input.dispatchKeyEvent", {
				type: "rawKeyDown",
				key: " ",
				code: "Space",
				windowsVirtualKeyCode: 32,
				nativeVirtualKeyCode: 32,
				text: " ",
				unmodifiedText: " ",
			});
			await browser.send("Input.dispatchKeyEvent", { type: "char", text: " ", unmodifiedText: " " });
			await browser.send("Input.dispatchKeyEvent", {
				type: "keyUp",
				key: " ",
				code: "Space",
				windowsVirtualKeyCode: 32,
				nativeVirtualKeyCode: 32,
			});
			await waitFor(browser, `location.search.includes('regelmaessig=1')`);
			const afterSwitch = await browser.eval(`({
				hasBlock: Boolean(document.querySelector('[data-regular-block]')),
				cards: document.querySelectorAll('[data-day-list] .cal-card').length,
				hitCount: document.querySelector('[data-hit-count]')?.textContent?.trim() ?? '',
			})`);
			assert.equal(afterSwitch.hasBlock, false);
			assert.ok(afterSwitch.cards > cardsBeforeSwitch);
			assert.match(afterSwitch.hitCount, /^\d+ Termine$/);

			// Reload with ?regelmaessig=1 preserves switch ON.
			await browser.goto(`${srv.origin}/?regelmaessig=1`);
			await waitFor(browser, `document.querySelector('[data-toggle-regular]')?.checked === true`);

			// Req 8: Month grid puts other dates first, regular after & quieter, and "+n" counts them.
			await browser.goto(`${srv.origin}/?ansicht=monat&monat=2026-05&tag=2026-05-21`);
			await waitFor(browser, `Boolean(document.querySelector('[data-month-table]'))`);
			await waitForAllDates(browser);
			const monthCheck = await browser.eval(`(() => {
				const cell = document.querySelector('[data-cell-date="2026-05-21"]');
				const more = cell?.querySelector('.cal-day-more')?.textContent?.trim() ?? '';
				const selectedCards = [...document.querySelectorAll('[data-selected-day-panel] .cal-card')].map(el =>
					el.classList.contains('is-regular'),
				);
				return { more, selectedCards };
			})()`);
			assert.equal(monthCheck.more, "+3"); // 5 non-regular + 1 regular market = 6 -> +3 beyond MAX_CELL_ITEMS=3!
			assert.ok(monthCheck.selectedCards.includes(false) && monthCheck.selectedCards.includes(true));
			assert.ok(monthCheck.selectedCards.lastIndexOf(false) < monthCheck.selectedCards.indexOf(true));

			// Req 11: 320px zero horizontal overflow and axe-core clean in light & dark themes.
			await browser.setViewport(320, 720);
			for (const route of ["/", "/?zeit=heute", "/?regelmaessig=1", "/en/", "/abonnieren/"]) {
				await browser.goto(`${srv.origin}${route}`);
				const overflow = await browser.eval("document.documentElement.scrollWidth > window.innerWidth");
				assert.equal(overflow, false, `320px overflow on ${route}`);
			}

			if (axeBundle) {
				await browser.setViewport(1280, 900);
				for (const route of ["/", "/?zeit=heute", "/?regelmaessig=1", "/?ansicht=monat", "/abonnieren/", "/en/"]) {
					for (const theme of ["light", "dark"]) {
						await browser.goto(`${srv.origin}${route}`);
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
			await srv.close();
			await fontlessSrv.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
