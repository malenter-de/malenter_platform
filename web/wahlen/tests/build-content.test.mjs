// Built-site content guards for Requirements 2 and 6-9 (M4):
// Verifies every view renders the fixture's actual figures (bars with name,
// share and votes, turnout & invalid votes, comparisons, places, seats,
// earlier rows with three entries, every gap note, and official_url links),
// and that missing frozen answer files fail astro build naming the file.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { formatCount, formatPercent, formatPoints, formatSignedCount } from "../src/lib/format.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

const FIXTURE_ARS = "039990001001";

async function readFixtureJson(relPath) {
	return JSON.parse(await readFile(path.join(fixtureApiDir, relPath), "utf8"));
}

function escapeRe(text) {
	return text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function extractBarRows(html) {
	return [...html.matchAll(/<li\b[^>]*data-bar-row[^>]*>([\s\S]*?)<\/li>/g)].map((m) => m[1]);
}

function assertContestBarsMatchFixture(html, contest, locale, label) {
	const barRows = extractBarRows(html);
	assert.equal(
		barRows.length,
		contest.options.length,
		`${label}: expected ${contest.options.length} bar rows, got ${barRows.length}`,
	);
	for (const [idx, opt] of contest.options.entries()) {
		const rowHtml = barRows[idx];
		const shortName = opt.printed_short ?? opt.printed_name;
		const shareText = formatPercent(opt.share_percent, locale);
		const votesText = formatCount(opt.votes, locale);
		assert.ok(rowHtml.includes(shortName), `${label} bar ${idx}: missing name "${shortName}"`);
		assert.ok(rowHtml.includes(shareText), `${label} bar ${idx}: missing share "${shareText}"`);
		assert.ok(rowHtml.includes(votesText), `${label} bar ${idx}: missing votes "${votesText}"`);
	}
}

test("M4 Req 6: Start page renders latest bars, turnout, earlier rows with 3 entries, and official_url", async () => {
	const distDir = ensureFixtureDist();
	const catalogue = await readFixtureJson(`v1/elections/${FIXTURE_ARS}.json`);
	const details = new Map();
	for (const ref of catalogue.elections) {
		details.set(ref.slug, await readFixtureJson(`v1/elections/${FIXTURE_ARS}/elections/${ref.slug}.json`));
	}

	const latest = details.get(catalogue.elections[0].slug);
	const leading = latest.result.find((c) => c.leads) ?? latest.result[0];

	for (const [locale, rel] of [
		["de", "index.html"],
		["en", "en/index.html"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		assertContestBarsMatchFixture(html, leading, locale, rel);

		// Turnout line carries exact turnout percent, voters, and entitled voters.
		const turnoutLine = html.match(/data-home-turnout[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		assert.ok(
			turnoutLine.includes(formatPercent(leading.turnout.turnout_percent, locale)),
			`${rel}: start turnout missing percent`,
		);
		assert.ok(
			turnoutLine.includes(formatCount(leading.turnout.voters, locale)),
			`${rel}: start turnout missing voters`,
		);
		assert.ok(
			turnoutLine.includes(formatCount(leading.turnout.entitled, locale)),
			`${rel}: start turnout missing entitled`,
		);

		// Earlier elections: at most three rows with strongest three and basis, followed by the all-elections link.
		const earlierMatches = [...html.matchAll(/data-earlier-row="([^"]+)"/g)].map((m) => m[1]);
		assert.deepEqual(
			earlierMatches,
			catalogue.elections.slice(1, 4).map((e) => e.slug),
			`${rel}: Start page must show at most three earlier elections`,
		);
		for (const omitted of catalogue.elections.slice(4)) {
			assert.doesNotMatch(
				html,
				new RegExp(`data-earlier-row="${escapeRe(omitted.slug)}"`),
				`${rel}: Start page must omit 4th+ earlier election ${omitted.slug}`,
			);
		}
		const lastRowPos = html.lastIndexOf("data-earlier-row=");
		const allLinkPos = html.indexOf("data-all-elections-link");
		assert.ok(allLinkPos > lastRowPos, `${rel}: all-elections link must follow the earlier election rows`);

		for (const ref of catalogue.elections.slice(1, 4)) {
			const detail = details.get(ref.slug);
			const contest = detail.result.find((c) => c.leads) ?? detail.result[0];
			const rowHtml = html.match(new RegExp(`data-earlier-row="${escapeRe(ref.slug)}"[\\s\\S]*?<\\/li>`))?.[0] ?? "";
			assert.ok(rowHtml.length > 0, `${rel}: missing earlier row for ${ref.slug}`);
			const chips = [...rowHtml.matchAll(/class="top-chip"[\s\S]*?<\/span>\s*<\/span>/g)];
			assert.equal(chips.length, 3, `${rel} ${ref.slug}: expected 3 top chips, got ${chips.length}`);
			for (const opt of contest.options.slice(0, 3)) {
				const shortName = opt.printed_short ?? opt.printed_name;
				assert.ok(rowHtml.includes(shortName), `${rel} ${ref.slug}: missing chip name "${shortName}"`);
				assert.ok(
					rowHtml.includes(formatPercent(opt.share_percent, locale)),
					`${rel} ${ref.slug}: missing chip share for ${shortName}`,
				);
				assert.ok(
					rowHtml.includes(formatCount(opt.votes, locale)),
					`${rel} ${ref.slug}: missing chip votes for ${shortName}`,
				);
			}
			assert.match(rowHtml, /data-summary-basis/, `${rel} ${ref.slug}: missing counting basis beside chips`);
		}

		// Official source link(s) present on start page.
		for (const src of latest.sources) {
			assert.ok(html.includes(`href="${src.official_url}"`), `${rel}: missing official_url ${src.official_url}`);
		}
	}
});

test("M4 Req 7: All elections page renders strongest three per row and every gap note by name", async () => {
	const distDir = ensureFixtureDist();
	const catalogue = await readFixtureJson(`v1/elections/${FIXTURE_ARS}.json`);
	const details = new Map();
	for (const ref of catalogue.elections) {
		details.set(ref.slug, await readFixtureJson(`v1/elections/${FIXTURE_ARS}/elections/${ref.slug}.json`));
	}

	for (const [locale, rel] of [
		["de", "wahlen/index.html"],
		["en", "en/elections/index.html"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		for (const ref of catalogue.elections) {
			const detail = details.get(ref.slug);
			const contest = detail.result.find((c) => c.leads) ?? detail.result[0];
			const rowHtml = html.match(new RegExp(`data-election-row="${escapeRe(ref.slug)}"[\\s\\S]*?<\\/li>`))?.[0] ?? "";
			assert.ok(rowHtml.length > 0, `${rel}: missing election row for ${ref.slug}`);
			for (const opt of contest.options.slice(0, 3)) {
				const shortName = opt.printed_short ?? opt.printed_name;
				assert.ok(rowHtml.includes(shortName), `${rel} ${ref.slug}: missing strongest-three "${shortName}"`);
				assert.ok(
					rowHtml.includes(formatPercent(opt.share_percent, locale)),
					`${rel} ${ref.slug}: missing strongest-three share for ${shortName}`,
				);
				assert.ok(
					rowHtml.includes(formatCount(opt.votes, locale)),
					`${rel} ${ref.slug}: missing strongest-three votes for ${shortName}`,
				);
			}
			assert.match(rowHtml, /data-summary-basis/, `${rel} ${ref.slug}: missing counting basis`);
		}

		// Every gap from catalogue.gaps must appear with its note text.
		const gapsBlock = html.match(/data-gaps-section[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(gapsBlock.length > 0, `${rel}: missing gaps section`);
		const gapsVisible = visibleText(gapsBlock);
		for (const gap of catalogue.gaps) {
			assert.ok(gapsVisible.includes(gap.note[locale]), `${rel}: missing gap note "${gap.note[locale]}"`);
		}
	}
});

test("M4 Req 8-9: One election pages render bars, turnout + invalid votes, changes, places, seats, and official_url", async () => {
	const distDir = ensureFixtureDist();
	const btw = await readFixtureJson(`v1/elections/${FIXTURE_ARS}/elections/bundestagswahl-2025.json`);
	const gem = await readFixtureJson(`v1/elections/${FIXTURE_ARS}/elections/gemeindewahl-2023.json`);
	const eu = await readFixtureJson(`v1/elections/${FIXTURE_ARS}/elections/europawahl-2024.json`);

	// 1. bundestagswahl-2025: bars, turnout + invalid votes, comparisons, places + postal, official_url.
	const btwHtml = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	const btwSecond = btw.result[0];
	assertContestBarsMatchFixture(btwHtml, btwSecond, "de", "wahl/bundestagswahl-2025/index.html");

	const turnoutBlock = btwHtml.match(/data-turnout-strip[\s\S]*?<\/section>/)?.[0] ?? "";
	assert.ok(turnoutBlock.includes(formatPercent(btwSecond.turnout.turnout_percent, "de")), "missing turnout %");
	assert.ok(turnoutBlock.includes(formatCount(btwSecond.turnout.voters, "de")), "missing turnout voters");
	assert.ok(turnoutBlock.includes(formatCount(btwSecond.turnout.entitled, "de")), "missing turnout entitled");
	assert.ok(turnoutBlock.includes(formatPercent(btwSecond.turnout.with_card_percent, "de")), "missing polling-card %");
	assert.ok(turnoutBlock.includes(formatCount(btwSecond.turnout.valid, "de")), "missing valid votes");
	assert.ok(turnoutBlock.includes(formatCount(btwSecond.turnout.invalid, "de")), "missing invalid votes");

	const cduOpt = btwSecond.options[0];
	const cduPoints = formatPoints(cduOpt.comparison.points, "de");
	assert.ok(visibleText(btwHtml).includes(cduPoints.replaceAll("\u00A0", " ")), "missing CDU percentage-point change");
	assert.match(
		btwHtml,
		new RegExp(
			`<span class="wa-term-keep"[^>]*>${escapeRe(cduPoints.replace("Pp.", ""))}<span class="wa-term" data-term="prozentpunkte">`,
		),
		"CDU percentage-point change must keep number + NBSP + Pp. unbroken in .wa-term-keep",
	);
	assert.ok(btwHtml.includes(formatSignedCount(cduOpt.comparison.votes, "de")), "missing CDU vote change");
	assert.match(btwHtml, /Trat bei der Bundestagswahl 2021 nicht an\./, "missing BSW uncomparable reason");

	const placesBlock = btwHtml.match(/data-places-section[\s\S]*?<\/section>/)?.[0] ?? "";
	assert.ok(placesBlock.includes("Erlenhagen, Urne"), "missing yardstick label");
	assert.ok(placesBlock.includes("Oberdorf") && placesBlock.includes("32,0\u00A0%"), "missing Oberdorf figure");
	assert.ok(placesBlock.includes("Briefwahlbezirk I") && placesBlock.includes("Briefwahlbezirk II"), "missing postal");

	for (const src of btw.sources) {
		assert.ok(btwHtml.includes(`href="${src.official_url}"`), `btw25 missing official_url ${src.official_url}`);
	}

	// 2. gemeindewahl-2023: seats table figures, seats CSV, and official_url.
	const gemHtml = await readFile(path.join(distDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
	assertContestBarsMatchFixture(gemHtml, gem.result[0], "de", "wahl/gemeindewahl-2023/index.html");
	const seatsStart = gemHtml.indexOf("data-seats-section");
	const methodStart = gemHtml.indexOf("data-method-note");
	assert.ok(seatsStart >= 0 && methodStart > seatsStart, "missing seats section before method note");
	const seatsBlock = gemHtml.slice(seatsStart, methodStart);
	assert.ok(seatsBlock.includes(String(gem.seats.total)), "missing total seats");
	assert.ok(seatsBlock.includes(String(gem.seats.majority)), "missing seat majority");
	for (const grp of gem.seats.groups) {
		assert.ok(seatsBlock.includes(grp.name), `missing seat group ${grp.name}`);
		assert.match(
			seatsBlock,
			new RegExp(`${escapeRe(grp.name)}[\\s\\S]*?<td[^>]*>${grp.seats}<\\/td>`),
			`missing seat count ${grp.seats} for ${grp.name}`,
		);
	}
	assert.match(seatsBlock, /download="wahl-gemeindewahl-2023-seats\.csv"/, "missing seats CSV link");
	for (const src of gem.sources) {
		assert.ok(gemHtml.includes(`href="${src.official_url}"`), `gem23 missing official_url ${src.official_url}`);
	}

	// 3. europawahl-2024: bars, invalid votes, official_url.
	const euHtml = await readFile(path.join(distDir, "wahl/europawahl-2024/index.html"), "utf8");
	assertContestBarsMatchFixture(euHtml, eu.result[0], "de", "wahl/europawahl-2024/index.html");
	for (const src of eu.sources) {
		assert.ok(euHtml.includes(`href="${src.official_url}"`), `eu24 missing official_url ${src.official_url}`);
	}
});

test("M4 Req 2: missing frozen answer file fails astro build naming the missing file", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const missingCases = [
		["index", "v1/elections.json", /elections\.json/],
		["catalogue", `v1/elections/${FIXTURE_ARS}.json`, new RegExp(`${FIXTURE_ARS}\\.json`)],
		["detail", `v1/elections/${FIXTURE_ARS}/elections/europawahl-2024.json`, /europawahl-2024\.json/],
	];

	for (const [label, relFile, pattern] of missingCases) {
		const tmpBase = await mkdtemp(path.join(astroCache, `test-missing-${label}-`));
		const apiDir = path.join(tmpBase, "api");
		const outDir = path.join(tmpBase, "dist");
		try {
			await cp(fixtureApiDir, apiDir, { recursive: true });
			await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
			await rm(path.join(apiDir, relFile));

			const res = runWahlenBuild(apiDir, outDir);
			assert.notEqual(res.status, 0, `Build must fail when ${relFile} is missing`);
			assert.match(`${res.stdout}\n${res.stderr}`, pattern, `Build failure must name missing file ${relFile}`);
		} finally {
			await rm(tmpBase, { recursive: true, force: true });
		}
	}
});
