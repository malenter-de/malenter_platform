// Integration & headless Chromium tests for Requirement 6 (Thema multi-select filter,
// URL persistence, hiding tags without coming dates, bilingual tag search, tag links
// with script vs plain text without script, keyboard, 320px and axe-core) and
// backward compatibility with older dates.json without tags.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor, waitForSearch } from "./helpers/wait.mjs";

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

test("Old dates.json without top-level or per-date tags builds cleanly", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-tags-old-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = generateFixture(FIXTURE_NOW);
		delete bundle.dates.tags;
		for (const d of bundle.dates.dates) delete d.tags;
		writeFixtureBundle(apiDir, bundle);

		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);
		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.doesNotMatch(homeHtml, /data-topic-filters/);
		assert.doesNotMatch(homeHtml, /data-card-tags/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Tags render as plain text without script, upgrade to filter links with script, filter multi-select OR, search bilingually, and pass 320px + axe", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-tags-page-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = generateFixture(FIXTURE_NOW);
		// Ensure an upcoming concert with title not containing "Musik" or "Music" is tagged "musik"
		// so bilingual tag search ("Musik" / "Music") is proven strictly via the tag name.
		const concertId = "30000000-0000-4000-8000-000000000001";
		const sample = bundle.dates.dates.find((d) => d.title.includes("Kult-Kino"));
		assert.ok(sample);
		bundle.dates.dates.push({
			...sample,
			event: concertId,
			title: "Abend mit der Seedorfer Kantorei",
			starts_on: "2026-05-18",
			starts_at: "2026-05-18T19:30:00+02:00",
			ends_at: null,
			tags: ["musik", "altes-thema"],
		});
		// Tag "ausstellungen" is declared in TAG_DEFS but has only a past event -> must NOT be offered.
		const pastOnly = {
			...sample,
			event: "30000000-0000-4000-8000-000000000002",
			title: "Alte Ausstellung im April",
			starts_on: "2026-04-20",
			starts_at: "2026-04-20T14:00:00+02:00",
			ends_at: null,
			tags: ["ausstellungen"],
		};
		bundle.dates.dates.push(pastOnly);
		writeFixtureBundle(apiDir, bundle);

		const buildRes = runTermineBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

		// 1. Static HTML (served without script): tags stand strictly as plain text <span>, never <a>!
		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.match(homeHtml, /<span[^>]*data-event-tag="kino"[^>]*>Kino<\/span>/);
		assert.doesNotMatch(homeHtml, /<a[^>]*data-event-tag=/);
		assert.doesNotMatch(homeHtml, /data-topic-filter="ausstellungen"/);
		const homeEnHtml = await readFile(path.join(outDir, "en/index.html"), "utf8");
		const legend = (html) => html.match(/<fieldset[^>]*data-topic-filters[^>]*>\s*<legend[^>]*>([^<]*)</)?.[1];
		assert.equal(legend(homeHtml), "Thema");
		assert.equal(legend(homeEnHtml), "Topic");
		assert.doesNotMatch(homeHtml, /data-topic-filter="altes-thema"/);
		assert.doesNotMatch(homeHtml, /data-event-tag="altes-thema"/);

		const eventDeHtml = await readFile(path.join(outDir, "termin", concertId, "index.html"), "utf8");
		assert.match(
			eventDeHtml,
			/<span[^>]*data-event-tag="musik"[^>]*data-tag-href="\/\?thema=musik"[^>]*>\s*Musik\s*<\/span>/,
		);
		assert.doesNotMatch(eventDeHtml, /<a[^>]*data-event-tag=/);
		assert.doesNotMatch(eventDeHtml, /data-event-tag="altes-thema"/);

		const eventEnHtml = await readFile(path.join(outDir, "en/event", concertId, "index.html"), "utf8");
		assert.match(
			eventEnHtml,
			/<span[^>]*data-event-tag="musik"[^>]*data-tag-href="\/en\/\?thema=musik"[^>]*>\s*Music\s*<\/span>/,
		);
		assert.doesNotMatch(eventEnHtml, /<a[^>]*data-event-tag=/);

		const archiveHtml = await readFile(path.join(outDir, "monat/2026-08/index.html"), "utf8");
		assert.match(archiveHtml, /<span[^>]*data-event-tag="[a-z0-9-]+"[^>]*>[^<]+<\/span>/);
		assert.doesNotMatch(archiveHtml, /<a[^>]*data-event-tag=/);

		// 2. Headless Chromium: with script, tags become links; multi-select Thema (OR) persists in URL;
		//    tag without coming date is hidden; search finds event by tag name in DE & EN; keyboard, 320px & axe pass.
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) return;
		const axeBundle = await loadAxeCoreSource();
		const srv = await startTermineServer(outDir, { liveDatesFile: path.join(apiDir, "dates.json") });
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);
			await browser.goto(`${srv.origin}/`);
			await waitFor(browser, `Boolean(document.querySelector('a[data-event-tag="musik"]'))`);

			// Tag without coming date ("ausstellungen") and undeclared slug ("altes-thema") are not offered.
			const offeredSlugs = await browser.eval(
				`[...document.querySelectorAll('[data-topic-filter]')].map(el => el.getAttribute('data-topic-filter'))`,
			);
			assert.equal(offeredSlugs.includes("ausstellungen"), false);
			assert.equal(offeredSlugs.includes("altes-thema"), false);
			assert.equal(offeredSlugs.includes("musik"), true);
			assert.equal(offeredSlugs.includes("kino"), true);

			// Select "musik" via keyboard (Enter), then add "kino" (multi-select OR) -> URL holds both!
			await browser.eval(`document.querySelector('[data-topic-filter="musik"]')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `location.search.includes('thema=musik')`);
			const musikCount = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			assert.ok(musikCount >= 1);

			await browser.eval(`document.querySelector('[data-topic-filter="kino"]')?.focus()`);
			await pressKey(browser, " ", "Space", 32, " ");
			await waitFor(
				browser,
				`location.search.includes('thema=musik%2Ckino') || location.search.includes('thema=musik,kino')`,
			);
			const combinedCount = await browser.eval(`document.querySelectorAll('[data-day-list] .cal-card').length`);
			assert.ok(combinedCount > musikCount, "OR multi-select must include both musik and kino dates");

			// Reload keeps selected topics from URL.
			await browser.goto(`${srv.origin}/?thema=musik,kino`);
			await waitFor(
				browser,
				`document.querySelector('[data-topic-filter="musik"]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('[data-topic-filter="kino"]')?.getAttribute('aria-pressed') === 'true'`,
			);

			// Search finds concert by German tag name ("Musik") and English tag name ("Music")!
			await browser.goto(`${srv.origin}/`);
			await waitForSearch(browser);
			for (const term of ["Musik", "Music"]) {
				await browser.eval(`(() => {
					const input = document.getElementById('cal-search');
					input.value = ${JSON.stringify(term)};
					input.dispatchEvent(new Event('input', { bubbles: true }));
				})()`);
				await waitFor(browser, `Boolean(document.querySelector('[data-event-id="${concertId}"]'))`);
			}

			// Clicking a tag link on a card navigates to the filtered list for that tag.
			await browser.eval(`document.querySelector('[data-event-id="${concertId}"] a[data-event-tag="musik"]')?.click()`);
			await waitFor(
				browser,
				`location.search === '?thema=musik' && document.querySelector('[data-topic-filter="musik"]')?.getAttribute('aria-pressed') === 'true'`,
			);

			// Review 1 M2: activating a tag link on a card below the fold keeps keyboard focus
			// (never drops to BODY) and brings the top of the filtered list into the viewport.
			await browser.goto(`${srv.origin}/`);
			await waitFor(browser, `document.querySelectorAll('[data-day-list] a[data-event-tag]').length >= 8`);
			const deepTagInfo = await browser.eval(`(() => {
				const links = [...document.querySelectorAll('[data-day-list] a[data-event-tag]')];
				const target = links[links.length - 1];
				target.scrollIntoView({ block: 'center' });
				target.focus();
				return {
					slug: target.getAttribute('data-event-tag'),
					scrollYBefore: window.scrollY,
					listTopBefore: document.querySelector('[data-day-list]').getBoundingClientRect().top,
				};
			})()`);
			assert.ok(deepTagInfo.scrollYBefore > 200, "target card must be below the fold");
			assert.ok(deepTagInfo.listTopBefore < 0, "list top must start above viewport before activating tag");
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(browser, `location.search === '?thema=' + ${JSON.stringify(deepTagInfo.slug)}`);
			await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
			const afterDeepTag = await browser.eval(`(() => ({
				activeTag: document.activeElement?.tagName ?? '',
				listTop: document.querySelector('[data-day-list]')?.getBoundingClientRect().top ?? -9999,
				vh: window.innerHeight,
			}))()`);
			assert.notEqual(afterDeepTag.activeTag, "BODY", "M2: focus must not drop to BODY after card tag activation");
			assert.ok(
				afterDeepTag.listTop >= 0 && afterDeepTag.listTop < afterDeepTag.vh,
				`M2: list start must be inside viewport, got top=${afterDeepTag.listTop} (vh=${afterDeepTag.vh})`,
			);

			// Also from month view: activating a card tag switches to list view with valid focus & viewport.
			await browser.goto(`${srv.origin}/?ansicht=monat&monat=2026-05&tag=2026-05-18`);
			await waitFor(
				browser,
				`Boolean(document.querySelector('[data-selected-day-panel] a[data-event-tag="musik"]')) && !document.querySelector('[data-loading-dates]')`,
			);
			await browser.eval("new Promise(r => setTimeout(r, 100))");
			await browser.eval(`document.querySelector('[data-selected-day-panel] a[data-event-tag="musik"]')?.focus()`);
			await pressKey(browser, "Enter", "Enter", 13, "\r");
			await waitFor(
				browser,
				`location.search === '?thema=musik' && Boolean(document.querySelector('[data-day-list]'))`,
			);
			await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");
			const afterMonthTag = await browser.eval(`(() => ({
				activeTag: document.activeElement?.tagName ?? '',
				listTop: document.querySelector('[data-day-list]')?.getBoundingClientRect().top ?? -9999,
				vh: window.innerHeight,
			}))()`);
			assert.notEqual(afterMonthTag.activeTag, "BODY", "M2: focus must not drop to BODY from month view");
			assert.ok(
				afterMonthTag.listTop >= 0 && afterMonthTag.listTop < afterMonthTag.vh,
				`M2: list start from month view must be inside viewport, got top=${afterMonthTag.listTop}`,
			);

			// Review 1 L3: month archive renders plain-text spans without script and upgrades them to links with script.
			await browser.goto(`${srv.origin}/monat/2026-08/`);
			await waitFor(browser, `document.querySelectorAll('a[data-event-tag]').length > 0`);
			const archiveTagState = await browser.eval(`(() => ({
				links: [...document.querySelectorAll('a[data-event-tag]')].map(a => a.getAttribute('href')),
				spans: document.querySelectorAll('span[data-event-tag]').length,
			}))()`);
			assert.ok(archiveTagState.links.length > 0);
			assert.equal(archiveTagState.spans, 0);
			assert.ok(archiveTagState.links.every((href) => typeof href === "string" && href.startsWith("/?thema=")));

			// Event page upgrades tags to links to the filtered list (DE & EN).
			await browser.goto(`${srv.origin}/termin/${concertId}/`);
			await waitFor(browser, `Boolean(document.querySelector('a[data-event-tag="musik"]'))`);
			const deHref = await browser.eval(`document.querySelector('a[data-event-tag="musik"]')?.getAttribute('href')`);
			assert.equal(deHref, "/?thema=musik");

			await browser.goto(`${srv.origin}/en/event/${concertId}/`);
			await waitFor(browser, `Boolean(document.querySelector('a[data-event-tag="musik"]'))`);
			const enHref = await browser.eval(`document.querySelector('a[data-event-tag="musik"]')?.getAttribute('href')`);
			assert.equal(enHref, "/en/?thema=musik");

			// Clicking tag link on event page opens filtered list!
			await browser.eval(`document.querySelector('a[data-event-tag="musik"]')?.click()`);
			await waitFor(
				browser,
				`location.pathname === '/en/' && location.search.includes('thema=musik') && document.querySelector('[data-topic-filter="musik"]')?.getAttribute('aria-pressed') === 'true'`,
			);

			// 320px overflow check with active Thema filters open.
			await browser.setViewport(320, 720);
			await browser.goto(`${srv.origin}/?thema=musik,kino`);
			await waitFor(browser, `document.querySelector('details[data-mobile-filters]')?.open === true`);
			const overflow = await browser.eval("document.documentElement.scrollWidth > window.innerWidth");
			assert.equal(overflow, false, "320px viewport with Thema filters must not overflow horizontally");

			// axe-core audit in light and dark modes with Thema filters active and on event page.
			if (axeBundle) {
				await browser.setViewport(1280, 900);
				for (const route of ["/?thema=musik,kino", `/termin/${concertId}/`, `/en/event/${concertId}/`]) {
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
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
