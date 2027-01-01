// Unit tests for PartyRows reference-area columns across different vs same
// counting bases: share-only different-basis columns merge option and reference
// reasons without showing percentage-point differences, while same-basis columns
// preserve their single alliance/option reason without appending ref.reason.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildPartyRowsModel } from "../src/lib/party-rows-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("PartyRows shows share-only reference column on different counting basis without losing CDU/CSU note", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const basisReason = {
		de: "Unterschiedliche Zählgrundlage zwischen beiden Gebieten.",
		en: "Different counting basis between the two areas.",
	};
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; in the larger-area comparison their votes are counted together as CDU/CSU.",
	};
	const scopeReason = {
		de: `Das Vergleichsgebiet umfasst das frühere Bundesgebiet ohne Berlin. ${allianceReason.de}`,
		en: `The comparison area covers the former West German federal territory excluding Berlin. ${allianceReason.en}`,
	};
	const contest = structuredClone(btw.result[0]);
	contest.turnout.basis = "without_postal";
	contest.findings.change_state = "not_compared";
	// Put SPD first and CDU second to prove the CDU/CSU alliance note is not lost when a non-alliance party leads.
	const spd = structuredClone(contest.options.find((o) => o.party_key === "spd"));
	const cdu = structuredClone(contest.options.find((o) => o.party_key === "cdu"));
	spd.comparison = { with: null, points: null, previous_share_percent: null, votes: null, reason: basisReason };
	cdu.comparison = { with: null, points: null, previous_share_percent: null, votes: null, reason: basisReason };
	spd.against = [{ area_key: "000000000000", name: "SPD", share_percent: 45.8, points: null, reason: basisReason }];
	cdu.against = [
		{
			area_key: "000000000000",
			name: "CDU/CSU",
			share_percent: 44.9,
			points: null,
			reason: { de: `${basisReason.de} ${allianceReason.de}`, en: `${basisReason.en} ${allianceReason.en}` },
		},
	];
	contest.options = [spd, cdu];

	const refs = [
		{
			area: {
				level: "country",
				key: "000000000000",
				name: { de: "Bundesgebiet ohne Berlin", en: "Federal territory excluding Berlin" },
			},
			result: [],
			ballot_box_result: [],
			reason: scopeReason,
			source_id: "bwl-kerg",
		},
	];

	for (const locale of ["de", "en"]) {
		const model = buildPartyRowsModel({
			contest,
			areaName: btw.area.name,
			areaArs: btw.area.ars,
			references: refs,
			parties: catalogue.parties,
			elections: catalogue.elections,
			currentDate: btw.election.date,
			locale,
			showPpFold: true,
		});
		assert.equal(model.comparisonModes.length, 1);
		assert.equal(model.showPpFold, false, `${locale}: no percentage-point fold when only shares are shown`);
		const mode = model.comparisonModes[0];
		assert.ok(!/Prozentpunkte|percentage points/i.test(mode.columnLabel), `${locale}: column must show share, not pp`);
		assert.ok(mode.allianceNote?.includes(basisReason[locale]), `${locale}: different-basis reason missing`);
		assert.ok(mode.allianceNote?.includes("CDU/CSU"), `${locale}: CDU/CSU alliance note lost`);
		assert.ok(mode.allianceNote?.includes("Berlin"), `${locale}: historical scope note lost`);
		assert.equal(
			mode.allianceNote?.split("CDU/CSU").length,
			2,
			`${locale}: CDU/CSU alliance sentence must not be duplicated`,
		);
		const spdCell = model.visibleRows[0].comparisons[0];
		const cduCell = model.visibleRows[1].comparisons[0];
		assert.equal(spdCell.status, "value");
		assert.ok(!/[+-]/.test(spdCell.primaryText), `${locale}: must show share, never signed difference`);
		assert.equal(cduCell.status, "value");
		assert.equal(cduCell.secondaryText, "CDU/CSU");
		assert.ok(!/[+-]/.test(cduCell.primaryText), `${locale}: must show share, never signed difference`);
	}
});

test("PartyRows keeps same-basis reference allianceNote unchanged without merging ref.reason", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw = await loadFixtureJson("elections/bundestagswahl-2025.json");
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; in the larger-area comparison their votes are counted together as CDU/CSU.",
	};
	const scopeReason = {
		de: "Das Vergleichsgebiet umfasst das frühere Bundesgebiet ohne Berlin (zehn westdeutsche Länder vor der Wiedervereinigung).",
		en: "The comparison area covers the former West German federal territory excluding Berlin (ten West German states before reunification).",
	};
	const unmappedReason = {
		de: "Keine eindeutige Parteizuordnung für einen Vergleich.",
		en: "No unambiguous party identity for a comparison.",
	};

	// 1. Same-basis contest where CDU has the alliance reason and ref has a scope reason:
	// allianceNote must remain the alliance reason alone (never merged with ref.reason).
	const contest = structuredClone(btw.result[0]);
	contest.turnout.basis = "all";
	const cdu = structuredClone(contest.options.find((o) => o.party_key === "cdu"));
	const spd = structuredClone(contest.options.find((o) => o.party_key === "spd"));
	cdu.against = [
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 44.5, points: 2.1, reason: allianceReason },
	];
	spd.against = [{ area_key: "000000000000", name: "SPD", share_percent: 42.9, points: -1.4, reason: null }];
	contest.options = [cdu, spd];
	const refs = [
		{
			area: {
				level: "country",
				key: "000000000000",
				name: { de: "Bundesgebiet ohne Berlin", en: "Federal territory excluding Berlin" },
			},
			result: [],
			ballot_box_result: [],
			reason: scopeReason,
			source_id: "bwl-kerg",
		},
	];
	for (const locale of ["de", "en"]) {
		const model = buildPartyRowsModel({
			contest,
			areaName: btw.area.name,
			areaArs: btw.area.ars,
			references: refs,
			parties: catalogue.parties,
			elections: catalogue.elections,
			currentDate: btw.election.date,
			locale,
		});
		const refMode = model.comparisonModes.find((m) => m.id === "area-000000000000");
		assert.equal(refMode?.allianceNote, allianceReason[locale]);
	}

	// 2. Same-basis contest where only an unmapped option carries a reason and ref.reason is null:
	// allianceNote keeps the first option reason (matching pre-change behaviour).
	const stateContest = structuredClone(btw.result[0]);
	stateContest.turnout.basis = "all";
	const stCdu = structuredClone(stateContest.options.find((o) => o.party_key === "cdu"));
	const stOther = structuredClone(stateContest.options.find((o) => o.party_key === "spd"));
	stOther.party_key = null;
	stCdu.against = [{ area_key: "010000000000", name: "CDU", share_percent: 33.3, points: 7.1, reason: null }];
	stOther.against = [
		{ area_key: "010000000000", name: null, share_percent: null, points: null, reason: unmappedReason },
	];
	stateContest.options = [stCdu, stOther];
	const stateRefs = [
		{
			area: { level: "state", key: "010000000000", name: { de: "Musterland", en: "Sample State" } },
			result: [],
			ballot_box_result: [],
			reason: null,
			source_id: "st-ref",
		},
	];
	for (const locale of ["de", "en"]) {
		const model = buildPartyRowsModel({
			contest: stateContest,
			areaName: btw.area.name,
			areaArs: btw.area.ars,
			references: stateRefs,
			parties: catalogue.parties,
			elections: catalogue.elections,
			currentDate: btw.election.date,
			locale,
		});
		const refMode = model.comparisonModes.find((m) => m.id === "area-010000000000");
		assert.equal(refMode?.allianceNote, unmappedReason[locale]);
	}
});
