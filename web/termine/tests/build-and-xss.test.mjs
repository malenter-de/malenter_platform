// Built-site verification for Requirements 2, 5, 8 (no-script HTML), 9, 10, 11, 12, 14, 15 (XSS & javascript:).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

test("Requirement 2: Astro build fails naming the missing or invalid answer file", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-bad-api-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await rm(path.join(apiDir, "feeds.json"));
		const missingRes = runTermineBuild(apiDir, outDir, {
			TERMINE_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.notEqual(missingRes.status, 0);
		assert.match(`${missingRes.stdout}\n${missingRes.stderr}`, /feeds\.json/);

		await cp(path.join(fixtureApiDir, "feeds.json"), path.join(apiDir, "feeds.json"));
		const badSources = JSON.parse(await readFile(path.join(apiDir, "sources.json"), "utf8"));
		badSources.sources[0].kind = "invalid_kind";
		await writeFile(path.join(apiDir, "sources.json"), JSON.stringify(badSources), "utf8");
		const invalidRes = runTermineBuild(apiDir, outDir, {
			TERMINE_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.notEqual(invalidRes.status, 0);
		assert.match(`${invalidRes.stdout}\n${invalidRes.stderr}`, /sources\.json/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Requirements 5, 8, 9, 10, 11, 12, 14: built static HTML works without script across DE and EN pages", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-static-"));
	const outDir = path.join(tmp, "dist");
	try {
		const res = runTermineBuild(fixtureApiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		const deHome = await readFile(path.join(outDir, "index.html"), "utf8");
		const enHome = await readFile(path.join(outDir, "en/index.html"), "utf8");

		// F5: Today & Tomorrow markers must appear specifically inside their day headings (not merely in filter buttons).
		assert.match(
			deHome,
			/<section[^>]*data-day="2026-05-15"[^>]*>[\s\S]*?<span[^>]*class="[^"]*is-today[^"]*"[^>]*>Heute<\/span>/,
			"DE start page must mark 2026-05-15 with Heute tag inside its day section",
		);
		assert.match(
			deHome,
			/<section[^>]*data-day="2026-05-16"[^>]*>[\s\S]*?<span[^>]*class="[^"]*is-tomorrow[^"]*"[^>]*>Morgen<\/span>/,
			"DE start page must mark 2026-05-16 with Morgen tag inside its day section",
		);
		assert.match(deHome, /ohne Uhrzeit/);
		assert.match(deHome, /bis /);
		assert.match(deHome, /Abgesagt/);
		assert.match(deHome, /Von der Quelle nicht mehr genannt/);
		assert.match(deHome, /<s>[^<]*Streuobstwiese/);
		assert.match(deHome, /<s>[^<]*Glasfaserausbau/);
		assert.match(deHome, /data-stale-source/);
		assert.doesNotMatch(deHome, /Vergangene Sitzung Bauausschuss/);
		// Independence & legal links.
		assert.match(deHome, /keine offizielle Seite der Gemeinde/);
		assert.match(deHome, /https:\/\/seedorf\.invalid\/impressum\//);
		assert.match(deHome, /https:\/\/seedorf\.invalid\/datenschutz\//);
		// English start page (F5).
		assert.match(
			enHome,
			/<section[^>]*data-day="2026-05-15"[^>]*>[\s\S]*?<span[^>]*class="[^"]*is-today[^"]*"[^>]*>Today<\/span>/,
			"EN start page must mark 2026-05-15 with Today tag inside its day section",
		);
		assert.match(
			enHome,
			/<section[^>]*data-day="2026-05-16"[^>]*>[\s\S]*?<span[^>]*class="[^"]*is-tomorrow[^"]*"[^>]*>Tomorrow<\/span>/,
			"EN start page must mark 2026-05-16 with Tomorrow tag inside its day section",
		);
		assert.match(enHome, /no time given/);
		assert.match(enHome, /Cancelled/);
		assert.match(enHome, /No longer listed by source/);
		assert.match(enHome, /not an official website of the municipality/);

		// Event detail page: changed event (Hauptausschuss) + series event (Chorprobe).
		const fixture = generateFixture(FIXTURE_NOW);
		const changed = fixture.dates.dates.find((d) => d.change !== null);
		assert.ok(changed);
		const changedHtml = await readFile(path.join(outDir, `termin/${changed.event}/index.html`), "utf8");
		assert.match(changedHtml, /data-event-change/);
		assert.match(changedHtml, /<s>18:00 Uhr<\/s>/);
		assert.match(changedHtml, /<s>Altes Feuerwehrhaus Seedorf<\/s>/);
		assert.match(changedHtml, /zuvor/);
		assert.match(changedHtml, /jetzt/);
		assert.match(changedHtml, /data-last-good-reading/);
		assert.match(changedHtml, new RegExp(`/termin/${changed.event}\\.ics`));
		assert.match(changedHtml, /Fehler melden/);
		assert.match(changedHtml, /"@type":"Event"/);

		const series = fixture.dates.dates.find((d) => d.series === true);
		assert.ok(series);
		const seriesHtml = await readFile(path.join(outDir, `termin/${series.event}/index.html`), "utf8");
		assert.match(seriesHtml, /Terminreihe/);
		const seriesOccCount = (seriesHtml.match(/class="cal-card(?:\s|")/g) ?? []).length;
		assert.equal(seriesOccCount, 4, "series event page lists all 4 upcoming dates");

		const withFurther = fixture.dates.dates.find((d) => d.further_sources.length > 0);
		assert.ok(withFurther);
		const furtherHtml = await readFile(path.join(outDir, `termin/${withFurther.event}/index.html`), "utf8");
		assert.match(furtherHtml, /data-further-sources/);

		// Subscribing page: 3 groups, Apple webcal://, Google, Outlook, honest sentence.
		const subHtml = await readFile(path.join(outDir, "abonnieren/index.html"), "utf8");
		assert.match(subHtml, /data-feed-group="all"/);
		assert.match(subHtml, /data-feed-group="topic"/);
		assert.match(subHtml, /data-feed-group="village"/);
		assert.match(subHtml, /href="webcal:\/\/kalender\.seedorf\.invalid\/abo\/alles\.ics"/);
		assert.match(subHtml, /https:\/\/calendar\.google\.com\/calendar\/r\?cid=/);
		assert.match(subHtml, /https:\/\/outlook\.live\.com\/calendar\/0\/addfromweb\?url=/);
		assert.match(subHtml, /data-honest-refresh-notice/);

		// Sources page (Req 11 & Item 3): file licence stated once with non-coverage sentence,
		// each source shows only its own licence or "keine genannt", plus terms, last reading & ahead count.
		const srcHtml = await readFile(path.join(outDir, "quellen/index.html"), "utf8");
		assert.match(srcHtml, /data-source-id="sport" data-stale="true"/);
		assert.match(srcHtml, /data-stale-badge/);
		assert.match(srcHtml, /CC BY-SA 4\.0/);
		assert.equal((srcHtml.match(/data-file-licence-note/g) ?? []).length, 1, "file licence note appears once");
		assert.match(srcHtml, /data-file-licence-note[^>]*>[\s\S]*?CC BY 4\.0[\s\S]*?eigenen Texte/);
		const gemeindeCard = srcHtml.match(/<article[^>]*data-source-id="gemeinde"[\s\S]*?<\/article>/);
		assert.ok(gemeindeCard);
		assert.match(gemeindeCard[0], /keine genannt/i, "source without licence shows keine genannt");
		assert.doesNotMatch(gemeindeCard[0], /CC BY 4\.0/, "source card must not repeat file licence");
		assert.match(gemeindeCard[0], /Öffentlicher Sitzungskalender/, "source card renders terms");
		assert.match(gemeindeCard[0], /15\. Mai 2026/, "source card renders last_good_reading");
		assert.match(gemeindeCard[0], /Kommende Termine[\s\S]*?<dd[^>]*>\d+<\/dd>/, "source card renders ahead count");

		const enSrcHtml = await readFile(path.join(outDir, "en/sources/index.html"), "utf8");
		assert.equal((enSrcHtml.match(/data-file-licence-note/g) ?? []).length, 1);
		assert.match(enSrcHtml, /data-file-licence-note[^>]*>[\s\S]*?CC BY 4\.0[\s\S]*?sources(?:&#39;|') own texts/);
		assert.match(enSrcHtml, /none stated/i);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("a source that was never read is called not read yet, not outdated", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-never-read-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		const sourcesPath = path.join(apiDir, "sources.json");
		const parsed = JSON.parse(await readFile(sourcesPath, "utf8"));
		Object.assign(
			parsed.sources.find((s) => s.id === "buergerforum"),
			{ last_good_reading: null, stale: true, ahead: 0 },
		);
		await writeFile(sourcesPath, JSON.stringify(parsed), "utf8");

		const res = runTermineBuild(apiDir, outDir, {
			TERMINE_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		const html = await readFile(path.join(outDir, "quellen/index.html"), "utf8");
		const card = html.match(/<article[^>]*data-source-id="buergerforum"[\s\S]*?<\/article>/);
		assert.ok(card);
		assert.match(card[0], /Noch nicht gelesen/);
		assert.doesNotMatch(card[0], /Veraltet|data-stale-badge/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Requirement 15: <script> title renders strictly as text and javascript: URL is never emitted as a link", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-xss-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const datesPath = path.join(apiDir, "dates.json");
		const parsed = JSON.parse(await readFile(datesPath, "utf8"));
		const target = parsed.dates.find((d) => d.starts_on === "2026-05-15");
		assert.ok(target);
		target.title = "<script>window.__xss=1</script>Sicherer Titel";
		target.source.url = "javascript:alert(1)";
		target.further_sources = [{ id: "bad", name: "Schlechte Quelle", url: "javascript:window.__xss=2" }];
		await writeFile(datesPath, JSON.stringify(parsed), "utf8");

		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		const homeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const eventHtml = await readFile(path.join(outDir, `termin/${target.event}/index.html`), "utf8");
		for (const [label, html] of [
			["home", homeHtml],
			["event", eventHtml],
		]) {
			assert.doesNotMatch(html, /<script>window\.__xss=1<\/script>/, `${label}: raw script tag must be escaped`);
			assert.doesNotMatch(html, /href=["']\s*javascript:/i, `${label}: javascript: URL must never be an <a href>`);
			assert.match(html, /&lt;script&gt;window\.__xss=1&lt;\/script&gt;/, `${label}: title rendered as text`);
		}

		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
			const srv = await startTermineServer(outDir, { liveDatesFile: datesPath });
			const browser = await launchCdpBrowser(chromeBin);
			try {
				await browser.goto(`${srv.origin}/`);
				const xss = await browser.eval("window.__xss");
				assert.equal(xss, undefined, "injected <script> in title must never execute");
				const badLinks = await browser.eval(
					`[...document.querySelectorAll('a[href]')].filter(a => /^\\s*javascript:/i.test(a.getAttribute('href') || '')).length`,
				);
				assert.equal(badLinks, 0, "zero javascript: links in DOM");

				await browser.goto(`${srv.origin}/termin/${target.event}/`);
				assert.equal(await browser.eval("window.__xss"), undefined);
				assert.equal(
					await browser.eval(
						`[...document.querySelectorAll('a[href]')].filter(a => /^\\s*javascript:/i.test(a.getAttribute('href') || '')).length`,
					),
					0,
				);
			} finally {
				await browser.close();
				await srv.close();
			}
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
