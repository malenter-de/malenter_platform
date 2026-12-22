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
import { mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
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
import { MAX_COMPACT_BRIEF_BYTES, renderCompactBrief } from "../src/lib/compact-brief.ts";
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
			deBrief.includes("2024 (Ergebnis): 9.200.000 €") && deBrief.includes("2026 (Plan): 10.000.000 €"),
			"DE brief topic course must match topic page across years",
		);
		assert.ok(enBrief.includes("### Schools"), "EN brief must include curated topic Schools");
		assert.ok(enBrief.includes("primary school, education"), "EN brief must include topic synonyms");

		// Parity check: one investment (Gremien und Verwaltung 300.000 € / €300,000).
		const invDe = stripTags(await readFile(path.join(distFull, "2026/investitionen/index.html"), "utf8"));
		assert.ok(invDe.includes("300.000 €") && invDe.includes("Gremien und Verwaltung"), "investments page figure");
		assert.match(deBrief, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*300\.000 €/, "DE brief investment");
		assert.match(enBrief, /Gremien und Verwaltung\s*\|\s*Innere Verwaltung\s*\|\s*€300,000/, "EN brief investment");

		// Parity check: one supplemented before/after value (Grundschulen 3.600.000 € -> 3.000.000 €; overall 20.400.000 € -> 20.000.000 €).
		const suppDe = stripTags(await readFile(path.join(distFull, "2026/nachtrag/index.html"), "utf8"));
		assert.ok(suppDe.includes("3.600.000 €") && suppDe.includes("3.000.000 €"), "supplement page before/after");
		assert.match(deBrief, /Grundschulen\s*\|\s*Ausgaben\s*\|\s*3\.600\.000 €\s*\|\s*3\.000\.000 €\s*\|\s*−600\.000 €/);
		assert.match(deBrief, /Ausgaben\s*\|\s*20\.400\.000 €\s*\|\s*20\.000\.000 €\s*\|\s*−400\.000 €/);
		assert.match(enBrief, /Grundschulen\s*\|\s*Expenses\s*\|\s*€3,600,000\s*\|\s*€3,000,000\s*\|\s*−€600,000/);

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
		await browser.send("Browser.grantPermissions", {
			origin,
			permissions: ["clipboardReadWrite", "clipboardSanitizedWrite"],
		});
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
					const clipPrompt = await navigator.clipboard.readText();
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
					const clipQuestion = await navigator.clipboard.readText();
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

				assert.equal(
					copyRes.clipPrompt,
					copyRes.shownPrompt,
					`${vp.w}px ${route}: copied prompt must match shown text`,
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

		// 2. Header check across all 4 required widths: 375, 768, 1024, and 1280 px (with finance stats + year page = 7 nav links!).
		for (const [vpW, vpH, maxHeaderH] of [
			[375, 812, 110],
			[768, 900, 72],
			[1024, 900, 72],
			[1280, 900, 72],
		]) {
			await browser.setViewport(vpW, vpH);
			for (const route of ["/", "/2026/", "/en/2026/", "/ki-fragen/", "/en/ask-ai/"]) {
				await browser.goto(`${origin}${route}`);
				const hdr = await browser.eval(`(() => {
					const header = document.querySelector("header.site-nav");
					const navLinks = [...document.querySelectorAll("header.site-nav .nav-links a")].filter((a) => {
						const r = a.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					});
					const tops = navLinks.map((a) => Math.round(a.getBoundingClientRect().top));
					const linkRows = tops.length > 0 ? new Set(tops.map((y) => Math.round(y / 8))).size : 0;
					const headerH = Math.round(header.getBoundingClientRect().height);
					return {
						headerH,
						linkRows,
						visibleLinks: navLinks.length,
						sw: document.documentElement.scrollWidth,
						vw: document.documentElement.clientWidth,
					};
				})()`);
				t.diagnostic(
					`Header ${vpW}px ${route}: h=${hdr.headerH}px linkRows=${hdr.linkRows} visibleLinks=${hdr.visibleLinks} sw=${hdr.sw}/${hdr.vw}`,
				);
				assert.ok(hdr.sw <= hdr.vw, `Header ${vpW}px ${route}: horizontal overflow ${hdr.sw} > ${hdr.vw}`);
				if (vpW >= 768) {
					assert.ok(
						hdr.headerH <= maxHeaderH,
						`Header ${vpW}px ${route}: height ${hdr.headerH}px exceeds ${maxHeaderH}px`,
					);
				}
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
					return {
						noscriptRendered: Boolean(noscriptHint && noscriptHint.getBoundingClientRect().height > 0),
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
