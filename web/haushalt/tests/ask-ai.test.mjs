// Verification tests for hh-ask-ai (Requirements 1–6):
// 1. Compact plain-text files (/haushalt-kompakt.txt, /en/budget-brief.txt):
//    all 12 sections in order, <= 60,000 bytes UTF-8, numbers equal the pages
//    (totals, curated topic over years, tax account, investment, supplemented
//    before/after), zero raw keys / undefined / null / NaN / empty table cells,
//    progressive shortening of section 9 first, loud failure above limit, and
//    clean build without population, finance statistics, or supplement.
// 2. Prompt (<= 900 chars, polite first person, full compact URL, fallback
//    instruction to ask for attachment instead of answering from memory).
// 3. Page (/ki-fragen/, /en/ask-ai/): 3 steps, selectable prompt, plain
//    leaving-the-portal links (no logos, no ?q=), 8–10 grouped questions,
//    download link with municipality & release, honest box, complete without JS.
// 4. Ways in: main nav, footer, quiet start-page line near #bild, /llms.txt
//    naming both compact files first, <link rel="alternate" type="text/plain">
//    in <head> of every page, header verified at 375 / 768 / 1024 / 1280 px.
// 5. Served right: text/plain UTF-8, no-cache, CORS *, sitemap includes pages
//    and excludes .txt files, zero CSP violations under generated .htaccess CSP.
// 6. Headless Chromium CDP: clipboard copy puts exact prompt (and prompt +
//    question) on clipboard, announces status with zero layout shift at 1280 &
//    375 px, download starts via Browser.downloadWillBegin, complete with JS off.

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import astroConfig from "../astro.config.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { compactBriefDownloadFileName, compactBriefRoutes, routes } from "../src/i18n/routes.ts";
import { buildAskAiPrompt, MAX_ASK_AI_PROMPT_CHARS } from "../src/lib/ask-ai.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import { MAX_COMPACT_BRIEF_BYTES, MAX_SUPPLEMENT_CHANGED_UNITS, renderCompactBrief } from "../src/lib/compact-brief.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, MIME_TYPES } from "./helpers/chrome.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const astroCache = path.join(pkgRoot, ".astro");
const siteUrl = new URL(astroConfig.site);
const siteOrigin = siteUrl.origin;

const fixtureApiDir = path.join(here, "fixture/api");
const fixtureTaxesApiDir = path.join(here, "fixture-taxes/api");
const popFixtureApiDir = path.join(here, "fixture/population/api");
const fsFixtureApiDir = path.join(here, "fixture/finanzstatistik/api");

async function collectFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) out.push(...(await collectFiles(full, rel)));
		else if (entry.isFile()) out.push(rel);
	}
	return out.sort();
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
}

function assertCleanCompactText(text, label) {
	const bytes = Buffer.byteLength(text, "utf8");
	assert.ok(
		bytes > 1000 && bytes <= MAX_COMPACT_BRIEF_BYTES,
		`${label}: byte size ${bytes} must be in (1000, ${MAX_COMPACT_BRIEF_BYTES}]`,
	);
	assert.doesNotMatch(text, /\b(?:undefined|null|NaN)\b/, `${label}: must not contain undefined, null, or NaN`);
	assert.doesNotMatch(text, /\[object\s/, `${label}: must not contain [object ...]`);
	assert.doesNotMatch(text, /\{[a-zA-Z_][a-zA-Z0-9_]*\}/, `${label}: must not contain unresolved {placeholder}`);
	assert.doesNotMatch(
		text,
		/\b(?:investing_out|investing_in|fiscal_year|held_back_tables|budget_plan|annual_accounts|previous_plan|wegweiser_debt_core)\b/,
		`${label}: must not leak raw API keys`,
	);
	// No empty Markdown table cell `| |` or `||`.
	for (const line of text.split("\n")) {
		if (!line.startsWith("|")) continue;
		const cells = line.split("|").slice(1, -1);
		for (const c of cells) {
			assert.ok(c.trim().length > 0, `${label}: empty Markdown table cell in line: ${line}`);
		}
	}
	// All 12 sections in exact order: `# ` followed by `## 2.` through `## 12.`.
	assert.ok(text.startsWith("# "), `${label}: must start with level-1 heading (section 1)`);
	let prevIdx = 0;
	for (let n = 2; n <= 12; n += 1) {
		const idx = text.indexOf(`\n## ${n}. `);
		assert.ok(idx > prevIdx, `${label}: missing or out-of-order section ## ${n}.`);
		prevIdx = idx;
	}
}

function createSyntheticLargeBriefInputs(unitCount) {
	const ars = "999990000099";
	const area = { ars, name: "Musterstadt" };
	const release = { label: "2026-12-22.1", released_at: "2026-12-22T10:00:00Z", licence: "CC-BY-4.0" };
	const doc = {
		plan_year: 2026,
		kind: "budget_plan",
		title: "Haushaltsplan 2026 der Gemeinde Musterstadt",
		official_url: "https://example.invalid/haushalt-2026.pdf",
		sha256: "a".repeat(64),
		pages: 320,
		fetched_at: "2026-01-10T08:00:00Z",
		tables: unitCount,
		held_back: 0,
		held_back_tables: [],
	};
	const totalExp = unitCount * 100_000;
	const totalInc = Math.round(totalExp * 0.92);
	const fig2026 = {
		fiscal_year: 2026,
		role: "plan",
		income: totalInc,
		expenses: totalExp,
		result: totalInc - totalExp,
	};
	const nodes = [
		{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [fig2026] },
		{
			id: "area-1",
			parent: "root",
			kind: "area",
			label: "Innere Verwaltung",
			code: "1",
			unit: null,
			figures: [fig2026],
		},
		{
			id: "group-1-1",
			parent: "area-1",
			kind: "group",
			label: "Steuerung und Service",
			code: "1.1",
			unit: null,
			figures: [fig2026],
		},
	];
	for (let i = 1; i <= unitCount; i += 1) {
		const slug = `produktbudget-${String(10000 + i)}`;
		const exp = (unitCount - i + 1) * 1000;
		const inc = Math.round(exp * 0.2);
		nodes.push({
			id: `unit-${slug}`,
			parent: "group-1-1",
			kind: "unit",
			label: `Kommunale Einrichtung und Dienstleistung Nummer ${i}`,
			code: `1.1.${i}`,
			unit: {
				slug,
				level: "Produktbudget",
				key: String(10000 + i),
				code: `1.1.${i}`,
				name: `Kommunale Einrichtung und Dienstleistung Nummer ${i}`,
			},
			figures: [{ fiscal_year: 2026, role: "plan", income: inc, expenses: exp, result: inc - exp }],
		});
	}
	const taskIndex = indexLensTree({ release, area, plan_year: 2026, lens: "task", nodes });
	const budget = {
		release,
		area,
		plans: [{ plan_year: 2026, document: doc, units: unitCount, totals: [fig2026] }],
		years: [
			{
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", totals: fig2026 },
				planned: { plan_year: 2026, role: "plan", totals: fig2026 },
				accounts: null,
			},
		],
	};
	const snapshots = new Map([
		[
			2026,
			{
				planYear: 2026,
				columns: [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }],
				heldBack: 0,
				document: doc,
				taskIndex,
			},
		],
	]);
	return {
		site: siteUrl,
		budget,
		documents: [doc],
		snapshots,
		accountsByYear: new Map(),
		detailsByPlanYear: new Map(),
		supplementBundles: [],
		population: null,
		financeStats: null,
		topics: [],
	};
}

test("Unit (Req 1 & 3): prompt length <= 900 chars, URL & fallback rule, download filename, and progressive section-9 shortening + overflow guard", () => {
	for (const locale of ["de", "en"]) {
		const prompt = buildAskAiPrompt(locale, "Gemeinde Malente", siteUrl);
		assert.ok(
			prompt.length <= MAX_ASK_AI_PROMPT_CHARS,
			`${locale} prompt length ${prompt.length} exceeds ${MAX_ASK_AI_PROMPT_CHARS}`,
		);
		const expectedUrl = `${siteOrigin}${compactBriefRoutes[locale]}`;
		assert.ok(prompt.includes(expectedUrl), `${locale} prompt must contain exact compact URL ${expectedUrl}`);
		if (locale === "de") {
			assert.match(prompt, /Ich möchte/i, "DE prompt must be polite first person");
			assert.match(prompt, /nicht aus dem Gedächtnis/i, "DE prompt must tell AI not to answer from memory");
			assert.match(prompt, /anzuhängen/i, "DE prompt must ask for attachment if URL cannot be opened");
			assert.match(prompt, /Meine Frage:\s*$/, "DE prompt must end ready for resident question");
		} else {
			assert.match(prompt, /I would like/i, "EN prompt must be polite first person");
			assert.match(prompt, /not answer from memory/i, "EN prompt must tell AI not to answer from memory");
			assert.match(prompt, /attach the file/i, "EN prompt must ask for attachment if URL cannot be opened");
			assert.match(prompt, /My question:\s*$/, "EN prompt must end ready for resident question");
		}

		const fname = compactBriefDownloadFileName(locale, "Gemeinde Malente", "2026-12-22.1");
		assert.ok(fname.includes("malente"), `${locale} download filename must include municipality: ${fname}`);
		assert.ok(fname.includes("2026-12-22.1"), `${locale} download filename must include release: ${fname}`);
		assert.ok(fname.endsWith(".txt"), `${locale} download filename must end with .txt: ${fname}`);
	}

	// Realistic 200-unit dataset fits cleanly under 60,000 bytes in both languages.
	const largeBase = createSyntheticLargeBriefInputs(200);
	for (const locale of ["de", "en"]) {
		const full = renderCompactBrief({ ...largeBase, locale });
		assertCleanCompactText(full.text, `200-unit ${locale}`);
		assert.equal(full.truncatedUnits, false, `200-unit ${locale} should fit without truncation (${full.bytes} B)`);
		assert.equal(full.unitsShown, 200);
	}

	// Tight limit shortens section 9 FIRST, keeps all 12 sections, and says what was shortened.
	const tightened = renderCompactBrief({ ...largeBase, locale: "de", maxBytes: 18_000 });
	assertCleanCompactText(tightened.text, "tightened 200-unit de");
	assert.ok(tightened.bytes <= 18_000, `tightened bytes ${tightened.bytes} must be <= 18,000`);
	assert.equal(tightened.truncatedUnits, true, "tightened build must shorten section 9");
	assert.ok(
		tightened.unitsShown > 0 && tightened.unitsShown < 200,
		`expected partial units, got ${tightened.unitsShown}`,
	);
	assert.match(
		tightened.text,
		/Gekürzt wegen der 60\.000-Byte-Grenze/,
		"shortened brief must state what was shortened",
	);
	assert.ok(tightened.text.includes("/2026/verzeichnis/"), "shortened section 9 must point to A–Z directory");

	// Impossibly small limit fails loudly and names the exact byte size.
	assert.throws(
		() => renderCompactBrief({ ...largeBase, locale: "de", maxBytes: 1_500 }),
		/exceeds 1500 bytes.*\d+ bytes/,
		"exceeding maxBytes even after trimming section 9 must throw with exact byte size",
	);
});

/**
 * Build a realistic real-size synthetic release (7 plans 2020–2026, 7 annual
 * accounts 2019–2025 with 2025 accounts-only, 3 planning years 2027–2029,
 * 6 areas, 36 product groups, 125 leaf units, 22 investments, 9 curated topics,
 * 2 supplements with 35 changed units each, 2026 supplement-dropped single
 * accounts with original-plan `replaced` values, population & finance stats,
 * and 4 held-back tables). Ensures small fixtures can never hide size overflow
 * or supplement-dropped regressions.
 */
function createRealSizeBriefInputs() {
	const ars = "999990000125";
	const area = { ars, name: "Musterstadt" };
	const release = { label: "2026-12-22.2", released_at: "2026-12-22T12:00:00Z", licence: "CC-BY-4.0" };

	const planYears = [2020, 2021, 2022, 2023, 2024, 2025, 2026];
	const accountYears = [2019, 2020, 2021, 2022, 2023, 2024, 2025];
	const supplementedYears = new Set([2025, 2026]);

	const makeIncomeKinds = (cols, baseMult) => [
		{
			row: 1,
			feeds: 10,
			sign: 1,
			label: "Steuern und ähnliche Abgaben",
			amounts: cols.map((_, i) => Math.round((10_800_000 + i * 700_000) * baseMult)),
		},
		{
			row: 2,
			feeds: 10,
			sign: 1,
			label: "Zuwendungen und allgemeine Umlagen",
			amounts: cols.map((_, i) => Math.round((5_800_000 + i * 250_000) * baseMult)),
		},
		{
			row: 4,
			feeds: 10,
			sign: 1,
			label: "öffentlich-rechtliche Leistungsentgelte",
			amounts: cols.map((_, i) => Math.round((1_400_000 + i * 180_000) * baseMult)),
		},
		{
			row: 5,
			feeds: 10,
			sign: 1,
			label: "privatrechtliche Leistungsentgelte",
			amounts: cols.map((_, i) => Math.round((3_200_000 + i * 150_000) * baseMult)),
		},
		{
			row: 6,
			feeds: 10,
			sign: 1,
			label: "Kostenerstattungen und Kostenumlagen",
			amounts: cols.map((_, i) => Math.round((300_000 + i * 20_000) * baseMult)),
		},
		{
			row: 7,
			feeds: 10,
			sign: 1,
			label: "sonstige Erträge",
			amounts: cols.map((_, i) => Math.round((1_200_000 + i * 60_000) * baseMult)),
		},
		{
			row: 20,
			feeds: 22,
			sign: 1,
			label: "Zinsen und sonstige Finanzerträge",
			amounts: cols.map((_, i) => 60_000 + i * 10_000),
		},
		{
			row: 21,
			feeds: 22,
			sign: -1,
			label: "Zinsen und sonstige Finanzaufwendungen",
			amounts: cols.map((_, i) => 300_000 + i * 90_000),
		},
	];

	const makeDoc = (py, kind, suppNum = null) => ({
		plan_year: py,
		kind,
		supplement: suppNum,
		title:
			kind === "annual_accounts"
				? `Jahresabschluss ${py}`
				: suppNum
					? `${suppNum}. Nachtragshaushalt ${py}`
					: `Haushaltsplan ${py}`,
		official_url: `https://example.invalid/${kind}-${py}${suppNum ? `-n${suppNum}` : ""}.pdf`,
		sha256: `${String(py)}${suppNum ?? 0}`.padEnd(64, "a"),
		pages: suppNum ? 236 : 580,
		fetched_at: `${py}-12-01T08:00:00Z`,
		source_date: `${py}-12-01`,
		tables: 125,
		held_back: py === 2025 && kind === "budget_plan" ? 4 : 0,
		held_back_tables:
			py === 2025 && kind === "budget_plan"
				? [
						{
							unit: { slug: "produktbudget-810101", level: "Produktbudget", key: "810101", name: "Brandschutz" },
							statement: "financial",
							reason: "Der Plan druckt unter dieser Budgetgruppe versehentlich die Summen des ganzen Haushalts.",
						},
						{
							unit: { slug: "produktbudget-810101", level: "Produktbudget", key: "810101", name: "Brandschutz" },
							statement: "result",
							reason: "Der Plan druckt unter dieser Budgetgruppe versehentlich die Summen des ganzen Haushalts.",
						},
						{
							unit: { slug: "produktbudget-810102", level: "Produktbudget", key: "810102", name: "Katastrophenschutz" },
							statement: "financial",
							reason: "Der Plan druckt unter dieser Budgetgruppe versehentlich die Summen des ganzen Haushalts.",
						},
						{
							unit: { slug: "produktbudget-810102", level: "Produktbudget", key: "810102", name: "Katastrophenschutz" },
							statement: "result",
							reason: "Der Plan druckt unter dieser Budgetgruppe versehentlich die Summen des ganzen Haushalts.",
						},
					]
				: [],
	});

	const areaDefs = [
		{ code: "1", name: "Zentrale Verwaltung", groups: ["1.1.1", "1.2.1", "1.2.2", "1.2.6", "1.2.8", "1.1.2"] },
		{ code: "2", name: "Schule und Kultur", groups: ["2.1.1", "2.1.7", "2.1.8", "2.2.1", "2.4.1", "2.7.2"] },
		{ code: "3", name: "Soziales und Jugend", groups: ["3.1.1", "3.1.5", "3.3.1", "3.6.2", "3.6.5", "3.6.6"] },
		{ code: "4", name: "Gesundheit und Sport", groups: ["4.1.2", "4.1.8", "4.2.1", "4.2.4", "4.2.5", "4.2.6"] },
		{ code: "5", name: "Gestaltung der Umwelt", groups: ["5.1.1", "5.2.2", "5.3.8", "5.4.1", "5.4.6", "5.7.5"] },
		{ code: "6", name: "Zentrale Finanzleistungen", groups: ["6.1.1", "6.1.2", "6.1.3", "6.1.4", "6.1.5", "6.1.6"] },
	];

	const makeTaskTreeForPlan = (py, deltaOffset = 0) => {
		const cols = [
			{ fiscal_year: py - 2, role: "actual" },
			{ fiscal_year: py - 1, role: "previous_plan" },
			{ fiscal_year: py, role: "plan" },
			{ fiscal_year: py + 1, role: "planning" },
			{ fiscal_year: py + 2, role: "planning" },
			{ fiscal_year: py + 3, role: "planning" },
		];
		const baseExp = 24_000_000 + (py - 2020) * 1_200_000 + deltaOffset;
		const baseInc = baseExp - 900_000;
		const rootFigs = cols.map((c, idx) => ({
			fiscal_year: c.fiscal_year,
			role: c.role,
			income: baseInc + idx * 350_000,
			expenses: baseExp + idx * 400_000,
			result: baseInc - baseExp - idx * 50_000,
		}));
		const rootFin = cols.map((c, idx) => ({
			fiscal_year: c.fiscal_year,
			role: c.role,
			operating_in: baseInc + idx * 300_000,
			operating_out: baseExp - 600_000 + idx * 320_000,
			operating: baseInc - baseExp + 600_000,
			investing_in: 0,
			investing_out: 4_688_000 + deltaOffset * 3,
			investing: -(4_688_000 + deltaOffset * 3),
			financing_balance: -(4_688_000 + deltaOffset * 3) + 300_000,
			borrowing: 4_688_000 + deltaOffset * 3,
			repayment: 1_467_700 + idx * 120_000,
		}));

		const nodes = [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamthaushalt",
				code: null,
				unit: null,
				figures: rootFigs,
				financial: rootFin,
				kinds: makeIncomeKinds(cols, 1 + (py - 2020) * 0.04),
			},
		];

		let unitSeq = 0;
		const groupList = [];
		for (const aDef of areaDefs) {
			const areaId = `area-${aDef.code}`;
			nodes.push({
				id: areaId,
				parent: "root",
				kind: "area",
				label: aDef.name,
				code: aDef.code,
				unit: null,
				figures: cols.map((c, idx) => ({
					fiscal_year: c.fiscal_year,
					role: c.role,
					income: 2_000_000 + Number(aDef.code) * 300_000 + idx * 50_000,
					expenses: 4_000_000 + Number(aDef.code) * 200_000 + idx * 60_000,
					result: -2_000_000 + Number(aDef.code) * 100_000,
				})),
			});
			for (const gCode of aDef.groups) {
				const gId = `group-${gCode.replaceAll(".", "-")}`;
				groupList.push({ gId, gCode, areaId });
				nodes.push({
					id: gId,
					parent: areaId,
					kind: "group",
					label: `Produktgruppe ${gCode} Fachbereich`,
					code: gCode,
					unit: null,
					figures: cols.map((c, idx) => ({
						fiscal_year: c.fiscal_year,
						role: c.role,
						income: 250_000 + idx * 10_000,
						expenses: 600_000 + idx * 15_000,
						result: -350_000 - idx * 5_000,
					})),
				});
			}
		}

		// Create 125 realistic leaf units distributed across the 36 product groups.
		// Unit 1 is general finance 6.1.1.00 (with total expenses 5,213,800 in 2026 vs row 15 = 5,132,800).
		const genericUnitPrefixes = [
			"Bürgerbüro Bezirk",
			"Kindergarten Nord",
			"Sportanlage West",
			"Gemeindestraße Ost",
			"Feuerwehrhaus Süd",
			"Grünanlage Mitte",
			"Dorfgemeinschaftshaus",
			"Schulgebäude Ortsteil",
		];
		for (let i = 1; i <= 125; i += 1) {
			unitSeq += 1;
			const isGf = i === 1;
			const isRoad = i === 2;
			const isKita = i === 3;
			const isFire = i === 4;
			const isSwim = i === 5;
			const isSchool = i === 6;
			const isTour = i === 7;
			const isFin = i === 8;
			const grp = isGf
				? groupList.find((g) => g.gCode === "6.1.1")
				: isRoad
					? groupList.find((g) => g.gCode === "5.4.1")
					: isKita
						? groupList.find((g) => g.gCode === "3.6.5")
						: isFire
							? groupList.find((g) => g.gCode === "1.2.6")
							: isSwim
								? groupList.find((g) => g.gCode === "4.2.4")
								: isSchool
									? groupList.find((g) => g.gCode === "2.1.1")
									: isTour
										? groupList.find((g) => g.gCode === "5.7.5")
										: isFin
											? groupList.find((g) => g.gCode === "6.1.2")
											: groupList[(i - 1) % groupList.length];
			const slug = `produktbudget-${String(100000 + unitSeq)}`;
			const code = isGf ? "6.1.1.00" : isFin ? "6.1.2.00" : `${grp.gCode}.${String(i % 100).padStart(2, "0")}`;
			const label = isGf
				? "Steuern, allgemeine Zuweisungen und allgemeine Umlagen"
				: isRoad
					? "Gemeindestraßen und Straßenbeleuchtung"
					: isKita
						? "Tageseinrichtungen für Kinder"
						: isFire
							? "Brandschutz und Katastrophenschutz"
							: isSwim
								? "Strandbad am See und Badeanstalten"
								: isSchool
									? "Grundschule Musterstadt"
									: isTour
										? "Tourismus GmbH"
										: isFin
											? "Sonstige allgemeine Finanzwirtschaft"
											: `${genericUnitPrefixes[i % genericUnitPrefixes.length]} ${i}`;
			const unitDelta = i <= 35 ? deltaOffset * (36 - i) : 0;
			const baseUExp = isGf ? 5_213_800 : (130 - i) * 28_000 + unitDelta;
			const baseUInc = isGf ? 20_197_800 : Math.round(baseUExp * 0.25);
			const invOut = i <= 22 ? (23 - i) * 45_000 + (i <= 15 ? Math.abs(unitDelta) : 0) : 0;
			nodes.push({
				id: `unit-${slug}`,
				parent: grp.gId,
				kind: "unit",
				label,
				code,
				unit: { slug, level: "Produktbudget", key: String(100000 + unitSeq), code, name: label },
				figures: cols.map((c, idx) => ({
					fiscal_year: c.fiscal_year,
					role: c.role,
					income: baseUInc + idx * 5_000,
					expenses: isGf && c.fiscal_year === 2026 ? 5_213_800 : baseUExp + idx * 6_000,
					result: baseUInc - baseUExp - idx * 1_000,
				})),
				financial:
					invOut > 0
						? cols.map((c) => ({
								fiscal_year: c.fiscal_year,
								role: c.role,
								investing_in: 0,
								investing_out: invOut,
								investing: -invOut,
								borrowing: isFin ? 4_688_000 + deltaOffset * 3 : 0,
								repayment: isFin ? 1_467_700 : 0,
							}))
						: undefined,
			});
		}

		return { release, area, plan_year: py, lens: "task", nodes };
	};

	const makeGfUnitDetail = (py) => {
		const cols = [
			{ column: 1, kind: "actual", role: "actual", fiscal_year: py - 2 },
			{ column: 2, kind: "previous_plan", role: "previous_plan", fiscal_year: py - 1 },
			{ column: 3, kind: "plan", role: "plan", fiscal_year: py },
			{ column: 4, kind: "planning", role: "planning", fiscal_year: py + 1 },
			{ column: 5, kind: "planning", role: "planning", fiscal_year: py + 2 },
			{ column: 6, kind: "planning", role: "planning", fiscal_year: py + 3 },
		];
		const isSupp2026 = py === 2026;
		const makeItemLine = (row, item, label, vAct, vPrev, vPlan, vOrigPlan = vPlan) => ({
			row,
			item,
			label,
			breakdown: true,
			amounts: [vAct, vPrev, isSupp2026 ? null : vPlan, vPlan + 10_000, vPlan + 20_000, vPlan + 30_000],
			replaced: isSupp2026
				? [null, null, { amount_eur: vOrigPlan, supplement: 1, page: 584 }, null, null, null]
				: undefined,
			page: 584,
		});
		const lines = [
			{
				row: 1,
				item: null,
				label: "Steuern und ähnliche Abgaben",
				amounts: [10_836_381, 12_387_400, 13_624_100, 13_046_600, 13_349_500, 13_656_800],
				replaced: isSupp2026
					? [null, null, { amount_eur: 13_553_300, supplement: 1, page: 584 }, null, null, null]
					: undefined,
				page: 584,
			},
			makeItemLine(1, "4011000", "Grundsteuer A", 75_848, 86_300, 101_000, 101_000),
			makeItemLine(1, "4012000", "Grundsteuer B", 1_852_882, 2_396_900, py === 2025 ? 2_396_900 : 2_374_500, 2_374_500),
			makeItemLine(1, "4013000", "Gewerbesteuer", 2_143_047, 1_950_000, py === 2025 ? 1_950_000 : 2_000_000, 2_000_000),
			makeItemLine(1, "4021000", "Gemeindeanteil Einkommenssteuer", 5_441_805, 5_846_800, 5_923_700, 5_923_700),
			makeItemLine(1, "4022000", "Gemeindeanteil Umsatzsteuer", 519_683, 544_300, 551_000, 551_000),
			makeItemLine(1, "4031000", "Vergnügungssteuer", 147_682, 130_000, 140_000, 140_000),
			makeItemLine(1, "4032000", "Hundesteuer", 123_263, 137_500, 140_000, 140_000),
			makeItemLine(1, "4034000", "Zweitwohnungssteuer", 379_349, 750_000, 1_700_000, 1_700_000),
			makeItemLine(1, "4051000", "Leistungen nach dem Familienleistungsausgleich", 532_172, 545_600, 623_100, 623_100),
			{
				row: 2,
				item: null,
				label: "Zuwendungen und allgemeine Umlagen",
				amounts: [5_860_628, 6_141_300, 6_573_700, 6_470_300, 6_724_700, 6_923_000],
				replaced: isSupp2026
					? [null, null, { amount_eur: 6_285_200, supplement: 1, page: 584 }, null, null, null]
					: undefined,
				page: 584,
			},
			makeItemLine(2, "4111000", "Schlüsselzuweisung vom Land", 5_305_764, 5_780_900, 5_905_500, 5_905_500),
			makeItemLine(2, "4112000", "Schlüsselzuweisungen an die Zentralen Orte", 248_172, 250_400, 269_700, 269_700),
			makeItemLine(2, "4131000", "Zuweisungen für übergemeindliche Aufgaben", 111_189, 110_000, 110_000, 110_000),
			makeItemLine(2, "4142000", "Zuweisung Gemeinde Kreis", 195_503, 0, 0, 0),
			{
				row: 15,
				item: null,
				label: "Transferaufwendungen",
				amounts: [4_533_473, 4_806_700, 5_132_800, 5_100_100, 5_173_800, 5_248_600],
				replaced: isSupp2026
					? [null, null, { amount_eur: 5_027_400, supplement: 1, page: 584 }, null, null, null]
					: undefined,
				page: 584,
			},
			makeItemLine(15, "5372000", "Kreisumlage", 4_381_193, 4_611_700, 4_842_400, 4_842_400),
			makeItemLine(15, "5341000", "Gewerbesteuerumlage", 152_280, 195_000, 185_000, 185_000),
		];
		return {
			release,
			area,
			plan_year: py,
			unit: {
				slug: "produktbudget-100001",
				level: "Produktbudget",
				key: "100001",
				code: "6.1.1.00",
				name: "Steuern, allgemeine Zuweisungen und allgemeine Umlagen",
			},
			tables: [{ statement: "result", detailed: true, pages: [584], columns: cols, lines }],
		};
	};

	const documents = [];
	const plansSummary = [];
	const snapshots = new Map();
	const detailsByPlanYear = new Map();
	const supplementBundles = [];

	for (const py of planYears) {
		const doc = makeDoc(py, "budget_plan");
		documents.push(doc);
		const isSupp = supplementedYears.has(py);
		const suppRef = isSupp
			? [
					{
						number: 1,
						title: `1. Nachtragshaushalt ${py}`,
						official_url: `https://example.invalid/nachtrag-${py}.pdf`,
						sha256: `${py}f`.padEnd(64, "f"),
						pages: 236,
						source_date: `${py}-12-02`,
					},
				]
			: undefined;
		if (isSupp) documents.push(makeDoc(py, "budget_plan", 1));

		const taskTree = makeTaskTreeForPlan(py, 0);
		const taskIndex = indexLensTree(taskTree);
		const rootFigs = taskTree.nodes[0].figures;
		plansSummary.push({
			plan_year: py,
			document: doc,
			supplements: suppRef,
			units: 125,
			totals: rootFigs,
		});
		snapshots.set(py, {
			planYear: py,
			columns: rootFigs.map((f, idx) => ({ column: idx + 1, kind: f.role, role: f.role, fiscal_year: f.fiscal_year })),
			heldBack: doc.held_back,
			document: doc,
			taskIndex,
		});
		// Match real releases where the oldest plans (2021, 2022) carry summary rows only (no single accounts for 2019/2020).
		if (py >= 2023) {
			detailsByPlanYear.set(py, new Map([["produktbudget-100001", makeGfUnitDetail(py)]]));
		}

		if (isSupp) {
			const origTaskTree = makeTaskTreeForPlan(py, 40_000);
			const planObj = {
				release,
				area,
				plan_year: py,
				document: doc,
				supplements: suppRef,
				lenses: ["task"],
				units: 125,
				totals: rootFigs,
				financial: taskTree.nodes[0].financial,
			};
			const origPlanObj = {
				...planObj,
				supplements: undefined,
				totals: origTaskTree.nodes[0].figures,
				financial: origTaskTree.nodes[0].financial,
			};
			supplementBundles.push({
				plan: planObj,
				originalPlan: origPlanObj,
				taskTree,
				originalTaskTree: origTaskTree,
				deptTree: null,
				originalDeptTree: null,
			});
		}
	}

	const accountsByYear = new Map();
	for (const ay of accountYears) {
		const doc = makeDoc(ay, "annual_accounts");
		documents.push(doc);
		const inc = 24_500_000 + (ay - 2019) * 1_100_000;
		const exp = inc - 450_000;
		accountsByYear.set(ay, {
			release,
			area,
			fiscal_year: ay,
			document: doc,
			columns: [{ column: 1, kind: "actual", role: "actual", fiscal_year: ay }],
			totals: { income: inc, expenses: exp, result: inc - exp },
			financial: {
				operating_in: inc,
				operating_out: exp,
				operating: inc - exp,
				investing_in: 0,
				investing_out: 2_500_000,
				investing: -2_500_000,
				financing_balance: -2_050_000,
				borrowing: 1_000_000 + (ay % 3) * 1_000_000,
				repayment: 900_000 + (ay - 2019) * 60_000,
			},
			result: [
				{
					row: 1,
					feeds: 10,
					sign: 1,
					label: "Steuern und ähnliche Abgaben",
					amounts: [10_500_000 + (ay - 2019) * 500_000],
				},
				{
					row: 2,
					feeds: 10,
					sign: 1,
					label: "Zuwendungen und allgemeine Umlagen",
					amounts: [5_500_000 + (ay - 2019) * 200_000],
				},
				{
					row: 4,
					feeds: 10,
					sign: 1,
					label: "öffentlich-rechtliche Leistungsentgelte",
					amounts: [1_300_000 + (ay - 2019) * 120_000],
				},
				{
					row: 5,
					feeds: 10,
					sign: 1,
					label: "privatrechtliche Leistungsentgelte",
					amounts: [3_000_000 + (ay - 2019) * 100_000],
				},
				{
					row: 6,
					feeds: 10,
					sign: 1,
					label: "Kostenerstattungen und Kostenumlagen",
					amounts: [300_000 + (ay - 2019) * 15_000],
				},
				{ row: 7, feeds: 10, sign: 1, label: "sonstige Erträge", amounts: [1_100_000 + (ay - 2019) * 50_000] },
				{
					row: 19,
					feeds: 21,
					sign: 1,
					label: "Zinsen und sonstige Finanzerträge",
					amounts: [40_000 + (ay - 2019) * 12_000],
				},
				{
					row: 20,
					feeds: 21,
					sign: -1,
					label: "Zinsen und sonstige Finanzaufwendungen",
					amounts: [150_000 + (ay - 2019) * 35_000],
				},
			],
		});
	}

	const years = [];
	for (let fy = 2019; fy <= 2029; fy += 1) {
		const acc = accountsByYear.get(fy);
		const planActualPlanYear = fy + 2 <= 2026 ? fy + 2 : null;
		const ownPlanSnap = snapshots.get(fy);
		if (fy <= 2025) {
			const bestPlanYear = planActualPlanYear ?? fy;
			const bestRole = planActualPlanYear ? "actual" : "plan";
			const bestTotals = snapshots
				.get(bestPlanYear)
				.taskIndex.root.figures.find((f) => f.fiscal_year === fy && f.role === bestRole);
			const plannedTotals = ownPlanSnap?.taskIndex.root.figures.find((f) => f.fiscal_year === fy && f.role === "plan");
			years.push({
				fiscal_year: fy,
				status: "actual",
				best: { plan_year: bestPlanYear, role: bestRole, totals: bestTotals },
				planned: plannedTotals ? { plan_year: fy, role: "plan", totals: plannedTotals } : null,
				accounts: acc ? { fiscal_year: fy, totals: acc.totals, financial: acc.financial } : null,
			});
		} else if (fy === 2026) {
			const bestTotals = snapshots
				.get(2026)
				.taskIndex.root.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan");
			years.push({
				fiscal_year: 2026,
				status: "plan",
				best: { plan_year: 2026, role: "plan", supplement: 1, totals: bestTotals },
				planned: { plan_year: 2026, role: "plan", supplement: 1, totals: bestTotals },
				accounts: null,
			});
		} else {
			const planTotals = snapshots
				.get(2026)
				.taskIndex.root.figures.find((f) => f.fiscal_year === fy && f.role === "planning");
			years.push({
				fiscal_year: fy,
				status: "planning",
				best: { plan_year: 2026, role: "planning", totals: planTotals },
				planned: null,
				accounts: null,
			});
		}
	}

	const population = {
		release: { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "DL-DE-BY-2.0" },
		area,
		source: {
			publisher: "Statistisches Amt",
			title: "Bevölkerung der Gemeinden",
			licence: "DL-DE-BY-2.0",
			official_url: "https://example.invalid/pop",
		},
		figures: Array.from({ length: 15 }, (_, idx) => ({
			reference_date: `${2011 + idx}-12-31`,
			residents: 10_650 + idx * 20,
			census_basis: 2011 + idx === 2022 ? "2022" : null,
		})),
	};

	const financeStats = {
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area,
		sources: [
			{
				id: "stat-amt",
				publisher: "Statistisches Amt",
				title: "Schulden Kernhaushalte",
				licence: "DL-DE-BY-2.0",
				official_url: "https://example.invalid/debt",
			},
			{
				id: "wegweiser",
				publisher: "Bertelsmann Stiftung",
				title: "Wegweiser Kommune",
				licence: "CC-BY-4.0",
				official_url: "https://example.invalid/wk",
			},
		],
		indicators: [
			{
				code: "wegweiser_debt_core",
				label_de: "Schulden Kernhaushalt je Einwohner",
				label_en: "Core budget debt per resident",
				unit: "EUR_per_resident",
				source: "wegweiser",
				values: Array.from({ length: 19 }, (_, idx) => ({ fiscal_year: 2006 + idx, value: 300 + idx * 80 })),
			},
			{
				code: "stat_debt_core_total",
				label_de: "Schulden Kernhaushalt gesamt",
				label_en: "Total core budget debt",
				unit: "EUR",
				source: "stat-amt",
				values: [
					{ fiscal_year: 2022, value: 18_557_000 },
					{ fiscal_year: 2023, value: 16_022_000 },
					{ fiscal_year: 2024, value: 19_659_197 },
				],
			},
			{
				code: "tax_rate_property_b",
				label_de: "Hebesatz Grundsteuer B",
				label_en: "Property tax B assessment rate",
				unit: "percent",
				source: "stat-amt",
				values: [
					{ fiscal_year: 2009, value: 360 },
					{ fiscal_year: 2024, value: 425 },
				],
			},
			{
				code: "tax_rate_trade",
				label_de: "Hebesatz Gewerbesteuer",
				label_en: "Trade tax assessment rate",
				unit: "percent",
				source: "stat-amt",
				values: [
					{ fiscal_year: 2009, value: 360 },
					{ fiscal_year: 2024, value: 380 },
				],
			},
		],
	};

	const topics = [
		{
			id: "kinderbetreuung",
			nameDe: "Kinderbetreuung",
			nameEn: "Childcare",
			descriptionDe: "Kitas",
			descriptionEn: "Childcare",
			measure: "expenses",
			synonymsDe: ["Kita", "Kindergarten", "Krippe"],
			synonymsEn: ["childcare", "daycare"],
			codes: ["3.6.5"],
			unitNames: [],
			featured: true,
		},
		{
			id: "schulen",
			nameDe: "Schulen",
			nameEn: "Schools",
			descriptionDe: "Schulen",
			descriptionEn: "Schools",
			measure: "expenses",
			synonymsDe: ["Schule", "Grundschule", "Bildung"],
			synonymsEn: ["school", "education"],
			codes: ["2.1", "2.2", "2.4"],
			unitNames: [],
			featured: true,
		},
		{
			id: "feuerwehr",
			nameDe: "Feuerwehr",
			nameEn: "Fire brigade",
			descriptionDe: "Feuerwehr",
			descriptionEn: "Fire",
			measure: "expenses",
			synonymsDe: ["Feuerwehr", "Brandschutz"],
			synonymsEn: ["fire brigade", "fire service"],
			codes: ["1.2.6"],
			unitNames: [],
			featured: true,
		},
		{
			id: "baden",
			nameDe: "Baden und Schwimmen",
			nameEn: "Swimming",
			descriptionDe: "Bäder",
			descriptionEn: "Swimming",
			measure: "expenses",
			synonymsDe: ["Schwimmbad", "Strandbad"],
			synonymsEn: ["swimming", "lido"],
			codes: ["4.2.4"],
			unitNames: [],
			featured: true,
		},
		{
			id: "tourismus",
			nameDe: "Tourismus und Kur",
			nameEn: "Tourism and spa",
			descriptionDe: "Tourismus",
			descriptionEn: "Tourism",
			measure: "expenses",
			synonymsDe: ["Tourismus", "Kur"],
			synonymsEn: ["tourism", "spa"],
			codes: ["5.7.5"],
			unitNames: [],
			featured: true,
		},
		{
			id: "steuern",
			nameDe: "Steuern und Zuweisungen",
			nameEn: "Taxes and grants",
			descriptionDe: "Steuern",
			descriptionEn: "Taxes",
			measure: "income",
			synonymsDe: ["Grundsteuer", "Gewerbesteuer", "Steuern"],
			synonymsEn: ["property tax", "trade tax", "taxes"],
			codes: ["6.1.1"],
			unitNames: [],
			items: ["4011000", "4012000", "4013000", "4021000", "4022000", "411"],
			itemsGroupRest: true,
			featured: true,
		},
		{
			id: "kreisumlage",
			nameDe: "Kreisumlage und andere Umlagen",
			nameEn: "District levy and other levies",
			descriptionDe: "Umlagen",
			descriptionEn: "Levies",
			measure: "expenses",
			synonymsDe: ["Kreisumlage", "Gewerbesteuerumlage", "Umlage"],
			synonymsEn: ["district levy", "trade tax levy"],
			codes: ["6.1.1"],
			unitNames: [],
			items: ["Umlage"],
			featured: true,
		},
		{
			id: "zinsen",
			nameDe: "Zinsen für Kredite",
			nameEn: "Interest on loans",
			descriptionDe: "Zinsen",
			descriptionEn: "Interest",
			measure: "interest",
			synonymsDe: ["Zinsen", "Kreditzinsen"],
			synonymsEn: ["interest", "loan interest"],
			codes: ["6.1.2"],
			unitNames: [],
			featured: true,
		},
		{
			id: "strassen",
			nameDe: "Straßen",
			nameEn: "Roads and streets",
			descriptionDe: "Straßen",
			descriptionEn: "Roads",
			measure: "expenses",
			synonymsDe: ["Straße", "Gemeindestraßen", "Straßenbeleuchtung"],
			synonymsEn: ["roads", "streets"],
			codes: ["5.4.1", "5.4.6"],
			unitNames: [],
			featured: false,
		},
	];

	return {
		site: siteUrl,
		budget: { release, area, plans: plansSummary, years },
		documents,
		snapshots,
		accountsByYear,
		detailsByPlanYear,
		supplementBundles: supplementBundles.reverse(), // newest first
		population,
		financeStats,
		topics,
	};
}

test("Real-size synthetic release (Round 2 Reqs 1–5): 7 plans, 7 annual accounts, 125 units, 2 supplements stay well under 60,000 bytes with all 125 units, accurate supplement-dropped topics, 2025 plan + 2026 original-plan taxes, and year-specific topic paths", (t) => {
	const realSizeBase = createRealSizeBriefInputs();
	for (const locale of ["de", "en"]) {
		const res = renderCompactBrief({ ...realSizeBase, locale });
		t.diagnostic(
			`real-size ${locale}: ${res.bytes} bytes (${MAX_COMPACT_BRIEF_BYTES - res.bytes} B spare), units ${res.unitsShown}/${res.unitsTotal}`,
		);
		assertCleanCompactText(res.text, `real-size ${locale}`);
		assert.equal(res.truncatedUnits, false, `real-size ${locale} must include all 125 units without truncation`);
		assert.equal(res.unitsShown, 125, `real-size ${locale} unitsShown`);
		assert.equal(res.unitsTotal, 125, `real-size ${locale} unitsTotal`);
		// F5: Round 2 point 1 requires >= 10,000 bytes spare under 60,000 B.
		assert.ok(
			res.bytes <= MAX_COMPACT_BRIEF_BYTES - 10_000,
			`real-size ${locale} (${res.bytes} B) must stay <= ${MAX_COMPACT_BRIEF_BYTES - 10_000} B (10,000 B spare)`,
		);

		// Point 1: single base address at top + relative paths in tables (not repeating full origin per row).
		assert.ok(res.text.includes(siteOrigin), `${locale}: base address in section 1`);
		const originOccurrences = res.text.split(siteOrigin).length - 1;
		assert.ok(
			originOccurrences <= 4,
			`${locale}: full origin should appear only in metadata/originals links, found ${originOccurrences} times`,
		);

		// Point 1 (Section 11): both supplements present, capped to MAX_SUPPLEMENT_CHANGED_UNITS with remaining count.
		const expectedMoreRe =
			locale === "de"
				? new RegExp(`Weitere ${35 - MAX_SUPPLEMENT_CHANGED_UNITS} geänderte Einheiten`)
				: new RegExp(`${35 - MAX_SUPPLEMENT_CHANGED_UNITS} more changed units`);
		assert.match(res.text, expectedMoreRe, `${locale}: section 11 must state count of remaining changed units`);
		assert.ok(
			res.text.includes(locale === "de" ? "/2026/nachtrag/" : "/en/2026/supplement/"),
			`${locale}: section 11 must link 2026 comparison page`,
		);
		assert.ok(
			res.text.includes(locale === "de" ? "/2025/nachtrag/" : "/en/2025/supplement/"),
			`${locale}: section 11 must link 2025 comparison page`,
		);

		// Point 3: supplement-dropped `kreisumlage` omits lump 5,213,800 € for 2026 and names row 15 (5,132,800 €).
		const topicSecStart = res.text.indexOf("\n## 8. ");
		const topicSecEnd = res.text.indexOf("\n## 9. ");
		const sec8Text = res.text.slice(topicSecStart, topicSecEnd);
		const levyHeading = locale === "de" ? "### Kreisumlage und andere Umlagen" : "### District levy and other levies";
		const levyStart = sec8Text.indexOf(levyHeading);
		const levyEnd = sec8Text.indexOf("\n### ", levyStart + levyHeading.length);
		const levyBlock = sec8Text.slice(levyStart, levyEnd === -1 ? undefined : levyEnd);
		const wrongUnitTotal = locale === "de" ? "5.213.800 €" : "€5,213,800";
		const rightRow15 =
			locale === "de" ? "Transferaufwendungen (Zeile 15): 5.132.800 €" : "Transferaufwendungen (row 15): €5,132,800";
		assert.equal(
			levyBlock.includes(wrongUnitTotal),
			false,
			`${locale}: kreisumlage topic must NOT print whole-unit expenses ${wrongUnitTotal} for 2026`,
		);
		assert.ok(levyBlock.includes(rightRow15), `${locale}: kreisumlage topic must state row 15 sum "${rightRow15}"`);

		// Point 4: Section 5 shows 2025 (Plan) Grundsteuer B (2,396,900) with accounts-by-kind note AND
		// 2026 original-plan single taxes (Grundsteuer B 2,374,500; Gewerbesteuer 2,000,000) marked as original plan.
		const sec5Text = res.text.slice(res.text.indexOf("\n## 5. "), res.text.indexOf("\n## 6. "));
		assert.ok(
			sec5Text.includes(locale === "de" ? "2025 (Plan)" : "2025 (plan)"),
			`${locale}: section 5 must label 2025 single-accounts column as plan`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "2026 (Ursprungsplan)" : "2026 (orig. plan)"),
			`${locale}: section 5 must label 2026 single-accounts column as original plan`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "2.396.900 €" : "€2,396,900"),
			`${locale}: section 5 must include 2025 planned Grundsteuer B (2,396,900)`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "2.374.500 €" : "€2,374,500"),
			`${locale}: section 5 must include 2026 original-plan Grundsteuer B (2,374,500)`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "2.000.000 €" : "€2,000,000"),
			`${locale}: section 5 must include 2026 original-plan Gewerbesteuer (2,000,000)`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "nur nach Arten" : "by kind only"),
			`${locale}: section 5 must explain that 2025 annual accounts report income by kind only`,
		);

		// F1: Section 5.2 must scope default-view patterns strictly to years where those pages exist (2021–2024),
		// explicitly list 2025's /plan/ paths, and state that 2026 original-plan single accounts have no own portal page.
		assert.ok(
			sec5Text.includes(
				locale === "de" ? "/<Jahr>/einnahmen/steuern/ (2021–2024)" : "/en/<year>/income/taxes/ (2021–2024)",
			),
			`${locale}: F1 — section 5.2 must scope default-view taxes pattern strictly to years with existing pages (2021–2024)`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "/2025/plan/einnahmen/steuern/" : "/en/2025/plan/income/taxes/"),
			`${locale}: F1 — section 5.2 must name 2025 plan-view taxes path directly`,
		);
		assert.ok(
			sec5Text.includes(locale === "de" ? "Seiten: /2026/einnahmen/steuern/" : "pages: /en/2026/income/taxes/"),
			`${locale}: F1 — section 5.2 must state that 2026 original-plan single accounts have no own portal page`,
		);

		// F2: Every topic course line in Section 8 must name its measure (expenses/income/interest) and avoid bare "Ergebnis".
		const courseLines = sec8Text
			.split("\n")
			.filter((l) => l.startsWith(locale === "de" ? "- Verlauf" : "- Over the years"));
		assert.ok(courseLines.length >= 8, `${locale}: expected >= 8 topic course lines, got ${courseLines.length}`);
		const measureRe =
			locale === "de"
				? /^- Verlauf \((?:Ausgaben|Einnahmen|gezahlte Zinsen)\):/
				: /^- Over the years \((?:expenses|income|interest paid)\):/;
		for (const line of courseLines) {
			assert.match(line, measureRe, `${locale}: F2 — topic course line must name its measure: ${line}`);
			if (locale === "de") {
				assert.equal(
					line.includes("(Ergebnis)"),
					false,
					`de: F2 — topic course line must use (Ist) instead of ambiguous (Ergebnis): ${line}`,
				);
			}
		}

		// Point 5: Section 8 gives year-parameterized topic path, never hardcoding /2026/ for multi-year series.
		const expectedRoadsPattern = locale === "de" ? "/<Jahr>/themen/strassen/" : "/en/<year>/topics/strassen/";
		assert.ok(
			sec8Text.includes(expectedRoadsPattern),
			`${locale}: section 8 must provide year pattern ${expectedRoadsPattern}`,
		);
		assert.equal(
			sec8Text.includes(locale === "de" ? "/2026/themen/strassen/" : "/en/2026/topics/strassen/"),
			false,
			`${locale}: section 8 must not pin multi-year topic to 2026 alone`,
		);
	}
});

test("Build (Reqs 1–6): compact files match pages (totals, topic, tax, investment, supplement), clean minimal build, ways in, head link, llms.txt, sitemap, and .htaccess", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ask-ai-build-"));
	try {
		// 1. Full build: fixture (supplemented + held-back + investments) + population + finance-stats + topics.toml.
		const topicsFile = path.join(tmpBase, "topics.toml");
		await writeFile(
			topicsFile,
			[
				"[[topics]]",
				'id = "schulen"',
				'name_de = "Schulen"',
				'name_en = "Schools"',
				'description_de = "Grundschulen und Schulverwaltung."',
				'description_en = "Primary schools and school administration."',
				'measure = "expenses"',
				'synonyms_de = ["Grundschule", "Bildung"]',
				'synonyms_en = ["primary school", "education"]',
				'codes = ["2.1"]',
				"unit_names = []",
				"",
			].join("\n"),
			"utf8",
		);
		const distFull = path.join(tmpBase, "dist-full");
		buildSiteToOutDir(fixtureApiDir, distFull, {
			BEVOELKERUNG_API_DIR: popFixtureApiDir,
			FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
			HAUSHALT_TOPICS_FILE: topicsFile,
		});

		const deBrief = await readFile(path.join(distFull, "haushalt-kompakt.txt"), "utf8");
		const enBrief = await readFile(path.join(distFull, "en/budget-brief.txt"), "utf8");
		assertCleanCompactText(deBrief, "full deBrief");
		assertCleanCompactText(enBrief, "full enBrief");

		// Parity check: total (2026 expenses 20.000.000 € / €20,000,000 & 2024 actual 18.400.000 €).
		const homeDe = stripTags(await readFile(path.join(distFull, "index.html"), "utf8"));
		assert.ok(homeDe.includes("20.000.000 €"), "home DE must show 20.000.000 €");
		assert.ok(deBrief.includes("20.000.000 €"), "DE brief must match newest plan total 20.000.000 €");
		assert.ok(deBrief.includes("18.400.000 €"), "DE brief must match newest actual total 18.400.000 €");
		assert.ok(enBrief.includes("€20,000,000"), "EN brief must match newest plan total €20,000,000");
		assert.ok(enBrief.includes("€18,400,000"), "EN brief must match newest actual total €18,400,000");

		// Parity check: one curated topic over the years (`schulen` = 10.000.000 € in 2026 & 9.200.000 € in 2024).
		const topicDe = stripTags(await readFile(path.join(distFull, "2026/themen/schulen/index.html"), "utf8"));
		assert.ok(topicDe.includes("10.000.000 €") && topicDe.includes("9.200.000 €"), "topic page figures");
		assert.ok(deBrief.includes("### Schulen"), "DE brief must include curated topic Schulen");
		assert.ok(deBrief.includes("Grundschule, Bildung"), "DE brief must include topic synonyms");
		assert.ok(
			deBrief.includes("Verlauf (Ausgaben):") &&
				deBrief.includes("2024 (Ist): 9.200.000 €") &&
				deBrief.includes("2026 (Plan): 10.000.000 €"),
			"DE brief topic course must name measure and match topic page across years",
		);
		assert.ok(enBrief.includes("### Schools"), "EN brief must include curated topic Schools");
		assert.ok(enBrief.includes("primary school, education"), "EN brief must include topic synonyms");

		// F8: Every Section 7 and Section 9 address (joined via the stated header rule) must exist in distFull!
		for (const [locale, brief] of [
			["de", deBrief],
			["en", enBrief],
		]) {
			const yearPh = locale === "de" ? "<Jahr>" : "<year>";
			const slugPh = locale === "de" ? "<Slug>" : "<slug>";
			const sec7 = brief.slice(brief.indexOf("\n## 7. "), brief.indexOf("\n## 8. "));
			const sec7PrefixMatch = sec7.match(
				locale === "de"
					? /Seitenpfad für Einträge ohne führendes „\/“: ([^\s]+)<Slug>\//
					: /Page path for entries without a leading “\/”: ([^\s]+)<slug>\//,
			);
			const sec7Prefix = sec7PrefixMatch?.[1] ?? "";
			const sec7TableLines = sec7.split("\n").filter((l) => l.startsWith("|") && !l.startsWith("|-"));
			const sec7HeaderCells = sec7TableLines[0].split("|").slice(1, -1);
			const sec7Years = [...new Set(sec7HeaderCells.flatMap((h) => h.match(/\b20\d{2}\b/g) ?? []))];
			assert.ok(sec7TableLines.length > 2, `${locale}: F8 — expected section 7 rows`);
			let sec7Checked = 0;
			for (const rowLine of sec7TableLines.slice(1)) {
				const rawPathCell = rowLine.split("|").slice(1, -1).at(-1);
				const resolvedPattern = rawPathCell.startsWith("/") ? rawPathCell : `${sec7Prefix}${rawPathCell}/`;
				const expanded = resolvedPattern.includes(yearPh)
					? sec7Years.map((y) => resolvedPattern.replaceAll(yearPh, y))
					: resolvedPattern.split(";").map((s) => s.trim());
				for (const p of expanded) {
					const relFile = path.join(distFull, p.replace(/^\/+/, ""), "index.html");
					await access(relFile);
					sec7Checked += 1;
				}
			}
			assert.ok(sec7Checked >= 8, `${locale}: F8 — expected >= 8 verified section 7 pages, got ${sec7Checked}`);

			const sec9 = brief.slice(brief.indexOf("\n## 9. "), brief.indexOf("\n## 10. "));
			const sec9PatternMatch = sec9.match(
				locale === "de" ? /Seitenpfad jeder Einheit: ([^\s]+)/ : /Page path for each unit: ([^\s]+)/,
			);
			assert.ok(sec9PatternMatch, `${locale}: F8 — missing section 9 unit path pattern`);
			const sec9Pattern = sec9PatternMatch[1];
			const sec9TableLines = sec9.split("\n").filter((l) => l.startsWith("|") && !l.startsWith("|-"));
			let sec9Checked = 0;
			for (const rowLine of sec9TableLines.slice(1)) {
				const slugCell = rowLine.split("|").slice(1, -1).at(-1);
				const fullPath = sec9Pattern.replace(slugPh, slugCell);
				const relFile = path.join(distFull, fullPath.replace(/^\/+/, ""), "index.html");
				await access(relFile);
				sec9Checked += 1;
			}
			assert.ok(sec9Checked >= 10, `${locale}: F8 — expected >= 10 verified section 9 unit pages, got ${sec9Checked}`);
		}

		// Parity check: one investment (Gremien und Verwaltung 300.000 € / €300,000).
		const invDe = stripTags(await readFile(path.join(distFull, "2026/investitionen/index.html"), "utf8"));
		assert.ok(invDe.includes("300.000 €") && invDe.includes("Gremien und Verwaltung"), "investments page figure");
		assert.match(deBrief, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*300\.000 €/, "DE brief investment");
		assert.match(enBrief, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*€300,000/, "EN brief investment");

		// Parity check: one supplemented before/after value (Grundschulen 3.600.000 € -> 3.000.000 €; overall 20.400.000 € -> 20.000.000 €).
		const suppDe = stripTags(await readFile(path.join(distFull, "2026/nachtrag/index.html"), "utf8"));
		assert.ok(suppDe.includes("3.600.000 €") && suppDe.includes("3.000.000 €"), "supplement page before/after");
		assert.match(deBrief, /Grundschulen\|[^|\n]*Ausgaben: 3\.600\.000 € → 3\.000\.000 € \(−600\.000 €\)/);
		assert.match(deBrief, /Ausgaben\|20\.400\.000 €\|20\.000\.000 €\|−400\.000 €/);
		assert.match(enBrief, /Grundschulen\|[^|\n]*Expenses: €3,600,000 → €3,000,000 \(−€600,000\)/);

		// Parity check: debt from official finance statistics (13.150.000 € in 2024).
		assert.ok(deBrief.includes("13.150.000 €"), "DE brief must include official debt total");
		assert.ok(enBrief.includes("€13,150,000"), "EN brief must include official debt total");

		// /llms.txt names both compact files FIRST (before ## Release metadata).
		const llms = await readFile(path.join(distFull, "llms.txt"), "utf8");
		const idxCompactDe = llms.indexOf(`${siteOrigin}/haushalt-kompakt.txt`);
		const idxCompactEn = llms.indexOf(`${siteOrigin}/en/budget-brief.txt`);
		const idxRelease = llms.indexOf("## Release metadata");
		assert.ok(idxCompactDe > 0 && idxCompactDe < idxRelease, "llms.txt must list /haushalt-kompakt.txt first");
		assert.ok(idxCompactEn > 0 && idxCompactEn < idxRelease, "llms.txt must list /en/budget-brief.txt first");

		// Sitemap includes /ki-fragen/ and /en/ask-ai/, and excludes both .txt briefs.
		const sitemap = await readFile(path.join(distFull, "sitemap.xml"), "utf8");
		assert.ok(sitemap.includes(`<loc>${siteOrigin}/ki-fragen/</loc>`), "sitemap must include /ki-fragen/");
		assert.ok(sitemap.includes(`<loc>${siteOrigin}/en/ask-ai/</loc>`), "sitemap must include /en/ask-ai/");
		assert.equal(sitemap.includes("haushalt-kompakt.txt"), false, "sitemap must exclude /haushalt-kompakt.txt");
		assert.equal(sitemap.includes("budget-brief.txt"), false, "sitemap must exclude /en/budget-brief.txt");

		// .htaccess serves both compact files with UTF-8, no-cache, and CORS *.
		const htaccess = await readFile(path.join(distFull, ".htaccess"), "utf8");
		assert.match(htaccess, /AddCharset\s+utf-8[^\n]*\.txt/);
		assert.match(htaccess, /<FilesMatch\s+"\\\.\(html\|xml\|txt\)\$">[\s\S]*?no-cache/);
		const corsLine = htaccess.match(/<If\s+"%\{REQUEST_URI\}\s*=~\s*m#\^\/\(\?:([^#]+)\)\$#">/)?.[1] ?? "";
		assert.ok(corsLine.includes("haushalt-kompakt\\.txt"), ".htaccess CORS must include haushalt-kompakt.txt");
		assert.ok(corsLine.includes("en/budget-brief\\.txt"), ".htaccess CORS must include en/budget-brief.txt");
		assert.equal(corsLine.includes("robots\\.txt"), false, ".htaccess CORS must not include robots.txt");

		// Every non-redirect built HTML page carries <link rel="alternate" type="text/plain"> of its language.
		const htmlFiles = (await collectFiles(distFull)).filter((f) => f.endsWith(".html"));
		let checkedPages = 0;
		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			checkedPages += 1;
			const isEn = rel.startsWith("en/");
			const expectedHref = `${siteOrigin}${compactBriefRoutes[isEn ? "en" : "de"]}`;
			assert.match(
				html,
				new RegExp(
					`<link\\b[^>]*rel="alternate"[^>]*type="text/plain"[^>]*href="${expectedHref.replaceAll(".", "\\.")}"`,
					"i",
				),
				`${rel}: missing <link rel="alternate" type="text/plain" href="${expectedHref}">`,
			);
		}
		assert.ok(checkedPages > 50, `Expected >50 HTML pages checked, got ${checkedPages}`);

		// Start page quiet line near #bild.
		for (const [rel, promptPhrase, linkPhrase, href] of [
			["index.html", "Lieber fragen?", "So geht es mit Ihrer KI-App", routes.askAi.de],
			["en/index.html", "Rather just ask?", "How to use your AI app", routes.askAi.en],
		]) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			const idxBild = html.indexOf('id="bild"');
			const idxAsk = html.indexOf("data-home-ask-ai");
			const idxYears = html.indexOf("data-years-chart");
			assert.ok(idxBild > 0 && idxAsk > idxBild && idxAsk < idxYears, `${rel}: Ask AI line must sit near #bild`);
			assert.ok(html.includes(promptPhrase) && html.includes(linkPhrase) && html.includes(`href="${href}"`));
		}

		// /ki-fragen/ and /en/ask-ai/ content checks (no logos, no ?q=, 8–10 grouped questions, download attr, honest box).
		for (const [locale, rel, expectedBrief] of [
			["de", "ki-fragen/index.html", "/haushalt-kompakt.txt"],
			["en", "en/ask-ai/index.html", "/en/budget-brief.txt"],
		]) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			assert.doesNotMatch(html, /\?q=/i, `${rel}: must not use undocumented ?q= prefill links`);
			assert.doesNotMatch(html, /<img\b/i, `${rel}: must not embed vendor logos`);
			for (const host of ["chatgpt.com", "gemini.google.com", "claude.ai"]) {
				assert.ok(html.includes(`https://${host}/`), `${rel}: missing link to ${host}`);
			}
			const qCount = (html.match(/data-question-item/g) ?? []).length;
			assert.ok(qCount >= 8 && qCount <= 10, `${rel}: expected 8–10 example questions, got ${qCount}`);
			const dlMatch = html.match(/<a\b[^>]*data-brief-download[^>]*>/i)?.[0] ?? "";
			assert.ok(dlMatch.includes(`href="${expectedBrief}"`), `${rel}: download link href mismatch`);
			const dlName = dlMatch.match(/\bdownload="([^"]+)"/i)?.[1] ?? "";
			assert.ok(
				dlName.includes("musterstadt") && dlName.includes("2026-01-15.1"),
				`${rel}: download filename "${dlName}" must carry municipality and release`,
			);
			assert.match(html, /data-honest-box/, `${rel}: missing honest box`);
			const expectedCopyLabel = locale === "de" ? de.askAi.copyPromptButton : en.askAi.copyPromptButton;
			assert.ok(html.includes(expectedCopyLabel), `${rel}: missing copy button label "${expectedCopyLabel}"`);
		}

		// 2. Taxes & minimal build (NO population, NO finance-stats, NO supplement, NO topics.toml):
		//    verifies tax parity with /2026/einnahmen/steuern/ AND clean minimal build.
		const distTaxes = path.join(tmpBase, "dist-taxes");
		buildSiteToOutDir(fixtureTaxesApiDir, distTaxes);
		const taxDeBrief = await readFile(path.join(distTaxes, "haushalt-kompakt.txt"), "utf8");
		const taxEnBrief = await readFile(path.join(distTaxes, "en/budget-brief.txt"), "utf8");
		assertCleanCompactText(taxDeBrief, "minimal+taxes DE brief");
		assertCleanCompactText(taxEnBrief, "minimal+taxes EN brief");

		const steuernHtml = stripTags(await readFile(path.join(distTaxes, "2026/einnahmen/steuern/index.html"), "utf8"));
		assert.ok(steuernHtml.includes("Gewerbesteuer") && steuernHtml.includes("2.100.000 €"), "taxes page Gewerbesteuer");
		assert.ok(steuernHtml.includes("Grundsteuer B") && steuernHtml.includes("2.400.000 €"), "taxes page Grundsteuer B");
		assert.ok(
			taxDeBrief.includes("Gewerbesteuer") && taxDeBrief.includes("2.100.000 €"),
			"DE brief must match Gewerbesteuer from /2026/einnahmen/steuern/",
		);
		assert.ok(
			taxDeBrief.includes("Grundsteuer B") && taxDeBrief.includes("2.400.000 €"),
			"DE brief must match Grundsteuer B from /2026/einnahmen/steuern/",
		);
		assert.ok(
			taxEnBrief.includes("Gewerbesteuer") && taxEnBrief.includes("€2,100,000"),
			"EN brief must match Gewerbesteuer from /en/2026/income/taxes/",
		);
		assert.ok(
			taxEnBrief.includes("Grundsteuer B") && taxEnBrief.includes("€2,400,000"),
			"EN brief must match Grundsteuer B from /en/2026/income/taxes/",
		);
		// F1: Every expanded Section 5 path in distTaxes must resolve to an existing built page in distTaxes!
		for (const [locale, brief] of [
			["de", taxDeBrief],
			["en", taxEnBrief],
		]) {
			const yearPh = locale === "de" ? "<Jahr>" : "<year>";
			const sec5 = brief.slice(brief.indexOf("\n## 5. "), brief.indexOf("\n## 6. "));
			// Every `/<Jahr>/...` pattern in section 5 must be followed by its explicit year list `(YYYY...)`.
			const patternMatches = [...sec5.matchAll(/(\/(?:en\/)?<(?:Jahr|year)>\/[^\s,.;)]+)\s*\(([^)]+)\)/g)];
			assert.ok(patternMatches.length >= 2, `${locale}: F1 — section 5 patterns must carry explicit year lists`);
			for (const [, pat, yearList] of patternMatches) {
				const years = [];
				for (const part of yearList.split(",")) {
					const m = part.trim().match(/^(\d{4})(?:[–-](\d{4}))?$/);
					assert.ok(m, `${locale}: F1 — unexpected year token "${part}" beside ${pat}`);
					const start = Number(m[1]);
					const end = m[2] ? Number(m[2]) : start;
					for (let y = start; y <= end; y += 1) years.push(y);
				}
				for (const y of years) {
					const resolved = pat.replaceAll(yearPh, String(y)).split("#")[0];
					await access(path.join(distTaxes, resolved.replace(/^\/+/, ""), "index.html"));
				}
			}
		}

		// Minimal fixture without population, finance-stats or supplement states each absence honestly.
		assert.ok(taxDeBrief.includes(de.compactBrief.sec4NoPopulationNote));
		assert.ok(taxDeBrief.includes(de.compactBrief.sec6NoDebtStatsNote));
		assert.ok(taxDeBrief.includes(de.compactBrief.sec11NoSupplementsNote));
		assert.ok(taxEnBrief.includes(en.compactBrief.sec4NoPopulationNote));
		assert.ok(taxEnBrief.includes(en.compactBrief.sec6NoDebtStatsNote));
		assert.ok(taxEnBrief.includes(en.compactBrief.sec11NoSupplementsNote));
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Chromium CDP (Reqs 2, 4, 5, 6): clipboard copy (prompt & question), zero layout shift, download start, zero CSP violations, complete without JS, and header at 375/768/1024/1280 px", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("REQUIRE_CHROMIUM=1 set, but no headless Chromium binary was found");
		}
		t.skip("No headless Chromium binary found");
		return;
	}

	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ask-ai-cdp-"));
	const distDir = path.join(tmpBase, "dist");
	const downloadDir = path.join(tmpBase, "downloads");
	await mkdir(downloadDir, { recursive: true });

	buildSiteToOutDir(fixtureApiDir, distDir, {
		BEVOELKERUNG_API_DIR: popFixtureApiDir,
		FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
	});

	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const cspHeader = htaccess.match(/^\s*Header\s+always\s+set\s+Content-Security-Policy\s+"([^"]+)"/m)?.[1];
	assert.ok(cspHeader, "generated .htaccess must contain CSP header");

	// Serve distDir over 127.0.0.1 with the generated .htaccess CSP header.
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(distDir, rel);
			if (!filePath.startsWith(path.resolve(distDir))) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			const content = await readFile(filePath);
			res.writeHead(200, {
				"content-type": MIME_TYPES[ext] ?? "application/octet-stream",
				"content-security-policy": cspHeader,
			});
			res.end(content);
		} catch {
			res.writeHead(404).end();
		}
	});
	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const origin = `http://127.0.0.1:${server.address().port}`;
	const browser = await launchCdpBrowser(chromeBin);

	try {
		await browser.send("Browser.setDownloadBehavior", {
			behavior: "allow",
			downloadPath: downloadDir,
			eventsEnabled: true,
		});
		await browser.send("Page.addScriptToEvaluateOnNewDocument", {
			source: `
				window.__cspViolations = [];
				document.addEventListener("securitypolicyviolation", (e) => {
					window.__cspViolations.push({ directive: e.violatedDirective, blockedURI: e.blockedURI });
				});
				// Stands in for the clipboard and keeps what the page puts there: full Chromium
				// denies the real one in headless mode on GitHub's machines.
				window.__copied = null;
				Clipboard.prototype.writeText = async function (text) {
					window.__copied = text;
				};
			`,
		});

		// 1. Copy button (prompt + example question), status announcement, zero layout shift at 1280 px & 375 px, and download start.
		for (const vp of [
			{ w: 1280, h: 900 },
			{ w: 375, h: 812 },
		]) {
			await browser.setViewport(vp.w, vp.h);
			for (const route of ["/ki-fragen/", "/en/ask-ai/"]) {
				await browser.goto(`${origin}${route}`);
				const cspViolations = await browser.eval("window.__cspViolations");
				assert.deepEqual(cspViolations, [], `${vp.w}px ${route}: unexpected CSP violations`);

				const copyRes = await browser.eval(`(async () => {
					const promptBox = document.getElementById("ask-ai-prompt");
					const step2 = document.getElementById("step-2-heading");
					const promptBtn = document.querySelector("[data-copy-prompt-btn]");
					const promptStatus = promptBtn.closest("[data-copy-control]").querySelector("[data-copy-status]");

					const beforePromptTop = Math.round(promptBox.getBoundingClientRect().top);
					const beforeStep2Top = Math.round(step2.getBoundingClientRect().top);
					const shownPrompt = promptBox.value.trim();

					promptBtn.click();
					await new Promise((r) => setTimeout(r, 120));
					const clipPrompt = window.__copied;
					const statusText = promptStatus.textContent.trim();
					const afterPromptTop = Math.round(promptBox.getBoundingClientRect().top);
					const afterStep2Top = Math.round(step2.getBoundingClientRect().top);

					const qBtn = document.querySelector("[data-copy-question-btn]");
					const qTarget = document.getElementById(qBtn.getAttribute("commandfor"));
					const qText = qTarget.textContent.trim();
					const qStatus = qBtn.closest("[data-copy-control]").querySelector("[data-copy-status]");
					const beforeQBtnNextTop = Math.round(document.querySelector("[data-honest-box]").getBoundingClientRect().top);
					qBtn.click();
					await new Promise((r) => setTimeout(r, 120));
					const clipQuestion = window.__copied;
					const qStatusText = qStatus.textContent.trim();
					const afterQBtnNextTop = Math.round(document.querySelector("[data-honest-box]").getBoundingClientRect().top);

					return {
						shownPrompt,
						clipPrompt,
						statusText,
						beforePromptTop,
						afterPromptTop,
						beforeStep2Top,
						afterStep2Top,
						qText,
						clipQuestion,
						qStatusText,
						beforeQBtnNextTop,
						afterQBtnNextTop,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);

				// F6: Copied prompt must end with a trailing space so a resident can type directly behind it.
				assert.equal(
					copyRes.clipPrompt,
					`${copyRes.shownPrompt} `,
					`${vp.w}px ${route}: F6 — copied prompt must match shown text with a trailing space`,
				);
				assert.ok(copyRes.statusText.length > 0, `${vp.w}px ${route}: status live region must announce confirmation`);
				assert.equal(
					copyRes.afterPromptTop,
					copyRes.beforePromptTop,
					`${vp.w}px ${route}: copying prompt caused layout shift on promptBox`,
				);
				assert.equal(
					copyRes.afterStep2Top,
					copyRes.beforeStep2Top,
					`${vp.w}px ${route}: copying prompt caused layout shift on step 2`,
				);
				assert.equal(
					copyRes.clipQuestion,
					`${copyRes.shownPrompt}\n${copyRes.qText}`,
					`${vp.w}px ${route}: example question button must copy prompt + question`,
				);
				assert.ok(copyRes.qStatusText.length > 0, `${vp.w}px ${route}: question status must announce confirmation`);
				assert.equal(
					copyRes.afterQBtnNextTop,
					copyRes.beforeQBtnNextTop,
					`${vp.w}px ${route}: copying question caused layout shift`,
				);
				assert.ok(copyRes.sw <= copyRes.vw, `${vp.w}px ${route}: horizontal overflow ${copyRes.sw} > ${copyRes.vw}`);

				// F4: Keyboard Enter activation on the prompt copy button copies the prompt.
				if (vp.w === 1280) {
					await browser.eval(`(async () => {
						window.__copied = "stale";
						document.querySelector("[data-copy-prompt-btn]").focus();
					})()`);
					await browser.send("Input.dispatchKeyEvent", {
						type: "rawKeyDown",
						key: "Enter",
						code: "Enter",
						text: "\r",
						unmodifiedText: "\r",
						windowsVirtualKeyCode: 13,
						nativeVirtualKeyCode: 13,
					});
					await browser.send("Input.dispatchKeyEvent", {
						type: "char",
						key: "Enter",
						code: "Enter",
						text: "\r",
						unmodifiedText: "\r",
						windowsVirtualKeyCode: 13,
						nativeVirtualKeyCode: 13,
					});
					await browser.send("Input.dispatchKeyEvent", {
						type: "keyUp",
						key: "Enter",
						code: "Enter",
						windowsVirtualKeyCode: 13,
						nativeVirtualKeyCode: 13,
					});
					const kbClip = await browser.eval(
						"(async () => { await new Promise((r) => setTimeout(r, 120)); return window.__copied; })()",
					);
					assert.equal(
						kbClip,
						`${copyRes.shownPrompt} `,
						`${route}: F4 — pressing Enter on focused copy button must copy prompt`,
					);
				}

				// Verify download starts via CDP on desktop pass.
				if (vp.w === 1280) {
					const dlEvent = browser.nextEvent("Browser.downloadWillBegin");
					const expectedName = await browser.eval(`(() => {
						const link = document.querySelector("[data-brief-download]");
						link.click();
						return link.getAttribute("download");
					})()`);
					const dl = await dlEvent;
					assert.equal(dl.suggestedFilename, expectedName, `${route}: download suggestedFilename mismatch`);
					assert.deepEqual(
						await browser.eval("window.__cspViolations"),
						[],
						`${route}: CSP violation after copy/download`,
					);
				}
			}
		}

		// 2. Header check across all 4 required widths: 375, 768, 1024, and 1280 px (F4: measure real bar height + open menu & focus Ask AI link at <=1024px!).
		for (const [vpW, vpH, maxHeaderH] of [
			[375, 812, 110],
			[768, 900, 72],
			[1024, 900, 72],
			[1280, 900, 72],
		]) {
			await browser.setViewport(vpW, vpH);
			for (const route of ["/", "/2026/", "/en/2026/", "/ki-fragen/", "/en/ask-ai/"]) {
				await browser.goto(`${origin}${route}`);
				const expectedAskHref = route.startsWith("/en/") ? "/en/ask-ai/" : "/ki-fragen/";
				const hdr = await browser.eval(`(() => {
					const header = document.querySelector("header.site-nav");
					const inner = document.querySelector("header.site-nav .nav-inner");
					const navLinks = [...document.querySelectorAll("header.site-nav .nav-links a")].filter((a) => {
						const r = a.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					});
					const tops = navLinks.map((a) => Math.round(a.getBoundingClientRect().top));
					const linkRows = tops.length > 0 ? new Set(tops.map((y) => Math.round(y / 8))).size : 0;
					const hRect = header.getBoundingClientRect();
					const iRect = inner.getBoundingClientRect();
					let headerH = Math.round(hRect.height > 0 ? hRect.height : iRect.height);
					if (headerH === 0) {
						const rows = [
							document.querySelector(".brand-cluster"),
							document.querySelector(".header-context"),
						].filter((el) => el && el.getBoundingClientRect().height > 0);
						if (rows.length > 0) {
							const minTop = Math.min(...rows.map((el) => el.getBoundingClientRect().top));
							const maxBottom = Math.max(...rows.map((el) => el.getBoundingClientRect().bottom));
							headerH = Math.round(maxBottom - minTop);
						}
					}

					let askLinkVisible = false;
					let askLinkFocusable = false;
					if (navLinks.length > 0) {
						const link = navLinks.find((a) => a.getAttribute("href") === ${JSON.stringify(expectedAskHref)});
						if (link) {
							const r = link.getBoundingClientRect();
							askLinkVisible = r.width > 0 && r.height > 0;
							link.focus();
							askLinkFocusable = document.activeElement === link;
						}
					} else {
						const menu = document.querySelector("header.site-nav details[data-phone-menu]");
						if (menu) {
							menu.open = true;
							const link = menu.querySelector('a[href="${expectedAskHref}"]');
							if (link) {
								const r = link.getBoundingClientRect();
								askLinkVisible = r.width > 0 && r.height > 0;
								link.focus();
								askLinkFocusable = document.activeElement === link;
							}
							menu.open = false;
						}
					}
					return {
						headerH,
						linkRows,
						visibleLinks: navLinks.length,
						askLinkVisible,
						askLinkFocusable,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
				t.diagnostic(
					`Header ${vpW}px ${route}: h=${hdr.headerH}px linkRows=${hdr.linkRows} visibleLinks=${hdr.visibleLinks} askVisible=${hdr.askLinkVisible} askFocus=${hdr.askLinkFocusable} sw=${hdr.sw}/${hdr.vw}`,
				);
				assert.ok(hdr.sw <= hdr.vw, `Header ${vpW}px ${route}: horizontal overflow ${hdr.sw} > ${hdr.vw}`);
				assert.ok(
					hdr.headerH > 0 && hdr.headerH <= maxHeaderH,
					`Header ${vpW}px ${route}: height ${hdr.headerH}px must be in (0, ${maxHeaderH}]`,
				);
				assert.equal(hdr.askLinkVisible, true, `Header ${vpW}px ${route}: F4 — Ask AI link must be visible`);
				assert.equal(hdr.askLinkFocusable, true, `Header ${vpW}px ${route}: F4 — Ask AI link must be focusable`);
				if (vpW === 1280) {
					assert.equal(hdr.linkRows, 1, `Header 1280px ${route}: nav links wrapped onto ${hdr.linkRows} rows`);
				}
			}
		}

		// 3. No-JS completeness: disable JavaScript via CDP and verify the entire page works and renders completely.
		// Set viewport first and navigate via Page.navigate + Page.loadEventFired because requestAnimationFrame
		// does not tick while page script execution is disabled.
		await browser.setViewport(375, 812);
		await browser.send("Emulation.setScriptExecutionDisabled", { value: true });
		for (const route of ["/ki-fragen/", "/en/ask-ai/"]) {
			const loaded = browser.nextEvent("Page.loadEventFired");
			await browser.send("Page.navigate", { url: `${origin}${route}` });
			await loaded;
			const evalRes = await browser.send("Runtime.evaluate", {
				expression: `(() => {
					const promptBox = document.getElementById("ask-ai-prompt");
					const appLinks = [...document.querySelectorAll("[data-ai-app-links] a")].filter((a) => a.getBoundingClientRect().height > 0);
					const questions = [...document.querySelectorAll("[data-question-item]")].filter((el) => el.getBoundingClientRect().height > 0);
					const dl = document.querySelector("[data-brief-download]");
					const honest = document.querySelector("[data-honest-box]");
					const noscriptHint = document.querySelector(".noscript-hint");
					const visibleCopyBtns = [...document.querySelectorAll("[data-copy-prompt-btn], [data-copy-question-btn]")].filter(
						(b) => {
							const r = b.getBoundingClientRect();
							return r.width > 0 || r.height > 0;
						},
					).length;
					return {
						noscriptRendered: Boolean(noscriptHint && noscriptHint.getBoundingClientRect().height > 0),
						visibleCopyBtns,
						promptLen: promptBox ? promptBox.value.trim().length : 0,
						promptVisible: Boolean(promptBox && promptBox.getBoundingClientRect().height > 40),
						appLinkCount: appLinks.length,
						questionCount: questions.length,
						hasDownload: Boolean(dl && dl.hasAttribute("download") && dl.getBoundingClientRect().height > 0),
						hasHonest: Boolean(honest && honest.getBoundingClientRect().height > 40),
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`,
				returnByValue: true,
			});
			const noJs = evalRes.result?.value;
			assert.equal(noJs.noscriptRendered, true, `No-JS ${route}: <noscript> hint must render when JS is disabled`);
			assert.equal(
				noJs.visibleCopyBtns,
				0,
				`No-JS ${route}: F7 — inert copy buttons must be hidden when JS is disabled`,
			);
			assert.ok(noJs.promptLen > 200 && noJs.promptVisible, `No-JS ${route}: prompt must be visible and non-empty`);
			assert.equal(noJs.appLinkCount, 3, `No-JS ${route}: all 3 AI app links must be visible`);
			assert.ok(
				noJs.questionCount >= 8 && noJs.questionCount <= 10,
				`No-JS ${route}: example questions must be visible`,
			);
			assert.equal(noJs.hasDownload, true, `No-JS ${route}: download link must be visible`);
			assert.equal(noJs.hasHonest, true, `No-JS ${route}: honest box must be visible`);
			assert.ok(noJs.sw <= noJs.vw, `No-JS ${route}: horizontal overflow ${noJs.sw} > ${noJs.vw}`);
		}
		await browser.send("Emulation.setScriptExecutionDisabled", { value: false });
	} finally {
		await browser.close();
		await new Promise((resolve) => server.close(resolve));
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Docs: docs/ideas/haushalt-portal.md and docs/development/deploy.md document /ki-fragen/ and the compact briefs", async () => {
	const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	for (const needle of ["/ki-fragen/", "/en/ask-ai/", "/haushalt-kompakt.txt", "/en/budget-brief.txt", "60,000"]) {
		assert.ok(ideaDoc.includes(needle), `docs/ideas/haushalt-portal.md must mention "${needle}"`);
	}
	const deployDoc = await readFile(path.join(repoRoot, "docs/development/deploy.md"), "utf8");
	for (const needle of ["/haushalt-kompakt.txt", "/en/budget-brief.txt", "/ki-fragen/"]) {
		assert.ok(deployDoc.includes(needle), `docs/development/deploy.md must mention "${needle}"`);
	}
});
