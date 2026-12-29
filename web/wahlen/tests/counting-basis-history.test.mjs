// Unit test for CountingBasis mixed-basis explanation on history vs places views.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildHistoryTrendModel } from "../src/lib/trend-panels-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

test("history with without_postal and all elections explains mixed bases across elections, never places (DE & EN)", async () => {
	const catalogue = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001.json"), "utf8"),
	);
	const federalHistory = JSON.parse(await readFile(path.join(fixtureApi, "history/federal.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}

	// Mutate the earliest election in a copy to without_postal so the history mixes bases.
	const mixedHistory = structuredClone(federalHistory);
	mixedHistory.turnout.points[0].turnout.basis = "without_postal";
	for (const s of mixedHistory.series) {
		if (s.points.length > 0) {
			s.points[0].basis = "without_postal";
		}
	}

	for (const locale of ["de", "en"]) {
		const model = buildHistoryTrendModel({
			history: mixedHistory,
			activeContest: "second_vote",
			catalogue,
			detailsBySlug,
			locale,
		});
		assert.equal(model.countingBasis.kind, "mixed", `${locale}: expected mixed basis`);
		const text = model.countingBasis.explanation;
		if (locale === "de") {
			assert.doesNotMatch(text, /\bOrte?\b/, `DE history basis must not mention places: ${text}`);
			assert.match(text, /Wahlen|Wahl/, `DE history basis must explain elections: ${text}`);
		} else {
			assert.doesNotMatch(text, /\bplaces?\b/i, `EN history basis must not mention places: ${text}`);
			assert.match(text, /elections?/i, `EN history basis must explain elections: ${text}`);
		}
	}
});
