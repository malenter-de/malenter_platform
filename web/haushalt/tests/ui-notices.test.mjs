// End-to-end verification for hh-ui-notices First Half (Requirements 1–8 and ring leftovers):
// - Req 8: at most 15 words of remark before the first figure; at most one line
//   of remark between headline and picture; at most one supplement explanation
//   (`[data-supplement-notice]`) per page across the built fixture.
// - Req 7: printing (`media: "print"`) expands folded notices (`details[data-print-expand]`)
//   and shows the desktop labelled ring (`.ring-svg-desktop`), hiding `.ring-svg-narrow`.
// - Ring leftovers: `/verlauf/aufgabe/` has no spurious spaces around punctuation/brackets,
//   and `/{year}/einnahmen/` at 1280 px has positive spacing above `LevelExplorer`.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { MAX_BRIEF_FILE_CHARS } from "../src/lib/compact-brief.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const fixtureApiRoot = path.join(here, "fixture/api");
const popFixtureApiDir = path.join(here, "fixture/population/api");
const fsFixtureApiDir = path.join(here, "fixture/finanzstatistik/api");
const astroCache = path.join(pkgRoot, ".astro");

async function walkHtmlFiles(dir) {
	const out = [];
	const entries = await readdir(dir, { withFileTypes: true });
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await walkHtmlFiles(full)));
		} else if (entry.name.endsWith(".html")) {
			out.push(full);
		}
	}
	return out;
}

function stripTags(html) {
	return html
		.replace(/<script\b[\s\S]*?<\/script>/gi, " ")
		.replace(/<style\b[\s\S]*?<\/style>/gi, " ")
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&nbsp;", " ")
		.replaceAll("\u00a0", " ")
		.replace(/\s+/g, " ")
		.trim();
}

test("hh-ui-notices Reqs 4, 7, 8 & ring leftovers (built fixture + headless Chrome)", async (t) => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-"));
	const distDir = path.join(tmpBase, "dist");

	try {
		buildSiteToOutDir(fixtureApiRoot, distDir);

		// 1. Req 8 (HTML check across ALL built fixture pages):
		//    - at most ONE [data-supplement-notice] per page (Req 4 & Req 8)
		//    - zero supplement notices inside [data-flow-section], [data-explain-section],
		//      [data-compare-section], or above BudgetTables
		const htmlFiles = await walkHtmlFiles(distDir);
		assert.ok(htmlFiles.length > 100, `expected built fixture HTML pages, found ${htmlFiles.length}`);

		let methodPagesChecked = 0;
		let sourceNoticesChecked = 0;

		for (const filePath of htmlFiles) {
			const rel = `/${path.relative(distDir, filePath).replace(/index\.html$/, "")}`;
			if (rel.includes("/statistik/") || rel.includes("/statistics/")) continue;
			const html = await readFile(filePath, "utf8");
			if (html.includes('http-equiv="refresh"')) continue;

			const suppNotices = [...html.matchAll(/data-supplement-notice\b/g)];
			assert.ok(
				suppNotices.length <= 1,
				`${rel}: expected at most 1 supplement explanation ([data-supplement-notice]), found ${suppNotices.length}`,
			);

			// Check remark words before the first figure inside <main> (Req 8: <= 15 words).
			const mainMatch = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
			if (!mainMatch) continue;
			const mainHtml = mainMatch[1];

			// Check remarks between headline (TotalsStrip) and picture (LevelExplorer / InvestmentsSummary):
			// Req 8 / L6: broad scan counting ALL visible remark blocks (<p>, <details>, <aside>, [role="note"])
			// outside structural controls/leads/links — at most 1 remark line between headline and picture.
			// (Visible remark words before the first figure are verified via a real Chromium DOM walker below — Review 2 M4.)
			const totalsEndMatch = mainHtml.match(/<dl\b[^>]*data-totals-strip[^>]*>[\s\S]*?<\/dl>/i);
			const picStartIdx = mainHtml.search(/data-level-explorer\b|data-investments-summary\b/);
			if (totalsEndMatch && totalsEndMatch.index !== undefined && picStartIdx > totalsEndMatch.index) {
				const between = mainHtml
					.slice(totalsEndMatch.index + totalsEndMatch[0].length, picStartIdx)
					.replace(/<dl\b[^>]*data-lead-compare[^>]*>[\s\S]*?<\/dl>/gi, "")
					.replace(/<fieldset\b[^>]*>[\s\S]*?<\/fieldset>/gi, "")
					.replace(/<div\b[^>]*data-control-bar-wrap[^>]*>[\s\S]*?<\/div>\s*<\/div>/gi, "")
					// Collapse closed <details> bodies so hidden paragraphs inside a folded disclosure are not double-counted.
					.replace(/<details\b([^>]*)>[\s\S]*?<\/details>/gi, "<details$1></details>");
				const structuralBetweenSkip =
					/\b(?:directory-prompt|unit-link-row|key-figure-link|source-jump|share-sentence|unit-picture-intro|unit-picture-empty|lead-compare-corrections|basis-note|control-bar|control-group|topic-backlinks)\b/i;
				const betweenRemarks = [...between.matchAll(/<(p|details|aside|div)\b([^>]*)>/gi)].filter((m) => {
					const tag = m[1].toLowerCase();
					const attrs = m[2];
					if (tag === "div" && !/\brole="note"\b/i.test(attrs)) return false;
					if (structuralBetweenSkip.test(attrs)) return false;
					return true;
				});
				assert.ok(
					betweenRemarks.length <= 1,
					`${rel}: expected at most 1 remark line between headline and picture, found ${betweenRemarks.length}`,
				);
			}

			// Review 2 H1: zero old compact notices anywhere on the site (inside or outside <details>),
			// every [data-correction-disclosure] holds a 4-column <table> with a #page= link,
			// at most 1 disclosure above and 1 below per page, and zero duplicate group_ids.
			assert.doesNotMatch(
				html,
				/\bdata-correction-compact\b/i,
				`${rel}: Review 2 H1 — old data-correction-compact notice must be completely removed`,
			);
			const corrDisclosures = [
				...mainHtml.matchAll(/<details\b([^>]*data-correction-disclosure[^>]*)>([\s\S]*?)<\/details>/gi),
			];
			let aboveCount = 0;
			let belowNonTableCount = 0;
			const belowTableScopes = new Set();
			for (const dm of corrDisclosures) {
				const attrs = dm[1];
				const body = dm[2];
				if (/data-correction-placement="above"/i.test(attrs)) {
					aboveCount += 1;
				} else {
					const scopeMatch = attrs.match(/data-correction-scope="([^"]+)"/i);
					const scope = scopeMatch?.[1] ?? "";
					if (scope.startsWith("unit-table-")) {
						assert.ok(
							!belowTableScopes.has(scope),
							`${rel}: Review 5 L1 — duplicate below disclosure for table scope ${scope}`,
						);
						belowTableScopes.add(scope);
					} else {
						belowNonTableCount += 1;
					}
				}
				assert.match(body, /<table\b/i, `${rel}: Review 2 H1 — every correction disclosure must contain a <table>`);
				assert.match(
					body,
					/#page=\d+/i,
					`${rel}: Review 2 H1 — every correction disclosure table must link to a PDF #page=`,
				);
			}
			assert.ok(aboveCount <= 1, `${rel}: Review 2 H1 — at most 1 correction disclosure above, got ${aboveCount}`);
			assert.ok(
				belowNonTableCount <= 1,
				`${rel}: Review 2 H1 — at most 1 non-table correction disclosure below, got ${belowNonTableCount}`,
			);

			// L2 / H1: each correction cause (group_id) AND each (pageHref, printed, shown) row appears at most once per page.
			const pageGroupIds = [...mainHtml.matchAll(/\bdata-correction-group="([^"]+)"/gi)].map((m) => m[1]);
			assert.equal(
				pageGroupIds.length,
				new Set(pageGroupIds).size,
				`${rel}: Review 2 H1 — duplicate correction group_id on one page: ${pageGroupIds.join(", ")}`,
			);
			const seenCorrRowKeys = new Set();
			for (const dm of corrDisclosures) {
				const body = dm[2];
				for (const trMatch of body.matchAll(/<tr\b[^>]*data-correction-kind="[^"]*"[^>]*>([\s\S]*?)<\/tr>/gi)) {
					const tds = [...trMatch[1].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((m) => m[1]);
					if (tds.length < 4) continue;
					const printed = stripTags(tds[1]);
					const shown = stripTags(tds[2]);
					const pageHref = tds[3].match(/href="([^"]+)"/i)?.[1] ?? stripTags(tds[3]);
					const rowKey = `${pageHref}\0${printed}\0${shown}`;
					assert.ok(
						!seenCorrRowKeys.has(rowKey),
						`${rel}: Review 3 H1 — same corrected row appears twice on one page: ${pageHref} | ${printed} -> ${shown}`,
					);
					seenCorrRowKeys.add(rowKey);
				}
				// Review 3 L2: on EN pages, no lang="de" element inside correction disclosure may hold English catalogue text.
				if (rel.startsWith("/en/")) {
					for (const langDeMatch of body.matchAll(/<(p|span)\b[^>]*\blang="de"[^>]*>([\s\S]*?)<\/\1>/gi)) {
						assert.doesNotMatch(
							stripTags(langDeMatch[2]),
							/This changes the headline figure shown|The rounded headline figure does not change/i,
							`${rel}: Review 3 L2 — English impact suffix must not sit inside lang="de" element`,
						);
					}
				}
			}

			// Req 9 & 15: none of the seven moved Stage 3 sentences appear on any page except /methode/ and /en/method/
			// (and out-of-scope /statistik/, /en/statistics/).
			const isMethodPage = rel === "/methode/" || rel === "/en/method/";
			const isOutOfScope = rel.startsWith("/statistik/") || rel.startsWith("/en/statistics/");
			if (!isMethodPage && !isOutOfScope) {
				const forbiddenStage3 = [
					/Diese Aussagen werden aus den Zeilen/i,
					/These statements are computed from the rows/i,
					/Anteile sind gerundet/i,
					/shares are rounded/i,
					/im Plan an dieser Stelle abgeschnitten/i,
					/cut off at this point in the plan/i,
					/Der Ergebnisplan enthält keine Investitionen/i,
					/The result plan does not include investments/i,
					/Investitionen und Kredite stehen nicht im Ergebnisplan/i,
					/Investments and loans do not stand in the result plan/i,
					/Interne Verrechnungen sind Teil des Ergebnisses und nicht der laufenden Ausgaben/i,
					/Internal charges are part of the result and not of operating expenses/i,
					/frühere Haushaltspläne noch nicht verknüpft, weil/i,
					/Sachbereiche sind über die Jahre noch nicht verknüpft/i,
					/über Haushaltspläne hinweg noch nicht verknüpft/i,
					/lassen sich mit Plan und Vorjahr noch nicht vergleichen, weil/i,
					/Jedes Jahr wird durch die amtliche Einwohnerzahl/i,
					/Each year is divided by the official population/i,
					/data-per-capita-note\b/i,
					/data-population-denominator-note\b/i,
					/data-explain-footnote\b/i,
					/data-bridge-internal-note\b/i,
					/data-bridge-investments-note\b/i,
					/data-investments-explainer\b/i,
				];
				for (const re of forbiddenStage3) {
					assert.doesNotMatch(mainHtml, re, `${rel}: Stage 3 sentence matched ${re} outside /methode/`);
				}
			}

			// L6 / Req 10 built check: every exact-sum detail folds inside a closed, print-expanding <details>.
			for (const sumDetails of mainHtml.matchAll(/<details\b([^>]*data-rank-sum-details[^>]*)>/gi)) {
				assert.doesNotMatch(sumDetails[1], /\bopen\b/i, `${rel}: exact-sum details must start closed`);
				assert.match(sumDetails[1], /\bdata-print-expand\b/i, `${rel}: exact-sum details must expand in print`);
			}

			// Req 9 cell: remove remaining Stage 3 cell sentence from compare tables outside /methode/.
			if (!isMethodPage && !isOutOfScope) {
				assert.doesNotMatch(
					mainHtml,
					/Einheiten sind über Pläne noch nicht verknüpft|units are not yet linked across plans/i,
					`${rel}: Req 9 — Stage 3 unlinked-units cell text belongs only on /methode/#units-across-years`,
				);
			}

			// L5: no broken ").·" punctuation in table captions (e.g. CompareTable supplement tag).
			for (const capMatch of mainHtml.matchAll(/<p\b[^>]*data-table-caption[^>]*>([\s\S]*?)<\/p>/gi)) {
				const capText = stripTags(capMatch[1]);
				assert.doesNotMatch(
					capText,
					/\)\.·|\S·\s*inkl\.|\S·\s*incl\./,
					`${rel}: L5 — broken punctuation before middle dot in table caption: "${capText}"`,
				);
			}

			// Review 2 M1 + Review 3 M2: on the default fixture (no annual accounts), table captions,
			// column headers, <meta name="description"> and decoded data:text/csv headers must not
			// call provisional plan results "tatsächlich" / "actual" / "Ist-Ergebnis".
			const isM1TablePage =
				rel === "/" ||
				rel === "/en/" ||
				rel === "/verlauf/aufgabe/" ||
				rel === "/en/trend/task/" ||
				rel === "/verlauf/aufgabe/area-1/" ||
				rel === "/en/trend/task/area-1/" ||
				rel.startsWith("/2026/thema/") ||
				rel.startsWith("/en/2026/topic/");
			if (isM1TablePage) {
				for (const capMatch of mainHtml.matchAll(/<p\b[^>]*data-table-caption[^>]*>([\s\S]*?)<\/p>/gi)) {
					const capText = stripTags(capMatch[1]);
					assert.doesNotMatch(
						capText,
						/tatsächliche Ergebnisse|\bactual results\b/i,
						`${rel}: Review 2 M1 — provisional table caption must not claim actual results: "${capText}"`,
					);
				}
				for (const thMatch of mainHtml.matchAll(/<th\b[^>]*scope="col"[^>]*>([\s\S]*?)<\/th>/gi)) {
					const thText = stripTags(thMatch[1]);
					assert.doesNotMatch(
						thText,
						/\(Ist,\s*sonst\s*Plan\)|\(actual,\s*else\s*plan\)/i,
						`${rel}: Review 2 M1 — provisional per-capita header must not say (Ist/actual, else plan): "${thText}"`,
					);
				}
			}

			const isMetaExempt =
				isMethodPage ||
				isOutOfScope ||
				rel === "/glossar/" ||
				rel === "/en/glossary/" ||
				rel === "/fragen/" ||
				rel === "/en/questions/" ||
				rel.startsWith("/entwicklung/") ||
				rel.startsWith("/en/development/");
			if (!isMetaExempt) {
				const metaDesc = html.match(/<meta\s+name="description"\s+content="([^"]+)"/i)?.[1] ?? "";
				assert.doesNotMatch(
					metaDesc,
					/tatsächlich|\bactual\b|Ist-Ergebnis/i,
					`${rel}: Review 3 M2 — provisional meta description must not say tatsächlich/actual/Ist-Ergebnis: "${metaDesc}"`,
				);
			}
			if (!isOutOfScope && !rel.startsWith("/entwicklung/") && !rel.startsWith("/en/development/")) {
				for (const csvMatch of html.matchAll(/href="data:text\/csv;charset=utf-8,([^"]+)"/gi)) {
					const csvHeader =
						decodeURIComponent(csvMatch[1])
							.replace(/^\uFEFF/, "")
							.split(/\r?\n/, 1)[0] ?? "";
					assert.doesNotMatch(
						csvHeader,
						/tatsächlich|\bactual\b/i,
						`${rel}: Review 3 M2 — provisional CSV header must not say Tatsächlich/Actual: "${csvHeader}"`,
					);
				}
			}

			// Review 2 live-build polish #1: on /{year}/einnahmen/ and /en/{year}/income/, "Quelle ↓" sits
			// inside .hero-title-row beside <h1> rather than on a standalone ControlBar row.
			if (rel === "/2026/einnahmen/" || rel === "/en/2026/income/") {
				const titleRow = mainHtml.match(/<div\b[^>]*class="[^"]*\bhero-title-row\b[^"]*"[^>]*>([\s\S]*?)<\/div>/i);
				assert.ok(titleRow, `${rel}: live-build polish #1 — expected .hero-title-row wrapping <h1> and Quelle ↓`);
				assert.match(
					titleRow[1],
					/data-source-jump/,
					`${rel}: live-build polish #1 — Quelle ↓ must sit inside .hero-title-row beside <h1>`,
				);
				assert.doesNotMatch(
					mainHtml,
					/class="[^"]*\bcontrol-source-jump\b[^"]*"/,
					`${rel}: live-build polish #1 — ControlBar must not render a separate source-jump row`,
				);
			}

			// Review 2 L2 + Review 3 L3: on EVERY built page (outside glossary/method/statistics/development)
			// carrying "Nachtrag" / "supplement" in visible main content (excluding copyable <pre>/<textarea> prompts),
			// the first occurrence must carry a <Term> popover trigger for "nachtragshaushalt" (or sit in a
			// <summary> whose parent <details> body's first paragraph carries data-term-trigger="nachtragshaushalt").
			const isGlossaryOrExcluded =
				isMethodPage ||
				isOutOfScope ||
				rel === "/glossar/" ||
				rel === "/en/glossary/" ||
				rel.startsWith("/entwicklung/") ||
				rel.startsWith("/en/development/");
			if (!isGlossaryOrExcluded) {
				const isEn = rel.startsWith("/en/");
				const wordRe = isEn ? /\bsupplement(?:ary|s)?\b/i : /\bNachtrag\w*\b/;
				const cleanedForL2 = mainHtml
					.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
					.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
					.replace(/<nav\b[^>]*>[\s\S]*?<\/nav>/gi, "")
					.replace(/<details\b[^>]*class="[^"]*\btrail-details\b[^"]*"[^>]*>[\s\S]*?<\/details>/gi, "")
					.replace(/<h1\b[^>]*>[\s\S]*?<\/h1>/gi, "")
					.replace(/<p\b[^>]*class="[^"]*\beyebrow\b[^"]*"[^>]*>[\s\S]*?<\/p>/gi, "")
					.replace(/<pre\b[^>]*>[\s\S]*?<\/pre>/gi, "")
					.replace(/<textarea\b[^>]*>[\s\S]*?<\/textarea>/gi, "")
					.replace(/<details\b[^>]*class="[^"]*\bterm-notes\b[^"]*"[^>]*>[\s\S]*?<\/details>/gi, "")
					.replace(/<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>/gi, "")
					.replace(/<span\b[^>]*\bclass="sr-only"[^>]*>[\s\S]*?<\/span>/gi, "");

				if (wordRe.test(stripTags(cleanedForL2))) {
					// Strip only <summary> elements whose parent <details> body's FIRST visible paragraph carries
					// data-term-trigger="nachtragshaushalt" (explaining the term immediately when opened).
					const cleanedWithSummaryRule = cleanedForL2.replace(
						/<details\b([^>]*)>([\s\S]*?)<\/details>/gi,
						(fullMatch, attrs, inner) => {
							const sumMatch = inner.match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i);
							if (!sumMatch || !wordRe.test(stripTags(sumMatch[1]))) return fullMatch;
							const afterSummary = inner.slice((sumMatch.index ?? 0) + sumMatch[0].length);
							const firstPara = afterSummary.match(/<p\b[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
							if (/data-term-trigger="nachtragshaushalt"/i.test(firstPara)) {
								return `<details${attrs}>${afterSummary}</details>`;
							}
							return fullMatch;
						},
					);

					const withSentinel = cleanedWithSummaryRule.replace(
						/<button\b[^>]*data-term-trigger="nachtragshaushalt"[^>]*>[\s\S]*?<\/button>/gi,
						" __TERM_NACHTRAG__ ",
					);
					const plainForL2 = stripTags(withSentinel);
					const firstToken = plainForL2.match(
						isEn ? /__TERM_NACHTRAG__|\bsupplement(?:ary|s)?\b/i : /__TERM_NACHTRAG__|\bNachtrag\w*\b/,
					);
					assert.ok(
						firstToken && firstToken[0] === "__TERM_NACHTRAG__",
						`${rel}: Review 3 L3 — first visible Nachtrag/supplement must carry <Term> popover trigger (or be in <summary> whose first body line triggers nachtragshaushalt), got "${firstToken?.[0] ?? "none"}" (context: "${plainForL2.slice(Math.max(0, (firstToken?.index ?? 0) - 40), (firstToken?.index ?? 0) + 60)}")`,
					);
				}
			}

			// Req 14: method pages carry linkable id="..." headings for every moved topic.
			if (isMethodPage) {
				methodPagesChecked += 1;
				for (const secId of [
					"internal-charges",
					"investments-loans",
					"explain",
					"units-across-years",
					"rounding",
					"truncated-labels",
				]) {
					assert.match(
						mainHtml,
						new RegExp(`<section[^>]*id="${secId}"[^>]*data-method-section="${secId}"`),
						`${rel}: method section "${secId}" must have linkable id="${secId}"`,
					);
				}
			}

			// Req 11 & 15: one visible source line per source block, specialist details folded under
			// "Für Fachleute" / "For specialists", and zero raw web addresses in visible running text.
			const sourceBoxMatch = mainHtml.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i);
			if (rel === "/" || rel === "/en/" || rel === "/verlauf/aufgabe/" || rel === "/en/trend/task/") {
				assert.ok(
					sourceBoxMatch,
					`${rel}: L7 — overview/trend source block must render <aside data-source-notice> with closed "Für Fachleute" fold`,
				);
			}
			if (sourceBoxMatch) {
				sourceNoticesChecked += 1;
				const sourceBox = sourceBoxMatch[1];
				const withoutSpecialists = sourceBox.replace(
					/<details\b[^>]*data-source-specialists[^>]*>[\s\S]*?<\/details>/gi,
					"",
				);
				const visibleParas = [...withoutSpecialists.matchAll(/<p\b[^>]*>/gi)];
				assert.equal(
					visibleParas.length,
					1,
					`${rel}: SourceNotice must render exactly 1 visible source line outside "Für Fachleute", got ${visibleParas.length}`,
				);
				assert.match(
					withoutSpecialists,
					/<p\b[^>]*data-source-line\b/i,
					`${rel}: SourceNotice visible line must carry data-source-line`,
				);
				const specFold = sourceBox.match(/<details\b([^>]*data-source-specialists[^>]*)>/i);
				assert.ok(specFold, `${rel}: SourceNotice must carry <details data-source-specialists>`);
				assert.doesNotMatch(specFold[1], /\bopen\b/i, `${rel}: specialist fold must start closed`);
				assert.match(specFold[1], /\bdata-print-expand\b/i, `${rel}: specialist fold must expand in print`);
				if (sourceBox.includes("data-frozen-api-link")) {
					assert.doesNotMatch(
						withoutSpecialists,
						/data-frozen-api-link/i,
						`${rel}: frozen API link must stay inside "Für Fachleute" fold`,
					);
				}
			}

			const isDataOrAiOrStats =
				rel.startsWith("/daten/") ||
				rel.startsWith("/en/data/") ||
				rel.startsWith("/ki-fragen/") ||
				rel.startsWith("/en/ask-ai/") ||
				isOutOfScope;
			if (!isDataOrAiOrStats) {
				const visibleMain = mainHtml
					.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
					.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
					.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "");
				const visibleText = stripTags(visibleMain);
				assert.doesNotMatch(
					visibleText,
					/https?:\/\/\S+|\/v1\/budget\/\S+|\/daten\/[^\s,;)<>]+/i,
					`${rel}: raw web address must not appear in visible running text outside "Für Fachleute"`,
				);
			}

			// Req 5 (H1): on the default fixture (no annual accounts; every 2023 & 2024 result is preliminary_result),
			// no visible budget figure or heading may be labelled "tatsächlich" / "actual" (glossary popovers,
			// term-notes, method/glossary/statistics/development pages, and official-statistics labels excluded).
			const isH1Excluded =
				isMethodPage ||
				isOutOfScope ||
				rel === "/glossar/" ||
				rel === "/en/glossary/" ||
				rel === "/404.html" ||
				rel.startsWith("/entwicklung/") ||
				rel.startsWith("/en/development/");
			if (!isH1Excluded) {
				const visibleForH1 = stripTags(
					mainHtml
						.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
						.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
						.replace(/<details\b[^>]*class="[^"]*\bterm-notes\b[^"]*"[^>]*>[\s\S]*?<\/details>/gi, "")
						.replace(/<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>/gi, "")
						.replace(/<span\b[^>]*\bclass="sr-only"[^>]*>[\s\S]*?<\/span>/gi, ""),
				)
					// Official statistics (Destatis/Statistikamt Nord) are genuine statistical actuals, not preliminary budget-plan results.
					.replace(/\b(?:tatsächlich,\s*amtliche Statistik|actual,\s*official statistics)\b/gi, "");
				assert.doesNotMatch(
					visibleForH1,
					/(?:\b(?:2023|2024)\b[^.?!\n]{0,60}\b(?:tatsächlich\w*|actual\w*)\b|\b(?:tatsächlich\w*|actual\w*)\b[^.?!\n]{0,60}\b(?:2023|2024)\b|Tatsächliche Ergebnisse sind gefüllt|Actual results are filled|\bTatsächliches Ergebnis\b|\bActual result\b|\(tatsächlich\)|\(actual\)|(?:^|[.!?]\s+)(?:Tatsächlich|Actual)\.)/i,
					`${rel}: Req 5 (H1) — preliminary fixture page must not label 2023/2024 budget-plan results as "tatsächlich"/"actual"`,
				);

				// Review 4 L1: every built page showing "vorläufig" / "provisional" visibly in <main>
				// (outside glossary/method/statistics/development/404 and TermNotes) must carry the term trigger.
				const isL1Skip =
					isMethodPage ||
					isOutOfScope ||
					rel === "/glossar/" ||
					rel === "/en/glossary/" ||
					rel.startsWith("/entwicklung/") ||
					rel.startsWith("/en/development/") ||
					rel === "/404.html";
				if (!isL1Skip) {
					const isEnL1 = rel.startsWith("/en/");
					const provMain = mainHtml
						.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
						.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
						.replace(/<details\b[^>]*class="[^"]*\bterm-notes\b[^"]*"[^>]*>[\s\S]*?<\/details>/gi, "")
						.replace(/<span\b[^>]*\bpopover="auto"[^>]*>[\s\S]*?<\/span>/gi, "");
					const provWordRe = isEnL1 ? /\bprovisional\b/i : /\bvorläufig\w*\b/i;
					if (provWordRe.test(stripTags(provMain))) {
						assert.match(
							provMain,
							/data-term-trigger="vorlaeufiges-ergebnis"/,
							`${rel}: Review 4 L1 — page shows "${isEnL1 ? "provisional" : "vorläufig"}" visibly without vorlaeufiges-ergebnis trigger`,
						);
					}
				}
			}

			// Req 12: "Saldo" replaced by "Differenz" across visible DE budget pages (verbatim official PDF rows stay inside <table>).
			const isDeReference =
				rel.startsWith("/en/") ||
				rel === "/methode/" ||
				rel === "/glossar/" ||
				rel.startsWith("/daten/") ||
				isOutOfScope;
			if (!isDeReference) {
				const visibleNoDetails = stripTags(
					mainHtml
						.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, "")
						.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, "")
						.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, "")
						.replace(/<table\b[^>]*>[\s\S]*?<\/table>/gi, ""),
				);
				assert.doesNotMatch(
					visibleNoDetails,
					/\bSaldo\b/,
					`${rel}: visible DE text must use Differenz instead of Saldo`,
				);
			}

			// Req 13 & 15: NO official income name inside the money flow figure ([data-flow-figure]).
			const flowFigMatch = mainHtml.match(/<figure\b[^>]*data-flow-figure[^>]*>([\s\S]*?)<\/figure>/i);
			if (flowFigMatch) {
				const flowText = stripTags(flowFigMatch[1]);
				const forbiddenOfficialIncome = [
					/Steuern und ähnliche Abgaben/i,
					/Zuwendungen und allgemeine Umlagen/i,
					/öffentlich-rechtliche Leistungsentgelte/i,
					/privatrechtliche Leistungsentgelte/i,
					/Kostenerstattungen und Kostenumlagen/i,
					/sonstige ordentliche Erträge/i,
				];
				for (const re of forbiddenOfficialIncome) {
					assert.doesNotMatch(
						flowText,
						re,
						`${rel}: money flow figure must use everyday income names, found official name ${re}`,
					);
				}
			}
			// Review 5 M1: on every page tagged with a supplement (badge, section tag, fold, or source supplements),
			// [data-source-line] visibly names the supplement.
			const isSupplementedPage =
				/\bdata-(?:supplement-tag|section-supplement-tag|supplement-notice|source-supplements)\b/i.test(mainHtml);
			if (isSupplementedPage) {
				const sourceLineMatch = mainHtml.match(/<p\b[^>]*data-source-line[^>]*>([\s\S]*?)<\/p>/i);
				if (sourceLineMatch) {
					const sourceLineText = stripTags(sourceLineMatch[1]);
					assert.match(
						sourceLineText,
						/Nachtrag|supplement/i,
						`${rel}: Review 5 M1 — visible [data-source-line] must name the supplement on a supplemented page (got "${sourceLineText}")`,
					);
				}
			}

			// Review 5 M3: every first cell of .supplement-table tbody tr names a measure or item, never bare "2026 (1.)" / "2026 (1st)".
			for (const tblMatch of mainHtml.matchAll(
				/<table\b[^>]*class="[^"]*\bsupplement-table\b[^"]*"[^>]*>([\s\S]*?)<\/table>/gi,
			)) {
				for (const trMatch of tblMatch[1].matchAll(/<tr\b[^>]*>([\s\S]*?)<\/tr>/gi)) {
					const firstTd = trMatch[1].match(/<td\b[^>]*>([\s\S]*?)<\/td>/i);
					if (!firstTd) continue;
					const firstCell = stripTags(firstTd[1]);
					assert.doesNotMatch(
						firstCell,
						/^\d{4}\s*\(\d+(?:\.|st|nd|rd|th)\)$/i,
						`${rel}: Review 5 M3 — supplement table row must name the measure or item, got "${firstCell}"`,
					);
				}
			}
		}
		assert.equal(methodPagesChecked, 2, "must have verified both /methode/ and /en/method/");
		assert.ok(sourceNoticesChecked >= 100, `expected >= 100 SourceNotice pages checked, got ${sourceNoticesChecked}`);

		// Review 5 M2: DE and EN supplement fold counts match on paired pages, and no page repeats the same total across hero/chart/table.
		const pairedSupplementRoutes = [
			["/", "/en/"],
			["/2026/", "/en/2026/"],
			["/2026/einheit/produktbudget-11101/", "/en/2026/unit/produktbudget-11101/"],
			["/2026/einheit/produktbudget-21101/", "/en/2026/unit/produktbudget-21101/"],
		];
		for (const [deRoute, enRoute] of pairedSupplementRoutes) {
			const countRows = async (route) => {
				const fp = path.join(distDir, route === "/" ? "index.html" : `${route.slice(1)}index.html`);
				const html = await readFile(fp, "utf8");
				const fold = html.match(/<details\b[^>]*data-supplement-notice[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
				const rows = [...fold.matchAll(/<tr\b[^>]*data-supplement-row[^>]*>([\s\S]*?)<\/tr>/gi)].map((m) =>
					[...m[1].matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/gi)].map((td) => stripTags(td[1])),
				);
				const summary = stripTags(fold.match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "");
				return { rows, summary };
			};
			const de = await countRows(deRoute);
			const en = await countRows(enRoute);
			assert.equal(
				de.rows.length,
				en.rows.length,
				`Review 5 M2: DE (${deRoute}: ${de.rows.length}) and EN (${enRoute}: ${en.rows.length}) supplement row counts must match`,
			);
			const deNum = de.summary.match(/:\s*(\d+)\s+Betr/i)?.[1];
			const enNum = en.summary.match(/:\s*(\d+)\s+figure/i)?.[1];
			assert.equal(
				deNum,
				enNum,
				`Review 5 M2: DE ("${de.summary}") and EN ("${en.summary}") summary counts must match`,
			);
		}
		{
			const u11101Html = await readFile(path.join(distDir, "2026/einheit/produktbudget-11101/index.html"), "utf8");
			const u11101Fold =
				u11101Html.match(/<details\b[^>]*data-supplement-notice[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			const exp2800Count = [...u11101Fold.matchAll(/2\.800\.000/g)].length;
			assert.equal(
				exp2800Count,
				1,
				`Review 5 M2: unit 11101 expense total 2.800.000 -> 3.000.000 must appear once in fold, got ${exp2800Count}`,
			);
			const homeHtml = await readFile(path.join(distDir, "index.html"), "utf8");
			const homeFold = homeHtml.match(/<details\b[^>]*data-supplement-notice[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			const exp20400Count = [...homeFold.matchAll(/20\.400\.000/g)].length;
			assert.equal(
				exp20400Count,
				1,
				`Review 5 M2: home expense total 20.400.000 -> 20.000.000 must appear once in fold, got ${exp20400Count}`,
			);
		}

		// Review 5 L2: trend years section heading or table caption carries "inkl. 1. Nachtrag" / "incl. 1st supplement".
		for (const [route, expectedTag] of [
			["/verlauf/", /inkl\.\s+1\.\s+Nachtrag/i],
			["/en/trend/", /incl\.\s+1st\s+supplement/i],
			["/verlauf/aufgabe/area-1/", /inkl\.\s+1\.\s+Nachtrag/i],
			["/en/trend/task/area-1/", /incl\.\s+1st\s+supplement/i],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const heading = stripTags(html.match(/<h2\b[^>]*id="trend-years-heading"[^>]*>([\s\S]*?)<\/h2>/i)?.[1] ?? "");
			const caption = stripTags(html.match(/<p\b[^>]*id="trend-years-table-caption"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.match(
				`${heading} | ${caption}`,
				expectedTag,
				`${route}: Review 5 L2 — trend years heading or caption must carry supplement tag (heading="${heading}", caption="${caption}")`,
			);
		}

		// Review 5 L1: table-only correction (unit 11101 Teilfinanzplan 500,000 -> 50,000) stands directly below
		// its table inside .unit-table-group, not under the hero ring; zero duplicate group_ids.
		for (const [route, wordRe, printedRe, shownRe] of [
			["/2026/einheit/produktbudget-11101/", /berichtigt/i, /500\.000/, /50\.000/],
			["/en/2026/unit/produktbudget-11101/", /corrected/i, /500,000/, /50,000/],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const finTableIdx = html.indexOf('id="table-financial-1"');
			assert.ok(finTableIdx >= 0, `${route}: expected table-financial-1`);
			const afterFin = html.slice(finTableIdx);
			const nextBoundaryIdx = afterFin.search(/class="(?:unit-table-group|source-col)"/i);
			const finSlice = nextBoundaryIdx >= 0 ? afterFin.slice(0, nextBoundaryIdx) : afterFin;
			const finDisc =
				finSlice.match(
					/<details\b[^>]*data-correction-scope="unit-table-financial-1"[^>]*>([\s\S]*?)<\/details>/i,
				)?.[1] ?? "";
			assert.ok(finDisc, `${route}: Review 5 L1 — table-only financial correction must appear below table-financial-1`);
			assert.match(finDisc, wordRe, `${route}: L1 — table-financial-1 disclosure must say berichtigt/corrected`);
			assert.match(finDisc, printedRe, `${route}: L1 — table-financial-1 disclosure must show printed 500,000`);
			assert.match(finDisc, shownRe, `${route}: L1 — table-financial-1 disclosure must show shown 50,000`);
			const heroDisc =
				html.match(/<details\b[^>]*data-correction-scope="unit-hero"[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.doesNotMatch(
				heroDisc,
				printedRe,
				`${route}: L1 — table-only financial correction must not be placed under hero ring`,
			);
		}

		// Review 5 L4: directory shortcut description names provisional results when no annual accounts exist.
		for (const [route, forbiddenRe, expectedRe] of [
			["/2026/verzeichnis/", /tatsächlichen Ergebnissen/i, /vorläufigen Ergebnissen/i],
			["/en/2026/index/", /\bactual results\b/i, /\bprovisional results\b/i],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const mainRaw = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? html;
			const main = stripTags(
				mainRaw
					.replace(/<span\b[^>]*data-term-popover[^>]*>[\s\S]*?<\/span>/gi, "")
					.replace(/<a\b[^>]*data-term-fallback[^>]*>[\s\S]*?<\/a>/gi, ""),
			);
			assert.doesNotMatch(
				main,
				forbiddenRe,
				`${route}: Review 5 L4 — directory must not describe provisional results as actual`,
			);
			assert.match(
				main,
				expectedRe,
				`${route}: Review 5 L4 — directory deviation shortcut must say provisional results`,
			);
		}

		// Req 12 & 13: spot-check supplemented pages explain "Nachtrag"/"supplement" at first appearance via popover
		// and omit bracketed official names from TotalsStrip and Home cards.
		for (const [route, expectedTerm] of [
			["/", "Nachtrag"],
			["/2026/", "Nachtrag"],
			["/en/", "supplement"],
			["/en/2026/", "supplement"],
		]) {
			const html = await readFile(
				path.join(distDir, route === "/" ? "index.html" : `${route.slice(1)}index.html`),
				"utf8",
			);
			assert.match(
				html,
				new RegExp(`<button[^>]*class="term-trigger[^>]*>${expectedTerm}</button>`, "i"),
				`${route}: first appearance of "${expectedTerm}" must open the glossary popover`,
			);
			assert.doesNotMatch(
				html.replace(/<details\b[^>]*>[\s\S]*?<\/details>/gi, ""),
				/\((?:ordentliche Erträge|ordentliche Aufwendungen|ordinary income|ordinary expenses)\)/i,
				`${route}: main path must not place official accounting name in brackets beside everyday name`,
			);
		}

		// Review 4 H1 & L4: every page with supplement changes keeps ONE supplement fold holding ALL changed
		// originals in a grouped 4-column table (Name, Before, Now, Change) with a short non-duplicating summary.
		const expectedSupplementOriginals = [
			["/2026/", ["6.800.000", "10.600.000", "9.925.000", "5.800.000", "6.000.000", "1.100.000", "450.000", "350.000"]],
			[
				"/en/2026/",
				["6,800,000", "10,600,000", "9,925,000", "5,800,000", "6,000,000", "1,100,000", "450,000", "350,000"],
			],
			["/2026/amt/", ["9.925.000", "5.800.000", "1.100.000"]],
			["/2026/aufgabe/area-1/", ["4.650.000", "1.810.000", "900.000"]],
			["/2026/aufgabe/area-2/", ["5.275.000", "3.820.000", "1.050.000"]],
			["/2026/aufgabe/group-1-1/", ["3.200.000", "1.100.000"]],
			["/2026/aufgabe/group-2-1/", ["5.275.000", "3.820.000", "1.050.000"]],
			["/2026/einheit/produktbudget-11101/", ["2.100.000", "700.000", "450.000"]],
			["/2024/einheit/produktbudget-11101/", ["2.100.000", "700.000", "450.000"]],
			["/verlauf/", ["20.400.000", "450.000", "350.000"]],
		];
		for (const [route, originals] of expectedSupplementOriginals) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const folds = [...html.matchAll(/<details\b[^>]*data-supplement-notice[^>]*>([\s\S]*?)<\/details>/gi)];
			assert.equal(folds.length, 1, `${route}: H1 — must render exactly one supplement fold`);
			const foldHtml = folds[0][1];
			assert.match(
				foldHtml,
				/<table\b[^>]*class="[^"]*\bsupplement-table\b[^"]*"[^>]*>/i,
				`${route}: H1 — supplement fold must render a grouped 4-column table`,
			);
			const summaryText = stripTags(foldHtml.match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "");
			const leadText = stripTags(foldHtml.match(/<p\b[^>]*data-supplement-fold-lead[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
			assert.ok(summaryText.length > 0 && leadText.length > 0, `${route}: L4 — expected summary and inner lead`);
			assert.doesNotMatch(
				summaryText,
				/Die Gemeinde hat diesen Plan|The municipality amended this plan/i,
				`${route}: L4 — summary must not repeat the full inner explanation sentence (got "${summaryText}")`,
			);
			const foldText = stripTags(foldHtml);
			for (const orig of originals) {
				assert.ok(
					foldText.includes(orig),
					`${route}: H1 — single supplement fold must preserve original figure ${orig}`,
				);
			}
		}

		// Review 4 M1: when a correction comes from another year's plan than the page's fiscal year,
		// visible disclosure text outside <caption class="sr-only"> must name that plan.
		for (const [route, expectedPlanLabel] of [
			["/2024/amt/", "Haushaltsplan 2026"],
			["/en/2024/department/", "Budget plan 2026"],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const disc = html.match(/<details\b[^>]*data-correction-disclosure[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.ok(disc.length > 0, `${route}: M1 — expected correction disclosure`);
			const visibleWithoutCaption = stripTags(disc.replace(/<caption\b[^>]*>[\s\S]*?<\/caption>/gi, ""));
			assert.ok(
				visibleWithoutCaption.includes(expectedPlanLabel),
				`${route}: Review 4 M1 — correction from another year's plan must visibly name "${expectedPlanLabel}" outside <caption> (got: "${visibleWithoutCaption.slice(0, 220)}")`,
			);
		}

		// A correction that leaves every total alone (measures: []) still changes a figure these pages
		// show, here the internal charges: the line stands on every page above the unit, once.
		for (const [route, word] of [
			["/2026/", "berichtigt"],
			["/en/2026/", "corrected"],
			["/2026/aufgabe/area-1/", "berichtigt"],
			["/en/2026/task/area-1/", "corrected"],
			["/2026/aufgabe/group-1-1/", "berichtigt"],
			["/2026/amt/", "berichtigt"],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const lines = [...html.matchAll(/<details\b[^>]*data-correction-disclosure[^>]*>([\s\S]*?)<\/details>/gi)].filter(
				(m) => /#page=38\b/.test(m[1]),
			);
			assert.equal(lines.length, 1, `${route}: the internal charge printed as -300 EUR must be named once`);
			assert.ok(stripTags(lines[0][1]).includes(word), `${route}: the line must say "${word}"`);
		}

		// Review 4 L2: no nested brackets ((...)) in .bar-sub or .directory-lead on provisional pages.
		for (const route of ["/2024/plan/", "/en/2024/plan/", "/2023/verzeichnis/", "/en/2023/index/"]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const subTexts = [
				...html.matchAll(/<p\b[^>]*class="[^"]*\b(?:bar-sub|directory-lead)\b[^"]*"[^>]*>([\s\S]*?)<\/p>/gi),
			].map((m) => stripTags(m[1]));
			for (const txt of subTexts) {
				assert.doesNotMatch(
					txt,
					/\([^()]*\([^()]*\)[^()]*\)/,
					`${route}: Review 4 L2 — must not render nested brackets: "${txt}"`,
				);
			}
		}

		// 2. Verify /verlauf/ has no spurious spacing around punctuation or brackets in raw HTML.
		for (const route of ["/verlauf/", "/en/trend/"]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			const leadRaw = mainHtml.match(/<p\b[^>]*data-trend-lead[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.doesNotMatch(
				leadRaw,
				/<\/strong>\s+\./,
				`${route}: lead must not emit whitespace between </strong> and '.'`,
			);
			assert.doesNotMatch(leadRaw, /<\/span>\s+\./, `${route}: lead must not emit whitespace between </span> and '.'`);
			assert.doesNotMatch(leadRaw, /\(\s+<span\b/, `${route}: lead must not emit whitespace after '('`);
		}

		// Review 2 M1 + Review 3 M2: assistant text files (briefs + llms.txt) must not call provisional years "actual".
		for (const txtRel of ["haushalt-kompakt.txt", "en/budget-brief.txt"]) {
			const txtContent = await readFile(path.join(distDir, txtRel), "utf8");
			assert.doesNotMatch(
				txtContent,
				/Ist\s*=\s*tatsächlich|\bactual\s*=\s*actual\b/i,
				`${txtRel}: Review 2 M1 — provisional brief legend must not claim Ist = tatsächlich / actual = actual`,
			);
		}
		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		assert.doesNotMatch(
			llmsTxt,
			/\b202[34]\s*\(actual\)/i,
			`llms.txt: Review 3 M2 — provisional years 2023/2024 must not be labelled "(actual)"`,
		);

		// 3. Headless Chrome checks: Req 7 (print expansion + desktop ring in print), 1280 px income gap,
		//    Review 2 M2/M4/L3, Review 4 L2/L5/L6, and live-build 375 px tile-link gap.
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			t.skip("Chromium not installed in this environment");
			return;
		}
		{
			const server = await startDistServer(distDir);
			const browser = await launchCdpBrowser(chromeBin);
			try {
				// 3a. Income page at 1280 px: positive gap in .picture-section .section-stack.
				await browser.setViewport(1280, 900);
				await browser.goto(`${server.origin}/2026/einnahmen/`);
				await browser.waitForFonts();
				const incomeMetrics = await browser.eval(`(() => {
					const stack = document.querySelector(".picture-section .section-stack");
					const cs = stack ? getComputedStyle(stack) : null;
					const ring = document.querySelector("[data-level-explorer]");
					const ringTop = ring ? ring.getBoundingClientRect().top : null;
					const suppCount = document.querySelectorAll("[data-supplement-notice]").length;
					return {
						display: cs?.display ?? null,
						rowGap: cs ? parseFloat(cs.rowGap) : 0,
						ringTop,
						suppCount,
					};
				})()`);
				assert.equal(incomeMetrics.display, "grid", "/2026/einnahmen/: .section-stack must use display: grid");
				assert.ok(incomeMetrics.rowGap > 0, `/2026/einnahmen/: expected positive rowGap, got ${incomeMetrics.rowGap}`);
				assert.ok(
					incomeMetrics.suppCount <= 1,
					`/2026/einnahmen/: expected <= 1 supplement notice, got ${incomeMetrics.suppCount}`,
				);

				// 3a2. /verlauf/ visible innerText has no spurious " ." or "( " around amounts or terms.
				await browser.goto(`${server.origin}/verlauf/`);
				await browser.waitForFonts();
				const trendText = await browser.eval(`(() => {
					const visibleText = (root) => {
						if (!root) return "";
						const clone = root.cloneNode(true);
						for (const el of clone.querySelectorAll(".sr-only, [popover], .term-fallback-link")) el.remove();
						return clone.textContent.replace(/[\\r\\n\\t]+/g, " ").replace(/ {2,}/g, " ").trim();
					};
					return {
						lead: visibleText(document.querySelector("[data-trend-lead]")),
						table: visibleText(document.querySelector("[data-trend-years-table]")),
					};
				})()`);
				assert.doesNotMatch(
					trendText.lead,
					/\s\./,
					`/verlauf/aufgabe/ visible lead must not have " .": ${trendText.lead}`,
				);
				assert.doesNotMatch(
					trendText.lead,
					/\s:/,
					`/verlauf/aufgabe/ visible lead must not have " :": ${trendText.lead}`,
				);
				assert.doesNotMatch(
					trendText.table,
					/\(\s/,
					`/verlauf/aufgabe/ visible table must not have "( ": ${trendText.table}`,
				);

				// 3a-ii. M4 & Review 2 M2 touch-target + narrow-screen stacked table check (normal + WCAG 1.4.12 text spacing).
				for (const vp of [320, 375, 1280]) {
					await browser.setViewport(vp, 900);
					for (const unitRoute of ["/2026/einheit/produktbudget-11101/", "/2026/einheit/produktbudget-11201/"]) {
						await browser.goto(`${server.origin}${unitRoute}`);
						await browser.waitForFonts();
						const inspectOpened = async (withTextSpacing) => {
							return browser.eval(`(() => {
								let spacingStyle = document.getElementById("__wcag_spacing_test");
								if (${withTextSpacing ? "true" : "false"}) {
									if (!spacingStyle) {
										spacingStyle = document.createElement("style");
										spacingStyle.id = "__wcag_spacing_test";
										spacingStyle.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
										document.head.appendChild(spacingStyle);
									}
								} else if (spacingStyle) {
									spacingStyle.remove();
								}
								const details = [...document.querySelectorAll("main details[data-correction-disclosure]")];
								for (const d of details) d.open = true;
								const badLinks = [];
								const clippedTables = [];
								for (const d of details) {
									for (const a of d.querySelectorAll("a.correction-link")) {
										const rect = a.getBoundingClientRect();
										if (rect.height < 43.5) {
											badLinks.push({ text: a.textContent?.trim(), height: Math.round(rect.height * 10) / 10 });
										}
									}
									for (const wrap of d.querySelectorAll(".correction-table-wrap")) {
										const wr = wrap.getBoundingClientRect();
										const overflow = Math.round(wrap.scrollWidth - wrap.clientWidth);
										const cellsOut = [...wrap.querySelectorAll("td, a.correction-link")].filter(
											(el) => el.getBoundingClientRect().right > wr.right + 1.5,
										).length;
										if (overflow > 1 || cellsOut > 0) {
											clippedTables.push({ overflow, cellsOut });
										}
									}
								}
								return { badLinks, clippedTables };
							})()`);
						};
						const normalRes = await inspectOpened(false);
						assert.deepEqual(
							normalRes.badLinks,
							[],
							`M4 (${vp}px ${unitRoute}): links inside opened correction disclosures must be >= 44 px tall: ${JSON.stringify(normalRes.badLinks)}`,
						);
						if (vp <= 375) {
							assert.deepEqual(
								normalRes.clippedTables,
								[],
								`Review 2 M2 (${vp}px ${unitRoute}): correction table must stack cleanly with zero horizontal clipping: ${JSON.stringify(normalRes.clippedTables)}`,
							);
							const spacingRes = await inspectOpened(true);
							assert.deepEqual(
								spacingRes.clippedTables,
								[],
								`Review 2 M2 (${vp}px WCAG 1.4.12 ${unitRoute}): correction table must not clip under text spacing: ${JSON.stringify(spacingRes.clippedTables)}`,
							);
						}
					}
				}
				await browser.setViewport(1280, 900);

				// 3a-iii. Review 2 M4: real DOM walker in Chromium counting visible remark words before the first figure
				// across every page kind, plus a self-check proving a nested wrapped 25-word remark is caught.
				await browser.setViewport(1280, 900);
				const domRemarkWalkerFn = `function countRemarkWordsBeforeFirstFigure() {
					const main = document.querySelector("main");
					if (!main) return 0;
					const firstFig = main.querySelector(
						"[data-totals-strip], [data-headline-figure], [data-trend-lead], [data-level-explorer], [data-years-chart], [data-investments-summary]"
					);
					if (!firstFig) return 0;
					const skipSelector = [
						"nav", "h1", "h2", "h3", "h4", "h5", "h6", "script", "style",
						"[popover]", ".sr-only",
						".eyebrow", "[data-page-trails]", "[data-source-jump]", ".source-jump-row",
						".home-toolbar", "[data-control-bar-wrap]", ".subtitle",
						".questions-intro", ".ask-ai-way", ".data-lead", ".method-lead", ".glossary-lead",
						".hero-lead", ".dir-lead", ".topic-explainer", ".trend-dev-banner"
					].join(", ");
					const isHiddenByDetails = (el) => {
						let cur = el;
						while (cur && cur !== main) {
							const parent = cur.parentElement;
							if (parent && parent.tagName === "DETAILS" && !parent.open && cur.tagName !== "SUMMARY") {
								return true;
							}
							cur = parent;
						}
						return false;
					};
					const walker = document.createTreeWalker(main, NodeFilter.SHOW_TEXT);
					let words = 0;
					let node;
					while ((node = walker.nextNode())) {
						if (node.compareDocumentPosition(firstFig) & Node.DOCUMENT_POSITION_PRECEDING) break;
						if (firstFig.contains(node)) break;
						const el = node.parentElement;
						if (!el) continue;
						if (el.closest(skipSelector)) continue;
						if (isHiddenByDetails(el)) continue;
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") continue;
						const rect = el.getBoundingClientRect();
						if (rect.width === 0 && rect.height === 0) continue;
						const text = (node.nodeValue || "").trim();
						if (!text) continue;
						words += text.split(/\\s+/).filter(Boolean).length;
					}
					return words;
				}`;

				for (const vpWidth of [1280, 375]) {
					await browser.setViewport(vpWidth, 900);
					for (const route of [
						"/",
						"/en/",
						"/2026/",
						"/en/2026/",
						"/2024/",
						"/2024/plan/",
						"/2026/einheit/produktbudget-11101/",
						"/2026/einnahmen/",
						"/2026/investitionen/",
						"/verlauf/",
					]) {
						await browser.goto(`${server.origin}${route}`);
						await browser.waitForFonts();
						const remarkWords = await browser.eval(
							`(() => { ${domRemarkWalkerFn}; return countRemarkWordsBeforeFirstFigure(); })()`,
						);
						assert.ok(
							remarkWords <= 15,
							`${route} (${vpWidth}px): Review 2 M4 / Review 4 L6 — DOM walker counted ${remarkWords} visible remark words before first figure (max 15)`,
						);
					}
				}
				await browser.setViewport(1280, 900);

				// M4 self-check: injecting a deeply nested 25-word remark before the first figure MUST be caught by the walker.
				await browser.goto(`${server.origin}/2026/`);
				await browser.waitForFonts();
				const selfCheckWords = await browser.eval(`(() => {
					${domRemarkWalkerFn}
					const firstFig = document.querySelector("main [data-totals-strip]");
					const outer = document.createElement("div");
					outer.className = "wrap";
					const inner = document.createElement("div");
					inner.className = "box";
					const p = document.createElement("p");
					p.className = "supplement-lead";
					p.textContent = "Dies ist ein kuenstlich eingefuegter langer Hinweistext mit fuenfundzwanzig sichtbaren Woertern der tief in zwei verschachtelten Containern direkt vor der ersten Zahl auf dieser Seite steht.";
					inner.appendChild(p);
					outer.appendChild(inner);
					firstFig.parentElement.insertBefore(outer, firstFig);
					return countRemarkWordsBeforeFirstFigure();
				})()`);
				assert.ok(
					selfCheckWords >= 25,
					`Review 2 M4 self-check: nested 25-word remark before first figure must be caught by DOM walker (got ${selfCheckWords})`,
				);

				// Review 4 L2 & live-build 375 px polish:
				// (a) On /2024/plan/ at 375 px, year ("2023") and its amount stay on the same line inside .bar-sub.
				// (b) On /2026/ and /2024/plan/ at 375 px, [data-key-figure-links] keeps a positive gap below [data-totals-strip].
				await browser.setViewport(375, 900);
				await browser.goto(`${server.origin}/2024/plan/`);
				await browser.waitForFonts();
				const barSubBreaks = await browser.eval(`(() => {
					const broken = [];
					for (const p of document.querySelectorAll("p.bar-sub")) {
						const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
						const nodes = [];
						let n = walker.nextNode();
						while (n) { nodes.push(n); n = walker.nextNode(); }
						for (const tn of nodes) {
							const text = tn.textContent || "";
							const m = text.match(/2023[^·]*€/);
							if (!m || m.index === undefined) continue;
							const rStart = document.createRange();
							rStart.setStart(tn, m.index);
							rStart.setEnd(tn, m.index + 4);
							const rEnd = document.createRange();
							rEnd.setStart(tn, m.index + m[0].length - 1);
							rEnd.setEnd(tn, m.index + m[0].length);
							const rectA = rStart.getBoundingClientRect();
							const rectB = rEnd.getBoundingClientRect();
							if (Math.abs(rectA.top - rectB.top) >= 4) {
								broken.push({ text: m[0], topA: Math.round(rectA.top), topB: Math.round(rectB.top) });
							}
						}
					}
					return broken;
				})()`);
				assert.deepEqual(
					barSubBreaks,
					[],
					`/2024/plan/ (375px): Review 4 L2 — year and amount in .bar-sub must stay on the same line: ${JSON.stringify(barSubBreaks)}`,
				);

				for (const route of ["/2026/", "/2024/plan/"]) {
					await browser.goto(`${server.origin}${route}`);
					await browser.waitForFonts();
					const tileGap = await browser.eval(`(() => {
						const strip = document.querySelector("[data-totals-strip]");
						const links = document.querySelector("[data-key-figure-links]");
						if (!strip || !links) return null;
						return Math.round((links.getBoundingClientRect().top - strip.getBoundingClientRect().bottom) * 10) / 10;
					})()`);
					if (tileGap !== null) {
						assert.ok(
							tileGap >= 4,
							`${route} (375px): live-build polish — key-figure links must not touch tiles above (gap=${tileGap}px)`,
						);
					}
				}

				// Review 4 H1 & L4 (375 px & 320 px): supplement fold summary <= 2 lines at 375 px and
				// opened supplement-table stacks cleanly without horizontal overflow at 320 px and 375 px.
				for (const vpWidth of [375, 320]) {
					await browser.setViewport(vpWidth, 900);
					for (const route of ["/2026/", "/en/2026/", "/2026/einheit/produktbudget-11101/"]) {
						await browser.goto(`${server.origin}${route}`);
						await browser.waitForFonts();
						const suppCheck = await browser.eval(`(() => {
							const d = document.querySelector("main details[data-supplement-notice]");
							if (!d) return { missing: true };
							const sum = d.querySelector("summary");
							const sumRect = sum.getBoundingClientRect();
							const sumStyle = getComputedStyle(sum);
							const lh = parseFloat(sumStyle.lineHeight) || parseFloat(sumStyle.fontSize) * 1.4;
							const padV = (parseFloat(sumStyle.paddingTop) || 0) + (parseFloat(sumStyle.paddingBottom) || 0);
							const textLines = Math.max(1, Math.round((sumRect.height - padV) / lh));
							d.open = true;
							const table = d.querySelector("table.supplement-table");
							const sw = document.documentElement.scrollWidth;
							const cw = document.documentElement.clientWidth;
							return { missing: false, textLines, hasTable: Boolean(table), sw, cw };
						})()`);
						assert.equal(suppCheck.missing, false, `${route} (${vpWidth}px): expected supplement disclosure`);
						assert.equal(suppCheck.hasTable, true, `${route} (${vpWidth}px): H1 — expected .supplement-table`);
						assert.ok(
							suppCheck.sw <= suppCheck.cw,
							`${route} (${vpWidth}px): H1 — opened supplement table must not overflow (${suppCheck.sw} > ${suppCheck.cw})`,
						);
						if (vpWidth === 375) {
							assert.ok(
								suppCheck.textLines <= 2,
								`${route} (375px): L4 — supplement summary must be at most 2 lines (got ${suppCheck.textLines})`,
							);
						}
					}
				}

				// 3a-iv. Review 2 L3: at 320 px with WCAG 1.4.12 text spacing, every link inside opened
				// [data-source-specialists] ("Für Fachleute") on / and /verlauf/aufgabe/ must be >= 44 px tall.
				await browser.setViewport(320, 900);
				for (const route of ["/", "/en/", "/verlauf/", "/en/trend/"]) {
					await browser.goto(`${server.origin}${route}`);
					await browser.waitForFonts();
					const badSpecLinks = await browser.eval(`(() => {
						const style = document.createElement("style");
						style.textContent = "* { line-height: 1.5 !important; letter-spacing: 0.12em !important; word-spacing: 0.16em !important; } p { margin-bottom: 2em !important; }";
						document.head.appendChild(style);
						const spec = document.querySelector("main details[data-source-specialists]");
						if (!spec) return [{ text: "MISSING", height: 0 }];
						spec.open = true;
						const bad = [];
						for (const a of spec.querySelectorAll("a")) {
							const r = a.getBoundingClientRect();
							if (r.height < 43.5) {
								bad.push({ text: a.textContent?.trim(), height: Math.round(r.height * 10) / 10 });
							}
						}
						return bad;
					})()`);
					assert.deepEqual(
						badSpecLinks,
						[],
						`${route}: Review 2 L3 (320px WCAG 1.4.12) — links inside Für Fachleute must be >= 44 px tall: ${JSON.stringify(badSpecLinks)}`,
					);
				}

				// 3b. Review 3 M3 print check (Req 7 & ring print): verify checkVisibility() is FALSE in screen
				// media for closed <details> and TRUE in print media (cannot pass vacuously like getBoundingClientRect).
				await browser.setViewport(1280, 900);
				await browser.goto(`${server.origin}/2026/`);
				await browser.waitForFonts();
				const screen2026Hidden = await browser.eval(`(() => {
					const printDetails = [...document.querySelectorAll("main details[data-print-expand]:not([open])")];
					return printDetails.map((d) => {
						const body = d.querySelector(":scope > :not(summary)");
						return body ? body.checkVisibility() : false;
					});
				})()`);
				assert.ok(screen2026Hidden.length > 0, "/2026/ screen: expected closed data-print-expand disclosures");
				assert.ok(
					screen2026Hidden.every((v) => v === false),
					`/2026/ screen: closed <details> bodies must report checkVisibility() === false: ${JSON.stringify(screen2026Hidden)}`,
				);

				await browser.send("Emulation.setEmulatedMedia", { media: "print" });
				const print2026 = await browser.eval(`(() => {
					const desktopSvg = document.querySelector(".ring-svg-desktop");
					const narrowSvg = document.querySelector(".ring-svg-narrow");
					const desktopDisplay = desktopSvg ? getComputedStyle(desktopSvg).display : null;
					const narrowDisplay = narrowSvg ? getComputedStyle(narrowSvg).display : null;
					const truncatedWithoutNum = [];
					for (const lbl of document.querySelectorAll(".ring-svg-desktop .ring-label-full")) {
						const txt = (lbl.textContent || "").replace(/\\s+/g, " ").trim();
						if (!txt.includes("…")) continue;
						const numSpan = lbl.querySelector(".ring-label-print-num");
						const numVisible = numSpan && getComputedStyle(numSpan).display !== "none" && /\\d/.test(numSpan.textContent || "");
						if (!numVisible) truncatedWithoutNum.push(txt);
					}
					const printDetails = [...document.querySelectorAll("main details[data-print-expand]")];
					const expanded = printDetails.map((d) => {
						const body = d.querySelector(":scope > :not(summary)");
						return {
							attr: d.hasAttribute("data-supplement-notice")
								? "supplement"
								: d.hasAttribute("data-correction-disclosure")
									? "correction"
									: "other",
							visible: body ? body.checkVisibility() : false,
						};
					});
					return { desktopDisplay, narrowDisplay, expanded, truncatedWithoutNum };
				})()`);
				assert.notEqual(print2026.desktopDisplay, "none", "/2026/ print: desktop labelled ring must be visible");
				assert.equal(print2026.narrowDisplay, "none", "/2026/ print: narrow percentages-only ring must be hidden");
				assert.deepEqual(
					print2026.truncatedWithoutNum,
					[],
					`/2026/ print: Review 4 L5 — truncated ring labels must carry their list number in print: ${JSON.stringify(print2026.truncatedWithoutNum)}`,
				);
				assert.ok(print2026.expanded.length > 0, "/2026/ print: must have data-print-expand disclosures");
				for (const item of print2026.expanded) {
					assert.equal(
						item.visible,
						true,
						`/2026/ print: folded ${item.attr} disclosure must pass checkVisibility() in print`,
					);
				}

				await browser.goto(`${server.origin}/2026/einheit/produktbudget-11101/`);
				await browser.waitForFonts();
				const printUnit = await browser.eval(`(() => {
					const corrDetails = [...document.querySelectorAll("main details[data-correction-disclosure]")];
					return corrDetails.map((d) => {
						const body = d.querySelector(":scope > :not(summary)");
						const tbl = d.querySelector("table");
						return {
							scope: d.getAttribute("data-correction-scope"),
							bodyVisible: body ? body.checkVisibility() : false,
							tableVisible: tbl ? tbl.checkVisibility() : false,
						};
					});
				})()`);
				assert.ok(
					printUnit.length >= 1 && printUnit.length <= 2,
					"/2026/einheit/produktbudget-11101/ print: expected 1–2 unified correction disclosures",
				);
				for (const item of printUnit) {
					assert.equal(
						item.bodyVisible,
						true,
						`/2026/einheit/produktbudget-11101/ print: ${item.scope} body must pass checkVisibility() in print`,
					);
					assert.equal(
						item.tableVisible,
						true,
						`/2026/einheit/produktbudget-11101/ print: ${item.scope} correction table must pass checkVisibility() in print`,
					);
				}
			} finally {
				await browser.close();
				await server.close();
			}
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 2 H1 & M3 (built fixture copy): shared cause across two tables and two years renders once, and trend page places short-form-changing cause above chart", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-r2-h1-m3-"));
	try {
		const apiDir = path.join(tmpBase, "api");
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const ars = "999990000000";
		const caveatsPath = path.join(apiDir, `v1/budget/${ars}/caveats.json`);
		const caveats = JSON.parse(await readFile(caveatsPath, "utf8"));

		// 1. H1 multi-table cause: give unit 11101's result (p. 38) and financial (p. 13) corrections the same group_id.
		const doc2026 = caveats.documents.find((d) => d.plan_year === 2026);
		const plan2026 = caveats.plans.find((p) => p.plan_year === 2026);
		const unit11101 = plan2026.units.find((u) => u.slug === "produktbudget-11101");
		const sharedUnitGid = "shared-unit-cause-11101";
		for (const tbl of unit11101.tables) {
			for (const c of tbl.corrections) c.group_id = sharedUnitGid;
		}
		for (const col of unit11101.columns) {
			for (const c of col.result_corrections ?? []) c.group_id = sharedUnitGid;
			for (const c of col.financial_corrections ?? []) c.group_id = sharedUnitGid;
		}
		doc2026.groups.push({
			id: sharedUnitGid,
			title_de: "Gemeinsamer Druckfehler in Ergebnis- und Finanzplan",
			title_en: "Shared printing error in result and financial plan",
			reason_de: "Derselbe Druckfehler betrifft Ergebnis- und Finanzplan dieser Einheit.",
			reason_en: "The same printing error affects both result and financial plan of this unit.",
		});

		// 2. H1 multi-year cause + M3 trend above-placement: give root series 2024 and 2026 a shared group_id
		//    with any_short_form_changed: true on 2026 (the latest plan year named in [data-trend-lead]).
		const sharedTrendGid = "shared-trend-cause-2024-2026";
		const sampleCorr = unit11101.tables[0].corrections[0];
		const trendCorr2024 = { ...sampleCorr, group_id: sharedTrendGid, fiscal_year: 2024, page: 38 };
		const trendCorr2026 = { ...sampleCorr, group_id: sharedTrendGid, fiscal_year: 2026, page: 39 };
		doc2026.groups.push({
			id: sharedTrendGid,
			title_de: "Mehrjähriger Druckfehler",
			title_en: "Multi-year printing error",
			reason_de: "Derselbe Fehler betrifft die Ausgaben 2024 und 2026.",
			reason_en: "The same error affects expenses in 2024 and 2026.",
		});
		const rootSeries = caveats.series.find((s) => s.id === "root");
		const pt2024 = rootSeries.years.find((y) => y.fiscal_year === 2024).actual;
		const pt2026 = rootSeries.years.find((y) => y.fiscal_year === 2026).planned;
		pt2024.total_changing_corrections = [trendCorr2024];
		pt2024.group_ids = [sharedTrendGid];
		pt2024.measures = [
			{
				measure: "expenses",
				printed_eur: 18450000,
				shown_eur: 18400000,
				diff_eur: -50000,
				changes_short_form: false,
				group_ids: [sharedTrendGid],
			},
		];
		pt2026.total_changing_corrections = [trendCorr2026];
		pt2026.group_ids = [sharedTrendGid];
		pt2026.any_short_form_changed = true;
		pt2026.measures = [
			{
				measure: "expenses",
				printed_eur: 20500000,
				shown_eur: 20000000,
				diff_eur: -500000,
				changes_short_form: true,
				group_ids: [sharedTrendGid],
			},
		];

		await writeFile(caveatsPath, JSON.stringify(caveats), "utf8");
		const distDir = path.join(tmpBase, "dist");
		buildSiteToOutDir(apiDir, distDir);

		// Unit 11101: shared-unit-cause-11101 appears ONCE in ONE disclosure whose table holds BOTH #page=38 and #page=13.
		for (const route of ["/2026/einheit/produktbudget-11101/", "/en/2026/unit/produktbudget-11101/"]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const groups = [...html.matchAll(new RegExp(`data-correction-group="${sharedUnitGid}"`, "g"))];
			assert.equal(groups.length, 1, `${route}: H1 — shared two-table cause must appear exactly once`);
			const disc = html.match(/<details\b[^>]*data-correction-disclosure[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			assert.ok(
				disc.includes("#page=38") && disc.includes("#page=13"),
				`${route}: H1 — single disclosure table must hold rows from both tables (#page=38 and #page=13)`,
			);
		}

		// Trend root: shared-trend-cause appears ONCE (not twice for 2024 & 2026), placed ABOVE chart (M3).
		for (const route of ["/verlauf/", "/en/trend/"]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const groups = [...html.matchAll(new RegExp(`data-correction-group="${sharedTrendGid}"`, "g"))];
			assert.equal(groups.length, 1, `${route}: H1 — shared multi-year cause must appear once on trend page`);
			const aboveDisc = html.match(
				/<details\b[^>]*data-correction-disclosure[^>]*data-correction-placement="above"[^>]*>([\s\S]*?)<\/details>/i,
			);
			assert.ok(aboveDisc, `${route}: M3 — short-form-changing trend cause must be placed above`);
			assert.ok(
				aboveDisc[1].includes("#page=38") && aboveDisc[1].includes("#page=39"),
				`${route}: H1 — merged multi-year trend disclosure must hold rows from both years (#page=38 and #page=39)`,
			);
			const leadIdx = html.indexOf("data-trend-lead");
			const discIdx = html.indexOf('data-correction-placement="above"');
			const chartIdx = html.indexOf("data-years-chart");
			assert.ok(
				leadIdx > 0 && discIdx > leadIdx && discIdx < chartIdx,
				`${route}: M3 — above disclosure must sit after data-trend-lead and before data-years-chart`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 3 M1 (built fixture copy): start page places card headline-changing disclosure in overview-cards, not above ring", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-r3-m1-"));
	try {
		const apiDir = path.join(tmpBase, "api");
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const ars = "999990000000";
		const caveatsPath = path.join(apiDir, `v1/budget/${ars}/caveats.json`);
		const caveats = JSON.parse(await readFile(caveatsPath, "utf8"));

		const doc2026 = caveats.documents.find((d) => d.plan_year === 2026);
		const plan2026 = caveats.plans.find((p) => p.plan_year === 2026);
		const unit11101 = plan2026.units.find((u) => u.slug === "produktbudget-11101");
		const sampleCorr = unit11101.tables[0].corrections[0];

		// 1. Featured ring 2026 has a minor correction (changes_short_form: false -> belongs below ring).
		const ringGid = "ring-minor-2026";
		const ringCorr = { ...sampleCorr, group_id: ringGid, page: 38, fiscal_year: 2026 };
		doc2026.groups.push({
			id: ringGid,
			reason_de: "Kleiner Fehler im Ring 2026.",
			reason_en: "Minor error in 2026 ring.",
			corrections: [ringCorr],
		});
		const rootPlanNode = plan2026.lenses.task.find((n) => n.id === "root");
		const rootPlanCol2026 = rootPlanNode.columns.find((c) => c.fiscal_year === 2026 && c.role === "plan");
		rootPlanCol2026.direct_corrections = [ringCorr];
		rootPlanCol2026.measures = [
			{
				measure: "expenses",
				printed_eur: 19999700,
				shown_eur: 20000000,
				diff_eur: 300,
				changes_short_form: false,
				group_ids: [ringGid],
			},
		];
		rootPlanCol2026.any_short_form_changed = false;

		// 2. Overview card 2024 has a major correction (#page=77, changes_short_form: true -> belongs above cards, NOT above 2026 ring).
		const cardGid = "card-major-2024";
		const cardCorr = { ...sampleCorr, group_id: cardGid, page: 77, fiscal_year: 2024 };
		doc2026.groups.push({
			id: cardGid,
			reason_de: "Großer Fehler im Ergebnis 2024.",
			reason_en: "Major error in 2024 result.",
			corrections: [cardCorr],
		});
		const rootSeries = caveats.series.find((s) => s.id === "root");
		const y2024 = rootSeries.years.find((y) => y.fiscal_year === 2024);
		y2024.actual.total_changing_corrections = [cardCorr];
		y2024.actual.any_short_form_changed = true;
		y2024.actual.measures = [
			{
				measure: "expenses",
				printed_eur: 18000000,
				shown_eur: 18400000,
				diff_eur: 400000,
				changes_short_form: true,
				group_ids: [cardGid],
			},
		];

		await writeFile(caveatsPath, JSON.stringify(caveats), "utf8");
		const distDir = path.join(tmpBase, "dist");
		buildSiteToOutDir(apiDir, distDir);

		for (const route of ["/", "/en/"]) {
			const html = await readFile(path.join(distDir, route === "/" ? "index.html" : "en/index.html"), "utf8");
			const cardsStart = html.indexOf("data-overview-cards-section");
			const aboveIdx = html.indexOf('data-correction-placement="above"');
			const p77Idx = html.indexOf("#page=77");
			assert.ok(aboveIdx > 0 && p77Idx > 0, `${route}: M1 — expected above disclosure with #page=77`);
			assert.ok(
				aboveIdx > cardsStart,
				`${route}: M1 — 2024 card headline-changing disclosure (#page=77) must sit in overview-cards section, not above 2026 ring`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 3 L4 (accounts fixture + Chromium 375px): LeadCompare renders real .cmp-source-link elements and never orphans '('", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("Chromium not installed in this environment");
		return;
	}
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-r3-l4-"));
	try {
		const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
		const distDir = path.join(tmpBase, "dist");
		buildSiteToOutDir(accountsApiRoot, distDir);
		const server = await startDistServer(distDir);
		const browser = await launchCdpBrowser(chromeBin);
		try {
			await browser.setViewport(375, 900);
			let checkedLinks = 0;
			for (const route of ["/2024/plan/", "/en/2024/plan/", "/2025/plan/", "/en/2025/plan/"]) {
				await browser.goto(`${server.origin}${route}`);
				await browser.waitForFonts();
				const res = await browser.eval(`(() => {
					const issues = [];
					let count = 0;
					for (const span of document.querySelectorAll("main [data-compare-source]")) {
						const a = span.querySelector("a.cmp-source-link");
						if (!a) continue;
						count += 1;
						const firstNode = span.firstChild;
						if (!firstNode || firstNode.nodeType !== Node.TEXT_NODE) continue;
						const idx = (firstNode.nodeValue || "").lastIndexOf("(");
						if (idx < 0) continue;
						const range = document.createRange();
						range.setStart(firstNode, idx);
						range.setEnd(firstNode, idx + 1);
						const parenRect = range.getBoundingClientRect();
						const linkRect = a.getClientRects()[0] || a.getBoundingClientRect();
						if (Math.abs(parenRect.top - linkRect.top) > 6) {
							issues.push({
								text: span.textContent?.trim(),
								parenTop: Math.round(parenRect.top),
								linkTop: Math.round(linkRect.top),
							});
						}
					}
					return { count, issues };
				})()`);
				checkedLinks += res.count;
				assert.deepEqual(
					res.issues,
					[],
					`${route}: live-build polish #2 (375px) — opening "(" must stay on same line as .cmp-source-link: ${JSON.stringify(res.issues)}`,
				);
			}
			assert.ok(
				checkedLinks >= 2,
				`Review 3 L4: expected at least 2 real .cmp-source-link elements on accounts fixture, checked ${checkedLinks}`,
			);
		} finally {
			await browser.close();
			await server.close();
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 4 M2 (fallback population fixture): single-year pages with older resident date name it once at the first per-resident figure", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-r4-m2-"));
	try {
		const popDir = path.join(tmpBase, "pop-api");
		await cp(popFixtureApiDir, popDir, { recursive: true });
		const popJsonPath = path.join(popDir, "v1/population/999990000000.json");
		const popData = JSON.parse(await readFile(popJsonPath, "utf8"));
		// Remove 2025-12-31 so 2026 falls back to 2024-12-31 (normal state for the newest budget year).
		popData.figures = popData.figures.filter((f) => f.reference_date !== "2025-12-31");
		await writeFile(popJsonPath, JSON.stringify(popData), "utf8");

		const distDir = path.join(tmpBase, "dist");
		buildSiteToOutDir(fixtureApiRoot, distDir, { BEVOELKERUNG_API_DIR: popDir });

		for (const [route, expectedDate] of [
			["/2026/", "31. Dezember 2024"],
			["/en/2026/", "31 December 2024"],
			["/2026/aufgabe/area-1/", "31. Dezember 2024"],
			["/2026/einheit/produktbudget-11101/", "31. Dezember 2024"],
			["/2026/einnahmen/", "31. Dezember 2024"],
			["/2026/investitionen/", "31. Dezember 2024"],
		]) {
			const html = await readFile(path.join(distDir, route.slice(1), "index.html"), "utf8");
			const fallbackNotes = [...html.matchAll(/data-per-capita-fallback-date/g)];
			assert.equal(
				fallbackNotes.length,
				1,
				`${route}: Review 4 M2 — must render exactly one fallback population date line per page (got ${fallbackNotes.length})`,
			);
			const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
			assert.ok(
				mainHtml.includes(expectedDate),
				`${route}: Review 4 M2 — fallback population line must name "${expectedDate}"`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

/** Shift every fixture year/SHA/URL inside a cloned 2026 JSON structure forward by `delta` years. */
function shiftFixtureJson(val, delta, origSha, suppSha) {
	if (Array.isArray(val)) return val.map((item) => shiftFixtureJson(item, delta, origSha, suppSha));
	if (val && typeof val === "object") {
		const out = {};
		for (const [k, v] of Object.entries(val)) {
			if (
				(k === "plan_year" || k === "fiscal_year" || k === "source_plan_year" || k === "year") &&
				typeof v === "number" &&
				v >= 2020 &&
				v <= 2035
			) {
				out[k] = v + delta;
			} else {
				out[k] = shiftFixtureJson(v, delta, origSha, suppSha);
			}
		}
		return out;
	}
	if (typeof val === "string") {
		if (val === "0000000000000000000000000000000000000000000000000000000000000001") return origSha;
		if (val === "0000000000000000000000000000000000000000000000000000000000000003") return suppSha;
		return val.replace(/2026/g, String(2026 + delta));
	}
	return val;
}

test("hh-ui-notices Req 16: full site build with two more years (2027, 2028) and two more supplements keeps every brief under 9,000 chars with headroom", async () => {
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-ui-notices-req16-"));
	try {
		const extApi = path.join(tmpBase, "api");
		await cp(fixtureApiRoot, extApi, { recursive: true });
		const ars = "999990000000";
		const arsDir = path.join(extApi, "v1/budget", ars);

		const readJson = async (rel) => JSON.parse(await readFile(path.join(extApi, rel), "utf8"));
		const writeJson = async (rel, data) => writeFile(path.join(extApi, rel), JSON.stringify(data), "utf8");

		const budgetRoot = await readJson("v1/budget.json");
		const budget = await readJson(`v1/budget/${ars}.json`);
		const docs = await readJson(`v1/budget/${ars}/documents.json`);
		const supps = await readJson(`v1/budget/${ars}/supplements.json`);
		const series = await readJson(`v1/budget/${ars}/series.json`);
		const caveats = await readJson(`v1/budget/${ars}/caveats.json`);

		const plan2026Entry = budget.plans.find((p) => p.plan_year === 2026);
		const year2026Entry = budget.years.find((y) => y.fiscal_year === 2026);
		const plan2026Json = await readJson(`v1/budget/${ars}/plans/2026.json`);
		const supp2026Plan = supps.plans.find((p) => p.plan_year === 2026);
		const supp2026Check = supps.checks.find((c) => c.plan_year === 2026);
		const flow2026 = await readJson(`v1/budget/${ars}/flow/2026.json`);
		const inc2026 = await readJson(`v1/budget/${ars}/income/2026.json`);
		const inv2026 = await readJson(`v1/budget/${ars}/investments/2026.json`);
		const cmp2026 = await readJson(`v1/budget/${ars}/comparisons/2026.json`);

		// Replace 2027 planning year with full supplemented plan years 2027 and 2028 (+ planning 2029).
		budget.years = budget.years.filter((y) => y.fiscal_year <= 2026);
		const extraYears = [2027, 2028];
		for (const yr of extraYears) {
			const delta = yr - 2026;
			const origSha = `${yr}01`.padStart(64, "0");
			const suppSha = `${yr}03`.padStart(64, "0");
			budgetRoot.budgets[0].plan_years.push(yr);
			budget.plans.unshift(shiftFixtureJson(plan2026Entry, delta, origSha, suppSha));
			budget.years.push(shiftFixtureJson(year2026Entry, delta, origSha, suppSha));
			docs.documents.unshift(shiftFixtureJson(plan2026Entry.document, delta, origSha, suppSha), {
				...shiftFixtureJson(plan2026Entry.supplements[0], delta, origSha, suppSha),
				plan_year: yr,
				kind: "budget_plan",
				supplement: 1,
				fetched_at: `${yr}-07-16T08:00:00Z`,
				tables: 3,
				held_back: 0,
				corrections: [],
			});
			supps.plans.unshift(shiftFixtureJson(supp2026Plan, delta, origSha, suppSha));
			supps.checks.unshift(shiftFixtureJson(supp2026Check, delta, origSha, suppSha));
			await writeJson(`v1/budget/${ars}/plans/${yr}.json`, shiftFixtureJson(plan2026Json, delta, origSha, suppSha));
			await writeJson(`v1/budget/${ars}/flow/${yr}.json`, shiftFixtureJson(flow2026, delta, origSha, suppSha));
			await writeJson(`v1/budget/${ars}/income/${yr}.json`, shiftFixtureJson(inc2026, delta, origSha, suppSha));
			await writeJson(`v1/budget/${ars}/investments/${yr}.json`, shiftFixtureJson(inv2026, delta, origSha, suppSha));
			await writeJson(`v1/budget/${ars}/comparisons/${yr}.json`, shiftFixtureJson(cmp2026, delta, origSha, suppSha));

			// Copy and shift plans/2026/ directory tree (lenses, original, units).
			const srcPlanDir = path.join(arsDir, "plans/2026");
			const dstPlanDir = path.join(arsDir, `plans/${yr}`);
			await cp(srcPlanDir, dstPlanDir, { recursive: true });
			const shiftDirJson = async (dir) => {
				for (const entry of await readdir(dir, { withFileTypes: true })) {
					const full = path.join(dir, entry.name);
					if (entry.isDirectory()) await shiftDirJson(full);
					else if (entry.name.endsWith(".json")) {
						const parsed = JSON.parse(await readFile(full, "utf8"));
						await writeFile(full, JSON.stringify(shiftFixtureJson(parsed, delta, origSha, suppSha)), "utf8");
					}
				}
			};
			await shiftDirJson(dstPlanDir);

			// Extend series & caveats with the added year.
			for (const level of Object.values(series.levels ?? {})) {
				const row2026 = level.years?.find((r) => r.fiscal_year === 2026);
				if (row2026) level.years.push(shiftFixtureJson(row2026, delta, origSha, suppSha));
			}
			const invRow2026 = series.investments_years?.find((r) => r.fiscal_year === 2026);
			if (invRow2026) series.investments_years.push(shiftFixtureJson(invRow2026, delta, origSha, suppSha));
			for (const docCaveat of caveats.documents ?? []) {
				if (docCaveat.plan_year === 2026) {
					caveats.documents.push(shiftFixtureJson(docCaveat, delta, origSha, suppSha));
					break;
				}
			}
		}

		await writeJson("v1/budget.json", budgetRoot);
		await writeJson(`v1/budget/${ars}.json`, budget);
		await writeJson(`v1/budget/${ars}/documents.json`, docs);
		await writeJson(`v1/budget/${ars}/supplements.json`, supps);
		await writeJson(`v1/budget/${ars}/series.json`, series);
		await writeJson(`v1/budget/${ars}/caveats.json`, caveats);

		const distExt = path.join(tmpBase, "dist");
		buildSiteToOutDir(extApi, distExt, {
			BEVOELKERUNG_API_DIR: popFixtureApiDir,
			FINANZSTATISTIK_API_DIR: fsFixtureApiDir,
		});

		const briefFiles = [
			...(await readdir(distExt)).filter((f) => f.startsWith("haushalt-") && f.endsWith(".txt")),
			...(await readdir(path.join(distExt, "en")))
				.filter((f) => f.startsWith("budget-") && f.endsWith(".txt"))
				.map((f) => `en/${f}`),
		];
		assert.ok(briefFiles.length >= 16, `expected >= 16 DE+EN brief files, got ${briefFiles.length}`);
		for (const rel of briefFiles) {
			const text = await readFile(path.join(distExt, rel), "utf8");
			assert.ok(
				text.length <= MAX_BRIEF_FILE_CHARS,
				`expanded fixture ${rel} exceeds ${MAX_BRIEF_FILE_CHARS} chars: ${text.length}`,
			);
			const expectedEnd = rel.startsWith("en/") ? "End of file" : "Ende der Datei";
			assert.equal(text.trimEnd().split("\n").at(-1), expectedEnd, `${rel} missing end marker`);
		}

		const deOverview = await readFile(path.join(distExt, "haushalt-kompakt.txt"), "utf8");
		const enOverview = await readFile(path.join(distExt, "en/budget-brief.txt"), "utf8");
		const deSupps = await readFile(path.join(distExt, "haushalt-nachtrag.txt"), "utf8");
		// M5: assert explicit headroom margin below MAX_BRIEF_FILE_CHARS (9,000) so reverting the
		// brief shortening (base 59381904 was 6,306 chars on the base fixture and > 6,600 chars with +2y/+2s)
		// fails this built test immediately.
		assert.ok(
			deOverview.length <= 6_200,
			`M5: expanded DE overview must keep >= 2,800 chars headroom below 9,000 (got ${deOverview.length} chars)`,
		);
		assert.ok(
			enOverview.length <= 6_200,
			`M5: expanded EN overview must keep >= 2,800 chars headroom below 9,000 (got ${enOverview.length} chars)`,
		);
		assert.ok(
			deOverview.includes("|2027|") && deOverview.includes("|2028|"),
			"overview must include added years 2027 and 2028",
		);
		assert.ok(
			deSupps.includes("/2026/nachtrag/") && deSupps.includes("/2027/nachtrag/") && deSupps.includes("/2028/nachtrag/"),
			"supplements brief must include all three supplemented years (2026, 2027, 2028)",
		);
		// M5: verify real section-splitting on a built site when overview grows past 9,000 chars
		// (add historical debt years to finance-stats copy so unsplit overview > 9,500 chars,
		// which throws on unfixed base 59381904).
		const fsSplitDir = path.join(tmpBase, "fs-split");
		await cp(fsFixtureApiDir, fsSplitDir, { recursive: true });
		const fsJsonPath = path.join(fsSplitDir, "v1/finance-stats/999990000000.json");
		const fsJson = JSON.parse(await readFile(fsJsonPath, "utf8"));
		for (const ind of fsJson.indicators ?? []) {
			if (!Array.isArray(ind.values) || ind.values.length === 0) continue;
			const extra = [];
			for (let yr = 1870; yr < 2020; yr += 1) {
				extra.push({ ...ind.values[0], fiscal_year: yr });
			}
			ind.values = [...extra, ...ind.values];
			// The answer itself names the first year of a series; the portal does not look for it.
			if (ind.summary) ind.summary.first.fiscal_year = 1870;
		}
		await writeFile(fsJsonPath, JSON.stringify(fsJson), "utf8");
		const distSplit = path.join(tmpBase, "dist-split");
		const splitBuild = buildSiteToOutDir(extApi, distSplit, {
			BEVOELKERUNG_API_DIR: popFixtureApiDir,
			FINANZSTATISTIK_API_DIR: fsSplitDir,
		});
		assert.equal(splitBuild.status, 0, `the build with the long debt series must pass:\n${splitBuild.stderr}`);
		// M5 + S3: with 120 years of historical debt statistics, overview stays ONE file while
		// the dedicated debt brief (`haushalt-schulden.txt`) splits cleanly into base index + numbered parts.
		const splitOverviewFiles = (await readdir(distSplit)).filter(
			(f) => f.startsWith("haushalt-kompakt") && f.endsWith(".txt"),
		);
		assert.deepEqual(
			splitOverviewFiles,
			["haushalt-kompakt.txt"],
			`S3: overview must remain ONE file even with a long debt series, got: ${splitOverviewFiles.join(", ")}`,
		);
		const splitDeFiles = (await readdir(distSplit)).filter(
			(f) => f.startsWith("haushalt-schulden") && f.endsWith(".txt"),
		);
		assert.ok(
			splitDeFiles.includes("haushalt-schulden.txt") &&
				splitDeFiles.includes("haushalt-schulden-1.txt") &&
				splitDeFiles.includes("haushalt-schulden-2.txt"),
			`M5: built site must split oversized debt brief into base index + numbered parts, got: ${splitDeFiles.join(", ")}`,
		);
		for (const rel of [...splitOverviewFiles, ...splitDeFiles]) {
			const txt = await readFile(path.join(distSplit, rel), "utf8");
			assert.ok(
				txt.length <= MAX_BRIEF_FILE_CHARS,
				`M5: split built file ${rel} exceeds ${MAX_BRIEF_FILE_CHARS} chars: ${txt.length}`,
			);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
