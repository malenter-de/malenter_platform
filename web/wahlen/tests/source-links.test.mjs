// What a reader is told about a source's licence.
import assert from "node:assert/strict";
import { test } from "node:test";
import { licenceSummary } from "../src/lib/source-links.ts";

test("no licence, an office's own terms and a named licence each get their words", () => {
	for (const [licence, de, en] of [
		[null, "keine Lizenz angegeben", "no licence stated"],
		["other-open", "offen nutzbar nach den Bedingungen des Herausgebers", "open to use on the terms of the publisher"],
		[
			"other-closed",
			"keine freie Lizenz (Rechte beim Herausgeber)",
			"no open licence (rights reserved by the publisher)",
		],
	]) {
		assert.deepEqual(licenceSummary(licence, "de"), { label: de, url: null });
		assert.deepEqual(licenceSummary(licence, "en"), { label: en, url: null });
	}
	const named = licenceSummary("DL-DE-BY-2.0", "de");
	assert.match(named.label, /Datenlizenz Deutschland/);
	assert.match(named.url, /^https:\/\/www\.govdata\.de\//);
	assert.deepEqual(licenceSummary("X-Unknown-1", "de"), { label: "X-Unknown-1", url: null });
});
