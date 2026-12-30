// Round-5 regression tests (review_1.md / r5):
// - R5-M1: refused comparisons in against[] (place vs municipality and larger
//          reference area) never print a figure and name both compared areas.
// - R5-L1: turnout file prints detail.references_reason (not "–") when a kind
//          has a reference column on newer elections and older ones only carry
//          references_reason.
// - R5-L2: 150 places with long names build cleanly within the 9,000-char limit
//          and every place is reachable from the overview.
// - R5-L3: split kind parts holding gaps always carry the gaps heading and never
//          put "Jahre Lücken" / "years Gaps" in the head.
// - R5-L5: every /v1/... path named in the data-page copy exists in the served
//          /openapi.yaml specification.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseYaml } from "yaml";
import { copy } from "../src/copy/index.ts";
import { MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS, renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { bindWahlenOpenApiServer } from "../src/lib/release-files.ts";
import {
	buildSynthetic60WithGaps,
	loadFixtureInputs,
	parseFirstTable,
	splitH2Sections,
	splitH3Sections,
} from "./helpers/ai-briefs-fixture.mjs";

const REPO_ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../../..");

test("R5-M1: refused against[] comparisons (place vs municipality & reference area) never print a figure and name both areas", async () => {
	const reason = {
		de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
		en: "This election's source does not state whether postal votes are included.",
	};

	// 1. Whole-contest refusal: place vs municipality with basis "unknown" and against[ars] refused.
	const inputs1 = await loadFixtureInputs();
	const ars = inputs1.catalogue.area.ars;
	const muniName = inputs1.catalogue.area.name;
	const gem = structuredClone(inputs1.detailsBySlug.get("gemeindewahl-2023"));
	const place0 = gem.places[0];
	place0.contests[0].turnout.basis = "unknown";
	gem.result[0].turnout.basis = "unknown";
	for (const o of place0.contests[0].options) {
		o.against = [{ area_key: ars, name: null, share_percent: null, points: null, reason }];
	}
	inputs1.detailsBySlug.set("gemeindewahl-2023", gem);

	const pair1 = renderCompactBriefsPair(inputs1);
	for (const locale of ["de", "en"]) {
		const placesText = pair1[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const sec = splitH2Sections(placesText).find((s) => s.heading.startsWith(`${place0.name} · `));
		const sub = splitH3Sections(sec.lines).find((s) => s.heading?.includes(gem.election.title[locale]));
		assert.ok(sub, `${locale}: missing place contest subsection`);
		const tab = parseFirstTable(sub.lines);
		assert.equal(
			tab.headers.some((h) => h.includes(muniName)),
			false,
			`${locale}: refused municipality comparison must not appear as a column (${tab.headers.join("|")})`,
		);
		const reasonLine = sub.lines.find(
			(l) => l.includes(reason[locale]) && l.includes(place0.name) && l.includes(muniName),
		);
		assert.ok(reasonLine, `${locale}: refused municipality reason must name both ${place0.name} and ${muniName}`);
	}

	// 2. Partial refusal on a single option against municipality (basis "all").
	const inputs2 = await loadFixtureInputs();
	const gem2 = structuredClone(inputs2.detailsBySlug.get("gemeindewahl-2023"));
	const p2 = gem2.places[0];
	const partialReason = {
		de: "Kein eindeutiger Vergleich für diesen Wahlvorschlag.",
		en: "No unambiguous comparison for this option.",
	};
	p2.contests[0].options[0].against = [
		{ area_key: ars, name: null, share_percent: null, points: null, reason: partialReason },
	];
	inputs2.detailsBySlug.set("gemeindewahl-2023", gem2);
	const pair2 = renderCompactBriefsPair(inputs2);
	for (const locale of ["de", "en"]) {
		const placesText = pair2[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const sec = splitH2Sections(placesText).find((s) => s.heading.startsWith(`${p2.name} · `));
		const sub = splitH3Sections(sec.lines).find((s) => s.heading?.includes(gem2.election.title[locale]));
		const tab = parseFirstTable(sub.lines);
		assert.equal(
			tab.rows[0][3],
			copy[locale].briefs.notComparableCell,
			`${locale}: refused single option must show notComparableCell, got "${tab.rows[0][3]}"`,
		);
		const reasonLine = sub.lines.find(
			(l) => l.includes(partialReason[locale]) && l.includes(p2.name) && l.includes(muniName),
		);
		assert.ok(reasonLine, `${locale}: partial refusal must name both ${p2.name} and ${muniName}`);
	}

	// 3. Reference area refused per option even though party_key exists in references[0].result.
	const inputs3 = await loadFixtureInputs();
	const btw = structuredClone(inputs3.detailsBySlug.get("bundestagswahl-2025"));
	const refReason = {
		de: "Parteizuordnung im Vergleichsgebiet nicht eindeutig.",
		en: "Party mapping in reference area is not unambiguous.",
	};
	const mkRef = (c) => ({
		kind: c.kind,
		turnout: c.turnout,
		options: c.options.map((o) => ({
			party_key: o.party_key,
			alliance_key: null,
			printed_short: o.printed_short,
			votes: 1000,
			share_percent: 44.4,
		})),
	});
	btw.references = [
		{
			area: { level: "country", key: "0", name: { de: "Musterland", en: "Sample Country" } },
			result: btw.result.map(mkRef),
			ballot_box_result: [],
			reason: null,
			source_id: "x",
		},
	];
	btw.result[0].options[0].against = [
		{ area_key: "0", name: null, share_percent: null, points: null, reason: refReason },
	];
	inputs3.detailsBySlug.set("bundestagswahl-2025", btw);

	const pair3 = renderCompactBriefsPair(inputs3);
	for (const [locale, refName] of [
		["de", "Musterland"],
		["en", "Sample Country"],
	]) {
		const fedText = pair3[locale]
			.filter((f) => f.topic === "kind:federal" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const tab = parseFirstTable(fedText.split("\n"));
		const refColIdx = tab.headers.findIndex((h) => h.includes(refName));
		assert.ok(refColIdx >= 0, `${locale}: missing reference column`);
		assert.equal(
			tab.rows[0][refColIdx],
			copy[locale].briefs.notComparableCell,
			`${locale}: refused reference share must not print 44.4%, got "${tab.rows[0][refColIdx]}"`,
		);
		const reasonLine = fedText
			.split("\n")
			.find((l) => l.includes(refReason[locale]) && l.includes(muniName) && l.includes(refName));
		assert.ok(reasonLine, `${locale}: refused reference reason must name both ${muniName} and ${refName}`);
	}
});

test("R5-L1: turnout file prints detail.references_reason (not '–') when older elections lack a larger reference area", async () => {
	const inputs = await loadFixtureInputs();
	const btw25 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2025"));
	btw25.references = [
		{
			area: { level: "country", key: "0", name: { de: "Musterland", en: "Sample Country" } },
			result: btw25.result.map((c) => ({
				kind: c.kind,
				turnout: { ...c.turnout, turnout_percent: 82.5 },
				options: [],
			})),
			ballot_box_result: [],
			reason: null,
			source_id: "x",
		},
	];
	inputs.detailsBySlug.set("bundestagswahl-2025", btw25);

	const btw21 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2021"));
	btw21.references = [];
	btw21.references_reason = {
		de: "Für diese Wahl liegt kein Vergleichsergebnis eines größeren Gebiets vor.",
		en: "No reference-area result is included for this election.",
	};
	inputs.detailsBySlug.set("bundestagswahl-2021", btw21);

	const pair = renderCompactBriefsPair(inputs);
	for (const locale of ["de", "en"]) {
		const turnoutText = pair[locale]
			.filter((f) => f.topic === "turnout" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const fedSec = splitH2Sections(turnoutText).find((s) => s.heading.includes(copy[locale].kinds.federal));
		assert.ok(fedSec, `${locale}: missing federal turnout section`);
		const table = parseFirstTable(fedSec.lines);
		const refColIdx = table.headers.length - 1;
		assert.notEqual(
			table.rows[1][refColIdx],
			"–",
			`${locale}: turnout ref cell with references_reason must not print "–"`,
		);
		assert.ok(
			fedSec.lines.join("\n").includes(btw21.references_reason[locale]),
			`${locale}: turnout section missing detail.references_reason`,
		);
	}
});

test("R5-L2: 150 places with long names stay within 9,000 chars and every place is reachable from the overview", async () => {
	const baseInputs = await loadFixtureInputs();
	const big = buildSynthetic60WithGaps(baseInputs, 24);
	const basePlace = big.placeList.places[0];
	const baseDetail = baseInputs.placesBySlug.get(baseInputs.placeList.places[0].slug);
	big.placeList.places = Array.from({ length: 150 }, (_, k) => ({
		...basePlace,
		slug: `o-${k}`,
		name: `Ortsteil mit langem Namen ${k}`,
	}));
	big.placesBySlug = new Map(big.placeList.places.map((p) => [p.slug, { ...baseDetail, slug: p.slug, name: p.name }]));
	for (const d of big.detailsBySlug.values()) {
		const p0 = d.places[0];
		d.places = big.placeList.places.map((p) => ({ ...p0, slug: p.slug, name: p.name }));
	}

	const pair = renderCompactBriefsPair(big);
	for (const locale of ["de", "en"]) {
		const files = pair[locale];
		for (const f of files) {
			assert.ok(f.chars <= MAX_BRIEF_FILE_CHARS, `${locale} ${f.path}: ${f.chars} > ${MAX_BRIEF_FILE_CHARS}`);
			assert.ok(
				f.headChars <= MAX_BRIEF_HEAD_CHARS,
				`${locale} ${f.path}: head ${f.headChars} > ${MAX_BRIEF_HEAD_CHARS}`,
			);
		}
		// Walk reachable links starting from overview file(s).
		const byPath = new Map(files.map((f) => [f.path, f]));
		const visited = new Set();
		const queue = files.filter((f) => f.topic === "overview").map((f) => f.path);
		assert.ok(queue.length > 0, `${locale}: missing overview`);
		while (queue.length > 0) {
			const cur = queue.shift();
			if (visited.has(cur)) continue;
			visited.add(cur);
			const file = byPath.get(cur);
			if (!file) continue;
			for (const m of file.text.matchAll(/https:\/\/[^\s)]+\.txt/g)) {
				const p = new URL(m[0]).pathname;
				if (byPath.has(p) && !visited.has(p)) queue.push(p);
			}
		}
		const reachablePlacesText = [...visited]
			.map((p) => byPath.get(p))
			.filter((f) => f && f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		for (const p of big.placeList.places) {
			assert.ok(
				reachablePlacesText.includes(`## ${p.name} · `),
				`${locale}: place "${p.name}" is not reachable from overview`,
			);
		}
	}
});

test("R5-L3: split kind parts with gaps keep the gaps heading and never put 'Jahre Lücken' / 'years Gaps' in the head", async () => {
	const baseInputs = await loadFixtureInputs();
	const big = buildSynthetic60WithGaps(baseInputs, 24);
	const pair = renderCompactBriefsPair(big);

	for (const locale of ["de", "en"]) {
		const gapsHeadingPrefix = `## ${copy[locale].briefs.secGapsHeading}`;
		for (const f of pair[locale]) {
			assert.equal(
				/Jahre Lücken|years Gaps/i.test(f.text),
				false,
				`${locale} ${f.path}: head/text must never say "Jahre Lücken" / "years Gaps"`,
			);
			if (!f.topic.startsWith("kind:") || f.isIndex) continue;
			const kind = f.topic.slice("kind:".length);
			const kindGaps = big.catalogue.gaps.filter((g) => g.kind === kind);
			const containsGap = kindGaps.some((g) => f.text.includes(g.note[locale]));
			if (containsGap) {
				assert.ok(
					f.text.includes(gapsHeadingPrefix),
					`${locale} ${f.path}: split kind part containing a gap must carry "${gapsHeadingPrefix}"`,
				);
			}
		}
	}
});

test("R5-L5 (unit): every /v1/... path named in data-page copy exists in the served /openapi.yaml", async () => {
	const rawSpec = await readFile(path.join(REPO_ROOT, "spec/api/wahlen.openapi.yaml"), "utf8");
	const servedYaml = bindWahlenOpenApiServer(
		rawSpec,
		"https://wahlen.example/daten/wahlen/2026-03-01.1/api",
		"2026-03-01.1",
		"https://wahlen.example/daten/wahlen/aktuell/api",
	);
	const doc = parseYaml(servedYaml);
	const servedPaths = new Set(Object.keys(doc.paths));
	assert.doesNotMatch(doc.info.description, /`\/results`/);

	for (const locale of ["de", "en"]) {
		const d = copy[locale].data;
		const texts = [d.apiIntro, d.apiRunningOnlyNote, d.apiRunningOnlyEmptyNote, d.workedLead, d.workedFieldsNote];
		for (const text of texts) {
			for (const m of text.matchAll(/\/v1\/[a-zA-Z0-9_{}/-]+/g)) {
				assert.ok(
					servedPaths.has(m[0]),
					`${locale}: data copy mentions "${m[0]}" which is absent from served /openapi.yaml`,
				);
			}
		}
	}
});
