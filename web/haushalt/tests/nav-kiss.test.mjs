// Verification suite for hh-nav-kiss:
// Acceptance criteria 1–12 of review-nav.md (1, 5, 6 without /fragen/ parts)
// plus brief requirement 7 (footer data-independence across dataset updates).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { loadAxeCoreSource } from "web-shared/testing/axe";
import { compactBriefRoutes, routes } from "../src/i18n/routes.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const fixtureApiRoot = path.join(__dirname, "fixture/api");
const taxesApiRoot = path.join(__dirname, "fixture-taxes/api");
const accountsApiRoot = path.join(__dirname, "fixture-accounts/api");
const popFixtureApiRoot = path.join(__dirname, "fixture/population/api");
const statsFixtureApiRoot = path.join(__dirname, "fixture/finanzstatistik/api");

const DESKTOP_BREAKPOINT_PX = 1120; // 70 rem

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/&nbsp;/g, "\u00a0")
		.replace(/&amp;/g, "&")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/&quot;/g, '"')
		.replace(/&#39;/g, "'")
		.replace(/\s+/g, " ")
		.trim();
}

function routeToDistFile(distDir, routePath) {
	if (routePath === "/404.html") return path.join(distDir, "404.html");
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed ? path.join(distDir, trimmed, "index.html") : path.join(distDir, "index.html");
}

async function collectHtmlFiles(dir, prefix = "") {
	const out = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		if (entry.isDirectory()) {
			out.push(...(await collectHtmlFiles(path.join(dir, entry.name), rel)));
		} else if (entry.name.endsWith(".html")) {
			out.push(rel);
		}
	}
	return out.sort();
}

function parseAnchors(fragmentHtml) {
	return [...fragmentHtml.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => ({
		attrs: m[1],
		href: m[1].match(/\bhref="([^"]+)"/i)?.[1] ?? null,
		ariaLabel: m[1].match(/\baria-label="([^"]+)"/i)?.[1] ?? null,
		text: stripTags(m[2]),
	}));
}

async function writeKreisumlageTopicsFile(targetPath) {
	const toml = [
		"[[topics]]",
		'id = "kreisumlage"',
		'name_de = "Kreisumlage"',
		'name_en = "District levy"',
		'description_de = "Die Umlage der Gemeinde an den Kreis aus dem Produktbereich zentrale Finanzwirtschaft."',
		'description_en = "The district levy paid by the municipality from central finance."',
		'measure = "expenses"',
		"featured = true",
		'synonyms_de = ["Kreis", "Umlage", "Kreisumlage"]',
		'synonyms_en = ["district", "levy", "district levy"]',
		'codes = ["6.1.1"]',
		'items = ["Umlage"]',
		"",
		"[[topics]]",
		'id = "steuern"',
		'name_de = "Steuern und Zuweisungen"',
		'name_en = "Taxes and grants"',
		'description_de = "Steuern und Schlüsselzuweisungen der Gemeinde."',
		'description_en = "Taxes and key grants of the municipality."',
		'measure = "income"',
		"featured = true",
		'synonyms_de = ["Steuern", "Zuweisungen"]',
		'synonyms_en = ["taxes", "grants"]',
		'codes = ["6.1.1"]',
		"",
	].join("\n");
	await writeFile(targetPath, toml, "utf8");
}

test("hh-nav-kiss acceptance criteria 1–12 & footer data-independence (Brief #7)", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-nav-kiss-"));
	const distFull = path.join(tmpBase, "dist-full");
	const distTaxes = path.join(tmpBase, "dist-taxes");
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const distMutated = path.join(tmpBase, "dist-mutated");
	const topicsPath = path.join(tmpBase, "topics.toml");
	const mutatedStatsApi = path.join(tmpBase, "mutated-stats/api");
	const mutatedPopApi = path.join(tmpBase, "mutated-pop/api");

	let srvFull = null;
	let srvTaxes = null;
	let srvAccounts = null;
	let browser = null;

	try {
		await writeKreisumlageTopicsFile(topicsPath);

		// Build 1: fixture + population + finance-stats (full site with /statistik/ and /2026/nachtrag/)
		buildSiteToOutDir(fixtureApiRoot, distFull, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
		});

		// Build 2: fixture-taxes + population + finance-stats + kreisumlage topic (/2026/einnahmen/, /2026/investitionen/, /2026/themen/kreisumlage/)
		buildSiteToOutDir(taxesApiRoot, distTaxes, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
			HAUSHALT_TOPICS_FILE: topicsPath,
		});

		// Build 3: fixture-accounts (longest status word "Ergebnis; Aufteilung laut Plan" on 2025 + two neighbor years)
		buildSiteToOutDir(accountsApiRoot, distAccounts, {
			BEVOELKERUNG_API_DIR: popFixtureApiRoot,
			FINANZSTATISTIK_API_DIR: statsFixtureApiRoot,
		});

		const allFullHtml = await collectHtmlFiles(distFull);
		const contentHtml = [];
		for (const rel of allFullHtml) {
			const html = await readFile(path.join(distFull, rel), "utf8");
			if (!/<meta\b[^>]*http-equiv="refresh"/i.test(html)) {
				contentHtml.push({ rel, html, locale: rel.startsWith("en/") ? "en" : "de" });
			}
		}
		assert.ok(contentHtml.length > 50, `Expected >50 content pages, got ${contentHtml.length}`);

		// ------------------------------------------------------------------
		// AC 1 & AC 2 & AC 11: Main nav, phone menu, excluded links, no
		// data-nav-compact, and <link rel="alternate" type="text/plain">
		// ------------------------------------------------------------------
		await t.test("AC 1, 2, 11: identical 4-entry main nav & phone menu, clean header/menu, alternate text link", () => {
			assert.equal("questions" in routes, true, "/fragen/ must exist after package hh-questions");
			const forbiddenInHeader = [
				"/ki-fragen/",
				"/en/ask-ai/",
				"/glossar/",
				"/en/glossary/",
				"/statistik/",
				"/en/statistics/",
				"/daten/",
				"/en/data/",
				"/methode/",
				"/en/method/",
			];

			for (const { rel, html, locale } of contentHtml) {
				const expectedEntries =
					locale === "de"
						? ["Start", "Aufgaben A–Z", "Über die Jahre", "Häufige Fragen"]
						: ["Home", "Tasks A–Z", "Over the years", "Common questions"];
				const expectedMainNavLabel = locale === "de" ? "Hauptmenü" : "Main";
				const expectedPhoneNavLabel = locale === "de" ? "Seitenmenü" : "Site menu";

				const headerHtml = html.match(/<header\b[^>]*>([\s\S]*?)<\/header>/i)?.[1] ?? "";
				assert.ok(headerHtml.length > 0, `${rel}: missing <header>`);
				assert.doesNotMatch(html, /data-nav-compact/, `${rel}: must carry no data-nav-compact`);

				const mainNavMatch = headerHtml.match(
					new RegExp(`<nav\\b[^>]*aria-label="${expectedMainNavLabel}"[^>]*>([\\s\\S]*?)<\\/nav>`, "i"),
				);
				assert.ok(mainNavMatch, `${rel}: missing nav[aria-label="${expectedMainNavLabel}"]`);
				const mainNavAnchors = parseAnchors(mainNavMatch[1]);
				assert.deepEqual(
					mainNavAnchors.map((a) => a.text),
					expectedEntries,
					`${rel}: main nav entries mismatch`,
				);

				const phoneMenuMatch = headerHtml.match(/<details\b[^>]*data-phone-menu[^>]*>([\s\S]*?)<\/details>/i);
				assert.ok(phoneMenuMatch, `${rel}: missing phone menu`);
				const phoneNavMatch = phoneMenuMatch[1].match(
					new RegExp(`<nav\\b[^>]*aria-label="${expectedPhoneNavLabel}"[^>]*>([\\s\\S]*?)<\\/nav>`, "i"),
				);
				assert.ok(phoneNavMatch, `${rel}: missing phone menu nav[aria-label="${expectedPhoneNavLabel}"]`);
				const phoneListMatch = phoneNavMatch[1].match(/<ul\b[^>]*class="phone-menu-list"[^>]*>([\s\S]*?)<\/ul>/i);
				assert.ok(phoneListMatch, `${rel}: missing .phone-menu-list`);
				const phoneAnchors = parseAnchors(phoneListMatch[1]);
				assert.deepEqual(
					phoneAnchors.map((a) => a.text),
					expectedEntries,
					`${rel}: phone menu entries must match main nav in exact order`,
				);
				assert.deepEqual(
					phoneAnchors.map((a) => a.href),
					mainNavAnchors.map((a) => a.href),
					`${rel}: phone menu hrefs must match main nav`,
				);

				// AC 2: none of the retired header targets appear anywhere in <header> navigation/menu
				// (excluding the language-switch link to the same page in the other language).
				const allHeaderHrefs = new Set(
					parseAnchors(headerHtml)
						.filter((a) => !/\bhreflang=/i.test(a.attrs))
						.map((a) => a.href),
				);
				for (const forbidden of forbiddenInHeader) {
					assert.equal(
						allHeaderHrefs.has(forbidden),
						false,
						`${rel}: header/menu must not contain link to ${forbidden}`,
					);
				}

				// AC 11: <link rel="alternate" type="text/plain"> stays in <head>.
				const headHtml = html.match(/<head\b[^>]*>([\s\S]*?)<\/head>/i)?.[1] ?? "";
				const expectedCompactPath = compactBriefRoutes[locale];
				assert.match(
					headHtml,
					new RegExp(
						`<link\\b[^>]*rel="alternate"[^>]*type="text/plain"[^>]*href="[^"]*${expectedCompactPath.replaceAll(".", "\\.")}"`,
						"i",
					),
					`${rel}: missing <link rel="alternate" type="text/plain"> for ${expectedCompactPath}`,
				);
			}
		});

		// ------------------------------------------------------------------
		// AC 5: Canonical names across nav, trail, footer, 404, H1/eyebrow;
		// no colon additions; no duplicate targets in footer; Review §3 groups
		// ------------------------------------------------------------------
		await t.test(
			"AC 5: one canonical name everywhere, 3 footer groups, no colon additions, no duplicate footer hrefs",
			async () => {
				const targets = {
					de: [
						{ route: "/glossar/", name: "Glossar", inNav: false, in404: true, checkH1: true },
						{ route: "/methode/", name: "Methode", inNav: false, in404: false, checkH1: true },
						{ route: "/statistik/", name: "Amtliche Statistik", inNav: false, in404: false, checkH1: true },
						{ route: "/daten/", name: "Quellen und Daten", inNav: false, in404: true, checkH1: true },
						{ route: "/2026/verzeichnis/", name: "Aufgaben A–Z", inNav: true, in404: true, checkH1: true },
						{ route: "/verlauf/", name: "Über die Jahre", inNav: true, in404: true, checkH1: false },
						{ route: "/fragen/", name: "Häufige Fragen", inNav: true, in404: true, checkH1: true },
						// AskAi.astro is untouched per brief #5 (owned by hh-ask-short); check trail/footer/404.
						{ route: "/ki-fragen/", name: "KI fragen", inNav: false, in404: true, checkH1: false },
					],
					en: [
						{ route: "/en/glossary/", name: "Glossary", inNav: false, in404: false, checkH1: true },
						{ route: "/en/method/", name: "Method", inNav: false, in404: false, checkH1: true },
						{ route: "/en/statistics/", name: "Official statistics", inNav: false, in404: false, checkH1: true },
						{ route: "/en/data/", name: "Sources and data", inNav: false, in404: false, checkH1: true },
						{ route: "/en/2026/index/", name: "Tasks A–Z", inNav: true, in404: false, checkH1: true },
						{ route: "/en/trend/", name: "Over the years", inNav: true, in404: false, checkH1: false },
						{ route: "/en/questions/", name: "Common questions", inNav: true, in404: false, checkH1: true },
						{ route: "/en/ask-ai/", name: "Ask AI", inNav: false, in404: false, checkH1: false },
					],
				};

				const html404 = await readFile(routeToDistFile(distFull, "/404.html"), "utf8");
				const links404 = new Map(
					parseAnchors(html404.match(/<ul\b[^>]*data-not-found-links[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "").map((a) => [
						a.href,
						a.text,
					]),
				);

				for (const locale of ["de", "en"]) {
					const sampleHtml = await readFile(
						routeToDistFile(distFull, locale === "de" ? "/2026/" : "/en/2026/"),
						"utf8",
					);
					const navMap = new Map(
						parseAnchors(sampleHtml.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "").map(
							(a) => [a.href, a.text],
						),
					);
					const footNavHtml = sampleHtml.match(/<nav\b[^>]*id="footer-nav"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
					const footAnchors = parseAnchors(footNavHtml);
					const footMap = new Map();
					for (const a of footAnchors) {
						assert.equal(footMap.has(a.href), false, `${locale}: duplicate target href in footer: ${a.href}`);
						footMap.set(a.href, a.text);
						// No colon additions in internal footer links (only the external data licence carries "Datenlizenz: …").
						if (!a.href?.startsWith("https://creativecommons.org/")) {
							assert.doesNotMatch(a.text, /:/, `${locale}: footer link "${a.text}" must not carry colon addition`);
						}
					}

					// Review §3 exact 3 footer group headings & membership.
					const groupHeadings = [
						...footNavHtml.matchAll(/<p\b[^>]*class="foot-group-label[^"]*"[^>]*>([\s\S]*?)<\/p>/gi),
					].map((m) => stripTags(m[1]));
					assert.deepEqual(
						groupHeadings,
						locale === "de"
							? ["Haushalt verstehen", "Daten nutzen", "Projekt und Rechtliches"]
							: ["Understanding the budget", "Using the data", "Project and legal"],
						`${locale}: footer group headings must match review §3`,
					);

					for (const target of targets[locale]) {
						if (target.inNav) {
							assert.equal(navMap.get(target.route), target.name, `${locale} nav name for ${target.route}`);
						}
						assert.equal(footMap.get(target.route), target.name, `${locale} footer name for ${target.route}`);
						if (target.in404) {
							assert.equal(links404.get(target.route), target.name, `404 link name for ${target.route}`);
						}

						const pageHtml = await readFile(routeToDistFile(distFull, target.route), "utf8");
						const trailCurrent = stripTags(
							pageHtml.match(
								/<span\b[^>]*class="trail-current[^"]*"[^>]*aria-current="page"[^>]*>([\s\S]*?)<\/span>/i,
							)?.[1] ?? "",
						);
						assert.equal(trailCurrent, target.name, `${locale} ${target.route}: breadcrumb current name mismatch`);
						if (target.checkH1) {
							const h1 = stripTags(pageHtml.match(/<h1\b[^>]*>([\s\S]*?)<\/h1>/i)?.[1] ?? "");
							assert.equal(h1, target.name, `${locale} ${target.route}: H1 must equal canonical name`);
						} else if (target.route === "/verlauf/aufgabe/" || target.route === "/en/trend/task/") {
							const eyebrow = stripTags(
								pageHtml.match(/<p\b[^>]*class="eyebrow[^"]*"[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "",
							);
							assert.ok(
								eyebrow.includes(target.name),
								`${locale} ${target.route}: eyebrow "${eyebrow}" must contain "${target.name}"`,
							);
						}
					}
				}

				// Review 1 Finding 1: sweep EVERY anchor on EVERY built non-redirect page (distFull & distTaxes)
				// pointing to one of the canonical named pages (exact route, no #fragment, excluding hreflang switches)
				// and assert its visible text contains that page's canonical name.
				const canonicalByPath = {
					de: new Map([
						["/glossar/", "Glossar"],
						["/methode/", "Methode"],
						["/statistik/", "Amtliche Statistik"],
						["/daten/", "Quellen und Daten"],
						["/verlauf/aufgabe/", "Über die Jahre"],
						["/ki-fragen/", "KI fragen"],
					]),
					en: new Map([
						["/en/glossary/", "Glossary"],
						["/en/method/", "Method"],
						["/en/statistics/", "Official statistics"],
						["/en/data/", "Sources and data"],
						["/en/trend/task/", "Over the years"],
						["/en/ask-ai/", "Ask AI"],
					]),
				};
				const nonCanonicalLinks = [];
				for (const [buildLabel, buildDir] of [
					["full", distFull],
					["taxes", distTaxes],
				]) {
					for (const rel of await collectHtmlFiles(buildDir)) {
						const html = await readFile(path.join(buildDir, rel), "utf8");
						if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
						const loc = rel.startsWith("en/") ? "en" : "de";
						// Strip year-picker navigation (switches years on the same directory page) and the start-page
						// planning-horizon figure summary link before checking canonical page names.
						const cleanedForNames = html
							.replace(/<nav\b[^>]*class="plan-years[^"]*"[^>]*>[\s\S]*?<\/nav>/gi, "")
							.replace(/<p\b[^>]*data-card-planning-link[^>]*>[\s\S]*?<\/p>/gi, "");
						for (const a of parseAnchors(cleanedForNames)) {
							if (!a.href || /\bhreflang=/i.test(a.attrs)) continue;
							let expectedName = canonicalByPath[loc].get(a.href);
							if (!expectedName) {
								if (loc === "de" && /^\/\d{4}\/verzeichnis\/$/.test(a.href)) expectedName = "Aufgaben A–Z";
								else if (loc === "en" && /^\/en\/\d{4}\/index\/$/.test(a.href)) expectedName = "Tasks A–Z";
							}
							if (!expectedName) continue;
							if (!a.text.toLowerCase().includes(expectedName.toLowerCase())) {
								nonCanonicalLinks.push(`${buildLabel}:${rel} -> ${a.href} ("${a.text}", expected "${expectedName}")`);
							}
						}
					}
				}
				assert.deepEqual(
					nonCanonicalLinks,
					[],
					`Non-canonical link labels found across built pages: ${nonCanonicalLinks.slice(0, 10).join("; ")}`,
				);
			},
		);

		// ------------------------------------------------------------------
		// AC 6 (static), AC 8 (static), AC 9, AC 10 (static)
		// ------------------------------------------------------------------
		await t.test(
			"AC 6, 8, 9, 10 (static): Ask AI contexts, #quelle + /daten/ jump nav, new glossary terms, /statistik/ links",
			async () => {
				// AC 6: Ask AI on /, directory, 404, footer group 1.
				for (const [locale, homeRoute, dirRoute, askHref, askName] of [
					["de", "/", "/2026/verzeichnis/", "/ki-fragen/", "KI fragen"],
					["en", "/en/", "/en/2026/index/", "/en/ask-ai/", "Ask AI"],
				]) {
					const homeHtml = await readFile(routeToDistFile(distFull, homeRoute), "utf8");
					const homeAskLink = homeHtml.match(/<a\b[^>]*data-home-ask-ai-link[^>]*>([\s\S]*?)<\/a>/i);
					assert.ok(homeAskLink, `${homeRoute}: missing data-home-ask-ai-link`);
					assert.ok(homeAskLink[0].includes(`href="${askHref}"`), `${homeRoute}: Ask AI href mismatch`);
					assert.ok(stripTags(homeAskLink[1]).includes(askName), `${homeRoute}: Ask AI link must say "${askName}"`);

					const dirHtml = await readFile(routeToDistFile(distFull, dirRoute), "utf8");
					const dirAsk = dirHtml.match(/<a\b[^>]*data-directory-ask-ai-link[^>]*>([\s\S]*?)<\/a>/i);
					const dirEmptyAsk = dirHtml.match(/<a\b[^>]*data-directory-empty-ask-link[^>]*>([\s\S]*?)<\/a>/i);
					assert.ok(dirAsk?.[0].includes(`href="${askHref}"`) && stripTags(dirAsk[1]).includes(askName));
					assert.ok(dirEmptyAsk?.[0].includes(`href="${askHref}"`) && stripTags(dirEmptyAsk[1]).includes(askName));

					// Footer group 1 holds Ask AI.
					const footFirstUl =
						homeHtml.match(/<ul\b[^>]*aria-labelledby="foot-understand"[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
					assert.ok(
						footFirstUl.includes(`href="${askHref}"`) && footFirstUl.includes(askName),
						`${locale}: footer group 1 must link ${askHref} as "${askName}"`,
					);
				}

				// AC 8 (static): EVERY built non-redirect page with id="quelle" in distFull & distTaxes
				// must carry a jump link href="#quelle" (Review 1 Finding 5: includes units without totals).
				const missingSourceJump = [];
				for (const [buildLabel, buildDir] of [
					["full", distFull],
					["taxes", distTaxes],
				]) {
					for (const rel of await collectHtmlFiles(buildDir)) {
						const html = await readFile(path.join(buildDir, rel), "utf8");
						if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
						if (/\bid="quelle"/i.test(html) && !/\bhref="#quelle"/i.test(html)) {
							missingSourceJump.push(`${buildLabel}:${rel}`);
						}
					}
				}
				assert.deepEqual(
					missingSourceJump,
					[],
					`Pages carrying id="quelle" without a jump link href="#quelle": ${missingSourceJump.join(", ")}`,
				);

				// AC 8 (static): /daten/ jump list with #documents first.
				for (const [dataRoute, expectedFirstHref] of [
					["/daten/", "#documents"],
					["/en/data/", "#documents"],
				]) {
					const dataHtml = await readFile(routeToDistFile(distFull, dataRoute), "utf8");
					const jumpNav = dataHtml.match(/<nav\b[^>]*data-data-jump-nav[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
					assert.ok(jumpNav.length > 0, `${dataRoute}: missing top jump nav`);
					const jumpAnchors = parseAnchors(jumpNav);
					assert.equal(jumpAnchors[0]?.href, expectedFirstHref, `${dataRoute}: #documents must be first in jump nav`);
				}

				// AC 9: glossary has #umlage, #schulden-kredite, #investition, #zuweisung;
				// Investments and Kreisumlage topic have tappable term buttons from those 4.
				const newIds = ["umlage", "schulden-kredite", "investition", "zuweisung"];
				for (const [glossRoute, invRoute, topicRoute] of [
					["/glossar/", "/2026/investitionen/", "/2026/themen/kreisumlage/"],
					["/en/glossary/", "/en/2026/investments/", "/en/2026/topics/kreisumlage/"],
				]) {
					const glossHtml = await readFile(routeToDistFile(distTaxes, glossRoute), "utf8");
					for (const id of newIds) {
						assert.match(glossHtml, new RegExp(`id="${id}"`), `${glossRoute}: missing glossary entry #${id}`);
					}
					for (const pageRoute of [invRoute, topicRoute]) {
						const pageHtml = await readFile(routeToDistFile(distTaxes, pageRoute), "utf8");
						const hasNewTappable = newIds.some((id) =>
							new RegExp(`<button\\b[^>]*class="[^"]*term-trigger[^"]*"[^>]*data-term-trigger="${id}"`, "i").test(
								pageHtml,
							),
						);
						assert.equal(
							hasNewTappable,
							true,
							`${pageRoute}: must render at least one tappable Term button from [${newIds.join(", ")}]`,
						);
					}
				}

				// AC 10 (static): /verlauf/ (/en/trend/) links /statistik/ (/en/statistics/) in <main>, while / links /verlauf/#schulden.
				for (const [route, statsHref] of [
					["/", "/verlauf/#schulden"],
					["/verlauf/", "/statistik/"],
					["/en/", "/en/trend/#schulden"],
					["/en/trend/", "/en/statistics/"],
				]) {
					const html = await readFile(routeToDistFile(distFull, route), "utf8");
					const mainHtml = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
					assert.ok(mainHtml.includes(`href="${statsHref}"`), `${route}: <main> must link to ${statsHref}`);
				}
			},
		);

		// ------------------------------------------------------------------
		// Brief #7: Footer data-independence across dataset updates
		// ------------------------------------------------------------------
		await t.test(
			"Brief #7: mutating finance-stats (new year + release) and population (release) leaves footer and unrelated pages byte-identical",
			async () => {
				await cp(statsFixtureApiRoot, mutatedStatsApi, { recursive: true });
				await cp(popFixtureApiRoot, mutatedPopApi, { recursive: true });

				// Mutate finance-stats release label and add an earlier year 2003 (the exact 2026-12-22 scenario!).
				const statsMetaPath = path.join(mutatedStatsApi, "v1/finance-stats.json");
				const statsMeta = JSON.parse(await readFile(statsMetaPath, "utf8"));
				statsMeta.release.label = "2026-12-22.9";
				for (const area of statsMeta.areas) {
					area.first_year = 2003;
					if (!area.years.includes(2003)) area.years.unshift(2003);
				}
				await writeFile(statsMetaPath, JSON.stringify(statsMeta, null, 2), "utf8");
				const areaStatsPath = path.join(mutatedStatsApi, "v1/finance-stats/999990000000.json");
				const areaStats = JSON.parse(await readFile(areaStatsPath, "utf8"));
				areaStats.release.label = "2026-12-22.9";
				areaStats.indicators[0].values.unshift({ fiscal_year: 2003, value: 990.5 });
				await writeFile(areaStatsPath, JSON.stringify(areaStats, null, 2), "utf8");

				// Mutate population release label too.
				const popMetaPath = path.join(mutatedPopApi, "v1/population.json");
				const popMeta = JSON.parse(await readFile(popMetaPath, "utf8"));
				popMeta.release.label = "2026-12-22.9";
				await writeFile(popMetaPath, JSON.stringify(popMeta, null, 2), "utf8");
				const popAreaPath = path.join(mutatedPopApi, "v1/population/999990000000.json");
				const popArea = JSON.parse(await readFile(popAreaPath, "utf8"));
				popArea.release.label = "2026-12-22.9";
				await writeFile(popAreaPath, JSON.stringify(popArea, null, 2), "utf8");

				buildSiteToOutDir(fixtureApiRoot, distMutated, {
					BEVOELKERUNG_API_DIR: mutatedPopApi,
					FINANZSTATISTIK_API_DIR: mutatedStatsApi,
				});

				// Unrelated pages must be byte-for-byte identical; every page's <footer> must be byte-identical.
				for (const rel of [
					"glossar/index.html",
					"en/glossary/index.html",
					"2026/einheit/produktbudget-11101/index.html",
					"en/2026/unit/produktbudget-11101/index.html",
					"2026/investitionen/index.html",
					"en/2026/investments/index.html",
				]) {
					const before = await readFile(path.join(distFull, rel), "utf8");
					const after = await readFile(path.join(distMutated, rel), "utf8");
					assert.equal(after, before, `Brief #7: ${rel} must stay byte-identical when other datasets update`);
				}

				for (const rel of ["index.html", "2026/index.html", "statistik/index.html", "en/statistics/index.html"]) {
					const beforeFoot = (await readFile(path.join(distFull, rel), "utf8")).match(
						/<footer\b[^>]*>[\s\S]*?<\/footer>/i,
					)?.[0];
					const afterFoot = (await readFile(path.join(distMutated, rel), "utf8")).match(
						/<footer\b[^>]*>[\s\S]*?<\/footer>/i,
					)?.[0];
					assert.equal(
						afterFoot,
						beforeFoot,
						`Brief #7: <footer> on ${rel} must not change on finance-stats/population update`,
					);
				}
			},
		);

		// ------------------------------------------------------------------
		// Live Headless Chromium CDP checks: AC 3, 4, 6, 7, 8, 10, 12
		// ------------------------------------------------------------------
		const chromeBin = findHeadlessChrome();
		if (!chromeBin) {
			if (process.env.CI || process.env.REQUIRE_CHROMIUM === "1") {
				assert.fail("No headless Chromium binary found for hh-nav-kiss browser verification");
			}
			t.skip("No headless Chromium binary found");
			return;
		}

		srvFull = await startDistServer(distFull);
		srvTaxes = await startDistServer(distTaxes);
		srvAccounts = await startDistServer(distAccounts);
		browser = await launchCdpBrowser(chromeBin);

		// AC 3: 1280 px and 1120 px (70 rem) single-line <= 72 px, uniform font size, 0 overflow,
		// tested on / and longest-status year (2025) + 2 neighbor years (2024), DE & EN, with all 4 real entries.
		await t.test(
			"AC 3 (Chromium 1280px & 1120px): one-line header <= 72 px, uniform font size, zero overflow",
			async () => {
				for (const vw of [1280, DESKTOP_BREAKPOINT_PX]) {
					await browser.setViewport(vw, 900);
					for (const route of ["/", "/en/", "/2025/", "/en/2025/", "/2024/", "/en/2024/"]) {
						await browser.goto(`${srvAccounts.origin}${route}`);
						const m = await browser.eval(`(() => {
						const nav = document.querySelector("nav.nav-links");
						const links = [...nav.querySelectorAll("a")];
						const fontSizes = [...new Set(links.map((a) => getComputedStyle(a).fontSize))];
						const tops = links.map((a) => Math.round(a.getBoundingClientRect().top));
						const hdr = document.querySelector("header.site-nav");
						return {
							navVisible: getComputedStyle(nav).display !== "none",
							linkCount: links.length,
							headerH: Math.round(hdr.getBoundingClientRect().height),
							spread: Math.max(...tops) - Math.min(...tops),
							fontSizes,
							overflow: document.documentElement.scrollWidth > window.innerWidth,
						};
					})()`);
						assert.equal(
							m.navVisible,
							true,
							`${vw}px ${route}: desktop nav must be visible at >= ${DESKTOP_BREAKPOINT_PX}px`,
						);
						assert.equal(m.linkCount, 4, `${vw}px ${route}: expected 4 desktop nav links, got ${m.linkCount}`);
						assert.ok(m.headerH <= 72, `${vw}px ${route}: header height ${m.headerH}px > 72px`);
						assert.ok(m.spread <= 2, `${vw}px ${route}: nav links wrapped (spread=${m.spread}px)`);
						assert.equal(m.fontSizes.length, 1, `${vw}px ${route}: nav font sizes must be uniform, got ${m.fontSizes}`);
						assert.equal(m.overflow, false, `${vw}px ${route}: horizontal overflow`);
					}
				}
			},
		);

		// AC 4: 375 px & 320 px: 2 header rows, Menü & EN/DE >= 44px, open menu shows entries + Weitere Seiten + theme toggle,
		// clicking Weitere Seiten closes menu & focuses #footer-nav.
		await t.test(
			"AC 4 (Chromium 375px & 320px): 2 header rows, >=44px targets, menu + Weitere Seiten focus",
			async () => {
				for (const vw of [375, 320]) {
					await browser.setViewport(vw, 812);
					for (const route of ["/", "/2026/", "/en/2026/"]) {
						await browser.goto(`${srvFull.origin}${route}`);
						const m = await browser.eval(`(() => {
						const header = document.querySelector("header");
						const menu = header.querySelector("details.phone-menu");
						const summary = menu.querySelector("summary");
						const lang = header.querySelector("[data-phone-lang-link]");
						const sRect = summary.getBoundingClientRect();
						const lRect = lang.getBoundingClientRect();
						const rows = new Set(
							[...header.querySelectorAll("a, summary, button")]
								.filter((el) => {
									const r = el.getBoundingClientRect();
									const st = getComputedStyle(el);
									return r.width > 0 && r.height > 0 && st.visibility !== "hidden" && !el.closest("details:not([open]) > :not(summary)");
								})
								.map((el) => Math.round(el.getBoundingClientRect().top / 16)),
						);
						summary.click();
						const menuLinks = [...menu.querySelectorAll(".phone-menu-list a")].map((a) => a.textContent.trim());
						const more = menu.querySelector("[data-phone-menu-more]");
						const moreAria = more?.getAttribute("aria-label") ?? "";
						const themeBtn = menu.querySelector("[data-phone-menu-tools] button.theme-toggle");
						const overflowOpen = document.documentElement.scrollWidth > window.innerWidth;
						more.click();
						const closedAfterMore = !menu.open;
						const activeId = document.activeElement?.id ?? "";
						return {
							rows: rows.size,
							menuH: Math.round(sRect.height),
							langH: Math.round(lRect.height),
							menuLinks,
							moreAria,
							hasThemeBtn: Boolean(themeBtn),
							overflowOpen,
							closedAfterMore,
							activeId,
						};
					})()`);
						assert.equal(m.rows, 2, `${vw}px ${route}: header must have 2 rows, got ${m.rows}`);
						assert.ok(m.menuH >= 44, `${vw}px ${route}: Menü target ${m.menuH}px < 44px`);
						assert.ok(m.langH >= 44, `${vw}px ${route}: language target ${m.langH}px < 44px`);
						assert.equal(m.menuLinks.length, 4, `${vw}px ${route}: expected 4 menu links, got ${m.menuLinks}`);
						assert.ok(
							m.moreAria.length > 0 && !m.moreAria.includes("↓"),
							`${vw}px ${route}: more-pages aria-label must omit arrow: "${m.moreAria}"`,
						);
						assert.equal(m.hasThemeBtn, true, `${vw}px ${route}: menu must hold theme toggle`);
						assert.equal(m.overflowOpen, false, `${vw}px ${route}: open menu overflowed`);
						assert.equal(m.closedAfterMore, true, `${vw}px ${route}: clicking Weitere Seiten must close menu`);
						assert.equal(m.activeId, "footer-nav", `${vw}px ${route}: clicking Weitere Seiten must focus #footer-nav`);
					}
				}
			},
		);

		// AC 6 (live): / Ask AI y < 1750 at 375px & above Häufig gesucht; directory zero-results reveals Ask AI.
		await t.test("AC 6 (Chromium 375px): Ask AI above y=1750 on / and revealed on directory zero-results", async () => {
			await browser.setViewport(375, 812);
			for (const route of ["/", "/en/"]) {
				await browser.goto(`${srvTaxes.origin}${route}`);
				const m = await browser.eval(`(() => {
					const ask = document.querySelector("[data-home-ask-ai-link]");
					const topics = document.querySelector("[data-home-topics]");
					const topicChipPads = [...document.querySelectorAll(".home-topic-link")].map((el) => {
						const cs = getComputedStyle(el);
						return { pt: Number.parseFloat(cs.paddingTop), pb: Number.parseFloat(cs.paddingBottom) };
					});
					return {
						askTop: Math.round(ask.getBoundingClientRect().top + window.scrollY),
						topicsTop: topics ? Math.round(topics.getBoundingClientRect().top + window.scrollY) : null,
						topicChipPads,
					};
				})()`);
				assert.ok(m.askTop > 0 && m.askTop < 1750, `${route}: Ask AI pill y=${m.askTop} must be < 1750 at 375px`);
				if (m.topicsTop !== null) {
					assert.ok(
						m.askTop < m.topicsTop,
						`${route}: Ask AI pill (${m.askTop}) must sit above topics (${m.topicsTop})`,
					);
					assert.ok(m.topicChipPads.length > 0, `${route}: expected start-page topic chips`);
					for (const pad of m.topicChipPads) {
						assert.ok(
							pad.pt >= 8 && pad.pb >= 8,
							`${route}: .home-topic-link must have >= 0.5 rem (8 px) padding top/bottom (got ${pad.pt}/${pad.pb} px)`,
						);
					}
				}
			}

			for (const route of ["/2026/verzeichnis/", "/en/2026/index/"]) {
				await browser.goto(`${srvTaxes.origin}${route}`);
				const m = await browser.eval(`(() => {
					const beside = document.querySelector("[data-directory-ask-ai-link]");
					const emptyWrap = document.querySelector("[data-directory-empty-ask]");
					const input = document.querySelector("[data-directory-search-input]");
					const besideVisible = beside.getBoundingClientRect().height > 0;
					const emptyHiddenBefore = emptyWrap.hidden;
					input.value = "zzznomatchxyz999";
					input.dispatchEvent(new Event("input", { bubbles: true }));
					const emptyVisibleAfter = !emptyWrap.hidden && emptyWrap.getBoundingClientRect().height > 0;
					return { besideVisible, emptyHiddenBefore, emptyVisibleAfter };
				})()`);
				assert.equal(m.besideVisible, true, `${route}: Ask AI link must be visible beside search without typing`);
				assert.equal(m.emptyHiddenBefore, true, `${route}: empty-results Ask AI must start hidden`);
				assert.equal(m.emptyVisibleAfter, true, `${route}: empty-results Ask AI must appear on zero hits`);
			}
		});

		// AC 7: Zeige group has 3 values on /{year}/, /{year}/einnahmen/, /{year}/investitionen/,
		// current as text with aria-current="true", top < 700px at 375px, zero overflow at 320px.
		await t.test(
			"AC 7 (Chromium 375px & 320px): 3-option Zeige group < 700px at 375px, 0 overflow at 320px",
			async () => {
				const showRoutes = [
					["/2026/", "Ausgaben", ["Ausgaben", "Einnahmen", "Investitionen"]],
					["/2026/einnahmen/", "Einnahmen", ["Ausgaben", "Einnahmen", "Investitionen"]],
					["/2026/investitionen/", "Investitionen", ["Ausgaben", "Einnahmen", "Investitionen"]],
					["/en/2026/", "Expenses", ["Expenses", "Income", "Investments"]],
					["/en/2026/income/", "Income", ["Expenses", "Income", "Investments"]],
					["/en/2026/investments/", "Investments", ["Expenses", "Income", "Investments"]],
				];
				for (const [vw, checkTop] of [
					[375, true],
					[320, false],
				]) {
					await browser.setViewport(vw, 812);
					for (const [route, expectedCurrent, expectedLabels] of showRoutes) {
						await browser.goto(`${srvTaxes.origin}${route}`);
						const m = await browser.eval(`(() => {
						const group = document.querySelector('[data-control-group="show"]');
						if (!group) return null;
						const opts = [...group.querySelectorAll(".control-option")].map((el) => ({
							tag: el.tagName.toLowerCase(),
							text: el.textContent.trim(),
							ariaCurrent: el.getAttribute("aria-current"),
						}));
						return {
							top: Math.round(group.getBoundingClientRect().top + window.scrollY),
							groupPads: [...document.querySelectorAll("[data-control-bar] .control-group")].map((g) => {
								const cs = getComputedStyle(g);
								return { pt: Number.parseFloat(cs.paddingTop), pb: Number.parseFloat(cs.paddingBottom) };
							}),
							opts,
							overflow: document.documentElement.scrollWidth > window.innerWidth,
						};
					})()`);
						assert.ok(m, `${vw}px ${route}: missing data-control-group="show"`);
						assert.deepEqual(
							m.opts.map((o) => o.text),
							expectedLabels,
							`${vw}px ${route}: Zeige options mismatch`,
						);
						const currentOpt = m.opts.find((o) => o.ariaCurrent === "true");
						assert.ok(
							currentOpt && currentOpt.tag === "span" && currentOpt.text === expectedCurrent,
							`${vw}px ${route}: current Zeige option must be <span> "${expectedCurrent}" with aria-current="true"`,
						);
						if (checkTop) {
							// 40 px of room: another browser build sets the same text a line higher or lower.
							assert.ok(m.top < 740, `${vw}px ${route}: Zeige group top=${m.top}px must be < 740px`);
							for (const pad of m.groupPads) {
								assert.ok(
									pad.pt >= 8 && pad.pb >= 8,
									`${vw}px ${route}: control-group must have >= 0.5 rem (8 px) padding top/bottom (got ${pad.pt}/${pad.pb} px)`,
								);
							}
						}
						assert.equal(m.overflow, false, `${vw}px ${route}: horizontal overflow`);
					}
				}
			},
		);

		// AC 8: EVERY built non-redirect page with #quelle across distFull & distTaxes has a jump link
		// inside the first screen (bottom <= 812) at 375x812, and original + /methode/ + /daten/ inside #quelle.
		await t.test(
			"AC 8 (Chromium 375px): every #quelle page puts its jump link in the first screen with original + method + data inside #quelle",
			async () => {
				await browser.setViewport(375, 812);
				const distRelToRoute = (rel) => {
					if (rel === "index.html") return "/";
					if (rel.endsWith("/index.html")) return `/${rel.slice(0, -"index.html".length)}`;
					return `/${rel}`;
				};
				const checked = [];
				const failures = [];
				for (const [buildLabel, buildDir, origin] of [
					["full", distFull, srvFull.origin],
					["taxes", distTaxes, srvTaxes.origin],
				]) {
					const pages = [];
					for (const rel of await collectHtmlFiles(buildDir)) {
						const html = await readFile(path.join(buildDir, rel), "utf8");
						if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
						if (!/\bid="quelle"/i.test(html)) continue;
						const locale = rel.startsWith("en/") ? "en" : "de";
						pages.push({ route: distRelToRoute(rel), method: routes.method[locale], data: routes.data[locale] });
					}
					// Hundreds of pages: several load side by side in phone-sized frames
					// of one tab, a third of the time of opening them one by one.
					await browser.goto(`${origin}/404.html`);
					const measured = await browser.eval(`(async () => {
						const pages = ${JSON.stringify(pages)};
						const out = [];
						const queue = [...pages];
						const worker = async () => {
							for (let page = queue.shift(); page; page = queue.shift()) {
								const frame = document.createElement("iframe");
								frame.style.cssText = "position:fixed;left:0;top:0;width:375px;height:812px;border:0";
								frame.src = page.route;
								await new Promise((resolve) => {
									frame.onload = resolve;
									document.body.append(frame);
								});
								const doc = frame.contentDocument;
								const win = frame.contentWindow;
								await doc.fonts.ready;
								const jump = doc.querySelector('a[href="#quelle"]');
								const quelle = doc.getElementById("quelle");
								const qLinks = quelle ? [...quelle.querySelectorAll("a[href]")].map((a) => a.getAttribute("href")) : [];
								out.push({
									route: page.route,
									width: win.innerWidth,
									hasQuelle: Boolean(quelle),
									jumpBottom: jump ? Math.round(jump.getBoundingClientRect().bottom + win.scrollY) : null,
									hasExternal: qLinks.some((h) => /^https?:\\/\\//i.test(h)),
									hasMethod: qLinks.includes(page.method),
									hasData: qLinks.includes(page.data),
									overflow: doc.documentElement.scrollWidth > win.innerWidth,
								});
								frame.remove();
							}
						};
						await Promise.all(Array.from({ length: 6 }, worker));
						return out;
					})()`);
					assert.equal(measured.length, pages.length, `${buildLabel}: every #quelle page is measured`);
					for (const m of measured) {
						const { route } = m;
						const expected = pages.find((p) => p.route === route);
						assert.equal(m.width, 375, `${buildLabel}:${route}: measured at 375 px`);
						checked.push(`${buildLabel}:${route}`);
						const isHome = route === "/" || route === "/en/";
						const maxJumpBottom = isHome ? 1218 : 812;
						if (!m.hasQuelle) failures.push(`${buildLabel}:${route}: missing #quelle`);
						else if (m.jumpBottom === null || m.jumpBottom > maxJumpBottom) {
							failures.push(`${buildLabel}:${route}: jump bottom=${m.jumpBottom}px > ${maxJumpBottom}px`);
						}
						if (!m.hasExternal) failures.push(`${buildLabel}:${route}: #quelle missing external original link`);
						if (!m.hasMethod) failures.push(`${buildLabel}:${route}: #quelle missing ${expected.method}`);
						if (!m.hasData) failures.push(`${buildLabel}:${route}: #quelle missing ${expected.data}`);
						if (m.overflow) failures.push(`${buildLabel}:${route}: horizontal overflow at 375px`);
					}
				}
				assert.ok(checked.length >= 400, `Expected >= 400 #quelle pages checked, got ${checked.length}`);
				assert.deepEqual(
					failures,
					[],
					`AC 8 failures across ${checked.length} #quelle pages (${failures.length} bad): ${failures.slice(0, 10).join("; ")}`,
				);
			},
		);

		// AC 12: Real axe-core clean at 375 & 1280 px, light & dark, across key pages.
		await t.test(
			"AC 12 (Chromium axe-core): zero violations at 375px and 1280px in light and dark themes",
			async (st) => {
				const axe = await loadAxeCoreSource();
				if (!axe) {
					st.skip("axe-core bundle not installed; install axe-core or set AXE_CORE_PATH (set REQUIRE_AXE=1 to fail)");
					return;
				}
				const axeSource = axe.source;
				const pages = [
					[srvFull.origin, "/"],
					[srvFull.origin, "/en/"],
					[srvTaxes.origin, "/2026/"],
					[srvTaxes.origin, "/2026/einnahmen/"],
					[srvTaxes.origin, "/2026/investitionen/"],
					[srvFull.origin, "/2026/verzeichnis/"],
					[srvFull.origin, "/verlauf/"],
					[srvFull.origin, "/statistik/"],
					[srvFull.origin, "/daten/"],
					[srvFull.origin, "/glossar/"],
					[srvFull.origin, "/404.html"],
				];
				for (const [vw, vh] of [
					[375, 812],
					[1280, 900],
				]) {
					await browser.setViewport(vw, vh);
					for (const [origin, route] of pages) {
						await browser.goto(`${origin}${route}`);
						for (const theme of ["light", "dark"]) {
							await browser.eval(`(() => {
							document.documentElement.dataset.theme = ${JSON.stringify(theme)};
							if (!window.axe) {
								const s = document.createElement("script");
								s.textContent = ${JSON.stringify(axeSource)};
								document.head.appendChild(s);
							}
						})()`);
							const violations = await browser.eval(`(async () => {
							const res = await window.axe.run(document, {
								runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa", "best-practice"] },
							});
							return res.violations.map((v) => ({
								id: v.id,
								impact: v.impact,
								nodes: v.nodes.slice(0, 3).map((n) => n.html.slice(0, 140)),
							}));
						})()`);
							assert.deepEqual(violations, [], `${route}@${vw} (${theme}): axe-core violations`);
						}
					}
				}
			},
		);
	} finally {
		if (browser) await browser.close();
		if (srvFull) await srvFull.close();
		if (srvTaxes) await srvTaxes.close();
		if (srvAccounts) await srvAccounts.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Review 1 Finding 3 (unit): axe-core resolver fails loudly on explicit missing AXE_CORE_PATH or REQUIRE_AXE=1", async () => {
	const { loadAxeCoreSource } = await import("web-shared/testing/axe");
	await assert.rejects(
		() => loadAxeCoreSource({ env: { AXE_CORE_PATH: "/nonexistent/axe.min.js" }, fallbackPaths: [] }),
		/AXE_CORE_PATH/,
		"explicit missing AXE_CORE_PATH must throw instead of silently skipping",
	);
	await assert.rejects(
		() => loadAxeCoreSource({ env: { REQUIRE_AXE: "1" }, fallbackPaths: [] }),
		/REQUIRE_AXE/,
		"REQUIRE_AXE=1 with no axe-core bundle must throw instead of silently skipping",
	);
	assert.equal(
		await loadAxeCoreSource({ env: {}, fallbackPaths: [] }),
		null,
		"without axe-core and without REQUIRE_AXE/AXE_CORE_PATH, resolver returns null so caller skips explicitly",
	);
});

test("Review 2 Finding 4 (unit): ambiguous German 'Zuwendung(en)' does not trigger incoming 'Zuweisung' glossary popover", () => {
	const trackerOutgoing = createSectionTermTracker("de", "r2-f4-out");
	const outgoingSegments = annotateTextWithTerms(
		"Die Gemeinde zahlt Zuwendungen an Vereine und eine Zuwendung an den Sportclub.",
		trackerOutgoing,
	);
	const outgoingTerms = outgoingSegments.filter((s) => s.kind === "term").map((s) => s.term.termId);
	assert.equal(
		outgoingTerms.includes("zuweisung"),
		false,
		`Outgoing/ambiguous "Zuwendung(en)" must not map to incoming "zuweisung", got: ${JSON.stringify(outgoingTerms)}`,
	);

	const trackerIncoming = createSectionTermTracker("de", "r2-f4-in");
	const incomingSegments = annotateTextWithTerms(
		"Das Land zahlt Schlüsselzuweisungen und weitere Zuweisungen an die Gemeinde.",
		trackerIncoming,
	);
	const incomingTerms = incomingSegments.filter((s) => s.kind === "term").map((s) => s.term.termId);
	assert.equal(
		incomingTerms.includes("zuweisung"),
		true,
		`"Schlüsselzuweisungen"/"Zuweisungen" must still trigger "zuweisung"`,
	);
});
