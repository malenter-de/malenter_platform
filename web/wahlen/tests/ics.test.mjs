// Unit tests for RFC 5545 iCalendar (.ics) generation (Requirement 3):
// fixed-only filtering, all-day events, stable UID, deterministic DTSTAMP from
// release.released_at, RFC 5545 text escaping, UTF-8 75-octet line folding,
// CRLF line endings, and valid empty calendar when no election day is fixed.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildComingIcs, escapeIcsText, foldIcsLine } from "../src/lib/ics.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
const UTF8 = new TextEncoder();

function unfoldIcs(ics) {
	return ics.replace(/\r\n /g, "");
}

test("escapeIcsText escapes backslash, semicolon, comma and newlines per RFC 5545", () => {
	assert.equal(escapeIcsText("A\\B; C, D\r\nE\nF"), "A\\\\B\\; C\\, D\\nE\\nF");
});

test("foldIcsLine folds lines at <= 75 UTF-8 octets without splitting multibyte code points", () => {
	const longUmlauts = `SUMMARY:${"Übung, Prüfung; Äpfel & Öl ".repeat(6)}`;
	const folded = foldIcsLine(longUmlauts);
	const physicalLines = folded.split("\r\n");
	assert.ok(physicalLines.length >= 3, "Long line must fold across multiple physical lines");
	for (const [idx, line] of physicalLines.entries()) {
		const octets = UTF8.encode(line).length;
		assert.ok(octets <= 75, `Folded line ${idx} exceeds 75 octets (${octets}): ${line}`);
		if (idx > 0) assert.ok(line.startsWith(" "), `Continuation line ${idx} must start with SPACE`);
	}
	assert.equal(unfoldIcs(folded), longUmlauts, "Unfolding must restore exact UTF-8 text without corruption");
});

test("buildComingIcs emits only fixed all-day entries, CRLF, <= 75 octets, stable UID, and release DTSTAMP", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001/coming.json"), "utf8"));

	const icsDe1 = buildComingIcs({
		coming,
		locale: "de",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/termine/",
	});
	const icsDe2 = buildComingIcs({
		coming,
		locale: "de",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/termine/",
	});
	const icsEn = buildComingIcs({
		coming,
		locale: "en",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/en/dates/",
	});

	// Byte-for-byte deterministic for one release.
	assert.equal(icsDe1, icsDe2);

	for (const [label, ics] of [
		["de", icsDe1],
		["en", icsEn],
	]) {
		assert.ok(ics.endsWith("\r\n"), `${label}: must end with CRLF`);
		assert.equal(ics.replaceAll("\r\n", "").includes("\n"), false, `${label}: bare LF forbidden`);
		assert.equal(ics.replaceAll("\r\n", "").includes("\r"), false, `${label}: bare CR forbidden`);

		const lines = ics.split("\r\n").slice(0, -1);
		for (const line of lines) {
			assert.ok(UTF8.encode(line).length <= 75, `${label}: line exceeds 75 octets: ${line}`);
		}

		const unfolded = unfoldIcs(ics);
		const eventCount = [...unfolded.matchAll(/^BEGIN:VEVENT$/gm)].length;
		assert.equal(eventCount, 1, `${label}: only fixed entry may appear in VEVENTs`);
		assert.match(unfolded, /^UID:state-2027-04-18@wahlen\.erlenhagen\.example$/m);
		assert.match(unfolded, /^DTSTAMP:20260301T100000Z$/m);
		assert.match(unfolded, /^DTSTART;VALUE=DATE:20270418$/m);
		assert.match(unfolded, /^DURATION:P1D$/m);
		assert.match(unfolded, /https:\/\/wahlen\.example\.org\/termine\/ltw-2027/);
		// Non-fixed entries must never appear.
		assert.doesNotMatch(unfolded, /Bürgermeisterwahl|Mayoral election|Bundestagswahl|Federal election/);
	}

	// Escaped comma, semicolon, and preserved umlaut in SUMMARY.
	const unfoldedDe = unfoldIcs(icsDe1);
	assert.match(unfoldedDe, /^SUMMARY:Landtagswahl\\, 1\. Wahlgang\\; Prüfung Süd$/m);
	assert.match(unfoldedDe, /^URL:https:\/\/wahlen\.erlenhagen\.example\/termine\/$/m);

	const unfoldedEn = unfoldIcs(icsEn);
	assert.match(unfoldedEn, /^SUMMARY:State election\\, 1st ballot\\; Süd review$/m);
	assert.match(unfoldedEn, /^URL:https:\/\/wahlen\.erlenhagen\.example\/en\/dates\/$/m);
});

test("buildComingIcs produces a valid empty calendar when no coming election has a fixed day", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001/coming.json"), "utf8"));
	const noFixed = {
		...coming,
		coming: coming.coming.filter((entry) => entry.certainty !== "fixed"),
	};

	const ics = buildComingIcs({
		coming: noFixed,
		locale: "de",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/termine/",
	});

	assert.match(ics, /^BEGIN:VCALENDAR\r\n/);
	assert.match(ics, /\r\nVERSION:2\.0\r\n/);
	assert.match(ics, /\r\nEND:VCALENDAR\r\n$/);
	assert.doesNotMatch(ics, /BEGIN:VEVENT/);
	// RFC 5545 section 3.6 requires at least one component inside VCALENDAR.
	assert.match(ics, /\r\nBEGIN:VTIMEZONE\r\n/);
	assert.match(ics, /\r\nTZID:Etc\/UTC\r\n/);
	assert.match(ics, /\r\nBEGIN:STANDARD\r\n/);
	assert.match(ics, /\r\nDTSTART:19700101T000000\r\n/);
	assert.match(ics, /\r\nTZOFFSETFROM:\+0000\r\n/);
	assert.match(ics, /\r\nTZOFFSETTO:\+0000\r\n/);
	assert.match(ics, /\r\nEND:STANDARD\r\n/);
	assert.match(ics, /\r\nEND:VTIMEZONE\r\n/);
});

test("L3: buildComingIcs labels archived source URLs with the same archive wording as the pages", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001/coming.json"), "utf8"));
	const archivedUrl = "https://web.archive.org/web/20260201000000/https://wahlen.example.org/termine/ltw-2027";
	const withArchive = {
		...coming,
		coming: coming.coming.map((entry, idx) => (idx === 0 ? { ...entry, source_url: archivedUrl } : entry)),
	};

	const deUnfolded = unfoldIcs(
		buildComingIcs({
			coming: withArchive,
			locale: "de",
			siteOrigin: "https://wahlen.erlenhagen.example",
			datesPagePath: "/termine/",
		}),
	);
	assert.match(deUnfolded, /Archivierte amtliche Seite: https:\/\/web\.archive\.org\//);
	assert.doesNotMatch(deUnfolded, /Amtliche Quelle: https:\/\/web\.archive\.org\//);

	const enUnfolded = unfoldIcs(
		buildComingIcs({
			coming: withArchive,
			locale: "en",
			siteOrigin: "https://wahlen.erlenhagen.example",
			datesPagePath: "/en/dates/",
		}),
	);
	assert.match(enUnfolded, /Archived official page: https:\/\/web\.archive\.org\//);
	assert.doesNotMatch(enUnfolded, /Official source: https:\/\/web\.archive\.org\//);
});

test("L4: two fixed entries of the same kind on the same day receive stable distinct UIDs", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, "v1/elections/039990001001/coming.json"), "utf8"));
	const baseFixed = coming.coming.find((entry) => entry.certainty === "fixed");
	const duplicateDay = {
		...coming,
		coming: [
			{
				...baseFixed,
				kind: "municipal_referendum",
				from: "2027-06-13",
				to: "2027-06-13",
				title: { de: "Bürgerentscheid A", en: "Municipal referendum A" },
			},
			{
				...baseFixed,
				kind: "municipal_referendum",
				from: "2027-06-13",
				to: "2027-06-13",
				title: { de: "Bürgerentscheid B", en: "Municipal referendum B" },
			},
		],
	};

	const firstRun = buildComingIcs({
		coming: duplicateDay,
		locale: "de",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/termine/",
	});
	const secondRun = buildComingIcs({
		coming: duplicateDay,
		locale: "de",
		siteOrigin: "https://wahlen.erlenhagen.example",
		datesPagePath: "/termine/",
	});
	assert.equal(firstRun, secondRun, "Same-day UID suffixes must be deterministic across builds");

	const uids = [...unfoldIcs(firstRun).matchAll(/^UID:(.+)$/gm)].map((m) => m[1]);
	assert.deepEqual(uids, [
		"municipal_referendum-2027-06-13@wahlen.erlenhagen.example",
		"municipal_referendum-2027-06-13-2@wahlen.erlenhagen.example",
	]);
});
