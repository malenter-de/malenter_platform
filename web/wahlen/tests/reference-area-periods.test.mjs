// A reference line keeps one name (the area of its latest election) and says up
// to which year the official area behind it was another one.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildTurnoutViewModel } from "../src/lib/history-view-models.ts";
import { buildHistoryYearsModel } from "../src/lib/years-picture-models.ts";

const fixture = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "fixture/api/v1/elections");
const readJson = async (rel) => JSON.parse(await readFile(path.join(fixture, rel), "utf8"));
const OLD_NAME = { de: "Altes Gebiet", en: "Former territory" };

async function loadWithRenamedArea() {
	const catalogue = await readJson("039990001001.json");
	const history = await readJson("039990001001/history/federal.json");
	const turnoutHistory = await readJson("039990001001/turnout.json");
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(ref.slug, await readJson(`039990001001/elections/${ref.slug}.json`));
	}
	// The fixture carries no reference area, so the municipality's own figures stand in for one.
	const area = { key: "000000000000", level: "country", name: { de: "Deutschland", en: "Germany" } };
	history.reference_series = [{ area, series: structuredClone(history.series), findings: [] }];
	const elections = history.turnout.points;
	const early = elections.slice(0, -1);
	for (const pt of elections) {
		const detail = detailsBySlug.get(pt.election);
		const name = early.includes(pt) ? OLD_NAME : area.name;
		detail.references = [{ area: { ...area, name }, result: structuredClone(detail.result) }];
	}
	return { catalogue, history, turnoutHistory, detailsBySlug, area, lastEarlyYear: early.at(-1).date.slice(0, 4) };
}

const sentences = (area, year) => ({
	de: `Die Linie „${area.name.de}“ steht bis ${year} für: ${OLD_NAME.de}.`,
	en: `Up to ${year}, the “${area.name.en}” line stands for: ${OLD_NAME.en}.`,
});

test("the picture of one kind explains the earlier area, the compact start form does not", async () => {
	const { catalogue, history, detailsBySlug, area, lastEarlyYear } = await loadWithRenamedArea();
	const activeContest = history.reference_series[0].series[0].contest;
	for (const locale of ["de", "en"]) {
		const params = { history, activeContest, catalogue, detailsBySlug, locale };
		const model = buildHistoryYearsModel(params);
		assert.ok(model.contestNotes.some((n) => n.text === sentences(area, lastEarlyYear)[locale]));
		assert.equal(model.referenceLegendItems[0].areaName, area.name[locale]);
		const compact = buildHistoryYearsModel({ ...params, mode: "start" });
		assert.ok(!compact.contestNotes.some((n) => n.text.includes(OLD_NAME[locale])));
	}
});

test("the turnout picture names the line after its latest election, not its first", async () => {
	const { catalogue, turnoutHistory, detailsBySlug, area, lastEarlyYear } = await loadWithRenamedArea();
	const { yearsPicture } = buildTurnoutViewModel(turnoutHistory, catalogue, "de", detailsBySlug);
	const item = yearsPicture.referenceLegendItems.find((r) => r.areaKey === area.key);
	assert.equal(item.areaName, area.name.de);
	assert.ok(yearsPicture.contestNotes.some((n) => n.text === sentences(area, lastEarlyYear).de));
	assert.ok(!yearsPicture.hintAllText.includes(OLD_NAME.de));
});

test("without another name there is no sentence", async () => {
	const { catalogue, history, detailsBySlug, area } = await loadWithRenamedArea();
	for (const detail of detailsBySlug.values()) {
		for (const ref of detail.references) if (ref.area.key === area.key) ref.area.name = area.name;
	}
	const activeContest = history.reference_series[0].series[0].contest;
	const model = buildHistoryYearsModel({ history, activeContest, catalogue, detailsBySlug, locale: "de" });
	assert.ok(!model.contestNotes.some((n) => n.text.startsWith("Die Linie „")));
});
