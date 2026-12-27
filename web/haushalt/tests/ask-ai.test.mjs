// Verification tests for hh-ask-short (Requirements 1–8):
// 1. Topic-split plain-text files in DE & EN: overview (/haushalt-kompakt.txt,
//    /en/budget-brief.txt with links to all other files at the end), taxes,
//    tasks, topics, units (divided by main area when > 9,000 chars),
//    investments, and supplements.
// 2. Hard 9,000-character limit per file counted in characters; loud build
//    failure naming file and size above the limit; rule-based main-area
//    splitting for long lists; zero lost figures or addresses compared with
//    the unsplit whole.
// 3. Shared head <= 900 chars (municipality, contents, release, base URL, the
//    5 core rules, truncation warning) and final line "Ende der Datei" /
//    "End of file"; most asked figures first.
// 4. Prepared prompt <= 1,500 chars naming all addresses with everyday words,
//    asking to open only the 1–2 matching files, never asking for an
//    attachment, naming any address that fails to open.
// 5. Example questions copy a focused prompt naming only the 1–2 files that
//    answer them; a test finds every answer's figure in those 1–2 files.
// 6. Page (/ki-fragen/, /en/ask-ai/): copy, paste, ask; download button and
//    attach-file fallback gone (and their texts/scripts); honest box stays.
// 7. llms.txt, <link rel="alternate" type="text/plain">, .htaccess,
//    scripts/check-live.sh and docs name the new files; sitemap stays free
//    of them; docs/ideas/haushalt-portal.md records the measurement.
// 8. Chromium CDP: clipboard copy (main prompt & focused per-question prompt),
//    zero layout shift, zero CSP violations, complete without JS, header widths.

import assert from "node:assert/strict";
import { access, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import astroConfig from "../astro.config.mjs";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { briefTopicPart, briefTopicRoute, compactBriefRoutes, routes } from "../src/i18n/routes.ts";
import { buildAskAiPrompt, buildExampleQuestionPrompt, MAX_ASK_AI_PROMPT_CHARS } from "../src/lib/ask-ai.ts";
import { indexLensTree } from "../src/lib/budget.ts";
import {
	MAX_BRIEF_FILE_CHARS,
	MAX_BRIEF_HEAD_CHARS,
	MAX_SUPPLEMENT_CHANGED_UNITS,
	renderCompactBriefs,
} from "../src/lib/compact-brief.ts";
import { formatEuroExact, formatPercentValue } from "../src/lib/format.ts";
import { codeMatchesPattern } from "../src/lib/instance-config.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, MIME_TYPES } from "./helpers/chrome.mjs";
import { buildSyntheticFinanceStats, buildSyntheticPopulation } from "./helpers/finance-stats.mjs";
import { enrichAccountsPayload, enrichApiDir, enrichLensTree, enrichUnitDetail } from "./helpers/row-meta.mjs";
import { buildSyntheticInvestments, buildSyntheticSeries } from "./helpers/series.mjs";
import { buildSyntheticSupplements, buildSyntheticTopicsList } from "./helpers/topics.mjs";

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

const EXPECTED_TOPICS = [
	"overview",
	"debt",
	"taxes",
	"tasks",
	"topics",
	"units",
	"investments",
	"supplements",
	"terms",
];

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

/** Extract every formatted euro amount and percentage token from plain text. */
function extractFigureTokens(text) {
	const matches = text.match(/(?:[+−-])?(?:€\s?\d[\d.,]*|\d[\d.,]*\s?€|\d[\d.,]*\s?%)/g) ?? [];
	return new Set(matches.map((m) => m.replace(/\s+/g, " ").trim()));
}

/** Extract every portal path (`/2026/...`, `/en/...`, `/statistik/`, `/verlauf/...`, `/glossar/`) and https URL. */
function extractAddressTokens(text) {
	const urls = [...text.matchAll(/https:\/\/[^\s),;]+/g)].map((m) => m[0].replace(/[.,;:]+$/, ""));
	const paths = [
		...text.matchAll(
			/(?:^|[\s|(])(\/(?:en\/)?(?:20\d{2}|<Jahr>|<year>|verlauf|trend|statistik|statistics|daten|data|glossar|glossary|haushalt-[a-z0-9-]+\.txt|budget-[a-z0-9-]+\.txt)[^\s|,;)]*)/gm,
		),
	].map((m) => m[1].replace(/[.,;:]+$/, ""));
	return new Set([...urls, ...paths]);
}

function assertCleanBriefFile(file, locale, label, maxChars = MAX_BRIEF_FILE_CHARS) {
	const text = file.text;
	assert.equal(file.chars, text.length, `${label}: chars property must equal text.length`);
	assert.ok(
		text.length > 400 && text.length <= maxChars,
		`${label}: character length ${text.length} must be in (400, ${maxChars}]`,
	);
	assert.ok(
		file.headChars > 200 && file.headChars <= MAX_BRIEF_HEAD_CHARS,
		`${label}: head length ${file.headChars} must be in (200, ${MAX_BRIEF_HEAD_CHARS}]`,
	);
	assert.ok(text.startsWith("# "), `${label}: must start with level-1 heading`);
	const expectedEnd = locale === "de" ? "Ende der Datei" : "End of file";
	const nonEmptyLines = text.split("\n").filter((l) => l.trim().length > 0);
	assert.equal(nonEmptyLines.at(-1), expectedEnd, `${label}: last line must be "${expectedEnd}"`);
	const headSlice = text.slice(0, file.headChars);
	assert.ok(headSlice.includes(expectedEnd), `${label}: head must reference "${expectedEnd}" truncation check`);
	const expectedRules = (locale === "de" ? de : en).compactBrief.headRules;
	assert.equal(expectedRules.length, 5, `${label}: expected exactly 5 core rules`);
	for (let r = 0; r < expectedRules.length; r += 1) {
		assert.ok(
			headSlice.includes(`${r + 1}. ${expectedRules[r]}`),
			`${label}: head must include rule ${r + 1} verbatim: "${expectedRules[r]}"`,
		);
	}
	assert.doesNotMatch(headSlice, /^6\.\s/m, `${label}: head must not include a 6th rule`);

	assert.doesNotMatch(text, /\b(?:undefined|null|NaN)\b/, `${label}: must not contain undefined, null, or NaN`);
	assert.doesNotMatch(text, /\[object\s/, `${label}: must not contain [object ...]`);
	assert.doesNotMatch(text, /\{[a-zA-Z_][a-zA-Z0-9_]*\}/, `${label}: must not contain unresolved {placeholder}`);
	assert.doesNotMatch(
		text,
		/\b(?:investing_out|investing_in|fiscal_year|held_back_tables|budget_plan|annual_accounts|previous_plan|wegweiser_debt_core)\b/,
		`${label}: must not leak raw API keys`,
	);
	for (const line of text.split("\n")) {
		if (!line.startsWith("|")) continue;
		for (const c of line.split("|").slice(1, -1)) {
			assert.ok(c.trim().length > 0, `${label}: empty Markdown table cell in line: ${line}`);
		}
	}
}

function assertNoAttachmentPrompt(prompt, locale, label) {
	assert.ok(
		prompt.length <= MAX_ASK_AI_PROMPT_CHARS,
		`${label}: prompt length ${prompt.length} exceeds ${MAX_ASK_AI_PROMPT_CHARS}`,
	);
	assert.doesNotMatch(
		prompt,
		/anzuhängen|anhang|attach|hochladen|hochzuladen|upload|datei\s+(?:senden|schicken)|send\s+(?:a\s+|the\s+)?file/i,
		`${label}: prompt must never ask for an attachment or file upload`,
	);
	if (locale === "de") {
		assert.match(prompt, /Ich möchte/i, `${label}: DE prompt must be polite first person`);
		assert.match(prompt, /nicht aus dem Gedächtnis/i, `${label}: DE prompt must forbid answering from memory`);
		assert.match(prompt, /genau diese Adresse/i, `${label}: DE prompt must ask app to name failed address`);
	} else {
		assert.match(prompt, /I would like/i, `${label}: EN prompt must be polite first person`);
		assert.match(prompt, /not answer from memory/i, `${label}: EN prompt must forbid answering from memory`);
		assert.match(prompt, /which address failed/i, `${label}: EN prompt must ask app to name failed address`);
	}
}

function createSyntheticUnitsBriefInputs(unitCount, areaCount, groupsPerArea = 1) {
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
	];
	for (let a = 1; a <= areaCount; a += 1) {
		nodes.push({
			id: `area-${a}`,
			parent: "root",
			kind: "area",
			label: `Aufgabenbereich ${a}`,
			code: String(a),
			unit: null,
			figures: [fig2026],
		});
		for (let g = 1; g <= groupsPerArea; g += 1) {
			nodes.push({
				id: `group-${a}-${g}`,
				parent: `area-${a}`,
				kind: "group",
				label: `Kommunale Produktgruppe ${a}.${g} mit ausfuehrlicher Bezeichnung`,
				code: `${a}.${g}`,
				unit: null,
				figures: [fig2026],
			});
		}
	}
	for (let i = 1; i <= unitCount; i += 1) {
		const a = ((i - 1) % areaCount) + 1;
		const slug = `produktbudget-${String(10000 + i)}`;
		const exp = (unitCount - i + 1) * 1000;
		const inc = Math.round(exp * 0.2);
		nodes.push({
			id: `unit-${slug}`,
			parent: `group-${a}-1`,
			kind: "unit",
			label: `Kommunale Einrichtung Nummer ${i}`,
			code: `${a}.1.${i}`,
			unit: {
				slug,
				level: "Produktbudget",
				key: String(10000 + i),
				code: `${a}.1.${i}`,
				name: `Kommunale Einrichtung Nummer ${i}`,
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
		supplements: null,
		population: null,
		financeStats: null,
		topics: [],
	};
}

test("Unit (Reqs 1–5): shared head <= 900 chars, end marker, main-area splitting without loss, loud failure above 9,000 chars, and prompt <= 1,500 chars without attachment", () => {
	// 1. 200 units distributed across 6 main areas divide automatically by main area, each <= 9,000 chars, zero loss vs whole.
	const spreadBase = createSyntheticUnitsBriefInputs(200, 6);
	for (const locale of ["de", "en"]) {
		const files = renderCompactBriefs({ ...spreadBase, locale });
		const unitFiles = files.filter((f) => f.topic === "units" && !f.isIndex);
		assert.ok(
			unitFiles.length >= 2,
			`${locale}: 200 units across 6 areas must divide into >= 2 files, got ${unitFiles.length}`,
		);
		for (const f of files) {
			assertCleanBriefFile(f, locale, `200-unit ${locale} ${f.path}`);
		}
		// Compare split unit files against unsplit whole: zero figures or slugs lost!
		const unsplit = renderCompactBriefs({ ...spreadBase, locale, maxChars: 500_000 }).find((f) => f.topic === "units");
		const combinedSplit = unitFiles.map((f) => f.text).join("\n");
		for (const fig of extractFigureTokens(unsplit.text)) {
			assert.ok(combinedSplit.includes(fig), `${locale}: figure "${fig}" lost during main-area split`);
		}
		for (let i = 1; i <= 200; i += 1) {
			const slugSuffix = String(10000 + i);
			assert.ok(combinedSplit.includes(slugSuffix), `${locale}: unit ${slugSuffix} lost during main-area split`);
		}
		// Overview lists every direct data brief file at the end (numbered chunks, not base index stubs).
		const dataFiles = files.filter((f) => !f.isIndex);
		const overview = dataFiles[0];
		assert.equal(overview.path, compactBriefRoutes[locale]);
		for (const other of dataFiles.slice(1)) {
			assert.ok(overview.text.includes(`${siteOrigin}${other.path}`), `${locale}: overview must link ${other.path}`);
		}
		// Main prompt fits within 1,500 chars even with split unit files, names every direct data URL, never asks for attachment.
		const prompt = buildAskAiPrompt(locale, "Gemeinde Malente", siteUrl, files);
		assertNoAttachmentPrompt(prompt, locale, `main prompt ${locale}`);
		for (const f of dataFiles) {
			assert.ok(prompt.includes(`${siteOrigin}${f.path}`), `${locale}: main prompt must include ${f.path}`);
		}
		assert.match(prompt, locale === "de" ? /ein oder zwei Dateien/ : /one or two files/);
	}

	// 2. Loud failure when a single main area alone exceeds 9,000 characters, naming file and exact size.
	const singleAreaOverflow = createSyntheticUnitsBriefInputs(200, 1);
	assert.throws(
		() => renderCompactBriefs({ ...singleAreaOverflow, locale: "de" }),
		/\/haushalt-einheiten\.txt exceeds 9000 characters: \d+ characters/,
		"oversized single-area file must throw naming file path and exact character size",
	);

	// 3. Loud failure when any non-splittable file exceeds maxChars.
	assert.throws(
		() => renderCompactBriefs({ ...spreadBase, locale: "de", maxChars: 1_200 }),
		/\/haushalt-[a-z0-9-]+\.txt exceeds 1200 characters: \d+ characters/,
		"exceeding maxChars on any file must throw naming file path and exact character size",
	);

	// 4. F5 (Req 5): Even when `tasks` itself splits across multiple main-area files, every example question
	// prompt names strictly 1 or 2 files (never 3+) and picks the matching main-area chunk when available.
	const splitTasksBase = createSyntheticUnitsBriefInputs(18, 6, 20);
	for (const locale of ["de", "en"]) {
		const files = renderCompactBriefs({ ...splitTasksBase, locale });
		const taskFiles = files.filter((f) => f.topic === "tasks" && !f.isIndex);
		assert.ok(
			taskFiles.length >= 2,
			`${locale}: expected tasks to split into >= 2 files for F5 test, got ${taskFiles.length}`,
		);
		const copyCat = locale === "de" ? de : en;
		const allQuestions = copyCat.askAi.questionGroups.flatMap((g) => g.questions);
		for (let i = 0; i < allQuestions.length; i += 1) {
			const q = allQuestions[i];
			const prompt = buildExampleQuestionPrompt(
				locale,
				"Gemeinde Malente",
				siteUrl,
				files,
				q.files,
				q.text,
				q.areaCodes,
				q.contentTags,
			);
			assertNoAttachmentPrompt(prompt.slice(0, prompt.lastIndexOf("\n")), locale, `split-tasks Q${i + 1} ${locale}`);
			const urls = [...prompt.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
			// Under Review 2 M3, when a question's preferred areaCodes span two split task chunks
			// (e.g. Sport area 4 and Kultur area 2), both matching chunks are named rather than dropping one.
			const maxExpected = q.files.reduce(
				(sum, topicId) =>
					sum +
					(topicId === "tasks" && q.areaCodes && q.areaCodes.length > 1
						? Math.min(taskFiles.length, q.areaCodes.length)
						: 1),
				0,
			);
			assert.ok(
				urls.length >= 1 && urls.length <= maxExpected,
				`${locale} split-tasks Q${i + 1}: expected 1–${maxExpected} files, got ${urls.length}: ${urls.join(", ")}`,
			);
		}
	}
});

/**
 * Build a realistic real-size synthetic release matching Malente's full scale:
 * 7 plans (2020–2026), 7 annual accounts (2019–2025, 2025 accounts-only),
 * 3 planning years (2027–2029), 6 areas, 36 product groups, 125 leaf units,
 * 22 investments, 9 curated topics, 2 supplements with 35 changed units each,
 * 2026 supplement-dropped single accounts with original-plan `replaced` values,
 * population, finance stats (2006–2024), and 4 held-back tables with two long
 * distinct explanations (matching Malente's real live held-back length).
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
							unit: { slug: "produktbudget-100004", level: "Produktbudget", key: "100004", name: "Brandschutz" },
							statement: "financial",
							reason:
								"Unter dieser Budgetgruppe stehen im Plan die Summen des ganzen Haushalts (PDF-Seiten 179 und 210–211), deshalb zeigen wir die Tabellen nicht.",
						},
						{
							unit: { slug: "produktbudget-100004", level: "Produktbudget", key: "100004", name: "Brandschutz" },
							statement: "result",
							reason:
								"Unter dieser Budgetgruppe stehen im Plan die Summen des ganzen Haushalts (PDF-Seiten 179 und 210–211), deshalb zeigen wir die Tabellen nicht.",
						},
						{
							unit: { slug: "produktbudget-100009", level: "Produktbudget", key: "100009", name: "Katastrophenschutz" },
							statement: "financial",
							reason:
								"Unter dieser Budgetgruppe stehen im Plan die Summen des ganzen Haushalts (PDF-Seiten 180 und 212–213), deshalb zeigen wir die Tabellen nicht.",
						},
						{
							unit: { slug: "produktbudget-100009", level: "Produktbudget", key: "100009", name: "Katastrophenschutz" },
							statement: "result",
							reason:
								"Unter dieser Budgetgruppe stehen im Plan die Summen des ganzen Haushalts (PDF-Seiten 180 und 212–213), deshalb zeigen wir die Tabellen nicht.",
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
				const gIdx = groupList.length;
				nodes.push({
					id: gId,
					parent: areaId,
					kind: "group",
					label: `Produktgruppe ${gCode} Fachbereich`,
					code: gCode,
					unit: null,
					figures: cols.map((c, idx) => {
						const gInc = 180_000 + gIdx * 7_100 + idx * 10_000;
						const gExp = 600_000 + gIdx * 23_300 + idx * 15_000;
						return {
							fiscal_year: c.fiscal_year,
							role: c.role,
							income: gInc,
							expenses: gExp,
							result: gInc - gExp,
						};
					}),
				});
			}
		}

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
			const invOut = i <= 22 ? (23 - i) * 47_300 + (i <= 15 ? Math.abs(unitDelta) : 0) : 0;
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

		return enrichLensTree({ release, area, plan_year: py, lens: "task", nodes });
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
		return enrichUnitDetail({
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
		});
	};

	const documents = [];
	const plansSummary = [];
	const plansByYear = new Map();
	const origPlansByYear = new Map();
	const origTaskTreesByPlanYear = new Map();
	const snapshots = new Map();
	const detailsByPlanYear = new Map();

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
		plansSummary.push({ plan_year: py, document: doc, supplements: suppRef, units: 125, totals: rootFigs });
		snapshots.set(py, {
			planYear: py,
			columns: rootFigs.map((f, idx) => ({ column: idx + 1, kind: f.role, role: f.role, fiscal_year: f.fiscal_year })),
			heldBack: doc.held_back,
			document: doc,
			taskIndex,
		});
		if (py >= 2023) {
			detailsByPlanYear.set(py, new Map([["produktbudget-100001", makeGfUnitDetail(py)]]));
		}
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
		plansByYear.set(py, planObj);
		if (isSupp) {
			const origTaskTree = makeTaskTreeForPlan(py, 40_000);
			const origPlanObj = {
				...planObj,
				supplements: undefined,
				totals: origTaskTree.nodes[0].figures,
				financial: origTaskTree.nodes[0].financial,
			};
			origPlansByYear.set(py, origPlanObj);
			origTaskTreesByPlanYear.set(py, origTaskTree);
		}
	}

	const accountsByYear = new Map();
	for (const ay of accountYears) {
		const doc = makeDoc(ay, "annual_accounts");
		documents.push(doc);
		const inc = 24_500_000 + (ay - 2019) * 1_100_000;
		const exp = inc - 450_000;
		accountsByYear.set(
			ay,
			enrichAccountsPayload({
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
			}),
		);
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

	const population = buildSyntheticPopulation({
		release: { label: "2026-12-17.1", released_at: "2026-12-17T10:00:00Z", licence: "DL-DE-BY-2.0" },
		area,
		source: {
			publisher: "Statistisches Amt",
			title: "Bevölkerung der Gemeinden",
			licence: "DL-DE-BY-2.0",
			address: "https://example.invalid/pop",
		},
		figures: Array.from({ length: 15 }, (_, idx) => ({
			reference_date: `${2011 + idx}-12-31`,
			residents: 10_650 + idx * 20,
			basis: 2011 + idx >= 2022 ? "Zensus 2022" : "Zensus 2011",
		})),
	});

	const financeStats = buildSyntheticFinanceStats({
		release: { label: "2026-12-18.1", released_at: "2026-12-18T10:00:00Z", licence: "CC-BY-4.0" },
		area,
		sources: [
			{
				key: "stat-amt",
				publisher: "Statistisches Amt",
				title: "Schulden Kernhaushalte",
				licence: "DL-DE-BY-2.0",
				address: "https://example.invalid/debt",
			},
			{
				key: "wegweiser",
				publisher: "Bertelsmann Stiftung",
				title: "Wegweiser Kommune",
				licence: "CC-BY-4.0",
				address: "https://example.invalid/wk",
			},
		],
		indicators: [
			{
				code: "wegweiser_debt_core_per_resident",
				label_de: "Schulden Kernhaushalt je Einwohner",
				label_en: "Core budget debt per resident",
				unit: "EUR_per_resident",
				source_key: "wegweiser",
				values: Array.from({ length: 19 }, (_, idx) => ({ fiscal_year: 2006 + idx, value: 300 + idx * 80 })),
			},
			{
				code: "debt_core_total",
				label_de: "Schulden Kernhaushalt gesamt",
				label_en: "Total core budget debt",
				unit: "EUR",
				source_key: "stat-amt",
				values: [
					{ fiscal_year: 2022, value: 18_557_000 },
					{ fiscal_year: 2023, value: 16_022_000 },
					{ fiscal_year: 2024, value: 19_659_197 },
				],
			},
			{
				code: "hebesatz_grundsteuer_b",
				label_de: "Hebesatz Grundsteuer B",
				label_en: "Property tax B assessment rate",
				unit: "percent",
				source_key: "stat-amt",
				values: [
					{ fiscal_year: 2009, value: 360 },
					{ fiscal_year: 2024, value: 425 },
				],
			},
			{
				code: "hebesatz_gewerbesteuer",
				label_de: "Hebesatz Gewerbesteuer",
				label_en: "Trade tax assessment rate",
				unit: "percent",
				source_key: "stat-amt",
				values: [
					{ fiscal_year: 2009, value: 360 },
					{ fiscal_year: 2024, value: 380 },
				],
			},
		],
	});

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

	const buildSynthIncomeView = (fyEntry, mode) => {
		const useAcc = mode === "default" && fyEntry.accounts !== null && accountsByYear.has(fyEntry.fiscal_year);
		const src = mode === "planned" ? fyEntry.planned : fyEntry.best;
		const makeCheck = (sum, printed) => {
			if (sum === null || printed === null) {
				return {
					status: "unverified",
					accounts_sum_eur: sum,
					printed_row_eur: printed,
					gap_eur: null,
					unreported_count: 0,
				};
			}
			const gap = printed - sum;
			return {
				status: gap === 0 ? "exact" : "mismatch",
				accounts_sum_eur: sum,
				printed_row_eur: printed,
				gap_eur: gap,
				unreported_count: 0,
			};
		};
		const toCourse = (list, amtField) =>
			list.map((a) => ({
				key: a.item ? `item:${a.item}` : `lbl:${a.label.toLowerCase()}`,
				item: a.item,
				label: a.label,
				display_label: a.display_label,
				label_truncated: a.label_truncated,
				amount_eur: a[amtField],
			}));
		const toNetted = (list) =>
			list.map((a) => ({
				item: a.item,
				label: a.label,
				display_label: a.display_label,
				label_truncated: a.label_truncated,
				cash_effect: a.cash_effect,
				cash_effect_code: a.cash_effect_code,
				chart_source: a.chart_source,
				amount_eur: a.amount_eur,
				merged_items: [a.item],
			}));

		if (useAcc) {
			const acc = accountsByYear.get(fyEntry.fiscal_year);
			const kinds = (acc.result ?? [])
				.filter((k) => k.block === "ordinary_income")
				.map((k) => ({
					row: k.row,
					label: k.label,
					sign: 1,
					block: "ordinary_income",
					total: false,
					plain_de: k.plain_de,
					plain_en: k.plain_en,
					slug_de: k.slug_de,
					slug_en: k.slug_en,
					amount_eur: k.amounts[0] ?? null,
					has_drilldown: false,
					breakdown_source: "none",
					accounts: [],
					other_units: [],
					other_units_sum_eur: 0,
					unallocated_amount_eur: null,
					dropped_original_accounts: [],
					all_dropped_original_accounts: [],
					dropped_supplement_number: null,
					check: makeCheck(null, k.amounts[0] ?? null),
					sources: [],
					tax_overview_source: null,
					netted_accounts: [],
					course_accounts: [],
					dropped_course_accounts: [],
					cash_effect_dominance: null,
					dropped_original_total_eur: null,
				}));
			const reportedVals = kinds.map((k) => k.amount_eur).filter((v) => v !== null);
			return {
				source_basis: "accounts",
				source_plan_year: fyEntry.best.role === "actual" ? fyEntry.best.plan_year : null,
				column_role: "actual",
				is_accounts_only: fyEntry.best.role !== "actual",
				printed_total_eur: acc.totals.income ?? null,
				total_reported_eur: reportedVals.length ? reportedVals.reduce((s, v) => s + v, 0) : null,
				kinds,
				drilldown_slugs_en: [],
				general_finance_unit_slugs: [],
				levies: null,
			};
		}
		if (!src) return null;
		const snap = snapshots.get(src.plan_year);
		if (!snap) return null;
		const root = snap.taskIndex.root;
		const colIdx = root.figures.findIndex((f) => f.fiscal_year === fyEntry.fiscal_year && f.role === src.role);
		const gfDetail = detailsByPlanYear.get(src.plan_year)?.get("produktbudget-100001") ?? null;
		const gfTbl = gfDetail?.tables?.[0] ?? null;
		const gfColIdx = gfTbl
			? gfTbl.columns.findIndex((c) => c.fiscal_year === fyEntry.fiscal_year && c.role === src.role)
			: -1;
		const unitSlug = gfDetail?.unit.slug ?? "produktbudget-100001";
		const unitCode = gfDetail?.unit.code ?? null;
		const unitName = gfDetail?.unit.name ?? "Allgemeine Finanzwirtschaft";

		const collectRowAccounts = (rowNum) => {
			const accounts = [];
			const dropped = [];
			let suppNum = null;
			const pages = new Set();
			if (gfTbl && gfColIdx !== -1 && gfDetail) {
				for (const line of gfTbl.lines) {
					if (line.row !== rowNum || !line.item) continue;
					const amt = line.amounts[gfColIdx];
					const rep = line.replaced?.[gfColIdx];
					const eff = line.cash_effect === "non_cash" || line.cash_effect === "internal" ? line.cash_effect : null;
					const page = typeof line.page === "number" ? line.page : 0;
					if (typeof amt === "number") {
						if (page > 0) pages.add(page);
						accounts.push({
							unit_slug: unitSlug,
							unit_code: unitCode,
							unit_name: unitName,
							row: rowNum,
							item: line.item,
							label: line.label,
							display_label: line.display_label ?? null,
							label_truncated: Boolean(line.label_truncated),
							cash_effect: eff,
							cash_effect_code: line.cash_effect_code ?? null,
							chart_source: line.chart_source ?? null,
							amount_eur: amt,
							page,
							is_row_fallback: false,
						});
					} else if (rep && typeof rep.amount_eur === "number") {
						const repSupp = rep.supplement ?? 1;
						suppNum = suppNum === null ? repSupp : Math.max(suppNum, repSupp);
						dropped.push({
							unit_slug: unitSlug,
							unit_code: unitCode,
							unit_name: unitName,
							row: rowNum,
							item: line.item,
							label: line.label,
							display_label: line.display_label ?? null,
							label_truncated: Boolean(line.label_truncated),
							cash_effect: eff,
							cash_effect_code: line.cash_effect_code ?? null,
							chart_source: line.chart_source ?? null,
							original_amount_eur: rep.amount_eur,
							page: rep.page ?? line.page ?? null,
						});
					}
				}
			}
			return { accounts, dropped, suppNum, pages: [...pages].sort((a, b) => a - b) };
		};

		const kinds = (root.kinds ?? [])
			.filter((k) => k.block === "ordinary_income")
			.map((k) => {
				const amount = colIdx !== -1 ? (k.amounts[colIdx] ?? null) : null;
				const { accounts, dropped, suppNum, pages } = collectRowAccounts(k.row);
				const sum = accounts.length ? accounts.reduce((s, a) => s + a.amount_eur, 0) : null;
				const droppedTotal = dropped.length ? dropped.reduce((s, a) => s + a.original_amount_eur, 0) : null;
				const breakdownSource = accounts.length ? "unit_accounts" : dropped.length ? "row_fallback" : "none";
				return {
					row: k.row,
					label: k.label,
					sign: 1,
					block: "ordinary_income",
					total: false,
					plain_de: k.plain_de,
					plain_en: k.plain_en,
					slug_de: k.slug_de,
					slug_en: k.slug_en,
					amount_eur: amount,
					has_drilldown: accounts.length > 0 && amount !== null && amount > 0,
					breakdown_source: breakdownSource,
					accounts,
					other_units: [],
					other_units_sum_eur: 0,
					unallocated_amount_eur: null,
					dropped_original_accounts: dropped,
					all_dropped_original_accounts: dropped,
					dropped_supplement_number: suppNum,
					check: makeCheck(sum, amount),
					sources: accounts.length ? [{ slug: unitSlug, code: unitCode, name: unitName, pages }] : [],
					tax_overview_source: null,
					netted_accounts: toNetted(accounts),
					course_accounts: toCourse(accounts, "amount_eur"),
					dropped_course_accounts: toCourse(dropped, "original_amount_eur"),
					cash_effect_dominance: null,
					dropped_original_total_eur: droppedTotal,
				};
			});

		const yearTaxes = kinds.find((k) => k.slug_en === "taxes")?.amount_eur ?? null;
		let levies = null;
		if (gfTbl && gfColIdx !== -1 && gfDetail) {
			const lev = collectRowAccounts(15);
			const row15Line = gfTbl.lines.find((l) => l.row === 15 && !l.item);
			const printed15 = row15Line ? (row15Line.amounts[gfColIdx] ?? null) : null;
			const levSum = lev.accounts.length ? lev.accounts.reduce((s, a) => s + a.amount_eur, 0) : null;
			const levyAccounts = lev.accounts.map((a) => ({
				unit_slug: a.unit_slug,
				unit_code: a.unit_code,
				unit_name: a.unit_name,
				row: a.row,
				item: a.item,
				label: a.label,
				display_label: a.display_label,
				label_truncated: a.label_truncated,
				cash_effect: a.cash_effect,
				cash_effect_code: a.cash_effect_code,
				chart_source: a.chart_source,
				amount_eur: a.amount_eur,
				share_of_taxes: yearTaxes && yearTaxes > 0 ? a.amount_eur / yearTaxes : null,
				is_district_levy: a.item.startsWith("5372"),
				page: a.page,
				is_other_units_summary: false,
			}));
			const kreis = levyAccounts.find((a) => a.is_district_levy) ?? null;
			levies = {
				year_taxes_eur: yearTaxes,
				transfers: {
					row: 15,
					row_label: row15Line?.label ?? "Transferaufwendungen",
					block: "ordinary_expenses",
					slug_en: "grants-and-levies",
					accounts: levyAccounts,
					total_eur: levSum ?? printed15,
					check: makeCheck(levSum, printed15),
					sources: levyAccounts.length ? [{ slug: unitSlug, code: unitCode, name: unitName, pages: lev.pages }] : [],
					from_row_line_only: false,
					whole_budget_included: null,
					tax_overview_source: null,
					dropped_original_accounts: lev.dropped,
				},
				district_levy: kreis,
				interest: {
					row: null,
					row_label: null,
					block: "financial",
					slug_en: "interest-paid",
					accounts: [],
					total_eur: null,
					check: makeCheck(null, null),
					sources: [],
					from_row_line_only: false,
					whole_budget_included: null,
					tax_overview_source: null,
					dropped_original_accounts: [],
				},
				provisional_source_plan_year: null,
			};
		}

		const reportedVals = kinds.map((k) => k.amount_eur).filter((v) => v !== null);
		return {
			source_basis: "plan",
			source_plan_year: src.plan_year,
			column_role: src.role,
			is_accounts_only: false,
			printed_total_eur: src.totals?.income ?? null,
			total_reported_eur: reportedVals.length ? reportedVals.reduce((s, v) => s + v, 0) : null,
			kinds,
			drilldown_slugs_en: kinds.filter((k) => k.has_drilldown).map((k) => k.slug_en),
			general_finance_unit_slugs: gfDetail ? [unitSlug] : [],
			levies,
		};
	};

	const incomeByYear = new Map();
	for (const fyEntry of years) {
		const defView = buildSynthIncomeView(fyEntry, "default");
		if (!defView) continue;
		const planView = fyEntry.planned ? buildSynthIncomeView(fyEntry, "planned") : null;
		const planActualView =
			defView.source_basis === "accounts" && fyEntry.best.role === "actual"
				? buildSynthIncomeView(fyEntry, "plan_actual")
				: null;
		incomeByYear.set(fyEntry.fiscal_year, {
			release,
			area,
			fiscal_year: fyEntry.fiscal_year,
			default: defView,
			planned: planView,
			plan_actual: planActualView,
		});
	}

	const budget = { release, area, plans: plansSummary, years };
	const taskTreesByPlanYear = {};
	for (const [py, snap] of snapshots.entries()) {
		if (snap.taskIndex) taskTreesByPlanYear[py] = snap.taskIndex;
	}
	const builtTopics = buildSyntheticTopicsList({
		topicConfigs: topics,
		budget,
		taskTreesByPlanYear,
		accountsByYear,
		detailsByPlanYear,
	}).topics;
	const accountsDocsByYear = new Map([...accountsByYear.entries()].map(([yr, acc]) => [yr, acc.document]));
	const builtSeries = buildSyntheticSeries({ budget, snapshots, accountsDocsByYear });
	const planTargetFy = years.find((y) => y.fiscal_year === 2026) ?? years[years.length - 1];
	const planTargetInvestments = buildSyntheticInvestments({
		fiscalYear: planTargetFy.fiscal_year,
		fyEntry: planTargetFy,
		release,
		area,
		taskTreesByPlanYear,
	});

	const builtSupplements = buildSyntheticSupplements({
		release,
		area,
		budget,
		plansByYear,
		taskTreesByPlanYear,
		origPlansByYear,
		origTaskTreesByPlanYear,
		incomeByYear,
		detailsByPlanYear,
		seriesPayload: builtSeries,
		accountsDocsByYear,
	});

	return {
		site: siteUrl,
		budget,
		documents,
		snapshots,
		accountsByYear,
		incomeByYear,
		detailsByPlanYear,
		supplements: builtSupplements,
		population,
		financeStats,
		topics: builtTopics,
		series: builtSeries,
		planTargetInvestments,
	};
}

test("Real-size synthetic release (Reqs 1–5): every file <= 9,000 chars, zero figures/addresses lost vs unsplit whole, accurate taxes/topics/supplements, and every example question finds its answer in its 1–2 files", (t) => {
	const realSizeBase = createRealSizeBriefInputs();
	for (const locale of ["de", "en"]) {
		const files = renderCompactBriefs({ ...realSizeBase, locale });
		const byTopic = new Map();
		for (const f of files) {
			assertCleanBriefFile(f, locale, `real-size ${locale} ${f.path}`);
			t.diagnostic(`real-size ${locale} ${f.path}: ${f.chars} chars (head ${f.headChars} chars)`);
			const list = byTopic.get(f.topic) ?? [];
			list.push(f);
			byTopic.set(f.topic, list);
		}
		for (const topic of EXPECTED_TOPICS) {
			assert.ok((byTopic.get(topic)?.length ?? 0) >= 1, `${locale}: missing topic file(s) for ${topic}`);
		}
		// Overview stays at /haushalt-kompakt.txt or /en/budget-brief.txt and lists all direct data files at the end.
		const dataFiles = files.filter((f) => !f.isIndex);
		const overview = dataFiles[0];
		assert.equal(overview.path, compactBriefRoutes[locale]);
		for (const other of dataFiles.slice(1)) {
			assert.ok(overview.text.includes(`${siteOrigin}${other.path}`), `${locale}: overview must list ${other.path}`);
		}

		// Requirement 2: compare EVERY figure and address of the parts against the unsplit whole (maxChars=500_000).
		const wholeFiles = renderCompactBriefs({ ...realSizeBase, locale, maxChars: 500_000 });
		const wholeText = wholeFiles.map((f) => f.text).join("\n");
		const partsText = files.map((f) => f.text).join("\n");
		const wholeFigures = extractFigureTokens(wholeText);
		const partsFigures = extractFigureTokens(partsText);
		assert.ok(wholeFigures.size > 150, `${locale}: expected > 150 distinct figures, got ${wholeFigures.size}`);
		for (const fig of wholeFigures) {
			assert.ok(partsFigures.has(fig), `${locale}: figure "${fig}" present in unsplit whole was lost in split parts`);
		}
		const wholeAddrs = extractAddressTokens(wholeText);
		const partsAddrs = extractAddressTokens(partsText);
		for (const addr of wholeAddrs) {
			// Skip unsplit brief filename when a list split into numbered area files (e.g. haushalt-einheiten.txt -> -1/-2);
			// the stable base index file still exists at that path (`isIndex: true`) and links the numbered chunks.
			if (/\/(?:en\/)?(?:haushalt|budget)-[a-z]+\.txt$/.test(addr) && !dataFiles.some((f) => addr.endsWith(f.path))) {
				continue;
			}
			assert.ok(partsAddrs.has(addr), `${locale}: address "${addr}" present in unsplit whole was lost in split parts`);
		}

		// All 125 leaf units appear across the units file(s).
		const unitsText = byTopic
			.get("units")
			.map((f) => f.text)
			.join("\n");
		for (let i = 1; i <= 125; i += 1) {
			assert.ok(unitsText.includes(String(100000 + i)), `${locale}: leaf unit ${100000 + i} missing from units files`);
		}

		// F1 (Req 1 & 2): Every glossary term and its one-sentence definition from today's file must appear in the briefs.
		const copyCat = locale === "de" ? de : en;
		const cb = copyCat.compactBrief;
		for (const entry of copyCat.pages.glossary.terms) {
			assert.ok(
				partsText.includes(entry.term) && partsText.includes(entry.short),
				`${locale}: glossary definition for "${entry.term}" missing from brief files`,
			);
		}

		// F4 (Req 3): Most asked figures come immediately after the head in every topic file.
		const expectedFirstHeadingByTopic = {
			overview: `## ${cb.sec4Heading}`,
			debt: `## ${cb.sec6Heading}`,
			taxes: `## ${cb.sec5RatesHeading}`,
			tasks: `## ${cb.sec7Heading}`,
			topics: `## ${cb.sec8Heading}`,
			units: `## ${cb.sec9Heading.split("(")[0].trim()}`,
			investments: `## ${cb.sec10Heading.split("(")[0].trim()}`,
			supplements: `## ${cb.sec11Heading}`,
			terms: `## ${cb.sec3Heading}`,
		};
		for (const f of files) {
			const afterHead = f.text.slice(f.headChars);
			const firstH2 = afterHead.split("\n").find((line) => line.startsWith("## ")) ?? "";
			const expectedPrefix = f.isIndex ? `## ${cb.splitIndexHeading}` : expectedFirstHeadingByTopic[f.topic];
			assert.ok(
				firstH2.startsWith(expectedPrefix),
				`${locale} ${f.path}: first section "${firstH2}" must start with "${expectedPrefix}"`,
			);
		}
		const taxesText = byTopic.get("taxes")[0].text;
		const ratesIdx = taxesText.indexOf(`## ${cb.sec5RatesHeading}`);
		const detailsIdx = taxesText.indexOf(`## ${cb.sec5DetailsHeading}`);
		const kindsIdx = taxesText.indexOf(`## ${cb.sec5KindsHeading}`);
		assert.ok(
			ratesIdx > 0 && detailsIdx > ratesIdx && kindsIdx > detailsIdx,
			`${locale}: taxes brief must order Hebesätze (${ratesIdx}) -> individual taxes (${detailsIdx}) -> income kinds (${kindsIdx})`,
		);

		// Taxes file carries 2025 plan + 2026 original-plan taxes and valid path scopes.
		assert.ok(taxesText.includes(locale === "de" ? "2025 (Plan)" : "2025 (plan)"));
		assert.ok(taxesText.includes(locale === "de" ? "2026 (Ursprungsplan)" : "2026 (orig. plan)"));
		assert.ok(taxesText.includes(locale === "de" ? "2.396.900 €" : "€2,396,900"));
		assert.ok(taxesText.includes(locale === "de" ? "2.374.500 €" : "€2,374,500"));
		assert.ok(taxesText.includes(locale === "de" ? "2.000.000 €" : "€2,000,000"));
		assert.ok(
			taxesText.includes(
				locale === "de" ? "/<Jahr>/einnahmen/steuern/ (2021–2024)" : "/en/<year>/income/taxes/ (2021–2024)",
			),
		);
		assert.ok(taxesText.includes(locale === "de" ? "/2025/plan/einnahmen/steuern/" : "/en/2025/plan/income/taxes/"));
		// F3 restored regression guards (c) & (d): accounts-only explanation and 2026 original-plan supplement note.
		assert.ok(
			taxesText.includes(locale === "de" ? "nur nach Arten" : "by kind only"),
			`${locale}: taxes brief must explain that 2025 annual accounts report income by kind only`,
		);
		assert.ok(
			taxesText.includes(locale === "de" ? "Seiten: /2026/einnahmen/steuern/" : "pages: /en/2026/income/taxes/") &&
				taxesText.includes(locale === "de" ? "/2026/nachtrag/" : "/en/2026/supplement/"),
			`${locale}: taxes brief must include the 2026 original-plan supplement note and links`,
		);

		// Topics file: supplement-dropped kreisumlage omits whole-unit expenses (5,213,800) and points to taxes file.
		const topicsText = byTopic.get("topics")[0].text;
		const levyHeading = locale === "de" ? "### Kreisumlage und andere Umlagen" : "### District levy and other levies";
		const levyStart = topicsText.indexOf(levyHeading);
		const levyEnd = topicsText.indexOf("\n### ", levyStart + levyHeading.length);
		const levyBlock = topicsText.slice(levyStart, levyEnd === -1 ? undefined : levyEnd);
		assert.equal(levyBlock.includes(locale === "de" ? "5.213.800 €" : "€5,213,800"), false);
		assert.ok(levyBlock.includes(locale === "de" ? "5.132.800 €" : "€5,132,800"));
		assert.ok(
			levyBlock.includes(`${siteOrigin}${briefTopicRoute(locale, "taxes")}`),
			`${locale}: topics cross-reference must carry the full taxes brief URL when site is set (hh-ask-short F5)`,
		);

		// F3 restored regression guards (a) & (b): every topic course line names its measure (never "(Ergebnis)" in DE)
		// and multi-year topic paths use year placeholders instead of pinning /2026/.
		const topicSections = topicsText.split("\n### ").slice(1);
		assert.equal(topicSections.length, realSizeBase.topics.length, `${locale}: expected all curated topics rendered`);
		const courseLineRe =
			locale === "de"
				? /^- Verlauf \((Ausgaben|Einnahmen|Zinsausgaben)\): /
				: /^- Over the years \((expenses|income|interest expenses)\): /;
		for (const sec of topicSections) {
			const courseLine = sec.split("\n").find((l) => l.startsWith(locale === "de" ? "- Verlauf" : "- Over the years"));
			assert.ok(
				courseLine && courseLineRe.test(courseLine),
				`${locale}: topic course line must name measure: ${courseLine}`,
			);
			if (locale === "de") {
				assert.equal(
					courseLine.includes("(Ergebnis)"),
					false,
					`de: course line must never say "(Ergebnis)": ${courseLine}`,
				);
			}
		}
		assert.ok(
			topicsText.includes(locale === "de" ? "/<Jahr>/themen/strassen/" : "/en/<year>/topics/strassen/"),
			`${locale}: multi-year topic path must stay year-parameterised`,
		);
		assert.equal(
			topicsText.includes(locale === "de" ? "/2026/themen/strassen/" : "/en/2026/topics/strassen/"),
			false,
			`${locale}: multi-year topic path must not pin /2026/`,
		);

		// F3 restored regression guard (e): base siteOrigin stays in head/index links and never repeats inside table rows.
		for (const f of files) {
			for (const line of f.text.split("\n")) {
				if (line.startsWith("|")) {
					assert.equal(
						line.includes(siteOrigin),
						false,
						`${locale} ${f.path}: table row must not repeat siteOrigin: ${line}`,
					);
				}
			}
		}

		// Supplements file carries both 2026 and 2025 supplements and remaining changed-unit count.
		const suppText = byTopic.get("supplements")[0].text;
		const expectedMoreRe =
			locale === "de"
				? new RegExp(`Weitere ${35 - MAX_SUPPLEMENT_CHANGED_UNITS} geänderte Einheiten`)
				: new RegExp(`${35 - MAX_SUPPLEMENT_CHANGED_UNITS} more changed units`);
		assert.match(suppText, expectedMoreRe);
		assert.ok(suppText.includes(locale === "de" ? "/2026/nachtrag/" : "/en/2026/supplement/"));
		assert.ok(suppText.includes(locale === "de" ? "/2025/nachtrag/" : "/en/2025/supplement/"));

		// Requirement 4: Main prompt <= 1,500 chars even when units split by main area.
		const mainPrompt = buildAskAiPrompt(locale, "Musterstadt", siteUrl, files);
		assertNoAttachmentPrompt(mainPrompt, locale, `real-size main prompt ${locale}`);
		t.diagnostic(`real-size ${locale} main prompt: ${mainPrompt.length} chars (max ${MAX_ASK_AI_PROMPT_CHARS})`);

		// Requirement 5 (F2): Every one of the 10 example questions names ONLY 1–2 files AND its answering figures
		// computed directly from `realSizeBase` appear inside those 1–2 files.
		const fileByUrl = new Map(files.map((f) => [`${siteOrigin}${f.path}`, f]));
		const allQuestions = copyCat.askAi.questionGroups.flatMap((g) => g.questions);
		assert.equal(allQuestions.length, 10, `${locale}: expected 10 example questions`);

		const fmtAmt = (val) => formatEuroExact(val, locale).replaceAll("\u00a0", " ");
		const fmtPct = (val) => formatPercentValue(val, locale).replaceAll("\u00a0", " ");
		const sumCodeGroups = (planYear, fy, role, patterns) => {
			const snap = realSizeBase.snapshots.get(planYear);
			let expenses = 0;
			let income = 0;
			for (const node of snap.taskIndex.byId.values()) {
				if (node.kind !== "group") continue;
				const code = node.code ?? "";
				if (!patterns.some((pat) => codeMatchesPattern(code, pat))) continue;
				const fig = node.figures.find((f) => f.fiscal_year === fy && f.role === role);
				if (!fig) continue;
				expenses += fig.expenses ?? 0;
				income += fig.income ?? 0;
			}
			return { expenses, income, net: expenses - income };
		};
		const getGfLineAmount = (planYear, itemCode, replaced = false) => {
			const gfDetail = realSizeBase.detailsByPlanYear.get(planYear).get("produktbudget-100001");
			const line = gfDetail.tables[0].lines.find((l) => l.item === itemCode);
			return replaced ? line.replaced[2].amount_eur : line.amounts[2];
		};
		const latestIndicatorValue = (code) => {
			const ind = realSizeBase.financeStats.indicators.find((i) => i.code === code);
			return ind.values.at(-1).value;
		};

		const childcare2026 = sumCodeGroups(2026, 2026, "plan", ["3.6.5"]);
		const childcare2024 = sumCodeGroups(2026, 2024, "actual", ["3.6.5"]);
		const schools2026 = sumCodeGroups(2026, 2026, "plan", ["2.1", "2.2", "2.4"]);
		const fire2026 = sumCodeGroups(2026, 2026, "plan", ["1.2.6"]);
		const swim2026 = sumCodeGroups(2026, 2026, "plan", ["4.2.4"]);
		const roads2026 = sumCodeGroups(2026, 2026, "plan", ["5.4.1", "5.4.6"]);
		const roads2024 = sumCodeGroups(2026, 2024, "actual", ["5.4.1", "5.4.6"]);
		const area4Node2026 = [...realSizeBase.snapshots.get(2026).taskIndex.byId.values()].find(
			(n) => n.kind === "area" && n.code === "4",
		);
		const area4Exp2026 = area4Node2026.figures.find((f) => f.fiscal_year === 2026 && f.role === "plan").expenses;
		const root2026Fin = realSizeBase.snapshots
			.get(2026)
			.taskIndex.root.financial.find((f) => f.fiscal_year === 2026 && f.role === "plan");
		const invUnitAmounts2026 = [...realSizeBase.snapshots.get(2026).taskIndex.byId.values()]
			.filter((n) => n.kind === "unit" && Array.isArray(n.financial))
			.map((n) => n.financial.find((f) => f.fiscal_year === 2026 && f.role === "plan")?.investing_out ?? 0)
			.filter((v) => v > 0)
			.sort((a, b) => b - a);
		const maxInvUnit2026 = invUnitAmounts2026[0];
		const midInvUnit2026 = invUnitAmounts2026[15];
		const plan2026Year = realSizeBase.budget.years.find((y) => y.fiscal_year === 2026);
		const plan2026SuppSummary = realSizeBase.supplements.plans.find((p) => p.plan_year === 2026);
		const orig2026Result = plan2026SuppSummary.result_totals.rows.find((r) => r.key === "result").original_eur;

		// Data-derived answering figures for each of the 10 example questions (zero hand-typed numbers or heading-only needles).
		const expectedFiguresPerQuestion = [
			// Q1: Childcare & schools 2026 expenses and net municipal subsidy
			[
				fmtAmt(childcare2026.expenses),
				fmtAmt(childcare2026.net),
				fmtAmt(schools2026.expenses),
				fmtAmt(schools2026.net),
			],
			// Q2: Childcare spending over the years (2024 actual & 2026 plan)
			[fmtAmt(childcare2024.expenses), fmtAmt(childcare2026.expenses)],
			// Q3: Property tax B, trade tax (2026 orig. plan), and both official assessment rates (Hebesätze)
			[
				fmtAmt(getGfLineAmount(2026, "4012000", true)),
				fmtAmt(getGfLineAmount(2026, "4013000", true)),
				fmtPct(latestIndicatorValue("hebesatz_grundsteuer_b")),
				fmtPct(latestIndicatorValue("hebesatz_gewerbesteuer")),
			],
			// Q4: District levy (Kreisumlage) 2025 plan + 2026 orig. plan
			[fmtAmt(getGfLineAmount(2025, "5372000", false)), fmtAmt(getGfLineAmount(2026, "5372000", true))],
			// Q5: Core debt total (2024), planned borrowing (2026), and loan repayment (2026)
			[fmtAmt(latestIndicatorValue("debt_core_total")), fmtAmt(root2026Fin.borrowing), fmtAmt(root2026Fin.repayment)],
			// Q6: Total 2026 planned investment payments out, largest project, and an investment project exclusive to investments brief
			[fmtAmt(root2026Fin.investing_out), fmtAmt(maxInvUnit2026), fmtAmt(midInvUnit2026)],
			// Q7: Fire brigade 2026 expenses and net subsidy
			[fmtAmt(fire2026.expenses), fmtAmt(fire2026.net)],
			// Q8: Health & sport area 2026 expenses + swimming 2026 expenses and net subsidy
			[fmtAmt(area4Exp2026), fmtAmt(swim2026.expenses), fmtAmt(swim2026.net)],
			// Q9: Roads 2024 actual & 2026 planned expenses
			[fmtAmt(roads2024.expenses), fmtAmt(roads2026.expenses)],
			// Q10: 2026 in-force deficit & 2026 original-plan deficit before the supplement
			[fmtAmt(plan2026Year.best.totals.result), fmtAmt(orig2026Result)],
		];

		for (let i = 0; i < allQuestions.length; i += 1) {
			const q = allQuestions[i];
			const fullText = buildExampleQuestionPrompt(
				locale,
				"Musterstadt",
				siteUrl,
				files,
				q.files,
				q.text,
				q.areaCodes,
				q.contentTags,
			);
			assertNoAttachmentPrompt(fullText.slice(0, fullText.lastIndexOf("\n")), locale, `real-size Q${i + 1} ${locale}`);
			const urls = [...fullText.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
			assert.ok(
				urls.length >= 1 && urls.length <= 2,
				`${locale} Q${i + 1}: must name strictly 1–2 files, got ${urls.length}: ${urls.join(", ")}`,
			);
			const selectedUrls = new Set(urls);
			const combinedAnswers = urls
				.map((u) => {
					const found = fileByUrl.get(u);
					assert.ok(found, `${locale} Q${i + 1}: prompt URL ${u} not in built files`);
					return found.text;
				})
				.join("\n");
			const unnamedText = dataFiles
				.filter((f) => !selectedUrls.has(`${siteOrigin}${f.path}`))
				.map((f) => f.text)
				.join("\n");
			for (const figure of expectedFiguresPerQuestion[i]) {
				assert.ok(
					combinedAnswers.includes(figure),
					`${locale} Q${i + 1}: expected data-derived figure "${figure}" inside its 1–2 files (${urls.join(", ")})`,
				);
			}
			// Every unnamed single file cannot answer the question on its own, and at least one distinctive figure
			// is exclusive to the named 1–2 files (never leaked across unnamed files); for 2-file questions where
			// each file owns distinct figures (Q8 tasks+topics, Q10 overview+supplements), every named file contributes.
			const unnamedFiles = dataFiles.filter((f) => !selectedUrls.has(`${siteOrigin}${f.path}`));
			for (const uf of unnamedFiles) {
				assert.equal(
					expectedFiguresPerQuestion[i].every((figure) => uf.text.includes(figure)),
					false,
					`${locale} Q${i + 1}: unnamed file ${uf.path} should not already carry every answering figure`,
				);
			}
			assert.ok(
				expectedFiguresPerQuestion[i].some((figure) => !unnamedText.includes(figure)),
				`${locale} Q${i + 1}: at least one answering figure must be unique to its named 1–2 files (${urls.join(", ")})`,
			);
		}
	}
});

test("Build (Reqs 1–7): split files match pages, head links, llms.txt, sitemap, .htaccess, no download/attach step, and example question figures in fixture builds", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ask-ai-build-"));
	try {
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

		const dePaths = EXPECTED_TOPICS.map((topic) => briefTopicRoute("de", topic));
		const enPaths = EXPECTED_TOPICS.map((topic) => briefTopicRoute("en", topic));
		const deTexts = new Map();
		const enTexts = new Map();
		for (const p of dePaths) {
			const text = await readFile(path.join(distFull, p.slice(1)), "utf8");
			const headEnd = text.indexOf("\n\n## ");
			assertCleanBriefFile({ text, chars: text.length, headChars: headEnd }, "de", `distFull ${p}`);
			deTexts.set(p, text);
		}
		for (const p of enPaths) {
			const text = await readFile(path.join(distFull, p.slice(1)), "utf8");
			const headEnd = text.indexOf("\n\n## ");
			assertCleanBriefFile({ text, chars: text.length, headChars: headEnd }, "en", `distFull ${p}`);
			enTexts.set(p, text);
		}

		// Parity checks against built HTML pages across the split files.
		const homeDe = stripTags(await readFile(path.join(distFull, "index.html"), "utf8"));
		assert.ok(homeDe.includes("20.000.000 €"));
		const deOverview = deTexts.get("/haushalt-kompakt.txt");
		const enOverview = enTexts.get("/en/budget-brief.txt");
		const deDebt = deTexts.get("/haushalt-schulden.txt");
		const enDebt = enTexts.get("/en/budget-debt.txt");
		assert.ok(
			deOverview.includes("20.000.000 €") && deOverview.includes("18.400.000 €") && deDebt.includes("13.150.000 €"),
		);
		assert.ok(
			enOverview.includes("€20,000,000") && enOverview.includes("€18,400,000") && enDebt.includes("€13,150,000"),
		);

		const deTopics = deTexts.get("/haushalt-themen.txt");
		const enTopics = enTexts.get("/en/budget-topics.txt");
		assert.ok(
			deTopics.includes("### Schulen") &&
				deTopics.includes("2024 (vorl. Ergebnis): 9.200.000 €") &&
				deTopics.includes("2026 (Plan): 10.000.000 €"),
		);
		assert.ok(enTopics.includes("### Schools") && enTopics.includes("primary school, education"));

		const deInv = deTexts.get("/haushalt-investitionen.txt");
		const enInv = enTexts.get("/en/budget-investments.txt");
		assert.match(deInv, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*300\.000 €/);
		assert.match(enInv, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*€300,000/);

		const deSupp = deTexts.get("/haushalt-nachtrag.txt");
		const enSupp = enTexts.get("/en/budget-supplements.txt");
		assert.match(deSupp, /Grundschulen\|[^|\n]*Ausgaben: 3\.600\.000 € → 3\.000\.000 € \(−600\.000 €\)/);
		assert.match(deSupp, /Ausgaben\|20\.400\.000 €\|20\.000\.000 €\|−400\.000 €/);
		assert.match(enSupp, /Grundschulen\|[^|\n]*Expenses: €3,600,000 → €3,000,000 \(−\u2060€600,000\)/);

		// Every tasks and units path resolves to an existing HTML page in distFull!
		for (const [locale, tasksText, unitsText] of [
			["de", deTexts.get("/haushalt-aufgaben.txt"), deTexts.get("/haushalt-einheiten.txt")],
			["en", enTexts.get("/en/budget-tasks.txt"), enTexts.get("/en/budget-units.txt")],
		]) {
			const yearPh = locale === "de" ? "<Jahr>" : "<year>";
			const slugPh = locale === "de" ? "<Slug>" : "<slug>";
			const prefixMatch = tasksText.match(
				locale === "de"
					? /Seitenpfad für Einträge ohne führendes „\/“: ([^\s]+)<Slug>\//
					: /Page path for entries without a leading “\/”: ([^\s]+)<slug>\//,
			);
			const prefix = prefixMatch?.[1] ?? "";
			const taskTable = tasksText.split("\n").filter((l) => l.startsWith("|") && !l.startsWith("|-"));
			const taskYears = [
				...new Set(
					taskTable[0]
						.split("|")
						.slice(1, -1)
						.flatMap((h) => h.match(/\b20\d{2}\b/g) ?? []),
				),
			];
			for (const rowLine of taskTable.slice(1)) {
				const rawPath = rowLine.split("|").slice(1, -1).at(-1);
				const pat = rawPath.startsWith("/") ? rawPath : `${prefix}${rawPath}/`;
				const expanded = pat.includes(yearPh)
					? taskYears.map((y) => pat.replaceAll(yearPh, y))
					: pat.split(";").map((s) => s.trim());
				for (const p of expanded) await access(path.join(distFull, p.replace(/^\/+/, ""), "index.html"));
			}
			const unitPat = unitsText.match(
				locale === "de" ? /Seitenadresse jeder Einheit: ([^\s]+)/ : /Page address for each unit: ([^\s]+)/,
			)[1];
			// L6: the unit pattern is a full address, so an assistant only inserts the slug.
			assert.match(unitPat, /^https:\/\/[^/]+\//, `${locale}: unit page pattern must be a full address: ${unitPat}`);
			const unitTable = unitsText.split("\n").filter((l) => l.startsWith("|") && !l.startsWith("|-"));
			for (const rowLine of unitTable.slice(1)) {
				const fullPath = new URL(unitPat.replace(slugPh, rowLine.split("|").slice(1, -1).at(-1))).pathname;
				await access(path.join(distFull, decodeURIComponent(fullPath).replace(/^\/+/, ""), "index.html"));
			}
		}

		// Requirement 7: /llms.txt lists ALL 7 DE and 7 EN files FIRST (before ## Release metadata).
		const llms = await readFile(path.join(distFull, "llms.txt"), "utf8");
		const idxRelease = llms.indexOf("## Release metadata");
		for (const p of [...dePaths, ...enPaths]) {
			const idx = llms.indexOf(`${siteOrigin}${p}`);
			assert.ok(idx > 0 && idx < idxRelease, `llms.txt must list ${p} before ## Release metadata`);
		}

		// Sitemap includes /ki-fragen/ and /en/ask-ai/, and excludes ALL .txt brief files.
		const sitemap = await readFile(path.join(distFull, "sitemap.xml"), "utf8");
		assert.ok(sitemap.includes(`<loc>${siteOrigin}/ki-fragen/</loc>`));
		assert.ok(sitemap.includes(`<loc>${siteOrigin}/en/ask-ai/</loc>`));
		for (const p of [...dePaths, ...enPaths]) {
			assert.equal(sitemap.includes(p), false, `sitemap must exclude ${p}`);
		}

		// .htaccess gives UTF-8, no-cache, and CORS * to EVERY brief file (never robots.txt).
		const htaccess = await readFile(path.join(distFull, ".htaccess"), "utf8");
		assert.match(htaccess, /AddCharset\s+utf-8[^\n]*\.txt/);
		assert.match(htaccess, /<FilesMatch\s+"\\\.\(html\|xml\|txt\)\$">[\s\S]*?no-cache/);
		const corsLine = htaccess.match(/<If\s+"%\{REQUEST_URI\}\s*=~\s*m#\^\/\(\?:([^#]+)\)\$#">/)?.[1] ?? "";
		for (const p of [...dePaths, ...enPaths]) {
			const escaped = p.slice(1).replaceAll(".", "\\.");
			assert.ok(corsLine.includes(escaped), `.htaccess CORS must include ${p}`);
		}
		assert.equal(corsLine.includes("robots\\.txt"), false);

		// Every non-redirect HTML page carries <link rel="alternate" type="text/plain"> for EVERY brief file of its language.
		const htmlFiles = (await collectFiles(distFull)).filter((f) => f.endsWith(".html"));
		let checkedPages = 0;
		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			checkedPages += 1;
			const expectedList = rel.startsWith("en/") ? enPaths : dePaths;
			for (const p of expectedList) {
				const expectedHref = `${siteOrigin}${p}`;
				assert.match(
					html,
					new RegExp(
						`<link\\b[^>]*rel="alternate"[^>]*type="text/plain"[^>]*href="${expectedHref.replaceAll(".", "\\.")}"`,
						"i",
					),
					`${rel}: missing <link rel="alternate" type="text/plain" href="${expectedHref}">`,
				);
			}
		}
		assert.ok(checkedPages > 50, `Expected > 50 HTML pages checked, got ${checkedPages}`);

		// Start page Ask AI link below #bild (hh-nav-kiss: pill style, canonical name).
		for (const [rel, promptPhrase, linkPhrase, href] of [
			["index.html", "Lieber fragen?", "KI fragen", routes.askAi.de],
			["en/index.html", "Rather just ask?", "Ask AI", routes.askAi.en],
		]) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			const idxBild = html.indexOf('id="bild"');
			const idxAsk = html.indexOf("data-home-ask-ai");
			const idxYears = html.indexOf("data-years-chart");
			assert.ok(idxBild > 0 && idxAsk > idxBild && idxAsk < idxYears, `${rel}: Ask AI line must sit near #bild`);
			assert.ok(html.includes(promptPhrase) && html.includes(linkPhrase) && html.includes(`href="${href}"`));
		}

		// Requirement 6: /ki-fragen/ and /en/ask-ai/ — copy, paste, ask; NO download button, NO attach fallback, honest box stays.
		for (const [locale, rel] of [
			["de", "ki-fragen/index.html"],
			["en", "en/ask-ai/index.html"],
		]) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			assert.doesNotMatch(html, /\?q=/i, `${rel}: must not use ?q= prefill links`);
			assert.doesNotMatch(html, /<img\b/i, `${rel}: must not embed vendor logos`);
			assert.doesNotMatch(
				html,
				/data-ask-fallback|data-brief-download|data-brief-view|\bdownload="/i,
				`${rel}: download & attach fallback must be removed`,
			);
			assert.doesNotMatch(
				stripTags(html),
				/anzuhängen|anhang|attach|hochladen|hochzuladen|upload|datei\s+(?:senden|schicken)|send\s+(?:a\s+|the\s+)?file/i,
				`${rel}: page copy must not mention attaching or uploading files`,
			);
			for (const host of ["chatgpt.com", "gemini.google.com", "claude.ai"]) {
				assert.ok(html.includes(`https://${host}/`), `${rel}: missing link to ${host}`);
			}
			const qCount = (html.match(/data-question-item/g) ?? []).length;
			assert.equal(qCount, 10, `${rel}: expected 10 example questions, got ${qCount}`);
			assert.match(html, /data-honest-box/, `${rel}: honest box must stay`);
			const expectedCopyLabel = locale === "de" ? de.askAi.copyPromptButton : en.askAi.copyPromptButton;
			assert.ok(html.includes(expectedCopyLabel), `${rel}: missing copy button label`);

			// Every question's data-copy-text names strictly 1–2 URLs.
			const copyTexts = [...html.matchAll(/data-copy-text="([^"]+)"/g)].map((m) => m[1]);
			assert.equal(copyTexts.length, 10, `${rel}: every example question must carry data-copy-text`);
			for (const ct of copyTexts) {
				const urls = [...ct.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
				assert.ok(
					urls.length >= 1 && urls.length <= 2,
					`${rel}: question prompt must list 1–2 URLs, got ${urls.length}`,
				);
			}
		}

		// Minimal + taxes build (NO population, NO finance-stats, NO supplement, NO topics.toml).
		const distTaxes = path.join(tmpBase, "dist-taxes");
		buildSiteToOutDir(fixtureTaxesApiDir, distTaxes);
		const taxDeTaxes = await readFile(path.join(distTaxes, "haushalt-steuern.txt"), "utf8");
		const taxEnTaxes = await readFile(path.join(distTaxes, "en/budget-taxes.txt"), "utf8");
		const taxDeOverview = await readFile(path.join(distTaxes, "haushalt-kompakt.txt"), "utf8");
		const taxEnOverview = await readFile(path.join(distTaxes, "en/budget-brief.txt"), "utf8");
		const taxDeDebt = await readFile(path.join(distTaxes, "haushalt-schulden.txt"), "utf8");
		const taxEnDebt = await readFile(path.join(distTaxes, "en/budget-debt.txt"), "utf8");
		const taxDeSupp = await readFile(path.join(distTaxes, "haushalt-nachtrag.txt"), "utf8");
		const taxEnSupp = await readFile(path.join(distTaxes, "en/budget-supplements.txt"), "utf8");

		assert.ok(
			taxDeTaxes.includes("Gewerbesteuer") && taxDeTaxes.includes("2.100.000 €") && taxDeTaxes.includes("2.400.000 €"),
		);
		assert.ok(
			taxEnTaxes.includes("Gewerbesteuer") && taxEnTaxes.includes("€2,100,000") && taxEnTaxes.includes("€2,400,000"),
		);
		for (const [locale, brief] of [
			["de", taxDeTaxes],
			["en", taxEnTaxes],
		]) {
			const yearPh = locale === "de" ? "<Jahr>" : "<year>";
			const patternMatches = [...brief.matchAll(/(\/(?:en\/)?<(?:Jahr|year)>\/[^\s,.;)]+)\s*\(([^)]+)\)/g)];
			assert.ok(patternMatches.length >= 2);
			for (const [, pat, yearList] of patternMatches) {
				for (const part of yearList.split(",")) {
					const m = part.trim().match(/^(\d{4})(?:[–-](\d{4}))?$/);
					assert.ok(m);
					for (let y = Number(m[1]); y <= (m[2] ? Number(m[2]) : Number(m[1])); y += 1) {
						const resolved = pat.replaceAll(yearPh, String(y)).split("#")[0];
						await access(path.join(distTaxes, resolved.replace(/^\/+/, ""), "index.html"));
					}
				}
			}
		}
		assert.ok(taxDeOverview.includes(de.compactBrief.sec4NoPopulationNote));
		assert.ok(taxDeDebt.includes(de.compactBrief.sec6NoDebtStatsNote));
		assert.ok(taxDeSupp.includes(de.compactBrief.sec11NoSupplementsNote));
		assert.ok(taxEnOverview.includes(en.compactBrief.sec4NoPopulationNote));
		assert.ok(taxEnDebt.includes(en.compactBrief.sec6NoDebtStatsNote));
		assert.ok(taxEnSupp.includes(en.compactBrief.sec11NoSupplementsNote));
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Build split fixture (F6, Reqs 2 & 7): Astro build with split units emits -1/-2 chunks, keeps stable base index file, and wires overview, llms.txt, head links, .htaccess, and sitemap", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ask-ai-split-build-"));
	try {
		const splitApi = path.join(tmpBase, "api");
		const ars = "999990000088";
		const area = { ars, name: "Musterstadt" };
		const release = { label: "2026-12-22.3", released_at: "2026-12-22T10:00:00Z", licence: "CC-BY-4.0" };
		const unitCount = 130;
		const areaCount = 6;
		const totalExp = unitCount * 100_000;
		const totalInc = Math.round(totalExp * 0.94);
		const fig2026 = {
			fiscal_year: 2026,
			role: "plan",
			income: totalInc,
			expenses: totalExp,
			result: totalInc - totalExp,
		};
		const doc = {
			plan_year: 2026,
			kind: "budget_plan",
			title: "Haushaltsplan 2026 der Stadt Musterstadt",
			official_url: "https://example.invalid/musterstadt/haushalt-2026.pdf",
			sha256: "b".repeat(64),
			pages: 260,
			fetched_at: "2026-01-10T08:00:00Z",
			tables: unitCount,
			held_back: 0,
			held_back_tables: [],
		};
		const cols = [{ column: 1, kind: "plan", role: "plan", fiscal_year: 2026 }];
		const nodes = [
			{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [fig2026] },
		];
		for (let a = 1; a <= areaCount; a += 1) {
			nodes.push(
				{
					id: `area-${a}`,
					parent: "root",
					kind: "area",
					label: `Aufgabenbereich ${a}`,
					code: String(a),
					unit: null,
					figures: [fig2026],
				},
				{
					id: `group-${a}-1`,
					parent: `area-${a}`,
					kind: "group",
					label: `Produktgruppe ${a}.1`,
					code: `${a}.1`,
					unit: null,
					figures: [fig2026],
				},
			);
		}

		const unitDir = path.join(splitApi, "v1/budget", ars, "plans/2026/units");
		const lensDir = path.join(splitApi, "v1/budget", ars, "plans/2026/lenses");
		await mkdir(unitDir, { recursive: true });
		await mkdir(lensDir, { recursive: true });

		for (let i = 1; i <= unitCount; i += 1) {
			const a = ((i - 1) % areaCount) + 1;
			const slug = `produktbudget-${String(10000 + i)}`;
			const exp = (unitCount - i + 1) * 1000;
			const inc = Math.round(exp * 0.25);
			const unitMeta = {
				slug,
				level: "Produktbudget",
				key: String(10000 + i),
				code: `${a}.1.${i}`,
				name: `Kommunale Einrichtung Nummer ${i}`,
			};
			nodes.push({
				id: `unit-${slug}`,
				parent: `group-${a}-1`,
				kind: "unit",
				label: unitMeta.name,
				code: unitMeta.code,
				unit: unitMeta,
				figures: [{ fiscal_year: 2026, role: "plan", income: inc, expenses: exp, result: inc - exp }],
			});
			await writeFile(
				path.join(unitDir, `${slug}.json`),
				JSON.stringify({
					release,
					area,
					plan_year: 2026,
					document: doc,
					unit: unitMeta,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: `area-${a}`, kind: "area", label: `Aufgabenbereich ${a}` },
							{ id: `group-${a}-1`, kind: "group", label: `Produktgruppe ${a}.1` },
							{ id: `unit-${slug}`, kind: "unit", label: unitMeta.name },
						],
					},
					children: [],
					tables: [
						{
							statement: "result",
							part: 1,
							detailed: false,
							pages: [10 + i],
							check: "exact",
							columns: cols,
							lines: [
								{
									row: 10,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Summe der Erträge",
									page: 10 + i,
									amounts: [inc],
								},
								{
									row: 18,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Summe der Aufwendungen",
									page: 10 + i,
									amounts: [exp],
								},
								{
									row: 26,
									item: null,
									breakdown: null,
									total: true,
									groups: [],
									label: "Ergebnis",
									page: 10 + i,
									amounts: [inc - exp],
								},
							],
						},
					],
				}),
			);
		}

		await writeFile(
			path.join(splitApi, "v1/budget.json"),
			JSON.stringify({ release, budgets: [{ area, plan_years: [2026] }] }),
		);
		await writeFile(
			path.join(splitApi, "v1/budget", `${ars}.json`),
			JSON.stringify({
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
			}),
		);
		await writeFile(
			path.join(splitApi, "v1/budget", ars, "documents.json"),
			JSON.stringify({ release, area, documents: [doc] }),
		);
		await writeFile(
			path.join(splitApi, "v1/budget", ars, "plans/2026.json"),
			JSON.stringify({
				release,
				area,
				plan_year: 2026,
				document: doc,
				units: unitCount,
				columns: cols,
				totals: [fig2026],
				lenses: ["task"],
			}),
		);
		await writeFile(
			path.join(lensDir, "task.json"),
			JSON.stringify({ release, area, plan_year: 2026, lens: "task", nodes }),
		);

		const distSplit = path.join(tmpBase, "dist-split");
		await enrichApiDir(splitApi);
		buildSiteToOutDir(splitApi, distSplit);

		// 1. Both numbered split chunks AND the stable base index file must exist in dist/ for DE and EN.
		for (const [locale, overviewPath, basePath, part1Path, part2Path] of [
			[
				"de",
				"/haushalt-kompakt.txt",
				"/haushalt-einheiten.txt",
				"/haushalt-einheiten-1.txt",
				"/haushalt-einheiten-2.txt",
			],
			["en", "/en/budget-brief.txt", "/en/budget-units.txt", "/en/budget-units-1.txt", "/en/budget-units-2.txt"],
		]) {
			const overviewText = await readFile(path.join(distSplit, overviewPath.slice(1)), "utf8");
			const part1Text = await readFile(path.join(distSplit, part1Path.slice(1)), "utf8");
			const part2Text = await readFile(path.join(distSplit, part2Path.slice(1)), "utf8");
			const baseText = await readFile(path.join(distSplit, basePath.slice(1)), "utf8");

			for (const [label, text] of [
				[overviewPath, overviewText],
				[part1Path, part1Text],
				[part2Path, part2Text],
				[basePath, baseText],
			]) {
				const endMarker = locale === "de" ? de.compactBrief.endOfFile : en.compactBrief.endOfFile;
				assert.ok(
					text.length <= MAX_BRIEF_FILE_CHARS,
					`${label} exceeds ${MAX_BRIEF_FILE_CHARS} chars: ${text.length}`,
				);
				assert.equal(text.trimEnd().split("\n").at(-1), endMarker, `${label} missing end marker`);
			}

			// Base index file lists the numbered chunk URLs so bookmarked addresses never 404.
			assert.ok(baseText.includes(`${siteOrigin}${part1Path}`), `${basePath} must link ${part1Path}`);
			assert.ok(baseText.includes(`${siteOrigin}${part2Path}`), `${basePath} must link ${part2Path}`);
			// Overview lists the numbered chunks directly.
			assert.ok(overviewText.includes(`${siteOrigin}${part1Path}`), `${overviewPath} must link ${part1Path}`);
			assert.ok(overviewText.includes(`${siteOrigin}${part2Path}`), `${overviewPath} must link ${part2Path}`);
		}

		// 2. llms.txt lists the split -1/-2 files and every listed brief file exists in distSplit.
		const llms = await readFile(path.join(distSplit, "llms.txt"), "utf8");
		for (const p of [
			"/haushalt-einheiten-1.txt",
			"/haushalt-einheiten-2.txt",
			"/en/budget-units-1.txt",
			"/en/budget-units-2.txt",
		]) {
			assert.ok(llms.includes(`${siteOrigin}${p}`), `llms.txt must list split file ${p}`);
		}

		// 3. .htaccess grants CORS to both numbered chunks and the stable base index; sitemap excludes all of them.
		const htaccess = await readFile(path.join(distSplit, ".htaccess"), "utf8");
		const corsLine = htaccess.match(/<If\s+"%\{REQUEST_URI\}\s*=~\s*m#\^\/\(\?:([^#]+)\)\$#">/)?.[1] ?? "";
		const sitemap = await readFile(path.join(distSplit, "sitemap.xml"), "utf8");
		for (const p of [
			"/haushalt-einheiten.txt",
			"/haushalt-einheiten-1.txt",
			"/haushalt-einheiten-2.txt",
			"/en/budget-units.txt",
			"/en/budget-units-1.txt",
			"/en/budget-units-2.txt",
		]) {
			const escaped = p.slice(1).replaceAll(".", "\\.");
			assert.ok(corsLine.includes(escaped), `.htaccess CORS must cover ${p}`);
			assert.equal(sitemap.includes(p), false, `sitemap.xml must exclude ${p}`);
		}

		// 4. Built HTML pages carry <link rel="alternate" type="text/plain"> for the split -1/-2 files.
		const deHome = await readFile(path.join(distSplit, "index.html"), "utf8");
		const enHome = await readFile(path.join(distSplit, "en/index.html"), "utf8");
		assert.ok(deHome.includes(`href="${siteOrigin}/haushalt-einheiten-1.txt"`));
		assert.ok(deHome.includes(`href="${siteOrigin}/haushalt-einheiten-2.txt"`));
		assert.ok(enHome.includes(`href="${siteOrigin}/en/budget-units-1.txt"`));
		assert.ok(enHome.includes(`href="${siteOrigin}/en/budget-units-2.txt"`));
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Chromium CDP (Reqs 4, 5, 6): clipboard copy (main prompt & focused 1–2 file question prompt), zero layout shift, zero CSP violations, no download/attach fallback, complete without JS, and header widths", async (t) => {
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

	buildSiteToOutDir(fixtureApiDir, distDir, {
		BEVOELKERUNG_API_DIR: popFixtureApiDir,
		FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
	});

	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	const cspHeader = htaccess.match(/^\s*Header\s+always\s+set\s+Content-Security-Policy\s+"([^"]+)"/m)?.[1];
	assert.ok(cspHeader, "generated .htaccess must contain CSP header");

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
		await browser.send("Page.addScriptToEvaluateOnNewDocument", {
			source: `
				window.__cspViolations = [];
				document.addEventListener("securitypolicyviolation", (e) => {
					window.__cspViolations.push({ directive: e.violatedDirective, blockedURI: e.blockedURI });
				});
				window.__copied = null;
				Clipboard.prototype.writeText = async function (text) {
					window.__copied = text;
				};
			`,
		});

		for (const vp of [
			{ w: 1280, h: 900 },
			{ w: 375, h: 812 },
		]) {
			await browser.setViewport(vp.w, vp.h);
			for (const route of ["/ki-fragen/", "/en/ask-ai/"]) {
				await browser.goto(`${origin}${route}`);
				assert.deepEqual(
					await browser.eval("window.__cspViolations"),
					[],
					`${vp.w}px ${route}: unexpected CSP violations`,
				);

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
					const qExpected = qTarget.dataset.copyText;
					const qStatus = qBtn.closest("[data-copy-control]").querySelector("[data-copy-status]");
					const beforeHonestTop = Math.round(document.querySelector("[data-honest-box]").getBoundingClientRect().top);
					qBtn.click();
					await new Promise((r) => setTimeout(r, 120));
					const clipQuestion = window.__copied;
					const qStatusText = qStatus.textContent.trim();
					const afterHonestTop = Math.round(document.querySelector("[data-honest-box]").getBoundingClientRect().top);

					return {
						shownPrompt, clipPrompt, statusText, beforePromptTop, afterPromptTop, beforeStep2Top, afterStep2Top,
						qText, qExpected, clipQuestion, qStatusText, beforeHonestTop, afterHonestTop,
						hasFallback: Boolean(document.querySelector("[data-ask-fallback], [data-brief-download]")),
						sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth,
					};
				})()`);

				assert.equal(copyRes.hasFallback, false, `${vp.w}px ${route}: fallback/download must be absent`);
				assert.equal(
					copyRes.clipPrompt,
					`${copyRes.shownPrompt} `,
					`${vp.w}px ${route}: copied prompt must have trailing space`,
				);
				assert.ok(copyRes.statusText.length > 0);
				assert.equal(copyRes.afterPromptTop, copyRes.beforePromptTop);
				assert.equal(copyRes.afterStep2Top, copyRes.beforeStep2Top);

				// Question copy puts the focused 1–2 file prompt on clipboard (shorter than full 7-file prompt!).
				assert.equal(
					copyRes.clipQuestion,
					copyRes.qExpected,
					`${vp.w}px ${route}: question copy must use focused data-copy-text`,
				);
				assert.ok(copyRes.clipQuestion.endsWith(copyRes.qText));
				const qUrls = [...copyRes.clipQuestion.matchAll(/https:\/\/[^\s]+/g)].map((m) => m[0]);
				assert.ok(
					qUrls.length >= 1 && qUrls.length <= 2,
					`${vp.w}px ${route}: question clipboard must list only 1–2 files, got ${qUrls.length}`,
				);
				assert.ok(copyRes.qStatusText.length > 0);
				assert.equal(copyRes.afterHonestTop, copyRes.beforeHonestTop);
				assert.ok(copyRes.sw <= copyRes.vw);

				if (vp.w === 1280) {
					await browser.eval(
						`(() => { window.__copied = "stale"; document.querySelector("[data-copy-prompt-btn]").focus(); })()`,
					);
					for (const type of ["rawKeyDown", "char", "keyUp"]) {
						await browser.send("Input.dispatchKeyEvent", {
							type,
							key: "Enter",
							code: "Enter",
							text: type === "keyUp" ? "" : "\r",
							unmodifiedText: type === "keyUp" ? "" : "\r",
							windowsVirtualKeyCode: 13,
							nativeVirtualKeyCode: 13,
						});
					}
					const kbClip = await browser.eval(
						"(async () => { await new Promise((r) => setTimeout(r, 120)); return window.__copied; })()",
					);
					assert.equal(kbClip, `${copyRes.shownPrompt} `);
					assert.deepEqual(await browser.eval("window.__cspViolations"), []);
				}
			}
		}

		// Ask AI lives outside the header and menu (on /, directory, 404 and footer).
		// Header widths 375 / 768 / 1024 / 1280 px.
		for (const [vpW, vpH, maxHeaderH] of [
			[375, 812, 110],
			[768, 900, 72],
			[1024, 900, 72],
			[1280, 900, 72],
		]) {
			await browser.setViewport(vpW, vpH);
			for (const route of ["/", "/2026/", "/en/2026/", "/ki-fragen/", "/en/ask-ai/"]) {
				const expectedAskHref = route.startsWith("/en/") ? routes.askAi.en : routes.askAi.de;
				await browser.goto(`${origin}${route}`);
				const hdr = await browser.eval(`(() => {
					const header = document.querySelector("header.site-nav");
					const inner = document.querySelector("header.site-nav .nav-inner");
					const navLinks = [...document.querySelectorAll("header.site-nav .nav-links a")].filter((a) => {
						const r = a.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					});
					const tops = navLinks.map((a) => Math.round(a.getBoundingClientRect().top));
					const linkRows = tops.length > 0 ? new Set(tops.map((y) => Math.round(y / 8))).size : 0;
					let headerH = Math.round(header.getBoundingClientRect().height || inner.getBoundingClientRect().height);
					if (headerH === 0) {
						const rows = [document.querySelector(".brand-cluster"), document.querySelector(".header-context")].filter((el) => el && el.getBoundingClientRect().height > 0);
						headerH = Math.round(Math.max(...rows.map((el) => el.getBoundingClientRect().bottom)) - Math.min(...rows.map((el) => el.getBoundingClientRect().top)));
					}
					const askInHeader = Boolean(header.querySelector('a[href="${expectedAskHref}"]'));
					const footerAsk = document.querySelector('#footer-nav a[href="${expectedAskHref}"]');
					footerAsk?.focus();
					const footerAskFocusable = footerAsk !== null && document.activeElement === footerAsk;
					return { headerH, linkRows, askInHeader, footerAskFocusable, sw: document.documentElement.scrollWidth, vw: document.documentElement.clientWidth };
				})()`);
				assert.ok(hdr.sw <= hdr.vw);
				assert.ok(hdr.headerH > 0 && hdr.headerH <= maxHeaderH);
				assert.equal(hdr.askInHeader, false, `Header ${vpW}px ${route}: Ask AI must not sit in header/menu`);
				assert.equal(hdr.footerAskFocusable, true, `Footer ${vpW}px ${route}: Ask AI link must be focusable`);
				if (vpW === 1280) assert.equal(hdr.linkRows, 1);
			}
		}

		// No-JS completeness on the narrowest and a common phone width.
		for (const [width, route] of [320, 375].flatMap((w) => ["/ki-fragen/", "/en/ask-ai/"].map((r) => [w, r]))) {
			// setViewport waits for a frame, which never comes with scripts off.
			await browser.send("Emulation.setScriptExecutionDisabled", { value: false });
			await browser.setViewport(width, 812);
			await browser.send("Emulation.setScriptExecutionDisabled", { value: true });
			const loaded = browser.nextEvent("Page.loadEventFired");
			await browser.send("Page.navigate", { url: `${origin}${route}` });
			await loaded;
			const evalRes = await browser.send("Runtime.evaluate", {
				expression: `(() => {
					const promptBox = document.getElementById("ask-ai-prompt");
					const appLinks = [...document.querySelectorAll("[data-ai-app-links] a")].filter((a) => a.getBoundingClientRect().height > 0);
					const questions = [...document.querySelectorAll("[data-question-item]")].filter((el) => el.getBoundingClientRect().height > 0);
					const honest = document.querySelector("[data-honest-box]");
					const noscriptHint = document.querySelector(".noscript-hint");
					const visibleCopyBtns = [...document.querySelectorAll("[data-copy-prompt-btn], [data-copy-question-btn]")].filter(
						(b) => { const r = b.getBoundingClientRect(); return r.width > 0 || r.height > 0; },
					).length;
					// L5: the box shows the whole prompt where field-sizing is unsupported.
					promptBox?.style.setProperty("field-sizing", "fixed");
					const promptHiddenPx = promptBox ? promptBox.scrollHeight - promptBox.clientHeight : null;
					return {
						promptHiddenPx,
						noscriptRendered: Boolean(noscriptHint && noscriptHint.getBoundingClientRect().height > 0),
						visibleCopyBtns,
						promptLen: promptBox ? promptBox.value.trim().length : 0,
						promptVisible: Boolean(promptBox && promptBox.getBoundingClientRect().height > 40),
						appLinkCount: appLinks.length,
						questionCount: questions.length,
						hasDownload: Boolean(document.querySelector("[data-brief-download], [data-ask-fallback]")),
						hasHonest: Boolean(honest && honest.getBoundingClientRect().height > 40),
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`,
				returnByValue: true,
			});
			const noJs = evalRes.result?.value;
			assert.equal(noJs.noscriptRendered, true);
			assert.equal(noJs.visibleCopyBtns, 0);
			assert.ok(
				noJs.promptHiddenPx <= 1,
				`${width}px ${route}: ${noJs.promptHiddenPx}px of the prompt are cut off without field-sizing`,
			);
			assert.ok(noJs.promptLen > 300 && noJs.promptVisible);
			assert.equal(noJs.appLinkCount, 3);
			assert.equal(noJs.questionCount, 10);
			assert.equal(noJs.hasDownload, false);
			assert.equal(noJs.hasHonest, true);
			assert.ok(noJs.sw <= noJs.vw);
		}
		await browser.send("Emulation.setScriptExecutionDisabled", { value: false });
	} finally {
		await browser.close();
		await new Promise((resolve) => server.close(resolve));
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Docs & live-check routes (F7, Req 7): every brief route referenced in docs and check-live.sh matches emitted topic routes", async () => {
	const topicIds = Object.keys(briefTopicPart);
	const validDeRoutes = new Set(topicIds.map((id) => briefTopicRoute("de", id)));
	const validEnRoutes = new Set(topicIds.map((id) => briefTopicRoute("en", id)));
	const extractConcreteBriefPaths = (text) => ({
		de: [...new Set(text.match(/\/haushalt-[a-z]+\.txt\b/g) ?? [])],
		en: [...new Set(text.match(/\/en\/budget-[a-z]+\.txt\b/g) ?? [])],
	});

	// 1. docs/ideas/haushalt-portal.md: every concrete brief route matches briefTopicPart, all DE topics are listed,
	//    and the numeric cap constants match MAX_BRIEF_FILE_CHARS and MAX_ASK_AI_PROMPT_CHARS.
	const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const ideaRoutes = extractConcreteBriefPaths(ideaDoc);
	for (const r of ideaRoutes.de)
		assert.ok(validDeRoutes.has(r), `docs/ideas/haushalt-portal.md cites unknown DE route ${r}`);
	for (const r of ideaRoutes.en)
		assert.ok(validEnRoutes.has(r), `docs/ideas/haushalt-portal.md cites unknown EN route ${r}`);
	for (const r of validDeRoutes) {
		assert.ok(ideaRoutes.de.includes(r), `docs/ideas/haushalt-portal.md missing emitted DE brief route ${r}`);
	}
	assert.ok(
		ideaDoc.includes(MAX_BRIEF_FILE_CHARS.toLocaleString("en-US")),
		`docs/ideas/haushalt-portal.md must stay synced with MAX_BRIEF_FILE_CHARS (${MAX_BRIEF_FILE_CHARS})`,
	);
	assert.ok(
		ideaDoc.includes(MAX_ASK_AI_PROMPT_CHARS.toLocaleString("en-US")),
		`docs/ideas/haushalt-portal.md must stay synced with MAX_ASK_AI_PROMPT_CHARS (${MAX_ASK_AI_PROMPT_CHARS})`,
	);

	// 2. docs/development/deploy.md: every concrete brief route matches briefTopicPart, and every non-splittable DE topic is listed.
	const deployDoc = await readFile(path.join(repoRoot, "docs/development/deploy.md"), "utf8");
	const deployRoutes = extractConcreteBriefPaths(deployDoc);
	for (const r of deployRoutes.de)
		assert.ok(validDeRoutes.has(r), `docs/development/deploy.md cites unknown DE route ${r}`);
	for (const r of deployRoutes.en)
		assert.ok(validEnRoutes.has(r), `docs/development/deploy.md cites unknown EN route ${r}`);
	for (const id of topicIds) {
		if (id === "units") continue; // listed with wildcard /haushalt-einheiten*.txt
		const r = briefTopicRoute("de", id);
		assert.ok(deployRoutes.de.includes(r), `docs/development/deploy.md missing DE brief route ${r}`);
	}

	// 3. scripts/check-live.sh: every concrete brief route matches briefTopicPart, every non-splittable DE+EN topic
	//    is checked, and the end-of-file markers match the DE/EN copy catalogues.
	const checkLive = await readFile(path.join(repoRoot, "scripts/check-live.sh"), "utf8");
	const liveRoutes = extractConcreteBriefPaths(checkLive);
	for (const r of liveRoutes.de) assert.ok(validDeRoutes.has(r), `scripts/check-live.sh cites unknown DE route ${r}`);
	for (const r of liveRoutes.en) assert.ok(validEnRoutes.has(r), `scripts/check-live.sh cites unknown EN route ${r}`);
	for (const id of topicIds) {
		if (id === "units") continue; // discovered dynamically from overview links because units may split
		assert.ok(liveRoutes.de.includes(briefTopicRoute("de", id)), `scripts/check-live.sh missing DE route for ${id}`);
		assert.ok(liveRoutes.en.includes(briefTopicRoute("en", id)), `scripts/check-live.sh missing EN route for ${id}`);
	}
	assert.ok(checkLive.includes(de.compactBrief.endOfFile), "scripts/check-live.sh must verify DE end-of-file marker");
	assert.ok(checkLive.includes(en.compactBrief.endOfFile), "scripts/check-live.sh must verify EN end-of-file marker");
});

test("Review 2 L4: synthetic real-size incomeByYear payloads match the OpenAPI Income schema strictly", async () => {
	const { default: Ajv2020 } = await import("ajv/dist/2020.js");
	const { default: addFormats } = await import("ajv-formats");
	const { default: YAML } = await import("yaml");

	const specText = await readFile(path.join(repoRoot, "spec/api/haushalt.openapi.yaml"), "utf8");
	const spec = YAML.parse(specText);
	const ajv = new Ajv2020({ allErrors: true, strict: true });
	addFormats(ajv);
	ajv.addKeyword("components");
	ajv.addSchema({
		$id: "https://malenter.de/spec/haushalt.openapi.json",
		components: { schemas: spec.components.schemas },
	});
	const validateIncome = ajv.getSchema("https://malenter.de/spec/haushalt.openapi.json#/components/schemas/Income");
	assert.ok(validateIncome);

	const realSizeBase = createRealSizeBriefInputs();
	assert.ok(realSizeBase.incomeByYear.size > 0);
	for (const [year, payload] of realSizeBase.incomeByYear.entries()) {
		const valid = validateIncome(payload);
		assert.equal(
			valid,
			true,
			`synthetic incomeByYear[${year}] must validate against OpenAPI Income schema: ${JSON.stringify(validateIncome.errors, null, 2)}`,
		);
	}
});

test("Review 2 M1, L2 & L5: haushalt-steuern.txt keeps one general-finance scope across accounts and plan years and pins 2024 tax/grant rows", async () => {
	const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const accountsByYear = new Map();
	for (const fy of [2024, 2025]) {
		accountsByYear.set(
			fy,
			JSON.parse(await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/accounts/${fy}.json`), "utf8")),
		);
	}
	const snapshots = new Map();
	for (const py of [2025, 2026]) {
		const plan = JSON.parse(await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/plans/${py}.json`), "utf8"));
		const task = JSON.parse(
			await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/plans/${py}/lenses/task.json`), "utf8"),
		);
		snapshots.set(py, {
			planYear: py,
			columns: plan.totals.map((t, i) => ({ column: i + 1, kind: t.role, role: t.role, fiscal_year: t.fiscal_year })),
			heldBack: plan.document.held_back,
			document: plan.document,
			taskIndex: indexLensTree(task),
		});
	}
	const incomeByYear = new Map();
	for (const fy of budget.years) {
		const inc = JSON.parse(
			await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/income/${fy.fiscal_year}.json`), "utf8"),
		);
		// Inject a whole-municipality non-general-finance grant (Zuweisung Kreis KiTa) into 2024 default accounts
		// AND a 0-EUR kind row to test both M1 (no scope mixing) and L2 (0-amount kind renders "–", not "0 €").
		if (fy.fiscal_year === 2024) {
			const defTr = inc.default.kinds.find((k) => k.slug_en === "transfers");
			if (defTr) {
				defTr.breakdown_source = "accounts";
				defTr.accounts = [
					{
						unit_slug: "jahresabschluss",
						unit_code: null,
						unit_name: "Jahresabschluss",
						row: 2,
						item: "4142000",
						label: "Zuweisung Kreis KiTa",
						display_label: "Zuweisung Kreis KiTa",
						label_truncated: false,
						cash_effect: null,
						cash_effect_code: null,
						chart_source: null,
						amount_eur: 4_324_106,
						page: 11,
						is_row_fallback: false,
					},
				];
			}
			const zeroKind = inc.default.kinds.find((k) => k.row === 4);
			if (zeroKind) {
				zeroKind.amount_eur = 0;
			}
		}
		incomeByYear.set(fy.fiscal_year, inc);
	}

	const files = renderCompactBriefs({
		locale: "de",
		site: "https://haushalt.example.invalid/",
		budget,
		documents,
		snapshots,
		accountsByYear,
		incomeByYear,
		detailsByPlanYear: new Map(),
		supplements: null,
		population: null,
		financeStats: null,
		topics: [],
	});
	const taxesFile = files.find((f) => f.topic === "taxes");
	assert.ok(taxesFile, "taxes brief file must be emitted");
	assert.equal(
		taxesFile.text.includes("Zuweisung Kreis KiTa"),
		false,
		"M1: general-finance table must not mix whole-municipality annual-accounts grants (KiTa) into plan-only columns",
	);
	assert.equal(
		taxesFile.text.includes("|Öffentlich-rechtliche Leistungsentgelte|1.000.000 €|0 €|"),
		false,
		'L2: zero-amount ordinary income kind must render "–", not "0 €"',
	);
	assert.ok(
		taxesFile.text.includes("|Öffentlich-rechtliche Leistungsentgelte|1.000.000 €|–|"),
		`L2: zero-amount ordinary income kind must render "–", got:\n${taxesFile.text}`,
	);
	assert.ok(
		taxesFile.text.includes("|Steuer|Gemeindeanteil an der Einkommensteuer|5.200.000 €|5.000.000 €|5.600.000 €|"),
		`L5: 2024 tax row must stay consistent with general-finance plan actual (5.200.000 €), got:\n${taxesFile.text}`,
	);
	assert.ok(
		taxesFile.text.includes("|Zuweisung|Schlüsselzuweisungen|3.550.000 €|3.600.000 €|3.800.000 €|"),
		`L5: 2024 grant row must stay consistent with general-finance plan actual (3.550.000 €), got:\n${taxesFile.text}`,
	);
});

test("Review 3 D1: haushalt-steuern.txt populates 2026 (Ursprungsplan) from income.original_plan under tax-overview supplement and leaves no column empty in every row", async () => {
	const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
	const budget = JSON.parse(await readFile(path.join(taxesApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const documents = JSON.parse(
		await readFile(path.join(taxesApiRoot, "v1/budget/999990000000/documents.json"), "utf8"),
	).documents;
	const accountsByYear = new Map();
	for (const fy of [2024, 2025]) {
		accountsByYear.set(
			fy,
			JSON.parse(await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/accounts/${fy}.json`), "utf8")),
		);
	}
	const snapshots = new Map();
	for (const py of [2025, 2026]) {
		const plan = JSON.parse(await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/plans/${py}.json`), "utf8"));
		const task = JSON.parse(
			await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/plans/${py}/lenses/task.json`), "utf8"),
		);
		snapshots.set(py, {
			planYear: py,
			columns: plan.totals.map((t, i) => ({ column: i + 1, kind: t.role, role: t.role, fiscal_year: t.fiscal_year })),
			heldBack: plan.document.held_back,
			document: plan.document,
			taskIndex: indexLensTree(task),
		});
	}
	const incomeByYear = new Map();
	for (const fy of budget.years) {
		const inc = JSON.parse(
			await readFile(path.join(taxesApiRoot, `v1/budget/999990000000/income/${fy.fiscal_year}.json`), "utf8"),
		);
		if (fy.fiscal_year === 2026) {
			// Original plan before supplement carries exact taxes, grants (including 0 EUR), and levies.
			const originalView = structuredClone(inc.default);
			// In-force 2026 default view comes from preliminary-report tax overview:
			// taxes & levies are full-row (dropped_original_accounts = []), transfers is partial-row.
			const tovMeta = {
				supplement: 1,
				source_plan_year: 2026,
				page: 12,
				precision_eur: 1_000,
				document_sha256: "b".repeat(64),
			};
			const defTax = inc.default.kinds.find((k) => k.slug_en === "taxes");
			defTax.breakdown_source = "tax_overview";
			defTax.tax_overview_source = tovMeta;
			defTax.dropped_original_accounts = [];
			defTax.all_dropped_original_accounts = [];
			const defTr = inc.default.kinds.find((k) => k.slug_en === "transfers");
			defTr.breakdown_source = "tax_overview";
			defTr.tax_overview_source = tovMeta;
			defTr.dropped_original_accounts = [
				{
					unit_slug: "produktbudget-61100",
					unit_code: "6.1.1",
					unit_name: "Steuern",
					row: 2,
					item: "4141000",
					label: "Zuweisungen vom Land",
					display_label: "Zuweisungen vom Land",
					label_truncated: false,
					cash_effect: null,
					cash_effect_code: null,
					chart_source: null,
					original_amount_eur: 300_000,
					page: 12,
				},
			];
			defTr.all_dropped_original_accounts = [...defTr.dropped_original_accounts];
			inc.default.levies.transfers.tax_overview_source = tovMeta;
			inc.default.levies.transfers.dropped_original_accounts = [];
			inc.original_plan = originalView;
		}
		incomeByYear.set(fy.fiscal_year, inc);
	}

	const files = renderCompactBriefs({
		locale: "de",
		site: "https://haushalt.example.invalid/",
		budget,
		documents,
		snapshots,
		accountsByYear,
		incomeByYear,
		detailsByPlanYear: new Map(),
		supplements: null,
		population: null,
		financeStats: null,
		topics: [],
	});
	const taxesFile = files.find((f) => f.topic === "taxes");
	assert.ok(taxesFile, "taxes brief file must be emitted");
	assert.ok(
		taxesFile.text.includes(
			"|Steuer|Gemeindeanteil an der Einkommensteuer|5.200.000 €|5.000.000 €|5.600.000 €|5.600.000 €|",
		),
		`D1: 2026 (Ursprungsplan) tax cell must come from original_plan (5.600.000 €), not "–", got:\n${taxesFile.text}`,
	);
	assert.ok(
		taxesFile.text.includes("|Umlage|Kreisumlage|1.980.000 €|1.730.000 €|2.100.000 €|2.100.000 €|"),
		`D1: 2026 (Ursprungsplan) levy cell must come from original_plan (2.100.000 €), not "–", got:\n${taxesFile.text}`,
	);

	// Second D1 guard: no column of the details table is empty ("–") in every row.
	const tableLines = taxesFile.text.split("\n").filter((l) => l.startsWith("|"));
	const headerIdx = tableLines.findIndex((l) => l.startsWith("|Gruppe|Posten|"));
	assert.ok(headerIdx >= 0, "details table header must exist");
	const headerCells = tableLines[headerIdx].split("|").slice(1, -1);
	const dataRows = [];
	for (let i = headerIdx + 2; i < tableLines.length; i += 1) {
		if (
			!tableLines[i].startsWith("|Steuer|") &&
			!tableLines[i].startsWith("|Zuweisung|") &&
			!tableLines[i].startsWith("|Umlage|")
		) {
			break;
		}
		dataRows.push(tableLines[i].split("|").slice(1, -1));
	}
	assert.ok(dataRows.length > 0);
	for (let col = 2; col < headerCells.length; col += 1) {
		const nonEmpty = dataRows.some((r) => r[col] && r[col].trim() !== "–");
		assert.ok(nonEmpty, `D1: column "${headerCells[col]}" must not be "–" in every row`);
	}
});
