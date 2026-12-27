// Unit tests for single-election gains and losses layout & view-model builder
// ("Gewinne und Verluste gegenüber <year>") and year-linked history routes.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeElectionChangesLayout } from "../src/lib/election-changes-layout.ts";
import { buildElectionChangesModel } from "../src/lib/election-changes-models.ts";
import { historyPath, historyYearToken } from "../src/lib/routes.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("buildElectionChangesModel preserves result order, names comparison year, folds Übrige, and marks null without drawing zero", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const contest = btw25.result[0];

	const deModel = buildElectionChangesModel({ detail: btw25, contest, catalogue, locale: "de" });
	assert.equal(deModel.hasComparison, true);
	assert.equal(deModel.hasChartBars, true);
	assert.equal(deModel.heading, "Gewinne und Verluste gegenüber 2021");
	assert.equal(deModel.scaleMode, "points");
	assert.deepEqual(
		deModel.rows.map((r) => r.shortName),
		contest.options.filter((o) => !o.folded).map((o) => o.printed_short ?? o.printed_name),
	);

	// BSW did not stand in 2021: null comparison -> status "new", never drawn as 0, full reason below.
	const bsw = deModel.rows.find((r) => r.shortName === "BSW");
	assert.ok(bsw);
	assert.equal(bsw.status, "new");
	assert.equal(bsw.value, null);
	assert.equal(bsw.statusWord, "neu");
	assert.equal(deModel.reasons.length, 1);
	assert.match(deModel.reasons[0].reason, /Trat bei der Bundestagswahl 2021 nicht an/);

	// Folded options keep their changes and reasons under Übrige.
	assert.equal(deModel.foldedRows.length, contest.options.filter((o) => o.folded).length);
	assert.match(deModel.foldedToggleLabel, /Übrige/);

	// English version mirrors the same structure.
	const enModel = buildElectionChangesModel({ detail: btw25, contest, catalogue, locale: "en" });
	assert.equal(enModel.heading, "Gains and losses compared with 2021");
	assert.equal(enModel.rows.find((r) => r.shortName === "BSW")?.statusWord, "new");
});

test("buildElectionChangesModel returns one official reason sentence when an election has no comparisons", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw17 = await loadFixtureJson("elections/bundestagswahl-2017.json");
	const model = buildElectionChangesModel({ detail: btw17, contest: btw17.result[0], catalogue, locale: "de" });

	assert.equal(model.hasComparison, false);
	assert.equal(model.hasChartBars, false);
	assert.equal(model.heading, "Gewinne und Verluste");
	assert.equal(model.rows.length, 0);
	assert.ok(model.noComparisonReason && model.noComparisonReason.length > 10);
});

test("computeElectionChangesLayout places losses left, gains right, keeps zero distinct from null, and prints symmetric ticks", () => {
	const rows = [
		{
			id: "r1",
			shortName: "CDU",
			fullName: "CDU",
			colourClass: "party-cdu",
			value: 5.0,
			primaryText: "+5,0\u00A0Pp.",
			secondaryText: "+487 Stimmen",
			status: "value",
			statusWord: "",
			ariaLabel: "CDU: +5,0 Pp., +487 Stimmen",
		},
		{
			id: "r2",
			shortName: "SPD",
			fullName: "SPD",
			colourClass: "party-spd",
			value: -10.3,
			primaryText: "−10,3\u00A0Pp.",
			secondaryText: "−622 Stimmen",
			status: "value",
			statusWord: "",
			ariaLabel: "SPD: −10,3 Pp., −622 Stimmen",
		},
		{
			id: "r3",
			shortName: "FDP",
			fullName: "FDP",
			colourClass: "party-fdp",
			value: 0,
			primaryText: "0,0\u00A0Pp.",
			secondaryText: "0 Stimmen",
			status: "value",
			statusWord: "",
			ariaLabel: "FDP: 0,0 Pp., 0 Stimmen",
		},
		{
			id: "r4",
			shortName: "BSW",
			fullName: "BSW",
			colourClass: "party-bsw",
			value: null,
			primaryText: "",
			secondaryText: "",
			status: "new",
			statusWord: "neu",
			ariaLabel: "BSW: neu",
		},
	];

	for (const mode of ["wide", "narrow"]) {
		const layout = computeElectionChangesLayout(rows, {
			mode,
			width: mode === "wide" ? 780 : 320,
			scaleMode: "points",
			unitLabel: "Pp.",
			formatTick: (v) => (v === 0 ? "0" : v > 0 ? `+${v}` : `−${Math.abs(v)}`),
		});
		assert.equal(layout.ticks[0].value, -layout.yMax);
		assert.equal(layout.ticks.at(-1).value, layout.yMax);
		assert.ok(layout.ticks.some((tk) => tk.value === 0));
		assert.match(layout.ticks.at(-1).label, /Pp\.$/);

		const [cdu, spd, fdp, bsw] = layout.rows;
		assert.equal(cdu.isPositive, true);
		assert.ok(cdu.barPath.length > 0);
		assert.equal(spd.isPositive, false);
		assert.ok(spd.barPath.length > 0);
		assert.equal(fdp.isZeroValue, true);
		assert.equal(fdp.barPath, "");
		assert.equal(bsw.status, "new");
		assert.equal(bsw.barPath, "");
		if (mode === "wide") {
			assert.ok(cdu.valueX > layout.midX, "Positive bar label stands right of middle line");
			assert.ok(spd.valueX < layout.midX, "Negative bar label stands left of middle line");
			assert.ok(layout.barLeft > 80, "Wide layout reserves party name + left label room");
		}
	}
});

test("historyYearToken uses 4-digit year normally and falls back to slug on same-year run-off", () => {
	const uniquePoints = [
		{ election: "bundestagswahl-2017", date: "2017-09-24" },
		{ election: "bundestagswahl-2021", date: "2021-09-26" },
		{ election: "bundestagswahl-2025", date: "2025-02-23" },
	];
	assert.equal(historyYearToken(uniquePoints, "bundestagswahl-2021"), "2021");
	assert.equal(historyPath("de", "federal", "second_vote", true, "2021"), "/verlauf/bundestag/2021/");
	assert.equal(historyPath("de", "federal", "first_vote", false, "2021"), "/verlauf/bundestag/erststimme/2021/");
	assert.equal(historyPath("en", "federal", "first_vote", false, "2021"), "/en/history/federal/first-vote/2021/");

	const sameYearPoints = [
		{ election: "buergermeisterwahl-2016", date: "2016-05-08" },
		{ election: "buergermeisterwahl-2016-stichwahl", date: "2016-05-29" },
		{ election: "buergermeisterwahl-2022", date: "2022-05-08" },
	];
	assert.equal(historyYearToken(sameYearPoints, "buergermeisterwahl-2016"), "buergermeisterwahl-2016");
	assert.equal(
		historyYearToken(sameYearPoints, "buergermeisterwahl-2016-stichwahl"),
		"buergermeisterwahl-2016-stichwahl",
	);
	assert.equal(historyYearToken(sameYearPoints, "buergermeisterwahl-2022"), "2022");
});

test("L4: buildElectionChangesModel keeps a numeric vote change visible when points is null in points mode", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const contest = btw25.result[0];
	const targetOpt = contest.options.find((o) => !o.folded && o.comparison.points !== null);
	assert.ok(targetOpt);
	targetOpt.comparison = {
		with: targetOpt.comparison.with,
		points: null,
		votes: 50,
		reason: null,
	};

	const model = buildElectionChangesModel({ detail: btw25, contest, catalogue, locale: "de" });
	assert.equal(model.scaleMode, "points");
	const row = model.rows.find((r) => r.shortName === (targetOpt.printed_short ?? targetOpt.printed_name));
	assert.ok(row);
	assert.equal(row.value, null, "Null points must never be drawn as a bar or zero on the points axis");
	assert.notEqual(row.statusWord, "keine Angabe");
	assert.match(row.statusWord, /\+50\s+Stimmen/);
	assert.match(row.ariaLabel, /\+50\s+Stimmen/);
});
