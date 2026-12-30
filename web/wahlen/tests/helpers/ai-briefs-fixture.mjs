// Shared fixture loaders, synthetic 60-election / 24-gap builders, and Markdown
// section/table parsers used by the wa-ai-briefs test suites.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { formatPoints, formatSignedCount } from "../../src/lib/format.ts";
import { publishedElectionKinds } from "../../src/lib/routes.ts";
import { isNewPartyReason } from "../../src/lib/series-tables.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
export const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");
export const FIXTURE_SITE = "https://wahlen.erlenhagen.example";

export const cleanBrief = (s) => String(s).replaceAll("\u00A0", " ").replace(/\s+/g, " ").trim();

export async function loadFixtureInputs() {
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

/** Parse markdown sections (`## heading`) into { heading, lines } entries. */
export function splitH2Sections(text) {
	const lines = text.split("\n");
	const out = [];
	let cur = null;
	for (const line of lines) {
		if (line.startsWith("## ")) {
			if (cur) out.push(cur);
			cur = { heading: line.slice(3).trim(), lines: [] };
		} else if (cur) {
			cur.lines.push(line);
		}
	}
	if (cur) out.push(cur);
	return out;
}

/** Parse markdown sub-sections (`### heading`) within a section's lines. */
export function splitH3Sections(lines) {
	const out = [];
	let cur = { heading: null, lines: [] };
	for (const line of lines) {
		if (line.startsWith("### ")) {
			if (cur.heading !== null || cur.lines.length > 0) out.push(cur);
			cur = { heading: line.slice(4).trim(), lines: [] };
		} else {
			cur.lines.push(line);
		}
	}
	if (cur.heading !== null || cur.lines.length > 0) out.push(cur);
	return out;
}

/** Parse the first markdown pipe table found in `lines` into { headers, rows }. */
export function parseFirstTable(lines) {
	const idx = lines.findIndex((l) => l.startsWith("|") && l.endsWith("|"));
	if (idx < 0 || idx + 1 >= lines.length) return null;
	const splitRow = (line) =>
		line
			.slice(1, -1)
			.split("|")
			.map((c) => c.trim());
	const headers = splitRow(lines[idx]);
	const rows = [];
	for (let i = idx + 2; i < lines.length; i++) {
		const line = lines[i];
		if (!line.startsWith("|") || !line.endsWith("|")) break;
		rows.push(splitRow(line));
	}
	return { headers, rows };
}

export function expectedChangeCell(opt, locale) {
	const c = opt.comparison;
	if (c.points !== null && c.votes !== null) {
		return `${cleanBrief(formatPoints(c.points, locale))} (${cleanBrief(formatSignedCount(c.votes, locale))})`;
	}
	if (c.points !== null) return cleanBrief(formatPoints(c.points, locale));
	if (c.votes !== null) return cleanBrief(formatSignedCount(c.votes, locale));
	if (isNewPartyReason(c.reason)) return locale === "de" ? "neu" : "new";
	if (c.reason) return locale === "de" ? "nicht vergl." : "not comp.";
	return "–";
}

export function assertAllHeadRules(text, locale, label) {
	const requiredPatterns =
		locale === "de"
			? [
					/Nur aus diesen Dateien antworten/i,
					/Jahr und Wahlart nennen/i,
					/verschiedener Zählgrundlagen vergleichen/i,
					/Anteile der gültigen Stimmen/i,
					/Kreis- und Landesergebnisse/i,
					/Keine Prognosen/i,
					/Seitenadresse/i,
				]
			: [
					/Answer only from these files/i,
					/Name year and kind/i,
					/different counting bases/i,
					/Shares are of valid votes/i,
					/county and state results/i,
					/No forecasts/i,
					/page address/i,
				];
	for (const re of requiredPatterns) {
		assert.match(text, re, `${label} (${locale}): missing head rule ${re}`);
	}
}

export function buildSynthetic60WithGaps(inputs, gapCount = 24) {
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
			notes: [
				{
					de: "Historische Anmerkung für frühere Jahre dieser Wahlart.",
					en: "Historical note covering earlier years of this election kind.",
				},
			],
			turnout: { kind, points: pts },
		});
	}

	const gapKinds = ["federal", "state", "european", "district_council", "municipal_council"];
	const gaps = Array.from({ length: gapCount }, (_, i) => {
		const kind = gapKinds[i % gapKinds.length];
		const y = 1954 + i * 2;
		return {
			kind,
			from: `${y}-05-01`,
			to: `${y}-05-01`,
			missing: i % 2 === 0 ? "districts" : "votes",
			note: {
				de: `Lücke Nummer ${i + 1}: Für diese Wahl liegen im Archiv der Wahlleitung keine maschinenlesbaren Bezirksdaten vor; eine schriftliche Anfrage beim statistischen Landesamt ist offen und dokumentiert.`,
				en: `Gap number ${i + 1}: No machine-readable polling-district files are held in the election office archive for this election; a written request to the state statistical office remains open and documented.`,
			},
		};
	});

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

	return {
		site: FIXTURE_SITE,
		catalogue: { ...inputs.catalogue, elections, gaps },
		detailsBySlug,
		placeList,
		placesBySlug,
		historiesByKind,
		turnoutHistory: { ...inputs.turnoutHistory, series: turnoutSeries },
		council,
		coming: inputs.coming,
		directVotes: inputs.directVotes,
	};
}
