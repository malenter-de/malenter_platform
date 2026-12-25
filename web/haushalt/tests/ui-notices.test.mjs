// End-to-end verification for hh-ui-notices First Half (Requirements 1–8 and ring leftovers):
// - Req 8: at most 15 words of remark before the first figure; at most one line
//   of remark between headline and picture; at most one supplement explanation
//   (`[data-supplement-notice]`) per page across the built fixture.
// - Req 7: printing (`media: "print"`) expands folded notices (`details[data-print-expand]`)
//   and shows the desktop labelled ring (`.ring-svg-desktop`), hiding `.ring-svg-narrow`.
// - Ring leftovers: `/verlauf/aufgabe/` has no spurious spaces around punctuation/brackets,
//   and `/{year}/einnahmen/` at 1280 px has positive spacing above `LevelExplorer`.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const fixtureApiRoot = path.join(here, "fixture/api");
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

function countWords(text) {
	const cleaned = text.trim();
	if (!cleaned) return 0;
	return cleaned.split(/\s+/).length;
}

test("hh-ui-notices Reqs 4, 7, 8 & ring leftovers (built fixture + headless Chrome)", async () => {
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

			const firstFigIdx = mainHtml.search(
				/data-totals-strip\b|data-headline-figure\b|data-level-explorer\b|data-years-chart\b|data-investments-summary\b/,
			);
			if (firstFigIdx > 0) {
				const beforeFirstFig = mainHtml.slice(0, firstFigIdx);
				const remarkMatches = [
					...beforeFirstFig.matchAll(
						/<(?:div|p|details)\b[^>]*\b(?:data-correction-notice|data-correction-disclosure|data-correction-summary|data-supplement-notice|data-refile-moved|data-outside-core-budget-note)\b[^>]*>([\s\S]*?)<\/(?:div|p|details)>/gi,
					),
				];
				let remarkWords = 0;
				for (const m of remarkMatches) {
					// For closed <details>, only visible <summary> counts as visible remark text before clicking.
					const inner = m[0].startsWith("<details")
						? (m[1].match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "")
						: m[1];
					remarkWords += countWords(stripTags(inner));
				}
				assert.ok(
					remarkWords <= 15,
					`${rel}: expected at most 15 words of remark before first figure, found ${remarkWords}`,
				);
			}

			// Check remarks between headline (TotalsStrip) and picture (LevelExplorer / YearsOverviewChart / InvestmentsSummary):
			// Req 8: at most one line of remark between headline and picture.
			const totalsEndMatch = mainHtml.match(/<dl\b[^>]*data-totals-strip[^>]*>[\s\S]*?<\/dl>/i);
			const picStartIdx = mainHtml.search(/data-level-explorer\b|data-investments-summary\b/);
			if (totalsEndMatch && totalsEndMatch.index !== undefined && picStartIdx > totalsEndMatch.index) {
				const between = mainHtml.slice(totalsEndMatch.index + totalsEndMatch[0].length, picStartIdx);
				const betweenRemarks = [
					...between.matchAll(
						/<(?:div|p|details)\b[^>]*\b(?:data-correction-notice|data-correction-disclosure|data-correction-summary|data-supplement-notice|data-accounts-plan-diff-note|data-outside-core-budget-note)\b[^>]*>/gi,
					),
				];
				assert.ok(
					betweenRemarks.length <= 1,
					`${rel}: expected at most 1 remark line between headline and picture, found ${betweenRemarks.length}`,
				);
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
					/data-per-capita-note\b/i,
				];
				for (const re of forbiddenStage3) {
					assert.doesNotMatch(mainHtml, re, `${rel}: Stage 3 sentence matched ${re} outside /methode/`);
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
		}
		assert.equal(methodPagesChecked, 2, "must have verified both /methode/ and /en/method/");
		assert.ok(sourceNoticesChecked >= 100, `expected >= 100 SourceNotice pages checked, got ${sourceNoticesChecked}`);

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

		// 2. Verify /verlauf/aufgabe/ has no spurious spacing around punctuation or brackets in raw HTML.
		for (const route of ["/verlauf/aufgabe/", "/en/trend/task/"]) {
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

		// 3. Headless Chrome checks: Req 7 (print expansion + desktop ring in print) & 1280 px income gap.
		const chromeBin = findHeadlessChrome();
		if (chromeBin) {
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

				// 3a2. /verlauf/aufgabe/ visible innerText has no spurious " ." or "( " around amounts or terms.
				await browser.goto(`${server.origin}/verlauf/aufgabe/`);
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

				// 3b. Print check (Req 7 & ring print): /2026/ and /2026/einheit/produktbudget-11101/
				await browser.send("Emulation.setEmulatedMedia", { media: "print" });

				await browser.goto(`${server.origin}/2026/`);
				await browser.waitForFonts();
				const print2026 = await browser.eval(`(() => {
					const desktopSvg = document.querySelector(".ring-svg-desktop");
					const narrowSvg = document.querySelector(".ring-svg-narrow");
					const desktopDisplay = desktopSvg ? getComputedStyle(desktopSvg).display : null;
					const narrowDisplay = narrowSvg ? getComputedStyle(narrowSvg).display : null;
					const printDetails = [...document.querySelectorAll("main details[data-print-expand]")];
					const expandedHeights = printDetails.map((d) => {
						const body = d.querySelector(":scope > :not(summary)");
						return {
							attr: d.hasAttribute("data-supplement-notice")
								? "supplement"
								: d.hasAttribute("data-correction-disclosure")
									? "correction"
									: "other",
							height: body ? body.getBoundingClientRect().height : 0,
						};
					});
					return { desktopDisplay, narrowDisplay, expandedHeights };
				})()`);
				assert.notEqual(print2026.desktopDisplay, "none", "/2026/ print: desktop labelled ring must be visible");
				assert.equal(print2026.narrowDisplay, "none", "/2026/ print: narrow percentages-only ring must be hidden");
				assert.ok(print2026.expandedHeights.length > 0, "/2026/ print: must have data-print-expand disclosures");
				for (const item of print2026.expandedHeights) {
					assert.ok(item.height > 0, `/2026/ print: folded ${item.attr} disclosure must expand visibly in print`);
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
							bodyHeight: body ? body.getBoundingClientRect().height : 0,
							tableHeight: tbl ? tbl.getBoundingClientRect().height : null,
						};
					});
				})()`);
				assert.ok(printUnit.length >= 2, "/2026/einheit/produktbudget-11101/ print: expected correction disclosures");
				for (const item of printUnit) {
					assert.ok(
						item.bodyHeight > 0,
						`/2026/einheit/produktbudget-11101/ print: ${item.scope} body must expand visibly`,
					);
					if (item.scope === "result-1" || item.scope === "financial-1") {
						assert.ok(
							item.tableHeight !== null && item.tableHeight > 0,
							`/2026/einheit/produktbudget-11101/ print: ${item.scope} correction table must be visible`,
						);
					}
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
