// End-to-end and browser verification for hh-web-yearnav (Requirements 1–10):
// - Req 1: PlanYears renders on every non-redirect page; neutral pages say "Jahr wählen" / "Choose a year" without neighbours.
// - Req 2: Year menu links target.best; /plan/ only from a /plan/ page of a year that has both views.
// - Req 3: Four status words ("Plan", "Ergebnis", "Ergebnis (vorläufig)", "Ergebnis; Aufteilung laut Plan") match linked page's <main data-basis>, stand beside the button at every width, and inside neighbour links' aria-label.
// - Req 4: Unit pages try best view, else plan view, else nearest ancestor with target-naming fallback text.
// - Req 5: Below 48 rem .header-context is sticky top:0, <= 48 px tall, #bild and headings carry matching scroll-margin-top; Chromium 375 px scrollTo(0, 1500) verifies top in [0, 8].
// - Req 6: Focusable elements before summary.year-picker-summary <= 6 at 1280 px and <= 5 at 375 px.
// - Req 7 & 10: Single ControlBar with labelled fieldset groups, current choice as text with aria-current (not <a>), caption links for "Über die Jahre" / "Verteilung {year}", ControlBar height <= 100 px (1280) / <= 150 px (375), Form toggle group supported without link pills.
// - Req 8: Desktop header "Start · Über die Jahre · Begriffe · Quellen und Daten" (EN counterpart), mobile <details> "Menü" with those 4 + "Methode", closes on Escape & click outside, glossary reachable within 6 tab stops at 375 px.
// - Req 9: 404.html, .htaccess + deploy workflow, /verlauf/ -> /verlauf/aufgabe/ redirect, /glossar/ trail "Start › Begriffe".

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { access, mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
}

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(full, baseDir)));
		} else if (entry.isFile()) {
			files.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

function routeToDistFile(distDir, routePath) {
	if (routePath === "/404.html") return path.join(distDir, "404.html");
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function extractMainBasis(html) {
	return html.match(/<main\b[^>]*\bdata-basis="([^"]+)"/i)?.[1] ?? null;
}

function extractYearMenuLinks(html) {
	const menu = html.match(/<div\b[^>]*data-year-menu[^>]*>([\s\S]*?)<\/div>\s*<\/details>/i)?.[1] ?? "";
	return [...menu.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
		const attrs = m[1];
		const inner = m[2];
		const href = attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? "";
		const year = Number(
			stripTags(inner.match(/<span\b[^>]*class="year-num[^"]*"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? ""),
		);
		const statusWord = stripTags(
			inner.match(/<span\b[^>]*class="year-status-word[^"]*"[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "",
		);
		const fallbackMatch = inner.match(/<span\b[^>]*data-year-fallback-target[^>]*>([\s\S]*)$/i);
		const fallbackNote = fallbackMatch ? stripTags(fallbackMatch[1].replace(/<\/span>\s*$/i, "")) : "";
		const ariaCurrent = attrs.match(/\baria-current="([^"]+)"/i)?.[1] ?? null;
		const ariaLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1] ?? null;
		const isFallback = /\bdata-year-fallback\b/i.test(attrs);
		return { href, year, statusWord, fallbackNote, ariaCurrent, ariaLabel, isFallback };
	});
}

function extractYearNeighbors(html) {
	const nav = html.match(/<nav\b[^>]*class="plan-years[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
	return [...nav.matchAll(/<a\b([^>]*data-year-neighbor="([^"]+)"[^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
		const attrs = m[1];
		return {
			dir: m[2],
			href: attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? "",
			ariaLabel: attrs.match(/\baria-label="([^"]+)"/i)?.[1] ?? "",
			isFallback: /\bdata-year-fallback\b/i.test(attrs),
			text: stripTags(m[3]),
		};
	});
}

test("Requirements 1–10 (built fixture & accounts fixture): year menu, status words, unit targets, control bar, header, 404, redirects, trail, deploy workflow", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-yearnav-"));
	const distFixture = path.join(tmpBase, "dist-fixture");
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const distTaxes = path.join(tmpBase, "dist-taxes");

	try {
		runAstroBuild(fixtureApiRoot, distFixture);
		runAstroBuild(accountsApiRoot, distAccounts);
		runAstroBuild(taxesApiRoot, distTaxes);

		// --- Req 1 & Req 3 (+ hh-web-polish Req 13): every built non-redirect page across fixture, accounts AND fixture-taxes
		// has exactly one nav.plan-years and every menu link's status word matches target <main data-basis> ---
		for (const [label, distDir] of [
			["fixture", distFixture],
			["accounts", distAccounts],
			["taxes", distTaxes],
		]) {
			const allFiles = await collectFiles(distDir);
			const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));
			const htmlCache = new Map();
			for (const rel of htmlFiles) {
				htmlCache.set(rel, await readFile(path.join(distDir, rel), "utf8"));
			}
			const loadRouteHtml = (route) => {
				const rel = path.relative(distDir, routeToDistFile(distDir, route)).split(path.sep).join("/");
				return htmlCache.get(rel);
			};

			let checkedContentPages = 0;
			let checkedRedirectStubs = 0;
			for (const [rel, html] of htmlCache.entries()) {
				// F2: Only genuine minimal RedirectPage stubs (no <header>, no <main>, noindex, 1 <a>) are exempt from nav.plan-years.
				if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) {
					checkedRedirectStubs += 1;
					assert.doesNotMatch(html, /<header\b/i, `${label}:${rel}: redirect stub must hold no <header>`);
					assert.doesNotMatch(html, /<main\b/i, `${label}:${rel}: redirect stub must hold no <main>`);
					assert.match(
						html,
						/<meta\b[^>]*name="robots"[^>]*content="noindex/i,
						`${label}:${rel}: redirect stub must be noindex`,
					);
					assert.equal(
						(html.match(/<a\b/gi) ?? []).length,
						1,
						`${label}:${rel}: redirect stub must hold strictly 1 link`,
					);
					continue;
				}
				checkedContentPages += 1;

				// Req 1: exactly one nav.plan-years on every non-redirect built page.
				const planYearNavs = html.match(/<nav\b[^>]*class="plan-years\b/gi) ?? [];
				assert.equal(
					planYearNavs.length,
					1,
					`${label}:${rel}: expected exactly 1 nav.plan-years, found ${planYearNavs.length}`,
				);
				// L5: explicit role="banner" keeps the banner landmark where mobile CSS uses display: contents on <header>.
				assert.match(
					html,
					/<header\b[^>]*\brole="banner"/i,
					`${label}:${rel}: <header> must carry explicit role="banner" alongside mobile display: contents (L5)`,
				);

				const isEn = rel.startsWith("en/");
				// F3: Verify on EVERY built non-redirect page (DE + EN) that the phone-menu glossary link
				// sits within 6 focusable stops before it (skip links + brand + phone-menu summary + earlier phone links).
				const glossaryHref = isEn ? "/en/glossary/" : "/glossar/";
				const phoneMenuIdx = html.indexOf('class="phone-menu"');
				assert.ok(phoneMenuIdx > 0, `${label}:${rel}: missing phone-menu details`);
				const beforePhoneMenu = html.slice(0, phoneMenuIdx);
				const focusableBeforePhoneSummary = (beforePhoneMenu.match(/<(?:a\b[^>]*href=|button\b|summary\b)/gi) ?? [])
					.length;
				const phoneMenuBody = html.match(/<details\b[^>]*class="phone-menu"[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
				const phoneHrefs = [...phoneMenuBody.matchAll(/<a\b[^>]*href="([^"]+)"/gi)].map((m) => m[1]);
				const glossaryPosInMenu = phoneHrefs.indexOf(glossaryHref);
				assert.ok(glossaryPosInMenu >= 0, `${label}:${rel}: phone menu must contain ${glossaryHref}`);
				const stopsBeforeGlossaryAll = focusableBeforePhoneSummary + 1 + glossaryPosInMenu;
				assert.ok(
					stopsBeforeGlossaryAll <= 6,
					`${label}:${rel}: phone-menu glossary link has ${stopsBeforeGlossaryAll} focusable elements before it (max 6)`,
				);
				const mainBasis = extractMainBasis(html);
				const summaryText = stripTags(
					html.match(/<summary\b[^>]*class="year-picker-summary[^"]*"[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "",
				);
				const neighbors = extractYearNeighbors(html);
				const menuLinks = extractYearMenuLinks(html);
				assert.ok(menuLinks.length >= 2, `${label}:${rel}: year menu must list navigable years`);

				if (mainBasis === null) {
					// Neutral page (no current year): summary reads "Jahr wählen" / "Choose a year", no neighbours, no current mark.
					assert.equal(
						summaryText,
						isEn ? "Choose a year" : "Jahr wählen",
						`${label}:${rel}: neutral page summary must read "${isEn ? "Choose a year" : "Jahr wählen"}"`,
					);
					assert.equal(neighbors.length, 0, `${label}:${rel}: neutral page must have no neighbour links`);
					assert.equal(
						menuLinks.some((l) => l.ariaCurrent !== null),
						false,
						`${label}:${rel}: neutral page must not mark any year as current`,
					);
				} else {
					// Year page: header-basis equals <main data-basis>.
					const headerBasis = stripTags(
						html.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i)?.[1] ?? "",
					);
					assert.equal(
						headerBasis,
						mainBasis,
						`${label}:${rel}: header-basis "${headerBasis}" must equal <main data-basis="${mainBasis}">`,
					);
				}

				// Req 3: every menu link's status word equals the linked page's <main data-basis>,
				// and every neighbour link's aria-label contains that same target status word.
				for (const item of menuLinks) {
					const targetHtml = loadRouteHtml(item.href);
					assert.ok(targetHtml, `${label}:${rel}: year menu target ${item.href} must exist in dist`);
					const targetBasis = extractMainBasis(targetHtml);
					assert.equal(
						item.statusWord,
						targetBasis,
						`${label}:${rel} -> ${item.href}: menu status "${item.statusWord}" must equal target <main data-basis="${targetBasis}">`,
					);
				}
				for (const nb of neighbors) {
					const targetHtml = loadRouteHtml(nb.href);
					assert.ok(targetHtml, `${label}:${rel}: neighbour target ${nb.href} must exist in dist`);
					const targetBasis = extractMainBasis(targetHtml);
					assert.ok(
						nb.ariaLabel.includes(targetBasis),
						`${label}:${rel} neighbour ${nb.href}: aria-label "${nb.ariaLabel}" must contain target status "${targetBasis}"`,
					);
				}
			}
			assert.ok(checkedContentPages > 50, `${label}: expected >50 checked content pages, got ${checkedContentPages}`);
			assert.ok(checkedRedirectStubs >= 2, `${label}: expected redirect stubs verified, got ${checkedRedirectStubs}`);
		}

		// --- Req 2: /2026/ has no /plan/ links; /2024/plan/ links years with both views to /plan/ ---
		const de2026Links = extractYearMenuLinks(await readFile(routeToDistFile(distAccounts, "/2026/"), "utf8"));
		for (const item of de2026Links) {
			assert.equal(
				item.href.includes("/plan/"),
				false,
				`/2026/ menu link for ${item.year} (${item.href}) must not contain /plan/`,
			);
		}
		const de2024PlanLinks = extractYearMenuLinks(await readFile(routeToDistFile(distAccounts, "/2024/plan/"), "utf8"));
		const byYear2024Plan = new Map(de2024PlanLinks.map((l) => [l.year, l]));
		assert.equal(
			byYear2024Plan.get(2025)?.href,
			"/2025/plan/",
			"/2024/plan/ must link 2025 (both views) to /2025/plan/",
		);
		assert.equal(
			byYear2024Plan.get(2024)?.href,
			"/2024/plan/",
			"/2024/plan/ must link 2024 (both views) to /2024/plan/",
		);
		assert.equal(byYear2024Plan.get(2026)?.href, "/2026/", "/2024/plan/ must link 2026 (plan-only) to /2026/");
		assert.equal(byYear2024Plan.get(2023)?.href, "/2023/", "/2024/plan/ must link 2023 (actual-only) to /2023/");

		// --- Req 3: verify all four exact status words on accounts fixture (DE & EN) ---
		assert.equal(extractMainBasis(await readFile(routeToDistFile(distAccounts, "/2026/"), "utf8")), "Plan");
		assert.equal(extractMainBasis(await readFile(routeToDistFile(distAccounts, "/2024/"), "utf8")), "Ergebnis");
		assert.equal(
			extractMainBasis(await readFile(routeToDistFile(distAccounts, "/2023/"), "utf8")),
			"Ergebnis (vorläufig)",
		);
		assert.equal(
			extractMainBasis(await readFile(routeToDistFile(distAccounts, "/2024/aufgabe/area-1/"), "utf8")),
			"Ergebnis (vorläufig)",
		);
		assert.equal(
			extractMainBasis(await readFile(routeToDistFile(distAccounts, "/2025/"), "utf8")),
			"Ergebnis; Aufteilung laut Plan",
		);
		assert.equal(extractMainBasis(await readFile(routeToDistFile(distAccounts, "/en/2026/"), "utf8")), "Plan");
		assert.equal(extractMainBasis(await readFile(routeToDistFile(distAccounts, "/en/2024/"), "utf8")), "Result");
		assert.equal(
			extractMainBasis(await readFile(routeToDistFile(distAccounts, "/en/2023/"), "utf8")),
			"Result (provisional)",
		);
		assert.equal(
			extractMainBasis(await readFile(routeToDistFile(distAccounts, "/en/2025/"), "utf8")),
			"Result; breakdown from plan",
		);

		// --- Req 4: Unit pages try best view -> plan view -> nearest ancestor naming the target ---
		// produktbudget-11101 exists in both plan 2025 and plan 2026 -> unit addresses across all years.
		for (const unitRoutePath of ["/2025/einheit/produktbudget-11101/", "/2026/einheit/produktbudget-11101/"]) {
			const unitSharedLinks = extractYearMenuLinks(await readFile(routeToDistFile(distFixture, unitRoutePath), "utf8"));
			for (const item of unitSharedLinks) {
				assert.match(
					item.href,
					/^\/\d{4}\/einheit\/produktbudget-11101\/$/,
					`${unitRoutePath}: unit existing in all years must link to unit address, got ${item.href}`,
				);
				assert.equal(item.isFallback, false);
			}
		}
		// produktbudget-21199 exists in plan 2025 (2023 best, 2024 plan, 2025 best) but NOT plan 2026 (2024 best, 2026 best):
		// - 2024 must resolve to /2024/plan/einheit/produktbudget-21199/ (best -> plan fallback within unit!)
		// - 2026 must fall back to nearest ancestor (group-2-1, "Schulträgeraufgaben") and name it ("nur Schulträgeraufgaben gesamt")!
		const unit21199Links = new Map(
			extractYearMenuLinks(
				await readFile(routeToDistFile(distFixture, "/2025/einheit/produktbudget-21199/"), "utf8"),
			).map((l) => [l.year, l]),
		);
		assert.equal(
			unit21199Links.get(2024)?.href,
			"/2024/plan/einheit/produktbudget-21199/",
			"Unit missing in 2024 best but present in 2024 plan must link to /2024/plan/einheit/...",
		);
		assert.equal(unit21199Links.get(2024)?.isFallback, false);
		assert.equal(unit21199Links.get(2024)?.statusWord, "Plan");
		assert.equal(unit21199Links.get(2023)?.href, "/2023/einheit/produktbudget-21199/");
		assert.equal(unit21199Links.get(2026)?.href, "/2026/aufgabe/group-2-1/");
		assert.equal(unit21199Links.get(2026)?.isFallback, true);
		assert.equal(
			unit21199Links.get(2026)?.fallbackNote,
			"↑ nur Schulträgeraufgaben gesamt",
			`Unit fallback text must name the ancestor target ("↑ nur Schulträgeraufgaben gesamt"), got "${unit21199Links.get(2026)?.fallbackNote}"`,
		);

		// --- Req 7 & 10: ControlBar structure, current choice as text (not link), caption links, Form toggle support ---
		const de2024Html = await readFile(routeToDistFile(distAccounts, "/2024/"), "utf8");
		assert.match(de2024Html, /data-control-bar/, "/2024/ must render unified ControlBar");
		assert.match(de2024Html, /data-control-group="basis"/, "/2024/ must include Zahlen group");
		assert.match(de2024Html, /data-control-group="lens"/, "/2024/ must include Gliederung group");
		assert.match(de2024Html, /<legend[^>]*>\s*Zahlen\s*<\/legend>/, "ControlBar must show visible label Zahlen");
		assert.match(
			de2024Html,
			/<legend[^>]*>\s*Gliederung\s*<\/legend>/,
			"ControlBar must show visible label Gliederung",
		);
		const controlBarHtml = de2024Html.match(/<section\b[^>]*data-control-bar[^>]*>([\s\S]*?)<\/section>/i)?.[1] ?? "";
		assert.doesNotMatch(
			controlBarHtml,
			/<a\b[^>]*aria-current=/i,
			"Current choice in ControlBar must be text with aria-current, never an <a> link",
		);
		assert.match(
			controlBarHtml,
			/<span\b[^>]*aria-current="true"[^>]*>/i,
			"Current choice in ControlBar must carry aria-current on text element",
		);
		assert.doesNotMatch(de2024Html, /data-view-switch/, "ViewSwitch must be removed from level pages");
		assert.match(
			de2024Html,
			/<div\b[^>]*class="picture-head[^"]*"[^>]*>[\s\S]*?data-picture-trend-link[\s\S]*?Über die Jahre/,
			'"Über die Jahre" must stand as a link at the picture caption',
		);

		const deTrendHtml = await readFile(routeToDistFile(distAccounts, "/verlauf/aufgabe/"), "utf8");
		assert.doesNotMatch(deTrendHtml, /data-view-switch/, "ViewSwitch must be removed from trend pages");
		assert.match(
			deTrendHtml,
			/<div\b[^>]*class="picture-head[^"]*"[^>]*>[\s\S]*?data-picture-distribution-link[\s\S]*?Verteilung 2026/,
			'"Verteilung {year}" must stand as a link at the picture caption on trend pages',
		);

		// Req 10 is verified end-to-end on real built pages (/2024/ and /2026/einheit/produktbudget-11101/) in the Chromium test below.

		// --- Req 8: Desktop header links & phone <details> "Menü" ---
		for (const [route, expectedDesktop, expectedPhone, menuWord] of [
			[
				"/",
				["Start", "Über die Jahre", "Begriffe", "Quellen und Daten"],
				["Start", "Über die Jahre", "Begriffe", "Quellen und Daten", "Methode", "Alle Aufgaben von A bis Z"],
				"Menü",
			],
			[
				"/en/",
				["Home", "Over the years", "Terms", "Sources and data"],
				["Home", "Over the years", "Terms", "Sources and data", "Method", "All tasks from A to Z"],
				"Menu",
			],
		]) {
			const html = await readFile(routeToDistFile(distFixture, route), "utf8");
			const navLinksHtml = html.match(/<nav\b[^>]*class="nav-links[^"]*"[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
			const desktopLabels = [...navLinksHtml.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(desktopLabels, expectedDesktop, `${route}: desktop header links mismatch`);

			const phoneMenuHtml = html.match(/<details\b[^>]*data-phone-menu[^>]*>([\s\S]*?)<\/details>/i)?.[1] ?? "";
			const phoneSummary = stripTags(phoneMenuHtml.match(/<summary\b[^>]*>([\s\S]*?)<\/summary>/i)?.[1] ?? "");
			assert.equal(phoneSummary, menuWord, `${route}: phone menu summary must be "${menuWord}"`);
			const phoneListHtml =
				phoneMenuHtml.match(/<ul\b[^>]*class="phone-menu-list[^"]*"[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
			const phoneLabels = [...phoneListHtml.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => stripTags(m[1]));
			assert.deepEqual(phoneLabels, expectedPhone, `${route}: phone menu links mismatch`);
			const phoneToolsHtml = phoneMenuHtml.match(/<div\b[^>]*data-phone-menu-tools[^>]*>([\s\S]*?)<\/div>/i)?.[1] ?? "";
			assert.match(phoneToolsHtml, /class="phone-menu-lang\b/, `${route}: phone menu must fold in language link`);
			assert.match(phoneToolsHtml, /class="theme-toggle\b/, `${route}: phone menu must fold in theme button`);
		}

		// --- Req 9: 404.html, .htaccess, deploy workflow, /verlauf/ redirect, /glossar/ trail ---
		const html404 = await readFile(path.join(distFixture, "404.html"), "utf8");
		assert.match(html404, /<header\b/, "404.html must include the shared header");
		assert.equal(
			(html404.match(/<nav\b[^>]*class="plan-years\b/gi) ?? []).length,
			1,
			"404.html must include year menu",
		);
		const notFoundLinksHtml = html404.match(/<ul\b[^>]*data-not-found-links[^>]*>([\s\S]*?)<\/ul>/i)?.[1] ?? "";
		const notFoundLabels = [...notFoundLinksHtml.matchAll(/<a\b[^>]*>([\s\S]*?)<\/a>/gi)].map((m) => stripTags(m[1]));
		assert.deepEqual(notFoundLabels, [
			"Start",
			"Über die Jahre",
			"Alle Aufgaben von A bis Z",
			"Begriffe",
			"Quellen und Daten",
		]);

		const htaccess = await readFile(path.join(distFixture, ".htaccess"), "utf8");
		assert.match(htaccess, /ErrorDocument\s+404\s+\/404\.html/, "dist/.htaccess must serve /404.html");
		const workflow = await readFile(path.join(repoRoot, ".github/workflows/haushalt.yml"), "utf8");
		assert.match(workflow, /404\.html/, "deploy workflow must check/serve 404.html");
		assert.match(workflow, /\.htaccess/, "deploy workflow must check .htaccess");

		const verlaufRedirect = await readFile(routeToDistFile(distFixture, "/verlauf/"), "utf8");
		assert.match(verlaufRedirect, /http-equiv="refresh"[^>]*url=\/verlauf\/aufgabe\//i);
		const enTrendRedirect = await readFile(routeToDistFile(distFixture, "/en/trend/"), "utf8");
		assert.match(enTrendRedirect, /http-equiv="refresh"[^>]*url=\/en\/trend\/task\//i);

		const glossarHtml = await readFile(routeToDistFile(distFixture, "/glossar/"), "utf8");
		const glossarTrail = glossarHtml.match(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
		assert.deepEqual(
			[...glossarTrail.matchAll(/<(?:a|span\b[^>]*aria-current="page")[^>]*>([\s\S]*?)<\/(?:a|span)>/gi)].map((m) =>
				stripTags(m[1]),
			),
			["Start", "Begriffe"],
			"/glossar/ must carry the trail Start › Begriffe",
		);
		const enGlossaryHtml = await readFile(routeToDistFile(distFixture, "/en/glossary/"), "utf8");
		const enGlossaryTrail = enGlossaryHtml.match(/<nav\b[^>]*data-trail[^>]*>([\s\S]*?)<\/nav>/i)?.[1] ?? "";
		assert.deepEqual(
			[...enGlossaryTrail.matchAll(/<(?:a|span\b[^>]*aria-current="page")[^>]*>([\s\S]*?)<\/(?:a|span)>/gi)].map((m) =>
				stripTags(m[1]),
			),
			["Home", "Terms"],
			"/en/glossary/ must carry the trail Home › Terms",
		);

		// L3: Production pages render only link and radio groups in ControlBar; no dead "buttons" branch or script handler ships.
		assert.doesNotMatch(
			de2024Html,
			/control-bar-change|data-control-kind="buttons"/,
			"L3: built pages must not ship the dead ControlBar buttons click handler",
		);
		const controlBarSrc = await readFile(path.join(pkgRoot, "src/components/ControlBar.astro"), "utf8");
		assert.doesNotMatch(
			controlBarSrc,
			/kind\??:\s*[^;]*["']buttons["']|groupKind\s*===\s*["']buttons["']/,
			"L3: ControlBar.astro must not carry an unused buttons branch",
		);

		// Confirm obsolete standalone components are removed.
		for (const obsolete of ["BasisControl.astro", "LensSwitch.astro", "ViewSwitch.astro"]) {
			await assert.rejects(access(path.join(pkgRoot, "src/components", obsolete)));
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirements 3, 5, 6, 7, 8, 10 (live Chromium CDP at 1280 px and 375 px): sticky mobile year bar, focusable stops before year/glossary (ux-review-b.md:21), control bar height on every level page, phone menu & Form persistence", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		t.skip("No headless Chromium binary found in PATH or Playwright cache");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-yearnav-cdp-"));
	const distAccounts = path.join(tmpBase, "dist-accounts");

	runAstroBuild(accountsApiRoot, distAccounts);
	const server = await startDistServer(distAccounts);
	const browser = await launchCdpBrowser(chromeBin);

	// Shared JS helper injected per evaluation to count visible focusable elements before a target selector.
	const countFocusableBeforeExpr = (selector) => `(() => {
		const target = document.querySelector(${JSON.stringify(selector)});
		if (!target) return -1;
		const focusSel = 'a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';
		const isHidden = (el) => {
			const st = getComputedStyle(el);
			if (st.display === "none" || st.visibility === "hidden") return true;
			let p = el.parentElement;
			while (p) {
				if (p.tagName === "DETAILS" && !p.hasAttribute("open")) {
					if (!(el.tagName === "SUMMARY" && el.parentElement === p)) return true;
				}
				const ps = getComputedStyle(p);
				if (ps.display === "none" || ps.visibility === "hidden") return true;
				p = p.parentElement;
			}
			return false;
		};
		let count = 0;
		for (const el of document.querySelectorAll(focusSel)) {
			if (target.compareDocumentPosition(el) & Node.DOCUMENT_POSITION_PRECEDING) {
				if (!isHidden(el)) count++;
			}
		}
		return count;
	})()`;

	try {
		const routesToMeasure = [
			"/",
			"/2024/",
			"/2024/aufgabe/area-1/",
			"/2025/",
			"/2025/plan/",
			"/2026/",
			"/2026/einheit/produktbudget-11101/",
			"/verlauf/aufgabe/",
			"/glossar/",
			"/daten/",
			"/404.html",
			"/en/2025/",
			"/en/glossary/",
		];

		// --- Desktop 1280 x 800 ---
		await browser.setViewport(1280, 800);
		for (const route of routesToMeasure) {
			await browser.goto(`${server.origin}${route}`);
			const metrics = await browser.eval(`(() => {
				const stopsBeforeYear = ${countFocusableBeforeExpr("summary.year-picker-summary")};
				const bar = document.querySelector("[data-control-bar]");
				const barHeight = bar ? Math.ceil(bar.getBoundingClientRect().height) : null;
				const navLinksVisible = getComputedStyle(document.querySelector("nav.nav-links")).display !== "none";
				const phoneMenuHidden = getComputedStyle(document.querySelector("details.phone-menu")).display === "none";
				const basisEl = document.querySelector("[data-header-basis]");
				const basisVisible = basisEl ? getComputedStyle(basisEl).display !== "none" && basisEl.getBoundingClientRect().width > 0 : null;
				// hh-web-polish Req 8: header focus order matches visual reading order on desktop too,
				// with year menu preceding language & theme tools.
				const headerVisibleRows = [...document.querySelectorAll("header .nav-inner > *")]
					.filter((el) => {
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") return false;
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => ({ cls: el.className, top: Math.round(el.getBoundingClientRect().top), height: Math.round(el.getBoundingClientRect().height) }));
				const navToolsHidden = getComputedStyle(document.querySelector("header .nav-tools")).display === "none";
				const headerFocusables = [...document.querySelectorAll("header a[href], header button, header summary")]
					.filter((el) => {
						if (el.closest("details:not([open])") && el.tagName !== "SUMMARY") return false;
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") return false;
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => {
						const r = el.getBoundingClientRect();
						return { top: r.top, left: r.left, isYear: el.matches("summary.year-picker-summary"), inTools: Boolean(el.closest(".nav-tools")) };
					});
				const ringOverhangs = (() => {
					const svg = document.querySelector(".ring-svg");
					if (!svg) return [];
					const sr = svg.getBoundingClientRect();
					const bad = [];
					for (const lbl of svg.querySelectorAll(".ring-label")) {
						const lr = lbl.getBoundingClientRect();
						if (lr.width === 0 && lr.height === 0) continue;
						if (lr.left < sr.left - 0.1 || lr.right > sr.right + 0.1 || lr.top < sr.top - 0.1 || lr.bottom > sr.bottom + 0.1) {
							bad.push({ text: lbl.textContent?.trim(), leftDiff: sr.left - lr.left, rightDiff: lr.right - sr.right });
						}
					}
					return bad;
				})();
				return {
					stopsBeforeYear,
					barHeight,
					navLinksVisible,
					phoneMenuHidden,
					basisVisible,
					headerFocusables,
					ringOverhangs,
					sw: document.documentElement.scrollWidth,
					vw: document.documentElement.clientWidth,
				};
			})()`);

			t.diagnostic(
				`1280px ${route}: stopsYear=${metrics.stopsBeforeYear} barHeight=${metrics.barHeight ?? "-"}px sw=${metrics.sw}/${metrics.vw}`,
			);
			assert.deepEqual(metrics.ringOverhangs, [], `1280px ${route}: ring labels must not overhang SVG box`);
			const deskYearIdx = metrics.headerFocusables.findIndex((f) => f.isYear);
			const deskFirstToolIdx = metrics.headerFocusables.findIndex((f) => f.inTools);
			assert.ok(
				deskYearIdx >= 0 && deskFirstToolIdx > deskYearIdx,
				`1280px ${route}: year menu must precede nav-tools in Tab order`,
			);
			for (let i = 1; i < metrics.headerFocusables.length; i++) {
				const prev = metrics.headerFocusables[i - 1];
				const curr = metrics.headerFocusables[i];
				assert.ok(
					curr.top > prev.top + 4 || (Math.abs(curr.top - prev.top) <= 4 && curr.left >= prev.left - 1),
					`1280px ${route}: header Tab order must match visual reading order (step ${i})`,
				);
			}
			assert.ok(
				metrics.stopsBeforeYear >= 0 && metrics.stopsBeforeYear <= 6,
				`1280px ${route}: tab stops before summary.year-picker-summary = ${metrics.stopsBeforeYear} (max 6)`,
			);
			assert.equal(metrics.navLinksVisible, true, `1280px ${route}: desktop nav links must be visible`);
			assert.equal(metrics.phoneMenuHidden, true, `1280px ${route}: phone menu must be hidden on desktop`);
			if (metrics.basisVisible !== null) {
				assert.equal(metrics.basisVisible, true, `1280px ${route}: header-basis must be visible`);
			}
			if (metrics.barHeight !== null) {
				assert.ok(
					metrics.barHeight <= 100,
					`1280px ${route}: ControlBar height ${metrics.barHeight}px must be <= 100px`,
				);
			}
			assert.ok(metrics.sw <= metrics.vw, `1280px ${route}: horizontal overflow ${metrics.sw} > ${metrics.vw}`);
		}

		// --- Mobile 375 x 812 ---
		await browser.setViewport(375, 812);
		for (const route of routesToMeasure) {
			await browser.goto(`${server.origin}${route}`);
			const beforeScroll = await browser.eval(`(() => {
				const ctx = document.querySelector("[data-header-context]");
				const ctxRect = ctx.getBoundingClientRect();
				const stopsBeforeYear = ${countFocusableBeforeExpr("summary.year-picker-summary")};
				const bar = document.querySelector("[data-control-bar]");
				const barHeight = bar ? Math.ceil(bar.getBoundingClientRect().height) : null;
				const barGroups = bar ? bar.querySelectorAll("[data-control-group]").length : 0;
				const basisEl = document.querySelector("[data-header-basis]");
				const basisVisible = basisEl ? getComputedStyle(basisEl).display !== "none" && basisEl.getBoundingClientRect().width > 0 && basisEl.getBoundingClientRect().height > 0 : null;
				const bildEl = document.getElementById("bild");
				const bildMargin = bildEl ? parseFloat(getComputedStyle(bildEl).scrollMarginTop) : null;
				const h1Margin = parseFloat(getComputedStyle(document.querySelector("h1")).scrollMarginTop);
				const headerVisibleRows = [...document.querySelectorAll("header .nav-inner > *")]
					.filter((el) => {
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") return false;
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => ({ cls: el.className, top: Math.round(el.getBoundingClientRect().top), height: Math.round(el.getBoundingClientRect().height) }));
				const navToolsHidden = getComputedStyle(document.querySelector("header .nav-tools")).display === "none";
				const headerFocusables = [...document.querySelectorAll("header a[href], header button, header summary")]
					.filter((el) => {
						if (el.closest("details:not([open])") && el.tagName !== "SUMMARY") return false;
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") return false;
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => {
						const r = el.getBoundingClientRect();
						return { top: r.top, left: r.left, isYear: el.matches("summary.year-picker-summary"), inTools: Boolean(el.closest(".nav-tools")) };
					});
				const controlBarTextSizes = [
					...document.querySelectorAll(
						"[data-control-bar-wrap] .control-group-label, [data-control-bar-wrap] .control-option, [data-control-bar-wrap] .basis-note, [data-control-bar-wrap] .basis-note-link",
					),
				]
					.filter((el) => {
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => ({ cls: el.className, px: parseFloat(getComputedStyle(el).fontSize) }));
				const ringOverhangs = (() => {
					const svg = document.querySelector(".ring-svg");
					if (!svg) return [];
					const sr = svg.getBoundingClientRect();
					const bad = [];
					for (const lbl of svg.querySelectorAll(".ring-label")) {
						const lr = lbl.getBoundingClientRect();
						if (lr.width === 0 && lr.height === 0) continue;
						if (lr.left < sr.left - 0.1 || lr.right > sr.right + 0.1 || lr.top < sr.top - 0.1 || lr.bottom > sr.bottom + 0.1) {
							bad.push({ text: lbl.textContent?.trim(), leftDiff: sr.left - lr.left, rightDiff: lr.right - sr.right });
						}
					}
					return bad;
				})();
				return {
					ctxHeight: Math.round(ctxRect.height),
					headerVisibleRows,
					navToolsHidden,
					stopsBeforeYear,
					barHeight,
					barGroups,
					basisVisible,
					bildMargin,
					h1Margin,
					headerFocusables,
					minControlFontPx:
						controlBarTextSizes.length > 0 ? Math.min(...controlBarTextSizes.map((x) => x.px)) : null,
					controlBarSmall: controlBarTextSizes.filter((x) => x.px < 14),
					ringOverhangs,
					sw: document.documentElement.scrollWidth,
					vw: document.documentElement.clientWidth,
					sh: document.documentElement.scrollHeight,
				};
			})()`);

			t.diagnostic(
				`375px ${route}: headerRows=${beforeScroll.headerVisibleRows.length} ctxHeight=${beforeScroll.ctxHeight}px stopsYear=${beforeScroll.stopsBeforeYear} barHeight=${beforeScroll.barHeight ?? "-"}px(${beforeScroll.barGroups}g) controlFont=${beforeScroll.minControlFontPx ?? "-"}px sw=${beforeScroll.sw}/${beforeScroll.vw}`,
			);
			assert.deepEqual(beforeScroll.ringOverhangs, [], `375px ${route}: ring labels must not overhang SVG box`);
			if (beforeScroll.minControlFontPx !== null) {
				assert.ok(
					beforeScroll.minControlFontPx >= 14,
					`375px ${route}: ControlBar text font ${beforeScroll.minControlFontPx}px must be >= 14px (small=${JSON.stringify(beforeScroll.controlBarSmall)}; hh-web-polish Req 6 / review_1 M2)`,
				);
			}
			// hh-web-colours-2 Req 5: phone header has at most 2 rows at 375 px (.nav-tools folded into phone menu),
			// year menu stays first in Tab order (<= 5 stops), and visual reading order matches Tab order.
			assert.equal(beforeScroll.navToolsHidden, true, `375px ${route}: .nav-tools row must be hidden on phone`);
			assert.ok(
				beforeScroll.headerVisibleRows.length <= 2,
				`375px ${route}: phone header must have at most 2 rows, got ${beforeScroll.headerVisibleRows.length} (${JSON.stringify(beforeScroll.headerVisibleRows)})`,
			);
			const mobYearIdx = beforeScroll.headerFocusables.findIndex((f) => f.isYear);
			assert.ok(mobYearIdx >= 0, `375px ${route}: year menu must be in header Tab order`);
			for (let i = 1; i < beforeScroll.headerFocusables.length; i++) {
				const prev = beforeScroll.headerFocusables[i - 1];
				const curr = beforeScroll.headerFocusables[i];
				assert.ok(
					curr.top > prev.top + 4 || (Math.abs(curr.top - prev.top) <= 4 && curr.left >= prev.left - 1),
					`375px ${route}: header Tab order must match visual reading order (step ${i}: prev=${JSON.stringify(prev)}, curr=${JSON.stringify(curr)})`,
				);
			}

			assert.ok(
				beforeScroll.ctxHeight <= 48,
				`375px ${route}: .header-context height ${beforeScroll.ctxHeight}px must be <= 48px`,
			);
			assert.ok(
				beforeScroll.stopsBeforeYear >= 0 && beforeScroll.stopsBeforeYear <= 5,
				`375px ${route}: tab stops before summary.year-picker-summary = ${beforeScroll.stopsBeforeYear} (max 5)`,
			);
			if (beforeScroll.basisVisible !== null) {
				assert.equal(beforeScroll.basisVisible, true, `375px ${route}: .header-basis must stay visible on mobile`);
			}
			// Req 7 & M1: ControlBar is <= 150 px at 375 px on EVERY level/unit page, including 3-group pages (/2024/, /2025/, /2025/plan/, /en/2025/).
			if (beforeScroll.barHeight !== null) {
				assert.ok(
					beforeScroll.barHeight <= 150,
					`375px ${route}: ControlBar height ${beforeScroll.barHeight}px (${beforeScroll.barGroups} groups) must be <= 150px`,
				);
			}
			assert.ok(
				beforeScroll.h1Margin >= 48,
				`375px ${route}: h1 scroll-margin-top ${beforeScroll.h1Margin}px must clear sticky bar`,
			);
			if (beforeScroll.bildMargin !== null) {
				assert.ok(
					beforeScroll.bildMargin >= 48,
					`375px ${route}: #bild scroll-margin-top ${beforeScroll.bildMargin}px must clear sticky bar`,
				);
			}
			assert.ok(
				beforeScroll.sw <= beforeScroll.vw,
				`375px ${route}: horizontal overflow ${beforeScroll.sw} > ${beforeScroll.vw}`,
			);

			// Req 5: after scrollTo(0, 1500) on every tested route (browsers clamp to max scroll on shorter pages like /404.html),
			// .header-context stays sticky with top in [0, 8] px.
			const scrollCheck = await browser.eval(`(() => {
				window.scrollTo(0, 1500);
				return {
					scrollY: Math.round(window.scrollY),
					top: Math.round(document.querySelector("[data-header-context]").getBoundingClientRect().top),
				};
			})()`);
			assert.ok(scrollCheck.scrollY > 0, `375px ${route}: page must scroll past the brand row`);
			assert.ok(
				scrollCheck.top >= 0 && scrollCheck.top <= 8,
				`375px ${route}: after scrollTo(0, 1500) (y=${scrollCheck.scrollY}) .header-context top=${scrollCheck.top}px must be in [0, 8]`,
			);
			await browser.eval("window.scrollTo(0, 0)");

			// Req 8 & L1: open phone menu -> glossary link has <= 6 focusable elements before it (ux-review-b.md:21 unit; 7th Tab press),
			// Escape closes & restores focus, click outside closes.
			const expectedGlossaryHref = route.startsWith("/en/") ? "/en/glossary/" : "/glossar/";
			const phoneChecks = await browser.eval(`(() => {
				const menu = document.querySelector("details.phone-menu");
				const summary = menu.querySelector("summary");
				summary.click();
				const opened = menu.open;
				const stopsBeforeGlossary = ${countFocusableBeforeExpr(`details.phone-menu a[href="${expectedGlossaryHref}"]`)};
				const langLink = menu.querySelector("[data-phone-menu-tools] a.phone-menu-lang");
				const themeBtn = menu.querySelector("[data-phone-menu-tools] button.theme-toggle");
				const langRect = langLink ? langLink.getBoundingClientRect() : null;
				const themeRect = themeBtn ? themeBtn.getBoundingClientRect() : null;
				const themeBefore = document.documentElement.dataset.theme;
				if (themeBtn) themeBtn.click();
				const themeAfterToggle = document.documentElement.dataset.theme;
				if (themeBtn) themeBtn.click();
				const themeRestored = document.documentElement.dataset.theme;
				const openSw = document.documentElement.scrollWidth;
				const openVw = document.documentElement.clientWidth;
				const glossaryLink = menu.querySelector('a[href="${expectedGlossaryHref}"]');
				glossaryLink.focus();
				document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
				const closedOnEsc = !menu.open;
				const focusRestored = document.activeElement === summary;
				summary.click();
				const reopened = menu.open;
				document.querySelector("h1").click();
				const closedOnOutside = !menu.open;
				return {
					opened,
					stopsBeforeGlossary,
					langTargetOk: Boolean(langRect && langRect.width >= 44 && langRect.height >= 44),
					themeTargetOk: Boolean(themeRect && themeRect.width >= 44 && themeRect.height >= 44),
					themeToggled: themeBefore === "light" && themeAfterToggle === "dark" && themeRestored === "light",
					openOverflow: openSw > openVw,
					closedOnEsc,
					focusRestored,
					reopened,
					closedOnOutside,
				};
			})()`);

			t.diagnostic(
				`375px ${route}: stopsBeforeGlossary=${phoneChecks.stopsBeforeGlossary} (tabPressOrdinal=${phoneChecks.stopsBeforeGlossary + 1})`,
			);
			assert.equal(phoneChecks.opened, true, `375px ${route}: phone menu must open on click`);
			assert.equal(phoneChecks.langTargetOk, true, `375px ${route}: folded language link must meet >= 44px target`);
			assert.equal(phoneChecks.themeTargetOk, true, `375px ${route}: folded theme toggle must meet >= 44px target`);
			assert.equal(phoneChecks.themeToggled, true, `375px ${route}: folded theme toggle must switch light/dark`);
			assert.equal(phoneChecks.openOverflow, false, `375px ${route}: open phone menu must not overflow horizontally`);
			assert.ok(
				phoneChecks.stopsBeforeGlossary >= 0 && phoneChecks.stopsBeforeGlossary <= 6,
				`375px ${route}: glossary link must have <= 6 focusable elements before it (ux-review-b.md:21; got ${phoneChecks.stopsBeforeGlossary})`,
			);
			assert.equal(phoneChecks.closedOnEsc, true, `375px ${route}: phone menu must close on Escape`);
			assert.equal(phoneChecks.focusRestored, true, `375px ${route}: Escape must return focus to phone menu summary`);
			assert.equal(phoneChecks.reopened, true, `375px ${route}: phone menu must reopen`);
			assert.equal(phoneChecks.closedOnOutside, true, `375px ${route}: phone menu must close on click outside`);
		}

		// --- hh-web-polish Req 6 & hh-web-colours-2 Req 5 at 320 px: header <= 2 rows, year menu <= 5 stops,
		// ControlBar >= 14 px without horizontal scroll, ring centre >= 12 px, zero ring-label SVG overhang ---
		await browser.setViewport(320, 640);
		for (const route of ["/2024/", "/2025/", "/2026/", "/2024/aufgabe/area-1/", "/en/2025/"]) {
			await browser.goto(`${server.origin}${route}`);
			const m320 = await browser.eval(`(() => {
				const headerVisibleRows = [...document.querySelectorAll("header .nav-inner > *")]
					.filter((el) => {
						const cs = getComputedStyle(el);
						if (cs.display === "none" || cs.visibility === "hidden") return false;
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => ({ cls: el.className, top: Math.round(el.getBoundingClientRect().top), height: Math.round(el.getBoundingClientRect().height) }));
				const stopsBeforeYear = ${countFocusableBeforeExpr("summary.year-picker-summary")};
				const controlBarTextSizes = [
					...document.querySelectorAll(
						"[data-control-bar-wrap] .control-group-label, [data-control-bar-wrap] .control-option, [data-control-bar-wrap] .basis-note, [data-control-bar-wrap] .basis-note-link",
					),
				]
					.filter((el) => {
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0;
					})
					.map((el) => ({ cls: el.className, px: parseFloat(getComputedStyle(el).fontSize) }));
				const rcLbl = document.querySelector(".rc-lbl");
				const rcParent = document.querySelector(".rc-parent");
				const svg = document.querySelector(".ring-svg");
				const overhangs = [];
				if (svg) {
					const sr = svg.getBoundingClientRect();
					for (const lbl of svg.querySelectorAll(".ring-label")) {
						const lr = lbl.getBoundingClientRect();
						if (lr.width === 0 && lr.height === 0) continue;
						if (lr.left < sr.left - 0.1 || lr.right > sr.right + 0.1 || lr.top < sr.top - 0.1 || lr.bottom > sr.bottom + 0.1) {
							overhangs.push({ text: lbl.textContent?.trim(), leftDiff: sr.left - lr.left, rightDiff: lr.right - sr.right });
						}
					}
				}
				return {
					sw: document.documentElement.scrollWidth,
					vw: document.documentElement.clientWidth,
					headerVisibleRows,
					stopsBeforeYear,
					minControlFontPx:
						controlBarTextSizes.length > 0 ? Math.min(...controlBarTextSizes.map((x) => x.px)) : null,
					controlBarSmall: controlBarTextSizes.filter((x) => x.px < 14),
					rcLblPx: rcLbl ? parseFloat(getComputedStyle(rcLbl).fontSize) : null,
					rcParentPx: rcParent ? parseFloat(getComputedStyle(rcParent).fontSize) : null,
					overhangs,
				};
			})()`);
			t.diagnostic(
				`320px ${route}: headerRows=${m320.headerVisibleRows.length} stopsYear=${m320.stopsBeforeYear} sw=${m320.sw}/${m320.vw} controlFont=${m320.minControlFontPx ?? "-"}px rcLbl=${m320.rcLblPx ?? "-"}px rcParent=${m320.rcParentPx ?? "-"}px overhangs=${m320.overhangs.length}`,
			);
			assert.ok(
				m320.headerVisibleRows.length <= 2,
				`320px ${route}: phone header must have at most 2 rows, got ${m320.headerVisibleRows.length} (${JSON.stringify(m320.headerVisibleRows)})`,
			);
			assert.ok(
				m320.stopsBeforeYear >= 0 && m320.stopsBeforeYear <= 5,
				`320px ${route}: tab stops before summary.year-picker-summary = ${m320.stopsBeforeYear} (max 5)`,
			);
			assert.ok(m320.sw <= m320.vw, `320px ${route}: horizontal overflow ${m320.sw} > ${m320.vw}`);
			if (m320.minControlFontPx !== null) {
				assert.ok(
					m320.minControlFontPx >= 14,
					`320px ${route}: ControlBar text font ${m320.minControlFontPx}px < 14px (small=${JSON.stringify(m320.controlBarSmall)}; review_1 M2)`,
				);
			}
			if (m320.rcLblPx !== null) {
				assert.ok(m320.rcLblPx >= 12, `320px ${route}: .rc-lbl font ${m320.rcLblPx}px < 12px`);
			}
			if (m320.rcParentPx !== null) {
				assert.ok(m320.rcParentPx >= 12, `320px ${route}: .rc-parent font ${m320.rcParentPx}px < 12px`);
			}
			assert.deepEqual(m320.overhangs, [], `320px ${route}: ring labels must not overhang SVG box`);
		}

		// --- Req 10 (live integrated page): Form radio group lives inside ControlBar on level & unit pages,
		// switches ring <-> bars via CSS :has(), and persists across pages via localStorage. ---
		await browser.setViewport(1280, 800);
		await browser.goto(`${server.origin}/2024/`);
		const formLive = await browser.eval(`(() => {
			localStorage.removeItem("picture");
			const bar = document.querySelector("[data-control-bar]");
			const formFs = bar.querySelector('fieldset[data-control-group="form"][data-control-kind="radios"][data-picture-switch]');
			const explorerSwitch = document.querySelector("[data-level-explorer] [data-picture-switch]");
			const legend = formFs.querySelector("legend");
			const legendText = legend.textContent.trim();
			const opt0 = formFs.querySelector(".control-radio-option");
			const radiusPx = Number.parseFloat(getComputedStyle(opt0).borderTopLeftRadius) || 0;
			const picsBefore = getComputedStyle(document.querySelector(".pics")).display;
			const barsInput = formFs.querySelector('input[value="bars"]');
			barsInput.click();
			barsInput.dispatchEvent(new Event("change", { bubbles: true }));
			const picsAfterBars = getComputedStyle(document.querySelector(".pics")).display;
			const storedAfterBars = localStorage.getItem("picture");
			const rootAttrAfterBars = document.documentElement.dataset.picture || null;
			return {
				hasFormInBar: Boolean(formFs),
				hasDuplicateInExplorer: Boolean(explorerSwitch),
				legendText,
				radiusPx,
				picsBefore,
				picsAfterBars,
				storedAfterBars,
				rootAttrAfterBars,
			};
		})()`);
		assert.equal(formLive.hasFormInBar, true, "Req 10: /2024/ must host Form radio group inside ControlBar");
		assert.equal(formLive.hasDuplicateInExplorer, false, "Req 10: LevelExplorer must not duplicate Form switch");
		assert.equal(formLive.legendText, "Form", 'Req 10: Form group legend must read "Form"');
		assert.ok(formLive.radiusPx < 20, `Req 10: Form option radius ${formLive.radiusPx}px must not be pill-shaped`);
		assert.notEqual(formLive.picsBefore, "none", "Req 10: ring starts visible");
		assert.equal(formLive.picsAfterBars, "none", "Req 10: selecting Balken in ControlBar hides ring via :has()");
		assert.equal(formLive.storedAfterBars, "bars", "Req 10: selecting Balken persists in localStorage");
		assert.equal(formLive.rootAttrAfterBars, "bars", "Req 10: root dataset.picture set to bars");

		// Navigate to unit page: Form switch sits directly at the picture (M8), persisted bars mode is active immediately,
		// and switching back to Kreis restores the ring.
		await browser.goto(`${server.origin}/2026/einheit/produktbudget-11101/`);
		const unitFormLive = await browser.eval(`(() => {
			const pic = document.querySelector("[data-unit-picture-section]");
			const formFs = pic.querySelector('fieldset[data-control-group="form"][data-control-kind="radios"]');
			const picsInitial = getComputedStyle(document.querySelector(".pics")).display;
			const barsChecked = formFs.querySelector('input[value="bars"]').checked;
			const ringInput = formFs.querySelector('input[value="ring"]');
			ringInput.click();
			ringInput.dispatchEvent(new Event("change", { bubbles: true }));
			const picsAfterRing = getComputedStyle(document.querySelector(".pics")).display;
			const storedAfterRing = localStorage.getItem("picture");
			return { picsInitial, barsChecked, picsAfterRing, storedAfterRing };
		})()`);
		assert.equal(unitFormLive.picsInitial, "none", "Req 10: bars mode persists onto unit page");
		assert.equal(unitFormLive.barsChecked, true, "Req 10: unit page Form radio reflects persisted bars mode");
		assert.notEqual(unitFormLive.picsAfterRing, "none", "Req 10: switching back to Kreis restores ring");
		assert.equal(unitFormLive.storedAfterRing, null, "Req 10: returning to Kreis clears localStorage key");
	} finally {
		await browser.close();
		await server.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
