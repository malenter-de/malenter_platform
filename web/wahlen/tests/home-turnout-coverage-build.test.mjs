// Built-HTML coverage test for HomeTurnoutCard ballot-box & omitted notes (L3):
// Verifies on built Start pages (DE & EN) that:
// 1. A ballot-box-only kind with ballot_box_percent renders
//    `[data-home-turnout-ballot-box]` with honest polling-station wording
//    ("im Wahllokal" / "polling station"), never "Wahlbeteiligung" / "turnout".
// 2. A kind without overall turnout or ballot-box percentage renders
//    `[data-home-turnout-omitted]`.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

test("L3 (built Start DE & EN): HomeTurnoutCard renders ballot-box line honestly and omitted note when overall turnout is absent", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-l3-home-turnout-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const turnoutPath = path.join(apiDir, "v1/elections/039990001001/turnout.json");
		const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
		const eu = turnout.series.find((s) => s.kind === "european");
		assert.ok(eu && eu.points.length > 0, "Fixture must have european turnout series");
		eu.points[eu.points.length - 1].turnout.ballot_box_percent = 51.4;

		// Add an unknown-basis kind with no overall or ballot-box percentage -> must trigger omitted note.
		turnout.series.push({
			kind: "mayor",
			points: [
				{
					election: "buergermeisterwahl-2022",
					date: "2022-05-08",
					turnout_of_100: null,
					joined: false,
					break_reason: null,
					turnout: {
						basis: "unknown",
						entitled: 1000,
						voters: 550,
						turnout_percent: null,
						turnout_of_100: null,
						ballot_box_percent: null,
						with_card: null,
						with_card_percent: null,
						valid: 545,
						invalid: 5,
					},
				},
			],
		});
		await writeFile(turnoutPath, JSON.stringify(turnout), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Build failed:\n${res.stderr}`);

		for (const [locale, rel, bbVal, bbWord, forbiddenWord] of [
			["de", "index.html", "51,4", "im Wahllokal", "Wahlbeteiligung"],
			["en", "en/index.html", "51.4", "polling station", "turnout"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const card = html.match(/<section[^>]*data-home-turnout-card[\s\S]*?<\/section>/)?.[0] ?? "";
			assert.ok(card.length > 0, `${locale}: missing [data-home-turnout-card]`);

			const bbEl = card.match(/<p[^>]*data-home-turnout-ballot-box[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
			assert.ok(bbEl.includes(bbVal), `${locale}: [data-home-turnout-ballot-box] must include ${bbVal}, got "${bbEl}"`);
			assert.ok(
				bbEl.includes(bbWord),
				`${locale}: [data-home-turnout-ballot-box] must include "${bbWord}", got "${bbEl}"`,
			);
			assert.equal(
				bbEl.toLowerCase().includes(forbiddenWord.toLowerCase()),
				false,
				`${locale}: [data-home-turnout-ballot-box] must not say "${forbiddenWord}"`,
			);

			const omittedEl = card.match(/<p[^>]*data-home-turnout-omitted[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
			assert.ok(omittedEl.length > 0, `${locale}: missing [data-home-turnout-omitted] for unknown-basis kind`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
