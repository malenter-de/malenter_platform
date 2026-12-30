/** Each text file stands alone: an assistant that reads only one is told what the figures need. */

import assert from "node:assert/strict";
import { test } from "node:test";

import { renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { loadFixtureInputs } from "./helpers/ai-briefs-fixture.mjs";

const FEDERAL = "bundestagswahl-2025";

test("a table keeps its heading row in both languages when reasons read alike in one of them", async () => {
	const inputs = await loadFixtureInputs();
	const detail = structuredClone(inputs.detailsBySlug.get(FEDERAL));
	for (const [contest, prefix] of [
		[detail.result[0], "A"],
		[detail.result[1], "B"],
	]) {
		const first = contest.options[0];
		contest.options = Array.from({ length: 110 }, (_, k) => ({
			...structuredClone(first),
			party_key: `${prefix}${k}`,
			printed_short: `${prefix}-Liste-${k}`,
			votes: 1000 + k,
			comparison:
				k < 2
					? { ...first.comparison, points: null, votes: null, reason: { de: `Grund Nummer ${k}`, en: "Same reason" } }
					: first.comparison,
		}));
	}
	inputs.detailsBySlug.set(detail.election.slug, detail);
	const briefs = renderCompactBriefsPair(inputs);
	let tables = 0;
	for (const [files, heading] of [
		[briefs.de, /^\|Partei/],
		[briefs.en, /^\|Party/],
	]) {
		for (const file of files.filter((f) => f.topic === "kind:federal" && !f.isIndex)) {
			const lines = file.text.split("\n");
			for (const [k, line] of lines.entries()) {
				if (!line.startsWith("|-")) continue;
				tables += 1;
				assert.match(lines[k - 1], heading, `${file.path}: line ${k}`);
			}
		}
	}
	assert.ok(tables > 4);
});

test("a place names the newer election that has no result for it", async () => {
	const inputs = await loadFixtureInputs();
	const detail = structuredClone(inputs.detailsBySlug.get(FEDERAL));
	detail.places = [];
	inputs.detailsBySlug.set(detail.election.slug, detail);
	const briefs = renderCompactBriefsPair(inputs);
	const text = (files) =>
		files
			.filter((f) => f.topic === "places")
			.map((f) => f.text)
			.join("\n");
	assert.match(text(briefs.de), /Neuer ist Bundestagswahl 2025; .*Gezeigt wird Bundestagswahl 2021/);
	assert.match(text(briefs.en), /Federal election 2025 is newer, .*Shown is Federal election 2021/);
});

test("places and turnout say why there are more valid votes than voters", async () => {
	const briefs = renderCompactBriefsPair(await loadFixtureInputs());
	for (const topic of ["places", "turnout"]) {
		for (const file of briefs.de.filter((f) => f.topic === topic))
			assert.match(file.text, /bis zu 3 Stimmen/, file.path);
		for (const file of briefs.en.filter((f) => f.topic === topic)) assert.match(file.text, /up to 3 votes/, file.path);
	}
});
