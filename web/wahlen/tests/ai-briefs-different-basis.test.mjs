// Unit tests for AI briefs when a without_postal election carries reference shares
// with points: null and a counting-basis reason.

import assert from "node:assert/strict";
import { test } from "node:test";
import { copy } from "../src/copy/index.ts";
import { renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { withoutRepeatedSentences } from "../src/lib/counting-basis.ts";
import { loadFixtureInputs, parseFirstTable, splitH2Sections, splitH3Sections } from "./helpers/ai-briefs-fixture.mjs";

test("AI briefs show official reference shares without a difference when counting bases differ", async () => {
	const inputs = await loadFixtureInputs();
	const eu = structuredClone(inputs.detailsBySlug.get("europawahl-2024"));
	const c = eu.result[0];
	assert.equal(c.turnout.basis, "without_postal");

	const basisReason = {
		de: "In diesem Gebiet wird ohne Briefwahl gezählt, im Vergleichsgebiet mit Briefwahl.",
		en: "This area counts without postal votes; the comparison area includes postal votes.",
	};
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; in the larger-area comparison their votes are counted together as CDU/CSU.",
	};
	const scopeReason = {
		de: `Das Vergleichsgebiet umfasst das frühere Bundesgebiet ohne Berlin. ${allianceReason.de}`,
		en: `The comparison area covers the former West German federal territory excluding Berlin. ${allianceReason.en}`,
	};

	const refOptions = c.options.map((o) =>
		o.party_key === "cdu"
			? { party_key: null, alliance_key: "cdu-csu", printed_short: "CDU/CSU", votes: 4490, share_percent: 44.9 }
			: {
					party_key: o.party_key,
					alliance_key: null,
					printed_short: o.printed_short ?? o.printed_name,
					votes: 4580,
					share_percent: 45.8,
				},
	);
	eu.references = [
		{
			area: {
				level: "country",
				key: "000000000000",
				name: { de: "Bundesgebiet ohne Berlin", en: "Federal territory excluding Berlin" },
			},
			result: [{ kind: c.kind, turnout: { ...c.turnout, basis: "all", turnout_percent: 91.1 }, options: refOptions }],
			ballot_box_result: [],
			reason: scopeReason,
			source_id: "bwl-kerg",
		},
	];
	for (const o of c.options) {
		if (o.party_key === "cdu") {
			o.against = [
				{
					area_key: "000000000000",
					name: "CDU/CSU",
					share_percent: 44.9,
					points: null,
					reason: { de: `${basisReason.de} ${allianceReason.de}`, en: `${basisReason.en} ${allianceReason.en}` },
				},
			];
		} else {
			o.against = [
				{
					area_key: "000000000000",
					name: o.printed_short ?? o.printed_name,
					share_percent: 45.8,
					points: null,
					reason: basisReason,
				},
			];
		}
	}
	inputs.detailsBySlug.set("europawahl-2024", eu);

	const pair = renderCompactBriefsPair(inputs);
	for (const [locale, expectedCduCell, sameBasisPhrase] of [
		["de", "44,9 % (CDU/CSU)", "auf derselben Zählgrundlage"],
		["en", "44.9% (CDU/CSU)", "on the same counting basis"],
	]) {
		const euText = pair[locale].find((f) => f.topic === "kind:european" && !f.isIndex).text;
		const euSec = splitH2Sections(euText).find((s) => s.heading.includes("2024"));
		const sub = splitH3Sections(euSec.lines)[0];
		const table = parseFirstTable(sub.lines);
		const cduIdx = c.options.findIndex((o) => o.party_key === "cdu");
		assert.equal(table.rows[cduIdx][3], expectedCduCell, `${locale}: expected official CDU/CSU share`);
		assert.equal(euText.includes(sameBasisPhrase), false, `${locale}: must not claim same counting basis`);
		assert.equal(euText.includes("91,1") || euText.includes("91.1"), false, `${locale}: must not mix ref turnout`);
		assert.ok(euText.includes(basisReason[locale]), `${locale}: different-basis reason missing from kind brief`);
		assert.ok(euText.includes("CDU/CSU"), `${locale}: CDU/CSU note missing from kind brief`);
		// The portal's column note beside the reason must not repeat the postal/counting-basis reason.
		const colLine = euSec.lines.find((line) => /^(?:Spalte|Column) /.test(line));
		assert.ok(colLine, `${locale}: expected reference column note line`);
		assert.doesNotMatch(
			colLine,
			/Briefwahl|Zählgrundlage|postal|counting basis/i,
			`${locale}: portal sentence beside different-basis reason must not repeat it: ${colLine}`,
		);

		const turnoutText = pair[locale].find((f) => f.topic === "turnout" && !f.isIndex).text;
		assert.ok(
			turnoutText.includes(basisReason[locale]),
			`${locale}: different-basis reason missing from turnout brief`,
		);
		// L1: the turnout brief must not repeat "without postal votes" right beside the different-basis reason.
		const repeatedWithheld = locale === "de" ? "enthält keine Briefwahlstimmen" : "does not include postal votes";
		assert.equal(
			turnoutText.includes(repeatedWithheld),
			false,
			`${locale}: turnout brief repeated "${repeatedWithheld}" beside "${basisReason[locale]}"`,
		);
	}
});

test("The method notes name the share that stands beside a result without postal votes", () => {
	for (const [locale, share, denied] of [
		["de", /nur dessen Anteil, kein Unterschied/, /unterbleibt|irreführend/],
		["en", /only the share of that result is shown/, /omitted|mislead/],
	]) {
		const { methodWithoutPostalNote, methodUnresolvedWithoutPostalNote } = copy[locale].election;
		for (const note of [methodWithoutPostalNote, methodUnresolvedWithoutPostalNote]) {
			assert.match(note, share);
			assert.doesNotMatch(note, denied);
		}
	}
});

test("Sentences already printed are left out, a text printed in full stays whole", () => {
	assert.equal(withoutRepeatedSentences("Eins gilt. Zwei gilt.", "Zwei gilt."), "Eins gilt.");
	assert.equal(withoutRepeatedSentences("Eins gilt.", "Eins gilt. Zwei gilt."), "Eins gilt.");
	assert.equal(withoutRepeatedSentences("Eins gilt. Zwei gilt.", ""), "Eins gilt. Zwei gilt.");
});
