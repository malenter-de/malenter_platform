// Integrity & regression tests for wa-ai-briefs (reproducing review_1 findings
// H1, M1-M4, L1-L5, L7): cell-by-cell figure verification, folded options,
// reference labeling, place/overview vote kinds, 24-gap overview + <=2-file
// prompts, self-contained split parts, references_reason, compact /aktuell.json,
// same-year turnout labels, 60-gap / 180-member splitting, and direct-votes note.

import assert from "node:assert/strict";
import { test } from "node:test";
import { buildAktuellManifest } from "../src/lib/aktuell.ts";
import { buildAskAiExampleQuestions, buildAskAiPrompt, MAX_ASK_AI_PROMPT_CHARS } from "../src/lib/ask-ai.ts";
import { MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS, renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { formatCount, formatPercent, formatSharePercent } from "../src/lib/format.ts";
import {
	assertAllHeadRules,
	buildSynthetic60WithGaps,
	cleanBrief,
	expectedChangeCell,
	FIXTURE_SITE,
	loadFixtureInputs,
	parseFirstTable,
	splitH2Sections,
	splitH3Sections,
} from "./helpers/ai-briefs-fixture.mjs";

test("H1: every option (including folded: true) appears by name and exact votes in kind and place briefs", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const btw25 = inputs.detailsBySlug.get("bundestagswahl-2025");

	for (const locale of ["de", "en"]) {
		const fedText = pair[locale]
			.filter((f) => f.topic === "kind:federal" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		assert.doesNotMatch(
			fedText,
			/\|\s*(?:Übrige|Other)\s*\(\d+\)\s*\|/,
			`${locale}: folded options must not be hidden`,
		);

		const btwSec = splitH2Sections(fedText).find((s) => s.heading.includes("2025"));
		assert.ok(btwSec, `${locale}: missing 2025 federal section`);
		const subSections = splitH3Sections(btwSec.lines).filter((s) => s.heading !== null);
		assert.equal(subSections.length, btw25.result.length);

		for (const contest of btw25.result) {
			for (const opt of contest.options) {
				if (opt.votes === null) continue;
				const name = opt.printed_short ?? opt.printed_name;
				const votesStr = cleanBrief(formatCount(opt.votes, locale));
				assert.ok(
					btwSec.lines.some((l) => l.includes(`|${name}|`) && l.includes(`|${votesStr}|`)),
					`${locale}: folded/unfolded option "${name}" (${votesStr}) missing from 2025 federal section`,
				);
			}
		}

		// Place brief must also include folded options (not collapse them into Übrige/Other).
		const placesText = pair[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		assert.doesNotMatch(
			placesText,
			/\|\s*(?:Übrige|Other)\s*\(\d+\)\s*\|/,
			`${locale}: place brief must not fold parties`,
		);
		const place0 = btw25.places[0];
		const placeSec = splitH2Sections(placesText).find((s) => s.heading.startsWith(place0.name));
		assert.ok(placeSec, `${locale}: missing place section for ${place0.name}`);
		for (const opt of place0.contests[0].options) {
			if (opt.votes === null) continue;
			const name = opt.printed_short ?? opt.printed_name;
			const votesStr = cleanBrief(formatCount(opt.votes, locale));
			assert.ok(
				placeSec.lines.some((l) => l.includes(`|${name}|`) && l.includes(`|${votesStr}|`)),
				`${locale}: place option "${name}" (${votesStr}) missing from ${place0.name}`,
			);
		}
	}
});

test("M1: larger reference area turnout carries turnout wording and reference columns mark the whole area", async () => {
	const inputs = await loadFixtureInputs();
	const btw25 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2025"));
	const refArea = { level: "country", key: "000000000000", name: { de: "Musterland", en: "Sample Country" } };
	const makeRefContest = (c) => ({
		kind: c.kind,
		turnout: { ...c.turnout, turnout_percent: 82.5, ballot_box_percent: 55.2 },
		options: c.options.map((o) => ({
			party_key: o.party_key,
			alliance_key: null,
			printed_short: o.printed_short ?? o.printed_name,
			votes: (o.votes ?? 100) * 1000,
			share_percent: o.share_percent ?? 5,
		})),
	});
	btw25.references = [
		{
			area: refArea,
			result: btw25.result.map(makeRefContest),
			ballot_box_result: btw25.ballot_box_result.map(makeRefContest),
			reason: null,
			source_id: "ref-test",
		},
	];
	inputs.detailsBySlug.set("bundestagswahl-2025", btw25);

	const pair = renderCompactBriefsPair(inputs);
	const fedDe = pair.de.find((f) => f.topic === "kind:federal" && !f.isIndex);
	const fedEn = pair.en.find((f) => f.topic === "kind:federal" && !f.isIndex);

	// Turnout line must introduce reference turnout with the turnout word, not bare "Musterland: 82,5 %".
	assert.match(fedDe.text, /Wahlbeteiligung Musterland[^:\n]*:\s*82,5 %/);
	assert.match(fedEn.text, /Turnout Sample Country[^:\n]*:\s*82\.5%/);
	// Reference column header must mark the whole reference area and file must state that clearly.
	assert.match(fedDe.text, /\|Musterland \(Gesamtgebiet\)\|/);
	assert.match(fedEn.text, /\|Sample Country \(whole area\)\|/);
	assert.match(fedDe.text, /gesamte[ns]? (?:Gebiet|Vergleichsgebiet)/i);
	assert.match(fedEn.text, /whole (?:area|reference area)/i);
});

test("M2: overview and places name the vote kind for multi-contest elections and places include first votes", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const btw25 = inputs.detailsBySlug.get("bundestagswahl-2025");

	for (const [locale, secondLabel, firstLabel] of [
		["de", "Zweitstimme", "Erststimme"],
		["en", "Second vote", "First vote"],
	]) {
		const overview = pair[locale].find((f) => f.topic === "overview" && !f.isIndex);
		assert.ok(overview.text.includes(secondLabel), `${locale}: overview must name "${secondLabel}"`);

		const placesText = pair[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const place0 = btw25.places[0];
		const placeSec = splitH2Sections(placesText).find((s) => s.heading.startsWith(place0.name));
		assert.ok(placeSec, `${locale}: missing section for ${place0.name}`);
		const subs = splitH3Sections(placeSec.lines).filter((s) => s.heading !== null);
		assert.ok(
			subs.some((s) => s.heading.includes(secondLabel)),
			`${locale}: place headings must name "${secondLabel}"`,
		);
		const firstSub = subs.find((s) => s.heading.includes(firstLabel));
		assert.ok(firstSub, `${locale}: place brief must include "${firstLabel}" contest for ${place0.name}`);

		const firstOpt = place0.contests.find((c) => c.kind === "first_vote").options[0];
		const table = parseFirstTable(firstSub.lines);
		assert.ok(table, `${locale}: missing table in first-vote place section`);
		const row = table.rows.find((r) => r[0] === (firstOpt.printed_short ?? firstOpt.printed_name));
		assert.ok(row, `${locale}: missing first-vote option row in place brief`);
		assert.equal(row[2], cleanBrief(formatCount(firstOpt.votes, locale)));
	}

	// If a place lacks one of the election's contests, the place brief explicitly says so.
	const missingFirstInputs = await loadFixtureInputs();
	const btwCopy = structuredClone(missingFirstInputs.detailsBySlug.get("bundestagswahl-2025"));
	btwCopy.places[0].contests = btwCopy.places[0].contests.filter((c) => c.kind !== "first_vote");
	missingFirstInputs.detailsBySlug.set("bundestagswahl-2025", btwCopy);
	const pairMissing = renderCompactBriefsPair(missingFirstInputs);
	assert.match(pairMissing.de.find((f) => f.topic === "places").text, /Erststimme:.*nicht gesondert ausgewiesen/);
	assert.match(pairMissing.en.find((f) => f.topic === "places").text, /First vote:.*not reported separately/);
});

test("M3: with 60 elections and 24 long gaps, /wahlen-kompakt.txt holds latest elections and each example prompt names <= 2 files", async () => {
	const inputs = await loadFixtureInputs();
	const big24 = buildSynthetic60WithGaps(inputs, 24);
	const pair = renderCompactBriefsPair(big24);

	assert.equal(pair.de.length, pair.en.length);
	for (const [locale, overviewPath, endMarker] of [
		["de", "/wahlen-kompakt.txt", "Ende der Datei"],
		["en", "/en/elections-brief.txt", "End of file"],
	]) {
		const overview = pair[locale].find((f) => f.path === overviewPath);
		assert.ok(overview, `${locale}: missing ${overviewPath}`);
		assert.ok(!overview.isIndex, `${locale}: ${overviewPath} must hold latest elections directly, not be an index`);
		assert.ok(overview.chars <= MAX_BRIEF_FILE_CHARS);
		assert.equal(overview.text.trimEnd().split("\n").at(-1), endMarker);
		assert.match(overview.text, /2025/);
		assertAllHeadRules(overview.text, locale, overview.path);

		for (const f of pair[locale]) {
			assert.ok(f.chars <= MAX_BRIEF_FILE_CHARS, `${f.path}: ${f.chars} > limit`);
			assert.ok(f.headChars <= MAX_BRIEF_HEAD_CHARS, `${f.path}: head ${f.headChars} > limit`);
			assert.equal(f.text.trimEnd().split("\n").at(-1), endMarker, `${f.path}: wrong last line`);
			assertAllHeadRules(f.text, locale, f.path);
		}

		const prompt = buildAskAiPrompt(locale, big24.catalogue.area.name, FIXTURE_SITE, pair[locale]);
		assert.ok(prompt.length <= MAX_ASK_AI_PROMPT_CHARS, `${locale}: prompt ${prompt.length} > limit`);

		const questions = buildAskAiExampleQuestions({
			locale,
			site: FIXTURE_SITE,
			catalogue: big24.catalogue,
			placeList: big24.placeList,
			council: big24.council,
			files: pair[locale],
		});
		assert.equal(questions.length, 3);
		for (const q of questions) {
			const urls = [...q.copyText.matchAll(/https:\/\/wahlen\.erlenhagen\.example\/[^\s]+/g)].map((m) => m[0]);
			assert.ok(
				urls.length >= 1 && urls.length <= 2,
				`${locale} ${q.id}: expected 1–2 brief URLs, got ${urls.length} (${urls.join(", ")})`,
			);
		}
	}
});

test("M4: cell-by-cell verification matches every election, place, and turnout figure (and catches nulls never printed as 0)", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);

	for (const locale of ["de", "en"]) {
		for (const file of pair[locale]) {
			assertAllHeadRules(file.text, locale, file.path);
		}

		// 1. Every published election's basis, turnout facts, and party rows cell by cell.
		for (const ref of inputs.catalogue.elections) {
			const detail = inputs.detailsBySlug.get(ref.slug);
			const kindText = pair[locale]
				.filter((f) => f.topic === `kind:${ref.kind}` && !f.isIndex)
				.map((f) => f.text)
				.join("\n");
			const sec = splitH2Sections(kindText).find((s) => s.heading.includes(ref.title[locale]));
			assert.ok(sec, `${locale}: missing election section for ${ref.slug}`);

			const subSections =
				detail.result.length > 1
					? splitH3Sections(sec.lines).filter((s) => s.heading !== null)
					: [{ heading: null, lines: sec.lines }];
			assert.equal(subSections.length, detail.result.length, `${locale} ${ref.slug}: contest count mismatch`);

			const leadIdx = Math.max(
				0,
				detail.result.findIndex((c) => c.leads),
			);
			const orderedContests = [detail.result[leadIdx], ...detail.result.filter((_, idx) => idx !== leadIdx)];

			for (let ci = 0; ci < orderedContests.length; ci++) {
				const contest = orderedContests[ci];
				const sub = subSections[ci];
				const joined = sub.lines.join("\n");

				assert.match(joined, locale === "de" ? /^Gezählt:/m : /^Counted:/m, `${locale} ${ref.slug}: missing basis`);

				const to = contest.turnout;
				const expEntitled = cleanBrief(formatCount(to.entitled, locale));
				const expVoters = cleanBrief(formatCount(to.voters, locale));
				const expInvalid = to.invalid === null ? "–" : cleanBrief(formatCount(to.invalid, locale));
				assert.ok(
					joined.includes(locale === "de" ? `Wahlberechtigte: ${expEntitled}` : `Entitled: ${expEntitled}`),
					`${locale} ${ref.slug}: entitled mismatch`,
				);
				assert.ok(
					joined.includes(locale === "de" ? `Wählende: ${expVoters}` : `Voters: ${expVoters}`),
					`${locale} ${ref.slug}: voters mismatch`,
				);
				assert.ok(
					joined.includes(locale === "de" ? `Ungültig: ${expInvalid}` : `Invalid: ${expInvalid}`),
					`${locale} ${ref.slug}: invalid mismatch (expected ${expInvalid})`,
				);

				const table = parseFirstTable(sub.lines);
				assert.ok(table, `${locale} ${ref.slug}: missing party table`);
				assert.equal(table.rows.length, contest.options.length, `${locale} ${ref.slug}: option row count mismatch`);
				const hasChangeCol = table.headers.some((h) => h.startsWith(locale === "de" ? "Veränd." : "Change"));
				for (let oi = 0; oi < contest.options.length; oi++) {
					const opt = contest.options[oi];
					const row = table.rows[oi];
					assert.equal(row[0], opt.printed_short ?? opt.printed_name, `${locale} ${ref.slug} row ${oi}: party`);
					assert.equal(
						row[1],
						cleanBrief(formatSharePercent(opt.share_percent, opt.votes, locale)),
						`${locale} ${ref.slug} row ${oi}: share`,
					);
					assert.equal(row[2], cleanBrief(formatCount(opt.votes, locale)), `${locale} ${ref.slug} row ${oi}: votes`);
					if (hasChangeCol) {
						assert.equal(row[3], expectedChangeCell(opt, locale), `${locale} ${ref.slug} row ${oi}: signed change`);
					}
				}
			}
		}

		// 2. Place table keeps place share distinct from municipality share cell by cell.
		const placesText = pair[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const btw25 = inputs.detailsBySlug.get("bundestagswahl-2025");
		const p0 = btw25.places[0];
		const pSec = splitH2Sections(placesText).find((s) => s.heading.startsWith(p0.name));
		assert.ok(pSec, `${locale}: missing place section`);
		const pSubs = splitH3Sections(pSec.lines).filter((s) => s.heading !== null);
		const p2ndSub = pSubs.find((s) => s.heading.includes(btw25.election.title[locale]));
		assert.ok(p2ndSub, `${locale}: missing federal place contest`);
		const pTable = parseFirstTable(p2ndSub.lines);
		const muniBb = btw25.ballot_box_result.find((c) => c.kind === "second_vote");
		for (let i = 0; i < p0.contests[0].options.length; i++) {
			const opt = p0.contests[0].options[i];
			const row = pTable.rows[i];
			assert.equal(row[1], cleanBrief(formatSharePercent(opt.share_percent, opt.votes, locale)));
			assert.equal(row[2], cleanBrief(formatCount(opt.votes, locale)));
			const muniOpt = muniBb.options.find(
				(m) => (m.party_key && m.party_key === opt.party_key) || m.printed_name === opt.printed_name,
			);
			const expMuni = cleanBrief(formatSharePercent(muniOpt?.share_percent ?? null, muniOpt?.votes ?? null, locale));
			assert.equal(row[3], expMuni, `${locale}: place municipality column must match municipality share, not place`);
		}

		// 3. Turnout table rows cell by cell (null turnout/invalid -> "–", never "0").
		const turnoutText = pair[locale]
			.filter((f) => f.topic === "turnout" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const turnoutSecs = splitH2Sections(turnoutText);
		assert.equal(turnoutSecs.length, inputs.turnoutHistory.series.length);
		for (let si = 0; si < inputs.turnoutHistory.series.length; si++) {
			const series = inputs.turnoutHistory.series[si];
			const table = parseFirstTable(turnoutSecs[si].lines);
			assert.equal(table.rows.length, series.points.length);
			for (let pi = 0; pi < series.points.length; pi++) {
				const to = series.points[pi].turnout;
				const row = table.rows[pi];
				assert.equal(row[2], cleanBrief(formatCount(to.entitled, locale)));
				assert.equal(row[3], cleanBrief(formatCount(to.voters, locale)));
				if (to.basis === "all" && to.turnout_percent !== null) {
					assert.equal(row[4], cleanBrief(formatPercent(to.turnout_percent, locale)));
				} else if ((to.basis === "ballot_box" || to.basis === "without_postal") && to.ballot_box_percent != null) {
					assert.ok(row[4].startsWith(cleanBrief(formatPercent(to.ballot_box_percent, locale))));
				} else if (
					to.turnout_reason ||
					to.basis === "without_postal" ||
					to.basis === "ballot_box" ||
					to.basis === "unknown"
				) {
					assert.equal(
						row[4],
						locale === "de" ? "nicht genannt" : "withheld",
						`${locale}: withheld turnout must not print "–" or 0`,
					);
				} else {
					assert.equal(row[4], "–", `${locale}: missing turnout without reason must be "–", never 0`);
				}
				assert.equal(row[7], to.invalid === null ? "–" : cleanBrief(formatCount(to.invalid, locale)));
			}
		}
	}

	// 4. Explicit null-invalid and unreasoned null-turnout check: missing values render as "–" (never "0").
	const nullInvalidInputs = await loadFixtureInputs();
	const gem23 = structuredClone(nullInvalidInputs.detailsBySlug.get("gemeindewahl-2023"));
	gem23.result[0].turnout.invalid = null;
	gem23.result[0].turnout.turnout_percent = null;
	gem23.result[0].turnout.turnout_reason = null;
	nullInvalidInputs.detailsBySlug.set("gemeindewahl-2023", gem23);
	const gemSeries = nullInvalidInputs.turnoutHistory.series.find((s) => s.kind === "municipal_council");
	gemSeries.points[0].turnout.invalid = null;
	gemSeries.points[0].turnout.turnout_percent = null;
	gemSeries.points[0].turnout.turnout_reason = null;
	const nullPair = renderCompactBriefsPair(nullInvalidInputs);
	for (const locale of ["de", "en"]) {
		const muniText = nullPair[locale].find((f) => f.topic === "kind:municipal_council").text;
		assert.ok(
			muniText.includes(locale === "de" ? "Ungültig: –" : "Invalid: –"),
			`${locale}: null invalid must render as "–", never 0`,
		);
		const tText = nullPair[locale].find((f) => f.topic === "turnout").text;
		const muniSec = splitH2Sections(tText).find((s) =>
			s.heading.includes(locale === "de" ? "Gemeindewahl" : "Municipal council"),
		);
		const tTable = parseFirstTable(muniSec.lines);
		assert.equal(tTable.rows[0][4], "–", `${locale}: unreasoned null turnout must be "–", never 0`);
		assert.equal(tTable.rows[0][7], "–", `${locale}: turnout table null invalid must be "–", never 0`);
	}
});

test("L1: every file containing a '–' cell carries the missing-value legend and split kind parts keep history notes", async () => {
	const inputs = await loadFixtureInputs();
	const big24 = buildSynthetic60WithGaps(inputs, 24);
	const pair = renderCompactBriefsPair(big24);

	for (const [locale, legendRe, noteNeedle] of [
		["de", /Hinweis: „–“/, "Historische Anmerkung für frühere Jahre"],
		["en", /Note: "–"/, "Historical note covering earlier years"],
	]) {
		for (const file of pair[locale]) {
			if (file.isIndex) continue;
			if (/\|\s*–\s*\||:\s*–(?:\s|$)/.test(file.text)) {
				assert.match(file.text, legendRe, `${file.path}: uses "–" without the legend`);
			}
		}
		const fedParts = pair[locale].filter((f) => f.topic === "kind:federal" && !f.isIndex);
		assert.ok(fedParts.length >= 2, `${locale}: expected multi-part federal brief`);
		for (const part of fedParts) {
			assert.ok(part.text.includes(noteNeedle), `${part.path}: missing history note in split part`);
		}
	}
});

test("L2: detail.references_reason is printed in kind and place briefs when no matching reference area exists", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const btw25 = inputs.detailsBySlug.get("bundestagswahl-2025");

	for (const locale of ["de", "en"]) {
		const reason = btw25.references_reason[locale];
		const fedText = pair[locale]
			.filter((f) => f.topic === "kind:federal" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const placesText = pair[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		assert.ok(fedText.includes(reason), `${locale}: kind brief dropped references_reason`);
		assert.ok(placesText.includes(reason), `${locale}: places brief dropped references_reason`);
	}
});

test("L3: /aktuell.json is compact, lists briefs before elections, and omits unindexed directory URLs", async () => {
	const inputs = await loadFixtureInputs();
	const big24 = buildSynthetic60WithGaps(inputs, 24);
	const pair = renderCompactBriefsPair(big24);
	const manifest = buildAktuellManifest({
		site: FIXTURE_SITE,
		catalogue: big24.catalogue,
		briefsDe: pair.de,
		briefsEn: pair.en,
	});
	const serialized = JSON.stringify(manifest);

	assert.equal("api_prefix_url" in manifest, false, "Must not emit unindexed directory URL api_prefix_url");
	assert.equal("dataset_prefix_url" in manifest, false, "Must not emit unindexed directory URL dataset_prefix_url");
	assert.ok(serialized.indexOf('"briefs"') < serialized.indexOf('"elections"'), "briefs must precede elections");
	assert.ok(
		serialized.length < 20_000,
		`/aktuell.json on 60 elections is ${serialized.length} bytes (expected < 20000)`,
	);
});

test("L4: two ballots of the same kind in one year get distinct row labels in the turnout brief", async () => {
	const inputs = await loadFixtureInputs();
	const firstPt = structuredClone(inputs.turnoutHistory.series[0].points[0]);
	const runoffPt = structuredClone(firstPt);
	firstPt.election = "bundestagswahl-2025";
	firstPt.date = "2025-02-23";
	runoffPt.election = "bundestagswahl-2025-runoff";
	runoffPt.date = "2025-03-09";
	inputs.turnoutHistory.series[0].points = [firstPt, runoffPt];

	const pair = renderCompactBriefsPair(inputs);
	for (const locale of ["de", "en"]) {
		const turnout = pair[locale].find((f) => f.topic === "turnout" && !f.isIndex);
		const sec = splitH2Sections(turnout.text)[0];
		const table = parseFirstTable(sec.lines);
		assert.equal(table.rows.length, 2);
		assert.notEqual(
			table.rows[0][0],
			table.rows[1][0],
			`${locale}: same-year ballots received identical label "${table.rows[0][0]}"`,
		);
	}
});

test("L5: 60 long gaps and a 180-member council split cleanly instead of aborting the build", async () => {
	const inputs = await loadFixtureInputs();
	const huge = buildSynthetic60WithGaps(inputs, 60);
	huge.council.members = Array.from({ length: 180 }, (_, i) => ({
		...inputs.council.members[i % inputs.council.members.length],
		group: "Große Fraktion",
		name: `Abgeordnete Person ${i + 1}`,
	}));

	const pair = renderCompactBriefsPair(huge);
	assert.equal(pair.de.length, pair.en.length);
	for (const [locale, endMarker] of [
		["de", "Ende der Datei"],
		["en", "End of file"],
	]) {
		for (const file of pair[locale]) {
			assert.ok(file.chars <= MAX_BRIEF_FILE_CHARS, `${file.path}: ${file.chars} > limit`);
			assert.ok(file.headChars <= MAX_BRIEF_HEAD_CHARS, `${file.path}: head ${file.headChars} > limit`);
			assert.equal(file.text.trimEnd().split("\n").at(-1), endMarker, `${file.path}: wrong last line`);
		}
		const councilText = pair[locale]
			.filter((f) => f.topic === "council" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		assert.ok(councilText.includes("Abgeordnete Person 180"), `${locale}: missing 180th council member`);
	}
});

test("L7: overview direct-votes line explicitly says results are on the page only (not in the text files)", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const ovDe = pair.de.find((f) => f.topic === "overview" && !f.isIndex);
	const ovEn = pair.en.find((f) => f.topic === "overview" && !f.isIndex);

	assert.match(ovDe.text, /Abstimmungen.*nur auf der Seite.*\/abstimmungen\//i);
	assert.match(ovEn.text, /Direct votes.*on the page.*\/en\/direct-votes\/.*only/i);
});
