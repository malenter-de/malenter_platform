// Built-HTML regression test for Review 1 M1: without script, every reference
// area's turnout and polling-card figures appear in the Turnout table (DE & EN).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

test("M1 (built, no script): Germany's earlier turnout and polling-card figures appear in the Turnout table in DE and EN", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m1-turnout-refs-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const injectRef = async (slug, turnoutPct, withCardPct) => {
			const filePath = path.join(apiDir, `v1/elections/039990001001/elections/${slug}.json`);
			const detail = JSON.parse(await readFile(filePath, "utf8"));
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
								with_card_percent: withCardPct,
								valid: null,
								invalid: null,
							},
						},
					],
				},
			];
			await writeFile(filePath, JSON.stringify(detail), "utf8");
		};

		await injectRef("bundestagswahl-2025", 82.5, 36.8);
		await injectRef("bundestagswahl-2021", 76.4, 47.3);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Build failed:\n${res.stderr}`);

		for (const [locale, rel, areaName, checks] of [
			[
				"de",
				"verlauf/wahlbeteiligung/index.html",
				"Deutschland",
				[
					["bundestagswahl-2025", "82,5", "36,8"],
					["bundestagswahl-2021", "76,4", "47,3"],
				],
			],
			[
				"en",
				"en/history/turnout/index.html",
				"Germany",
				[
					["bundestagswahl-2025", "82.5", "36.8"],
					["bundestagswahl-2021", "76.4", "47.3"],
				],
			],
		]) {
			const html = await readFile(path.join(outDir, rel), "utf8");
			const tableHtml = html.match(/data-turnout-table[\s\S]*?<table[^>]*>([\s\S]*?)<\/table>/)?.[1] ?? "";
			assert.ok(tableHtml.length > 0, `${locale}: missing turnout table`);
			assert.ok(tableHtml.includes(areaName), `${locale}: table must mention ${areaName}`);
			for (const [slug, turnoutText, cardText] of checks) {
				const refRow =
					tableHtml.match(
						new RegExp(`<tr[^>]*data-turnout-ref-row="${slug}:000000000000"[^>]*>[\\s\\S]*?<\\/tr>`),
					)?.[0] ?? "";
				assert.ok(refRow.length > 0, `${locale}: missing reference row for ${slug}`);
				assert.ok(refRow.includes(areaName), `${locale} ${slug}: reference row missing ${areaName}`);
				assert.ok(refRow.includes(turnoutText), `${locale} ${slug}: reference row missing turnout ${turnoutText}`);
				assert.ok(refRow.includes(cardText), `${locale} ${slug}: reference row missing polling-card ${cardText}`);
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
