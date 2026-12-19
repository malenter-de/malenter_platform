// Accessibility and contrast verification for Requirement 7, nav L1-L3, and actual L2:
// - OKLCH -> WCAG contrast >= 3:1 on BarRow tracks and LevelExplorer .ring-rest in light & dark themes
// - Unique landmark accessible names on every built page (including identically titled documents on Data)
// - Unique link accessible names whenever hrefs differ on the same page
// - urlHost() handles malformed URLs gracefully (nav L2)
// - docs/ideas/haushalt-portal.md contains rule 14 (nav L3)
// - PlanYears current year carries non-colour ✓ marker (actual L2)

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { urlHost } from "../src/i18n/routes.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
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

function oklchToLinearRgb(L, C, hDeg) {
	const h = (hDeg * Math.PI) / 180;
	const a = C * Math.cos(h);
	const b = C * Math.sin(h);
	const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
	const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
	const s_ = L - 0.0894841775 * a - 1.291485548 * b;
	const l = l_ ** 3;
	const m = m_ ** 3;
	const s = s_ ** 3;
	const clamp01 = (v) => Math.min(1, Math.max(0, v));
	return [
		clamp01(+4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
		clamp01(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
		clamp01(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
	];
}

function relativeLuminance([r, g, b]) {
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(c1, c2) {
	const l1 = relativeLuminance(c1);
	const l2 = relativeLuminance(c2);
	const hi = Math.max(l1, l2);
	const lo = Math.min(l1, l2);
	return (hi + 0.05) / (lo + 0.05);
}

function parseOklchTokens(cssBlock) {
	const tokens = new Map();
	const refs = new Map();
	for (const m of cssBlock.matchAll(/(--[a-z0-9-]+)\s*:\s*oklch\(\s*([\d.]+)%?\s+([\d.]+)\s+([\d.]+)\s*\)/gi)) {
		const rawL = Number.parseFloat(m[2]);
		const L = m[0].includes("%") ? rawL / 100 : rawL;
		const C = Number.parseFloat(m[3]);
		const h = Number.parseFloat(m[4]);
		tokens.set(m[1], oklchToLinearRgb(L, C, h));
	}
	for (const m of cssBlock.matchAll(/(--[a-z0-9-]+)\s*:\s*var\((--[a-z0-9-]+)\)/gi)) {
		refs.set(m[1], m[2]);
	}
	for (let pass = 0; pass < 4; pass++) {
		for (const [k, target] of refs.entries()) {
			if (!tokens.has(k) && tokens.has(target)) {
				tokens.set(k, tokens.get(target));
			}
		}
	}
	return tokens;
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

function accessibleText(innerHtml) {
	// Remove aria-hidden="true" spans and SVG titles/paths inside aria-hidden subtrees.
	const withoutHidden = innerHtml
		.replace(/<span\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/span>/gi, " ")
		.replace(/<svg\b[^>]*\baria-hidden="true"[^>]*>[\s\S]*?<\/svg>/gi, " ");
	return stripTags(withoutHidden);
}

function checkPageLandmarksAndLinks(html, label) {
	// 1. Collect heading/element text by id for aria-labelledby resolution.
	const textById = new Map();
	for (const m of html.matchAll(/<([a-z0-9]+)\b[^>]*\bid="([^"]+)"[^>]*>([\s\S]*?)<\/\1>/gi)) {
		textById.set(m[2], accessibleText(m[3]));
	}

	// 2. Check all named landmarks (<nav>, <aside>, <section aria-label|aria-labelledby>) have unique (role, name).
	const seenLandmarks = new Map();
	for (const m of html.matchAll(/<(nav|aside|section)\b([^>]*)>/gi)) {
		const tag = m[1].toLowerCase();
		const attrs = m[2];
		const ariaLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
		const labelledBy = attrs.match(/\baria-labelledby="([^"]+)"/i)?.[1]?.trim();
		const name = ariaLabel ?? (labelledBy ? textById.get(labelledBy) : undefined);
		if (!name) continue;
		const key = `${tag}:${name}`;
		assert.equal(seenLandmarks.has(key), false, `${label}: duplicate <${tag}> landmark accessible name "${name}"`);
		seenLandmarks.set(key, true);
	}

	// 3. Check no two visible links (not aria-hidden="true" / tabindex="-1") share an accessible name for different hrefs.
	const nameToHref = new Map();
	for (const m of html.matchAll(/<a\b([^>]*)>([\s\S]*?)<\/a>/gi)) {
		const attrs = m[1];
		if (/\baria-hidden="true"/i.test(attrs)) continue;
		const href = attrs.match(/\bhref="([^"]+)"/i)?.[1];
		if (!href) continue;
		const ariaLabel = attrs.match(/\baria-label="([^"]+)"/i)?.[1]?.trim();
		const name = (ariaLabel ?? accessibleText(m[2])).trim();
		if (!name) continue;
		const prev = nameToHref.get(name);
		if (prev !== undefined) {
			assert.equal(
				prev,
				href,
				`${label}: duplicate accessible link name "${name}" points to different hrefs ("${prev}" vs "${href}")`,
			);
		} else {
			nameToHref.set(name, href);
		}
	}
}

test("Requirement 7 (contrast): BarRow tracks and LevelExplorer .ring-rest meet >= 3:1 WCAG non-text contrast in light and dark themes", async () => {
	const tokensCss = await readFile(path.join(pkgRoot, "src/styles/arbo/tokens.css"), "utf8");
	const lightIdx = tokensCss.indexOf('[data-theme$="light"]');
	const mediaDarkIdx = tokensCss.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = tokensCss.indexOf('[data-theme$="dark"]');
	const sharedIdx = tokensCss.indexOf("[data-theme] {");
	assert.ok(lightIdx >= 0 && darkIdx > lightIdx, "tokens.css must define light and dark theme blocks");
	const lightBlock = tokensCss.slice(lightIdx, mediaDarkIdx > lightIdx ? mediaDarkIdx : darkIdx);
	const darkBlock = tokensCss.slice(darkIdx, sharedIdx > darkIdx ? sharedIdx : undefined);
	const lightTokens = parseOklchTokens(lightBlock);
	const darkTokens = parseOklchTokens(darkBlock);

	const barRowSrc = await readFile(path.join(pkgRoot, "src/components/BarRow.svelte"), "utf8");
	assert.match(barRowSrc, /\.bar-track-wrap\s*\{[^}]*border\s*:\s*1px solid var\(--arbo-cat-slate\)/s);
	assert.match(barRowSrc, /\.bar-track\s*\{[^}]*fill\s*:\s*var\(--surface\)/s);

	const levelSrc = await readFile(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), "utf8");
	const ringRestRule = levelSrc.match(/\.ring-rest\s*\{([^}]*)\}/s)?.[1] ?? "";
	assert.match(ringRestRule, /fill\s*:\s*var\(--arbo-cat-slate\)/);
	assert.doesNotMatch(ringRestRule, /opacity\s*:/i, ".ring-rest must not lower contrast via opacity");

	for (const [themeName, tok] of [
		["light", lightTokens],
		["dark", darkTokens],
	]) {
		const bg = tok.get("--arbo-bg");
		const surface = tok.get("--arbo-surface");
		const slate = tok.get("--arbo-cat-slate");
		assert.ok(bg && surface && slate, `${themeName}: missing core tokens`);

		const slateVsBg = contrastRatio(slate, bg);
		assert.ok(
			slateVsBg >= 3.0,
			`${themeName}: --arbo-cat-slate vs --arbo-bg contrast ${slateVsBg.toFixed(2)}:1 must be >= 3.0:1`,
		);

		for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other"]) {
			const c = tok.get(`--arbo-chart-${slot}`);
			assert.ok(c, `${themeName}: missing --arbo-chart-${slot}`);
			const ratio = contrastRatio(c, surface);
			assert.ok(
				ratio >= 3.0,
				`${themeName}: --arbo-chart-${slot} vs --arbo-surface contrast ${ratio.toFixed(2)}:1 must be >= 3.0:1`,
			);
		}
	}
});

test("Requirement 7 & Review 1 L2 (text contrast): every text colour meets >= 4.5:1 against bg, surface and surface-2 in both themes", async () => {
	const tokensCss = await readFile(path.join(pkgRoot, "src/styles/arbo/tokens.css"), "utf8");
	const lightIdx = tokensCss.indexOf('[data-theme$="light"]');
	const mediaDarkIdx = tokensCss.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = tokensCss.indexOf('[data-theme$="dark"]');
	const sharedIdx = tokensCss.indexOf("[data-theme] {");
	const lightTokens = parseOklchTokens(tokensCss.slice(lightIdx, mediaDarkIdx > lightIdx ? mediaDarkIdx : darkIdx));
	const darkTokens = parseOklchTokens(tokensCss.slice(darkIdx, sharedIdx > darkIdx ? sharedIdx : undefined));

	// Self-test: a dimmed muted colour fails the 4.5:1 gate.
	const lightBg = lightTokens.get("--arbo-bg");
	assert.ok(lightBg, "missing light --arbo-bg");
	assert.ok(
		contrastRatio(oklchToLinearRgb(0.68, 0.02, 255), lightBg) < 4.5,
		"contrastRatio must flag a lightened muted colour below 4.5:1",
	);

	const textTokens = [
		"--arbo-text",
		"--arbo-text-muted",
		"--arbo-primary",
		"--arbo-primary-hover",
		"--arbo-primary-text",
		"--arbo-cat-emerald-text",
		"--arbo-success-text",
		"--arbo-warning-text",
		"--arbo-danger-text",
	];
	const groundTokens = ["--arbo-bg", "--arbo-surface", "--arbo-surface-2"];

	for (const [themeName, tok] of [
		["light", lightTokens],
		["dark", darkTokens],
	]) {
		for (const fgName of textTokens) {
			const fg = tok.get(fgName);
			assert.ok(fg, `${themeName}: missing ${fgName}`);
			for (const bgName of groundTokens) {
				const bg = tok.get(bgName);
				assert.ok(bg, `${themeName}: missing ${bgName}`);
				const ratio = contrastRatio(fg, bg);
				assert.ok(ratio >= 4.5, `${themeName}: ${fgName} vs ${bgName} contrast ${ratio.toFixed(2)}:1 must be >= 4.5:1`);
			}
		}

		const primaryInk = tok.get("--arbo-primary-ink");
		const primaryBg = tok.get("--arbo-primary");
		assert.ok(primaryInk && primaryBg, `${themeName}: missing primary button tokens`);
		const btnRatio = contrastRatio(primaryInk, primaryBg);
		assert.ok(
			btnRatio >= 4.5,
			`${themeName}: --arbo-primary-ink vs --arbo-primary contrast ${btnRatio.toFixed(2)}:1 must be >= 4.5:1`,
		);
	}
});

test("Requirement 7, nav L1-L3, actual L2: all built pages have unique landmarks and unique link names per href, PlanYears marks current year with ✓, urlHost handles invalid URLs, and rule 14 exists", async () => {
	// nav L2: urlHost does not throw on malformed URLs.
	assert.equal(urlHost("https://example.invalid/doc.pdf"), "example.invalid");
	assert.equal(urlHost("not-a-valid-url"), "not-a-valid-url");

	// nav L3: rule 14 exists in docs/ideas/haushalt-portal.md.
	const ideaDoc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(ideaDoc, /\n14\.\s+/, "nav L3: docs/ideas/haushalt-portal.md must contain rule 14");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-req7-a11y-"));
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		const htmlFiles = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
		let planYearPages = 0;

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			checkPageLandmarksAndLinks(html, rel);

			// Requirement 9: every non-redirect page carries print-only footer line with full page URL and release label.
			const printMeta = html.match(/<p\b[^>]*data-print-meta[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				printMeta.includes("https://") && printMeta.includes("2026-01-15.1"),
				`${rel}: Req 9 — print footer must carry full page URL and release label (got "${printMeta}")`,
			);

			if (html.includes('class="plan-years')) {
				planYearPages += 1;
				const hasCurrentYear = /<main\b[^>]*\bdata-basis="/i.test(html);
				if (hasCurrentYear) {
					assert.match(
						html,
						/data-year-current-mark[^>]*>\s*✓\s*<\/span>/,
						`${rel}: actual L2 — current year in PlanYears must carry non-colour ✓ mark`,
					);
				} else {
					assert.doesNotMatch(
						html,
						/data-year-current-mark/,
						`${rel}: neutral page without current year must not carry ✓ mark`,
					);
				}
			}
		}
		assert.ok(planYearPages > 100, `Expected >100 year pages with PlanYears, got ${planYearPages}`);
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("hh-web-polish Req 13 (a11y on fixture-taxes): income and investment pages carry unique landmarks/links, print footer and PlanYears ✓ mark", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-req13-a11y-taxes-"));
	try {
		runAstroBuild(taxesApiRoot, distDir);
		const htmlFiles = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
		let incomePages = 0;
		let investmentPages = 0;

		for (const rel of htmlFiles) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			checkPageLandmarksAndLinks(html, `taxes:${rel}`);

			if (/(?:^|\/)(?:einnahmen|income)\//.test(rel)) incomePages += 1;
			if (/(?:^|\/)(?:investitionen|investments)\//.test(rel)) investmentPages += 1;

			const printMeta = html.match(/<p\b[^>]*data-print-meta[^>]*>([\s\S]*?)<\/p>/i)?.[1] ?? "";
			assert.ok(
				printMeta.includes("https://") && printMeta.includes("2026-12-18.1"),
				`taxes:${rel}: print footer must carry full page URL and release label (got "${printMeta}")`,
			);

			if (html.includes('class="plan-years')) {
				const hasCurrentYear = /<main\b[^>]*\bdata-basis="/i.test(html);
				if (hasCurrentYear) {
					assert.match(
						html,
						/data-year-current-mark[^>]*>\s*✓\s*<\/span>/,
						`taxes:${rel}: current year in PlanYears must carry non-colour ✓ mark`,
					);
				} else {
					assert.doesNotMatch(
						html,
						/data-year-current-mark/,
						`taxes:${rel}: neutral page without current year must not carry ✓ mark`,
					);
				}
			}
		}
		assert.ok(incomePages >= 12, `Expected >= 12 non-redirect income pages in fixture-taxes, got ${incomePages}`);
		assert.ok(
			investmentPages >= 8,
			`Expected >= 8 non-redirect investment pages in fixture-taxes, got ${investmentPages}`,
		);
	} finally {
		await rm(distDir, { recursive: true, force: true });
	}
});

test("nav L1: Data page keeps landmark and link names unique even when two documents share the same title", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-req7-dupdoc-"));
	const apiDir = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const docsPath = path.join(apiDir, "v1/budget/999990000000/documents.json");
		const docsData = JSON.parse(await readFile(docsPath, "utf8"));
		// Give both documents the exact same title.
		for (const doc of docsData.documents) {
			doc.title = "Haushaltsplan der Musterstadt";
		}
		await writeFile(docsPath, JSON.stringify(docsData, null, 2), "utf8");

		runAstroBuild(apiDir, distDir);
		for (const rel of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distDir, rel), "utf8");
			checkPageLandmarksAndLinks(html, rel);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
