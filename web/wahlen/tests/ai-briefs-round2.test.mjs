// Round-2 integrity & regression tests reproducing review_round2 findings
// M1 (extended cell-by-cell coverage), M2 (comparison.reason), L1 (against[].reason
// & place turnout_reason), L2 (split council question), L3 (compared election in
// change header), and Req 5 addition (/daten/wahlen/aktuell/ + served /openapi.yaml).

import assert from "node:assert/strict";
import { test } from "node:test";
import { parse as parseYaml } from "yaml";
import { copy } from "../src/copy/index.ts";
import { buildAktuellManifest } from "../src/lib/aktuell.ts";
import { buildAskAiExampleQuestions } from "../src/lib/ask-ai.ts";
import { renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { buildDataGuideModel, renderLlmsTxt } from "../src/lib/data-models.ts";
import { formatCount, formatIsoDate, formatPercent, formatSharePercent, formatSignedCount } from "../src/lib/format.ts";
import { bindWahlenOpenApiServer, readWahlenOpenApiSpec } from "../src/lib/release-files.ts";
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

const fixturePortal = {
	projectName: "erlenhagen.example",
	siteUrl: FIXTURE_SITE,
	siteHost: "wahlen.erlenhagen.example",
	projectHome: "https://erlenhagen.example",
	sourceCode: "https://github.com/example/erlenhagen",
	imprint: { de: "https://erlenhagen.example/impressum/", en: "https://erlenhagen.example/en/legal/" },
	privacy: { de: "https://erlenhagen.example/datenschutz/", en: "https://erlenhagen.example/en/privacy/" },
};

test("M1: extended cell-by-cell checks cover overview, council, full turnout line, full turnout table, seats line, and every place", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);

	for (const locale of ["de", "en"]) {
		// 1. Overview table: turnout and exact top-3 party shares & votes per kind.
		const ov = pair[locale].find((f) => f.topic === "overview" && !f.isIndex);
		const latestSec = splitH2Sections(ov.text)[0];
		const ovTable = parseFirstTable(latestSec.lines);
		assert.ok(ovTable && ovTable.rows.length === 3, `${locale}: overview latest table missing`);

		const seenKinds = new Set();
		const latestRefs = [];
		for (const ref of inputs.catalogue.elections) {
			if (!seenKinds.has(ref.kind)) {
				seenKinds.add(ref.kind);
				latestRefs.push(ref);
			}
		}
		for (let i = 0; i < latestRefs.length; i++) {
			const ref = latestRefs[i];
			const detail = inputs.detailsBySlug.get(ref.slug);
			const lead = detail.result.find((c) => c.leads) ?? detail.result[0];
			const row = ovTable.rows[i];
			assert.equal(row[2], formatIsoDate(ref.date, locale), `${locale} overview ${ref.slug}: date mismatch`);
			assert.equal(
				row[3],
				copy[locale].basisShort[lead.turnout.basis],
				`${locale} overview ${ref.slug}: basis mismatch`,
			);
			const expTurnout =
				lead.turnout.basis === "all" && lead.turnout.turnout_percent !== null
					? cleanBrief(formatPercent(lead.turnout.turnout_percent, locale))
					: locale === "de"
						? "keine Angabe"
						: "not stated";
			assert.equal(row[4], expTurnout, `${locale} overview ${ref.slug}: turnout mismatch`);
			const expStrongest = lead.options
				.slice(0, 3)
				.map((opt) => {
					const name = opt.printed_short ?? opt.printed_name;
					const share = cleanBrief(formatSharePercent(opt.share_percent, opt.votes, locale));
					return `${name} ${share} (${cleanBrief(formatCount(opt.votes, locale))})`;
				})
				.join(", ");
			assert.equal(row[5], expStrongest, `${locale} overview ${ref.slug}: strongest results mismatch`);
		}

		// 2. Council: seats, direct seats, seat change, and earlier council totals & majorities.
		const councilFile = pair[locale].find((f) => f.topic === "council" && !f.isIndex);
		const councilSecs = splitH2Sections(councilFile.text);
		const seatTable = parseFirstTable(councilSecs[0].lines);
		assert.ok(seatTable, `${locale}: missing council seat table`);
		for (let i = 0; i < inputs.council.seats.groups.length; i++) {
			const g = inputs.council.seats.groups[i];
			const row = seatTable.rows[i];
			assert.equal(row[0], g.name, `${locale} council row ${i}: group`);
			assert.equal(row[1], cleanBrief(formatCount(g.seats, locale)), `${locale} council ${g.name}: seats`);
			if (g.direct_seats !== null) {
				assert.equal(row[2], cleanBrief(formatCount(g.direct_seats, locale)), `${locale} council ${g.name}: direct`);
			}
			if (g.seat_change !== null && g.seat_change !== undefined) {
				assert.equal(row[3], cleanBrief(formatSignedCount(g.seat_change, locale)), `${locale} council ${g.name}: diff`);
			}
		}
		const earlierSec = councilSecs.find((s) =>
			/Frühere Gemeindevertretungen|Earlier municipal councils/i.test(s.heading),
		);
		assert.ok(earlierSec, `${locale}: missing earlier councils section`);
		for (const entry of inputs.council.earlier) {
			const year = entry.date.slice(0, 4);
			const line = earlierSec.lines.find((l) => l.startsWith(`- ${year}:`));
			assert.ok(line, `${locale}: missing earlier council line for ${year}`);
			const expTot = cleanBrief(formatCount(entry.seats.total, locale));
			const expMaj = cleanBrief(formatCount(entry.seats.majority, locale));
			const expGroups = entry.seats.groups
				.map((g) => `${g.name} ${cleanBrief(formatCount(g.seats, locale))}`)
				.join(", ");
			assert.ok(
				line.includes(
					locale === "de" ? `${expTot} Sitze (Mehrheit ab ${expMaj})` : `${expTot} seats (majority from ${expMaj})`,
				) && line.includes(expGroups),
				`${locale}: earlier council ${year} mismatch in "${line}" (expected groups: ${expGroups})`,
			);
		}

		// 3. Every election file: full turnout line (valid, turnout %, with_card % & count) + Sitze/Seats line.
		for (const ref of inputs.catalogue.elections) {
			const detail = inputs.detailsBySlug.get(ref.slug);
			const kindText = pair[locale]
				.filter((f) => f.topic === `kind:${ref.kind}` && !f.isIndex)
				.map((f) => f.text)
				.join("\n");
			const sec = splitH2Sections(kindText).find((s) => s.heading.includes(ref.title[locale]));
			assert.ok(sec, `${locale}: missing section for ${ref.slug}`);
			const subs =
				detail.result.length > 1
					? splitH3Sections(sec.lines).filter((s) => s.heading !== null)
					: [{ heading: null, lines: sec.lines }];
			const leadIdx = Math.max(
				0,
				detail.result.findIndex((c) => c.leads),
			);
			const ordered = [detail.result[leadIdx], ...detail.result.filter((_, idx) => idx !== leadIdx)];
			for (let ci = 0; ci < ordered.length; ci++) {
				const to = ordered[ci].turnout;
				const joined = subs[ci].lines.join("\n");
				const expBasisLine =
					locale === "de" ? `Gezählt: ${copy.de.basisShort[to.basis]}.` : `Counted: ${copy.en.basisShort[to.basis]}.`;
				assert.ok(
					joined.includes(expBasisLine),
					`${locale} ${ref.slug}: basis line mismatch (expected "${expBasisLine}")`,
				);
				const expValid = to.valid === null ? "–" : cleanBrief(formatCount(to.valid, locale));
				assert.ok(
					joined.includes(locale === "de" ? `Gültig: ${expValid}` : `Valid: ${expValid}`),
					`${locale} ${ref.slug}: valid mismatch`,
				);
				if (to.basis === "all" && to.turnout_percent !== null) {
					const expPct = cleanBrief(formatPercent(to.turnout_percent, locale));
					assert.ok(
						joined.includes(locale === "de" ? `Wahlbeteiligung: ${expPct}` : `Turnout: ${expPct}`),
						`${locale} ${ref.slug}: turnout % mismatch`,
					);
				}
				if (to.with_card_percent !== null && to.with_card !== null) {
					const expCard = `${cleanBrief(formatPercent(to.with_card_percent, locale))} (${cleanBrief(formatCount(to.with_card, locale))})`;
					assert.ok(
						joined.includes(locale === "de" ? `Mit Wahlschein: ${expCard}` : `Polling card: ${expCard}`),
						`${locale} ${ref.slug}: with_card mismatch`,
					);
				}
			}
			if (detail.seats) {
				const secJoined = sec.lines.join("\n");
				const expTot = cleanBrief(formatCount(detail.seats.total, locale));
				const expMaj = cleanBrief(formatCount(detail.seats.majority, locale));
				assert.ok(
					secJoined.includes(
						locale === "de"
							? `Sitze (${expTot}, Mehrheit ab ${expMaj}):`
							: `Seats (${expTot}, majority from ${expMaj}):`,
					),
					`${locale} ${ref.slug}: seats line total/majority mismatch`,
				);
			}
		}

		// 4. Turnout table: verify with_card % (col 5) and valid votes (col 6) on every row.
		const turnoutText = pair[locale].find((f) => f.topic === "turnout" && !f.isIndex).text;
		const tSecs = splitH2Sections(turnoutText);
		for (let si = 0; si < inputs.turnoutHistory.series.length; si++) {
			const series = inputs.turnoutHistory.series[si];
			const table = parseFirstTable(tSecs[si].lines);
			for (let pi = 0; pi < series.points.length; pi++) {
				const to = series.points[pi].turnout;
				const row = table.rows[pi];
				assert.equal(
					row[1],
					copy[locale].basisShort[to.basis],
					`${locale} turnout ${series.kind}[${pi}]: basis mismatch`,
				);
				const expCard = to.with_card_percent !== null ? cleanBrief(formatPercent(to.with_card_percent, locale)) : "–";
				const expValid = to.valid !== null ? cleanBrief(formatCount(to.valid, locale)) : "–";
				assert.equal(row[5], expCard, `${locale} turnout ${series.kind}[${pi}]: with_card mismatch`);
				assert.equal(row[6], expValid, `${locale} turnout ${series.kind}[${pi}]: valid mismatch`);
			}
		}

		// 5. EVERY place × EVERY published kind × EVERY contest: heading basis, turnout line, and all table columns.
		const placesText = pair[locale]
			.filter((f) => f.topic === "places" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const placeSecs = splitH2Sections(placesText);
		assert.equal(placeSecs.length, inputs.placeList.places.length, `${locale}: place count mismatch`);
		const kinds = publishedElectionKinds(inputs.catalogue);
		for (const entry of inputs.placeList.places) {
			const pSec = placeSecs.find((s) => s.heading.startsWith(entry.name));
			assert.ok(pSec, `${locale}: missing section for place ${entry.name}`);
			const expEntitled = cleanBrief(formatCount(entry.entitled, locale));
			assert.ok(
				pSec.lines[0].startsWith(`${expEntitled} `),
				`${locale} place ${entry.name}: entitled mismatch (expected ${expEntitled}, got "${pSec.lines[0]}")`,
			);
			const pSubs = splitH3Sections(pSec.lines).filter((s) => s.heading !== null);
			let subIdx = 0;
			for (const kind of kinds) {
				const latestRef = inputs.catalogue.elections.find((e) => {
					if (e.kind !== kind) return false;
					const d = inputs.detailsBySlug.get(e.slug);
					return d?.places.some((p) => p.slug === entry.slug && p.contests.some((c) => c.options.length > 0));
				});
				if (!latestRef) continue;
				const detail = inputs.detailsBySlug.get(latestRef.slug);
				const pResult = detail.places.find((p) => p.slug === entry.slug);
				const leadIdx = Math.max(
					0,
					pResult.contests.findIndex((c) => c.leads),
				);
				const orderedContests = [pResult.contests[leadIdx], ...pResult.contests.filter((_, idx) => idx !== leadIdx)];
				for (const pContest of orderedContests) {
					const sub = pSubs[subIdx++];
					assert.ok(sub, `${locale} place ${entry.name} ${latestRef.slug}: missing contest sub-section`);
					const expBasis = copy[locale].basisShort[pContest.turnout.basis];
					assert.ok(
						sub.heading.endsWith(`· ${expBasis}`),
						`${locale} place ${entry.name} ${latestRef.slug}: heading basis mismatch ("${sub.heading}", expected "${expBasis}")`,
					);
					const to = pContest.turnout;
					const toLine = sub.lines[0] ?? "";
					assert.ok(
						toLine.includes(
							locale === "de"
								? `Wahlberechtigte: ${cleanBrief(formatCount(to.entitled, locale))}`
								: `Entitled: ${cleanBrief(formatCount(to.entitled, locale))}`,
						) &&
							toLine.includes(
								locale === "de"
									? `Gültig: ${cleanBrief(formatCount(to.valid, locale))}`
									: `Valid: ${cleanBrief(formatCount(to.valid, locale))}`,
							),
						`${locale} place ${entry.name} ${latestRef.slug}: turnout line mismatch ("${toLine}")`,
					);
					const pTable = parseFirstTable(sub.lines);
					assert.equal(pTable.rows.length, pContest.options.length);
					const muniPool = to.basis === "ballot_box" ? detail.ballot_box_result : detail.result;
					const muniContest = muniPool.find((c) => c.kind === pContest.kind && c.turnout.basis === to.basis) ?? null;
					for (let oi = 0; oi < pContest.options.length; oi++) {
						const opt = pContest.options[oi];
						assert.equal(pTable.rows[oi][1], cleanBrief(formatSharePercent(opt.share_percent, opt.votes, locale)));
						assert.equal(pTable.rows[oi][2], cleanBrief(formatCount(opt.votes, locale)));
						if (muniContest && pContest.turnout.basis !== "unknown") {
							const muniOpt = muniContest.options.find(
								(m) => (m.party_key && m.party_key === opt.party_key) || m.printed_name === opt.printed_name,
							);
							const muniAgainst = opt.against?.find((a) => a.area_key === inputs.catalogue.area.ars);
							const expMuni =
								muniAgainst && muniAgainst.share_percent === null
									? muniAgainst.reason
										? copy[locale].briefs.notComparableCell
										: copy[locale].briefs.dash
									: cleanBrief(
											formatSharePercent(
												muniAgainst ? muniAgainst.share_percent : (muniOpt?.share_percent ?? null),
												muniOpt?.votes ?? null,
												locale,
											),
										);
							assert.equal(
								pTable.rows[oi][3],
								expMuni,
								`${locale} place ${entry.name} ${latestRef.slug} row ${oi}: muni share`,
							);
						}
					}
				}
			}
		}
	}
});

test("M2: missing change with comparison.reason prints page wording and exact reason instead of '–'", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const btw25 = inputs.detailsBySlug.get("bundestagswahl-2025");

	for (const locale of ["de", "en"]) {
		const fedText = pair[locale]
			.filter((f) => f.topic === "kind:federal" && !f.isIndex)
			.map((f) => f.text)
			.join("\n");
		const sec = splitH2Sections(fedText).find((s) => s.heading.includes("2025"));
		const subs = splitH3Sections(sec.lines).filter((s) => s.heading !== null);
		const leadIdx = Math.max(
			0,
			btw25.result.findIndex((c) => c.leads),
		);
		const ordered = [btw25.result[leadIdx], ...btw25.result.filter((_, idx) => idx !== leadIdx)];

		for (let ci = 0; ci < ordered.length; ci++) {
			const contest = ordered[ci];
			const sub = subs[ci];
			const table = parseFirstTable(sub.lines);
			const subText = sub.lines.join("\n");
			for (let oi = 0; oi < contest.options.length; oi++) {
				const opt = contest.options[oi];
				if (opt.comparison.points !== null || opt.comparison.votes !== null) continue;
				if (!opt.comparison.reason) continue;
				const row = table.rows[oi];
				assert.notEqual(row[3], "–", `${locale} ${opt.printed_name}: cell with comparison.reason must never print "–"`);
				assert.ok(
					subText.includes(cleanBrief(opt.comparison.reason[locale])),
					`${locale} ${opt.printed_name}: missing exact comparison.reason "${opt.comparison.reason[locale]}"`,
				);
			}
		}
	}
});

test("L1: against[].reason and place turnout.turnout_reason are printed in their own words", async () => {
	const inputs = await loadFixtureInputs();
	const btw25 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2025"));
	btw25.references = [];
	btw25.references_reason = null;
	const againstReason = {
		de: "Unterschiedliche Zählgrundlage zwischen beiden Gebieten.",
		en: "Different counting basis between the two areas.",
	};
	btw25.result[0].options[0].against = [
		{ area_key: "01", name: null, share_percent: null, points: null, reason: againstReason },
	];
	const placeTurnoutReason = {
		de: "Wahlbeteiligung für diesen Ortsteil nicht gesondert ausgewiesen.",
		en: "Turnout not reported separately for this place.",
	};
	btw25.places[0].contests[0].turnout.turnout_reason = placeTurnoutReason;
	btw25.places[0].contests[0].options[0].against = [
		{ area_key: "01", name: null, share_percent: null, points: null, reason: againstReason },
	];
	inputs.detailsBySlug.set("bundestagswahl-2025", btw25);

	const pair = renderCompactBriefsPair(inputs);
	for (const locale of ["de", "en"]) {
		const fedText = pair[locale].find((f) => f.topic === "kind:federal" && !f.isIndex).text;
		const placesText = pair[locale].find((f) => f.topic === "places" && !f.isIndex).text;
		assert.ok(fedText.includes(againstReason[locale]), `${locale}: kind brief dropped against[].reason`);
		assert.ok(placesText.includes(againstReason[locale]), `${locale}: places brief dropped against[].reason`);
		assert.ok(placesText.includes(placeTurnoutReason[locale]), `${locale}: places brief dropped turnout_reason`);
	}
});

test("L2: split 180-member council question covers every member (all parts or base index)", async () => {
	const inputs = await loadFixtureInputs();
	const huge = buildSynthetic60WithGaps(inputs, 24);
	huge.council.members = Array.from({ length: 180 }, (_, i) => ({
		...inputs.council.members[i % inputs.council.members.length],
		group: "Große Fraktion",
		name: `Abgeordnete Person ${i + 1}`,
	}));
	const pair = renderCompactBriefsPair(huge);

	for (const locale of ["de", "en"]) {
		const questions = buildAskAiExampleQuestions({
			locale,
			site: FIXTURE_SITE,
			catalogue: huge.catalogue,
			placeList: huge.placeList,
			council: huge.council,
			files: pair[locale],
		});
		const councilQ = questions.find((q) => q.topics.includes("council"));
		assert.ok(councilQ, `${locale}: missing council example question`);
		const urls = [...councilQ.copyText.matchAll(/https:\/\/wahlen\.erlenhagen\.example\/[^\s]+/g)].map(
			(m) => new URL(m[0]).pathname,
		);
		assert.ok(urls.length >= 1 && urls.length <= 2, `${locale}: expected 1–2 URLs, got ${urls.join(", ")}`);
		const selectedFiles = urls.map((p) => pair[locale].find((f) => f.path === p)).filter(Boolean);
		const namesIndex = selectedFiles.some((f) => f.isIndex && f.topic === "council");
		const combinedText = selectedFiles.map((f) => f.text).join("\n");
		const hasAll180 = combinedText.includes("Abgeordnete Person 180") && combinedText.includes("Abgeordnete Person 1");
		assert.ok(
			namesIndex || hasAll180,
			`${locale}: split council prompt (${urls.join(", ")}) omits later members instead of naming all parts or the index`,
		);
	}
});

test("M1: two-file example prompt speaks of 'eine Adresse' / 'an address', not one fixed address", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);

	for (const [locale, expectedPhrase, forbiddenPhrase] of [
		["de", "Falls sich eine Adresse nicht öffnen lässt", "Falls sich die Adresse nicht öffnen lässt"],
		["en", "If an address does not open", "If the address does not open"],
	]) {
		const baseFiles = pair[locale].filter((f) => f.topic !== "council");
		const origCouncil = pair[locale].find((f) => f.topic === "council" && !f.isIndex);
		assert.ok(origCouncil, `${locale}: expected fixture council brief`);
		const twoPartFiles = [
			...baseFiles,
			{ ...origCouncil, path: origCouncil.path.replace(/\.txt$/, "-1.txt"), part: `${origCouncil.part}-1` },
			{ ...origCouncil, path: origCouncil.path.replace(/\.txt$/, "-2.txt"), part: `${origCouncil.part}-2` },
		];
		const questions = buildAskAiExampleQuestions({
			locale,
			site: FIXTURE_SITE,
			catalogue: inputs.catalogue,
			placeList: inputs.placeList,
			council: inputs.council,
			files: twoPartFiles,
		});
		const councilQ = questions.find((q) => q.topics.includes("council"));
		assert.ok(councilQ, `${locale}: missing council example question`);
		const urls = [...councilQ.copyText.matchAll(/https:\/\/wahlen\.erlenhagen\.example\/[^\s]+/g)].map((m) => m[0]);
		assert.equal(urls.length, 2, `${locale}: expected two-file council prompt, got ${urls.join(", ")}`);
		assert.ok(councilQ.copyText.includes(expectedPhrase), `${locale}: two-file prompt missing "${expectedPhrase}"`);
		assert.equal(
			councilQ.copyText.includes(forbiddenPhrase),
			false,
			`${locale}: two-file prompt still says "${forbiddenPhrase}"`,
		);
	}
});

test("L3: change column header names the compared election year", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);

	for (const locale of ["de", "en"]) {
		const fedText = pair[locale].find((f) => f.topic === "kind:federal" && !f.isIndex).text;
		const sec2025 = splitH2Sections(fedText).find((s) => s.heading.includes("2025"));
		const table2025 = parseFirstTable(sec2025.lines);
		assert.match(table2025.headers[3], /2021/, `${locale}: 2025 change column header must name 2021`);

		const sec2021 = splitH2Sections(fedText).find((s) => s.heading.includes("2021"));
		const table2021 = parseFirstTable(sec2021.lines);
		assert.match(table2021.headers[3], /2017/, `${locale}: 2021 change column header must name 2017`);
	}
});

test("Req 5 addition (unit): /aktuell.json, llms.txt, and served /openapi.yaml support /daten/wahlen/aktuell/ and omit non-answering paths", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);

	// 1. /aktuell.json names the fixed /daten/wahlen/aktuell/ prefixes alongside the dated ones.
	const manifest = buildAktuellManifest({
		site: FIXTURE_SITE,
		catalogue: inputs.catalogue,
		briefsDe: pair.de,
		briefsEn: pair.en,
	});
	assert.equal(manifest.latest_api_prefix, "/daten/wahlen/aktuell/api");
	assert.equal(manifest.latest_dataset_prefix, "/daten/wahlen/aktuell/");
	assert.equal(
		manifest.latest_elections_url,
		`${FIXTURE_SITE}/daten/wahlen/aktuell/api/v1/elections/039990001001.json`,
	);

	// 2. llms.txt gives /daten/wahlen/aktuell/api for reading and the dated prefix for citing.
	for (const locale of ["de", "en"]) {
		const model = buildDataGuideModel({
			locale,
			site: FIXTURE_SITE,
			portal: fixturePortal,
			catalogue: inputs.catalogue,
			placeList: inputs.placeList,
			council: inputs.council,
			coming: inputs.coming,
			directVotes: inputs.directVotes,
			releaseFiles: [],
			briefs: pair[locale],
		});
		const llms = renderLlmsTxt(model, locale, FIXTURE_SITE);
		assert.ok(
			llms.includes(`${FIXTURE_SITE}/daten/wahlen/aktuell/api/v1/elections/039990001001.json`),
			`${locale} llms.txt must give fixed /daten/wahlen/aktuell/api URL for reading`,
		);
		assert.ok(llms.includes("/daten/wahlen/2026-03-01.1/api"), `${locale} llms.txt must keep dated prefix for citing`);
	}

	// 3. Served /openapi.yaml offers only paths that answer on this site (no /results, no running-server '/').
	const rawSpec = await readWahlenOpenApiSpec();
	const bound = bindWahlenOpenApiServer(
		rawSpec,
		`${FIXTURE_SITE}/daten/wahlen/2026-03-01.1/api`,
		"2026-03-01.1",
		`${FIXTURE_SITE}/daten/wahlen/aktuell/api`,
		{ hasPlaces: false, hasCouncil: false, hasComing: false, hasDirectVotes: false },
	);
	const doc = parseYaml(bound);
	assert.equal(doc.servers.length, 2, "Served openapi.yaml must list only the two static servers (no '/')");
	assert.equal(doc.servers[0].url, `${FIXTURE_SITE}/daten/wahlen/2026-03-01.1/api`);
	assert.equal(doc.servers[1].url, `${FIXTURE_SITE}/daten/wahlen/aktuell/api`);
	assert.equal("/v1/elections/{ars}/results" in doc.paths, false, "Must drop running-API-only /results path");
	assert.equal("/v1/elections/{ars}/places" in doc.paths, false, "Must drop absent /places path");
	assert.equal("/v1/elections/{ars}/council" in doc.paths, false, "Must drop absent /council path");
	assert.ok("/v1/elections/{ars}" in doc.paths, "Must keep present frozen paths");
});

test("R3-M1: overview prints result_status when latest election is preliminary or corrected", async () => {
	for (const status of ["preliminary", "corrected"]) {
		const inputs = await loadFixtureInputs();
		inputs.catalogue.elections[0] = { ...inputs.catalogue.elections[0], result_status: status };
		const d = structuredClone(inputs.detailsBySlug.get(inputs.catalogue.elections[0].slug));
		d.election = inputs.catalogue.elections[0];
		inputs.detailsBySlug.set(d.election.slug, d);
		const pair = renderCompactBriefsPair(inputs);
		for (const locale of ["de", "en"]) {
			const ov = pair[locale].find((f) => f.topic === "overview" && !f.isIndex);
			const ovTable = parseFirstTable(splitH2Sections(ov.text)[0].lines);
			const statusLabel = copy[locale].status[status];
			assert.ok(
				ovTable.rows[0][1].includes(statusLabel),
				`${locale} overview (${status}): expected "${statusLabel}" in "${ovTable.rows[0][1]}"`,
			);
		}
	}
});

test("R3-L1: refused against[].reason next to an existing reference column prints reason instead of '–'", async () => {
	const inputs = await loadFixtureInputs();
	const btw25 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2025"));
	const refArea = { level: "country", key: "000000000000", name: { de: "Musterland", en: "Sample Country" } };
	const makeRef = (c) => ({
		kind: c.kind,
		turnout: { ...c.turnout, turnout_percent: 80.5, ballot_box_percent: 55.2 },
		options: c.options.slice(0, 2).map((o) => ({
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
			result: btw25.result.map(makeRef),
			ballot_box_result: btw25.ballot_box_result.map(makeRef),
			reason: null,
			source_id: "r1",
		},
	];
	const noMatchReason = {
		de: "Keine eindeutige Parteizuordnung für einen Vergleich.",
		en: "No unambiguous party mapping for a comparison.",
	};
	btw25.result[0].options[3].against = [
		{ area_key: refArea.key, name: null, share_percent: null, points: null, reason: noMatchReason },
	];
	inputs.detailsBySlug.set("bundestagswahl-2025", btw25);

	const pair = renderCompactBriefsPair(inputs);
	for (const locale of ["de", "en"]) {
		const fedText = pair[locale].find((f) => f.topic === "kind:federal" && !f.isIndex).text;
		const btwSec = splitH2Sections(fedText).find((s) => s.heading.includes("2025"));
		const sub = splitH3Sections(btwSec.lines).filter((s) => s.heading !== null)[0];
		const table = parseFirstTable(sub.lines);
		assert.notEqual(table.rows[3][4], "–", `${locale}: refused reference cell must not print "–"`);
		assert.ok(
			sub.lines.join("\n").includes(noMatchReason[locale]),
			`${locale}: refused against[].reason beside existing reference column was dropped`,
		);
	}
});

test("R3-L2: overview reports gaps and unresolved-place counts separately (never a fabricated sum)", async () => {
	const inputs = await loadFixtureInputs();
	const big = buildSynthetic60WithGaps(inputs, 24);
	big.placeList.unresolved = [
		{
			election: big.catalogue.elections[0].slug,
			reason: { de: "Keine Ortsteilzuordnung möglich.", en: "No place breakdown possible." },
		},
	];
	const pair = renderCompactBriefsPair(big);
	for (const locale of ["de", "en"]) {
		const ov = pair[locale].find((f) => f.topic === "overview" && !f.isIndex);
		const gapsSec = splitH2Sections(ov.text).find((s) => /Lücken|gaps/i.test(s.heading));
		const gapsBody = gapsSec.lines.join("\n");
		assert.ok(gapsBody.includes("24"), `${locale}: expected exact 24 gaps count in "${gapsBody}"`);
		assert.ok(gapsBody.includes("1"), `${locale}: expected exact 1 unresolved count in "${gapsBody}"`);
		assert.equal(gapsBody.includes("25"), false, `${locale}: must never fabricate summed count 25 in "${gapsBody}"`);
	}
});
