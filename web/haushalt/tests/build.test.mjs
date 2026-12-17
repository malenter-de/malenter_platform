// End-to-end build verification tests on the generated static HTML in dist/.
// Builds the site from the Musterstadt fixture, verifies Requirement 9 checks
// on the start page and placeholder pages, verifies Requirement 10 (build fails
// without HAUSHALT_API_DIR), and verifies style/municipality source invariants.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { mkdir, mkdtemp, readdir, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const multiFixtureRoot = path.join(pkgRoot, "tests/fixture-multi/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
const distDir = path.join(pkgRoot, "dist");
const srcDir = path.join(pkgRoot, "src");
const NBSP = "\u00A0";

function runAstroBuild(apiDir, { ars, outDir } = {}) {
	const env = { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" };
	if (apiDir === undefined) {
		delete env.HAUSHALT_API_DIR;
	} else {
		env.HAUSHALT_API_DIR = apiDir;
	}
	if (ars === undefined) {
		delete env.HAUSHALT_ARS;
	} else {
		env.HAUSHALT_ARS = ars;
	}
	const args = outDir ? ["build", "--outDir", outDir] : ["build"];
	return spawnSync(astroBin, args, {
		cwd: pkgRoot,
		env,
		encoding: "utf8",
	});
}

function assertImagesAndSvgsAccessible(html, pageLabel) {
	const imgTags = html.match(/<img\b[^>]*>/gi) ?? [];
	for (const tag of imgTags) {
		const hasAlt = /\balt\s*=\s*["'][^"']*["']/i.test(tag);
		const isDecorative = /\baria-hidden\s*=\s*["']true["']/i.test(tag);
		assert.ok(hasAlt || isDecorative, `${pageLabel}: <img> lacks alt or aria-hidden="true": ${tag}`);
	}

	const svgMatches = html.matchAll(/<svg\b([^>]*)>([\s\S]*?)<\/svg>/gi);
	for (const match of svgMatches) {
		const attrs = match[1];
		const inner = match[2];
		const isDecorative = /\baria-hidden\s*=\s*["']true["']/i.test(attrs);
		const hasLabel = /\baria-label(?:ledby)?\s*=\s*["'][^"']+["']/i.test(attrs);
		const hasTitle = /<title\b[^>]*>[\s\S]+?<\/title>/i.test(inner);
		assert.ok(
			isDecorative || hasLabel || hasTitle,
			`${pageLabel}: <svg> lacks text alternative or aria-hidden="true": <svg${attrs}>`,
		);
	}
}

test("package.json declares all required scripts", async () => {
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	for (const script of ["build", "check", "fix", "gen:api", "gen:api:check", "test:unit"]) {
		assert.ok(pkg.scripts[script], `missing script: ${script}`);
	}
});

test("build without HAUSHALT_API_DIR fails with the data module error", () => {
	const result = runAstroBuild(undefined);
	assert.notEqual(result.status, 0, "astro build must fail when HAUSHALT_API_DIR is unset");
	const combined = `${result.stdout}\n${result.stderr}`;
	assert.match(
		combined,
		/Environment variable HAUSHALT_API_DIR is not set/,
		`Expected data module error message in output:\n${combined}`,
	);
});

test("build selects municipality via HAUSHALT_ARS and fails clearly on ambiguity or unknown ARS", async () => {
	// Keep temporary build output on the same filesystem as .astro/ to avoid cross-device EXDEV renames.
	const astroCacheDir = path.join(pkgRoot, ".astro");
	await mkdir(astroCacheDir, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCacheDir, "test-out-"));
	try {
		// Unset HAUSHALT_ARS with two municipalities must fail naming both.
		const ambiguous = runAstroBuild(multiFixtureRoot, { outDir: tmpOut });
		assert.notEqual(
			ambiguous.status,
			0,
			"build must fail when release has several municipalities and HAUSHALT_ARS is unset",
		);
		const ambiguousOut = `${ambiguous.stdout}\n${ambiguous.stderr}`;
		assert.match(ambiguousOut, /HAUSHALT_ARS/);
		assert.match(ambiguousOut, /999990000000/);
		assert.match(ambiguousOut, /Musterstadt/);
		assert.match(ambiguousOut, /999990000002/);
		assert.match(ambiguousOut, /Nachbardorf/);

		// Unknown HAUSHALT_ARS must fail naming all available municipalities.
		const unknown = runAstroBuild(multiFixtureRoot, { ars: "999990000999", outDir: tmpOut });
		assert.notEqual(unknown.status, 0, "build must fail when HAUSHALT_ARS is not in the release");
		const unknownOut = `${unknown.stdout}\n${unknown.stderr}`;
		assert.match(unknownOut, /999990000999/);
		assert.match(unknownOut, /999990000000/);
		assert.match(unknownOut, /Musterstadt/);
		assert.match(unknownOut, /999990000002/);
		assert.match(unknownOut, /Nachbardorf/);

		// Matching HAUSHALT_ARS builds the second municipality (Nachbardorf), not the first.
		const selected = runAstroBuild(multiFixtureRoot, { ars: "999990000002", outDir: tmpOut });
		assert.equal(selected.status, 0, `build for Nachbardorf failed:\n${selected.stdout}\n${selected.stderr}`);
		const html = await readFile(path.join(tmpOut, "index.html"), "utf8");
		assert.match(html, /Nachbardorf/);
		assert.doesNotMatch(html, /Musterstadt/);
	} finally {
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("build from fixture renders accessible start page, subpages and robots.txt", async () => {
	const result = runAstroBuild(fixtureRoot);
	assert.equal(result.status, 0, `astro build failed:\n${result.stdout}\n${result.stderr}`);

	const indexHtml = await readFile(path.join(distDir, "index.html"), "utf8");

	// HTML root, robots, title, description, landmarks and skip link.
	assert.match(indexHtml, /<html\b[^>]*\blang="de"/);
	assert.match(indexHtml, /<html\b[^>]*\bdata-area="arbosphere"/);
	assert.match(indexHtml, /<meta\b[^>]*name="robots"[^>]*content="noindex, nofollow"/);
	assert.match(indexHtml, /<title>[^<]*Offener Haushalt[^<]*Musterstadt[^<]*<\/title>/);
	assert.match(indexHtml, /<meta\b[^>]*name="description"[^>]*content="[^"]+"/);
	assert.match(indexHtml, /<a\b[^>]*href="#main"[^>]*>/);
	assert.match(indexHtml, /<header\b/);
	assert.match(indexHtml, /<nav\b[^>]*aria-label="Hauptnavigation"/);
	assert.match(indexHtml, /<main\b[^>]*id="main"/);
	assert.match(indexHtml, /<footer\b/);

	// Exactly one h1, phrased as a question naming the municipality from the data.
	const h1Matches = [...indexHtml.matchAll(/<h1\b[^>]*>([\s\S]*?)<\/h1>/gi)];
	assert.equal(h1Matches.length, 1, "start page must have exactly one <h1>");
	assert.match(h1Matches[0][1], /Musterstadt/);
	assert.match(h1Matches[0][1].trim(), /\?$/);

	// Planned figures, invented total in short form, gender-inclusive prose and partial-plan note.
	assert.ok(indexHtml.includes(`20,0${NBSP}Mio.${NBSP}€`), "start page must show invented total in short form");
	assert.ok(indexHtml.includes(`20,5${NBSP}Mio.${NBSP}€`), "start page must show planned income");
	assert.ok(indexHtml.includes(`+500${NBSP}Tsd.${NBSP}€`), "start page must show planned result");
	assert.match(indexHtml, /\bgeplant/i);
	assert.match(indexHtml, /Bürgerinnen und Bürger/);
	assert.match(indexHtml, /Teilpläne/);

	// Footer metadata: release label, date, licence, malenter.de legal links, independence note.
	assert.ok(indexHtml.includes("2026-01-15.1"), "footer must include release label");
	assert.ok(indexHtml.includes("15. Januar 2026"), "footer must include formatted release date");
	assert.ok(indexHtml.includes("CC-BY-4.0"), "footer must include data licence");
	assert.match(indexHtml, /https:\/\/malenter\.de\/#imprint/);
	assert.match(indexHtml, /https:\/\/malenter\.de\/datenschutz\//);
	assert.match(indexHtml, /keine offizielle Seite/);

	// One bar row per top-level area/bucket in ranked order (10 Mio -> 7 Mio -> 3 Mio).
	const barRows = [...indexHtml.matchAll(/data-bar-row\b/g)];
	assert.equal(barRows.length, 3, "start page must render one BarRow per top-level task area/bucket");
	const posSchule = indexHtml.indexOf("Schule und Kultur");
	const posVerwaltung = indexHtml.indexOf("Innere Verwaltung");
	const posUnassigned = indexHtml.indexOf("Ohne Zuordnung");
	assert.ok(posSchule > 0 && posVerwaltung > 0 && posUnassigned > 0, "all top-level task labels must appear");
	assert.ok(
		posSchule < posVerwaltung && posVerwaltung < posUnassigned,
		"bar rows must be ranked descending by planned expenses",
	);

	// Zero JavaScript shipped and accessible SVG/img marks.
	assert.doesNotMatch(indexHtml, /<script\b/i, "start page must ship no <script> element");
	assertImagesAndSvgsAccessible(indexHtml, "index.html");

	// Placeholder pages: daten, methode, glossar.
	for (const [slug, heading] of [
		["daten", "Daten"],
		["methode", "Methode"],
		["glossar", "Glossar"],
	]) {
		const html = await readFile(path.join(distDir, slug, "index.html"), "utf8");
		assert.match(html, /<html\b[^>]*\blang="de"/, `${slug}: lang="de"`);
		assert.match(html, /<meta\b[^>]*name="robots"[^>]*content="noindex, nofollow"/, `${slug}: robots meta`);
		const subH1 = [...html.matchAll(/<h1\b[^>]*>([\s\S]*?)<\/h1>/gi)];
		assert.equal(subH1.length, 1, `${slug}: exactly one <h1>`);
		assert.equal(subH1[0][1].trim(), heading, `${slug}: heading text`);
		assert.ok(html.includes("Diese Seite entsteht gerade."), `${slug}: honest placeholder sentence`);
		assert.doesNotMatch(html, /<script\b/i, `${slug}: no <script> element`);
		assertImagesAndSvgsAccessible(html, `${slug}/index.html`);
	}

	// robots.txt disallows all crawlers.
	const robots = await readFile(path.join(distDir, "robots.txt"), "utf8");
	assert.match(robots, /^User-agent:\s*\*/m);
	assert.match(robots, /^Disallow:\s*\/$/m);
});

async function collectFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(fullPath)));
		} else if (entry.isFile()) {
			files.push(fullPath);
		}
	}
	return files;
}

test("no raw colour literals exist outside src/styles/arbo/ and src/styles/theme.css", async () => {
	const arboDir = path.join(srcDir, "styles/arbo");
	const themeCss = path.join(srcDir, "styles/theme.css");
	const files = await collectFiles(srcDir);
	const colorPattern = /(?:^|[^&\w-])(?:#[0-9a-fA-F]{3,8}\b|\b(?:rgba?|hsla?|oklch|oklab)\s*\()/m;

	for (const filePath of files) {
		if (filePath.startsWith(`${arboDir}${path.sep}`) || filePath === themeCss) {
			continue;
		}
		if (!/\.(css|astro|svelte)$/.test(filePath)) {
			continue;
		}
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		assert.equal(colorPattern.test(content), false, `Raw colour literal found in ${rel}`);
	}
});

test("no real municipality name is hardcoded anywhere in src/", async () => {
	const files = await collectFiles(srcDir);
	// Match standalone municipality name without flagging the project domain malenter.de.
	const realPlacePattern = /\bMalente\b/i;
	for (const filePath of files) {
		if (!/\.(ts|js|mjs|astro|svelte|css)$/.test(filePath)) {
			continue;
		}
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		assert.equal(realPlacePattern.test(content), false, `Real municipality name found in ${rel}`);
	}
});
