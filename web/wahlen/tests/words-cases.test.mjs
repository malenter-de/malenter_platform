// Every German sentence puts a declared word in the case it needs, whatever
// the word's gender (see helpers/german-cases.mjs for how that is seen).

import assert from "node:assert/strict";
import { test } from "node:test";
import { buildCopy } from "../src/copy/index.ts";
import { DEFAULT_WORDS } from "../src/lib/words.ts";
import { caseWords, wrongCases } from "./helpers/german-cases.mjs";

const all = (article) => ({ muni: article, rat: article, mit: article, teil: article });

function strings(value, key) {
	if (typeof value === "string") return [[key, value]];
	if (value === null || typeof value !== "object") return [];
	return Object.entries(value).flatMap(([name, inner]) => strings(inner, `${key}.${name}`));
}

test("the check finds an article or a form in the wrong case", () => {
	const genders = { muni: "die", rat: "der", mit: "das", teil: "der" };
	for (const phrase of [
		"Aktuelle Zusammensetzung der Qratnom",
		"Vorsitz der Qratnom",
		"Verlauf der Qteilnom",
		"das gewählte Parlament die Qmuninom",
		"Vergleich mit die Qmuninom",
		"Vergleich mit der Qmuninom",
		"Ergebnis für der Qmunidat",
		"Ergebnis für die Qmuninom",
		"Unabhängig von die Qmuniakk",
		"für dem Qratdat",
		"im Wählerverzeichnis seiner Qteilnom",
		"im Qratnom",
		"des Qratnom",
		"im ganzen Qmunidat",
		"der laufenden Qratgen",
		"nach Qmuninom",
		"Ergebnisse Qmunigen",
		"in den Qteilplu",
		"die Qteildpl",
	]) {
		assert.equal(wrongCases(phrase, genders).length, 1, `not found: ${phrase}`);
	}
	for (const phrase of [
		"Aktuelle Zusammensetzung des Qratgen",
		"Vergleich mit der Qmunidat",
		"Ergebnis für die Qmuniakk",
		"Stimmen der ganzen Qmunigen",
		"Der Qratnom entscheidet, wenn die Qmuninom wählt.",
		"das Gebiet, für das der Qratnom entscheidet",
		"Verlauf eines einzelnen Qteilgen",
		"in Qteildpl und im laufenden Qratdat",
		"Keine früheren Qratplu",
	]) {
		assert.deepEqual(wrongCases(phrase, genders), [], phrase);
	}
});

for (const article of ["der", "die", "das"]) {
	test(`the copy puts every declared ${article}-word in the case its sentence needs`, () => {
		const genders = all(article);
		const copy = buildCopy({ ...DEFAULT_WORDS, de: caseWords(genders) });
		const texts = strings(copy.de, "copy.de");
		const used = texts.filter(([, text]) => /Q(?:muni|rat|mit|teil)/.test(text));
		assert.ok(used.length > 60, `only ${used.length} sentences hold a declared word`);
		const errors = texts.flatMap(([key, text]) => wrongCases(text, genders).map((error) => `${key}: ${error}`));
		assert.deepEqual(errors, []);
	});
}
