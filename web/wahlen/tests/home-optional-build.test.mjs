// Build-level tests for the Start page (Req 1) and instances missing one or
// more optional answers (Req 5: council, coming elections, direct votes,
// places, and all four together). Verifies real values against the fixture and
// checks that every internal link on every built HTML page resolves.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

const ARS = "039990001001";
const fixtureInstanceFile = path.join(fixtureApiDir, "../instance.toml");

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/&amp;/g, "&")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/&#x2060;/g, "")
		.replace(/&nbsp;/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

async function listHtmlFiles(dir, rel = "") {
	const entries = await readdir(path.join(dir, rel), { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const next = rel ? `${rel}/${entry.name}` : entry.name;
		if (entry.isDirectory()) {
			out.push(...(await listHtmlFiles(dir, next)));
		} else if (entry.name.endsWith(".html")) {
			out.push(next);
		}
	}
	return out;
}

async function assertAllInternalLinksResolve(distDir, label) {
	const htmlFiles = await listHtmlFiles(distDir);
	assert.ok(htmlFiles.length > 0, `${label}: expected HTML files in dist`);

	const broken = [];
	for (const relHtml of htmlFiles) {
		const html = await readFile(path.join(distDir, relHtml), "utf8");
		for (const match of html.matchAll(/\bhref="(\/[^"#?]*)"/g)) {
			const href = match[1];
			if (href === "/favicon.svg" || href.startsWith("/_astro/")) continue;
			const target = href.endsWith("/") ? path.join(distDir, href, "index.html") : path.join(distDir, href);
			try {
				await readFile(target);
			} catch {
				broken.push(`${relHtml} -> ${href}`);
			}
		}
	}
	assert.deepEqual(broken, [], `${label}: broken internal links found:\n${broken.join("\n")}`);
}

test("Start page renders next election (with fixed-day ICS link) and council card matching fixture answers", async () => {
	const distDir = ensureFixtureDist();
	const coming = JSON.parse(await readFile(path.join(fixtureApiDir, `v1/elections/${ARS}/coming.json`), "utf8"));
	const council = JSON.parse(await readFile(path.join(fixtureApiDir, `v1/elections/${ARS}/council.json`), "utf8"));

	for (const { locale, file, datesHref, icsHref, councilHref, seatsText, certaintyText } of [
		{
			locale: "de",
			file: "index.html",
			datesHref: "/termine/",
			icsHref: "/termine/wahlen.ics",
			councilHref: "/gemeindevertretung/",
			seatsText: `${council.seats.total} Sitze`,
			certaintyText: "Amtlich festgelegter Tag",
		},
		{
			locale: "en",
			file: "en/index.html",
			datesHref: "/en/dates/",
			icsHref: "/en/dates/elections.ics",
			councilHref: "/en/municipal-council/",
			seatsText: `${council.seats.total} seats`,
			certaintyText: "Officially fixed day",
		},
	]) {
		const html = await readFile(path.join(distDir, file), "utf8");
		const nextStrip = html.match(/<aside[^>]*data-home-next-election[\s\S]*?<\/aside>/)?.[0] ?? "";
		assert.ok(nextStrip.length > 0, `${locale}: Start missing next election strip`);
		const firstComing = coming.coming[0];
		assert.ok(stripTags(nextStrip).includes(firstComing.title[locale]), `${locale}: missing next title`);
		assert.ok(stripTags(nextStrip).includes(firstComing.when[locale]), `${locale}: missing next when`);
		assert.match(
			nextStrip,
			new RegExp(`<time[^>]*datetime="${firstComing.from}"`),
			`${locale}: fixed date must use <time>`,
		);
		assert.match(nextStrip, /data-certainty="fixed"/, `${locale}: strip carries certainty attribute`);
		assert.ok(nextStrip.includes(`href="${datesHref}"`), `${locale}: missing dates link`);
		// Full certainty label and ICS calendar download live on the Dates page.
		const datesFile = locale === "de" ? "termine/index.html" : "en/dates/index.html";
		const datesHtml = await readFile(path.join(distDir, datesFile), "utf8");
		assert.ok(stripTags(datesHtml).includes(certaintyText), `${locale}: Dates page missing certainty label`);
		assert.ok(datesHtml.includes(`href="${icsHref}"`), `${locale}: Dates page missing ICS link`);

		const councilCard = html.match(/<section[^>]*data-home-council[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(councilCard.length > 0, `${locale}: Start missing council card`);
		assert.ok(councilCard.includes("data-home-council-hemicycle"), `${locale}: missing small half circle`);
		assert.ok(stripTags(councilCard).includes(seatsText), `${locale}: missing total seats text "${seatsText}"`);
		for (const grp of council.seats.groups) {
			assert.ok(
				stripTags(councilCard).includes(`${grp.name} ${grp.seats}`),
				`${locale}: missing council group "${grp.name} ${grp.seats}"`,
			);
		}
		assert.ok(councilCard.includes(`href="${councilHref}"`), `${locale}: missing council link`);

		assert.match(html, /class="home-main-grid home-main-two"[^>]*data-home-main-grid/, `${locale}: main 2-col class`);
		assert.match(
			html,
			/class="home-pair home-pair-two"[^>]*data-home-bottom-pair/,
			`${locale}: bottom pair 2-col class`,
		);
	}

	await assertAllInternalLinksResolve(distDir, "full fixture");
});

test("Start page omits calendar ICS link when the next election has no fixed day", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-nonfixed-"));
	const astroTmpParent = path.join(pkgRoot, ".astro");
	await mkdir(astroTmpParent, { recursive: true });
	const outDir = await mkdtemp(path.join(astroTmpParent, "test-nonfixed-"));
	try {
		const apiCopy = path.join(tmpRoot, "api");
		await cp(fixtureApiDir, apiCopy, { recursive: true });

		const comingPath = path.join(apiCopy, `v1/elections/${ARS}/coming.json`);
		const coming = JSON.parse(await readFile(comingPath, "utf8"));
		// Put the statutory-window entry first so the next election is not fixed.
		coming.coming = coming.coming.filter((entry) => entry.certainty !== "fixed");
		await writeFile(comingPath, JSON.stringify(coming, null, 2));

		const res = runWahlenBuild(apiCopy, outDir, { WAHLEN_INSTANCE_FILE: fixtureInstanceFile });
		assert.equal(res.status, 0, `build failed:\n${res.stderr}\n${res.stdout}`);

		for (const { locale, file, datesHref, certaintyText } of [
			{
				locale: "de",
				file: "index.html",
				datesHref: "/termine/",
				certaintyText: "Aus dem Amtszeitende berechnet (nicht amtlich)",
			},
			{
				locale: "en",
				file: "en/index.html",
				datesHref: "/en/dates/",
				certaintyText: "Calculated from end of term (not official)",
			},
		]) {
			const html = await readFile(path.join(outDir, file), "utf8");
			const nextStrip = html.match(/<aside[^>]*data-home-next-election[\s\S]*?<\/aside>/)?.[0] ?? "";
			assert.ok(nextStrip.length > 0, `${locale}: expected next election strip`);
			assert.ok(stripTags(nextStrip).includes(coming.coming[0].title[locale]), `${locale}: missing title`);
			assert.ok(stripTags(nextStrip).includes(coming.coming[0].when[locale]), `${locale}: missing when`);
			assert.match(nextStrip, /data-certainty="calculated"/, `${locale}: non-fixed strip carries calculated certainty`);
			assert.doesNotMatch(nextStrip, /<time\b/, `${locale}: non-fixed date must not use <time>`);
			assert.doesNotMatch(nextStrip, /data-home-next-ics|\.ics/, `${locale}: non-fixed next election must omit ICS`);
			assert.ok(nextStrip.includes(`href="${datesHref}"`), `${locale}: must still link to dates page`);
			const datesFile = locale === "de" ? "termine/index.html" : "en/dates/index.html";
			const datesHtml = await readFile(path.join(outDir, datesFile), "utf8");
			assert.ok(stripTags(datesHtml).includes(certaintyText), `${locale}: Dates page missing certainty label`);
		}

		await assertAllInternalLinksResolve(outDir, "non-fixed next election");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});

test("Req 5: instance builds cleanly without each optional file and without all four, closing the grid with zero broken links", async () => {
	const scenarios = [
		{
			name: "without council",
			remove: [`v1/elections/${ARS}/council.json`],
			absentPages: ["gemeindevertretung/index.html", "en/municipal-council/index.html"],
			absentStartMarkers: ["data-home-council"],
			expectTopTwoCol: true,
			expectBottomTwoCol: false,
			expectTopPair: true,
		},
		{
			name: "without coming",
			remove: [`v1/elections/${ARS}/coming.json`],
			absentPages: ["termine/index.html", "en/dates/index.html", "termine/wahlen.ics", "en/dates/elections.ics"],
			absentStartMarkers: ["data-home-next-election"],
			expectTopTwoCol: false,
			expectBottomTwoCol: true,
			expectTopPair: true,
		},
		{
			name: "without direct-votes",
			remove: [`v1/elections/${ARS}/direct-votes.json`],
			absentPages: ["abstimmungen/index.html", "en/direct-votes/index.html"],
			absentStartMarkers: [],
			expectTopTwoCol: true,
			expectBottomTwoCol: true,
			expectTopPair: true,
		},
		{
			name: "without places",
			remove: [`v1/elections/${ARS}/places.json`, `v1/elections/${ARS}/places`],
			absentPages: ["orte/index.html", "en/places/index.html", "ort/oberdorf/index.html"],
			absentStartMarkers: ["data-home-places"],
			expectTopTwoCol: false,
			expectBottomTwoCol: true,
			expectTopPair: true,
		},
		{
			name: "without all four",
			remove: [
				`v1/elections/${ARS}/council.json`,
				`v1/elections/${ARS}/coming.json`,
				`v1/elections/${ARS}/direct-votes.json`,
				`v1/elections/${ARS}/places.json`,
				`v1/elections/${ARS}/places`,
			],
			absentPages: [
				"gemeindevertretung/index.html",
				"en/municipal-council/index.html",
				"termine/index.html",
				"en/dates/index.html",
				"termine/wahlen.ics",
				"abstimmungen/index.html",
				"en/direct-votes/index.html",
				"orte/index.html",
				"en/places/index.html",
			],
			absentStartMarkers: ["data-home-next-election", "data-home-places", "data-home-council"],
			expectTopTwoCol: false,
			expectBottomTwoCol: false,
			expectTopPair: false,
		},
	];

	for (const sc of scenarios) {
		const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-opt-"));
		const astroTmpParent = path.join(pkgRoot, ".astro");
		await mkdir(astroTmpParent, { recursive: true });
		const outDir = await mkdtemp(path.join(astroTmpParent, "test-opt-"));
		try {
			const apiCopy = path.join(tmpRoot, "api");
			await cp(fixtureApiDir, apiCopy, { recursive: true });
			for (const rel of sc.remove) {
				await rm(path.join(apiCopy, rel), { recursive: true, force: true });
			}

			const res = runWahlenBuild(apiCopy, outDir, { WAHLEN_INSTANCE_FILE: fixtureInstanceFile });
			assert.equal(res.status, 0, `${sc.name}: build failed:\n${res.stderr}\n${res.stdout}`);

			for (const absent of sc.absentPages) {
				let exists = true;
				try {
					await readFile(path.join(outDir, absent));
				} catch {
					exists = false;
				}
				assert.equal(exists, false, `${sc.name}: expected "${absent}" not to be emitted`);
			}

			for (const file of ["index.html", "en/index.html"]) {
				const html = await readFile(path.join(outDir, file), "utf8");
				for (const marker of sc.absentStartMarkers) {
					assert.ok(!html.includes(marker), `${sc.name} (${file}): unexpected marker "${marker}"`);
				}
				assert.match(
					html,
					/class="home-main-grid home-main-two"[^>]*data-home-main-grid/,
					`${sc.name} (${file}): main grid keeps 2-col layout while other elections exist`,
				);

				if (sc.expectBottomTwoCol) {
					assert.match(
						html,
						/class="home-pair home-pair-two"[^>]*data-home-bottom-pair/,
						`${sc.name} (${file}): bottom 2col`,
					);
				} else {
					assert.doesNotMatch(
						html,
						/class="home-pair home-pair-two"[^>]*data-home-bottom-pair/,
						`${sc.name} (${file}): bottom pair must close up to 1 column`,
					);
				}
			}

			await assertAllInternalLinksResolve(outDir, sc.name);
		} finally {
			await rm(tmpRoot, { recursive: true, force: true });
			await rm(outDir, { recursive: true, force: true });
		}
	}
});
