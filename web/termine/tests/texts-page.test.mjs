// Integration & browser tests for Requirement 9 (event description rendering, XSS safety,
// attribution, lang="de", schema.org/Event description, 2-line clamp without CLS, search ranking)
// and Requirement 11 (accurate Sources page copy in DE and EN).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor, waitForSearch } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

test("Old dates.json without top-level texts builds cleanly (Requirement 7)", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-texts-old-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = generateFixture(FIXTURE_NOW);
		delete bundle.dates.texts;
		writeFixtureBundle(apiDir, bundle);
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);
		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		assert.match(homeHtml, /Seedorfer Frühlingsmarkt/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Event texts render safely on DE/EN pages, JSON-LD, Sources page and Chromium list/search", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-texts-page-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const bundle = generateFixture(FIXTURE_NOW);

		const kino = bundle.dates.dates.find((d) => d.title.includes("Kult-Kino"));
		const chor = bundle.dates.dates.find((d) => d.title.includes("Sonntagsgottesdienst"));
		const markt = bundle.dates.dates.find((d) => d.title.includes("Frühlingsmarkt"));
		const reparatur = bundle.dates.dates.find((d) => d.title.includes("Reparatur-Café"));
		assert.ok(kino && chor && markt && reparatur);

		const xssPayload = [
			"Erster Absatz mit sicherem Link https://kultur.seedorf.invalid/programm und Stichwort Sternenklang.",
			"Zweite Zeile mit <script>window.__xss=1</script> und <img src=x onerror=window.__xss=2>.",
			"",
			"Zweiter Absatz: javascript:alert(1) <scr<script>ipt> &#60;script&#62; [Kontakt: siehe Quelle].",
		].join("\n");
		const longNdText =
			"Unveränderlicher Text unter CC BY-NC-ND 4.0, der auf der Terminseite vollständig stehen muss und in der Liste nicht gekürzt werden darf. "
				.repeat(12)
				.trim();

		bundle.dates.texts = [
			{
				event: kino.event,
				text: xssPayload,
				source: { id: "kultur", name: "Kulturverein Seedorf", url: "https://kultur.seedorf.invalid/kino" },
				licence: "CC-BY-SA-4.0",
				may_excerpt: true,
			},
			{
				event: chor.event,
				text: "Chormusik am Sonntagmorgen.\n\nIm Anschluss Kirchenkaffee im Gemeindesaal.",
				source: chor.source,
				licence: null,
				may_excerpt: true,
			},
			{
				event: markt.event,
				text: "Langer Einladungstext für die Startseiten-Vorschau. ".repeat(12).trim(),
				source: {
					id: "tourismus",
					name: "Tourismus-Info Seedorf",
					url: "https://tourismus.seedorf.invalid/markt",
				},
				licence: "CC-BY-SA-4.0",
				may_excerpt: true,
			},
			{
				event: reparatur.event,
				text: longNdText,
				source: reparatur.source,
				licence: "CC-BY-NC-ND-4.0",
				may_excerpt: false,
			},
		];

		// Add a later date whose title matches "Sternenklang" so title-first search ranking is testable.
		const laterTitleHitId = "10000000-0000-4000-8000-000000000777";
		bundle.dates.dates.push({
			...kino,
			event: laterTitleHitId,
			title: "Sternenklang am Strand",
			starts_on: "2026-05-20",
			starts_at: "2026-05-20T20:00:00+02:00",
			ends_at: null,
		});
		writeFixtureBundle(apiDir, bundle);

		const buildRes = runTermineBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

		// 1. German event page: heading "Beschreibung" below dates, paragraphs, safe links, attribution, JSON-LD.
		const deHtml = await readFile(path.join(outDir, "termin", kino.event, "index.html"), "utf8");
		assert.match(deHtml, /<h2 id="event-description-heading"[^>]*>\s*Beschreibung\s*<\/h2>/);
		assert.ok(
			deHtml.indexOf("event-dates-heading") < deHtml.indexOf("event-description-heading"),
			"Beschreibung must appear below time and place (after dates section)",
		);
		assert.ok(
			deHtml.indexOf("event-description-heading") < deHtml.indexOf("event-report-heading"),
			"Beschreibung must appear before report section",
		);
		assert.match(deHtml, /<p>[\s\S]*?<br\s*\/?>[\s\S]*?<\/p>/);
		assert.match(
			deHtml,
			/<a[^>]*href="https:\/\/kultur\.seedorf\.invalid\/programm"[^>]*rel="nofollow noopener"[^>]*>/,
		);
		assert.doesNotMatch(deHtml, /<script>window\.__xss/);
		assert.doesNotMatch(deHtml, /<img[^>]*onerror=/);
		assert.doesNotMatch(deHtml, /href="javascript:/i);
		assert.match(
			deHtml,
			/data-event-text-attribution[^>]*>[\s\S]*?Text:[\s\S]*?Kulturverein Seedorf[\s\S]*?CC BY-SA 4\.0/,
		);
		assert.match(deHtml, /href="https:\/\/creativecommons\.org\/licenses\/by-sa\/4\.0\/"/);

		const ldMatch = deHtml.match(/<script type="application\/ld\+json">([\s\S]*?)<\/script>/);
		assert.ok(ldMatch);
		const jsonLd = JSON.parse(ldMatch[1]);
		assert.equal(jsonLd.description, xssPayload);

		// 1b. A text without a stated licence says so; the licence of the date data is named as such.
		const chorHtml = await readFile(path.join(outDir, "termin", chor.event, "index.html"), "utf8");
		assert.match(chorHtml, /data-event-text-attribution[^>]*>[^§]*?keine Lizenz angegeben, Rechte bei der Quelle/);
		assert.match(chorHtml, /Lizenz der Termindaten:/);
		assert.doesNotMatch(deHtml, /keine Lizenz angegeben/);

		// 2. English event page: heading "Description", text marked lang="de".
		const enHtml = await readFile(path.join(outDir, "en/event", kino.event, "index.html"), "utf8");
		assert.match(enHtml, /<h2 id="event-description-heading"[^>]*>\s*Description\s*<\/h2>/);
		assert.match(enHtml, /data-event-description-body[^>]*lang="de"|lang="de"[^>]*data-event-description-body/);
		assert.match(enHtml, /Erster Absatz mit sicherem Link/);

		// 3. Sources page (Requirement 11) accurately explains what is taken over in both languages.
		const deSources = await readFile(path.join(outDir, "quellen/index.html"), "utf8");
		assert.match(deSources, /Beschreibungstext/);
		assert.match(deSources, /ohne Kontaktdaten/);
		assert.match(deSources, /Bilder werden nicht übernommen/);

		const enSources = await readFile(path.join(outDir, "en/sources/index.html"), "utf8");
		assert.match(enSources, /plain description text without contact details/);
		assert.match(enSources, /pictures are not taken over/);

		// 3b. M3: -ND text (may_excerpt=false) has NO excerpt on the list page, while its event page shows it whole.
		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const ndCardRe = new RegExp(`data-event-id="${reparatur.event}"[\\s\\S]*?<\\/li>`);
		const ndCardMatch = homeHtml.match(ndCardRe);
		assert.ok(ndCardMatch, "ND event card must appear on start page");
		assert.doesNotMatch(ndCardMatch[0], /data-card-excerpt/, "M3: -ND text must not render a cut list excerpt");
		const ndEventHtml = await readFile(path.join(outDir, "termin", reparatur.event, "index.html"), "utf8");
		assert.ok(ndEventHtml.includes(longNdText), "M3: event page must show the -ND text whole");

		// 3c. M2: joined event whose excerpt comes from a further source names that source and its licence on the list card.
		const joinedCardRe = new RegExp(`data-event-id="${markt.event}"[\\s\\S]*?<\\/li>`);
		const joinedCardMatch = homeHtml.match(joinedCardRe);
		assert.ok(joinedCardMatch, "joined event card must appear on start page");
		assert.match(joinedCardMatch[0], /data-card-excerpt/);
		assert.match(joinedCardMatch[0], /data-card-text-attribution/);
		assert.match(joinedCardMatch[0], /Tourismus-Info Seedorf/);
		assert.match(joinedCardMatch[0], /href="https:\/\/tourismus\.seedorf\.invalid\/markt"/);
		assert.match(joinedCardMatch[0], /CC BY-SA 4\.0/);
		assert.match(joinedCardMatch[0], /href="https:\/\/creativecommons\.org\/licenses\/by-sa\/4\.0\/"/);

		// 4. Chromium checks: 2-line clamp, zero layout jump gated on server HTML -> live hydration, title-first search, zero XSS.
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			// Gate /api/v1/dates.json behind an explicit Promise so the first snapshot is guaranteed to be SSR HTML.
			let releaseLiveDates;
			const liveDatesGate = new Promise((resolve) => {
				releaseLiveDates = resolve;
			});
			const srv = await startTermineServer(outDir, {
				liveDatesFile: path.join(apiDir, "dates.json"),
				liveDatesGate,
			});
			const browser = await launchCdpBrowser(chromeBin);
			try {
				await browser.setViewport(1280, 900);
				await browser.goto(`${srv.origin}/`);
				await waitForSearch(browser);
				await waitFor(browser, `Boolean(document.querySelector('[data-card-excerpt]'))`);
				await browser.eval("document.fonts.ready");
				await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");

				// Prove live data has NOT arrived yet (SSR-only more-months nav is still present).
				const stillSsr = await browser.eval(`Boolean(document.querySelector('[data-more-months]'))`);
				assert.equal(stillSsr, true, "L6: first snapshot must run strictly before /api/v1/dates.json is released");

				// Snapshot every SSR card's vertical geometry before releasing /api/v1/dates.json,
				// and observe any layout shifts occurring when live data hydrates.
				const beforeCards = await browser.eval(`(() => {
					window.__hydrationCls = 0;
					try {
						new PerformanceObserver((list) => {
							for (const entry of list.getEntries()) {
								if (!entry.hadRecentInput) window.__hydrationCls += entry.value;
							}
						}).observe({ type: "layout-shift", buffered: false });
					} catch {}
					return [...document.querySelectorAll('.cal-card')].slice(0, 10).map((c) => {
						const r = c.getBoundingClientRect();
						return {
							id: c.getAttribute('data-event-id'),
							top: Math.round(r.top * 10) / 10,
							height: Math.round(r.height * 10) / 10,
						};
					});
				})()`);
				assert.ok(beforeCards.length >= 3);

				// Now release /api/v1/dates.json and wait for live hydration to finish.
				releaseLiveDates();
				await waitFor(browser, `!document.querySelector('[data-more-months]')`);
				await browser.eval("new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)))");

				const afterCheck = await browser.eval(`(() => {
					const el = document.querySelector('[data-card-excerpt]');
					const style = getComputedStyle(el);
					const lh = Number.parseFloat(style.lineHeight);
					const cards = [...document.querySelectorAll('.cal-card')].slice(0, 10).map((c) => {
						const r = c.getBoundingClientRect();
						return {
							id: c.getAttribute('data-event-id'),
							top: Math.round(r.top * 10) / 10,
							height: Math.round(r.height * 10) / 10,
						};
					});
					return {
						height: el.getBoundingClientRect().height,
						lineHeight: lh,
						hydrationCls: window.__hydrationCls ?? 0,
						cards,
						xss: window.__xss ?? null,
					};
				})()`);
				assert.equal(afterCheck.xss, null);
				assert.equal(
					afterCheck.hydrationCls,
					0,
					`list with excerpts must have zero layout shift on live hydration (got CLS=${afterCheck.hydrationCls})`,
				);
				assert.deepEqual(
					afterCheck.cards,
					beforeCards,
					"visible SSR cards must keep identical top and height when live dates.json arrives",
				);
				assert.ok(
					afterCheck.height <= afterCheck.lineHeight * 2 + 4,
					`list excerpt must be clamped to at most 2 lines (height=${afterCheck.height}, lh=${afterCheck.lineHeight})`,
				);

				// Search for "Sternenklang": later-day title hit MUST rank strictly before today's text-only hit.
				await browser.eval(`(() => {
					const input = document.getElementById('cal-search');
					input.value = 'Sternenklang';
					input.dispatchEvent(new Event('input', { bubbles: true }));
				})()`);
				await waitFor(browser, `document.querySelectorAll('.cal-card').length === 2`);
				const orderedIds = await browser.eval(
					`[...document.querySelectorAll('.cal-card')].map(c => c.getAttribute('data-event-id'))`,
				);
				assert.deepEqual(orderedIds, [laterTitleHitId, kino.event]);

				// Event page in Chromium executes zero injected scripts.
				await browser.goto(`${srv.origin}/termin/${kino.event}/`);
				const eventXss = await browser.eval(`window.__xss ?? null`);
				assert.equal(eventXss, null);
			} finally {
				await browser.close();
				await srv.close();
			}
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
