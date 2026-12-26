// Verifies zero-arithmetic number/date formatting and RFC 4180 CSV generation.

import assert from "node:assert/strict";
import { test } from "node:test";
import { csvDataHref, electionCsvFileName, serializeCsv } from "../src/lib/csv.ts";
import {
	formatCount,
	formatGapPeriod,
	formatIsoDate,
	formatPercent,
	formatPoints,
	formatSharePercent,
	formatSignedCount,
} from "../src/lib/format.ts";

test("format helpers render null as dash (never zero) and format German/English numbers accurately", () => {
	assert.equal(formatCount(null, "de"), "–");
	assert.equal(formatCount(undefined, "en"), "–");
	assert.equal(formatPercent(null, "de"), "–");
	assert.equal(formatPoints(null, "en"), "–");

	assert.equal(formatCount(2243, "de"), "2.243");
	assert.equal(formatCount(2243, "en"), "2,243");
	assert.equal(formatSignedCount(190, "de"), "+190");
	assert.equal(formatSignedCount(-216, "de"), "−216");
	assert.equal(formatPercent(30.7, "de"), "30,7\u00A0%");
	assert.equal(formatPercent(30.7, "en"), "30.7%");
	assert.equal(formatPoints(3.0, "de"), "+3,0\u00A0Pp.");
	assert.equal(formatPoints(-7.1, "en"), "−7.1\u00A0pp");
	assert.equal(formatIsoDate("2025-02-23", "de"), "23. Februar 2025");
	assert.equal(formatIsoDate("2025-02-23", "en"), "23 February 2025");
	assert.equal(formatGapPeriod("2013-05-26", "2018-05-06", "de"), "2013–2018");
	assert.equal(formatGapPeriod("2016-06-19", "2016-06-19", "en"), "19 June 2016");
});

test("formatSharePercent prints '< 0,1 %' / '< 0.1 %' when printed share is 0.0 and votes > 0", () => {
	assert.equal(formatSharePercent(0, 2, "de"), "<\u00A00,1\u00A0%");
	assert.equal(formatSharePercent(0, 1, "en"), "<\u00A00.1\u00A0%");
	assert.equal(formatSharePercent(0.04, 1, "de"), "<\u00A00,1\u00A0%");
	assert.equal(formatSharePercent(0, 0, "de"), "0,0\u00A0%");
	assert.equal(formatSharePercent(0, 0, "en"), "0.0%");
	assert.equal(formatSharePercent(0, null, "de"), "0,0\u00A0%");
	assert.equal(formatSharePercent(0.1, 4, "de"), "0,1\u00A0%");
	assert.equal(formatSharePercent(null, 2, "de"), "–");
});

test("CSV serializer escapes quotes/commas and round-trips through csvDataHref", () => {
	const csv = serializeCsv({
		headers: ["Ort", "CDU (%)", "CDU (Stimmen)"],
		rows: [
			["Erlenhagen, Urne", 29.2, 840],
			["Oberdorf", 32.0, null],
		],
	});
	assert.equal(csv, 'Ort,CDU (%),CDU (Stimmen)\r\n"Erlenhagen, Urne",29.2,840\r\nOberdorf,32,\r\n');

	const href = csvDataHref(csv);
	assert.ok(href.startsWith("data:text/csv;charset=utf-8,"));
	assert.equal(decodeURIComponent(href.slice("data:text/csv;charset=utf-8,".length)), csv);
	assert.equal(
		electionCsvFileName("de", "bundestagswahl-2025", "second_vote"),
		"wahl-bundestagswahl-2025-second_vote.csv",
	);
	assert.equal(electionCsvFileName("en", "gemeindewahl-2023", "single"), "election-gemeindewahl-2023.csv");
});
