// Round-4 completeness & regression tests (review_round4 + decisions2.md):
// - R4-M1: withheld turnout prints the page's basis sentence in turnout & election files;
//          refused reference prints the reason naming both areas, never "–".
// - R4-M2: one unified completeness test over joined topic parts (fixture + enriched
//          fixture + 60-election/24-gap/180-member release) asserting zero dropped
//          elections, places, members, seat changes, gaps, coming dates, notes, or breaks.
// - R4-L1: a 60-character municipality name + long host builds within the 900-char head limit.

import assert from "node:assert/strict";
import { test } from "node:test";
import { copy } from "../src/copy/index.ts";
import { buildAskAiExampleQuestions, buildAskAiPrompt } from "../src/lib/ask-ai.ts";
import { MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS, renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { formatCount, formatIsoDate, formatPercent } from "../src/lib/format.ts";
import { publishedElectionKinds } from "../src/lib/routes.ts";
import {
	buildSynthetic60WithGaps,
	cleanBrief,
	FIXTURE_SITE,
	loadFixtureInputs,
	parseFirstTable,
	splitH2Sections,
	splitH3Sections,
} from "./helpers/ai-briefs-fixture.mjs";

function countOccurrences(haystack, needle) {
	if (!needle) return 0;
	let count = 0;
	let pos = 0;
	while (true) {
		const hit = haystack.indexOf(needle, pos);
		if (hit < 0) break;
		count++;
		pos = hit + needle.length;
	}
	return count;
}

/**
 * Unified completeness check across joined topic parts: verifies nothing is
 * silently dropped in splitting, rendering, indexing, overview listing, or
 * Ask-AI prompt generation.
 */
function assertBriefsComplete(inputs, pair, label) {
	const site = inputs.site ?? FIXTURE_SITE;

	for (const locale of ["de", "en"]) {
		const files = pair[locale];
		const nonIndex = files.filter((f) => !f.isIndex);
		const t = copy[locale];

		const joinTopic = (topic) =>
			nonIndex
				.filter((f) => f.topic === topic)
				.map((f) => f.text)
				.join("\n");

		// 1. Every split index lists EVERY chunk of its own topic.
		for (const idxFile of files.filter((f) => f.isIndex)) {
			const chunks = nonIndex.filter((f) => f.topic === idxFile.topic);
			assert.ok(chunks.length >= 2, `${label} (${locale}): index ${idxFile.path} has < 2 chunks`);
			for (const chunk of chunks) {
				assert.ok(
					idxFile.text.includes(chunk.path),
					`${label} (${locale}): index ${idxFile.path} omits chunk ${chunk.path}`,
				);
			}
		}

		// 2. Overview lists every other topic's files (or its index when collapsed) and every coming election + certainty.
		const ov = nonIndex.find((f) => f.topic === "overview");
		assert.ok(ov, `${label} (${locale}): missing overview`);
		const filesSec = splitH2Sections(ov.text).find((s) => /Textdateien|text files/i.test(s.heading));
		assert.ok(filesSec, `${label} (${locale}): overview missing file list section`);
		const filesSecText = filesSec.lines.join("\n");
		for (const f of nonIndex) {
			if (f.topic === "overview") continue;
			const topicIndex = files.find((x) => x.isIndex && x.topic === f.topic);
			assert.ok(
				filesSecText.includes(f.path) || (topicIndex && filesSecText.includes(topicIndex.path)),
				`${label} (${locale}): overview file list omits ${f.path}`,
			);
		}
		if (inputs.coming && inputs.coming.coming.length > 0) {
			const comingSec = splitH2Sections(ov.text).find((s) => /Kommende|Coming/i.test(s.heading));
			const comingText = comingSec.lines.join("\n");
			for (const item of inputs.coming.coming) {
				const expected = `${item.title[locale]}: ${item.when[locale]} (${t.dates.certaintyLabel[item.certainty]})`;
				assert.equal(
					countOccurrences(comingText, expected),
					1,
					`${label} (${locale}): coming election "${expected}" count mismatch`,
				);
			}
		}

		// 3. Every election in catalogue appears exactly once in its kind's joined parts, with seats, notes, reasons, vanished.
		for (const kind of publishedElectionKinds(inputs.catalogue)) {
			const kindText = joinTopic(`kind:${kind}`);
			const h2s = splitH2Sections(kindText);
			for (const ref of inputs.catalogue.elections.filter((e) => e.kind === kind)) {
				const matches = h2s.filter((s) => s.heading.startsWith(`${ref.title[locale]} (`));
				assert.equal(
					matches.length,
					1,
					`${label} (${locale}): election ${ref.slug} expected once, got ${matches.length}`,
				);
				const secText = matches[0].lines.join("\n");
				const detail = inputs.detailsBySlug.get(ref.slug);
				if (detail.seats) {
					const seatsLine = matches[0].lines.find((l) => l.startsWith(locale === "de" ? "Sitze (" : "Seats ("));
					assert.ok(seatsLine, `${label} (${locale}): election ${ref.slug} missing Sitze/Seats line`);
					for (const g of detail.seats.groups) {
						assert.ok(
							seatsLine.includes(g.name) && seatsLine.includes(cleanBrief(formatCount(g.seats, locale))),
							`${label} (${locale}): election ${ref.slug} Sitze/Seats line dropped group ${g.name}`,
						);
					}
				}
				for (const note of detail.notes ?? []) {
					assert.ok(secText.includes(cleanBrief(note[locale])), `${label} (${locale}): ${ref.slug} dropped note`);
				}
				for (const c of detail.result) {
					if (c.turnout.turnout_reason) {
						assert.ok(
							secText.includes(cleanBrief(c.turnout.turnout_reason[locale])),
							`${label} (${locale}): ${ref.slug} dropped turnout_reason`,
						);
					}
					for (const g of c.findings?.gone ?? []) {
						const gLabel = g.printed_short ?? g.printed_name;
						assert.ok(secText.includes(gLabel), `${label} (${locale}): ${ref.slug} dropped vanished party ${gLabel}`);
					}
				}
			}
			for (const g of inputs.catalogue.gaps.filter((x) => x.kind === kind)) {
				assert.equal(
					countOccurrences(kindText, cleanBrief(g.note[locale])),
					1,
					`${label} (${locale}): kind:${kind} gap "${g.note[locale].slice(0, 30)}" count mismatch`,
				);
			}
		}

		// 4. Every place appears exactly once, with latest election (not oldest), break reasons, and matching references.
		if (inputs.placeList && inputs.placeList.places.length > 0) {
			const placesText = joinTopic("places");
			const placeH2s = splitH2Sections(placesText);
			for (const entry of inputs.placeList.places) {
				const matches = placeH2s.filter((s) => s.heading.startsWith(`${entry.name} · `));
				assert.equal(
					matches.length,
					1,
					`${label} (${locale}): place ${entry.slug} expected once, got ${matches.length}`,
				);
				const pText = matches[0].lines.join("\n");
				for (const mem of entry.membership) {
					if (!mem.comparable && mem.break_reason) {
						assert.ok(
							pText.includes(cleanBrief(mem.break_reason[locale])),
							`${label} (${locale}): place ${entry.slug} dropped break_reason`,
						);
					}
				}
				for (const kind of publishedElectionKinds(inputs.catalogue)) {
					const latestRef = inputs.catalogue.elections.find((e) => {
						if (e.kind !== kind) return false;
						const d = inputs.detailsBySlug.get(e.slug);
						return d?.places.some((p) => p.slug === entry.slug && p.contests.some((c) => c.options.length > 0));
					});
					if (!latestRef) continue;
					const subs = splitH3Sections(matches[0].lines).filter((s) => s.heading !== null);
					assert.ok(
						subs.some((s) => s.heading.includes(latestRef.title[locale])),
						`${label} (${locale}): place ${entry.slug} missing latest ${latestRef.slug}`,
					);
					const detail = inputs.detailsBySlug.get(latestRef.slug);
					const pRes = detail.places.find((p) => p.slug === entry.slug);
					const pLead = pRes.contests.find((c) => c.leads) ?? pRes.contests[0];
					for (const r of detail.references) {
						const pool = pLead.turnout.basis === "ballot_box" ? r.ballot_box_result : r.result;
						if (pool.some((c) => c.kind === pLead.kind)) {
							assert.ok(
								pText.includes(r.area.name[locale]),
								`${label} (${locale}): place ${entry.slug} dropped matching reference ${r.area.name[locale]}`,
							);
						}
					}
				}
			}
		}

		// 5. Turnout file: every break_reason, turnout_reason, and ballot-box reference percentage (not all-basis).
		const turnoutText = joinTopic("turnout");
		const turnoutSecs = splitH2Sections(turnoutText);
		for (let si = 0; si < inputs.turnoutHistory.series.length; si++) {
			const series = inputs.turnoutHistory.series[si];
			const secText = turnoutSecs[si].lines.join("\n");
			const table = parseFirstTable(turnoutSecs[si].lines);
			for (let pi = 0; pi < series.points.length; pi++) {
				const pt = series.points[pi];
				if (pt.break_reason) {
					assert.ok(
						secText.includes(cleanBrief(pt.break_reason[locale])),
						`${label} (${locale}): turnout break dropped`,
					);
				}
				if (pt.turnout.turnout_reason) {
					assert.ok(
						secText.includes(cleanBrief(pt.turnout.turnout_reason[locale])),
						`${label} (${locale}): turnout reason dropped`,
					);
				}
				const detail = inputs.detailsBySlug.get(pt.election);
				if (detail && pt.turnout.basis === "ballot_box") {
					const lead = detail.result.find((c) => c.leads) ?? detail.result[0];
					for (const r of detail.references) {
						const hit = r.ballot_box_result.find((c) => c.kind === lead?.kind);
						if (hit && hit.turnout.ballot_box_percent != null) {
							const colIdx = table.headers.findIndex((h) => h.startsWith(r.area.name[locale]));
							assert.ok(colIdx >= 0, `${label} (${locale}): missing turnout ref col ${r.area.name[locale]}`);
							assert.equal(table.rows[pi][colIdx], cleanBrief(formatPercent(hit.turnout.ballot_box_percent, locale)));
						}
					}
				}
			}
		}

		// 6. Council: every member exactly once (with role), every seat change exactly once (with ch.date, not as_of).
		if (inputs.council) {
			const councilText = joinTopic("council");
			const memberLines = councilText.split("\n").filter((l) => l.startsWith("- "));
			for (const m of inputs.council.members) {
				const hits = memberLines.filter((l) => l === `- ${m.name}` || l.startsWith(`- ${m.name} (`));
				assert.equal(
					hits.length,
					1,
					`${label} (${locale}): council member "${m.name}" expected once, got ${hits.length}`,
				);
				if (m.role) {
					assert.ok(hits[0].includes(cleanBrief(m.role[locale])), `${label} (${locale}): dropped role for ${m.name}`);
				}
			}
			for (const ch of inputs.council.changes) {
				const dateStr = ch.date ? formatIsoDate(ch.date, locale) : null;
				const notePart = ch.note ? cleanBrief(ch.note[locale]) : ch.group;
				const hits = memberLines.filter((l) => l.includes(notePart) && (!dateStr || l.includes(dateStr)));
				assert.equal(hits.length, 1, `${label} (${locale}): council change "${notePart}" (${dateStr}) expected once`);
			}
		}

		// 7. Gaps & unresolved places: all present exactly once (in dedicated gaps files or inline in overview).
		const hasGapsTopic = nonIndex.some((f) => f.topic === "gaps");
		const gapsHostText = hasGapsTopic ? joinTopic("gaps") : ov.text;
		for (const g of inputs.catalogue.gaps) {
			assert.equal(
				countOccurrences(gapsHostText, cleanBrief(g.note[locale])),
				1,
				`${label} (${locale}): gap "${g.note[locale].slice(0, 30)}" expected once`,
			);
		}
		for (const u of inputs.placeList?.unresolved ?? []) {
			assert.equal(
				countOccurrences(gapsHostText, cleanBrief(u.reason[locale])),
				1,
				`${label} (${locale}): unresolved "${u.election}" expected once`,
			);
		}

		// 8. Ask-AI prompt includes overview; example questions point to files actually containing their election / place.
		const prompt = buildAskAiPrompt(locale, inputs.catalogue.area.name, site, files);
		assert.ok(prompt.includes(ov.path), `${label} (${locale}): Ask-AI prompt omits overview ${ov.path}`);
		const qs = buildAskAiExampleQuestions({
			locale,
			site,
			catalogue: inputs.catalogue,
			placeList: inputs.placeList,
			council: inputs.council,
			files,
		});
		const extractPaths = (txt) => [...txt.matchAll(/https:\/\/[^\s]+/g)].map((m) => new URL(m[0]).pathname);
		const latestRef = inputs.catalogue.elections[0];
		const q1Paths = extractPaths(qs[0].copyText);
		assert.ok(
			q1Paths.some((p) => files.find((f) => f.path === p)?.text.includes(latestRef.title[locale])),
			`${label} (${locale}): Q1 files [${q1Paths.join(", ")}] do not hold latest election ${latestRef.slug}`,
		);
		if (inputs.placeList && inputs.placeList.places.length > 0) {
			const firstPlace = inputs.placeList.places[0].name;
			const q2Paths = extractPaths(qs[1].copyText);
			assert.ok(
				q2Paths.some((p) => files.find((f) => f.path === p)?.text.includes(firstPlace)),
				`${label} (${locale}): Q2 files [${q2Paths.join(", ")}] do not hold place "${firstPlace}"`,
			);
		}
	}
}

test("R4-M1: withheld turnout prints the page's basis sentence in turnout & election files; refused reference names both areas without '–'", async () => {
	// 1. Unchanged fixture: europawahl-2024 is without_postal -> exact page sentence in both files, no "–" in turnout cell.
	const fix = await loadFixtureInputs();
	const fixPair = renderCompactBriefsPair(fix);
	for (const locale of ["de", "en"]) {
		const why = copy[locale].findings.trends.turnoutMissingWithoutPostal;
		const turnout = fixPair[locale].find((f) => f.topic === "turnout" && !f.isIndex);
		const euKind = fixPair[locale].find((f) => f.topic === "kind:european" && !f.isIndex);
		assert.ok(turnout.text.includes(why), `${locale} turnout file missing basis sentence "${why}"`);
		assert.ok(euKind.text.includes(why), `${locale} election file missing basis sentence "${why}"`);
		const euSec = splitH2Sections(turnout.text).find((s) => s.heading.includes(copy[locale].kinds.european));
		const euTable = parseFirstTable(euSec.lines);
		assert.notEqual(euTable.rows[0][4], "–", `${locale}: withheld turnout cell must not print "–"`);
	}

	// 2. Basis "unknown" -> turnoutMissingUnknown in both files; refused reference prints reason & names both areas.
	const refInputs = await loadFixtureInputs();
	const eu = structuredClone(refInputs.detailsBySlug.get("europawahl-2024"));
	const c = eu.result[0];
	const reason = {
		de: "Unterschiedliche Zählgrundlage zwischen beiden Gebieten.",
		en: "Different counting basis between the two areas.",
	};
	eu.references = [
		{
			area: { level: "country", key: "0", name: { de: "Musterland", en: "Sample Country" } },
			result: [{ kind: c.kind, turnout: { ...c.turnout, basis: "all", turnout_percent: 64.7 }, options: [] }],
			ballot_box_result: [],
			reason: null,
			source_id: "x",
		},
	];
	for (const o of c.options) o.against = [{ area_key: "0", name: null, share_percent: null, points: null, reason }];
	refInputs.detailsBySlug.set("europawahl-2024", eu);

	// Also make gemeindewahl-2023 unknown basis with null turnout.
	const gem = structuredClone(refInputs.detailsBySlug.get("gemeindewahl-2023"));
	gem.result[0].turnout = {
		...gem.result[0].turnout,
		basis: "unknown",
		turnout_percent: null,
		ballot_box_percent: null,
	};
	refInputs.detailsBySlug.set("gemeindewahl-2023", gem);
	const gemSeries = refInputs.turnoutHistory.series.find((s) => s.kind === "municipal_council");
	gemSeries.points[0].turnout = structuredClone(gem.result[0].turnout);

	const pair = renderCompactBriefsPair(refInputs);
	for (const [locale, refName] of [
		["de", "Musterland"],
		["en", "Sample Country"],
	]) {
		const turnoutText = pair[locale].find((f) => f.topic === "turnout" && !f.isIndex).text;
		const euText = pair[locale].find((f) => f.topic === "kind:european" && !f.isIndex).text;
		const gemText = pair[locale].find((f) => f.topic === "kind:municipal_council" && !f.isIndex).text;

		// Unknown basis sentence in both turnout and election files.
		const unknownWhy = copy[locale].findings.trends.turnoutMissingUnknown;
		assert.ok(turnoutText.includes(unknownWhy), `${locale}: turnout file missing unknown-basis sentence`);
		assert.ok(gemText.includes(unknownWhy), `${locale}: election file missing unknown-basis sentence`);

		// Refused reference prints reason AND names both areas in turnout and election files.
		for (const [kindLabel, txt] of [
			["turnout", turnoutText],
			["kind:european", euText],
		]) {
			assert.ok(txt.includes(reason[locale]), `${locale} ${kindLabel}: missing refused reference reason`);
			const line = txt.split("\n").find((l) => l.includes(reason[locale]));
			assert.ok(
				line.includes("Erlenhagen") && line.includes(refName),
				`${locale} ${kindLabel}: refused reference line must name both areas ("${line}")`,
			);
		}
	}
});

test("R4-M2: unified completeness over joined parts on fixture, enriched fixture, and 60-election / 24-gap / 180-member release", async () => {
	// 1. Plain fixture
	const fix = await loadFixtureInputs();
	assertBriefsComplete(fix, renderCompactBriefsPair(fix), "fixture");

	// 2. Enriched fixture (vanished party, election note, kind turnout_reason, turnout break & reason, ballot-box ref)
	const rich = await loadFixtureInputs();
	const btw25 = structuredClone(rich.detailsBySlug.get("bundestagswahl-2025"));
	btw25.notes = [{ de: "Besonderer Hinweis zur Beispielwahl 2025.", en: "Special note for fixture election 2025." }];
	btw25.result[0].turnout.turnout_reason = { de: "Amtlicher Beteiligungshinweis.", en: "Official turnout note." };
	btw25.result[0].findings = {
		...btw25.result[0].findings,
		gone: [
			{
				party_key: "piraten",
				printed_short: "PIRATEN",
				printed_name: "PIRATEN",
				votes: 180,
				share_percent: 5.8,
			},
		],
	};
	const refArea = { level: "country", key: "000000000000", name: { de: "Musterland", en: "Sample Country" } };
	const makeRef = (c, pct, bbPct) => ({
		kind: c.kind,
		turnout: { ...c.turnout, turnout_percent: pct, ballot_box_percent: bbPct },
		options: c.options.map((o) => ({
			party_key: o.party_key,
			alliance_key: null,
			printed_short: o.printed_short ?? o.printed_name,
			votes: (o.votes ?? 10) * 100,
			share_percent: o.share_percent ?? 5,
		})),
	});
	btw25.references = [
		{
			area: refArea,
			result: btw25.result.map((c) => makeRef(c, 80.5, 55.2)),
			ballot_box_result: btw25.ballot_box_result.map((c) => makeRef(c, 80.5, 55.2)),
			reason: null,
			source_id: "r",
		},
	];
	rich.detailsBySlug.set("bundestagswahl-2025", btw25);
	const fedSeries = rich.turnoutHistory.series.find((s) => s.kind === "federal");
	fedSeries.points[0].break_reason = {
		de: "Gebietsreform vor dieser Wahl.",
		en: "Boundary change before this election.",
	};
	fedSeries.points[0].turnout.turnout_reason = { de: "Sonderhinweis Beteiligung.", en: "Special turnout remark." };
	fedSeries.points[1].turnout = {
		...fedSeries.points[1].turnout,
		basis: "ballot_box",
		turnout_percent: null,
		ballot_box_percent: 58.1,
	};
	const btw21 = structuredClone(rich.detailsBySlug.get("bundestagswahl-2021"));
	btw21.result[0].turnout = structuredClone(fedSeries.points[1].turnout);
	btw21.references = structuredClone(btw25.references);
	rich.detailsBySlug.set("bundestagswahl-2021", btw21);
	assertBriefsComplete(rich, renderCompactBriefsPair(rich), "enriched-fixture");

	// 3. 60-election / 24-gap / 1-unresolved / 9-place / 180-member release
	const big = buildSynthetic60WithGaps(fix, 24);
	big.placeList.unresolved = [
		{
			election: big.catalogue.elections[0].slug,
			reason: { de: "Keine Ortsteilzuordnung möglich.", en: "No place breakdown possible." },
		},
	];
	big.council.members = Array.from({ length: 180 }, (_, i) => ({
		...fix.council.members[i % fix.council.members.length],
		group: "Große Fraktion",
		name: `Abgeordnete Person ${i + 1}`,
	}));
	assertBriefsComplete(big, renderCompactBriefsPair(big), "synthetic-60");
});

test("R4-L1: a 60-character municipality name and 48-character host stay within the 900-char head limit", async () => {
	const inputs = await loadFixtureInputs();
	const longName = "Gemeinde Musterhausen an der sehr langen schönen Ostseeküste";
	assert.equal(longName.length, 60);
	inputs.site = "https://wahlen.sehr-lange-gemeinde-musterhausen.example";
	inputs.catalogue = { ...inputs.catalogue, area: { ...inputs.catalogue.area, name: longName } };

	const pair = renderCompactBriefsPair(inputs);
	for (const list of [pair.de, pair.en]) {
		for (const f of list) {
			assert.ok(f.headChars <= MAX_BRIEF_HEAD_CHARS, `${f.path}: head ${f.headChars} > ${MAX_BRIEF_HEAD_CHARS}`);
			assert.ok(f.chars <= MAX_BRIEF_FILE_CHARS, `${f.path}: ${f.chars} > ${MAX_BRIEF_FILE_CHARS}`);
			assert.ok(f.text.includes(longName), `${f.path}: head must still name municipality`);
			assert.ok(f.text.includes(inputs.catalogue.area.ars), `${f.path}: head must still name ARS`);
			assert.ok(f.text.includes(inputs.site), `${f.path}: head must still name base URL`);
		}
	}
});
