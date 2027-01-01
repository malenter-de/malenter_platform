// Built-site verification for Requirement 4 (Direct votes /abstimmungen/ &
// /en/direct-votes/, footer entry, neutral patterns, area headings, unknown gap
// wording, petitions, rules, no invented federal/EU sentence, no referendum
// history or filter pages).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { formatIsoDate } from "../src/lib/format.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await collectFiles(full, baseDir)));
		else if (ent.isFile()) out.push(path.relative(baseDir, full).split(path.sep).join("/"));
	}
	return out.sort();
}

test("Req 4: /abstimmungen/ and /en/direct-votes/ render votes, 3 options, non-municipal headings, unknown gap, petitions, and rules", async () => {
	const distDir = ensureFixtureDist();
	const files = await collectFiles(distDir);
	const fixtureDv = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/direct-votes.json"), "utf8"),
	);

	assert.ok(files.includes("abstimmungen/index.html"), "Missing DE direct votes page");
	assert.ok(files.includes("en/direct-votes/index.html"), "Missing EN direct votes page");

	// Referendum kinds must never get /verlauf/ or /wahlen/<kind>/ pages, even when gaps name them.
	for (const forbidden of [
		"verlauf/volksentscheid/index.html",
		"verlauf/buergerentscheid/index.html",
		"en/history/state-referendum/index.html",
		"en/history/municipal-referendum/index.html",
		"wahlen/volksentscheid/index.html",
		"wahlen/buergerentscheid/index.html",
		"en/elections/state-referendum/index.html",
		"en/elections/municipal-referendum/index.html",
	]) {
		assert.equal(files.includes(forbidden), false, `Forbidden referendum page was built: ${forbidden}`);
	}

	for (const [locale, rel, expectedFooterHref] of [
		["de", "abstimmungen/index.html", "/abstimmungen/"],
		["en", "en/direct-votes/index.html", "/en/direct-votes/"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const header = html.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
		const footer = html.match(/<footer\b[\s\S]*?<\/footer>/i)?.[0] ?? "";
		const main = html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? "";

		// Entry is in the footer, NOT in the header.
		assert.equal(
			header.includes(`href="${expectedFooterHref}"`),
			false,
			`${locale}: direct votes must not be in header`,
		);
		assert.equal(footer.includes(`href="${expectedFooterHref}"`), true, `${locale}: direct votes must be in footer`);

		// No party colour class on any bar or direct-vote option.
		assert.doesNotMatch(
			main,
			/class="[^"]*\bparty-(?:cdu|spd|gruene|fdp|afd|die-linke|bsw|ssw)\b/,
			`${locale}: direct votes must not use party colours`,
		);

		// All three votes present with dates, plain outcomes, and figures.
		const votesSection = main.match(/data-dv-votes-list[\s\S]*?<section[^>]*data-dv-petitions/)?.[0] ?? main;
		const voteParts = votesSection.split(/(?=<li\b[^>]*data-dv-vote=")/).filter((s) => s.includes("data-dv-vote="));
		const voteCards = voteParts.map((part) => {
			const m = part.match(/data-dv-vote="(\d+)"[^>]*data-dv-outcome="([^"]+)"/);
			return [part, m?.[1] ?? "", m?.[2] ?? "", part];
		});
		assert.equal(
			voteCards.length,
			fixtureDv.votes.length,
			`${locale}: expected ${fixtureDv.votes.length} direct vote cards`,
		);

		// M2: per vote card compare formatted day and title; per result box compare area name in its heading.
		for (const [idx, expectedVote] of fixtureDv.votes.entries()) {
			const cardHtml = voteCards[idx][3];
			const expectedDay = formatIsoDate(expectedVote.date, locale);
			const timeMatch = cardHtml.match(new RegExp(`<time[^>]*datetime="${expectedVote.date}"[^>]*>([^<]+)</time>`));
			assert.ok(timeMatch, `${locale}: vote[${idx}] missing <time datetime="${expectedVote.date}">`);
			assert.equal(
				visibleText(timeMatch[1]),
				expectedDay,
				`${locale}: vote[${idx}] day must match formatted fixture date`,
			);
			assert.ok(visibleText(cardHtml).includes(expectedVote.title[locale]), `${locale}: vote[${idx}] missing title`);

			const resultBoxes = cardHtml
				.split(/(?=<section\b[^>]*data-dv-area-level=")/)
				.filter((s) => s.includes("data-dv-area-level="));
			assert.equal(
				resultBoxes.length,
				expectedVote.results.length,
				`${locale}: vote[${idx}] result box count mismatch`,
			);
			for (const [rIdx, expectedRes] of expectedVote.results.entries()) {
				const headingMatch = resultBoxes[rIdx].match(
					/<h4\b[^>]*class="[^"]*dv-area-heading[^"]*"[^>]*>([\s\S]*?)<\/h4>/,
				);
				assert.ok(headingMatch, `${locale}: vote[${idx}] result[${rIdx}] missing area heading`);
				assert.ok(
					visibleText(headingMatch[1]).includes(expectedRes.area_name[locale]),
					`${locale}: vote[${idx}] result[${rIdx}] heading must include area name "${expectedRes.area_name[locale]}"`,
				);
			}
		}

		// Card 0: accepted municipal referendum with both share and votes.
		assert.equal(voteCards[0][2], "accepted");
		const card0 = visibleText(voteCards[0][3]);
		assert.ok(card0.includes(locale === "de" ? "Angenommen" : "Accepted"));
		assert.ok(card0.includes(locale === "de" ? "60,0 %" : "60.0%"));
		assert.ok(card0.includes(locale === "de" ? "1.320 Stimmen" : "1,320 votes"));

		// Card 1: unknown outcome carries exact gap note (and nothing extra invented or repeated, L2) and zero bars.
		assert.equal(voteCards[1][2], "unknown");
		assert.match(voteCards[1][3], /data-dv-unknown-note/);
		assert.doesNotMatch(voteCards[1][3], /data-direct-vote-bars/, `${locale}: unknown vote must not draw bars`);
		const unknownBoxMatch = voteCards[1][3].match(/<div\b[^>]*data-dv-unknown-note[^>]*>([\s\S]*?)<\/div>/);
		assert.ok(unknownBoxMatch, `${locale}: missing unknown note box`);
		assert.equal(
			visibleText(unknownBoxMatch[1]),
			locale === "de"
				? "Bürgerentscheid 2019 (Verkehrsberuhigung): Nur aus lokalen Berichten bekannt; ein amtliches Ergebnis ist nicht veröffentlicht."
				: "2019 municipal referendum (traffic calming): known from local reports only; no official result is published.",
			`${locale}: unknown box with a gap note must hold that note only without extra claims or repeated dates`,
		);

		// Card 2: 3-option state referendum with state and county results explicitly headed as non-municipal.
		assert.equal(voteCards[2][2], "quorum_missed");
		assert.match(voteCards[2][3], /data-dv-area-level="state"/);
		assert.match(voteCards[2][3], /data-dv-area-level="county"/);
		assert.match(voteCards[2][3], /data-dv-non-municipal-note/);
		const patterns = [...voteCards[2][3].matchAll(/data-dv-pattern="(\d+)"/g)].map((m) => m[1]);
		assert.deepEqual(
			patterns,
			["0", "1", "2", "0", "1", "2"],
			`${locale}: 3 options need 3 distinct patterns in both areas`,
		);

		// Petitions in a list of their own; archived official source wording lives in the single SourceNotice fold.
		const petSection = main.match(/data-dv-petitions[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(petSection.length > 0, `${locale}: missing petitions section`);
		assert.equal([...petSection.matchAll(/data-dv-petition="/g)].length, 2);
		const sourceNotice = main.match(/<aside[^>]*data-source-notice[\s\S]*?<\/aside>/)?.[0] ?? "";
		assert.ok(sourceNotice.length > 0, `${locale}: missing single SourceNotice bar`);
		assert.ok(
			sourceNotice.includes(
				locale === "de" ? "Archivierte amtliche Seite (web.archive.org)" : "Archived official page (web.archive.org)",
			),
		);

		// Rules as numbered steps (<ol>) with as_of date on the card and official source href in SourceNotice.
		const rulesSection = main.match(/data-dv-rules[\s\S]*?<\/section>/)?.[0] ?? "";
		const ruleBlocks = rulesSection
			.split(/(?=<article\b[^>]*data-dv-rule=")/)
			.filter((s) => s.includes("data-dv-rule="));
		assert.equal(ruleBlocks.length, fixtureDv.rules.length, `${locale}: rule count mismatch`);
		for (const [rIdx, expectedRule] of fixtureDv.rules.entries()) {
			const block = ruleBlocks[rIdx];
			assert.match(block, new RegExp(`data-dv-rule="${expectedRule.level}"[\\s\\S]*?<ol class="dv-steps"[^>]*>`));
			assert.ok(
				visibleText(block).includes(formatIsoDate(expectedRule.as_of, locale)),
				`${locale}: rule[${rIdx}] missing as_of date`,
			);
			assert.ok(
				sourceNotice.includes(`href="${expectedRule.source_url}"`),
				`${locale}: rule[${rIdx}] missing official source href "${expectedRule.source_url}" in SourceNotice`,
			);
		}

		// Page must NOT invent a sentence about nationwide or European referendums.
		const mainText = visibleText(main);
		assert.doesNotMatch(
			mainText,
			/bundesweit|Europäische Union|nationwide|European referendum/i,
			`${locale}: page must not invent a federal/European referendum sentence absent from the answer`,
		);
	}

	// On /wahlen/ and /en/elections/, referendum gaps link to /abstimmungen/ / /en/direct-votes/.
	const wahlenDe = await readFile(path.join(distDir, "wahlen/index.html"), "utf8");
	assert.match(wahlenDe, /data-gaps-section[\s\S]*href="\/abstimmungen\/"/);
	assert.doesNotMatch(wahlenDe, /href="\/wahlen\/(?:volksentscheid|buergerentscheid)\//);
	assert.doesNotMatch(wahlenDe, /href="\/verlauf\/(?:volksentscheid|buergerentscheid)\//);

	const electionsEn = await readFile(path.join(distDir, "en/elections/index.html"), "utf8");
	assert.match(electionsEn, /data-gaps-section[\s\S]*href="\/en\/direct-votes\/"/);
	assert.doesNotMatch(electionsEn, /href="\/en\/elections\/(?:state|municipal)-referendum\//);
	assert.doesNotMatch(electionsEn, /href="\/en\/history\/(?:state|municipal)-referendum\//);
});

test("Req 4: empty petitions list renders truthful empty state without inventing entries", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-empty-petitions-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const dvPath = path.join(apiDir, "v1/elections/039990001001/direct-votes.json");
		const dv = JSON.parse(await readFile(dvPath, "utf8"));
		dv.petitions = [];
		await writeFile(dvPath, JSON.stringify(dv), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Empty petitions build failed:\n${res.stderr}`);
		const deHtml = await readFile(path.join(outDir, "abstimmungen/index.html"), "utf8");
		assert.match(deHtml, /data-dv-petitions-empty/);
		assert.doesNotMatch(deHtml, /data-dv-petition="/);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
