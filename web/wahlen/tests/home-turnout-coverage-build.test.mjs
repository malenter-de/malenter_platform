// Built-HTML coverage test for Decisions #2 / Review 2 M2:
// Verifies on built Start pages (DE & EN) that:
// 1. Germany's reference turnout value, legend entry, and dotted `.ht-line-ref`
//    appear for federal elections when the latest election has a reference.
// 2. A ballot-box-only kind renders `[data-home-turnout-ballot-box]` with
//    "an der Urne" / "ballot box" wording (never "Wahlbeteiligung" / "turnout").

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

test("M2 (built Start DE & EN): renders Germany's value, legend, .ht-line-ref, and ballot-box-only line", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m2-home-turnout-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const injectGermany = async (slug, turnoutPct) => {
			const p = path.join(apiDir, `v1/elections/039990001001/elections/${slug}.json`);
			const detail = JSON.parse(await readFile(p, "utf8"));
			detail.references = [
				{
					area: { key: "000000000000", level: "country", name: { de: "Deutschland", en: "Germany" } },
					source_id: detail.sources[0]?.id ?? "src-1",
					reason: null,
					ballot_box_result: [],
					result: [
						{
							kind: "second_vote",
							options: [],
							turnout: {
								basis: "all",
								entitled: 60000000,
								voters: 48000000,
								turnout_percent: turnoutPct,
								turnout_of_100: Math.round(turnoutPct),
								ballot_box_percent: null,
								with_card: null,
								with_card_percent: 32.3,
								valid: null,
								invalid: null,
							},
						},
					],
				},
			];
			await writeFile(p, JSON.stringify(detail), "utf8");
		};

		await injectGermany("bundestagswahl-2025", 82.5);
		await injectGermany("bundestagswahl-2021", 76.4);

		// Give the ballot-box-only European election in turnout.json a ballot_box_percent value.
		const turnoutPath = path.join(apiDir, "v1/elections/039990001001/turnout.json");
		const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));
		const eu = turnout.series.find((s) => s.kind === "european");
		assert.ok(eu && eu.points.length > 0, "Fixture must have european turnout series");
		eu.points[eu.points.length - 1].turnout.ballot_box_percent = 51.4;
		await writeFile(turnoutPath, JSON.stringify(turnout), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Build failed:\n${res.stderr}`);

		for (const [locale, rel, areaName, refVal, bbVal, bbWord, forbiddenWord] of [
			["de", "index.html", "Deutschland", "82,5", "51,4", "im Wahllokal", "Wahlbeteiligung"],
			["en", "en/index.html", "Germany", "82.5", "51.4", "polling station", "turnout"],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const card = html.match(/<section[^>]*data-home-turnout-card[\s\S]*?<\/section>/)?.[0] ?? "";
			assert.ok(card.length > 0, `${locale}: missing [data-home-turnout-card]`);

			const fedRow = card.match(/<li[^>]*data-home-turnout-row="federal"[\s\S]*?<\/li>/)?.[0] ?? "";
			assert.ok(fedRow.length > 0, `${locale}: missing federal turnout row`);

			// 1. Germany's value beside the federal row.
			const refSpan = fedRow.match(/class="ht-ref"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
			assert.ok(
				refSpan.includes(areaName) && refSpan.includes(refVal),
				`${locale}: federal .ht-ref must include ${areaName} ${refVal}, got "${refSpan}"`,
			);

			// 2. Dotted Germany sparkline path (.ht-line-ref).
			const refPath = fedRow.match(/<path[^>]*class="ht-line-ref"[^>]*d="([^"]+)"/)?.[1] ?? "";
			assert.ok(refPath.length > 0, `${locale}: federal row must draw .ht-line-ref`);

			// 3. Legend names Germany.
			const keyRef = card.match(/class="ht-key-ref"[\s\S]*?<\/span>\s*<\/span>/)?.[0] ?? "";
			assert.ok(keyRef.includes(areaName), `${locale}: turnout legend must name ${areaName}`);

			// 4. Ballot-box-only line rendered with honest ballot-box wording.
			const bbEl = card.match(/<p[^>]*data-home-turnout-ballot-box[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
			assert.ok(bbEl.includes(bbVal), `${locale}: [data-home-turnout-ballot-box] must include ${bbVal}`);
			assert.ok(bbEl.includes(bbWord), `${locale}: [data-home-turnout-ballot-box] must include "${bbWord}"`);
			assert.equal(
				bbEl.toLowerCase().includes(forbiddenWord.toLowerCase()),
				false,
				`${locale}: [data-home-turnout-ballot-box] must not say "${forbiddenWord}"`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
