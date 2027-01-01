// Astro post-build integration for web/termine:
// 1. Verifies dist/ holds no path owned by the feeds upload (abo/, api/v1/, termin/<uuid>.ics).
// 2. Generates dist/sitemap.xml and dist/robots.txt via web-shared/scripts/live-build.
// 3. Rewrites dist/.htaccess with canonical 301 HTTPS redirect and tight CSP.
// 4. Writes dist/.portal-id ("termine").

import { existsSync } from "node:fs";
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import {
	buildCanonicalHttpsRedirect,
	buildCspHeader,
	collectHtmlBuildInfo,
	extractInlineScriptHashes,
	MAX_SITEMAP_BYTES,
	MAX_SITEMAP_URLS,
	parseHtmlHeadInfo,
	renderRobotsTxt,
	renderSitemapXml,
	validateHttpsSite,
} from "web-shared/scripts/live-build";

export const SITEMAP_URL_LIMIT = MAX_SITEMAP_URLS;
export const SITEMAP_BYTE_LIMIT = MAX_SITEMAP_BYTES;
export const GENERATED_CSP_MARKER = "# generated-csp-by-termine-live-build";

export {
	extractInlineScriptHashes,
	parseHtmlHeadInfo as inspectPageHead,
	renderRobotsTxt as buildRobotsTxt,
	renderSitemapXml as buildSitemapXml,
};

/** Paths owned strictly by the feeds upload (`termine.upload.is_owned_feed_path`). */
export const FOREIGN_FEED_PATTERNS = [
	/^abo\/[a-z0-9][a-z0-9-]*\.(ics|xml)$/,
	/^api\/v1\/(dates|feeds|sources)\.json$/,
	/^termin\/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.ics$/,
];

const HTTPS_MARKER_RE = /# HTTPS_REDIRECT_START[\s\S]*?# HTTPS_REDIRECT_END/;
const DATE_PREFIX_RE = /^(\d{4}-\d{2}-\d{2})/;

/** Return true if `relPath` lies in a path owned by the feeds upload. */
export function isForeignFeedPath(relPath) {
	return FOREIGN_FEED_PATTERNS.some((rx) => rx.test(relPath));
}

/** Throw if `outDir` contains any file matching a feeds-owned foreign path (Requirement 1c). */
export async function assertNoForeignDistFiles(outDir) {
	const entries = await readdir(outDir, { recursive: true, withFileTypes: true });
	const allFiles = entries
		.filter((e) => e.isFile())
		.map((e) => path.relative(outDir, path.join(e.parentPath, e.name)).split(path.sep).join("/"))
		.sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
	const bad = allFiles.filter(isForeignFeedPath);
	if (bad.length > 0) {
		throw new Error(`termine live-build: dist/ must never ship feeds-owned path(s): ${bad.join(", ")}`);
	}
	return allFiles;
}

/** Build the tight Content-Security-Policy for web/termine. */
export function buildTermineCsp(scriptHashes) {
	return buildCspHeader(scriptHashes, { imgSrc: "'self'", connectSrc: "'self'", formAction: "'none'" });
}

/** Apply canonical HTTPS host redirect and generated CSP header to `.htaccess`. */
export function renderTermineHtaccess({ template, host, scriptHashes }) {
	const canonicalRedirect = buildCanonicalHttpsRedirect(host, { indented: true, markers: true });

	if (!HTTPS_MARKER_RE.test(template)) {
		throw new Error("termine live-build: public/.htaccess is missing HTTPS_REDIRECT_START/END markers.");
	}
	const base = template
		.replace(HTTPS_MARKER_RE, canonicalRedirect)
		.replace(/\n*# generated-csp-by-termine-live-build[\s\S]*$/, "")
		.trimEnd();
	const csp = buildTermineCsp(scriptHashes);
	return `${base}\n\n${GENERATED_CSP_MARKER}\n<IfModule mod_headers.c>\n\tHeader always set Content-Security-Policy "${csp}"\n</IfModule>\n`;
}

/** Determine the data date (`YYYY-MM-DD`) from `TERMINE_API_DIR/dates.json`'s `written_at`. */
export async function resolveTermineDataDate(apiDir = process.env.TERMINE_API_DIR?.trim()) {
	if (!apiDir) {
		throw new Error("termine live-build: TERMINE_API_DIR is not set; cannot determine sitemap lastmod.");
	}
	const datesFile = path.join(path.resolve(apiDir), "dates.json");
	if (!existsSync(datesFile)) {
		throw new Error(`termine live-build: missing ${datesFile} for sitemap lastmod.`);
	}
	const parsed = JSON.parse(await readFile(datesFile, "utf8"));
	const writtenAt = parsed?.written_at;
	const dateMatch = typeof writtenAt === "string" ? DATE_PREFIX_RE.exec(writtenAt) : null;
	if (!dateMatch) {
		throw new Error(`termine live-build: invalid written_at in ${datesFile}.`);
	}
	return dateMatch[1];
}

/** Write `dist/.htaccess`, `dist/sitemap.xml`, `dist/robots.txt`, `dist/.portal-id`, and enforce foreign path boundary. */
export async function emitTermineDeployFiles({ outDir, site, apiDir }) {
	const { siteOrigin, host } = validateHttpsSite(site, "termine live-build");

	await assertNoForeignDistFiles(outDir);
	const { scriptHashes, sitemapEntries } = await collectHtmlBuildInfo(outDir, siteOrigin, {
		requireBilingualHreflang: true,
		label: "termine live-build",
	});

	const lastmod = await resolveTermineDataDate(apiDir);
	const sitemapXml = renderSitemapXml(sitemapEntries, lastmod);
	await writeFile(path.join(outDir, "sitemap.xml"), sitemapXml, "utf8");

	const robotsPath = path.join(outDir, "robots.txt");
	const existingRobots = existsSync(robotsPath) ? await readFile(robotsPath, "utf8") : "";
	await writeFile(robotsPath, renderRobotsTxt(existingRobots, siteOrigin), "utf8");

	const htaccessPath = path.join(outDir, ".htaccess");
	if (!existsSync(htaccessPath)) {
		throw new Error(`termine live-build: missing ${htaccessPath} copied from public/.htaccess.`);
	}
	const htaccessTemplate = await readFile(htaccessPath, "utf8");
	const renderedHtaccess = renderTermineHtaccess({ template: htaccessTemplate, host, scriptHashes });
	await writeFile(htaccessPath, renderedHtaccess, "utf8");
	await writeFile(path.join(outDir, ".portal-id"), "termine\n", "utf8");

	await assertNoForeignDistFiles(outDir);

	return {
		host,
		siteOrigin,
		lastmod,
		sitemapCount: sitemapEntries.length,
		scriptHashes,
	};
}

/** Astro integration writing `.htaccess`, `sitemap.xml`, `robots.txt`, and `.portal-id` after build. */
export default function termineLiveBuild() {
	let configuredSite = "";
	return {
		name: "termine-live-build",
		hooks: {
			"astro:config:done": ({ config }) => {
				configuredSite = config.site ?? "";
			},
			"astro:build:done": async ({ dir, logger }) => {
				const outDir = fileURLToPath(dir);
				const summary = await emitTermineDeployFiles({ outDir, site: configuredSite });
				logger.info(
					`wrote .htaccess (${summary.scriptHashes.length} script hash(es)), sitemap.xml (${summary.sitemapCount} URLs, lastmod ${summary.lastmod}), robots.txt and .portal-id for ${summary.host}`,
				);
			},
		},
	};
}
