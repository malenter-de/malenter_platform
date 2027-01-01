// Unit tests for glossary invariants (<= 25 terms, one sentence each, stable IDs)
// and first-use-per-page term annotation in DE and EN.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";

const copyDir = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src/copy");

import { annotateTextWithTerms, claimTermPopover, createPageTermTracker, TERM_PHRASES } from "../src/lib/terms.ts";

const GLOSSARY_DE = copy.de.glossary;
const GLOSSARY_EN = copy.en.glossary;

function sentenceCount(text) {
	// Exclude common German abbreviations like "z. B." or "ca." before splitting on sentence terminators.
	const cleaned = text.replace(/\b(?:z\.\s*B\.|u\.\s*a\.|ca\.|Nr\.)/g, "abbr");
	const parts = cleaned
		.trim()
		.split(/[.!?]+(?:\s+|$)/)
		.filter((s) => s.trim().length > 0);
	return parts.length;
}

test("glossary holds at most 25 terms with matching stable IDs and one-sentence definitions in DE and EN", () => {
	assert.ok(GLOSSARY_DE.terms.length > 0 && GLOSSARY_DE.terms.length <= 25, `DE has ${GLOSSARY_DE.terms.length} terms`);
	assert.ok(GLOSSARY_EN.terms.length > 0 && GLOSSARY_EN.terms.length <= 25, `EN has ${GLOSSARY_EN.terms.length} terms`);

	const deIds = GLOSSARY_DE.terms.map((t) => t.id);
	const enIds = GLOSSARY_EN.terms.map((t) => t.id);
	assert.equal(new Set(deIds).size, deIds.length, "Duplicate IDs in DE glossary");
	assert.equal(new Set(enIds).size, enIds.length, "Duplicate IDs in EN glossary");
	assert.deepEqual([...deIds].sort(), [...enIds].sort(), "DE and EN glossaries must define the exact same term IDs");

	for (const [locale, list] of [
		["de", GLOSSARY_DE.terms],
		["en", GLOSSARY_EN.terms],
	]) {
		for (const entry of list) {
			assert.match(entry.id, /^[a-z0-9]+(?:-[a-z0-9]+)*$/, `${locale}:${entry.id}: anchor id must be kebab-case`);
			assert.ok(entry.term.trim().length > 0, `${locale}:${entry.id}: empty term`);
			assert.ok(entry.definition.trim().endsWith("."), `${locale}:${entry.id}: definition must end with a full stop`);
			assert.equal(
				sentenceCount(entry.definition),
				1,
				`${locale}:${entry.id}: definition must be a single sentence, got: "${entry.definition}"`,
			);
		}
	}
});

test("L2: TERM_PHRASES covers every glossary ID in both locales and orders longer phrases first", () => {
	const validIds = new Set(GLOSSARY_DE.terms.map((t) => t.id));
	for (const locale of ["de", "en"]) {
		const phrases = TERM_PHRASES[locale];
		assert.ok(phrases.length > 0);
		const coveredIds = new Set(phrases.map((p) => p.termId));
		for (const id of validIds) {
			assert.ok(coveredIds.has(id), `${locale}: glossary term "${id}" has no phrase in TERM_PHRASES.${locale}`);
		}
		for (let i = 0; i < phrases.length; i += 1) {
			assert.ok(validIds.has(phrases[i].termId), `${locale}: unknown termId ${phrases[i].termId}`);
			const lowerI = phrases[i].phrase.toLowerCase();
			for (let j = i + 1; j < phrases.length; j += 1) {
				const lowerJ = phrases[j].phrase.toLowerCase();
				assert.equal(
					lowerJ.includes(lowerI),
					false,
					`${locale}: shorter phrase "${phrases[i].phrase}" appears before longer "${phrases[j].phrase}"`,
				);
			}
		}
	}
});

test("annotateTextWithTerms links each term on its first use only, prefers longer phrases, and preserves exact text", () => {
	const deTracker = createPageTermTracker("de", "test-de");
	const deInput =
		"Im Briefwahlbezirk zählen Briefwahlstimmen gesondert; ein weiterer Briefwahlbezirk folgt und ein Wahlbezirk liegt im Ort.";
	const deSegments = annotateTextWithTerms(deInput, deTracker);

	const reconstructedDe = deSegments
		.map((s) => (s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`))
		.join("");
	assert.equal(reconstructedDe, deInput);

	const deTerms = deSegments.filter((s) => s.kind === "term").map((s) => s.term);
	assert.deepEqual(
		deTerms.map((t) => [t.termId, t.label]),
		[
			["briefwahlbezirk", "Briefwahlbezirk"],
			["briefwahl", "Briefwahlstimmen"],
			["wahlbezirk", "Wahlbezirk"],
		],
	);
	assert.equal(deTerms[0].href, "/glossar/#briefwahlbezirk");

	// A second call on the same page tracker must not re-link already seen terms.
	const secondCall = annotateTextWithTerms("Noch einmal Briefwahlbezirk und Wahlschein.", deTracker);
	const secondTerms = secondCall.filter((s) => s.kind === "term").map((s) => s.term.termId);
	assert.deepEqual(secondTerms, ["wahlschein"]);

	// English matching respects word boundaries and links to /en/glossary/#<id>.
	const enTracker = createPageTermTracker("en", "test-en");
	const enInput = "Each polling district reports its ballot-box result; a second polling district is not linked again.";
	const enSegments = annotateTextWithTerms(enInput, enTracker);
	const reconstructedEn = enSegments
		.map((s) => (s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`))
		.join("");
	assert.equal(reconstructedEn, enInput);
	const enTerms = enSegments.filter((s) => s.kind === "term").map((s) => s.term);
	assert.deepEqual(
		enTerms.map((t) => [t.termId, t.href]),
		[
			["wahlbezirk", "/en/glossary/#wahlbezirk"],
			["urnenergebnis", "/en/glossary/#urnenergebnis"],
		],
	);

	// Direct claimTermPopover returns null once a term has been claimed.
	assert.equal(claimTermPopover("wahlbezirk", "polling district", enTracker), null);

	// L2: English "Other" links as uebrige only when capitalised, never lowercase "other".
	const otherTracker = createPageTermTracker("en", "test-other");
	const otherSegs = annotateTextWithTerms(
		"In other elections, options below 5.0% fold under “Other” by one rule.",
		otherTracker,
	);
	const otherTerms = otherSegs.filter((s) => s.kind === "term").map((s) => [s.term.termId, s.term.label]);
	assert.deepEqual(otherTerms, [["uebrige", "Other"]]);
});

test("L1: annotateTextWithTerms keeps a following NBSP token attached to the term segment", () => {
	const tracker = createPageTermTracker("de", "test-nbsp");
	const input = "Wahlbezirk\u00A01 und Wahlbezirke\u00A03, 4";
	const segments = annotateTextWithTerms(input, tracker);

	const reconstructed = segments
		.map((s) => (s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`))
		.join("");
	assert.equal(reconstructed, input);
	assert.equal(segments[0]?.kind, "term");
	assert.equal(segments[0]?.keepAfter, "\u00A01");
	assert.equal(segments[1]?.kind, "text");
	assert.equal(segments[1]?.value, " und Wahlbezirke\u00A03, 4");
});

test("M1: annotateTextWithTerms links Pp. (DE) and pp (EN) to prozentpunkte and keeps preceding NBSP number", () => {
	const deTracker = createPageTermTracker("de", "test-pp-de");
	const deInput = "+5,0\u00A0Pp. · +487 Stimmen";
	const deSegs = annotateTextWithTerms(deInput, deTracker);
	const deRecon = deSegs
		.map((s) => (s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`))
		.join("");
	assert.equal(deRecon, deInput);
	const deTerm = deSegs.find((s) => s.kind === "term");
	assert.ok(deTerm, "DE: expected Pp. to produce a term segment");
	assert.equal(deTerm.term.termId, "prozentpunkte");
	assert.equal(deTerm.term.label, "Pp.");
	assert.equal(deTerm.keepBefore, "+5,0\u00A0");

	const enTracker = createPageTermTracker("en", "test-pp-en");
	const enInput = "+5.0\u00A0pp · +487 votes";
	const enSegs = annotateTextWithTerms(enInput, enTracker);
	const enRecon = enSegs
		.map((s) => (s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`))
		.join("");
	assert.equal(enRecon, enInput);
	const enTerm = enSegs.find((s) => s.kind === "term");
	assert.ok(enTerm, "EN: expected pp to produce a term segment");
	assert.equal(enTerm.term.termId, "prozentpunkte");
	assert.equal(enTerm.term.label, "pp");
	assert.equal(enTerm.keepBefore, "+5.0\u00A0");
});

test("annotateTextWithTerms keeps adjoining punctuation on the line of the term", () => {
	for (const [input, prefix, suffix] of [
		["Sie stehen unter „Übrige“ zusammen.", "„", "“"],
		["Anteil (Briefwahl) in Prozent", "(", ")"],
		["Eine Stichwahl, dann Ruhe.", undefined, ","],
		["Der Wahlbezirk\u00A01, sonst nichts", undefined, "\u00A01,"],
	]) {
		const segments = annotateTextWithTerms(input, createPageTermTracker("de", "test-punct"));
		const term = segments.find((s) => s.kind === "term");
		assert.ok(term, input);
		assert.equal(term.keepBefore, prefix, input);
		assert.equal(term.keepAfter, suffix, input);
		const text = segments.map((s) =>
			s.kind === "text" ? s.value : `${s.keepBefore ?? ""}${s.term.label}${s.keepAfter ?? ""}`,
		);
		assert.equal(text.join(""), input);
	}
});

test("copy claims no completeness the page does not show", () => {
	assert.doesNotMatch(copy.de.data.apiEndpointsHeading, /^Alle eingefrorenen/);
	assert.doesNotMatch(copy.en.data.apiEndpointsHeading, /^All frozen/);
	assert.doesNotMatch(JSON.stringify(copy.de.method.rounding.paragraphs), /Kein Prozentanteil/);
	assert.doesNotMatch(JSON.stringify(copy.en.method.rounding.paragraphs), /No percentage share ever/);
});

test("package copy names no regional statistical office or state election portal", async () => {
	// Municipality, place, county and state names are enforced across all general code
	// by the gate's Area Names stage in scripts/project_checks.py.
	const forbidden = /\b(?:Statistikamt Nord|wahlen-sh\.de)\b/i;
	const entries = (await readdir(copyDir)).filter((f) => f.endsWith(".ts")).sort();
	assert.ok(entries.length >= 6);
	for (const file of entries) {
		const raw = await readFile(path.join(copyDir, file), "utf8");
		const match = raw.match(forbidden);
		assert.equal(match, null, `src/copy/${file}: forbidden regional publisher name "${match?.[0]}"`);
	}
});
