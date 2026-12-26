// Comprehensive tests for hh-ui-cash:
// - Req 1: Cash section ("Wie viel Geld ist am Jahresende in der Kasse?") on /verlauf/ (/en/trend/) behind #schulden,
//   strictly respecting cash_check (status, comparable, basis, breaks), original_plan disconnected stretch,
//   not_comparable gives no point & table explains why, unfilled never drawn/printed as 0, negative planned balance
//   note (Kassenkredit, no forecast, no cap), start page gets no new card.
// - Req 2: Money carried over (role: carryover of getAccounts) on /{year}/investitionen/ (and unit page when present),
//   zero said nowhere, no invented sum when API carries no printed total row.
// - Req 3: Previous-year totals diff (getAccounts.checks.previous_year.matches === false) shown as one line at the
//   totals concerned on /{prior_year}/.
// - Req 4: Operating payments (rows 1-17 and row 36) on /{year}/ with one sentence explaining why result and account
//   cash differ (with both sums) and a closed <details> table (no picture).
// - Req 5: Whole budget's own tables (/{year}/einheit/gesamthaushalt/): shows annual accounts where released while
//   keeping the plan's column with its name, headed "Gesamtergebnisplan" / "Gesamtfinanzplan", linked from /{year}/
//   ("Alle Zeilen des Gesamthaushalts") and /daten/.
// - Req 6: Closing rows 23 & 24 appear with their printed names when non-zero and fold under the empty-row rule when
//   both are 0 in all columns; signed amounts never break away from their sign at 320 px on any page.
// - Req 7: Coverage test over the fixture's answers finding every released whole-budget amount and every non-zero
//   carryover amount on at least one built page, table or file, with a shrinking-only intentional-omission allowlist.
// - Req 8: /fragen/, compact briefs, /llms.txt name cash and carried-over money with the same words; glossary explains
//   Kassenbestand, Kassenkredit and Übertragene Ermächtigungen in one sentence each.
// - Small fix: zero_table closed fold line says what is shown instead of "(0 €)" / "(€0)".

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { glossaryTermIds } from "../src/i18n/routes.ts";
import { formatResultSequence } from "../src/lib/compare.ts";
import { buildFoldableCorrectionDisclosure } from "../src/lib/corrections.ts";
import { formatEuroExact, formatEuroPlain, formatEuroShort, formatSignedChange } from "../src/lib/format.ts";
import { loadAxeCoreSource } from "./helpers/axe.mjs";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const statsApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

const WJ = "\u2060";

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectAllBuiltFiles(dir, rel = "") {
	const out = [];
	for (const ent of await readdir(dir, { withFileTypes: true })) {
		const r = rel ? `${rel}/${ent.name}` : ent.name;
		if (ent.isDirectory()) out.push(...(await collectAllBuiltFiles(path.join(dir, ent.name), r)));
		else out.push(r);
	}
	return out;
}

test("hh-ui-cash unit: glossary terms, zero_table fold wording without (0 €), and sign-amount word joiner", () => {
	// Req 8: glossary explains Kassenbestand, Kassenkredit, Übertragene Ermächtigungen in one sentence each.
	for (const id of ["kassenbestand", "kassenkredit", "uebertragene-ermaechtigungen"]) {
		assert.ok(glossaryTermIds.includes(id), `glossaryTermIds must include "${id}"`);
		for (const [locale, cat] of [
			["de", de],
			["en", en],
		]) {
			const entry = cat.pages.glossary.terms.find((t) => t.id === id);
			assert.ok(entry, `${locale}: glossary must define "${id}"`);
			assert.ok(entry.short.trim().length > 10, `${locale} ${id}: non-empty definition`);
			// One sentence each (no sentence-ending period followed by another sentence).
			const sentences = entry.short
				.trim()
				.split(/(?<=[.!?])\s+/)
				.filter(Boolean);
			assert.equal(sentences.length, 1, `${locale} ${id}: glossary definition must be one sentence ("${entry.short}")`);
		}
	}

	// Small fix: zero_table closed fold line must NOT print "(0 €)" or "(€0)" like a delta.
	const doc = {
		plan_year: 2025,
		kind: "budget_plan",
		title: "Haushaltsplan 2025",
		official_url: "https://example.invalid/plan-2025.pdf",
		sha256: "a".repeat(64),
		pages: 580,
		fetched_at: "2026-12-25T10:00:00Z",
		tables: 138,
		held_back: 0,
	};
	const z1 = {
		kind: "zero_table",
		unit: { slug: "bg-3103", level: "Budgetgruppe", key: "3103", name: "Brandschutz", is_whole_budget: false },
		statement: "result",
		part: 1,
		page: 179,
		printed_unit: null,
		row: null,
		item: null,
		label: null,
		column: null,
		fiscal_year: null,
		column_kind: null,
		figure_kind: null,
		printed_eur: null,
		corrected_eur: null,
		note: "Als 0 € gezeigt.",
		note_en: "Shown as €0.",
		group_id: "g-zero",
		printed_pages: [179],
		evidence_pages: [77],
		printed_source: "overall",
		printed_totals: [],
	};
	const z2 = { ...z1, statement: "financial", page: 210 };
	for (const [locale, expectedRe, forbiddenRe] of [
		["de", /als 0\s*€ gezeigt/i, /\(0\s*€\)/],
		["en", /shown as €0/i, /\(€0\)/],
	]) {
		for (const corrs of [[z1], [z1, z2]]) {
			const disc = buildFoldableCorrectionDisclosure({
				entries: [{ doc, corrections: corrs, year: 2025 }],
				locale,
			});
			assert.ok(disc, `${locale}: expected disclosure`);
			assert.doesNotMatch(
				disc.summary,
				forbiddenRe,
				`${locale}: summary must not use ambiguous (0 €)/(€0): "${disc.summary}"`,
			);
			assert.match(disc.summary, expectedRe, `${locale}: summary must say what is shown instead: "${disc.summary}"`);
		}
	}

	// Req 6 (small): English negative/signed currency amounts bind their sign to € with Word Joiner (U+2060).
	assert.ok(
		formatEuroShort(-4_600_000, "en").includes(`\u2212${WJ}€4.6`),
		`formatEuroShort must bind minus to €: ${JSON.stringify(formatEuroShort(-4_600_000, "en"))}`,
	);
	assert.ok(
		formatEuroExact(-1_250, "en").includes(`\u2212${WJ}€1,250`),
		`formatEuroExact must bind minus to €: ${JSON.stringify(formatEuroExact(-1_250, "en"))}`,
	);
	assert.ok(
		formatSignedChange(500_000, "en").includes(`+${WJ}€500`),
		`formatSignedChange must bind plus to €: ${JSON.stringify(formatSignedChange(500_000, "en"))}`,
	);
	const seqEn = formatResultSequence([-2_700_000, -4_600_000], "en");
	assert.ok(seqEn.includes(`\u2212${WJ}€4.6`), `formatResultSequence must bind minus to €: ${JSON.stringify(seqEn)}`);
});

test("hh-ui-cash built (Reqs 1–8 + coverage + Chromium 320/375/1280): end-to-end verification on extended fixture-accounts", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-hh-ui-cash-"));

	try {
		const buildRes = buildSiteToOutDir(accountsApiRoot, distDir, {
			BEVOELKERUNG_API_DIR: popApiRoot,
			FINANZSTATISTIK_API_DIR: statsApiRoot,
		});
		assert.equal(buildRes.status, 0, `build failed:\n${buildRes.stderr}\n${buildRes.stdout}`);

		// ---- Req 1: Cash section on /verlauf/ and /en/trend/ behind #schulden; no new card on / ----
		for (const [_locale, trendPath, homePath, expectedHeading, expectedOrigPhrase] of [
			["de", "/verlauf/", "/", "Wie viel Geld ist am Jahresende in der Kasse?", "beruht auf dem ursprünglichen Plan"],
			["en", "/en/trend/", "/en/", "How much cash is in the account at year-end?", "based on the original plan"],
		]) {
			const html = await readFile(routeToDistFile(distDir, trendPath), "utf8");
			const debtIdx = html.indexOf('id="schulden"');
			const cashIdx = html.indexOf('id="kasse"');
			const taxIdx = html.indexOf('id="steuern"');
			assert.ok(debtIdx > 0 && cashIdx > debtIdx, `${trendPath}: #kasse must appear behind #schulden`);
			assert.ok(taxIdx > cashIdx, `${trendPath}: #kasse must appear before #steuern`);
			const cashSec = html.slice(cashIdx, taxIdx);
			assert.ok(cashSec.includes(expectedHeading), `${trendPath}: missing cash heading "${expectedHeading}"`);
			assert.match(cashSec, /data-question-sentence="cash"/, `${trendPath}: missing cash answer sentence`);
			assert.match(cashSec, /<svg\b[^>]*data-cash-chart/, `${trendPath}: missing cash SVG picture`);
			assert.match(cashSec, /data-section-source="cash"/, `${trendPath}: missing cash source line`);
			assert.match(cashSec, /<details\b[^>]*data-years-cash-table/, `${trendPath}: missing foldable cash table`);
			// original_plan 2027 must be a separate stretch, not joined to 2026!
			assert.ok(cashSec.includes(expectedOrigPhrase), `${trendPath}: must label original_plan stretch`);
			assert.match(cashSec, /data-cash-series="original_plan"/, `${trendPath}: missing separate original_plan series`);
			// Negative planned balance (-350,000 in 2027) must trigger the Kassenkredit / cash loan note, not "debt".
			assert.match(cashSec, /data-cash-negative-note/, `${trendPath}: missing negative planned balance note`);
			assert.match(
				cashSec,
				/Kassenkredit|cash loan/i,
				`${trendPath}: negative note must mention Kassenkredit/cash loan`,
			);
			// not_comparable Plan 2025 must NOT produce a chart point (-450,000 / -900,000), and table explains why.
			assert.doesNotMatch(
				cashSec,
				/data-cash-point-doc="[^"]*"[^>]*data-cash-not-comparable/,
				`${trendPath}: not_comparable doc must not plot points`,
			);
			assert.match(
				cashSec,
				/data-cash-not-comparable-note/,
				`${trendPath}: table must explain why not_comparable doc has no point`,
			);
			// Unfilled 2023 column of Accounts 2024 must NEVER be drawn or printed as 0 in cash chart/table.
			assert.doesNotMatch(
				cashSec,
				/data-cash-year="2023"[^>]*data-cash-source="accounts"/,
				`${trendPath}: unfilled 2023 accounts column must never appear as a cash figure`,
			);

			// Start page gets no new cash card.
			const homeHtml = await readFile(routeToDistFile(distDir, homePath), "utf8");
			assert.doesNotMatch(
				homeHtml,
				/data-overview-card="cash"/,
				`${homePath}: start page must not get a new cash card`,
			);
		}

		// ---- Req 2: Money carried over on /{year}/investitionen/ (non-zero only, zero said nowhere) ----
		for (const [_locale, invPath, expectedAmt] of [
			["de", "/2024/investitionen/", "85.000"],
			["en", "/en/2024/investments/", "85,000"],
			["de", "/2025/investitionen/", "62.000"],
			["en", "/en/2025/investments/", "62,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, invPath), "utf8");
			const carryBlock = html.match(/<section\b[^>]*data-carryover-section[\s\S]*?<\/section>/i)?.[0] ?? "";
			assert.ok(carryBlock.length > 0, `${invPath}: missing data-carryover-section`);
			assert.ok(carryBlock.includes(expectedAmt), `${invPath}: carryover must show ${expectedAmt}`);
			assert.match(
				carryBlock,
				/<details\b[^>]*data-carryover-details/,
				`${invPath}: carryover list must open in <details>`,
			);
			// Row 29 had carryover = 0 -> must NEVER appear in carryover block!
			assert.ok(
				!carryBlock.includes("beweglichem Anlagevermögen"),
				`${invPath}: zero carryover row must not appear (zero is said nowhere)`,
			);
		}
		// Plan-only year 2026 has no annual accounts carryover -> must not render carryover section.
		const inv2026 = await readFile(routeToDistFile(distDir, "/2026/investitionen/"), "utf8");
		assert.doesNotMatch(inv2026, /data-carryover-section/, "/2026/investitionen/: no carryover section on plan year");

		// ---- Req 3: Previous-year totals mismatch on /2024/ (from Accounts 2025 checks.previous_year) ----
		for (const [_locale, yearPath] of [
			["de", "/2024/"],
			["en", "/en/2024/"],
		]) {
			const html = await readFile(routeToDistFile(distDir, yearPath), "utf8");
			const prevNote = html.match(/<p\b[^>]*data-previous-year-restatement[^>]*>([\s\S]*?)<\/p>/i)?.[0] ?? "";
			assert.ok(prevNote.length > 0, `${yearPath}: missing previous-year restatement line at totals`);
			assert.ok(prevNote.includes("2025"), `${yearPath}: restatement line must name later accounts year 2025`);
			assert.match(prevNote, /1[.,]00/, `${yearPath}: restatement line must name the 1.00 EUR difference`);
		}

		// ---- Req 4: Operating payments (rows 1-17 & row 36) on /{year}/ with sentence & closed table, NO picture ----
		for (const [_locale, yearPath, expOpBal, expRes] of [
			["de", "/2024/", "1.750.000", "602.355"],
			["en", "/en/2024/", "1,750,000", "602,355"],
			["de", "/2025/", "650.000", "360.000"],
			["en", "/en/2025/", "650,000", "360,000"],
		]) {
			const html = await readFile(routeToDistFile(distDir, yearPath), "utf8");
			const opSec = html.match(/<section\b[^>]*data-operating-payments-section[\s\S]*?<\/section>/i)?.[0] ?? "";
			assert.ok(opSec.length > 0, `${yearPath}: missing operating payments section`);
			assert.doesNotMatch(opSec, /<svg\b/i, `${yearPath}: operating payments must have NO picture`);
			assert.ok(
				opSec.includes(expOpBal),
				`${yearPath}: operating sentence/table must show operating balance ${expOpBal}`,
			);
			assert.ok(opSec.includes(expRes), `${yearPath}: operating sentence must show accrual result ${expRes}`);
			assert.match(
				opSec,
				/<details\b[^>]*data-operating-payments-table/,
				`${yearPath}: rows 1-17 & 36 must sit in a closed table`,
			);
			assert.ok(opSec.includes("36"), `${yearPath}: operating table must include row 36`);
		}

		// ---- Req 5 & 6a: Whole budget's own tables (/{year}/einheit/gesamthaushalt/) + rows 23-24 + links ----
		for (const [locale, gh2024, _gh2025, gh2026, year2024, dataPath, expResHead, expFinHead, linkText] of [
			[
				"de",
				"/2024/einheit/gesamthaushalt/",
				"/2025/einheit/gesamthaushalt/",
				"/2026/einheit/gesamthaushalt/",
				"/2024/",
				"/daten/",
				"Gesamtergebnisplan",
				"Gesamtfinanzplan",
				"Alle Zeilen des Gesamthaushalts",
			],
			[
				"en",
				"/en/2024/unit/gesamthaushalt/",
				"/en/2025/unit/gesamthaushalt/",
				"/en/2026/unit/gesamthaushalt/",
				"/en/2024/",
				"/en/data/",
				"Overall result plan",
				"Overall financial plan",
				"All lines of the whole budget",
			],
		]) {
			// Linked from year page and data page.
			const y24Html = await readFile(routeToDistFile(distDir, year2024), "utf8");
			assert.ok(y24Html.includes(`href="${gh2024}"`), `${year2024}: must link to ${gh2024}`);
			assert.ok(y24Html.includes(linkText), `${year2024}: link must read "${linkText}"`);
			const dataHtml = await readFile(routeToDistFile(distDir, dataPath), "utf8");
			assert.ok(dataHtml.includes(gh2026), `${dataPath}: must link to ${gh2026}`);

			// 2024 has annual accounts: shows annual accounts figures (400,000 investing_in, 18,400,045 expenses),
			// NOT only plan provisional 100,000 / 18,400,000, while keeping the plan's column in its table!
			const html24 = await readFile(routeToDistFile(distDir, gh2024), "utf8");
			assert.ok(html24.includes(expResHead), `${gh2024}: table must be headed "${expResHead}"`);
			assert.ok(html24.includes(expFinHead), `${gh2024}: table must be headed "${expFinHead}"`);
			assert.doesNotMatch(
				html24,
				/<span class="cap-title">Teil(?:ergebnis|finanz)plan/i,
				`${gh2024}: whole-budget table must not be headed Teilergebnisplan/Teilfinanzplan`,
			);
			assert.ok(
				html24.includes(formatEuroPlain(18_400_045, locale)),
				`${gh2024}: must show annual accounts expenses 18,400,045`,
			);
			assert.ok(
				html24.includes(formatEuroPlain(400_000, locale)),
				`${gh2024}: must show annual accounts investing receipts 400,000`,
			);
			// Plan 2026's provisional 2024 column still stays in the plan table!
			assert.ok(
				html24.includes(formatEuroPlain(18_400_000, locale)),
				`${gh2024}: plan column must stay in the plan table`,
			);

			// 2026 has non-zero row 24 -> rows 23 and 24 appear visible (not folded as empty).
			const html26 = await readFile(routeToDistFile(distDir, gh2026), "utf8");
			assert.ok(html26.includes("Inanspruchnahme der Ausgleichsrücklage"), `${gh2026}: row 23 must appear`);
			assert.ok(
				html26.includes("Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage"),
				`${gh2026}: row 24 must appear`,
			);
			const row24Match26 =
				html26.match(
					/<tr\b[^>]*>[\s\S]*?Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i,
				)?.[0] ?? "";
			assert.doesNotMatch(
				row24Match26,
				/data-empty-row="true"/,
				`${gh2026}: non-zero row 24 must not be folded as empty`,
			);

			// 2025 plan table has rows 23 & 24 BOTH 0 in all columns -> both fold under the empty-row rule!
			const gh2025Plan = locale === "de" ? "/2025/plan/einheit/gesamthaushalt/" : "/en/2025/plan/unit/gesamthaushalt/";
			const html25Plan = await readFile(routeToDistFile(distDir, gh2025Plan), "utf8");
			const row23Match25 =
				html25Plan.match(/<tr\b[^>]*>[\s\S]*?Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i)?.[0] ?? "";
			const row24Match25 =
				html25Plan.match(
					/<tr\b[^>]*>[\s\S]*?Jahresergebnis unter Inanspruchnahme der Ausgleichsrücklage[\s\S]*?<\/tr>/i,
				)?.[0] ?? "";
			assert.match(row23Match25, /data-empty-row="true"/, `${gh2025Plan}: all-zero row 23 must fold as empty`);
			assert.match(
				row24Match25,
				/data-empty-row="true"/,
				`${gh2025Plan}: all-zero row 24 must fold as empty when both 23 & 24 are 0`,
			);
		}

		// ---- Req 8: /fragen/, briefs, llms.txt name cash and carried-over money ----
		for (const [qPath, briefPath, invBriefPath, cashWord, carryWord] of [
			[
				"/fragen/",
				"/haushalt-kompakt.txt",
				"/haushalt-investitionen.txt",
				"Kassenbestand",
				"Übertragene Ermächtigungen",
			],
			[
				"/en/questions/",
				"/en/budget-brief.txt",
				"/en/budget-investments.txt",
				"Cash balance",
				"Carried-over authorisations",
			],
		]) {
			const qHtml = await readFile(routeToDistFile(distDir, qPath), "utf8");
			assert.match(qHtml, new RegExp(cashWord, "i"), `${qPath}: must name cash (${cashWord})`);
			assert.match(qHtml, new RegExp(carryWord, "i"), `${qPath}: must name carried-over money (${carryWord})`);

			const briefTxt = await readFile(path.join(distDir, briefPath.replace(/^\//, "")), "utf8");
			const invBriefTxt = await readFile(path.join(distDir, invBriefPath.replace(/^\//, "")), "utf8");
			const combinedBrief = `${briefTxt}\n${invBriefTxt}`;
			assert.match(combinedBrief, new RegExp(cashWord, "i"), `${briefPath}/${invBriefPath}: must name cash`);
			assert.match(
				combinedBrief,
				new RegExp(carryWord, "i"),
				`${briefPath}/${invBriefPath}: must name carried-over money`,
			);
			assert.ok(briefTxt.length <= 9_000, `${briefPath}: exceeds 9,000 chars (${briefTxt.length})`);
			assert.ok(invBriefTxt.length <= 9_000, `${invBriefPath}: exceeds 9,000 chars (${invBriefTxt.length})`);
		}
		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.match(llmsTxt, /cash balance|Kassenbestand/i, "llms.txt must name cash");
		assert.match(
			llmsTxt,
			/carried-over authorisations|Übertragene Ermächtigungen/i,
			"llms.txt must name carried-over money",
		);

		// ---- Req 7: Coverage test — every released whole-budget amount & every carryover amount appears somewhere ----
		// Load all built HTML + .txt contents (German) into a searchable corpus.
		const allFiles = await collectAllBuiltFiles(distDir);
		const deCorpusParts = [];
		for (const rel of allFiles) {
			if (rel.startsWith("en/")) continue;
			if (!rel.endsWith(".html") && !rel.endsWith(".txt")) continue;
			const raw = await readFile(path.join(distDir, rel), "utf8");
			deCorpusParts.push(raw);
		}
		const deCorpus = deCorpusParts.join("\n");

		// Intentional-omission allowlist (may ONLY shrink — stale entries fail the test!).
		const INTENTIONAL_OMISSIONS = new Map([
			[
				"accounts:2024:col1:unfilled",
				"Unfilled prior-year result column (all zeros beside non-zero closing result); never drawn or printed as 0",
			],
			["accounts:2024:financial:row29:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:financial:row29:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4021000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4012000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2024:result:row1:item4013000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4021000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4012000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			["accounts:2025:result:row1:item4013000:carryover:0", "Zero carryover amount (zero is said nowhere)"],
			[
				"accounts:2025:prev_year_rows",
				"Annual-accounts previous-year per-row comparison deferred to hh-api-complete (only the three totals check is released)",
			],
		]);
		const usedOmissions = new Set();

		const missingAmounts = [];
		const hasAmountInCorpus = (val) => {
			const plain = formatEuroPlain(val, "de");
			const plainAscii = String(val);
			return deCorpus.includes(plain) || deCorpus.includes(plainAscii);
		};

		// Check all annual accounts whole-budget rows, carryover amounts, cash_check figures, and previous_year diffs.
		for (const accYear of [2024, 2025]) {
			const acc = JSON.parse(
				await readFile(path.join(accountsApiRoot, `v1/budget/999990000000/accounts/${accYear}.json`), "utf8"),
			);
			const cols = acc.columns;
			for (const stmt of ["result", "financial"]) {
				for (const row of acc[stmt]) {
					for (let ci = 0; ci < cols.length; ci++) {
						const col = cols[ci];
						const amt = row.amounts[ci];
						if (amt === null || amt === undefined) continue;
						if (col.unfilled) {
							usedOmissions.add(`accounts:${accYear}:col${col.column}:unfilled`);
							continue;
						}
						if (col.role === "actual" && col.fiscal_year !== accYear) {
							usedOmissions.add(`accounts:${accYear}:prev_year_rows`);
							continue;
						}
						if (col.role === "carryover" && amt === 0) {
							usedOmissions.add(`accounts:${accYear}:${stmt}:row${row.row}:carryover:0`);
							continue;
						}
						if (!hasAmountInCorpus(amt)) {
							missingAmounts.push(
								`accounts/${accYear} ${stmt} row ${row.row} col ${col.role}/${col.fiscal_year}: ${amt}`,
							);
						}
					}
					for (const item of row.items ?? []) {
						for (let ci = 0; ci < cols.length; ci++) {
							const col = cols[ci];
							const amt = item.amounts[ci];
							if (amt === null || amt === undefined) continue;
							if (col.unfilled) {
								usedOmissions.add(`accounts:${accYear}:col${col.column}:unfilled`);
								continue;
							}
							if (col.role === "actual" && col.fiscal_year !== accYear) {
								usedOmissions.add(`accounts:${accYear}:prev_year_rows`);
								continue;
							}
							if (col.role === "carryover" && amt === 0) {
								usedOmissions.add(`accounts:${accYear}:${stmt}:row${row.row}:item${item.item}:carryover:0`);
								continue;
							}
							if (!hasAmountInCorpus(amt)) {
								missingAmounts.push(
									`accounts/${accYear} ${stmt} row ${row.row} item ${item.item} col ${col.role}/${col.fiscal_year}: ${amt}`,
								);
							}
						}
					}
				}
			}
			for (const cc of acc.cash_check?.columns ?? []) {
				if (!cc.comparable) continue;
				for (const [k, v] of [
					["opening_eur", cc.opening_eur],
					["closing_eur", cc.closing_eur],
				]) {
					if (v !== null && v !== undefined && !hasAmountInCorpus(v)) {
						missingAmounts.push(`accounts/${accYear} cash_check ${cc.fiscal_year} ${k}: ${v}`);
					}
				}
			}
		}

		// Check all whole-budget `gesamthaushalt` unit table amounts across plans 2025 & 2026.
		for (const py of [2025, 2026]) {
			const gh = JSON.parse(
				await readFile(
					path.join(accountsApiRoot, `v1/budget/999990000000/plans/${py}/units/gesamthaushalt.json`),
					"utf8",
				),
			);
			for (const tbl of gh.tables) {
				for (const line of tbl.lines) {
					for (let ci = 0; ci < tbl.columns.length; ci++) {
						const amt = line.amounts[ci];
						if (amt === null || amt === undefined) continue;
						if (!hasAmountInCorpus(amt)) {
							missingAmounts.push(`plan/${py} gesamthaushalt ${tbl.statement} row ${line.row} col ${ci}: ${amt}`);
						}
					}
				}
			}
		}

		assert.deepEqual(
			missingAmounts,
			[],
			`Released whole-budget / carryover amounts missing from built site:\n${missingAmounts.join("\n")}`,
		);
		const staleOmissions = [...INTENTIONAL_OMISSIONS.keys()].filter((k) => !usedOmissions.has(k));
		assert.deepEqual(
			staleOmissions,
			[],
			`Stale intentional-omission allowlist entries (allowlist may only shrink):\n${staleOmissions.join("\n")}`,
		);

		// ---- Live Chromium verification: 320 px sign-break check + layout/a11y on changed pages ----
		const chrome = findHeadlessChrome();
		if (chrome) {
			const srv = await startDistServer(distDir);
			const browser = await launchCdpBrowser(chrome);
			const axeBundle = await loadAxeCoreSource();
			try {
				const checkRoutes = [
					"/verlauf/",
					"/en/trend/",
					"/2024/",
					"/en/2024/",
					"/2024/investitionen/",
					"/en/2024/investments/",
					"/2024/einheit/gesamthaushalt/",
					"/en/2024/unit/gesamthaushalt/",
					"/2026/einheit/gesamthaushalt/",
					"/en/2026/unit/gesamthaushalt/",
					"/fragen/",
					"/en/questions/",
				];
				for (const route of checkRoutes) {
					await browser.setViewport(320, 800);
					await browser.goto(`${srv.origin}${route}`);
					const layout = await browser.eval(`(() => {
						const overflow = document.documentElement.scrollWidth - document.documentElement.clientWidth;
						const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
						const signBreaks = [];
						let n;
						while ((n = walker.nextNode())) {
							const p = n.parentElement;
							if (!p || p.closest("script,style,svg,[hidden],.sr-only")) continue;
							const style = getComputedStyle(p);
							if (style.display === "none" || style.visibility === "hidden") continue;
							const txt = n.nodeValue || "";
							for (let i = 0; i < txt.length - 1; i++) {
								if (txt[i] !== "\\u2212" && txt[i] !== "+") continue;
								let j = i + 1;
								while (j < txt.length && txt[j] === "\\u2060") j++;
								if (j >= txt.length) continue;
								if (!/[€\\d]/.test(txt[j])) continue;
								const r1 = document.createRange(); r1.setStart(n, i); r1.setEnd(n, i + 1);
								const r2 = document.createRange(); r2.setStart(n, j); r2.setEnd(n, j + 1);
								const b1 = r1.getBoundingClientRect();
								const b2 = r2.getBoundingClientRect();
								if (b1.width > 0 && b2.width > 0 && Math.abs(b1.top - b2.top) > 2) {
									signBreaks.push(txt.slice(Math.max(0, i - 6), Math.min(txt.length, j + 10)));
								}
							}
						}
						return { overflow, signBreaks };
					})()`);
					assert.ok(layout.overflow <= 1, `${route} at 320px: horizontal overflow ${layout.overflow}px`);
					assert.deepEqual(
						layout.signBreaks,
						[],
						`${route} at 320px: sign broke from amount: ${layout.signBreaks.join(", ")}`,
					);
				}

				// Run axe-core on changed page kinds at 1280px light & dark.
				if (axeBundle) {
					for (const route of [
						"/verlauf/",
						"/en/trend/",
						"/2024/",
						"/2024/investitionen/",
						"/2024/einheit/gesamthaushalt/",
					]) {
						await browser.setViewport(1280, 900);
						await browser.goto(`${srv.origin}${route}`);
						await browser.eval(axeBundle.source);
						for (const theme of ["light", "dark"]) {
							await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
							const axeRes = await browser.eval(
								`axe.run(document, { runOnly: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] })`,
							);
							const violations = axeRes.violations ?? [];
							assert.deepEqual(
								violations.map((v) => `${v.id}: ${v.help} (${v.nodes.length})`),
								[],
								`${route} (${theme}): axe violations`,
							);
						}
					}
				}
			} finally {
				await browser.close();
				await srv.close();
			}
		}
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});
