// Unit tests for Group 4 shared live-build and deploy-sync helpers, plus the
// Requirement 3 self-audit ensuring web/_shared knows no portal or municipality.

import assert from "node:assert/strict";
import { mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	classifyPath,
	countLftpDeletions,
	DELETION_MARKER,
	formatLftpDeletionCount,
	MANIFEST_VERSION,
	renderLftpScript,
	selectDeployPlan,
} from "../scripts/_deploy-sync-core.mjs";
import {
	buildCanonicalHttpsRedirect,
	buildCspHeader,
	collectHtmlBuildInfo,
	extractInlineScriptHashes,
	parseHtmlHeadInfo,
	renderRobotsTxt,
	renderSitemapXml,
	stripSvelteSsrComments,
	validateHttpsSite,
} from "../scripts/live-build.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const sharedRoot = path.resolve(here, "..");

test("live-build helpers hash inline scripts, parse head metadata, build CSP/redirects, and render sitemap/robots", () => {
	const html = `<!doctype html><html><head>
		<link rel="canonical" href="https://example.invalid/" />
		<link rel="alternate" hreflang="en" href="https://example.invalid/en/" />
		<link rel="alternate" hreflang="de" href="https://example.invalid/" />
		<link rel="alternate" hreflang="x-default" href="https://example.invalid/" />
		<script>window.__ok = 1;</script>
		<script type="application/ld+json">{"@type":"WebSite"}</script>
		<script src="/_astro/app.js"></script>
	</head><body></body></html>`;

	const hashes = extractInlineScriptHashes(html);
	assert.equal(hashes.length, 1);
	assert.match(hashes[0], /^'sha256-[A-Za-z0-9+/=]+'$/);

	const head = parseHtmlHeadInfo(html, "https://example.invalid/");
	assert.equal(head.indexable, true);
	assert.deepEqual(
		head.alternates.map((a) => a.hreflang),
		["de", "en", "x-default"],
	);

	const csp = buildCspHeader(hashes, { imgSrc: "'self'", connectSrc: "'none'", formAction: "'none'" });
	assert.equal(
		csp,
		[
			"default-src 'self'",
			`script-src 'self' ${hashes[0]}`,
			"style-src 'self' 'unsafe-inline'",
			"img-src 'self'",
			"font-src 'self'",
			"connect-src 'none'",
			"object-src 'none'",
			"base-uri 'self'",
			"form-action 'none'",
			"frame-ancestors 'none'",
		].join("; "),
	);
	const cspWithoutConnect = buildCspHeader([], { imgSrc: "'self' data:", formAction: "'self'" });
	assert.equal(
		cspWithoutConnect,
		[
			"default-src 'self'",
			"script-src 'self'",
			"style-src 'self' 'unsafe-inline'",
			"img-src 'self' data:",
			"font-src 'self'",
			"object-src 'none'",
			"base-uri 'self'",
			"form-action 'self'",
			"frame-ancestors 'none'",
		].join("; "),
	);

	const redirect = buildCanonicalHttpsRedirect("portal.example.invalid", { indented: true, markers: true });
	assert.match(redirect, /^# HTTPS_REDIRECT_START\n\tRewriteCond %\{SERVER_PORT\} !=443 \[OR\]/);
	assert.match(redirect, /https:\/\/portal\.example\.invalid\/\$1 \[R=301,L\]/);

	const xml = renderSitemapXml([{ loc: "https://example.invalid/", alternates: head.alternates }], "2026-05-15");
	assert.match(xml, /<loc>https:\/\/example\.invalid\/<\/loc>/);
	assert.throws(() => renderSitemapXml([], "2026-05-15"), /empty sitemap\.xml/i);

	const robots = renderRobotsTxt(
		"User-agent: *\nSitemap: https://old.invalid/sitemap.xml\n",
		"https://example.invalid",
	);
	assert.equal(robots, "User-agent: *\nSitemap: https://example.invalid/sitemap.xml\n");

	assert.deepEqual(validateHttpsSite("https://example.invalid/sub"), {
		siteOrigin: "https://example.invalid",
		host: "example.invalid",
	});
	assert.throws(() => validateHttpsSite("http://example.invalid"), /https:\/\//);
	assert.equal(stripSvelteSsrComments().name, "strip-svelte-ssr-comments");
});

test("collectHtmlBuildInfo enforces DE/EN hreflang counterparts when requireBilingualHreflang is set", async () => {
	const dir = await mkdtemp(path.join(os.tmpdir(), "web-shared-hreflang-"));
	try {
		const missingEnHtml = `<!doctype html><html><head>
			<link rel="canonical" href="https://example.invalid/" />
			<link rel="alternate" hreflang="de" href="https://example.invalid/" />
		</head><body></body></html>`;
		await writeFile(path.join(dir, "index.html"), missingEnHtml, "utf8");

		await assert.rejects(
			() => collectHtmlBuildInfo(dir, "https://example.invalid", { requireBilingualHreflang: true }),
			/missing DE\/EN hreflang counterparts/,
		);
		const relaxed = await collectHtmlBuildInfo(dir, "https://example.invalid", { requireBilingualHreflang: false });
		assert.equal(relaxed.sitemapEntries.length, 1);

		const bilingualHtml = `<!doctype html><html><head>
			<link rel="canonical" href="https://example.invalid/" />
			<link rel="alternate" hreflang="de" href="https://example.invalid/" />
			<link rel="alternate" hreflang="en" href="https://example.invalid/en/" />
		</head><body></body></html>`;
		await writeFile(path.join(dir, "index.html"), bilingualHtml, "utf8");
		const strictOk = await collectHtmlBuildInfo(dir, "https://example.invalid", { requireBilingualHreflang: true });
		assert.equal(strictOk.sitemapEntries.length, 1);
	} finally {
		await rm(dir, { recursive: true, force: true });
	}
});

test("deploy-sync classifies phases, builds ordered incremental plans, and counts full deletions", () => {
	assert.equal(classifyPath("daten/2026-01-01.1/a.csv"), "release");
	assert.equal(classifyPath("daten/index.html"), "page");
	assert.equal(classifyPath("_astro/app.abc.js"), "asset");
	assert.equal(classifyPath(".htaccess"), "htaccess");

	const h1 = "a".repeat(64);
	const h2 = "b".repeat(64);
	const plan = selectDeployPlan(
		{ version: MANIFEST_VERSION, files: { "index.html": h2, ".htaccess": h1 } },
		{ version: MANIFEST_VERSION, files: { "index.html": h1, ".htaccess": h1, "old/index.html": h1 } },
	);
	assert.equal(plan.mode, "incremental");
	assert.deepEqual(plan.pageUploads, ["index.html"]);
	assert.deepEqual(plan.deletions, ["old/index.html"]);
	const script = renderLftpScript(plan, { distDir: "/d", stageDir: "/s", manifestPath: "/m.json" });
	assert.ok(script.indexOf("rm './.deploy-manifest.json'") < script.indexOf("rm './old/index.html'"));

	const counts = countLftpDeletions(
		`Removing old file 'replaced'\n${DELETION_MARKER}\nRemoving old file 'a'\nRemoving old directory 'dir'\n`,
	);
	assert.deepEqual(counts, { files: 1, directories: 1 });
	assert.equal(formatLftpDeletionCount(counts), "1 file and 1 folder deleted");
});

// Match portal/domain stems at any word start or camelCase boundary (so
// `budgetRows`, `loadBudget`, `electionDate`, `HAUSHALT_API_DIR` all match,
// while unrelated English words like `selection` or `determine` do not).
const FORBIDDEN_PORTAL_RE =
	/(?:(?<![A-Za-z])(?:[Hh]aushalt|[Ww]ahlen|[Tt]ermine|[Bb]evoelkerung|[Ff]inanzstatistik|[Bb]udget|[Ee]lection|[Cc]alendar|[Mm]alente|[Cc]ouncil|[Bb]allot|[Tt]urnout|[Ff]iscal|[Pp]olling|[Gg]emeinderat|[Pp]artei|[Ss]itzverteilung|HAUSHALT|WAHLEN|TERMINE|BEVOELKERUNG|FINANZSTATISTIK|BUDGET|ELECTION|CALENDAR|MALENTE|COUNCIL|BALLOT|TURNOUT|FISCAL)|(?<=[a-z])(?:Haushalt|Wahlen|Termine|Bevoelkerung|Finanzstatistik|Budget|Election|Calendar|Malente|Council|Ballot|Turnout|Fiscal|Polling|Gemeinderat|Partei|Sitzverteilung))/;

test("Requirement 3: portal-word pattern catches camelCase and compound identifiers without flagging English words like selection", () => {
	for (const sample of [
		"budgetRows",
		"loadBudget",
		"electionDate",
		"getElection",
		"calendarFeed",
		"haushaltPlan",
		"wahlenMap",
		"termineList",
		"HAUSHALT_API_DIR",
		"councilParty",
		"ballot turnout",
		"loadFiscalYear",
	]) {
		assert.match(sample, FORBIDDEN_PORTAL_RE, `Expected forbidden portal pattern to match ${sample}`);
	}
	assert.doesNotMatch("selection", FORBIDDEN_PORTAL_RE);
	assert.doesNotMatch("determine", FORBIDDEN_PORTAL_RE);
});

test("Requirement 3: web/_shared source, scripts and testing helpers contain no portal names or portal env vars", async () => {
	const violations = [];
	for (const subdir of ["src", "scripts", "testing"]) {
		const base = path.join(sharedRoot, subdir);
		const entries = await readdir(base, { recursive: true, withFileTypes: true });
		for (const ent of entries) {
			if (!ent.isFile()) continue;
			if (!/\.(?:ts|js|mjs|astro|css|d\.ts)$/.test(ent.name)) continue;
			const full = path.join(ent.parentPath, ent.name);
			const rel = path.relative(sharedRoot, full);
			const text = (await readFile(full, "utf8")).replaceAll("text/calendar; charset=utf-8", "");
			const match = text.match(FORBIDDEN_PORTAL_RE);
			if (match) {
				violations.push(`${rel}: matched forbidden portal word ${JSON.stringify(match[0])}`);
			}
		}
	}
	assert.deepEqual(violations, [], `web/_shared must stay portal-agnostic:\n${violations.join("\n")}`);
});

test("no production portal script imports from web-shared/testing/*", async () => {
	const webRoot = path.resolve(sharedRoot, "..");
	const violations = [];
	for (const ent of await readdir(webRoot, { withFileTypes: true })) {
		if (!ent.isDirectory() || ent.name === "_shared" || ent.name === "node_modules" || ent.name.startsWith(".")) {
			continue;
		}
		const scriptsDir = path.join(webRoot, ent.name, "scripts");
		let entries;
		try {
			entries = await readdir(scriptsDir, { withFileTypes: true });
		} catch {
			continue;
		}
		for (const file of entries) {
			if (!file.isFile() || !/\.(?:mjs|js|ts)$/.test(file.name) || file.name === "run-tests.mjs") continue;
			const full = path.join(scriptsDir, file.name);
			const text = await readFile(full, "utf8");
			if (/web-shared\/testing\b/.test(text)) {
				violations.push(`${path.relative(webRoot, full)}: imports from web-shared/testing/*`);
			}
		}
	}
	assert.deepEqual(
		violations,
		[],
		`Production scripts must not depend on web-shared/testing:\n${violations.join("\n")}`,
	);
});
