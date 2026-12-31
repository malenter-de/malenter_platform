// Regression tests reproducing every finding of review_round2.md and
// decisions.md (M1-M3, L1-L7, plus council legend comma & /wahlen/ heading/lead).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { buildCountingBasisModel } from "../src/lib/counting-basis.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const projectRoot = pkgRoot;
const ARS = "039990001001";
let distDir = "";

async function listHtmlFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		if (entry.isDirectory()) {
			out.push(...(await listHtmlFiles(path.join(dir, entry.name), rel)));
		} else if (entry.name.endsWith(".html")) {
			out.push(rel);
		}
	}
	return out.sort();
}

let server = null;
let browser = null;
let chromeBin = null;

before(async () => {
	distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	chromeBin = findHeadlessChrome();
	if (chromeBin) {
		browser = await launchCdpBrowser(chromeBin);
	}
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

test("M1: counting exception stands once per resident page above governed findings, using Wahllokal / polling station", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const htmlFiles = await listHtmlFiles(distDir);
	const residentRoutes = htmlFiles
		.filter(
			(rel) =>
				rel !== "404.html" &&
				!rel.startsWith("methode/") &&
				!rel.startsWith("en/method/") &&
				!rel.startsWith("glossar/") &&
				!rel.startsWith("en/glossary/") &&
				!rel.startsWith("daten/") &&
				!rel.startsWith("en/data/"),
		)
		.map((rel) => `/${rel.replace(/index\.html$/, "")}`);

	const MEASURE_BASIS_LINES_JS = `(() => {
		const main = document.querySelector("main");
		if (!main) return { basisLines: [], legacyWordLines: [] };
		const hidden = [];
		for (const el of main.querySelectorAll("table, .sr-only, .wa-term-pop, [data-fact-tile='turnout']")) {
			hidden.push([el, el.style.display]);
			el.style.display = "none";
		}
		try {
			const basisRe = /Urne|Wahllokal|ballot.box|polling.station|ohne Briefwahl|keine Briefwahlstimmen|without postal|omits postal/i;
			const legacyRe = /\\bUrne\\w*|ballot.box/i;
			const readingSubTexts = new Set(
				[...main.querySelectorAll(".yp-ro-head .yp-sub")].map((el) => el.textContent.trim()).filter(Boolean),
			);
			const lines = main.innerText
				.split("\\n")
				.map((s) => s.trim())
				.filter(Boolean);
			return {
				basisLines: lines.filter((l) => !readingSubTexts.has(l) && basisRe.test(l)),
				legacyWordLines: lines.filter((l) => legacyRe.test(l)),
			};
		} finally {
			for (const [el, prev] of hidden) el.style.display = prev;
		}
	})()`;

	await browser.setViewport(390, 844);
	for (const route of residentRoutes) {
		await browser.goto(`${server.origin}${route}`);
		const res = await browser.eval(MEASURE_BASIS_LINES_JS);

		assert.ok(
			res.basisLines.length <= 1,
			`${route}: expected <= 1 visible counting-basis line outside tables/folds, got ${res.basisLines.length}: ${JSON.stringify(res.basisLines)}`,
		);
		assert.deepEqual(
			res.legacyWordLines,
			[],
			`${route}: resident page must use Wahllokal/polling station, never Urne/ballot box: ${JSON.stringify(res.legacyWordLines)}`,
		);
	}

	// Mutation check (H2): planting three extra counting-basis paragraphs must make
	// the exact same measurement detect >= 3 lines so the check is proven able to fail.
	for (const route of ["/", "/wahl/bundestagswahl-2025/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		await browser.eval(`(() => {
			const main = document.querySelector("main");
			for (let i = 0; i < 3; i += 1) {
				const p = document.createElement("p");
				p.textContent = "Nur Stimmen aus dem Wahllokal.";
				main.appendChild(p);
			}
		})()`);
		const mutated = await browser.eval(MEASURE_BASIS_LINES_JS);
		assert.ok(
			mutated.basisLines.length >= 3,
			`${route} (H2 mutation check): expected >= 3 basis lines after planting 3 extra paragraphs, got ${mutated.basisLines.length}`,
		);
	}

	// Box must stand above the first tile or figure it governs.
	for (const route of ["/ort/oberdorf/", "/en/place/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const order = await browser.eval(`(() => {
			const basis = document.querySelector("main [data-counting-basis]");
			const tiles = document.querySelector("main [data-fact-tiles]");
			const rows = document.querySelector("main [data-party-rows]");
			if (!basis || !tiles || !rows) return { ok: false, reason: "missing element" };
			const beforeTiles = Boolean(basis.compareDocumentPosition(tiles) & Node.DOCUMENT_POSITION_FOLLOWING);
			const beforeRows = Boolean(basis.compareDocumentPosition(rows) & Node.DOCUMENT_POSITION_FOLLOWING);
			return { ok: beforeTiles && beforeRows, beforeTiles, beforeRows };
		})()`);
		assert.ok(
			order.ok,
			`${route}: CountingBasis must precede place fact tiles and party rows: ${JSON.stringify(order)}`,
		);
	}

	for (const route of ["/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
		await browser.goto(`${server.origin}${route}`);
		const order = await browser.eval(`(() => {
			const basis = document.querySelector("main [data-places-by-party] [data-counting-basis]");
			const finding = document.querySelector("main [data-places-by-party] [data-places-finding]");
			if (!basis || !finding) return { ok: false, reason: "missing element" };
			return { ok: Boolean(basis.compareDocumentPosition(finding) & Node.DOCUMENT_POSITION_FOLLOWING) };
		})()`);
		assert.ok(order.ok, `${route}: PlacesByParty CountingBasis must precede places finding sentence`);
	}
});

test("M2: every .wa-finding has a model-derived semantic key and no two findings on a page repeat the same text", async () => {
	const htmlFiles = await listHtmlFiles(distDir);
	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const mainHtml = html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? html;

		const findingTags = [...mainHtml.matchAll(/<p\b[^>]*class="[^"]*\bwa-finding\b[^"]*"[^>]*>([\s\S]*?)<\/p>/g)];
		const seenKeys = new Set();
		const seenTexts = new Set();

		for (const match of findingTags) {
			const openTag = match[0].slice(0, match[0].indexOf(">") + 1);
			const keyMatch = openTag.match(/data-finding-key="([^"]+)"/);
			assert.ok(keyMatch?.[1], `${rel}: .wa-finding is missing data-finding-key: ${openTag}`);
			const key = keyMatch[1];
			assert.ok(
				key.startsWith("finding:"),
				`${rel}: data-finding-key must be derived in the model with 'finding:' prefix, got "${key}"`,
			);
			assert.ok(!seenKeys.has(key), `${rel}: duplicate data-finding-key "${key}"`);
			seenKeys.add(key);

			const text = match[1]
				.replace(/<span[^>]*class="wa-term-pop"[\s\S]*?<\/span>/g, "")
				.replace(/<[^>]+>/g, "")
				.replace(/\s+/g, " ")
				.trim();
			assert.ok(!seenTexts.has(text), `${rel}: duplicate .wa-finding text on page: "${text}"`);
			seenTexts.add(text);
		}
	}
});

test("M3: council fixture legend verifies every seat_change (-2, -1, 0, null) and replacement wording in DE and EN", async () => {
	const deHtml = await readFile(path.join(distDir, "gemeindevertretung/index.html"), "utf8");
	const enHtml = await readFile(path.join(distDir, "en/municipal-council/index.html"), "utf8");

	const extractSeatRow = (html, name) => {
		const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
		const m = html.match(new RegExp(`<li[^>]*data-council-seat-row="${escaped}"[^>]*>([\\s\\S]*?)<\\/li>`));
		return m
			? m[1]
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim()
			: "";
	};

	assert.match(extractSeatRow(deHtml, "CDU"), /CDU 6 \(1 weniger als 2018\)/);
	assert.match(extractSeatRow(deHtml, "SPD"), /SPD 5 \(wie 2018\)/);
	assert.equal(extractSeatRow(deHtml, "Bürgerforum Erlenhagen"), "Bürgerforum Erlenhagen 3");
	assert.match(extractSeatRow(deHtml, "UBE"), /UBE 2 \(2 weniger als 2018\)/);

	assert.match(extractSeatRow(enHtml, "CDU"), /CDU 6 \(1 fewer than 2018\)/);
	assert.match(extractSeatRow(enHtml, "SPD"), /SPD 5 \(same as 2018\)/);
	assert.equal(extractSeatRow(enHtml, "Bürgerforum Erlenhagen"), "Bürgerforum Erlenhagen 3");
	assert.match(extractSeatRow(enHtml, "UBE"), /UBE 2 \(2 fewer than 2018\)/);

	const extractMember = (html, name) => {
		const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
		const m = html.match(new RegExp(`<li[^>]*data-council-member="${escaped}"[^>]*>([\\s\\S]*?)<\\/li>`));
		return m
			? m[1]
					.replace(/<[^>]+>/g, " ")
					.replace(/\s+/g, " ")
					.trim()
			: "";
	};
	assert.match(extractMember(deHtml, "Lukas Jäger"), /nachgerückt am/);
	assert.match(extractMember(deHtml, "Hanna Otto"), /nachgerückt am/);
	assert.doesNotMatch(extractMember(deHtml, "Katrin Albrecht"), /nachgerückt am/);

	assert.match(extractMember(enHtml, "Lukas Jäger"), /took over on/);
	assert.match(extractMember(enHtml, "Hanna Otto"), /took over on/);
	assert.doesNotMatch(extractMember(enHtml, "Katrin Albrecht"), /took over on/);
});

test("M3, L2, L3 & council legend comma: synthetic build verifies +seat_change, keyless lost groups, no stray comma, and place mixed trend basis", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-r2-synth-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		// 1. Council fixture: positive seat_change (+2), keyed lost group (GRÜNE), keyless lost group (Wählergruppe Nord).
		const councilPath = path.join(apiDir, `v1/elections/${ARS}/council.json`);
		const council = JSON.parse(await readFile(councilPath, "utf8"));
		council.seats.groups = council.seats.groups
			.filter((g) => g.party_key !== "gruene")
			.map((g) => (g.party_key === "cdu" ? { ...g, seats: 8, seat_change: 2 } : g));
		council.earlier[0].seats.groups.push({
			name: "Wählergruppe Nord",
			party_key: null,
			seats: 3,
			direct_seats: 0,
			seat_change: null,
		});
		await writeFile(councilPath, JSON.stringify(council, null, 2));

		// 2. Place fixture: latest federal election is ballot_box, but historical series is mixed (2017 all, 2021/2025 ballot_box).
		const oberdorfPath = path.join(apiDir, `v1/elections/${ARS}/places/oberdorf.json`);
		const oberdorf = JSON.parse(await readFile(oberdorfPath, "utf8"));
		const fedKind = oberdorf.kinds.find((k) => k.kind === "federal");
		assert.ok(fedKind);
		for (const s of fedKind.series) {
			if (s.points[0]) s.points[0].basis = "all";
		}
		if (fedKind.turnout.points[0]) fedKind.turnout.points[0].turnout.basis = "all";
		await writeFile(oberdorfPath, JSON.stringify(oberdorf, null, 2));

		const built = runWahlenBuild(apiDir, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(tmpBase, "instance.toml"),
		});
		assert.equal(built.status, 0, built.stderr);

		const deCouncil = await readFile(path.join(outDir, "gemeindevertretung/index.html"), "utf8");
		const enCouncil = await readFile(path.join(outDir, "en/municipal-council/index.html"), "utf8");

		// M3: positive seat_change rendered as "2 mehr als 2018" / "2 more than 2018".
		assert.match(deCouncil, /2 mehr als 2018/);
		assert.match(enCouncil, /2 more than 2018/);

		// M3 + L2 + picture item: lost-seats line includes BOTH keyed GRÜNE and keyless Wählergruppe Nord, with NO stray comma.
		const deLost = deCouncil.match(/<p[^>]*data-council-lost-seats[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const enLost = enCouncil.match(/<p[^>]*data-council-lost-seats[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		assert.ok(deLost.includes("GRÜNE"), "DE lost-seats line must include keyed lost group");
		assert.ok(deLost.includes("Wählergruppe Nord"), "DE lost-seats line must include keyless lost group (L2)");
		assert.ok(enLost.includes("GRÜNE"), "EN lost-seats line must include keyed lost group");
		assert.ok(enLost.includes("Wählergruppe Nord"), "EN lost-seats line must include keyless lost group (L2)");
		assert.doesNotMatch(
			deLost,
			/,\s*<span class="lost-seat-chip"/,
			"Council lost-seats chips must not have a stray comma",
		);
		assert.doesNotMatch(
			enLost,
			/,\s*<span class="lost-seat-chip"/,
			"EN council lost-seats chips must not have a stray comma",
		);

		// L3: place with ballot_box latest election AND mixed trend series keeps latest basis box and labels every column in folded table.
		const dePlace = await readFile(path.join(outDir, "ort/oberdorf/index.html"), "utf8");
		const enPlace = await readFile(path.join(outDir, "en/place/oberdorf/index.html"), "utf8");
		assert.match(dePlace, /data-counting-basis="ballot_box"/, "DE place must show latest ballot_box basis");
		assert.match(dePlace, /col-basis-sub/, "DE place folded table must label mixed counting bases per election");
		assert.match(enPlace, /data-counting-basis="ballot_box"/, "EN place must show latest ballot_box basis");
		assert.match(enPlace, /col-basis-sub/, "EN place folded table must label mixed counting bases per election");
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("L1: counting-basis.ts has no hardcoded party keys and article-free example works for any party or local group", async () => {
	const src = await readFile(path.join(projectRoot, "src/lib/counting-basis.ts"), "utf8");
	assert.doesNotMatch(src, /DE_PARTY_ARTICLE|EN_PARTY_THE/, "Hardcoded party article tables must be removed");
	assert.doesNotMatch(
		src,
		/\b(?:cdu|csu|spd|afd|fdp|gruene|linke|bsw|ssw)\b/,
		"No party keys hardcoded in counting-basis.ts",
	);

	for (const locale of ["de", "en"]) {
		const mParty = buildCountingBasisModel({
			basis: "ballot_box",
			municipalityName: "Erlenhagen",
			examplePair: { party: "CDU", partyKey: "cdu", ballotBoxShare: "29,2 %", totalShare: "31,0 %" },
			locale,
		});
		const mLocal = buildCountingBasisModel({
			basis: "ballot_box",
			municipalityName: "Erlenhagen",
			examplePair: { party: "Bürgerforum Erlenhagen", partyKey: null, ballotBoxShare: "14,0 %", totalShare: "15,1 %" },
			locale,
		});
		assert.ok(
			mParty.explanation.includes("CDU") &&
				mParty.explanation.includes("29,2 %") &&
				mParty.explanation.includes("31,0 %"),
		);
		assert.ok(
			mLocal.explanation.includes("Bürgerforum Erlenhagen") &&
				mLocal.explanation.includes("14,0 %") &&
				mLocal.explanation.includes("15,1 %"),
		);
	}
});

test("L4: header place name is never clipped or ellipsed at 390 px and 200% text scaling", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(390, 900);
	for (const route of [
		"/",
		"/en/",
		"/en/elections/",
		"/en/place/oberdorf/",
		"/gemeindevertretung/",
		"/en/municipal-council/",
	]) {
		await browser.goto(`${server.origin}${route}`);
		const res = await browser.eval(`(async () => {
			document.documentElement.style.fontSize = "200%";
			await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
			const place = document.querySelector(".wa-brand-place");
			const st = place ? getComputedStyle(place) : null;
			return {
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				clipped: place ? place.scrollWidth > place.clientWidth + 1 : false,
				textOverflow: st?.textOverflow ?? "",
				scrollWidth: place?.scrollWidth ?? 0,
				clientWidth: place?.clientWidth ?? 0,
			};
		})()`);
		assert.equal(res.overflow, false, `${route}: horizontal overflow at 390px/200%`);
		assert.equal(
			res.clipped,
			false,
			`${route}: .wa-brand-place clipped at 390px/200% (scrollWidth=${res.scrollWidth}, clientWidth=${res.clientWidth})`,
		);
		assert.notEqual(res.textOverflow, "ellipsis", `${route}: .wa-brand-place must wrap instead of using ellipsis`);
	}
});

test("L5: DirectVotesView.astro and DataView.astro stay at or under 600 lines", async () => {
	for (const rel of ["src/views/DirectVotesView.astro", "src/views/DataView.astro"]) {
		const content = await readFile(path.join(projectRoot, rel), "utf8");
		const lineCount = content.split("\n").length;
		assert.ok(lineCount <= 600, `${rel} has ${lineCount} lines, must be <= 600`);
	}
});

test("L6: source lines name publishers (never hosts or web.archive.org) and every source fold carries a licence", async () => {
	const htmlFiles = await listHtmlFiles(distDir);
	const rawHostRe = /\b(?:web\.archive\.org|[a-z0-9-]+\.(?:example|org|de|com|net))\b/i;

	for (const rel of htmlFiles) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const barMatch = html.match(/<aside[^>]*data-source-notice[\s\S]*?<\/aside>/);
		if (!barMatch) continue;
		const bar = barMatch[0];
		const summary = (bar.match(/<p[^>]*class="source-summary-line"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "")
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim();
		assert.doesNotMatch(
			summary,
			rawHostRe,
			`${rel}: source summary line must name publishers, not hosts: "${summary}"`,
		);

		const fold = bar.match(/<details[^>]*data-sources-fold[\s\S]*?<\/details>/)?.[0] ?? "";
		assert.match(fold, /Lizenz|Licence|CC BY/i, `${rel}: source fold must state the licence`);
	}

	const deCouncil = await readFile(path.join(distDir, "gemeindevertretung/index.html"), "utf8");
	const deSummary = (deCouncil.match(/<p[^>]*class="source-summary-line"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "")
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
	assert.match(
		deSummary,
		/Gemeinde Erlenhagen/,
		`DE council source line must name municipality publisher: "${deSummary}"`,
	);
	assert.match(
		deSummary,
		/archivierte Seite der Gemeinde/,
		`DE council source line must name archived municipal page: "${deSummary}"`,
	);
});

test("L7 & /wahlen/ concept heading/lead: both controls >= 44 px and /wahlen/ shows 'Alle Wahlen in ...' with count & span", async (t) => {
	const deWahlen = await readFile(path.join(distDir, "wahlen/index.html"), "utf8");
	const enWahlen = await readFile(path.join(distDir, "en/elections/index.html"), "utf8");
	assert.match(deWahlen, /<h1[^>]*>Alle Wahlen in Erlenhagen<\/h1>/);
	assert.match(enWahlen, /<h1[^>]*>All elections in Erlenhagen<\/h1>/);
	assert.match(deWahlen, /<p class="lead"[^>]*>[^<]*5 Wahlen von 2017 bis 2025/);
	assert.match(enWahlen, /<p class="lead"[^>]*>[^<]*5 elections from 2017 to 2025/);

	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(390, 844);
	await browser.goto(`${server.origin}/wahlen/`);
	const wahlenHeights = await browser.eval(
		`[...document.querySelectorAll("main .kcard-hist")].map((el) => Math.round(el.getBoundingClientRect().height))`,
	);
	assert.ok(wahlenHeights.length > 0);
	for (const h of wahlenHeights) {
		assert.ok(h >= 44, `/wahlen/ .kcard-hist must be >= 44 px, got ${h} px`);
	}

	for (const route of ["/", "/gemeindevertretung/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const sumHeight = await browser.eval(
			`Math.round(document.querySelector("main .wa-src-fold-sum").getBoundingClientRect().height)`,
		);
		assert.ok(sumHeight >= 44, `${route}: .wa-src-fold-sum must be >= 44 px, got ${sumHeight} px`);
	}
});
