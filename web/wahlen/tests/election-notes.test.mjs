// Unit tests for kind-based election note classification in election-notes.ts:
// verifies that partitionElectionNotes, extractElectionNotes, hasSummedValidVotes,
// and quietElectionNotes follow the explicit API `kind` field rather than matching
// words or sentences in note prose.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	extractElectionNotes,
	hasSummedValidVotes,
	partitionElectionNotes,
	quietElectionNotes,
} from "../src/lib/election-notes.ts";

test("partitionElectionNotes follows note.kind even when wording suggests another group", () => {
	const detail = {
		notes: [
			{
				kind: "provenance",
				de: "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Dieses Ergebnis zeigt den Anteil der Gemeinde.",
				en: "Until 1996 voters had one vote, since 2000 two. This result shows the municipality share.",
			},
			{
				kind: "reading",
				de: "Aus dem gedruckten Statistischen Bericht B VII 5/5 liegt nur das Gemeindeergebnis vor.",
				en: "The printed statistical report B VII 5/5 provides the municipality total only.",
			},
			{
				kind: "valid_votes_summed",
				de: "Zähler aus Wahlvorschlägen.",
				en: "Denominator built from options.",
			},
		],
	};

	for (const locale of ["de", "en"]) {
		const { readingNotes, provenanceNotes } = partitionElectionNotes(detail, locale);
		assert.equal(provenanceNotes.length, 1, `${locale}: kind='provenance' must land in provenanceNotes`);
		assert.equal(provenanceNotes[0].kind, "provenance");
		assert.equal(readingNotes.length, 2, `${locale}: 'reading' and 'valid_votes_summed' stay in readingNotes`);
		assert.deepEqual(
			readingNotes.map((n) => n.kind),
			["reading", "valid_votes_summed"],
		);
	}
});

test("hasSummedValidVotes and extractElectionNotes follow kind='valid_votes_summed' rather than sentence matching", () => {
	const summedWithShortText = {
		notes: [{ kind: "valid_votes_summed", de: "Kurzer Hinweis.", en: "Short note." }],
	};
	assert.equal(hasSummedValidVotes(summedWithShortText), true);
	assert.equal(extractElectionNotes(summedWithShortText, "de")[0].isValidSummed, true);
	assert.equal(extractElectionNotes(summedWithShortText, "en")[0].isValidSummed, true);

	const proseOnlyReading = {
		notes: [
			{
				kind: "reading",
				de: "Die gültigen Stimmen sind die Summe der ausgezählten Wahlvorschläge.",
				en: "The valid-vote figure is the sum of the reported options.",
			},
		],
	};
	assert.equal(hasSummedValidVotes(proseOnlyReading), false);
	assert.equal(extractElectionNotes(proseOnlyReading, "de")[0].isValidSummed, false);
	assert.equal(extractElectionNotes(proseOnlyReading, "en")[0].isValidSummed, false);
});

test("quietElectionNotes keeps provenance notes folded regardless of sentence count", () => {
	const grouped = partitionElectionNotes(
		{
			notes: [
				{ kind: "provenance", de: "Nur ein Satz zur Quelle.", en: "One provenance sentence." },
				{ kind: "reading", de: "Erster Lesehinweis.", en: "First reading note." },
			],
		},
		"de",
	);
	const quiet = quietElectionNotes(grouped, false);
	assert.equal(quiet.visible?.text, "Erster Lesehinweis.");
	assert.equal(quiet.visible?.kind, "reading");
	assert.deepEqual(
		quiet.folded.map((n) => ({ kind: n.kind, text: n.text })),
		[{ kind: "provenance", text: "Nur ein Satz zur Quelle." }],
	);
});
