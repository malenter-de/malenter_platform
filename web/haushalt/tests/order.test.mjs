// Verification tests for hh-web-order (Requirements 1–8):
// - Req 1: Fixed level-page section order (head -> picture -> key figures -> flow -> Explain -> source -> single glossary fold)
// - Req 2: InternalChargesNote absent from LensNode pages; internal charges amounts in Explain bridge table
// - Req 3: Below flow picture, exactly one closed <details> holding one statement-by-kind table + CSV;
//          no standalone AccountsKinds section; root Explain omits composition & coverage
// - Req 4: List rows show plan/previous-year deviations as sub-label; CompareTable sits in closed <details>
//          with short amount + percent per cell + CSV export with exact euro values; no compare jump link
// - Req 5: Ring note in closed "Was zählt hier mit?" / "What is counted here?" fold below list;
//          plan-vs-accounts diff note above ring only if > 0.1%, else in SourceNotice;
//          department unlinked note is one sentence below the list
// - Req 6: Lay wording ("Einnahmen"/"Ausgaben") on level pages; bracketed technical terms at most once
// - Req 7: 375 px layout targets measured structurally AND in live headless Chromium
//          (ring top < 700 px, <= 20 tab stops before ring, /2024/ < 8,000 px tall, zero horizontal overflow)
// - Req 8: docs/ideas/haushalt-portal.md reflects the new level-page anatomy and rules

import assert from "node:assert/strict";
import { execFile, spawnSync } from "node:child_process";
import { existsSync, readdirSync } from "node:fs";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

const execFileAsync = promisify(execFile);

function runAstroBuild(apiDir, outDir, popApiDir) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir };
	if (popApiDir === undefined) delete env.BEVOELKERUNG_API_DIR;
	else env.BEVOELKERUNG_API_DIR = popApiDir;
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

/** Browser-like textContent without inserting synthetic spaces around inline tags. */
function domText(html) {
	return html
		.replace(/<[^>]+>/g, "")
		.replace(/\s+/g, " ")
		.trim();
}

/** Parse one RFC 4180 CSV line into cells. */
function parseCsvLine(line) {
	const cells = [];
	let cur = "";
	let inQuotes = false;
	for (let i = 0; i < line.length; i++) {
		const ch = line[i];
		if (inQuotes) {
			if (ch === '"' && line[i + 1] === '"') {
				cur += '"';
				i++;
			} else if (ch === '"') {
				inQuotes = false;
			} else {
				cur += ch;
			}
		} else if (ch === '"') {
			inQuotes = true;
		} else if (ch === ",") {
			cells.push(cur);
			cur = "";
		} else {
			cur += ch;
		}
	}
	cells.push(cur);
	return cells;
}

/** Extract non-heading data/subtotal/result rows from AccountsKinds `<table class="ak-table">`. */
function extractAkTableRows(tableHtml) {
	const tbody = tableHtml.match(/<tbody[^>]*>([\s\S]*?)<\/tbody>/i)?.[1] ?? "";
	const rows = [];
	for (const trMatch of tbody.matchAll(/<tr\b([^>]*)>([\s\S]*?)<\/tr>/gi)) {
		if (/ak-group-row/.test(trMatch[1])) continue;
		const inner = trMatch[2];
		const rowNo = stripTags(inner.match(/<td\b[^>]*class="col-row[^"]*"[^>]*>([\s\S]*?)<\/td>/i)?.[1] ?? "");
		const label = stripTags(inner.match(/<th\b[^>]*scope="row"[^>]*>([\s\S]*?)<\/th>/i)?.[1] ?? "");
		const numCell = inner.match(/<td\b[^>]*class="num[^"]*"[^>]*>([\s\S]*?)<\/td>/i)?.[1] ?? "";
		const titleAttr = numCell.match(/\btitle="([^"]+)"/i)?.[1] ?? null;
		const amount = titleAttr ? titleAttr.replace(/\u2212/g, "-").replace(/[^\d-]/g, "") : "";
		rows.push({ rowNo, label, amount });
	}
	return rows;
}

/** Locate a headless Chromium binary (env, PATH, or Playwright cache) for live 375 px layout checks. */
function findHeadlessChrome() {
	if (process.env.CHROME_PATH && existsSync(process.env.CHROME_PATH)) {
		return process.env.CHROME_PATH;
	}
	for (const cmd of ["chromium", "chromium-browser", "google-chrome", "google-chrome-stable"]) {
		const which = spawnSync("which", [cmd], { encoding: "utf8" });
		if (which.status === 0) {
			const bin = which.stdout.trim();
			if (bin && existsSync(bin)) return bin;
		}
	}
	const pwCache = path.join(os.homedir(), ".cache/ms-playwright");
	if (existsSync(pwCache)) {
		const dirs = readdirSync(pwCache)
			.filter((name) => name.startsWith("chromium_headless_shell-"))
			.sort()
			.reverse();
		for (const dir of dirs) {
			const base = path.join(pwCache, dir);
			for (const sub of readdirSync(base)) {
				const candidate = path.join(base, sub, "chrome-headless-shell");
				if (existsSync(candidate)) return candidate;
			}
		}
	}
	return null;
}

const MIME_TYPES = {
	".html": "text/html; charset=utf-8",
	".css": "text/css; charset=utf-8",
	".js": "text/javascript; charset=utf-8",
	".mjs": "text/javascript; charset=utf-8",
	".svg": "image/svg+xml",
	".json": "application/json; charset=utf-8",
	".txt": "text/plain; charset=utf-8",
};

const LAYOUT_PROBE_SCRIPT = `<script>addEventListener("load",()=>{
	const ring=document.querySelector(".ring-svg");
	const ringTop=ring?Math.round(ring.getBoundingClientRect().top+window.scrollY):-1;
	const focusSel='a[href],button:not([disabled]),input:not([disabled]),select:not([disabled]),textarea:not([disabled]),summary,[tabindex]:not([tabindex="-1"])';
	const isHidden=(el)=>{
		const st=getComputedStyle(el);
		if(st.display==="none"||st.visibility==="hidden")return true;
		let p=el.parentElement;
		while(p){
			if(p.tagName==="DETAILS"&&!p.hasAttribute("open")){
				if(!(el.tagName==="SUMMARY"&&el.parentElement===p))return true;
			}
			const ps=getComputedStyle(p);
			if(ps.display==="none"||ps.visibility==="hidden")return true;
			p=p.parentElement;
		}
		return false;
	};
	let tabsBeforeRing=0;
	if(ring){
		for(const el of document.querySelectorAll(focusSel)){
			if(ring.compareDocumentPosition(el)&Node.DOCUMENT_POSITION_PRECEDING){
				if(!isHidden(el))tabsBeforeRing++;
			}
		}
	}
	document.title="LAYOUT ringTop="+ringTop+" tabs="+tabsBeforeRing+" sh="+document.documentElement.scrollHeight+" sw="+document.documentElement.scrollWidth+" vw="+document.documentElement.clientWidth;
});</script>`;

async function measureLayoutAt375(chromeBin, distDir, routes) {
	const server = http.createServer(async (req, res) => {
		try {
			const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
			let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
			if (rel === "" || rel.endsWith("/")) rel += "index.html";
			const filePath = path.resolve(distDir, rel);
			if (!filePath.startsWith(distDir)) {
				res.writeHead(403).end();
				return;
			}
			const ext = path.extname(filePath).toLowerCase();
			let content = await readFile(filePath);
			if (ext === ".html" && urlObj.searchParams.get("probe") === "1") {
				content = Buffer.from(content.toString("utf8").replace("</body>", `${LAYOUT_PROBE_SCRIPT}</body>`), "utf8");
			}
			res.writeHead(200, { "content-type": MIME_TYPES[ext] ?? "application/octet-stream" });
			res.end(content);
		} catch {
			res.writeHead(404).end();
		}
	});
	await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
	const address = server.address();
	const port = typeof address === "object" && address ? address.port : 0;
	try {
		const results = [];
		for (let i = 0; i < routes.length; i += 4) {
			const batch = routes.slice(i, i + 4);
			const measured = await Promise.all(
				batch.map(async (route) => {
					const url = `http://127.0.0.1:${port}${route}?probe=1`;
					const { stdout } = await execFileAsync(
						chromeBin,
						[
							"--headless",
							"--no-sandbox",
							"--hide-scrollbars",
							"--window-size=375,900",
							"--virtual-time-budget=3000",
							"--dump-dom",
							url,
						],
						{ maxBuffer: 8 * 1024 * 1024, timeout: 30000 },
					);
					const m = stdout.match(/<title>LAYOUT ringTop=(-?\d+) tabs=(\d+) sh=(\d+) sw=(\d+) vw=(\d+)<\/title>/);
					assert.ok(m, `${route}: headless Chromium layout probe did not report metrics`);
					return {
						route,
						ringTop: Number(m[1]),
						tabs: Number(m[2]),
						scrollHeight: Number(m[3]),
						scrollWidth: Number(m[4]),
						viewportWidth: Number(m[5]),
					};
				}),
			);
			results.push(...measured);
		}
		return results;
	} finally {
		await new Promise((resolve) => server.close(resolve));
	}
}

/** Count structurally reachable focusable elements in static HTML before the first .ring-svg at 375 px. */
function countStaticFocusableBeforeRing(html) {
	const ringIdx = html.indexOf("ring-svg");
	assert.ok(ringIdx > 0, "HTML must contain .ring-svg");
	// Strip elements hidden by CSS below 48 rem (desktop trail, desktop header nav-links,
	// active language link) and closed <details> bodies (keeping their <summary>) so static
	// counts match 375 px keyboard tab order.
	let before = html.slice(0, ringIdx);
	before = before.replace(/<(?:nav|ul)\b[^>]*class="[^"]*\bnav-links\b[^"]*"[^>]*>[\s\S]*?<\/(?:nav|ul)>/gi, "");
	before = before.replace(/<a\b[^>]*hreflang="[^"]+"[^>]*aria-current="true"[^>]*>[\s\S]*?<\/a>/gi, "");
	before = before.replace(/<div\b[^>]*data-trail-desktop[^>]*>[\s\S]*?(?=<div\b[^>]*data-trail-mobile)/gi, "");
	before = before.replace(
		/<details\b(?![^>]*\bopen\b)[^>]*>([\s\S]*?)<\/details>/gi,
		(_full, inner) => inner.match(/<summary\b[^>]*>[\s\S]*?<\/summary>/i)?.[0] ?? "",
	);
	const focusRe = /<(?:a\b[^>]*\bhref=|button\b|summary\b|input\b|select\b|textarea\b)[^>]*>/gi;
	const seenRadioGroups = new Set();
	let count = 0;
	for (const m of before.matchAll(focusRe)) {
		const tag = m[0];
		if (/^<input\b/i.test(tag) && /\btype=["']?radio["']?/i.test(tag)) {
			const name = tag.match(/\bname=["']([^"']+)["']/i)?.[1];
			if (name) {
				if (seenRadioGroups.has(name)) continue;
				seenRadioGroups.add(name);
			}
		}
		count += 1;
	}
	return count;
}

test("Requirements 1–7: level-page order, closed tables, 0.1% diff threshold, wording, and 375 px layout targets", async (t) => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-order-"));
	const distAccounts = path.join(tmpBase, "dist-accounts");
	const apiLargeDiff = path.join(tmpBase, "api-large-diff");
	const distLargeDiff = path.join(tmpBase, "dist-large-diff");

	try {
		// Build with accounts + population (the densest real-world configuration).
		runAstroBuild(accountsApiRoot, distAccounts, popFixtureApiRoot);

		// 1. Req 1: Fixed section order across root accounts, root plan, area, group, department (DE & EN).
		const levelRoutes = [
			{
				route: "/2024/",
				locale: "de",
				lens: "task",
				isRoot: true,
				isRootTask: true,
				expectFlow: true,
				expectCompare: true,
			},
			{
				route: "/en/2024/",
				locale: "en",
				lens: "task",
				isRoot: true,
				isRootTask: true,
				expectFlow: true,
				expectCompare: true,
			},
			{
				route: "/2026/",
				locale: "de",
				lens: "task",
				isRoot: true,
				isRootTask: true,
				expectFlow: true,
				expectCompare: true,
			},
			{
				route: "/en/2026/",
				locale: "en",
				lens: "task",
				isRoot: true,
				isRootTask: true,
				expectFlow: true,
				expectCompare: true,
			},
			{
				route: "/2026/aufgabe/area-2/",
				locale: "de",
				lens: "task",
				isRoot: false,
				isRootTask: false,
				expectFlow: false,
				expectCompare: true,
			},
			{
				route: "/en/2026/task/area-2/",
				locale: "en",
				lens: "task",
				isRoot: false,
				isRootTask: false,
				expectFlow: false,
				expectCompare: true,
			},
			{
				route: "/2026/aufgabe/group-1-1/",
				locale: "de",
				lens: "task",
				isRoot: false,
				isRootTask: false,
				expectFlow: false,
				expectCompare: false,
			},
			{
				route: "/2026/amt/",
				locale: "de",
				lens: "department",
				isRoot: true,
				isRootTask: false,
				expectFlow: false,
				expectCompare: false,
			},
			{
				route: "/en/2026/department/",
				locale: "en",
				lens: "department",
				isRoot: true,
				isRootTask: false,
				expectFlow: false,
				expectCompare: false,
			},
		];

		for (const spec of levelRoutes) {
			const html = await readFile(routeToDistFile(distAccounts, spec.route), "utf8");

			// Fixed section order: trail -> h1 -> lead sentence with one number -> picture -> key figures -> (flow) -> Explain -> source -> single glossary fold.
			const idxTrail = html.indexOf("data-page-trails");
			const idxH1 = html.indexOf("<h1");
			const idxLead = html.indexOf("data-lead-sentence");
			const idxHeadlineFig = html.indexOf("data-headline-figure");
			const idxPicture = html.indexOf("data-picture-section");
			const idxRing = html.indexOf("ring-svg");
			const idxKeyFigs = html.indexOf("data-key-figures-section");
			const idxFigStrip = html.indexOf('class="fig-strip');
			const idxFlow = html.indexOf("data-flow-section");
			const idxExplain = html.indexOf("data-explain-section");
			const idxSource = html.indexOf("data-source-section");
			const idxSourceNotice = html.indexOf("data-source-notice");
			const idxTermNotes = html.indexOf('class="term-notes');

			assert.ok(idxTrail > 0 && idxH1 > idxTrail, `${spec.route}: H1 must follow trail`);
			assert.ok(
				idxLead > idxH1 && idxHeadlineFig > idxLead,
				`${spec.route}: lead sentence with headline figure after H1`,
			);
			assert.ok(idxPicture > idxLead && idxRing > idxPicture, `${spec.route}: picture block follows head`);
			assert.ok(idxKeyFigs > idxRing && idxFigStrip > idxKeyFigs, `${spec.route}: key figures follow picture`);
			if (spec.expectFlow) {
				assert.ok(idxFlow > idxKeyFigs, `${spec.route}: flow follows key figures`);
				assert.ok(idxExplain > idxFlow, `${spec.route}: Explain follows flow`);
			} else {
				assert.equal(idxFlow, -1, `${spec.route}: non-root-task page must not render flow`);
				assert.ok(idxExplain > idxKeyFigs, `${spec.route}: Explain follows key figures`);
			}
			assert.ok(idxSource > idxExplain && idxSourceNotice > idxSource, `${spec.route}: source follows Explain`);
			assert.ok(idxTermNotes > idxSourceNotice, `${spec.route}: glossary fold follows source`);

			// Req 1: exactly ONE closed glossary fold per level page.
			const termFolds = [...html.matchAll(/<details\b([^>]*class="term-notes[^"]*"[^>]*)>/gi)];
			assert.equal(termFolds.length, 1, `${spec.route}: must have exactly one glossary fold`);
			assert.doesNotMatch(termFolds[0][1], /\bopen\b/i, `${spec.route}: glossary fold must start closed`);

			// Req 1: per-resident sits as second line inside .fig-strip card, never as its own section.
			const keySec = html.slice(idxKeyFigs, spec.expectFlow ? idxFlow : idxExplain);
			assert.match(
				keySec,
				/<dd\b[^>]*class="fig-per-capita[^"]*"[^>]*data-per-capita/,
				`${spec.route}: per-capita as second line`,
			);

			// Req 2: no standalone InternalChargesNote anywhere on LensNode pages.
			assert.doesNotMatch(html, /data-internal-charges/, `${spec.route}: Req 2 — no InternalChargesNote on LensNode`);

			// Req 3: no standalone AccountsKinds section anywhere.
			assert.doesNotMatch(
				html,
				/data-accounts-kinds-section/,
				`${spec.route}: Req 3 — no standalone AccountsKinds section`,
			);

			// Req 3: on root task pages, exactly one closed <details> below flow with one <table> + CSV, and no composition/coverage in Explain.
			if (spec.isRootTask) {
				const flowSlice = html.slice(idxFlow, idxExplain);
				const flowFolds = [
					...flowSlice.matchAll(/<details\b([^>]*data-flow-table-details[^>]*)>([\s\S]*?)<\/details>/gi),
				];
				assert.equal(flowFolds.length, 1, `${spec.route}: Req 3 — exactly one <details> below flow picture`);
				assert.doesNotMatch(flowFolds[0][1], /\bopen\b/i, `${spec.route}: Req 3 — flow table fold starts closed`);
				const flowTables = [...flowFolds[0][2].matchAll(/<table\b[^>]*>([\s\S]*?)<\/table>/gi)];
				assert.equal(flowTables.length, 1, `${spec.route}: Req 3 — exactly one <table> inside flow fold`);
				assert.match(
					flowFolds[0][2],
					/class="ak-csv-link[^"]*"[^>]*download="/,
					`${spec.route}: Req 3 — CSV link in flow fold`,
				);
				// Review 1 L3: statement CSV must export the exact same rows (detail, subtotals, result) as the table.
				const akCsvMatch = flowFolds[0][2].match(
					/class="ak-csv-link[^"]*"[^>]*href="(data:text\/csv;charset=utf-8,[^"]+)"/i,
				);
				assert.ok(akCsvMatch, `${spec.route}: L3 — missing statement CSV data URI`);
				const akCsvRaw = decodeURIComponent(akCsvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, "")).replace(
					/^\uFEFF/,
					"",
				);
				const akCsvRows = akCsvRaw
					.trimEnd()
					.split(/\r?\n/)
					.slice(1)
					.map((line) => {
						const [, rowNo, label, amount] = parseCsvLine(line);
						return { rowNo, label, amount };
					});
				const akTableRows = extractAkTableRows(flowTables[0][1]);
				assert.deepEqual(
					akCsvRows,
					akTableRows,
					`${spec.route}: L3 — statement CSV rows must match rendered table rows 1-to-1`,
				);
				assert.doesNotMatch(
					html,
					/data-explain-part="composition"/,
					`${spec.route}: Req 3 — root Explain omits composition`,
				);
				assert.doesNotMatch(html, /data-explain-part="coverage"/, `${spec.route}: Req 3 — root Explain omits coverage`);
			}

			// Req 4: no compare jump link; when comparable, list rows show .bar-sub and CompareTable sits in closed <details> with CSV.
			assert.doesNotMatch(html, /data-compare-jump/, `${spec.route}: Req 4 — no compare jump link`);
			if (spec.expectCompare) {
				const picSlice = html.slice(idxPicture, idxKeyFigs);
				assert.match(picSlice, /class="bar-sub\b/, `${spec.route}: Req 4 — list rows show comparison second line`);
				const cmpDetails = picSlice.match(/<details\b([^>]*data-compare-details[^>]*)>([\s\S]*?)<\/details>/i);
				assert.ok(cmpDetails, `${spec.route}: Req 4 — CompareTable sits inside <details>`);
				assert.doesNotMatch(cmpDetails[1], /\bopen\b/i, `${spec.route}: Req 4 — CompareTable fold starts closed`);
				const csvMatch = cmpDetails[2].match(/href="(data:text\/csv;charset=utf-8,[^"]+)"[^>]*data-compare-csv/i);
				assert.ok(csvMatch, `${spec.route}: Req 4 — CompareTable fold includes CSV data URI`);
				const csvText = decodeURIComponent(csvMatch[1].replace(/^data:text\/csv;charset=utf-8,/, ""));
				assert.ok(csvText.startsWith("\uFEFF"), `${spec.route}: Req 4 — compare CSV starts with UTF-8 BOM`);
				const csvLines = csvText
					.replace(/^\uFEFF/, "")
					.trimEnd()
					.split(/\r?\n/);
				assert.ok(csvLines.length >= 2, `${spec.route}: Req 4 — compare CSV holds header + data rows`);
				// Review 2 M2: comparison CSV must carry a trailing note column marking every held-back row
				// with "unvollständig" / "incomplete" (never leaving held-back figures unmarked).
				const cmpHeader = parseCsvLine(csvLines[0]);
				const expectedNoteCol = spec.locale === "de" ? "Hinweis" : "Note";
				assert.equal(
					cmpHeader[cmpHeader.length - 1],
					expectedNoteCol,
					`${spec.route}: Review 2 M2 — compare CSV must include trailing "${expectedNoteCol}" column`,
				);
				const cmpTableRows = [
					...cmpDetails[2].matchAll(/<tr\b[^>]*data-compare-row="([^"]+)"[^>]*>([\s\S]*?)<\/tr>/gi),
				];
				assert.equal(csvLines.length - 1, cmpTableRows.length, `${spec.route}: compare CSV row count matches table`);
				const heldBackWord = spec.locale === "de" ? "unvollständig" : "incomplete";
				for (let rIdx = 0; rIdx < cmpTableRows.length; rIdx++) {
					const rowHtml = cmpTableRows[rIdx][2];
					const cells = parseCsvLine(csvLines[rIdx + 1]);
					const noteCell = cells[cells.length - 1] ?? "";
					const hasHeldBack = /data-held-back-mark/.test(rowHtml);
					if (hasHeldBack) {
						assert.ok(
							noteCell.includes(heldBackWord),
							`${spec.route}: Review 2 M2 — held-back row "${cells[0]}" must be marked "${heldBackWord}" in CSV note (got "${noteCell}")`,
						);
					} else {
						assert.equal(
							noteCell,
							"",
							`${spec.route}: Review 2 M2 — clean row "${cells[0]}" should have empty CSV note (got "${noteCell}")`,
						);
					}
				}
			}

			// Req 6 + Review 2 L5 (German pages): lay words (Einnahmen/Ausgaben) are the primary labels
			// in lead sentence, key-figure <dt>s and section headings; Erträge/Aufwendungen appear only
			// inside brackets and at most once each across the page.
			if (spec.locale === "de") {
				const stripBrackets = (text) => text.replace(/\([^)]*\)/g, "");
				const leadText = stripTags(html.match(/<p\b[^>]*data-lead-sentence[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "");
				assert.match(
					leadText,
					/\b(?:Ausgaben|aus|ausgegeben)\b/i,
					`${spec.route}: Req 6 — lead sentence must use lay word Ausgaben/aus ("${leadText}")`,
				);
				assert.doesNotMatch(
					stripBrackets(leadText),
					/\b(?:Aufwendungen|Erträge)\b/i,
					`${spec.route}: Req 6 — technical term outside brackets in lead sentence ("${leadText}")`,
				);
				const figStripHtml = keySec.match(/<dl\b[^>]*class="fig-strip[^"]*"[^>]*>([\s\S]*?)<\/dl>/i)?.[1] ?? "";
				const figDts = [...figStripHtml.matchAll(/<dt\b[^>]*>([\s\S]*?)<\/dt>/gi)].map((m) => stripTags(m[1]));
				assert.equal(figDts.length, 3, `${spec.route}: expected 3 key-figure labels`);
				assert.match(
					figDts[0],
					/^Einnahmen\b/,
					`${spec.route}: Req 6 — first key-figure label must lead with Einnahmen`,
				);
				assert.match(
					figDts[1],
					/^Ausgaben\b/,
					`${spec.route}: Req 6 — second key-figure label must lead with Ausgaben`,
				);
				assert.match(figDts[2], /^Ergebnis\b/, `${spec.route}: Req 6 — third key-figure label must lead with Ergebnis`);
				for (const dt of figDts) {
					assert.doesNotMatch(
						stripBrackets(dt),
						/\b(?:Aufwendungen|Erträge)\b/i,
						`${spec.route}: Req 6 — technical term outside brackets in key-figure label ("${dt}")`,
					);
				}
				const headings = [...html.matchAll(/<h[1-3]\b[^>]*>([\s\S]*?)<\/h[1-3]>/gi)].map((m) => stripTags(m[1]));
				for (const h of headings) {
					assert.doesNotMatch(
						stripBrackets(h),
						/\b(?:Aufwendungen|Erträge)\b/i,
						`${spec.route}: Req 6 — technical term outside brackets in heading ("${h}")`,
					);
				}
				const ordAufw = [...html.matchAll(/\(ordentliche Aufwendungen[^)]*\)/gi)];
				const ordErtr = [...html.matchAll(/\(ordentliche Erträge[^)]*\)/gi)];
				assert.ok(
					ordAufw.length <= 1,
					`${spec.route}: Req 6 — (ordentliche Aufwendungen…) appears ${ordAufw.length} times (max 1)`,
				);
				assert.ok(
					ordErtr.length <= 1,
					`${spec.route}: Req 6 — (ordentliche Erträge…) appears ${ordErtr.length} times (max 1)`,
				);
			}

			// Review 2 M1: root pages with multiple lenses preserve the lens plain-language explanation
			// (and glossary link on task roots) inside the closed fold below the list.
			if (spec.isRoot) {
				const cat = spec.locale === "de" ? de : en;
				const expectedExplainer = cat.lenses[spec.lens].explainer;
				const basisFold = html.match(/<details\b([^>]*data-ring-basis-details[^>]*)>([\s\S]*?)<\/details>/i);
				assert.ok(basisFold, `${spec.route}: Review 2 M1 — root page must hold closed info fold below list`);
				assert.doesNotMatch(basisFold[1], /\bopen\b/i, `${spec.route}: info fold must start closed`);
				assert.ok(
					basisFold[2].includes(expectedExplainer),
					`${spec.route}: Review 2 M1 — missing lens explainer "${expectedExplainer}"`,
				);
				if (spec.lens === "task") {
					assert.ok(
						basisFold[2].includes("#produktbereich-produktgruppe"),
						`${spec.route}: Review 2 M1 — task root lens explainer must link #produktbereich-produktgruppe`,
					);
				}
			}

			// Req 7 (structural): at most 20 static 375 px focusable elements before .ring-svg.
			const staticTabs = countStaticFocusableBeforeRing(html);
			assert.ok(staticTabs <= 20, `${spec.route}: Req 7 — ${staticTabs} static tab stops before .ring-svg (max 20)`);
		}

		// Req 5: /2026/amt/ & /en/2026/department/ unlinked-departments note is one sentence below .level-explorer.
		for (const route of ["/2026/amt/", "/en/2026/department/"]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			const noteMatch = html.match(/<p\b[^>]*data-years-unlinked-note[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(noteMatch, `${route}: missing department unlinked note`);
			assert.ok(
				html.indexOf("data-years-unlinked-note") > html.indexOf("rank-sum"),
				`${route}: Req 5 — department unlinked note must sit below the list`,
			);
			const text = stripTags(noteMatch[1]);
			const sentences = text.split(/[.!?]+/).filter((s) => s.trim().length > 0);
			assert.equal(sentences.length, 1, `${route}: Req 5 — department unlinked note must be one sentence ("${text}")`);
		}

		// Req 5 (0.1 % diff threshold, <= 0.1 % case): on fixture-accounts /2024/, diff is 45 / 18,400,045 = 0.00024 % <= 0.1 %,
		// so data-accounts-plan-diff-note MUST sit inside SourceNotice and NOT inside data-picture-section.
		for (const route of ["/2024/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(distAccounts, route), "utf8");
			// Review 1 L5: accounts root lead sentence must not render a stray space before ")" or ".".
			const leadMatch = html.match(/<p\b[^>]*data-lead-sentence[^>]*>([\s\S]*?)<\/p>/i);
			assert.ok(leadMatch, `${route}: missing lead sentence`);
			const leadPlain = domText(leadMatch[1]);
			assert.doesNotMatch(
				leadPlain,
				/\s+[).]/,
				`${route}: L5 — accounts lead sentence must not contain whitespace before ")" or ".": "${leadPlain}"`,
			);
			const linkInner = leadMatch[1].match(/<a\b[^>]*class="share-source-link[^"]*"[^>]*>([\s\S]*?)<\/a>/i)?.[1] ?? "";
			assert.doesNotMatch(
				linkInner,
				/^\s|\s$/,
				`${route}: L5 — share-source-link must not contain leading/trailing whitespace inside <a>`,
			);
			const picSec = html.slice(html.indexOf("data-picture-section"), html.indexOf("data-key-figures-section"));
			const srcNotice = html.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			assert.doesNotMatch(
				picSec,
				/data-accounts-plan-diff-note/,
				`${route}: Req 5 — diff <= 0.1 % must NOT appear above the ring`,
			);
			assert.match(
				srcNotice,
				/data-accounts-plan-diff-note/,
				`${route}: Req 5 — diff <= 0.1 % must move into SourceNotice`,
			);
		}

		// Req 5 (0.1 % diff threshold, > 0.1 % case): bump 2024 accounts expenses by +200,000 (~1.08 % > 0.1 %),
		// so data-accounts-plan-diff-note MUST appear above the ring in data-picture-section and NOT in SourceNotice.
		await cp(accountsApiRoot, apiLargeDiff, { recursive: true });
		const budgetPath = path.join(apiLargeDiff, "v1/budget/999990000000.json");
		const bData = JSON.parse(await readFile(budgetPath, "utf8"));
		const y2024 = bData.years.find((y) => y.fiscal_year === 2024);
		y2024.accounts.totals.expenses += 200_000;
		y2024.accounts.totals.result -= 200_000;
		await writeFile(budgetPath, JSON.stringify(bData, null, 2));
		runAstroBuild(apiLargeDiff, distLargeDiff, popFixtureApiRoot);

		for (const route of ["/2024/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(distLargeDiff, route), "utf8");
			const picSec = html.slice(html.indexOf("data-picture-section"), html.indexOf("data-key-figures-section"));
			const srcNotice = html.match(/<aside\b[^>]*data-source-notice[^>]*>([\s\S]*?)<\/aside>/i)?.[1] ?? "";
			assert.match(picSec, /data-accounts-plan-diff-note/, `${route}: Req 5 — diff > 0.1 % must appear above the ring`);
			assert.ok(
				picSec.indexOf("data-accounts-plan-diff-note") < picSec.indexOf("data-level-explorer"),
				`${route}: Req 5 — diff > 0.1 % must stand above the ring`,
			);
			assert.doesNotMatch(
				srcNotice,
				/data-accounts-plan-diff-note/,
				`${route}: Req 5 — diff > 0.1 % must not duplicate into SourceNotice`,
			);
		}

		// Req 7 (live headless Chromium measurement at true 375 px viewport; fails when REQUIRE_CHROMIUM=1, explicit skip otherwise):
		await t.test(
			"Requirement 7 (live 375 px Chromium layout targets, incl. realistic 6-area + Unassigned budget)",
			async (sub) => {
				const chromeBin = findHeadlessChrome();
				if (!chromeBin) {
					if (process.env.REQUIRE_CHROMIUM === "1") {
						assert.fail("REQUIRE_CHROMIUM=1 set, but no headless Chromium binary was found");
					}
					sub.skip("headless Chromium not installed");
					return;
				}
				const targetRoutes = [
					"/2024/",
					"/2026/",
					"/2026/aufgabe/area-2/",
					"/en/2024/",
					"/en/2026/",
					"/en/2026/task/area-2/",
				];
				const measurements = await measureLayoutAt375(chromeBin, distAccounts, targetRoutes);
				for (const m of measurements) {
					sub.diagnostic(
						`375px ${m.route}: ringTop=${m.ringTop}px tabs=${m.tabs} height=${m.scrollHeight}px overflow=${m.scrollWidth}/${m.viewportWidth}`,
					);
				}
				for (const m of measurements) {
					assert.equal(
						m.viewportWidth,
						375,
						`${m.route}: Req 7 (L2) — Chromium viewport clientWidth must be 375 px, got ${m.viewportWidth}`,
					);
					assert.ok(
						m.scrollWidth <= m.viewportWidth,
						`${m.route}: Req 7 — horizontal overflow at 375 px (scrollWidth=${m.scrollWidth} > viewportWidth=${m.viewportWidth})`,
					);
					assert.ok(
						m.ringTop >= 0 && m.ringTop < 700,
						`${m.route}: Req 7 — ring top at 375 px is ${m.ringTop} px (must be < 700 px)`,
					);
					assert.ok(
						m.tabs <= 20,
						`${m.route}: Req 7 — ${m.tabs} focusable tab stops before ring at 375 px (must be <= 20)`,
					);
					if (m.route === "/2024/" || m.route === "/en/2024/") {
						assert.ok(
							m.scrollHeight < 8000,
							`${m.route}: Req 7 — total height at 375 px is ${m.scrollHeight} px (must be < 8,000 px)`,
						);
					}
				}

				// Review 2 L4: also measure a realistic 6-area + Unassigned (7-part) budget so height < 8,000 px
				// is verified beyond the compact 3-area fixture.
				const apiSixAreas = path.join(tmpBase, "api-six-areas");
				const distSixAreas = path.join(tmpBase, "dist-six-areas");
				await cp(accountsApiRoot, apiSixAreas, { recursive: true });
				const extraSpecs = [
					{ id: "area-3", code: "3", label: "Soziales und Jugend" },
					{ id: "area-4", code: "4", label: "Gesundheit und Sport" },
					{ id: "area-5", code: "5", label: "Gestaltung der Umwelt" },
					{ id: "area-6", code: "6", label: "Zentrale Finanzleistungen" },
				];
				for (const planYear of [2026, 2025]) {
					const taskPath = path.join(apiSixAreas, `v1/budget/999990000000/plans/${planYear}/lenses/task.json`);
					const tree = JSON.parse(await readFile(taskPath, "utf8"));
					const area2 = tree.nodes.find((n) => n.id === "area-2");
					if (!area2) continue;
					const baseFigures = structuredClone(area2.figures);
					// Split area-2 across 5 equal-ish parts (area-2 + 4 new areas) so root totals stay exact.
					const splits = [0.28, 0.24, 0.18, 0.16, 0.14];
					const parts = splits.map((frac) =>
						baseFigures.map((fig) => ({
							...fig,
							income: fig.income === null ? null : Math.round(fig.income * frac),
							expenses: fig.expenses === null ? null : Math.round(fig.expenses * frac),
							result: fig.result === null ? null : Math.round(fig.result * frac),
						})),
					);
					// Adjust first part for any 1-euro rounding drift so sums equal area-2 exactly.
					for (let c = 0; c < baseFigures.length; c++) {
						for (const field of ["income", "expenses", "result"]) {
							if (baseFigures[c][field] === null) continue;
							const sumRest = parts.slice(1).reduce((acc, p) => acc + p[c][field], 0);
							parts[0][c][field] = baseFigures[c][field] - sumRest;
						}
					}
					area2.figures = parts[0];
					for (let eIdx = 0; eIdx < extraSpecs.length; eIdx++) {
						const spec = extraSpecs[eIdx];
						tree.nodes.push({
							id: spec.id,
							parent: "root",
							kind: "area",
							label: spec.label,
							code: spec.code,
							unit: null,
							figures: parts[eIdx + 1],
							kinds: undefined,
						});
					}
					await writeFile(taskPath, JSON.stringify(tree, null, 2));
				}
				runAstroBuild(apiSixAreas, distSixAreas, popFixtureApiRoot);
				const sixMeasurements = await measureLayoutAt375(chromeBin, distSixAreas, ["/2024/", "/en/2024/"]);
				for (const m of sixMeasurements) {
					sub.diagnostic(
						`375px (7-part) ${m.route}: ringTop=${m.ringTop}px tabs=${m.tabs} height=${m.scrollHeight}px overflow=${m.scrollWidth}/${m.viewportWidth}`,
					);
					assert.equal(m.viewportWidth, 375, `7-part ${m.route}: viewport must be 375 px`);
					assert.ok(m.scrollWidth <= m.viewportWidth, `7-part ${m.route}: horizontal overflow`);
					assert.ok(m.ringTop >= 0 && m.ringTop < 700, `7-part ${m.route}: ringTop=${m.ringTop}px >= 700px`);
					assert.ok(m.tabs <= 20, `7-part ${m.route}: tabs=${m.tabs} > 20`);
					assert.ok(
						m.scrollHeight < 8000,
						`7-part ${m.route}: total height at 375 px is ${m.scrollHeight} px (must be < 8,000 px)`,
					);
				}
			},
		);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Requirement 8: docs/ideas/haushalt-portal.md documents the updated level-page anatomy, closed tables, 0.1 % threshold, and census break", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /trail,\s*H1 and one sentence with the one number/i);
	assert.match(doc, /closed\s+`<details>`/i);
	assert.match(doc, /0\.1\s*%/);
	assert.match(doc, /census break/i);
	assert.match(doc, /Was zählt hier mit\?/);
});
