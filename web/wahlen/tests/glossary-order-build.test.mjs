// Glossary terms on the built site: the first use of each term in running text
// carries the link, in document order.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { auditBuiltSiteGlossaryOrder, extractRunningTextWithTermMarkers } from "./helpers/glossary-audit.mjs";

test("M1/M2: every glossary phrase in running text inside <main> is linked on its first use in document order", async () => {
	const distDir = ensureFixtureDist();
	const errors = await auditBuiltSiteGlossaryOrder(distDir);
	assert.deepEqual(errors, [], `Found document-order glossary violations in running text:\n${errors.join("\n")}`);

	// Spot-check key pages explicitly named in review_1 M2.
	const wahlenHtml = await readFile(path.join(distDir, "wahlen/index.html"), "utf8");
	assert.match(wahlenHtml, /data-term="stichwahl"/, "/wahlen/ must link Stichwahl in gap notes");

	const btwHtml = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	for (const id of ["prozentpunkte", "wahlberechtigte", "wahlbezirk", "uebrige"]) {
		assert.match(btwHtml, new RegExp(`data-term="${id}"`), `/wahl/bundestagswahl-2025/ must link ${id}`);
	}

	// L2 (Review 1): the basis line beneath the contest heading must not repeat the contest name.
	for (const [rel, headingText] of [
		["wahl/bundestagswahl-2025/index.html", "Zweitstimme"],
		["en/election/bundestagswahl-2025/index.html", "Second vote"],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const basisNote = html.match(/<p[^>]*class="[^"]*\bbasis-note\b[^"]*"[^>]*>[\s\S]*?<\/p>/)?.[0] ?? "";
		assert.ok(basisNote.length > 0, `${rel}: missing .basis-note`);
		assert.equal(
			basisNote.includes(headingText),
			false,
			`${rel}: .basis-note must not repeat the contest heading "${headingText}"`,
		);
	}

	const dvHtml = await readFile(path.join(distDir, "abstimmungen/index.html"), "utf8");
	for (const id of ["quorum", "gueltige-stimmen"]) {
		assert.match(dvHtml, new RegExp(`data-term="${id}"`), `/abstimmungen/ must link ${id}`);
	}

	// M1 (Review 1): assert the gains/losses block in DE and EN links prozentpunkte
	// on first use and is not preceded by an unlinked Pp./pp in running text.
	for (const [rel, unitRe] of [
		["wahl/bundestagswahl-2025/index.html", /\bPp\./],
		["en/election/bundestagswahl-2025/index.html", /\bpp\b/],
	]) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const main = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
		const changesBlock = main.match(/data-election-changes[\s\S]*?<\/article>/)?.[0] ?? "";
		assert.ok(changesBlock.length > 0, `${rel}: missing data-election-changes`);
		assert.match(
			changesBlock,
			/data-term="prozentpunkte"/,
			`${rel}: gains/losses block must link data-term="prozentpunkte"`,
		);
		const stream = extractRunningTextWithTermMarkers(main);
		const markerIdx = stream.indexOf("\uE000TERM:prozentpunkte\uE001");
		assert.ok(markerIdx >= 0, `${rel}: missing prozentpunkte term marker in running text`);
		const beforeMarker = stream.slice(0, markerIdx);
		assert.doesNotMatch(beforeMarker, unitRe, `${rel}: unlinked Pp./pp appeared before data-term="prozentpunkte"`);
	}
});
