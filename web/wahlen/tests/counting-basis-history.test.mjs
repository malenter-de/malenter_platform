// Unit test for mixed-basis series handling on history views (never naming ballot
// box when the series mixes counting bases, and labelling every election in the table).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildHistoryYearsModel } from "../src/lib/years-picture-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

test("history with mixed counting bases never claims ballot-box-only in the lead sentence and labels every election column (DE & EN)", async () => {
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

	const mixedHistory = structuredClone(federalHistory);
	mixedHistory.turnout.points[0].turnout.basis = "without_postal";
	for (const s of mixedHistory.series) {
		if (s.points.length > 0) {
			s.points[0].basis = "without_postal";
		}
	}
	for (const f of mixedHistory.findings ?? []) {
		f.basis = "mixed";
	}

	for (const locale of ["de", "en"]) {
		const model = buildHistoryYearsModel({
			history: mixedHistory,
			activeContest: "second_vote",
			catalogue,
			detailsBySlug,
			locale,
		});
		assert.equal(model.table.hasMixedBases, true, `${locale}: expected mixed basis in table`);
		const led = model.findingsLed?.plainText ?? "";
		assert.ok(led.length > 0, `${locale}: expected lead sentence`);
		if (locale === "de") {
			assert.doesNotMatch(led, /Wahllokal/i, `DE mixed-basis lead must not claim ballot-box-only: ${led}`);
		} else {
			assert.doesNotMatch(led, /polling station/i, `EN mixed-basis lead must not claim ballot-box-only: ${led}`);
		}
	}
});
