// Built + browser tests for Requirements 1c (no foreign files in dist/), 4 (joined-event
// redirects & 404 live lookup), 5 (.htaccess server rules), and 7 (robots.txt & sitemap.xml
// omitting expired dates).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { parse as parseToml } from "smol-toml";
import {
	assertNoForeignDistFiles,
	emitTermineDeployFiles,
	extractInlineScriptHashes,
	isForeignFeedPath,
} from "../scripts/live-build.mjs";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startTermineServer } from "./helpers/chrome.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";
import { waitFor } from "./helpers/wait.mjs";

const astroTmp = path.join(pkgRoot, ".astro");
const JOINED_ID = "90000000-0000-4000-8000-000000000001";
const FRESH_ID = "90000000-0000-4000-8000-000000000002";
const FRESH_JOINED_ID = "90000000-0000-4000-8000-000000000003";
const PAST_ID = "eeeeeeee-0000-4000-8000-000000000011";
const PAST_JOINED_ID = "eeeeeeee-0000-4000-8000-000000000012";
const MISSING_ID = "90000000-0000-4000-8000-000000000099";

async function listDistFiles(dir, base = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await listDistFiles(full, base)));
		else if (ent.isFile()) out.push(path.relative(base, full).split(path.sep).join("/"));
	}
	return out.sort();
}

test("Requirements 1c, 4, 5, 7: .htaccess, robots.txt, sitemap.xml (expired dates leave), joined-event redirects, and foreign-path guard", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-live-build-"));
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const inst = parseToml(await readFile(path.join(tmp, "instance.toml"), "utf8"));
		const siteUrl = new URL(String(inst.portals.termine.site));

		const fx = generateFixture(FIXTURE_NOW);
		const upcomingEvent = fx.dates.dates.find((d) => d.starts_on === "2026-05-15");
		const pastEvent = fx.dates.dates.find((d) => (d.ends_on ?? d.starts_on) < "2026-05-15");
		const laterEvent = fx.dates.dates.find((d) => d.starts_on >= "2026-06-01");
		assert.ok(upcomingEvent && pastEvent && laterEvent);

		// Add a joined event redirect pointing at upcomingEvent.
		fx.dates.redirects = [{ from: JOINED_ID, to: upcomingEvent.event }];
		const apiDir = path.join(tmp, "api");
		const outDir = path.join(tmp, "dist");
		writeFixtureBundle(apiDir, fx);

		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		// 1c: dist/ never ships a feeds-owned path, and both assertNoForeignDistFiles and emitTermineDeployFiles fail if one appears.
		const distFiles = await listDistFiles(outDir);
		assert.equal(distFiles.some(isForeignFeedPath), false);
		const badProbe = path.join(tmp, "bad-dist");
		await cp(outDir, badProbe, { recursive: true });
		await mkdir(path.join(badProbe, "abo"), { recursive: true });
		await writeFile(path.join(badProbe, "abo/alles.ics"), "BEGIN:VCALENDAR\r\n", "utf8");
		await assert.rejects(() => assertNoForeignDistFiles(badProbe), /abo\/alles\.ics/);
		await assert.rejects(
			() => emitTermineDeployFiles({ outDir: badProbe, site: siteUrl.origin, apiDir }),
			/abo\/alles\.ics/,
		);

		// .portal-id
		assert.equal(await readFile(path.join(outDir, ".portal-id"), "utf8"), "termine\n");

		// 5: .htaccess rules
		const htaccess = await readFile(path.join(outDir, ".htaccess"), "utf8");
		assert.match(htaccess, /^Options -Indexes$/m);
		assert.match(htaccess, /^ErrorDocument 404 \/404\.html$/m);
		assert.match(htaccess, /RewriteRule \^\\\.\(\?:deploy-manifest\\\.json\|portal-id\)\$ - \[F,L\]/);
		assert.match(htaccess, /RewriteCond %\{SERVER_PORT\} !=443 \[OR\]/);
		assert.ok(htaccess.includes(`RewriteCond %{HTTP_HOST} !^${siteUrl.host.replaceAll(".", "\\.")}$ [NC]`));
		assert.ok(htaccess.includes(`RewriteRule ^(.*)$ https://${siteUrl.host}/$1 [R=301,L]`));
		assert.match(htaccess, /AddType "text\/calendar; charset=utf-8" \.ics/);
		assert.match(
			htaccess,
			/<If "%\{REQUEST_URI\} =~ m#\^\/abo\/\[\^\/\]\+\\\.xml\$#">[\s\S]*?ForceType "application\/rss\+xml; charset=utf-8"/,
		);
		assert.match(htaccess, /Header set Cache-Control "public, max-age=300"/);
		assert.match(
			htaccess,
			/<If "%\{REQUEST_URI\} =~ m#\^\/\(\?:_astro\|_data\)\/#">[\s\S]*?Header set Cache-Control "public, max-age=31536000, immutable"/,
		);
		assert.match(htaccess, /Header always set Strict-Transport-Security "max-age=31536000"/);
		assert.doesNotMatch(htaccess, /includeSubDomains|preload/i);
		assert.match(htaccess, /Header always set X-Content-Type-Options "nosniff"/);
		assert.match(htaccess, /Header always set Referrer-Policy "strict-origin-when-cross-origin"/);
		assert.match(htaccess, /Header always set Permissions-Policy "camera=\(\), geolocation=\(\), microphone=\(\)"/);

		const csp = htaccess.match(/Header always set Content-Security-Policy "([^"]+)"/)?.[1] ?? "";
		const expectedHashes = new Set();
		for (const rel of distFiles.filter((f) => f.endsWith(".html"))) {
			for (const h of extractInlineScriptHashes(await readFile(path.join(outDir, rel), "utf8"))) {
				expectedHashes.add(h);
			}
		}
		assert.ok(expectedHashes.size >= 2, "Expected ThemeScript + Subscribe/island inline script hashes");
		assert.ok(csp.includes(`script-src 'self' ${[...expectedHashes].sort().join(" ")}`), `CSP mismatch: ${csp}`);
		assert.ok(csp.includes("connect-src 'self'"));
		assert.ok(csp.includes("object-src 'none'"));
		assert.ok(csp.includes("frame-ancestors 'none'"));

		// Start pages carry data-written-at and data-counts; ordinary pages do not.
		const deHome = await readFile(path.join(outDir, "index.html"), "utf8");
		const enHome = await readFile(path.join(outDir, "en/index.html"), "utf8");
		const sourcesHtml = await readFile(path.join(outDir, "quellen/index.html"), "utf8");
		assert.ok(deHome.includes(`<meta name="data-written-at" content="${FIXTURE_NOW}">`));
		assert.ok(enHome.includes(`<meta name="data-written-at" content="${FIXTURE_NOW}">`));
		assert.match(deHome, /<meta name="data-counts" content="dates=\d+,feeds=\d+,sources=\d+">/);
		assert.doesNotMatch(sourcesHtml, /data-written-at/);

		// 4: Joined-event redirect pages exist in DE and EN, work without script, and are excluded from sitemap.
		const deRedir = await readFile(path.join(outDir, `termin/${JOINED_ID}/index.html`), "utf8");
		const enRedir = await readFile(path.join(outDir, `en/event/${JOINED_ID}/index.html`), "utf8");
		assert.match(deRedir, new RegExp(`<meta http-equiv="refresh" content="0;url=/termin/${upcomingEvent.event}/">`));
		assert.match(deRedir, /<meta name="robots" content="noindex">/);
		assert.match(deRedir, new RegExp(`href="/termin/${upcomingEvent.event}/"`));
		assert.match(enRedir, new RegExp(`<meta http-equiv="refresh" content="0;url=/en/event/${upcomingEvent.event}/">`));
		assert.match(enRedir, new RegExp(`href="/en/event/${upcomingEvent.event}/"`));

		// 7: robots.txt and sitemap.xml
		const robots = await readFile(path.join(outDir, "robots.txt"), "utf8");
		assert.equal(robots, `User-agent: *\nAllow: /\nSitemap: ${siteUrl.origin}/sitemap.xml\n`);

		const sitemap1 = await readFile(path.join(outDir, "sitemap.xml"), "utf8");
		assert.ok(sitemap1.includes(`<loc>${siteUrl.origin}/</loc>`));
		assert.ok(sitemap1.includes(`<loc>${siteUrl.origin}/en/</loc>`));
		assert.ok(sitemap1.includes(`<loc>${siteUrl.origin}/termin/${upcomingEvent.event}/</loc>`));
		assert.ok(sitemap1.includes(`<loc>${siteUrl.origin}/en/event/${upcomingEvent.event}/</loc>`));
		assert.equal(sitemap1.includes(pastEvent.event), false, "Past date must not appear in sitemap.xml");
		assert.equal(sitemap1.includes(JOINED_ID), false, "Joined redirect page must not appear in sitemap.xml");
		assert.equal(sitemap1.includes("404.html"), false, "404.html must not appear in sitemap.xml");

		// Rebuilding after upcomingEvent has passed removes it from sitemap.xml (Requirement 7).
		const outLater = path.join(tmp, "dist-later");
		const laterRes = runTermineBuild(apiDir, outLater, { TERMINE_NOW: "2026-05-20T10:00:00+02:00" });
		assert.equal(laterRes.status, 0, `${laterRes.stdout}\n${laterRes.stderr}`);
		const sitemap2 = await readFile(path.join(outLater, "sitemap.xml"), "utf8");
		assert.equal(sitemap2.includes(upcomingEvent.event), false, "Expired event must leave sitemap.xml on later build");
		assert.ok(sitemap2.includes(laterEvent.event), "Still-upcoming event must remain in sitemap.xml");
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("Requirement 4: 404 page leads to overview without script and resolves freshly added / joined events from live /api/v1/dates.json safely", async (t) => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-404-live-"));
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const fx = generateFixture(FIXTURE_NOW);
		const apiDir = path.join(tmp, "api");
		const outDir = path.join(tmp, "dist");
		writeFixtureBundle(apiDir, fx);
		const buildRes = runTermineBuild(apiDir, outDir);
		assert.equal(buildRes.status, 0, `${buildRes.stdout}\n${buildRes.stderr}`);

		// Without script: 404.html leads to the overview.
		const html404 = await readFile(path.join(outDir, "404.html"), "utf8");
		assert.match(html404, /href="\/"/);
		assert.match(html404, /Zur Terminübersicht/);

		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("No headless Chromium binary available");
			return;
		}

		// Live /api/v1/dates.json has a brand-new event (not in built dist/) with an XSS title & javascript: further_source,
		// plus a freshly joined redirect pointing to it.
		const livePayload = structuredClone(fx.dates);
		const base = livePayload.dates.find((d) => d.starts_on === "2026-05-15");
		assert.ok(base);
		livePayload.dates.push({
			...base,
			event: FRESH_ID,
			title: "<script>window.__xss404=1</script>Frischer Dorfabend",
			// The page reads the browser's clock, so a date to come lies far ahead.
			starts_on: "2099-05-22",
			starts_at: "2099-05-22T19:00:00+02:00",
			ends_at: null,
			ends_on: null,
			series: false,
			change: null,
			source: { id: "kultur", name: "Kulturverein Seedorf", url: "https://quellen.seedorf.invalid/kultur/neu" },
			further_sources: [{ id: "bad", name: "Ungültiger Link", url: "javascript:alert(1)" }],
		});
		for (const day of ["2026-05-09", "2026-05-10"]) {
			livePayload.dates.push({
				...base,
				event: PAST_ID,
				title: "Vergangener Dorfabend",
				starts_on: day,
				starts_at: `${day}T19:00:00+02:00`,
				ends_at: null,
				ends_on: null,
				series: true,
				change: null,
			});
		}
		livePayload.redirects = [
			{ from: FRESH_JOINED_ID, to: FRESH_ID },
			{ from: PAST_JOINED_ID, to: PAST_ID },
		];

		const srv = await startTermineServer(outDir, { liveDatesPayload: livePayload });
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(1280, 900);

			// 1. Fresh event at /termin/<FRESH_ID>/ answered with HTTP 404 -> resolves & displays date + source, XSS-safe.
			const resp = await fetch(`${srv.origin}/termin/${FRESH_ID}/`);
			assert.equal(resp.status, 404, "Unbuilt event URL must answer with HTTP 404");

			await browser.goto(`${srv.origin}/termin/${FRESH_ID}/`);
			await waitFor(browser, `document.querySelector('[data-live-event-resolved="${FRESH_ID}"]') !== null`);
			const freshState = await browser.eval(`({
				h1: document.querySelector('h1')?.textContent ?? '',
				sourceHref: document.querySelector('[data-live-event-source] a')?.getAttribute('href') ?? '',
				sourceText: document.querySelector('[data-live-event-source]')?.textContent ?? '',
				icsHref: document.querySelector('[data-live-event-dates] a[href$=".ics"]')?.getAttribute('href') ?? '',
				xss: window.__xss404,
				badLinks: [...document.querySelectorAll('a[href]')].filter(a => /^\\s*javascript:/i.test(a.getAttribute('href') || '')).length,
			})`);
			assert.equal(freshState.h1, "<script>window.__xss404=1</script>Frischer Dorfabend");
			assert.equal(freshState.sourceHref, "https://quellen.seedorf.invalid/kultur/neu");
			assert.match(freshState.sourceText, /Kulturverein Seedorf/);
			assert.equal(freshState.icsHref, `/termin/${FRESH_ID}.ics`);
			assert.equal(freshState.xss, undefined);
			assert.equal(freshState.badLinks, 0);

			// 2. Freshly joined event in English (/en/event/<FRESH_JOINED_ID>/) -> follows live redirect & shows EN UI.
			await browser.goto(`${srv.origin}/en/event/${FRESH_JOINED_ID}/`);
			await waitFor(browser, `document.querySelector('[data-live-event-redirected="${FRESH_ID}"]') !== null`);
			const enText = await browser.eval(`document.querySelector('[data-not-found-root]')?.textContent ?? ''`);
			assert.match(enText, /Frischer Dorfabend/);
			assert.match(enText, /merged into an existing entry/i);
			assert.match(enText, /added after the last page build/);
			assert.match(enText, /Open permanent event page/);

			// 2b. An event that is over says so, and a joined one offers no page that does not exist.
			for (const [address, over, notNew] of [
				[`/termin/${PAST_ID}/`, /Dieser Termin ist vorbei/, /nach dem letzten Seitenbau|Kommende Termine/],
				[`/termin/${PAST_JOINED_ID}/`, /Dieser Termin ist vorbei/, /nach dem letzten Seitenbau|Kommende Termine/],
				[`/en/event/${PAST_ID}/`, /This event is over/, /after the last page build|Upcoming dates/],
				[`/en/event/${PAST_JOINED_ID}/`, /This event is over/, /after the last page build|Upcoming dates/],
			]) {
				await browser.goto(`${srv.origin}${address}`);
				await waitFor(browser, `document.querySelector('[data-live-event-resolved="${PAST_ID}"]') !== null`);
				const past = await browser.eval(`({
					text: document.querySelector('[data-not-found-root]')?.textContent ?? '',
					pageLinks: document.querySelectorAll('[data-not-found-root] a[href*="${PAST_ID}/"]').length,
				})`);
				assert.match(past.text, /Vergangener Dorfabend/, address);
				assert.match(past.text, over, address);
				assert.doesNotMatch(past.text, notNew, address);
				assert.equal(past.pageLinks, 0, `${address}: no link to a page that is not built`);
			}

			// 3. Unknown event UUID -> renders clean 404 leading back to overview.
			await browser.goto(`${srv.origin}/termin/${MISSING_ID}/`);
			await waitFor(browser, `document.querySelector('[data-live-event-missing="true"]') !== null`);
			assert.match(
				await browser.eval(`document.querySelector('[data-not-found-root]')?.textContent ?? ''`),
				/Zur Terminübersicht/,
			);
		} finally {
			await browser.close();
			await srv.close();
		}
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
