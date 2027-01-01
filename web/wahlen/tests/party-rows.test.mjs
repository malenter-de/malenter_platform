// Unit tests for PartyRows (P2), partitionElectionNotes, and source-publishers:
// Covers radio comparison modes (Start/Election: previous then reference;
// Place: municipality FIRST then reference then previous), cross-basis
// filtering, previous_share_percent ticks, CDU/CSU alliance note, new /
// votes_only / not_stated states, vanished parties, folded rest, shared
// 0-50/75/100% bar & tick scale, election-note partitioning, and publisher
// resolution without "Amtliche Stelle" fallbacks.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { findingsDe } from "../src/copy/findings-de.ts";
import { buildCountingBasisModel } from "../src/lib/counting-basis.ts";
import { buildDirectVotesSourceSummary, buildDirectVotesViewModel } from "../src/lib/direct-votes-models.ts";
import { partitionElectionNotes, quietElectionNotes } from "../src/lib/election-notes.ts";
import { computePartyRowsLayout } from "../src/lib/party-rows-layout.ts";
import { buildPartyRowsModel } from "../src/lib/party-rows-models.ts";
import { buildReleasePublisherIndex, resolveSourcePublisher } from "../src/lib/source-publishers.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixtureJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("PartyRows states: previous comparison with tick, new, uncompared reason, vanished parties, and folded rest", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const contest = btw25.result[0];

	contest.options[2].comparison = {
		with: null,
		points: null,
		previous_share_percent: null,
		votes: null,
		reason: { de: "Trat bei der vorherigen Wahl nicht an.", en: "Did not stand in the previous election." },
	};
	contest.options[3].comparison = {
		with: null,
		points: null,
		previous_share_percent: null,
		votes: null,
		reason: { de: "Zählgrundlage der Vorwahl unklar.", en: "Previous election basis unclear." },
	};
	contest.options[4].comparison = {
		with: null,
		points: null,
		previous_share_percent: null,
		votes: null,
		reason: {
			de: "Trat bei der vorherigen Wahl nicht an; neu gegründet aus Abspaltung.",
			en: "Did not stand in the previous election; newly formed after a split.",
		},
	};
	const firstFolded = contest.options.find((o) => o.folded);
	assert.ok(firstFolded);
	firstFolded.comparison = {
		with: "bundestagswahl-2021",
		points: null,
		previous_share_percent: null,
		votes: null,
		reason: {
			de: "Bei der vorherigen Wahl keine Stimmen im Ort oder nicht angetreten.",
			en: "No votes in the previous election or did not stand.",
		},
	};
	contest.findings.gone = [
		{ party_key: "piraten", printed_name: "PIRATEN", printed_short: "PIRATEN", votes: 210, share_percent: 5.4 },
	];

	const model = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		referencesReason: btw25.references_reason,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		showPpFold: true,
	});

	assert.equal(model.hasPreviousComparison, true);
	assert.equal(model.comparisonModes.length, 1);
	assert.equal(model.comparisonModes[0].kind, "previous");
	assert.equal(model.comparisonModes[0].radioLabel, "Wahl 2021");
	assert.equal(model.visibleRows[0].comparisons[0].status, "value");
	assert.equal(model.visibleRows[0].comparisons[0].tickValue, 28.0);
	assert.equal(model.visibleRows[0].comparisons[0].secondaryText, "(2021: 28,0\u00A0%)");
	assert.equal(model.visibleRows[2].comparisons[0].status, "new");
	assert.equal(model.visibleRows[2].comparisons[0].primaryText, "neu");
	assert.equal(model.visibleRows[3].comparisons[0].status, "not_stated");
	assert.equal(model.visibleRows[3].comparisons[0].primaryText, "–");
	assert.equal(model.visibleRows[4].comparisons[0].status, "new");
	assert.ok(
		model.uncomparedReasons.some((r) => r.reason === "Zählgrundlage der Vorwahl unklar."),
		"visible not_stated reason must be recorded",
	);
	assert.equal(
		model.uncomparedReasons.some((r) => r.reason === "Trat bei der vorherigen Wahl nicht an."),
		false,
		"plain new-party reason must not repeat beneath the rows",
	);
	assert.ok(
		model.uncomparedReasons.some((r) => r.reason.includes("neu gegründet aus Abspaltung")),
		"new-party reason with extra context must be kept beneath the rows",
	);
	assert.ok(
		model.foldedUncomparedReasons.some((r) =>
			r.reason.includes("Bei der vorherigen Wahl keine Stimmen im Ort oder nicht angetreten."),
		),
	);
	assert.equal(model.vanishedSentence?.plainText, "2021 standen auch zur Wahl: PIRATEN (5,4\u00A0%).");
	assert.equal(model.foldedSummary, "6 kleinere Parteien, zusammen 7,4\u00A0%");
	assert.equal(model.showPpFold, true);
	assert.ok(model.referencesReason, "Zero reference areas surfaces references_reason");
});

test("PartyRows state: no previous election and no reference renders zero comparison modes cleanly", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw17 = await loadFixtureJson("elections/bundestagswahl-2017.json");
	const contest = btw17.result[0];

	const model = buildPartyRowsModel({
		contest,
		areaName: btw17.area.name,
		areaArs: btw17.area.ars,
		references: btw17.references,
		referencesReason: btw17.references_reason,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw17.election.date,
		locale: "de",
		showPpFold: true,
	});

	assert.equal(model.hasPreviousComparison, false);
	assert.equal(model.comparisonModes.length, 0);
	assert.equal(model.showPpFold, false);
	assert.ok(model.noComparisonReason && model.noComparisonReason.length > 0);
	for (const row of model.visibleRows) {
		assert.deepEqual(row.comparisons, []);
	}
});

test("PartyRows ordering: Start/Election puts previous first; Place puts municipality FIRST; cross-basis reference is omitted", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; their votes are counted together as CDU/CSU.",
	};
	const refs = [
		{
			area: { level: "state", key: "030000000000", name: { de: "Niedersachsen", en: "Lower Saxony" } },
			result: [],
			ballot_box_result: [],
			reason: null,
			source_id: "s-state",
		},
		{
			area: { level: "country", key: "000000000000", name: { de: "Bundesgebiet", en: "Federal territory" } },
			result: [],
			ballot_box_result: [],
			reason: allianceReason,
			source_id: "s-country",
		},
	];

	// 1. Election: previous first, then comparable reference; cross-basis reference (share_percent: null) is NOT offered!
	const muniContest = structuredClone(btw25.result[0]);
	muniContest.options[0].against = [
		{
			area_key: "030000000000",
			name: "CDU",
			share_percent: null,
			points: null,
			reason: { de: "Andere Grundlage.", en: "Different basis." },
		},
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 28.5, points: 2.5, reason: allianceReason },
	];
	const muniModel = buildPartyRowsModel({
		contest: muniContest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: refs,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: false,
	});
	assert.deepEqual(
		muniModel.comparisonModes.map((m) => [m.kind, m.radioLabel]),
		[
			["previous", "Wahl 2021"],
			["reference", "Bundesgebiet"],
		],
		"Cross-basis reference (null share_percent) must never be offered as a comparison mode",
	);
	assert.equal(muniModel.visibleRows[0].comparisons[1].secondaryText, "(dort CDU/CSU: 28,5\u00A0%)");
	assert.match(muniModel.comparisonModes[1].allianceNote ?? "", /CDU\/CSU/);

	// 2. Place: municipality FIRST, then comparable references, then previous election!
	const placeContest = structuredClone(btw25.places[0].contests[0]);
	placeContest.options[0].against = [
		{ area_key: btw25.area.ars, name: "CDU", share_percent: 29.2, points: 2.8, reason: null },
		{ area_key: "030000000000", name: "CDU", share_percent: 29.0, points: 3.0, reason: null },
		{ area_key: "000000000000", name: "CDU/CSU", share_percent: 25.7, points: 6.3, reason: allianceReason },
	];
	const placeModel = buildPartyRowsModel({
		contest: placeContest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: refs,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
		isPlaceResult: true,
	});
	assert.deepEqual(
		placeModel.comparisonModes.map((m) => [m.kind, m.radioLabel]),
		[
			["municipality", "Erlenhagen"],
			["reference", "Niedersachsen"],
			["reference", "Bundesgebiet"],
			["previous", "Wahl 2021"],
		],
	);
	assert.equal(placeModel.countingBasis.kind, "ballot_box");
});

test("computePartyRowsLayout: shared 0-50, 0-75, 0-100% scale covering bars and every comparison tick", () => {
	const l50 = computePartyRowsLayout(
		[
			{ id: "a", value: 30.7, tickValues: [25.7, 28.5] },
			{ id: "b", value: 18.1, tickValues: [28.4, 20.8] },
		],
		[],
	);
	assert.equal(l50.barScaleMax, 50);
	assert.equal(l50.rows[0].barWidthPct, 61.4);
	assert.deepEqual(l50.rows[0].tickXPcts, [51.4, 57]);

	// A tick above 50 pushes scale from 50 to 75
	const l75 = computePartyRowsLayout([{ id: "a", value: 48.0, tickValues: [54.0] }], []);
	assert.equal(l75.barScaleMax, 75);
	assert.equal(l75.rows[0].tickXPcts[0], 72);

	// High value pushes scale to 100
	const l100 = computePartyRowsLayout([{ id: "a", value: 82.0, tickValues: [null] }], []);
	assert.equal(l100.barScaleMax, 100);
	assert.equal(l100.rows[0].barWidthPct, 82);
	assert.deepEqual(l100.rows[0].tickXPcts, [null]);
});

test("CountingBasis covers all three fixed texts in DE and EN", () => {
	for (const locale of ["de", "en"]) {
		const bAll = buildCountingBasisModel({ basis: "all", municipalityName: "Erlenhagen", locale });
		const bBox = buildCountingBasisModel({
			basis: "ballot_box",
			municipalityName: "Erlenhagen",
			referenceAreaNames: [locale === "de" ? "Deutschland" : "Germany"],
			locale,
		});
		const bUnk = buildCountingBasisModel({ basis: "unknown", municipalityName: "Erlenhagen", locale });
		assert.equal(bAll.kind, "all");
		assert.equal(bBox.kind, "ballot_box");
		assert.equal(bUnk.kind, "unknown");
		assert.ok(bBox.explanation.includes("Erlenhagen"));
		assert.ok(bBox.explanation.includes(locale === "de" ? "Deutschland" : "Germany"));
	}
});

test("PartyRows renders votes_only change when points is null and votes is non-null, with its official reason", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const btw25 = structuredClone(await loadFixtureJson("elections/bundestagswahl-2025.json"));
	const contest = btw25.result[0];
	contest.options[1].comparison = {
		with: "bundestagswahl-2021",
		points: null,
		previous_share_percent: null,
		votes: 142,
		reason: {
			de: "Anteil der Vorwahl nicht ausgewiesen; nur Stimmenänderung bekannt.",
			en: "Previous share not reported; only vote change is known.",
		},
	};

	const modelDe = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "de",
	});
	assert.equal(modelDe.visibleRows[1].comparisons[0].status, "votes_only");
	assert.equal(modelDe.visibleRows[1].comparisons[0].primaryText, "+142\u00A0Stimmen");
	assert.ok(modelDe.uncomparedReasons.some((r) => r.reason.includes("nur Stimmenänderung bekannt")));

	const modelEn = buildPartyRowsModel({
		contest,
		areaName: btw25.area.name,
		areaArs: btw25.area.ars,
		references: btw25.references,
		parties: catalogue.parties,
		elections: catalogue.elections,
		currentDate: btw25.election.date,
		locale: "en",
	});
	assert.equal(modelEn.visibleRows[1].comparisons[0].status, "votes_only");
	assert.equal(modelEn.visibleRows[1].comparisons[0].primaryText, "+142\u00A0votes");
});

test("partitionElectionNotes moves printed-report provenance into fold and keeps reading caveats visible", () => {
	const detail = {
		notes: [
			{
				kind: "provenance",
				de: "Aus dem Statistischen Bericht B VII 5/5 zur Europawahl 2004 liegen das Urnenergebnis (Tabelle 6) sowie Tabelle 7 vor; Ergebnisse nach Wahlbezirken sind nicht hinterlegt.",
				en: "Statistical report B VII 5/5 for the 2004 European election provides Table 6 and Table 7; per-district figures are not on file.",
			},
			{
				kind: "reading",
				de: "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Verglichen wird mit der Zweitstimme.",
				en: "Until 1996 voters had one vote, since 2000 two. Comparisons are made against the second vote.",
			},
			{
				kind: "reading",
				de: "Dieses Ergebnis zeigt den Anteil der Gemeinde Erlenhagen an der Wahl zum Kreistag. Die Sitze im Kreistag werden im gesamten Kreis vergeben und hier nicht ausgewiesen.",
				en: "This result shows Erlenhagen's share of the county council election. County council seats are decided across the whole county and are not shown here.",
			},
		],
	};
	for (const locale of ["de", "en"]) {
		const { readingNotes, provenanceNotes } = partitionElectionNotes(detail, locale);
		assert.equal(provenanceNotes.length, 1, `${locale}: printed report note must go to provenance fold`);
		assert.equal(readingNotes.length, 2, `${locale}: 1-vote/2-vote and county scope notes must stay visible`);
	}
});

test("partitionElectionNotes (M1): DE and EN always place every note in the same group, folding 1954 report and keeping 1996 + withheld-figures caveats visible", () => {
	const cases = [
		{
			name: "1954 Sonderdienst / printed report",
			expected: "provenance",
			note: {
				kind: "provenance",
				de: "Aus dem gedruckten Sonderdienst zur Landtagswahl 1954 liegt nur das Gemeindeergebnis vor; der Bericht nennt weder Wahlbezirke noch eine Angabe zur Briefwahl.",
				en: "The printed 1954 state election report provides the municipality total only; it states neither polling districts nor whether postal votes were included.",
			},
		},
		{
			name: "1996 postal votes inside polling districts",
			expected: "reading",
			note: {
				kind: "reading",
				de: "Die Briefwahlstimmen sind in den einzelnen Wahlbezirken mitgezählt.",
				en: "Postal votes are included inside each polling district.",
			},
		},
		{
			name: "withheld turnout/comparisons caveat",
			expected: "reading",
			note: {
				kind: "reading",
				de: "Bei mindestens einem Wahlbezirk gibt die amtliche Quelldatei nicht an, ob Briefwahlstimmen enthalten sind. Wahlbeteiligung, ein gesondertes Urnenergebnis und Vergleiche mit anderen Wahlen werden daher nicht ausgewiesen.",
				en: "For at least one polling district the official source file does not state whether postal votes are included. Overall turnout, a separate ballot-box result, and comparisons with other elections are therefore withheld.",
			},
		},
		{
			name: "Bundeswahlleiterin source file coverage",
			expected: "provenance",
			note: {
				kind: "provenance",
				de: "Die Datei der Bundeswahlleiterin zur Bundestagswahl 1980 enthält nur das Gemeindeergebnis; Ergebnisse nach Wahlbezirken sind nicht veröffentlicht. Eine zweite amtliche Datei zum Abgleich liegt für diese Wahl nicht vor.",
				en: "The 1980 file of Die Bundeswahlleiterin provides the municipality total only; polling-district figures are not published. No second official file is available for cross-checking this election.",
			},
		},
		{
			name: "municipal seats-only printed report",
			expected: "provenance",
			note: {
				kind: "provenance",
				de: "Der gedruckte Statistische Bericht zur Kommunalwahl 1986 weist nur die Sitzverteilung aus; amtliche Stimmenzahlen sind in diesem Statistischen Bericht nicht ausgewiesen.",
				en: "The printed 1986 municipal election statistical report publishes council seats only; vote counts are not printed in this statistical report.",
			},
		},
	];

	for (const tc of cases) {
		const de = partitionElectionNotes({ notes: [tc.note] }, "de");
		const en = partitionElectionNotes({ notes: [tc.note] }, "en");
		const deGroup = de.provenanceNotes.length === 1 ? "provenance" : "reading";
		const enGroup = en.provenanceNotes.length === 1 ? "provenance" : "reading";
		assert.equal(deGroup, enGroup, `${tc.name}: DE (${deGroup}) and EN (${enGroup}) must land in the same group`);
		assert.equal(deGroup, tc.expected, `${tc.name}: expected ${tc.expected}, got ${deGroup}`);
	}
});

test("source-publishers: www-normalization, direct-votes index, and municipalityHost prevent 'Amtliche Stelle' fallbacks", async () => {
	const catalogue = await loadFixtureJson("../039990001001.json");
	const directVotes = await loadFixtureJson("direct-votes.json");
	const idx = buildReleasePublisherIndex(
		[
			{
				publisher: "Statistisches Landesamt Beispiel",
				official_url: "https://www.stat.example.org/berichte/2024.pdf",
				sha256: "abc",
				channel: "official",
			},
		],
		{ directVotes, locale: "de" },
	);

	// Bare host matches www.-prefixed source in publisherIndex
	assert.equal(
		resolveSourcePublisher({
			url: "https://stat.example.org/other.pdf",
			municipality: "Erlenhagen",
			locale: "de",
			publisherIndex: idx,
		}),
		"Statistisches Landesamt Beispiel",
	);
	// Direct-votes host indexed from source_title resolves even without repeating sourceTitle
	assert.equal(
		resolveSourcePublisher({
			url: "https://land.example.org/demokratie/extra",
			municipality: "Erlenhagen",
			locale: "de",
			publisherIndex: idx,
		}),
		"Land Beispiel-Nord",
	);
	// All direct-votes sources in fixture resolve to named publishers, never "Amtliche Stelle"
	const dvVm = buildDirectVotesViewModel(directVotes, catalogue, "de");
	const dvSum = buildDirectVotesSourceSummary(directVotes, dvVm, "de", idx, "erlenhagen.example");
	assert.equal(dvSum.sourcePublishers.includes("Amtliche Stelle"), false);
});

test("every findings copy key has a dot-access outside comments, and no dead bar CSS remains", async () => {
	async function collectSrc(dir, out = []) {
		for (const entry of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) await collectSrc(full, out);
			else if (/\.(ts|svelte|astro)$/.test(entry.name)) out.push(full);
		}
		return out;
	}
	const stripComments = (text) =>
		text
			.replace(/\/\*[\s\S]*?\*\//g, "")
			.replace(/<!--[\s\S]*?-->/g, "")
			.replace(/(^|[^:])\/\/.*$/gm, "$1");
	const srcFiles = await collectSrc(path.join(pkgRoot, "src"));
	const consumerContents = (
		await Promise.all(
			srcFiles
				.filter((f) => !f.includes(`${path.sep}copy${path.sep}findings-`))
				.map(async (f) => stripComments(await readFile(f, "utf8"))),
		)
	).join("\n");

	const unusedKeys = [];
	for (const group of ["basis", "tiles", "sentences", "rows"]) {
		for (const key of Object.keys(findingsDe[group])) {
			if (!new RegExp(`\\.${key}\\b`).test(consumerContents)) unusedKeys.push(`${group}.${key}`);
		}
	}
	assert.deepEqual(unusedKeys, [], `Unused findings copy keys (no .key access): ${unusedKeys.join(", ")}`);

	const globalCss = await readFile(path.join(pkgRoot, "src/styles/global.css"), "utf8");
	assert.doesNotMatch(
		globalCss,
		/\.bar-(?:mark|fill|track-wrap)\b/,
		"global.css still styles deleted ResultBars classes",
	);
});

test("quietElectionNotes keeps one sentence in sight and folds the rest", () => {
	const note = (de, en = de, kind = "reading") => ({ kind, de, en });
	const quiet = (notes, basisVisible = false) =>
		quietElectionNotes(partitionElectionNotes({ notes }, "de"), basisVisible);

	const two = note("Anteil der Gemeinde am 8. Mai. Die Sitze werden im Kreis vergeben.");
	const split = quiet([two]);
	assert.equal(split.visible.text, "Anteil der Gemeinde am 8. Mai.");
	assert.deepEqual(
		split.folded.map((n) => n.text),
		[two.de],
		"what the sentence leaves out stays readable in full",
	);

	const one = note("Bis 1996 hatte man eine Stimme.");
	assert.equal(quiet([one]).visible.text, one.de);
	assert.equal(quiet([one]).folded.length, 0);
	assert.equal(quiet([one, two]).folded.length, 1);

	const withBasisNotice = quiet([one, two], true);
	assert.equal(withBasisNotice.visible, null);
	assert.equal(withBasisNotice.folded.length, 2);
	assert.equal(quiet([]).visible, null);
});

test("a missing publication that changes the reading is no provenance", () => {
	const text =
		"Die Briefwahlergebnisse dieser Wahl sind nicht veröffentlicht; alle Anteile gelten nur für das Wahllokal.";
	const { readingNotes } = partitionElectionNotes({ notes: [{ kind: "reading", de: text, en: text }] }, "de");
	assert.equal(readingNotes.length, 1);
});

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
