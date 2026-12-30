// Unit tests for plain-text AI brief generation, figure grounding against the
// frozen API answers, DE/EN part parity, reference areas, minimal 1-election
// instances, 60-election / 9-place splitting, /aktuell.json, and Ask-AI prompts.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildAktuellManifest } from "../src/lib/aktuell.ts";
import { buildAskAiExampleQuestions, buildAskAiPrompt, MAX_ASK_AI_PROMPT_CHARS } from "../src/lib/ask-ai.ts";
import { MAX_BRIEF_FILE_CHARS, MAX_BRIEF_HEAD_CHARS, renderCompactBriefsPair } from "../src/lib/compact-brief.ts";
import { publishedElectionKinds } from "../src/lib/routes.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");
const FIXTURE_SITE = "https://wahlen.erlenhagen.example";

async function loadFixtureInputs() {
	const readJson = async (rel) => JSON.parse(await readFile(path.join(fixtureApiDir, rel), "utf8"));
	const catalogue = await readJson("v1/elections/039990001001.json");
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(ref.slug, await readJson(`v1/elections/039990001001/elections/${ref.slug}.json`));
	}
	const placeList = await readJson("v1/elections/039990001001/places.json");
	const placesBySlug = new Map();
	for (const p of placeList.places) {
		placesBySlug.set(p.slug, await readJson(`v1/elections/039990001001/places/${p.slug}.json`));
	}
	const historiesByKind = new Map();
	for (const kind of publishedElectionKinds(catalogue)) {
		historiesByKind.set(kind, await readJson(`v1/elections/039990001001/history/${kind}.json`));
	}
	const turnoutHistory = await readJson("v1/elections/039990001001/turnout.json");
	const council = await readJson("v1/elections/039990001001/council.json");
	const coming = await readJson("v1/elections/039990001001/coming.json");
	const directVotes = await readJson("v1/elections/039990001001/direct-votes.json");
	return {
		site: FIXTURE_SITE,
		catalogue,
		detailsBySlug,
		placeList,
		placesBySlug,
		historiesByKind,
		turnoutHistory,
		council,
		coming,
		directVotes,
	};
}

/** Collect every numeric value present anywhere in the frozen JSON payloads (plus array counts and date parts). */
function collectAllowedNumbers(inputs) {
	const nums = new Set();
	const addNumber = (n) => {
		if (typeof n !== "number" || !Number.isFinite(n)) return;
		const abs = Math.abs(n);
		nums.add(String(abs));
		nums.add(abs.toFixed(1));
		if (Number.isInteger(abs)) nums.add(String(abs));
	};
	const walk = (val) => {
		if (val === null || val === undefined) return;
		if (typeof val === "number") {
			addNumber(val);
			return;
		}
		if (typeof val === "string") {
			for (const m of val.matchAll(/\d+(?:[.,]\d+)?/g)) {
				nums.add(m[0].replace(",", "."));
				const parsed = Number(m[0].replace(",", "."));
				if (Number.isFinite(parsed)) addNumber(parsed);
			}
			return;
		}
		if (Array.isArray(val)) {
			addNumber(val.length);
			for (const item of val) walk(item);
			return;
		}
		if (typeof val === "object") {
			for (const v of Object.values(val)) walk(v);
		}
	};
	walk(inputs.catalogue);
	for (const d of inputs.detailsBySlug.values()) walk(d);
	walk(inputs.placeList);
	for (const p of inputs.placesBySlug.values()) walk(p);
	for (const h of inputs.historiesByKind.values()) walk(h);
	walk(inputs.turnoutHistory);
	walk(inputs.council);
	walk(inputs.coming);
	walk(inputs.directVotes);
	// Fixed portal constants that appear in prose/licences (CC BY 4.0, 9,000 limit, 1-based part numbers).
	for (const fixed of ["4.0", "4", "0.1", "100", "1", "2", "3"]) nums.add(fixed);
	return nums;
}

/** Extract all formatted numbers from a brief file's body (after the shared head). */
function extractBodyNumbers(briefText, locale) {
	const headEnd = briefText.indexOf(locale === "de" ? "abgeschnitten." : "is truncated.");
	const body = headEnd >= 0 ? briefText.slice(headEnd) : briefText;
	// Strip URLs so paths/timestamps inside external archive URLs are not parsed as election figures.
	const withoutUrls = body.replace(/https?:\/\/\S+/g, " ").replace(/\/[a-z0-9/_-]+\/?/gi, " ");
	const out = [];
	const re =
		locale === "de" ? /\d{1,3}(?:\.\d{3})+(?:,\d+)?|\d+(?:,\d+)?/g : /\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?/g;
	for (const m of withoutUrls.matchAll(re)) {
		const raw = m[0];
		const normalized = locale === "de" ? raw.replaceAll(".", "").replace(",", ".") : raw.replaceAll(",", "");
		out.push({ raw, normalized });
	}
	return out;
}

test("fixture briefs stay <= 9,000 chars, have head + rules + last line, exact DE/EN parity, and every figure comes from the answers", async () => {
	const inputs = await loadFixtureInputs();
	const pair = renderCompactBriefsPair(inputs);
	const allowedNumbers = collectAllowedNumbers(inputs);

	assert.equal(pair.de.length, pair.en.length, "DE and EN must emit the exact same number of brief files");
	assert.deepEqual(
		pair.de.map((f) => `${f.topic}:${Boolean(f.isIndex)}`),
		pair.en.map((f) => `${f.topic}:${Boolean(f.isIndex)}`),
		"DE and EN must emit identical topics and index flags in the same order",
	);

	for (const [locale, files, endMarker, rulesHeading] of [
		["de", pair.de, "Ende der Datei", "Regeln:"],
		["en", pair.en, "End of file", "Rules:"],
	]) {
		assert.ok(files.length >= 6, `${locale}: expected overview + kinds + places + turnout + council + terms`);
		for (const file of files) {
			assert.ok(file.chars <= MAX_BRIEF_FILE_CHARS, `${file.path}: ${file.chars} > ${MAX_BRIEF_FILE_CHARS}`);
			assert.ok(
				file.headChars <= MAX_BRIEF_HEAD_CHARS,
				`${file.path}: head ${file.headChars} > ${MAX_BRIEF_HEAD_CHARS}`,
			);
			assert.equal(file.chars, file.text.length);
			assert.ok(file.text.includes("Erlenhagen"), `${file.path}: head must name municipality`);
			assert.ok(file.text.includes("039990001001"), `${file.path}: head must name ARS`);
			assert.ok(file.text.includes("2026-03-01.1"), `${file.path}: head must name release`);
			assert.ok(file.text.includes(FIXTURE_SITE), `${file.path}: head must name base URL`);
			assert.ok(file.text.includes(rulesHeading), `${file.path}: head must carry rules heading`);
			assert.equal(file.text.trimEnd().split("\n").at(-1), endMarker, `${file.path}: wrong last line`);

			// Every figure in every data brief (outside glossary prose definitions) must occur in the frozen answers.
			if (file.topic !== "terms") {
				for (const { raw, normalized } of extractBodyNumbers(file.text, locale)) {
					const asNum = Number(normalized);
					const matched =
						allowedNumbers.has(normalized) ||
						(Number.isFinite(asNum) && (allowedNumbers.has(String(asNum)) || allowedNumbers.has(asNum.toFixed(1))));
					assert.ok(matched, `${file.path}: figure "${raw}" (${normalized}) not found in frozen answers`);
				}
			}
		}

		// Verify missing/null turnout (europawahl-2024 without_postal) is never shown as 0 or 0,0 %.
		const euFile = files.find((f) => f.topic === "kind:european");
		assert.ok(euFile, `${locale}: missing European election kind brief`);
		assert.doesNotMatch(euFile.text, /Wahlbeteiligung:\s*0|Turnout:\s*0/i);
		assert.match(euFile.text, /keine Angabe|not stated/i);

		// Verify council members, roles, earlier councils, and by-elections appear.
		const councilFile = files.find((f) => f.topic === "council");
		assert.ok(councilFile, `${locale}: missing council brief`);
		assert.ok(councilFile.text.includes("Katrin Albrecht"), `${locale}: missing council member`);
		assert.ok(
			councilFile.text.includes("2018") && councilFile.text.includes("2013"),
			`${locale}: missing earlier councils`,
		);
		assert.ok(
			councilFile.text.includes("2025") && councilFile.text.includes("2024"),
			`${locale}: missing seat changes`,
		);

		// Verify terms cover counting basis, postal votes, first/second vote, and seats.
		const termsFile = files.find((f) => f.topic === "terms");
		assert.ok(termsFile, `${locale}: missing terms brief`);
		assert.match(termsFile.text, /Zählgrundlage|Counting basis/);
		assert.match(termsFile.text, /Briefwahl|Postal voting/);
		assert.match(termsFile.text, /Erststimme|First vote/);
		assert.match(termsFile.text, /Zweitstimme|Second vote/);
		assert.match(termsFile.text, /Direktmandat|Direct seat/);
	}

	// Verify /aktuell.json manifest structure.
	const aktuell = buildAktuellManifest({
		site: FIXTURE_SITE,
		catalogue: inputs.catalogue,
		briefsDe: pair.de,
		briefsEn: pair.en,
	});
	assert.equal(aktuell.release.label, "2026-03-01.1");
	assert.equal(aktuell.api_prefix, "/daten/wahlen/2026-03-01.1/api");
	assert.equal(aktuell.elections.length, 5);
	assert.equal(aktuell.openapi, `${FIXTURE_SITE}/openapi.yaml`);
	assert.equal(aktuell.briefs.de.length, pair.de.filter((f) => !f.isIndex).length);
	assert.equal(aktuell.briefs.en.length, pair.en.filter((f) => !f.isIndex).length);
});

test("larger reference area (country/state) appears beside municipality and places on matching counting basis only", async () => {
	const inputs = await loadFixtureInputs();
	const btw25 = structuredClone(inputs.detailsBySlug.get("bundestagswahl-2025"));
	const refArea = { level: "country", key: "000000000000", name: { de: "Musterland", en: "Sample Country" } };
	const makeRefContest = (c, shift) => ({
		kind: c.kind,
		turnout: { ...c.turnout, turnout_percent: 80.5, ballot_box_percent: 55.2 },
		options: c.options.map((o, idx) => ({
			party_key: idx === 0 ? null : o.party_key,
			alliance_key: idx === 0 ? "cdu_csu" : null,
			printed_short: idx === 0 ? "CDU/CSU" : (o.printed_short ?? o.printed_name),
			votes: (o.votes ?? 100) * 1000,
			share_percent: Number(Math.max(0.5, (o.share_percent ?? 5) + shift).toFixed(1)),
		})),
	});
	const refAll = btw25.result.map((c) => makeRefContest(c, -2.5));
	const refBb = btw25.ballot_box_result.map((c) => makeRefContest(c, -3.5));
	btw25.references = [
		{ area: refArea, result: refAll, ballot_box_result: refBb, reason: null, source_id: "bwl-btw25" },
	];
	btw25.result[0].options[0].against = [
		{ area_key: refArea.key, name: "CDU/CSU", share_percent: 28.5, points: 2.5, reason: null },
	];
	btw25.places[0].contests[0].options[0].against = [
		{ area_key: refArea.key, name: "CDU/CSU", share_percent: 25.3, points: 6.7, reason: null },
	];
	inputs.detailsBySlug.set("bundestagswahl-2025", btw25);

	const pair = renderCompactBriefsPair(inputs);
	const fedDe = pair.de.find((f) => f.topic === "kind:federal");
	const placesDe = pair.de.find((f) => f.topic === "places");
	const turnoutDe = pair.de.find((f) => f.topic === "turnout");
	assert.ok(fedDe.text.includes("Musterland"), "Kind brief must include reference area name");
	assert.ok(fedDe.text.includes("28,5 % (CDU/CSU)"), "Kind brief must show reference share and alliance label");
	assert.ok(placesDe.text.includes("25,3 % (CDU/CSU)"), "Places brief must use ballot-box reference share, not total");
	assert.ok(!placesDe.text.includes("28,5 %"), "Places brief must never mix all-basis reference into ballot-box table");
	assert.ok(turnoutDe.text.includes("80,5 %"), "Turnout brief must include reference turnout");
});

test("minimal instance (1 election, no places, no council, no coming) builds cleanly and says so", async () => {
	const inputs = await loadFixtureInputs();
	const onlyRef = inputs.catalogue.elections[0];
	const onlyDetail = structuredClone(inputs.detailsBySlug.get(onlyRef.slug));
	onlyDetail.places = [];
	onlyDetail.places_findings = [];
	const minimal = {
		site: FIXTURE_SITE,
		catalogue: { ...inputs.catalogue, elections: [onlyRef], gaps: [] },
		detailsBySlug: new Map([[onlyRef.slug, onlyDetail]]),
		placeList: null,
		placesBySlug: new Map(),
		historiesByKind: new Map([[onlyRef.kind, inputs.historiesByKind.get(onlyRef.kind)]]),
		turnoutHistory: {
			...inputs.turnoutHistory,
			series: inputs.turnoutHistory.series.filter((s) => s.kind === onlyRef.kind),
		},
		council: null,
		coming: null,
		directVotes: null,
	};

	const pair = renderCompactBriefsPair(minimal);
	assert.deepEqual(
		pair.de.map((f) => f.topic),
		["overview", "kind:federal", "turnout", "terms"],
	);
	assert.deepEqual(
		pair.en.map((f) => f.topic),
		["overview", "kind:federal", "turnout", "terms"],
	);

	// Overview explicitly states places and council are absent.
	assert.match(pair.de[0].text, /keine Ortsteile enthalten/i);
	assert.match(pair.de[0].text, /keine Gemeindevertretung enthalten/i);
	assert.match(pair.en[0].text, /No places are included/i);
	assert.match(pair.en[0].text, /No municipal council is included/i);

	// Ask-AI prompt and 3 example questions adapt cleanly without referencing missing topics.
	for (const locale of ["de", "en"]) {
		const files = pair[locale];
		const prompt = buildAskAiPrompt(locale, minimal.catalogue.area.name, FIXTURE_SITE, files);
		assert.ok(prompt.length <= MAX_ASK_AI_PROMPT_CHARS, `${locale}: prompt ${prompt.length} > limit`);
		const questions = buildAskAiExampleQuestions({
			locale,
			site: FIXTURE_SITE,
			catalogue: minimal.catalogue,
			placeList: null,
			council: null,
			files,
		});
		assert.equal(questions.length, 3, `${locale}: must still emit 3 example questions`);
		for (const q of questions) {
			assert.ok(q.copyText.includes(q.text));
			assert.ok(!q.topics.includes("places") && !q.topics.includes("council"));
		}
	}
});

test("60-election / 9-place / 25-member stress test splits cleanly by older years and places with exact DE/EN parity", async () => {
	const inputs = await loadFixtureInputs();
	const baseBtw = inputs.detailsBySlug.get("bundestagswahl-2025");
	const baseGem = inputs.detailsBySlug.get("gemeindewahl-2023");
	const kindPlan = [
		["federal", "Bundestagswahl", "Federal election", 15, baseBtw],
		["state", "Landtagswahl", "State election", 14, baseBtw],
		["european", "Europawahl", "European election", 9, baseGem],
		["district_council", "Kreistagswahl", "District council election", 11, baseGem],
		["municipal_council", "Gemeindewahl", "Municipal council election", 11, baseGem],
	];

	const elections = [];
	const detailsBySlug = new Map();
	const turnoutSeries = [];
	const historiesByKind = new Map();
	const placeSlugs = Array.from({ length: 9 }, (_, i) => ({
		slug: `dorf-${i + 1}`,
		name: `Ortsteil ${i + 1}`,
	}));

	for (const [kind, titleDe, titleEn, count, template] of kindPlan) {
		const pts = [];
		for (let i = 0; i < count; i++) {
			const year = 2025 - i * 4;
			const slug = `${kind.replaceAll("_", "-")}-${year}`;
			const date = `${year}-05-14`;
			const ref = {
				slug,
				kind,
				date,
				round: 1,
				title: { de: `${titleDe} ${year}`, en: `${titleEn} ${year}` },
				result_status: "final",
				coverage: "districts",
			};
			elections.push(ref);
			const detail = structuredClone(template);
			detail.election = ref;
			detail.places = placeSlugs.map((pl, idx) => {
				const srcPlace = template.places[idx % template.places.length];
				return { ...structuredClone(srcPlace), slug: pl.slug, name: pl.name };
			});
			detailsBySlug.set(slug, detail);
			pts.unshift({
				election: slug,
				date,
				turnout: structuredClone(detail.result[0].turnout),
				joined: i > 0,
				break_reason: null,
			});
		}
		turnoutSeries.push({ kind, points: pts });
		historiesByKind.set(kind, {
			...structuredClone(inputs.historiesByKind.get("federal")),
			kind,
			turnout: { kind, points: pts },
		});
	}

	const placeList = {
		...inputs.placeList,
		places: placeSlugs.map((pl, idx) => ({
			...structuredClone(inputs.placeList.places[idx % inputs.placeList.places.length]),
			slug: pl.slug,
			name: pl.name,
			entitled_in: elections[0].slug,
		})),
	};
	const placesBySlug = new Map(
		placeSlugs.map((pl, idx) => [
			pl.slug,
			{
				...structuredClone(inputs.placesBySlug.get(inputs.placeList.places[idx % 3].slug)),
				slug: pl.slug,
				name: pl.name,
			},
		]),
	);

	// 25 council members + 12 earlier councils
	const council = structuredClone(inputs.council);
	council.members = Array.from({ length: 25 }, (_, i) => ({
		...council.members[i % council.members.length],
		name: `Mitglied ${i + 1}`,
	}));
	council.earlier = Array.from({ length: 12 }, (_, i) => ({
		...structuredClone(council.earlier[0]),
		election: `municipal-council-${2018 - i * 5}`,
		date: `${2018 - i * 5}-05-06`,
	}));

	const bigInputs = {
		site: FIXTURE_SITE,
		catalogue: { ...inputs.catalogue, elections },
		detailsBySlug,
		placeList,
		placesBySlug,
		historiesByKind,
		turnoutHistory: { ...inputs.turnoutHistory, series: turnoutSeries },
		council,
		coming: inputs.coming,
		directVotes: inputs.directVotes,
	};

	const pair = renderCompactBriefsPair(bigInputs);
	assert.equal(elections.length, 60);
	assert.equal(pair.de.length, pair.en.length, "60-election DE and EN must have identical file count");
	assert.deepEqual(
		pair.de.map((f) => `${f.topic}:${Boolean(f.isIndex)}`),
		pair.en.map((f) => `${f.topic}:${Boolean(f.isIndex)}`),
		"60-election DE and EN must have exact split parity",
	);

	// Federal (15 elections) and Places (9 places × 5 kinds) must have split into numbered parts + index.
	const fedChunksDe = pair.de.filter((f) => f.topic === "kind:federal" && !f.isIndex);
	const fedIndexDe = pair.de.find((f) => f.topic === "kind:federal" && f.isIndex);
	assert.ok(fedChunksDe.length >= 2, `Expected federal 15 elections to split, got ${fedChunksDe.length}`);
	assert.ok(fedIndexDe, "Split federal topic must emit a base index file");

	const placeChunksDe = pair.de.filter((f) => f.topic === "places" && !f.isIndex);
	const placeIndexDe = pair.de.find((f) => f.topic === "places" && f.isIndex);
	assert.ok(placeChunksDe.length >= 2, `Expected 9 places × 5 kinds to split, got ${placeChunksDe.length}`);
	assert.ok(placeIndexDe, "Split places topic must emit a base index file");

	// Every single file stays <= 9,000 chars and head <= 900 chars; overview names every split chunk.
	const overviewDeText = pair.de
		.filter((f) => f.topic === "overview" && !f.isIndex)
		.map((f) => f.text)
		.join("\n");
	for (const chunk of [...fedChunksDe, ...placeChunksDe]) {
		assert.ok(chunk.text.includes("Teil "), `${chunk.path}: split chunk head must name its part`);
		assert.ok(overviewDeText.includes(chunk.path), `Overview must list split chunk ${chunk.path}`);
	}
	for (const list of [pair.de, pair.en]) {
		for (const f of list) {
			assert.ok(f.chars <= MAX_BRIEF_FILE_CHARS, `${f.path}: ${f.chars} > ${MAX_BRIEF_FILE_CHARS}`);
			assert.ok(f.headChars <= MAX_BRIEF_HEAD_CHARS, `${f.path}: head ${f.headChars} > ${MAX_BRIEF_HEAD_CHARS}`);
		}
	}

	// Main Ask-AI prompt stays <= 1,500 chars even with 60 elections and multiple split topics.
	for (const locale of ["de", "en"]) {
		const prompt = buildAskAiPrompt(locale, bigInputs.catalogue.area.name, FIXTURE_SITE, pair[locale]);
		assert.ok(prompt.length <= MAX_ASK_AI_PROMPT_CHARS, `60-election ${locale} prompt: ${prompt.length}`);
	}
});
