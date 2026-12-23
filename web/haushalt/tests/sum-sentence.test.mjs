import assert from "node:assert/strict";
import { test } from "node:test";
import { sumSentence as sumSentenceRaw } from "../src/lib/sum-sentence.ts";

const sumSentence = (...args) => sumSentenceRaw(...args).replaceAll(/[\u00a0\u202f]/g, " ");

test("sumSentence says the rows add up only when they do", () => {
	assert.match(sumSentence([100, 200], 300, "de"), /genau 300 €; die Zeilen ergeben zusammen diesen Betrag/);
	assert.equal(sumSentence([100, 201], 300, "de"), "(genau 300 €; die gerundeten Zeilen weichen davon um 1 € ab).");
	assert.equal(sumSentence([100, 201], 300, "en"), "(exact €300; the rounded rows differ from it by €1).");
	assert.equal(
		sumSentence([100, 250], 300, "de"),
		"(genau 300 €; die aufgeführten Zeilen ergeben zusammen 350 €).",
		"more than one euro per row is no rounding",
	);
});
