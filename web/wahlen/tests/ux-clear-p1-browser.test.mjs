// End-to-end acceptance tests for wa-ux-clear (P1: right, reachable, lighter):
// - Req 1 & 10: 5-item menu in exact order at 390 px (in-place <details>) and 1280 px, DE & EN,
//   exact aria-current (incl. turnout -> "Über die Jahre"), omitted when data is absent.
// - Req 2: Compact 3-column footer with sister portal links from instance.toml (incl. optional
//   [portals.termine]), no "Verlauf: ..." links, compact height at 390 px.
// - Req 3 & 10: /wahlen/ with 60 elections stays < 3,000 px at 390 px, dashed seats_only buttons,
//   folded gaps, and built .htaccess redirects every dropped /wahlen/<kind>/ and /verlauf/.
// - Req 5 & 6: Normal counting basis stays silent; exception appears at most once per page with
//   this municipality's strongest-party pair; zero jargon ("gleich gezählt", "gemischt") or
//   repeated "Verlässt dieses Portal" boilerplate across all built HTML pages.
// - Req 8: Seats-only municipal election links to /gemeindevertretung/#earlier-heading (never
//   to a history lacking it), and omits the link when no council exists.
// - Req 9 & 10: Reflow at 320 px with ALL <details> opened, 390 px at 200% text size, every
//   interactive target outside running text >= 24 px, and zero duplicate data-finding-key per page.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { formatPercent } from "../src/lib/format.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startStaticServer } from "./helpers/chrome.mjs";

const ARS = "039990001001";
const chromeBin = findHeadlessChrome();
let distDir;
let server;
let browser;
let axeSource = null;

async function listHtmlFiles(dir, rel = "") {
	const entries = await readdir(path.join(dir, rel), { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const next = rel ? `${rel}/${entry.name}` : entry.name;
		if (entry.isDirectory()) out.push(...(await listHtmlFiles(dir, next)));
		else if (entry.name.endsWith(".html")) out.push(next);
	}
	return out.sort();
}

/** Match a request path (without leading slash) against Apache RewriteRule lines in .htaccess. */
function matchHtaccessRedirect(htaccess, requestPath) {
	const clean = requestPath.replace(/^\/+/, "");
	for (const line of htaccess.split(/\r?\n/)) {
		const m = line.match(/^\s*RewriteRule\s+(\S+)\s+(\S+)\s+\[([^\]]+)\]/);
		if (!m) continue;
		const [, pattern, target, flags] = m;
		if (!flags.includes("R=") || pattern === "^(.*)$") continue;
		if (new RegExp(pattern).test(clean)) {
			const code = Number(flags.match(/R=(\d+)/)?.[1] ?? 302);
			return { target, code };
		}
	}
	return null;
}

before(async () => {
	distDir = ensureFixtureDist();
	if (!chromeBin) return;
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("Req 1 & 10: 5-item menu in exact order at 390 and 1280 px (DE & EN) with exact aria-current", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const cases = [
		{
			locale: "de",
			expectedDesktop: ["Wahlen", "Orte", "Über die Jahre", "Gemeindevertretung", "Termine"],
			expectedPhone: ["Start", "Wahlen", "Orte", "Über die Jahre", "Gemeindevertretung", "Termine"],
			activeMap: [
				["/wahlen/", "Wahlen"],
				["/wahl/bundestagswahl-2025/", "Wahlen"],
				["/orte/", "Orte"],
				["/ort/oberdorf/", "Orte"],
				["/verlauf/bundestag/", "Über die Jahre"],
				["/verlauf/wahlbeteiligung/", "Über die Jahre"],
				["/gemeindevertretung/", "Gemeindevertretung"],
				["/termine/", "Termine"],
			],
		},
		{
			locale: "en",
			expectedDesktop: ["Elections", "Places", "Over the years", "Council", "Dates"],
			expectedPhone: ["Home", "Elections", "Places", "Over the years", "Council", "Dates"],
			activeMap: [
				["/en/elections/", "Elections"],
				["/en/places/", "Places"],
				["/en/history/federal/", "Over the years"],
				["/en/history/turnout/", "Over the years"],
				["/en/municipal-council/", "Council"],
				["/en/dates/", "Dates"],
			],
		},
	];

	for (const c of cases) {
		// 1280 px desktop order and exact aria-current on every page type.
		await browser.setViewport(1280, 900);
		for (const [route, expectedActive] of c.activeMap) {
			await browser.goto(`${server.origin}${route}`);
			const nav = await browser.eval(`(() => {
				const links = [...document.querySelectorAll(".wa-nav a")];
				return {
					labels: links.map((a) => a.textContent.trim()),
					active: links.filter((a) => Boolean(a.getAttribute("aria-current"))).map((a) => a.textContent.trim()),
				};
			})()`);
			assert.deepEqual(nav.labels, c.expectedDesktop, `${route} @1280: desktop menu order mismatch`);
			assert.deepEqual(nav.active, [expectedActive], `${route} @1280: aria-current mismatch`);
		}

		// 390 px phone: in-place <details> menu opens without jumping to footer, exact order, >= 44 px tap targets.
		await browser.setViewport(390, 844);
		await browser.goto(`${server.origin}${c.activeMap[0][0]}`);
		const phoneMenu = await browser.eval(`(() => {
			const menu = document.querySelector("details.wa-mobile-menu");
			const summary = menu?.querySelector("summary");
			const beforeScrollY = window.scrollY;
			const initiallyClosed = Boolean(menu && !menu.open);
			summary?.click();
			const afterScrollY = window.scrollY;
			const links = [...(menu?.querySelectorAll("a") ?? [])];
			return {
				hasDetailsMenu: Boolean(menu),
				initiallyClosed,
				openedInPlace: Boolean(menu?.open) && Math.abs(afterScrollY - beforeScrollY) < 5,
				labels: links.map((a) => a.textContent.trim()),
				minHeight: Math.min(...links.map((a) => a.getBoundingClientRect().height)),
				summaryHeight: summary ? summary.getBoundingClientRect().height : 0,
				hasOldFooterJump: Boolean(document.querySelector('header a[href="#site-footer"]')),
			};
		})()`);
		assert.equal(phoneMenu.hasDetailsMenu, true, `${c.locale} @390: missing in-place mobile <details> menu`);
		assert.equal(phoneMenu.initiallyClosed, true, `${c.locale} @390: phone menu must start closed`);
		assert.equal(phoneMenu.openedInPlace, true, `${c.locale} @390: phone menu must open in place`);
		assert.equal(phoneMenu.hasOldFooterJump, false, `${c.locale} @390: old footer jump must be gone`);
		assert.deepEqual(phoneMenu.labels, c.expectedPhone, `${c.locale} @390: phone menu entries mismatch`);
		assert.ok(phoneMenu.summaryHeight >= 44, `${c.locale} @390: menu toggle height ${phoneMenu.summaryHeight} < 44`);
		assert.ok(phoneMenu.minHeight >= 44, `${c.locale} @390: phone menu item height ${phoneMenu.minHeight} < 44`);
	}
});

test("Req 2: compact 3-column footer reads sister portals from instance.toml (incl. optional calendar)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	// Default fixture footer: 3 groups, no "Verlauf:", budget link from [portal].site, compact height at 390 px.
	await browser.setViewport(390, 844);
	await browser.goto(`${server.origin}/`);
	const foot = await browser.eval(`(() => {
		const el = document.querySelector("footer.site-foot");
		const groups = [...el.querySelectorAll(".foot-group")].map((g) => ({
			heading: g.querySelector("h2")?.textContent?.trim() ?? "",
			links: [...g.querySelectorAll("a")].map((a) => ({ text: a.textContent.trim(), href: a.getAttribute("href") })),
		}));
		return {
			height: Math.round(el.getBoundingClientRect().height),
			text: el.textContent,
			groups,
		};
	})()`);
	assert.equal(foot.groups.length, 3, "Footer must keep 3 groups");
	assert.doesNotMatch(foot.text, /Verlauf:/, "Footer must not repeat 'Verlauf: ...' links");
	assert.ok(
		foot.groups[1].links.some((l) => l.href === "https://haushalt.erlenhagen.example/"),
		"Footer must link to budget sister portal from instance.toml [portal].site",
	);
	assert.ok(foot.height < 520, `Footer at 390 px must stay compact (< 520 px), got ${foot.height} px`);

	// Instance with [portals.termine].site adds the calendar sister-portal link in DE and EN.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-p1-footer-cal-"));
	const instPath = path.join(tmpBase, "instance.toml");
	const outDir = path.join(tmpBase, "dist");
	try {
		const baseToml = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
		await writeFile(instPath, `${baseToml}\n[portals.termine]\nsite = "https://kalender.erlenhagen.example"\n`, "utf8");
		const res = runWahlenBuild(fixtureApiDir, outDir, { WAHLEN_INSTANCE_FILE: instPath });
		assert.equal(res.status, 0, `Calendar-sister build failed:\n${res.stderr}`);
		const deHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const enHtml = await readFile(path.join(outDir, "en/index.html"), "utf8");
		assert.match(deHtml, /href="https:\/\/kalender\.erlenhagen\.example\/"/, "DE footer must include calendar link");
		assert.match(
			enHtml,
			/href="https:\/\/kalender\.erlenhagen\.example\/en\/"/,
			"EN footer must localize calendar link",
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 3, 8 & 10: 60-election /wahlen/ < 3,000 px at 390 px, seats-only links, and .htaccess redirects", async () => {
	// 1. Check built .htaccess redirects for fixture (federal, european, municipal_council published; others empty).
	const htaccess = await readFile(path.join(distDir, ".htaccess"), "utf8");
	assert.deepEqual(matchHtaccessRedirect(htaccess, "/verlauf/"), { target: "/verlauf/bundestag/", code: 302 });
	assert.deepEqual(matchHtaccessRedirect(htaccess, "/en/history/"), { target: "/en/history/federal/", code: 302 });
	for (const [oldPath, expectedTarget] of [
		["/wahlen/bundestag/", "/verlauf/bundestag/"],
		["/wahlen/europa/", "/verlauf/europa/"],
		["/wahlen/gemeinde/", "/verlauf/gemeinde/"],
		["/wahlen/landtag/", "/wahlen/"],
		["/wahlen/kreistag/", "/wahlen/"],
		["/wahlen/buergermeister/", "/wahlen/"],
		["/wahlen/landrat/", "/wahlen/"],
		["/en/elections/federal/", "/en/history/federal/"],
		["/en/elections/european/", "/en/history/european/"],
		["/en/elections/municipal-council/", "/en/history/municipal-council/"],
		["/en/elections/state/", "/en/elections/"],
		["/en/elections/district-council/", "/en/elections/"],
		["/en/elections/mayor/", "/en/elections/"],
		["/en/elections/district-administrator/", "/en/elections/"],
	]) {
		assert.deepEqual(
			matchHtaccessRedirect(htaccess, oldPath),
			{ target: expectedTarget, code: 301 },
			`.htaccess redirect mismatch for ${oldPath}`,
		);
	}

	// 2. Build a 60-election synthetic instance (6 kinds x 10 elections, incl. seats_only municipal election).
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-p1-60-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let sixtyServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const baseDir = path.join(apiDir, `v1/elections/${ARS}`);
		const catPath = path.join(baseDir, "..", `${ARS}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const euProto = JSON.parse(await readFile(path.join(baseDir, "elections/europawahl-2024.json"), "utf8"));
		const gemProto = JSON.parse(await readFile(path.join(baseDir, "elections/gemeindewahl-2023.json"), "utf8"));

		const specs = [
			["federal", "bundestagswahl", "Bundestagswahl", "Federal election", 14, false],
			["state", "landtagswahl", "Landtagswahl", "State election", 12, false],
			["european", "europawahl", "Europawahl", "European election", 10, false],
			["district_council", "kreistagswahl", "Kreistagswahl", "County council election", 10, false],
			["municipal_council", "gemeindewahl", "Gemeindewahl", "Municipal council election", 10, true],
			["mayor", "buergermeisterwahl", "Bürgermeisterwahl", "Mayoral election", 4, false],
		];

		const existing = new Set(cat.elections.map((e) => e.slug));
		let seatsOnlySlug = null;
		for (const [kind, prefix, deName, enName, count, allowSeatsOnly] of specs) {
			for (let i = 0; i < count; i++) {
				const yr = 2024 - i * 4;
				const slug = `${prefix}-${yr}`;
				if (existing.has(slug)) continue;
				existing.add(slug);
				const isSeatsOnly = allowSeatsOnly && i >= 2;
				if (isSeatsOnly && !seatsOnlySlug) seatsOnlySlug = slug;
				const ref = {
					slug,
					kind,
					date: `${yr}-05-12`,
					round: 1,
					title: { de: `${deName} ${yr}`, en: `${enName} ${yr}` },
					result_status: "final",
					coverage: isSeatsOnly ? "seats_only" : "municipality",
				};
				cat.elections.push(ref);
				const detail = isSeatsOnly
					? {
							...structuredClone(gemProto),
							election: ref,
							previous: null,
							next: null,
							result: [],
							ballot_box_result: [],
							places: [],
							units: [],
						}
					: {
							...structuredClone(euProto),
							election: ref,
							previous: null,
							next: null,
						};
				await writeFile(path.join(baseDir, `elections/${slug}.json`), JSON.stringify(detail), "utf8");
			}
		}
		cat.elections.sort((a, b) => b.date.localeCompare(a.date));
		await writeFile(catPath, JSON.stringify(cat), "utf8");
		const euHistory = JSON.parse(await readFile(path.join(baseDir, "history/european.json"), "utf8"));
		for (const extraKind of ["state", "district_council", "mayor"]) {
			await writeFile(
				path.join(baseDir, `history/${extraKind}.json`),
				JSON.stringify({ ...structuredClone(euHistory), kind: extraKind }),
				"utf8",
			);
		}
		assert.ok(cat.elections.length >= 60, `Expected >= 60 elections, got ${cat.elections.length}`);
		assert.ok(seatsOnlySlug, "Expected at least one seats_only municipal election");

		// Include seatsOnlySlug in council.earlier so Req 8's council history link targets an existing strip.
		const councilPath = path.join(baseDir, "council.json");
		const council = JSON.parse(await readFile(councilPath, "utf8"));
		council.earlier.unshift({
			...structuredClone(council.earlier[0]),
			election: seatsOnlySlug,
			date: `${seatsOnlySlug.slice(-4)}-05-12`,
		});
		await writeFile(councilPath, JSON.stringify(council), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `60-election build failed:\n${res.stderr}`);

		// Req 8: seats_only municipal election links to /gemeindevertretung/#earlier-heading, NOT /verlauf/gemeinde/.
		const seatsDe = await readFile(path.join(outDir, `wahl/${seatsOnlySlug}/index.html`), "utf8");
		const seatsEn = await readFile(path.join(outDir, `en/election/${seatsOnlySlug}/index.html`), "utf8");
		assert.match(
			seatsDe,
			/data-election-history-link[^>]*href="\/gemeindevertretung\/#earlier-heading"|href="\/gemeindevertretung\/#earlier-heading"[^>]*data-election-history-link/,
		);
		assert.match(
			seatsEn,
			/data-election-history-link[^>]*href="\/en\/municipal-council\/#earlier-heading"|href="\/en\/municipal-council\/#earlier-heading"[^>]*data-election-history-link/,
		);
		assert.doesNotMatch(seatsDe, /data-election-history-link[^>]*href="\/verlauf\/gemeinde\//);

		if (chromeBin) {
			sixtyServer = await startStaticServer(outDir);
			await browser.setViewport(390, 844);
			await browser.goto(`${sixtyServer.origin}/wahlen/`);
			const metrics = await browser.eval(`(() => ({
				scrollHeight: document.documentElement.scrollHeight,
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				buttonCount: document.querySelectorAll("[data-election-row]").length,
				dashedSeatsCount: document.querySelectorAll("a.ybtn.seats").length,
				gapsClosed: !document.querySelector("[data-gaps-section]")?.open,
			}))()`);
			assert.equal(metrics.overflow, false, "60-election /wahlen/ must not overflow at 390 px");
			assert.ok(metrics.buttonCount >= 60, `Expected >= 60 election buttons, got ${metrics.buttonCount}`);
			assert.ok(metrics.dashedSeatsCount >= 1, "Seats-only elections must render dashed .ybtn.seats buttons");
			assert.equal(metrics.gapsClosed, true, "Gaps fold must start closed");
			assert.ok(
				metrics.scrollHeight < 3000,
				`60-election /wahlen/ at 390 px must stay < 3,000 px, got ${metrics.scrollHeight} px`,
			);
		}
	} finally {
		await sixtyServer?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 5, 6 & 10: counting basis once per page with strongest-party pair, zero jargon, zero duplicate findings", async () => {
	const htmlFiles = await listHtmlFiles(distDir);
	assert.ok(htmlFiles.length >= 40);

	const btw25 = JSON.parse(
		await readFile(path.join(fixtureApiDir, `v1/elections/${ARS}/elections/bundestagswahl-2025.json`), "utf8"),
	);
	const leaderTotal = btw25.result[0].options[0];
	const leaderBox = btw25.ballot_box_result[0].options.find((o) => o.party_key === leaderTotal.party_key);
	assert.ok(leaderTotal && leaderBox, "Fixture must have matching ballot-box & total leader");

	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const mainHtml = html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? html;

		// Req 5: exception at most once per page.
		const basisCount = [...mainHtml.matchAll(/data-counting-basis=/g)].length;
		assert.ok(basisCount <= 1, `${rel}: expected at most 1 counting-basis disclosure per page, got ${basisCount}`);

		// Req 5 & 6: zero banned jargon or repeated leaving-portal boilerplate on resident pages.
		const isMethod = rel.startsWith("methode/") || rel.startsWith("en/method/");
		if (!isMethod) {
			assert.doesNotMatch(mainHtml, /gleich gezählt|counted the same way/i, `${rel}: banned counting jargon`);
			assert.doesNotMatch(mainHtml, /\bgemischt\b/i, `${rel}: banned 'gemischt' jargon`);
		}
		assert.doesNotMatch(html, /Verlässt dieses Portal|Leaves this portal/i, `${rel}: leaving notice must be dropped`);

		// Req 10: no two blocks on a page carry the same data-finding-key.
		const keys = [...mainHtml.matchAll(/data-finding-key="([^"]+)"/g)].map((m) => m[1]);
		assert.equal(
			new Set(keys).size,
			keys.length,
			`${rel}: duplicate data-finding-key on one page: ${JSON.stringify(keys)}`,
		);
	}

	// Req 5: ballot-box explanation carries this municipality's strongest-party pair from the answers.
	const btwHtml = await readFile(path.join(distDir, "wahl/bundestagswahl-2025/index.html"), "utf8");
	const basisHtml = btwHtml.match(/<details[^>]*data-counting-basis="ballot_box"[\s\S]*?<\/details>/)?.[0] ?? "";
	assert.ok(basisHtml.length > 0, "bundestagswahl-2025 must show ballot_box CountingBasis on places strip");
	assert.ok(basisHtml.includes("Nur Stimmen aus dem Wahllokal."), "DE ballot-box heading must match Concept §5");
	assert.ok(basisHtml.includes(leaderTotal.printed_short), "Ballot-box explanation must name strongest party");
	assert.ok(
		basisHtml.includes(formatPercent(leaderTotal.share_percent, "de")),
		`Ballot-box explanation must quote municipality total share (${formatPercent(leaderTotal.share_percent, "de")})`,
	);
	assert.ok(
		basisHtml.includes(formatPercent(leaderBox.share_percent, "de")),
		`Ballot-box explanation must quote municipality ballot-box share (${formatPercent(leaderBox.share_percent, "de")})`,
	);
});

test("Req 9: 320 px with all folds open, 390 px with 200% text scaling, and >= 24 px targets on every page type", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const pageTypes = [
		"/",
		"/wahlen/",
		"/wahl/bundestagswahl-2025/",
		"/orte/",
		"/ort/oberdorf/",
		"/verlauf/bundestag/",
		"/verlauf/wahlbeteiligung/",
		"/gemeindevertretung/",
		"/termine/",
		"/abstimmungen/",
		"/daten/",
		"/methode/",
		"/glossar/",
	];

	for (const route of pageTypes) {
		// 1. 320 px with ALL <details> opened -> zero horizontal overflow & >= 24 px interactive targets.
		await browser.setViewport(320, 900);
		await browser.goto(`${server.origin}${route}`);
		const audit320 = await browser.eval(`(() => {
			for (const d of document.querySelectorAll("details")) {
				if (!d.classList.contains("wa-mobile-menu")) d.open = true;
			}
			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			const tooSmall = [];
			const isInRunningProse = (el) => {
				const p = el.closest("p");
				if (!p) return false;
				// A link standing alone in a <p> (e.g. a card footer or CSV bar) is NOT running prose
				// and MUST satisfy the 24 px target minimum; only skip links surrounded by prose text.
				for (const node of p.childNodes) {
					if (node.nodeType === Node.TEXT_NODE && node.textContent.trim().length > 0) return true;
					if (node.nodeType === Node.ELEMENT_NODE && node !== el && !node.contains(el)) {
						if (!node.matches("a, button, summary, input, select, .csv-meta") && node.textContent.trim().length > 0) {
							return true;
						}
					}
				}
				return false;
			};
			for (const el of document.querySelectorAll("a, button, summary, select, input:not([type='hidden'])")) {
				if (el.closest("[hidden], .sr-only, .wa-term-pop")) continue;
				if (el.classList.contains("pr-cmp-input")) continue;
				if (isInRunningProse(el)) continue;
				if (el.classList.contains("wa-term-btn") || el.classList.contains("wa-term-link") || el.classList.contains("source-inline-link")) continue;
				const st = getComputedStyle(el);
				if (st.display === "none" || st.visibility === "hidden") continue;
				const r = el.getBoundingClientRect();
				if (r.width === 0 || r.height === 0) continue;
				if (r.width < 23.5 || r.height < 23.5) {
					tooSmall.push({
						tag: el.tagName.toLowerCase(),
						cls: el.className,
						text: el.textContent.trim().slice(0, 28),
						w: Math.round(r.width),
						h: Math.round(r.height),
					});
				}
			}
			return {
				scrollWidth: document.documentElement.scrollWidth,
				clientWidth: document.documentElement.clientWidth,
				overflow,
				tooSmall,
			};
		})()`);
		assert.equal(
			audit320.overflow,
			false,
			`${route} @320px with all folds open overflows (${audit320.scrollWidth} > ${audit320.clientWidth})`,
		);
		assert.deepEqual(
			audit320.tooSmall,
			[],
			`${route} @320px has interactive targets < 24 px outside running text: ${JSON.stringify(audit320.tooSmall.slice(0, 8))}`,
		);

		// 2. 390 px with text alone at 200% (root font-size: 200%) -> zero horizontal overflow, no clipped main headings.
		await browser.setViewport(390, 900);
		await browser.goto(`${server.origin}${route}`);
		const audit200 = await browser.eval(`(async () => {
			document.documentElement.style.fontSize = "200%";
			await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			const h1 = document.querySelector("main h1");
			const h1Rect = h1?.getBoundingClientRect();
			return {
				scrollWidth: document.documentElement.scrollWidth,
				clientWidth: document.documentElement.clientWidth,
				overflow,
				h1Visible: Boolean(h1Rect && h1Rect.width > 0 && h1Rect.height > 0),
			};
		})()`);
		assert.equal(
			audit200.overflow,
			false,
			`${route} @390px at 200% text size overflows (${audit200.scrollWidth} > ${audit200.clientWidth})`,
		);
		assert.equal(audit200.h1Visible, true, `${route} @390px at 200% text size lost h1`);
	}

	// 3. axe WCAG 2.2 AA check across all 13 page types in light and dark.
	if (axeSource) {
		await browser.setViewport(390, 900);
		for (const route of pageTypes) {
			for (const theme of ["light", "dark"]) {
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
				await browser.eval(`if (!window.axe) { ${axeSource} }`);
				const violations = await browser.eval(`(async () => {
					const r = await window.axe.run(document, {
						runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
					});
					return r.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
				})()`);
				assert.deepEqual(violations, [], `${route} (${theme}): axe WCAG 2.2 AA violations`);
			}
		}
	}
});
