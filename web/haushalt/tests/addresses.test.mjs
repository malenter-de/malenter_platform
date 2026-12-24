// End-to-end verification tests for hh-web-addresses (H3, N6, M6):
// 1. Pairwise <main> text comparison between /{year}/… and /{year}/plan/…
//    (DE and EN): where equal, /plan/ is a RedirectPage to the standard address
//    and absent from any sitemap and /llms.txt; where distinct, <main> differs.
// 2. Zero internal links (<a>, hreflang, canonical) point at any redirect
//    (year menu, trail, language switch, trend tables, basis switch, flow, etc.).
// 3. Each year-menu entry's status word matches what the linked target page
//    actually shows (verified against the target page's own data-header-basis),
//    including from /2026/aufgabe/area-2/ -> entry 2025 says "geplant".
// 4. No aria-hidden status word with an sr-only twin in the year menu (N6):
//    one visible word only.
// 5. Year menu closes on Escape and outside click in the inline script (M6),
//    and docs/ideas/haushalt-portal.md documents rules 4 and 14.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSiteToOutDir } from "./helpers/build.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const taxesApiRoot = path.join(pkgRoot, "tests/fixture-taxes/api");

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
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

function routeFromHtmlRel(relPath) {
	if (relPath === "index.html") return "/";
	return `/${relPath.replace(/\/index\.html$/, "")}/`;
}

function stripTags(html) {
	return html
		.replace(/<script\b[^>]*>[\s\S]*?<\/script>/gi, " ")
		.replace(/<style\b[^>]*>[\s\S]*?<\/style>/gi, " ")
		.replace(/<[^>]+>/g, " ")
		.replaceAll("&#39;", "'")
		.replaceAll("&apos;", "'")
		.replaceAll("&quot;", '"')
		.replaceAll("&amp;", "&")
		.replace(/\s+/g, " ")
		.trim();
}

function extractMainText(html) {
	const m = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i);
	return m ? stripTags(m[1]) : null;
}

function extractRedirectTarget(html) {
	const m = html.match(/<meta\b[^>]*http-equiv="refresh"[^>]*content="0;\s*url=([^"]+)"/i);
	return m ? m[1] : null;
}

function extractHeaderBasis(html) {
	const m = html.match(/<span\b[^>]*data-header-basis[^>]*>([\s\S]*?)<\/span>/i);
	return m ? stripTags(m[1]) : null;
}

function parseYearMenuLinks(html) {
	const details = html.match(/<details\b[^>]*class="year-picker[^"]*"[^>]*>([\s\S]*?)<\/details>/i);
	if (!details) return [];
	return [...details[1].matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)].map((m) => {
		const attrs = m[1];
		const inner = m[2];
		const yearMatch = inner.match(/<span\b[^>]*class="year-num[^"]*"[^>]*>\s*(\d{4})\s*<\/span>/i);
		const statusSpans = [...inner.matchAll(/<span\b([^>]*class="year-status-word[^"]*"[^>]*)>([\s\S]*?)<\/span>/gi)];
		return {
			attrs,
			inner,
			href: attrs.match(/\bhref="([^"]+)"/i)?.[1] ?? null,
			statusAttr: attrs.match(/\bdata-year-status="([^"]+)"/i)?.[1] ?? null,
			year: yearMatch ? Number.parseInt(yearMatch[1], 10) : null,
			statusSpans: statusSpans.map((s) => ({ attrs: s[1], text: stripTags(s[2]) })),
			text: stripTags(inner),
		};
	});
}

function toInternalPathname(rawHref) {
	if (!rawHref || rawHref.startsWith("#") || rawHref.startsWith("data:") || rawHref.startsWith("mailto:")) {
		return null;
	}
	if (rawHref.startsWith("/")) {
		return rawHref.split("#")[0].split("?")[0];
	}
	if (/^https?:\/\/haushalt\.malenter\.de\//i.test(rawHref)) {
		return new URL(rawHref).pathname;
	}
	return null;
}

async function verifyBuiltSiteAddresses(apiDir, label) {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, `test-addresses-${label}-`));

	try {
		runAstroBuild(apiDir, distDir);
		const allFiles = await collectFiles(distDir);
		const htmlFiles = allFiles.filter((f) => f.endsWith(".html"));

		const htmlByRoute = new Map();
		const redirectTargetByRoute = new Map();

		for (const rel of htmlFiles) {
			const route = routeFromHtmlRel(rel);
			const html = await readFile(path.join(distDir, rel), "utf8");
			htmlByRoute.set(route, html);
			const target = extractRedirectTarget(html);
			if (target !== null) {
				redirectTargetByRoute.set(route, target);
			}
		}

		// --- Requirement 1: pairwise /{year}/… <-> /{year}/plan/… check, RedirectPage invariants, sitemap & llms.txt ---
		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");
		const sitemapFiles = allFiles.filter((f) => /sitemap.*\.xml$/i.test(f));
		const sitemapTexts = await Promise.all(sitemapFiles.map((f) => readFile(path.join(distDir, f), "utf8")));
		const sitemapPaths = new Set();
		for (const sm of sitemapTexts) {
			for (const m of sm.matchAll(/<loc>([^<]+)<\/loc>|href="([^"]+)"/g)) {
				const rawUrl = m[1] ?? m[2];
				try {
					sitemapPaths.add(new URL(rawUrl).pathname);
				} catch {
					sitemapPaths.add(rawUrl);
				}
			}
		}

		// hh-web-polish Req 12: every redirect stub stays under 3 KB, carries no full page CSS,
		// and names its target (not only the year for subpage redirects).
		for (const [route, target] of redirectTargetByRoute) {
			const html = htmlByRoute.get(route);
			const bytes = Buffer.byteLength(html, "utf8");
			assert.ok(bytes < 3072, `${label}:${route}: redirect stub must stay below 3 KB (got ${bytes} B)`);
			assert.doesNotMatch(
				html,
				/<link\b[^>]*rel="stylesheet"/i,
				`${label}:${route}: redirect stub must carry no external full-page stylesheet`,
			);
			const linkMatch = html.match(/<a\b[^>]*href="([^"]+)"[^>]*>([\s\S]*?)<\/a>/i);
			assert.ok(linkMatch, `${label}:${route}: redirect stub must contain a target link`);
			assert.equal(linkMatch[1], target, `${label}:${route}: redirect link href must match meta refresh target`);
			const linkText = stripTags(linkMatch[2]);
			assert.ok(linkText.length > 0, `${label}:${route}: redirect target link text must be non-empty`);
			assert.match(
				html,
				route.startsWith("/en/") ? /Continue to:/ : /Weiter zu:/,
				`${label}:${route}: redirect stub must lead into the target title`,
			);
			const isYearRootTarget = /^\/(?:en\/)?\d{4}\/(?:plan\/)?$/.test(target);
			if (!isYearRootTarget) {
				assert.doesNotMatch(
					linkText,
					/^(?:Haushalt|Budget)\s+\d{4}(?:\s*\((?:geplant|planned)\))?$/,
					`${label}:${route}: subpage redirect to ${target} must name its target, not only the year (got "${linkText}")`,
				);
			}
		}

		let comparedPairs = 0;
		let planRedirectsChecked = 0;

		for (const [route, html] of htmlByRoute) {
			const planMatch = route.match(/^(\/(?:en\/)?\d{4})\/plan\/(.*)$/);
			if (!planMatch) continue;
			const standardRoute = `${planMatch[1]}/${planMatch[2]}`;
			const redirectTarget = redirectTargetByRoute.get(route);

			if (redirectTarget !== undefined) {
				planRedirectsChecked += 1;
				// RedirectPage invariants: noindex, no <main>, no canonical, one link to non-redirect destination.
				assert.match(
					html,
					/<meta\b[^>]*name="robots"[^>]*content="noindex,\s*nofollow"/i,
					`${label}:${route}: noindex`,
				);
				assert.equal(extractMainText(html), null, `${label}:${route}: redirect must hold no <main>`);
				assert.doesNotMatch(html, /rel="canonical"/i, `${label}:${route}: redirect must carry no canonical`);
				assert.ok(htmlByRoute.has(redirectTarget), `${label}:${route}: redirect target ${redirectTarget} must exist`);
				assert.equal(
					redirectTargetByRoute.has(redirectTarget),
					false,
					`${label}:${route}: redirect target ${redirectTarget} must not be another redirect`,
				);
				// For non-retired /plan/<rest>, redirect points directly to the standard address /{year}/<rest>
				// — except department unit branch nodes, which redirect directly to their unit address (no double redirect).
				const deptUnitMatch = planMatch[2].match(/^(?:amt|department)\/unit-([^/]+)\/$/);
				if (deptUnitMatch) {
					const unitSeg = route.startsWith("/en/") ? "unit" : "einheit";
					const slug = deptUnitMatch[1];
					const validTargets = new Set([
						`${planMatch[1]}/${unitSeg}/${slug}/`,
						`${planMatch[1]}/plan/${unitSeg}/${slug}/`,
					]);
					assert.ok(
						validTargets.has(redirectTarget),
						`${label}:${route}: department unit /plan/ redirect must point directly to its unit page, got ${redirectTarget}`,
					);
				} else if (!/^(?:aufgabe|task)\/$/.test(planMatch[2])) {
					assert.equal(
						redirectTarget,
						standardRoute,
						`${label}:${route}: duplicate /plan/ page must redirect to ${standardRoute}`,
					);
				}
				// Missing from llms.txt and any sitemap.
				assert.equal(llmsTxt.includes(route), false, `${label}:${route}: redirect must not appear in llms.txt`);
				assert.equal(sitemapPaths.has(route), false, `${label}:${route}: redirect must not appear in sitemap`);
			} else {
				const planMain = extractMainText(html);
				assert.ok(planMain && planMain.length > 0, `${label}:${route}: content /plan/ page must have <main>`);
				const standardHtml = htmlByRoute.get(standardRoute);
				if (standardHtml && !redirectTargetByRoute.has(standardRoute)) {
					const standardMain = extractMainText(standardHtml);
					assert.ok(standardMain, `${label}:${standardRoute}: standard page missing <main>`);
					comparedPairs += 1;
					assert.notEqual(
						planMain,
						standardMain,
						`${label}: ${route} and ${standardRoute} have identical <main> text — /plan/ must be a RedirectPage`,
					);
				}
			}
		}

		assert.ok(comparedPairs >= 2, `${label}: expected at least 2 distinct /{year}/ <-> /{year}/plan/ pairs compared`);
		assert.ok(planRedirectsChecked >= 4, `${label}: expected duplicate /plan/ routes to become RedirectPages`);

		// --- Requirements 2, 3, 4: no internal link targets any redirect; honest year menu basis; N6 one visible word ---
		let yearPagesChecked = 0;
		for (const [route, html] of htmlByRoute) {
			if (redirectTargetByRoute.has(route)) continue;

			// Req 2: every <a href>, <link rel="canonical">, <link rel="alternate" hreflang=...> must not point to a redirect.
			for (const m of html.matchAll(/<a\b[^>]*\bhref="([^"]+)"/gi)) {
				const pathname = toInternalPathname(m[1]);
				if (pathname) {
					assert.equal(
						redirectTargetByRoute.has(pathname),
						false,
						`${label}:${route}: internal <a> link points at redirect ${pathname}`,
					);
				}
			}
			for (const m of html.matchAll(/<link\b[^>]*\brel="(?:canonical|alternate)"[^>]*\bhref="([^"]+)"/gi)) {
				const pathname = toInternalPathname(m[1]);
				if (pathname) {
					assert.equal(
						redirectTargetByRoute.has(pathname),
						false,
						`${label}:${route}: <link> points at redirect ${pathname}`,
					);
				}
			}

			// Req 3 & 4: check every entry in the header year menu against the ACTUAL built target page's data-header-basis.
			const menuLinks = parseYearMenuLinks(html);
			if (menuLinks.length === 0) continue;
			yearPagesChecked += 1;

			for (const item of menuLinks) {
				assert.ok(item.href, `${label}:${route}: year menu item ${item.year} missing href`);
				const targetHtml = htmlByRoute.get(item.href);
				assert.ok(targetHtml, `${label}:${route}: year menu target ${item.href} does not exist`);
				assert.equal(
					redirectTargetByRoute.has(item.href),
					false,
					`${label}:${route}: year menu target ${item.href} must not be a redirect`,
				);

				// Req 4 (N6): exactly one visible .year-status-word without aria-hidden, and zero .sr-only twins.
				assert.equal(
					item.statusSpans.length,
					1,
					`${label}:${route}: year ${item.year} must render exactly one .year-status-word`,
				);
				assert.doesNotMatch(
					item.statusSpans[0].attrs,
					/\baria-hidden\b/i,
					`${label}:${route}: N6 — year ${item.year} status word must not carry aria-hidden`,
				);
				assert.doesNotMatch(
					item.inner,
					/\bclass="[^"]*\bsr-only\b/i,
					`${label}:${route}: N6 — year ${item.year} must not carry a hidden sr-only twin`,
				);

				// Req 3: status word and data-year-status match what the linked page actually shows.
				const targetBasisWord = extractHeaderBasis(targetHtml);
				assert.ok(targetBasisWord, `${label}:${item.href}: target page missing data-header-basis`);
				assert.equal(
					item.statusSpans[0].text,
					targetBasisWord,
					`${label}:${route}: year ${item.year} menu word "${item.statusSpans[0].text}" must match linked page ${item.href} basis "${targetBasisWord}"`,
				);
				const expectedStatusAttr = targetBasisWord === "Plan" ? "plan" : "actual";
				assert.equal(
					item.statusAttr,
					expectedStatusAttr,
					`${label}:${route}: year ${item.year} data-year-status must match linked page ${item.href}`,
				);
				// Guard against duplicated status word in stripped text (e.g. "geplant (geplant)").
				const occurrences = item.text.split(targetBasisWord).length - 1;
				assert.equal(
					occurrences,
					1,
					`${label}:${route}: N6 — status word "${targetBasisWord}" must appear once in "${item.text}"`,
				);
			}
		}
		assert.ok(yearPagesChecked >= 40, `${label}: expected >= 40 year pages checked, got ${yearPagesChecked}`);

		return { htmlByRoute, redirectTargetByRoute };
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
}

test("Requirements 1–4 on fixture build: duplicate /plan/ routes redirect, zero links to redirects, honest year menu, no N6 twin", async () => {
	const { redirectTargetByRoute, htmlByRoute } = await verifyBuiltSiteAddresses(fixtureApiRoot, "fixture");

	// Plan-only years (2025, 2026 in fixture) redirect every /plan/ route to its standard address.
	for (const [planRoute, stdRoute] of [
		["/2026/plan/", "/2026/"],
		["/2026/plan/aufgabe/area-2/", "/2026/aufgabe/area-2/"],
		["/2026/plan/amt/", "/2026/amt/"],
		["/2026/plan/einheit/produktbudget-11101/", "/2026/einheit/produktbudget-11101/"],
		["/2025/plan/", "/2025/"],
		["/2025/plan/aufgabe/area-2/", "/2025/aufgabe/area-2/"],
		["/en/2026/plan/", "/en/2026/"],
		["/en/2026/plan/task/area-2/", "/en/2026/task/area-2/"],
		["/en/2025/plan/", "/en/2025/"],
		["/en/2025/plan/task/area-2/", "/en/2025/task/area-2/"],
	]) {
		assert.equal(redirectTargetByRoute.get(planRoute), stdRoute, `${planRoute} must redirect to ${stdRoute}`);
	}

	// Year with both actual and plan (2024) keeps distinct /plan/ pages.
	for (const distinctRoute of [
		"/2024/plan/",
		"/2024/plan/aufgabe/area-2/",
		"/2024/plan/amt/",
		"/2024/plan/einheit/produktbudget-11101/",
		"/en/2024/plan/",
		"/en/2024/plan/task/area-2/",
	]) {
		assert.equal(redirectTargetByRoute.has(distinctRoute), false, `${distinctRoute} must be a distinct content page`);
		assert.ok(htmlByRoute.has(distinctRoute), `${distinctRoute} must exist`);
	}
});

test("Requirements 1–4 on accounts fixture: accounts-only year 2025 keeps /2025/plan/ root, redirects /2025/plan/ subpages, and /2026/aufgabe/area-2/ menu says 2025 'Plan'", async () => {
	const { redirectTargetByRoute, htmlByRoute } = await verifyBuiltSiteAddresses(accountsApiRoot, "accounts");

	// 2025 has annual accounts at root (distinct from /2025/plan/), but plan-only subpages (identical to /2025/...).
	assert.equal(redirectTargetByRoute.has("/2025/plan/"), false, "/2025/plan/ must stay a full content page");
	assert.equal(redirectTargetByRoute.has("/en/2025/plan/"), false, "/en/2025/plan/ must stay a full content page");
	assert.equal(redirectTargetByRoute.get("/2025/plan/aufgabe/"), "/2025/plan/");
	assert.equal(redirectTargetByRoute.get("/en/2025/plan/task/"), "/en/2025/plan/");

	for (const [planSub, stdSub] of [
		["/2025/plan/aufgabe/area-2/", "/2025/aufgabe/area-2/"],
		["/2025/plan/aufgabe/area-1/", "/2025/aufgabe/area-1/"],
		["/2025/plan/amt/", "/2025/amt/"],
		["/2025/plan/einheit/produktbudget-11101/", "/2025/einheit/produktbudget-11101/"],
		["/en/2025/plan/task/area-2/", "/en/2025/task/area-2/"],
		["/en/2025/plan/department/", "/en/2025/department/"],
		["/en/2025/plan/unit/produktbudget-11101/", "/en/2025/unit/produktbudget-11101/"],
	]) {
		assert.equal(redirectTargetByRoute.get(planSub), stdSub, `${planSub} must redirect to ${stdSub}`);
	}

	// Requirement 3 explicit brief test: from /2026/aufgabe/area-2/ (and EN), entry 2025 says "Plan"
	// and links directly to /2025/aufgabe/area-2/ (not the redirect).
	for (const [route, expectedHref, expectedWord] of [
		["/2026/aufgabe/area-2/", "/2025/aufgabe/area-2/", "Plan"],
		["/en/2026/task/area-2/", "/en/2025/task/area-2/", "Plan"],
		// Even from an actual subpage (/2024/aufgabe/area-2/), 2025's subpage shows planned figures -> "Plan".
		["/2024/aufgabe/area-2/", "/2025/aufgabe/area-2/", "Plan"],
		["/en/2024/task/area-2/", "/en/2025/task/area-2/", "Plan"],
	]) {
		const html = htmlByRoute.get(route);
		assert.ok(html, `missing ${route}`);
		const entry2025 = parseYearMenuLinks(html).find((item) => item.year === 2025);
		assert.ok(entry2025, `${route}: missing 2025 in year menu`);
		assert.equal(entry2025.href, expectedHref, `${route}: 2025 must link to ${expectedHref}`);
		assert.equal(entry2025.statusAttr, "plan", `${route}: 2025 data-year-status must be "plan"`);
		assert.equal(entry2025.statusSpans[0]?.text, expectedWord, `${route}: 2025 must say "${expectedWord}"`);
	}

	// Contrast: from /2024/ (root, actual), entry 2025 links to /2025/ (accounts root with planned breakdown)
	// and says "Ergebnis; Aufteilung laut Plan".
	const root2024Menu2025 = parseYearMenuLinks(htmlByRoute.get("/2024/")).find((item) => item.year === 2025);
	assert.equal(root2024Menu2025?.href, "/2025/");
	assert.equal(root2024Menu2025?.statusAttr, "actual");
	assert.equal(root2024Menu2025?.statusSpans[0]?.text, "Ergebnis; Aufteilung laut Plan");

	// hh-web-yearnav Req 2: /2026/ is a plan-only year (not a /plan/ page of a year with both views),
	// so entry 2025 links to 2025's best view (/2025/), NOT /2025/plan/.
	const root2026Menu2025 = parseYearMenuLinks(htmlByRoute.get("/2026/")).find((item) => item.year === 2025);
	assert.equal(root2026Menu2025?.href, "/2025/");
	assert.equal(root2026Menu2025?.statusAttr, "actual");
	assert.equal(root2026Menu2025?.statusSpans[0]?.text, "Ergebnis; Aufteilung laut Plan");

	// Only from a /plan/ page of a year with both views (/2024/plan/) does entry 2025 link to /2025/plan/.
	const plan2024Menu2025 = parseYearMenuLinks(htmlByRoute.get("/2024/plan/")).find((item) => item.year === 2025);
	assert.equal(plan2024Menu2025?.href, "/2025/plan/");
	assert.equal(plan2024Menu2025?.statusAttr, "plan");
	assert.equal(plan2024Menu2025?.statusSpans[0]?.text, "Plan");

	// /2025/plan/ root links to non-redirect subpages (/2025/amt/, /2025/aufgabe/area-2/) and keeps /2025/ switch.
	const plan2025Html = htmlByRoute.get("/2025/plan/");
	assert.ok(plan2025Html.includes('href="/2025/amt/"'), "/2025/plan/ lens switch must target /2025/amt/");
	assert.ok(
		plan2025Html.includes('href="/2025/aufgabe/area-2/#bild"'),
		"/2025/plan/ children must target /2025/aufgabe/area-2/#bild",
	);
	assert.equal(
		plan2025Html.includes('href="/2025/plan/aufgabe/'),
		false,
		"/2025/plan/ must not link to /2025/plan/aufgabe/ redirects",
	);
	assert.equal(
		plan2025Html.includes('href="/2025/plan/amt/'),
		false,
		"/2025/plan/ must not link to /2025/plan/amt/ redirect",
	);
});

test("hh-web-polish Req 13 (addresses on fixture-taxes): income and investment pages obey one-address, zero-link-to-redirect, <3 KB stub and honest year-menu invariants", async () => {
	const { htmlByRoute, redirectTargetByRoute } = await verifyBuiltSiteAddresses(taxesApiRoot, "taxes");

	for (const contentRoute of [
		"/2026/einnahmen/",
		"/2026/einnahmen/steuern/",
		"/2026/einnahmen/zuwendungen/",
		"/2026/investitionen/",
		"/en/2026/income/",
		"/en/2026/income/taxes/",
		"/en/2026/income/transfers/",
		"/en/2026/investments/",
	]) {
		assert.ok(htmlByRoute.has(contentRoute), `taxes: missing ${contentRoute}`);
		assert.equal(redirectTargetByRoute.has(contentRoute), false, `taxes: ${contentRoute} must be a content page`);
	}
	for (const [planStub, stdTarget] of [
		["/2026/plan/einnahmen/", "/2026/einnahmen/"],
		["/2026/plan/einnahmen/steuern/", "/2026/einnahmen/steuern/"],
		["/2026/plan/investitionen/", "/2026/investitionen/"],
		["/en/2026/plan/income/taxes/", "/en/2026/income/taxes/"],
		["/en/2026/plan/investments/", "/en/2026/investments/"],
	]) {
		assert.equal(
			redirectTargetByRoute.get(planStub),
			stdTarget,
			`taxes: duplicate ${planStub} must redirect to ${stdTarget}`,
		);
	}
});

test("Requirement 5 & concept doc: docs/ideas/haushalt-portal.md documents one address per content, honest year menu, and Escape/outside-click dismissal", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	const norm = (s) => s.replace(/\s+/g, " ");
	const rule4 = norm(doc.split("\n4. ")[1]?.split("\n5. ")[0] ?? "");
	assert.match(rule4, /one address per content/i);
	assert.match(rule4, /redirects to the standard address/i);
	assert.match(rule4, /no internal link pointing at the redirect/i);

	const rule14 = norm(doc.split("\n14. ")[1]?.split("\n15. ")[0] ?? "");
	assert.match(rule14, /status word/i);
	assert.match(rule14, /linked page/i);
	assert.match(rule14, /closes on Escape and on a click outside/i);
});
