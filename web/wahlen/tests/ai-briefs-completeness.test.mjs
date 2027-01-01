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
import { hasSummedValidVotes } from "../src/lib/election-notes.ts";
import { buildCouncilSentence } from "../src/lib/finding-sentences.ts";
import {
	formatCount,
	formatIsoDate,
	formatPercent,
	formatSharePercent,
	isoYear,
	readableUnitNumber,
} from "../src/lib/format.ts";
import { councilPath, directVotesPath, publishedElectionKinds } from "../src/lib/routes.ts";
import { gapMissingLabel } from "../src/lib/view-models.ts";
import { fill } from "../src/shared/text.ts";
import {
	buildSynthetic60WithGaps,
	cleanBrief,
	FIXTURE_SITE,
	loadEnrichedFixtureInputs,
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

		// 2b. Overview coverage lines: places, council, and direct votes.
		const coverageSec = splitH2Sections(ov.text).find((s) => s.heading === t.briefs.secCoverageHeading);
		assert.ok(coverageSec, `${label} (${locale}): overview missing coverage section`);
		const coverageText = coverageSec.lines.join("\n");
		if (inputs.placeList && inputs.placeList.places.length > 0) {
			const expectedCount = cleanBrief(formatCount(inputs.placeList.places.length, locale));
			assert.ok(
				coverageText.includes(expectedCount),
				`${label} (${locale}): overview coverage line omits places count ${expectedCount}`,
			);
			const placesTopic =
				files.find((f) => f.topic === "places" && f.isIndex) ?? files.find((f) => f.topic === "places");
			const hasCompactPlacesUrl = Boolean(placesTopic && coverageText.includes(placesTopic.path));
			if (!hasCompactPlacesUrl) {
				for (const p of inputs.placeList.places) {
					assert.ok(
						coverageText.includes(p.name),
						`${label} (${locale}): overview coverage line omits place name "${p.name}"`,
					);
				}
			}
		} else {
			assert.ok(
				coverageText.includes(t.briefs.coveragePlacesNo),
				`${label} (${locale}): overview coverage line omits empty-places note`,
			);
		}
		if (inputs.council) {
			assert.ok(
				coverageText.includes(councilPath(locale)),
				`${label} (${locale}): overview coverage line omits council path`,
			);
			const councilSummary = buildCouncilSentence({ seats: inputs.council.seats, locale })?.plainText;
			if (councilSummary) {
				assert.ok(
					coverageText.includes(cleanBrief(councilSummary)),
					`${label} (${locale}): overview coverage line omits council summary`,
				);
			}
		} else {
			assert.ok(
				coverageText.includes(t.briefs.coverageCouncilNo),
				`${label} (${locale}): overview coverage line omits absent-council note`,
			);
		}
		if (inputs.directVotes && inputs.directVotes.votes.length > 0) {
			const dvCount = cleanBrief(formatCount(inputs.directVotes.votes.length, locale));
			assert.ok(
				coverageText.includes(dvCount) && coverageText.includes(directVotesPath(locale)),
				`${label} (${locale}): overview coverage line omits direct votes count/path`,
			);
		}

		// 3. Every election in catalogue appears exactly once in its kind's joined parts, with status, coverage, seats, notes, reasons, vanished.
		for (const kind of publishedElectionKinds(inputs.catalogue)) {
			const kindParts = nonIndex.filter((f) => f.topic === `kind:${kind}`);
			for (const hn of inputs.historiesByKind.get(kind)?.notes ?? []) {
				for (const kp of kindParts) {
					assert.ok(kp.text.includes(cleanBrief(hn[locale])), `${label} (${locale}): ${kp.path} dropped history note`);
				}
			}
			const kindText = joinTopic(`kind:${kind}`);
			const h2s = splitH2Sections(kindText);
			for (const ref of inputs.catalogue.elections.filter((e) => e.kind === kind)) {
				const matches = h2s.filter((s) => s.heading.startsWith(`${ref.title[locale]} (`));
				assert.equal(
					matches.length,
					1,
					`${label} (${locale}): election ${ref.slug} expected once, got ${matches.length}`,
				);
				if (ref.result_status !== "final") {
					assert.ok(
						matches[0].heading.includes(t.status[ref.result_status]),
						`${label} (${locale}): ${ref.slug} heading dropped status ${ref.result_status}`,
					);
				}
				if (ref.coverage === "seats_only" || ref.coverage === "share_only") {
					assert.ok(
						matches[0].heading.includes(t.coverage[ref.coverage]),
						`${label} (${locale}): ${ref.slug} heading dropped coverage ${ref.coverage}`,
					);
				}
				const secText = matches[0].lines.join("\n");
				const detail = inputs.detailsBySlug.get(ref.slug);
				if (hasSummedValidVotes(detail) && detail.result.some((c) => c.turnout.valid !== null)) {
					assert.ok(secText.includes(t.briefs.validSummedTag), `${label} (${locale}): ${ref.slug} dropped summed tag`);
				}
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
					if (c.votes_per_voter !== null && c.votes_per_voter > 1) {
						const vpv = fill(t.election.votesPerVoterNote, { count: formatCount(c.votes_per_voter, locale) });
						assert.ok(secText.includes(vpv), `${label} (${locale}): ${ref.slug} dropped votes_per_voter note`);
					}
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
					if (c.turnout.basis === "all" || c.turnout.basis === "ballot_box") {
						for (const r of detail.references) {
							const pool = c.turnout.basis === "ballot_box" ? r.ballot_box_result : r.result;
							if (!pool.some((rc) => rc.kind === c.kind)) continue;
							assert.ok(
								secText.includes(fill(t.briefs.refColumnNote, { area: r.area.name[locale] })),
								`${label} (${locale}): ${ref.slug} dropped refColumnNote for ${r.area.name[locale]}`,
							);
							if (r.reason) {
								assert.ok(
									secText.includes(cleanBrief(r.reason[locale])),
									`${label} (${locale}): ${ref.slug} dropped ref.reason`,
								);
							}
						}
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

		// 4. Every place appears exactly once, with districts, latest election, ballot-box muni share, break reasons, and matching references.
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
				const entitledLine = matches[0].lines[0] ?? "";
				const districtsPart = entitledLine.split(locale === "de" ? "Wahlbezirke:" : "Polling districts:")[1] ?? "";
				for (const u of entry.membership.at(-1)?.unit_numbers ?? []) {
					assert.ok(
						districtsPart.includes(readableUnitNumber(u)),
						`${label} (${locale}): place ${entry.slug} dropped district ${u}`,
					);
				}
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
					const matchedSub = subs.find((s) => s.heading.includes(latestRef.title[locale]));
					assert.ok(matchedSub, `${label} (${locale}): place ${entry.slug} missing latest ${latestRef.slug}`);
					const detail = inputs.detailsBySlug.get(latestRef.slug);
					const pRes = detail.places.find((p) => p.slug === entry.slug);
					const pLead = pRes.contests.find((c) => c.leads) ?? pRes.contests[0];
					const expectedPlaceBasis = t.basisShort[pLead.turnout.basis];
					assert.ok(
						matchedSub.heading.endsWith(` · ${expectedPlaceBasis}`),
						`${label} (${locale}): place ${entry.slug} ${latestRef.slug} heading "${matchedSub.heading}" must end with basis label " · ${expectedPlaceBasis}"`,
					);
					const tab = parseFirstTable(matchedSub.lines);
					const muniPool = pLead.turnout.basis === "ballot_box" ? detail.ballot_box_result : detail.result;
					const muniMatch = muniPool.find((c) => c.kind === pLead.kind) ?? null;
					const allRefuseMuni =
						pLead.options.length > 0 &&
						pLead.options.every((opt) => {
							const ag = opt.against?.find((a) => a.area_key === inputs.catalogue.area.ars);
							return Boolean(ag && ag.share_percent === null && ag.reason);
						});
					if (
						pLead.turnout.basis !== "unknown" &&
						!allRefuseMuni &&
						muniMatch &&
						muniMatch.turnout.basis === pLead.turnout.basis
					) {
						const expectedMuniHeader = `${inputs.catalogue.area.name} (${t.basisShort[muniMatch.turnout.basis]})`;
						assert.ok(
							tab.headers.includes(expectedMuniHeader),
							`${label} (${locale}): place ${entry.slug} ${latestRef.slug} table must include municipality basis column "${expectedMuniHeader}", got ${JSON.stringify(tab.headers)}`,
						);
					}
					if (pLead.turnout.basis === "ballot_box") {
						const bbMuni = detail.ballot_box_result.find(
							(c) => c.kind === pLead.kind && c.turnout.basis === "ballot_box",
						);
						if (bbMuni?.options[0]) {
							const firstOpt = pLead.options[0];
							const mOpt = bbMuni.options.find(
								(m) => (m.party_key && m.party_key === firstOpt.party_key) || m.printed_name === firstOpt.printed_name,
							);
							const mAg = firstOpt.against?.find((a) => a.area_key === inputs.catalogue.area.ars);
							if (mOpt && !(mAg && mAg.share_percent === null)) {
								const expMuni = cleanBrief(
									formatSharePercent(mAg ? mAg.share_percent : mOpt.share_percent, mOpt.votes, locale),
								);
								assert.equal(
									tab.rows[0][3],
									expMuni,
									`${label} (${locale}): ballot-box place ${entry.slug} ${latestRef.slug} must use ballot_box_result`,
								);
							}
						}
					}
					for (const r of detail.references) {
						const pool = pLead.turnout.basis === "ballot_box" ? r.ballot_box_result : r.result;
						if (pool.some((c) => c.kind === pLead.kind)) {
							assert.ok(
								pText.includes(r.area.name[locale]),
								`${label} (${locale}): place ${entry.slug} dropped matching reference ${r.area.name[locale]}`,
							);
							assert.ok(
								pText.includes(fill(t.briefs.refColumnNote, { area: r.area.name[locale] })),
								`${label} (${locale}): place ${entry.slug} dropped refColumnNote for ${r.area.name[locale]}`,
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

		// 6. Council: official list, dates, majority, every member (with role & since date), seat changes, earlier councils, elsewhere.
		if (inputs.council) {
			const councilText = joinTopic("council");
			assert.ok(
				councilText.includes(inputs.council.source_url),
				`${label} (${locale}): council dropped official source_url`,
			);
			const baseElectedIso = inputs.catalogue.elections.find((e) => e.slug === inputs.council.election)?.date ?? null;
			if (baseElectedIso) {
				assert.ok(
					councilText.includes(formatIsoDate(baseElectedIso, locale)),
					`${label} (${locale}): council dropped election date ${baseElectedIso}`,
				);
			}
			assert.ok(
				councilText.includes(formatIsoDate(inputs.council.as_of, locale)),
				`${label} (${locale}): council dropped checked date ${inputs.council.as_of}`,
			);
			const expectedMajority = fill(t.council.majorityLabel, {
				majority: formatCount(inputs.council.seats.majority, locale),
			});
			assert.ok(
				councilText.includes(cleanBrief(expectedMajority)),
				`${label} (${locale}): council dropped majority "${expectedMajority}"`,
			);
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
				if (m.since && (!baseElectedIso || m.since !== baseElectedIso)) {
					assert.ok(
						hits[0].includes(formatIsoDate(m.since, locale)),
						`${label} (${locale}): dropped since date for ${m.name}`,
					);
				}
			}
			for (const ch of inputs.council.changes) {
				const dateStr = ch.date ? formatIsoDate(ch.date, locale) : null;
				const notePart = ch.note ? cleanBrief(ch.note[locale]) : ch.group;
				const hits = memberLines.filter((l) => l.includes(notePart) && (!dateStr || l.includes(dateStr)));
				assert.equal(hits.length, 1, `${label} (${locale}): council change "${notePart}" (${dateStr}) expected once`);
			}
			for (const prev of inputs.council.earlier) {
				assert.ok(
					councilText.includes(`- ${isoYear(prev.date)}:`),
					`${label} (${locale}): council dropped earlier council ${prev.date}`,
				);
			}
			for (const ew of inputs.council.elsewhere) {
				assert.ok(
					councilText.includes(ew.title[locale]) && councilText.includes(ew.url),
					`${label} (${locale}): council dropped elsewhere entry ${ew.title[locale]}`,
				);
			}
		}

		// 6b. Glossary terms: every term and its definition appear in terms brief.
		const termsText = joinTopic("terms");
		for (const entry of t.glossary.terms) {
			assert.ok(
				termsText.includes(entry.term),
				`${label} (${locale}): terms brief dropped glossary term "${entry.term}"`,
			);
			assert.ok(
				termsText.includes(cleanBrief(entry.definition)),
				`${label} (${locale}): terms brief dropped definition for glossary term "${entry.term}"`,
			);
		}

		// 7. Gaps & unresolved places: all present exactly once with missing-coverage label (in gaps files or inline overview).
		const hasGapsTopic = nonIndex.some((f) => f.topic === "gaps");
		const gapsHostText = hasGapsTopic ? joinTopic("gaps") : ov.text;
		for (const g of inputs.catalogue.gaps) {
			const expectedNeedle = `– ${gapMissingLabel(g.kind, g.missing, locale)}: ${cleanBrief(g.note[locale])}`;
			assert.equal(
				countOccurrences(gapsHostText, expectedNeedle),
				1,
				`${label} (${locale}): gap "${expectedNeedle.slice(0, 45)}" expected once`,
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

	// 2. Enriched fixture (vanished party, summed-valid note, ref.reason, preliminary status, seats_only, history notes, 2 earlier councils, ballot-box diff)
	const rich = await loadEnrichedFixtureInputs();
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
