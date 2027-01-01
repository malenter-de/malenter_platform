// Verifies theme token coverage in both light and dark modes, theme.css rules,
// and ThemeScript's runtime behaviour (automatic device tracking, toggling, and
// removing stored choice when returning to the device's theme).

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const sharedSrcDir = path.resolve(pkgRoot, "../_shared/src");
const srcDir = path.join(pkgRoot, "src");

function stripComments(css) {
	return css.replace(/\/\*[\s\S]*?\*\//g, "");
}

/**
 * Parse top-level and @media CSS rule blocks into { media, selector, declarations }
 * where declarations is a Map<customPropName, value>.
 */
function parseCustomPropertyBlocks(css, mediaContext = null) {
	const clean = stripComments(css);
	const blocks = [];
	let i = 0;
	while (i < clean.length) {
		const openIdx = clean.indexOf("{", i);
		if (openIdx === -1) break;
		const header = clean.slice(i, openIdx).trim();
		let depth = 1;
		let j = openIdx + 1;
		while (j < clean.length && depth > 0) {
			if (clean[j] === "{") depth += 1;
			else if (clean[j] === "}") depth -= 1;
			j += 1;
		}
		const body = clean.slice(openIdx + 1, j - 1);
		i = j;

		if (header.startsWith("@media")) {
			blocks.push(...parseCustomPropertyBlocks(body, header));
			continue;
		}
		if (header.startsWith("@")) {
			continue;
		}

		const declarations = new Map();
		for (const match of body.matchAll(/(--[a-zA-Z0-9-]+)\s*:\s*([^;]+);/g)) {
			declarations.set(match[1], match[2].trim());
		}
		if (declarations.size > 0) {
			blocks.push({ media: mediaContext, selector: header, declarations });
		}
	}
	return blocks;
}

function selectorMatchesMode(selector, media, mode) {
	const parts = selector.split(",").map((s) => s.trim());
	const isPrefersDark = media !== null && /prefers-color-scheme\s*:\s*dark/.test(media);

	if (mode === "light") {
		if (isPrefersDark) return false;
		return parts.some(
			(s) =>
				s === ":root" ||
				s === '[data-theme$="light"]' ||
				s === "[data-theme]" ||
				s === '[data-area="arbosphere"]' ||
				s === '[data-area="arbosphere"] [data-theme]',
		);
	}

	if (mode === "dark") {
		if (isPrefersDark) return false;
		// Selectors like `:root, [data-theme$="light"]` are light-only token blocks;
		// dark mode must define every colour token explicitly under `[data-theme$="dark"]`
		// or in an unconditional `:root` / `[data-area="arbosphere"]` block.
		const isLightSpecificBlock = parts.some((s) => s === '[data-theme$="light"]');
		if (isLightSpecificBlock) return false;
		return parts.some(
			(s) =>
				s === ":root" ||
				s === '[data-theme$="dark"]' ||
				s === "[data-theme]" ||
				s === '[data-area="arbosphere"]' ||
				s === '[data-area="arbosphere"] [data-theme]',
		);
	}

	if (mode === "dark-no-js") {
		if (!isPrefersDark) return false;
		return parts.some((s) => s === ":root:not([data-theme])" || s === ":root");
	}

	return false;
}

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

function extractVarRefs(text) {
	const refs = new Set();
	for (const match of text.matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)) {
		refs.add(match[1]);
	}
	return refs;
}

test("every CSS custom property used by components, layouts and pages is defined in light and dark themes", async () => {
	const stylesheetPaths = [
		path.join(sharedSrcDir, "styles/arbo/tokens.css"),
		path.join(sharedSrcDir, "styles/arbo/site.css"),
		path.join(sharedSrcDir, "styles/theme.css"),
		path.join(sharedSrcDir, "styles/global.css"),
		path.join(srcDir, "styles/chart-colours.css"),
		path.join(srcDir, "styles/global.css"),
	];

	const lightDefs = new Map();
	const darkDefs = new Map();

	for (const sheetPath of stylesheetPaths) {
		const css = await readFile(sheetPath, "utf8");
		const blocks = parseCustomPropertyBlocks(css);
		for (const block of blocks) {
			if (selectorMatchesMode(block.selector, block.media, "light")) {
				for (const [prop, val] of block.declarations) {
					lightDefs.set(prop, val);
				}
			}
			if (selectorMatchesMode(block.selector, block.media, "dark")) {
				for (const [prop, val] of block.declarations) {
					darkDefs.set(prop, val);
				}
			}
		}
	}

	// Recursively verify a property and all var(--...) dependencies resolve in the given map.
	function assertDefinedIn(prop, defs, themeName, origin, seen = new Set()) {
		assert.ok(defs.has(prop), `${origin}: custom property "${prop}" is not defined for ${themeName} theme`);
		if (seen.has(prop)) return;
		seen.add(prop);
		for (const dep of extractVarRefs(defs.get(prop))) {
			assertDefinedIn(dep, defs, themeName, `${origin} -> ${prop}`, seen);
		}
	}

	const files = [...(await collectFiles(sharedSrcDir)), ...(await collectFiles(srcDir))];
	let checkedRefs = 0;

	for (const filePath of files) {
		if (!/\.(css|astro|svelte)$/.test(filePath)) continue;
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(path.resolve(pkgRoot, ".."), filePath);
		for (const prop of extractVarRefs(content)) {
			assertDefinedIn(prop, lightDefs, "light", rel);
			assertDefinedIn(prop, darkDefs, "dark", rel);
			checkedRefs += 1;
		}
	}

	assert.ok(checkedRefs > 0, "Expected to verify at least one CSS custom property reference");
});

test("CSS custom property check catches an undefined var(--...) planted in web/_shared/src", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "haushalt-theme-shared-"));
	try {
		const tmpSharedSrc = path.join(tmpDir, "_shared/src");
		const tmpHaushalt = path.join(tmpDir, "haushalt");
		await cp(sharedSrcDir, tmpSharedSrc, { recursive: true });
		await mkdir(path.join(tmpHaushalt, "tests"), { recursive: true });
		await symlink(srcDir, path.join(tmpHaushalt, "src"));
		await symlink(path.join(pkgRoot, "node_modules"), path.join(tmpHaushalt, "node_modules"));
		await cp(fileURLToPath(import.meta.url), path.join(tmpHaushalt, "tests/theme.test.mjs"));

		const trailPath = path.join(tmpSharedSrc, "components/Trail.astro");
		const trailSrc = await readFile(trailPath, "utf8");
		await writeFile(trailPath, `${trailSrc}\n<style>.probe { color: var(--not-defined-anywhere); }</style>\n`, "utf8");

		const childEnv = { ...process.env };
		delete childEnv.NODE_TEST_CONTEXT;
		delete childEnv.NODE_OPTIONS;
		const run = spawnSync(
			process.execPath,
			["--test", "--test-name-pattern=^every CSS custom property", path.join(tmpHaushalt, "tests/theme.test.mjs")],
			{ cwd: tmpHaushalt, encoding: "utf8", env: childEnv },
		);
		const combined = `${run.stdout ?? ""}\n${run.stderr ?? ""}`;
		assert.notEqual(
			run.status,
			0,
			`Expected theme custom-property check to fail when var(--not-defined-anywhere) is planted in web/_shared/src/components/Trail.astro`,
		);
		assert.match(combined, /--not-defined-anywhere/, `Expected undefined variable name in output:\n${combined}`);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("theme.css does not repeat :root aliases in a dark block and makes no unchecked contrast claim", async () => {
	const css = await readFile(path.join(sharedSrcDir, "styles/theme.css"), "utf8");
	assert.doesNotMatch(css, /\[data-theme[^\]]*dark/, "theme.css must not repeat :root in a dark block");
	assert.doesNotMatch(
		css,
		/verified\s+7:1/i,
		"theme.css must not claim contrast verification the package does not run",
	);
});

test("PictureScript persists picture choice (ring/bars) in localStorage across page loads and tolerates blocked storage", async () => {
	const { PICTURE_SCRIPT: scriptCode } = await import("../src/lib/picture-script.ts");
	assert.ok(scriptCode.length > 0, "picture-script.ts must export PICTURE_SCRIPT");

	function createPictureEnv({ stored = null, storageThrows = false } = {}) {
		const storage = new Map(stored === null ? [] : [["picture", stored]]);
		const docListeners = new Map();
		const winListeners = new Map();
		const root = { dataset: {} };
		const ringRadio = {
			value: "ring",
			checked: true,
			matches(sel) {
				return sel === 'input[type="radio"][data-picture-choice]';
			},
		};
		const barsRadio = {
			value: "bars",
			checked: false,
			matches(sel) {
				return sel === 'input[type="radio"][data-picture-choice]';
			},
		};
		const localStorage = {
			getItem(key) {
				if (storageThrows) throw new Error("storage blocked");
				return storage.has(key) ? storage.get(key) : null;
			},
			setItem(key, value) {
				if (storageThrows) throw new Error("storage blocked");
				storage.set(key, value);
			},
			removeItem(key) {
				if (storageThrows) throw new Error("storage blocked");
				storage.delete(key);
			},
		};
		let bodyParsed = false;
		const document = {
			documentElement: root,
			querySelectorAll(selector) {
				if (bodyParsed && selector === 'input[type="radio"][data-picture-choice]') return [ringRadio, barsRadio];
				return [];
			},
			addEventListener(type, fn) {
				const list = docListeners.get(type) ?? [];
				list.push(fn);
				docListeners.set(type, list);
			},
		};
		const windowObj = {
			document,
			localStorage,
			addEventListener(type, fn) {
				const list = winListeners.get(type) ?? [];
				list.push(fn);
				winListeners.set(type, list);
			},
		};
		// Run in <head> before body/radios exist so we observe the pre-paint dataset state (L2).
		vm.runInNewContext(scriptCode, { window: windowObj, document, localStorage });
		const prePaintPicture = root.dataset.picture;
		bodyParsed = true;
		for (const fn of docListeners.get("DOMContentLoaded") ?? []) fn();
		return {
			root,
			prePaintPicture,
			ringRadio,
			barsRadio,
			storage,
			select(radio) {
				ringRadio.checked = radio === ringRadio;
				barsRadio.checked = radio === barsRadio;
				for (const fn of docListeners.get("change") ?? []) fn({ target: radio });
			},
			pageshow() {
				for (const fn of winListeners.get("pageshow") ?? []) fn();
			},
		};
	}

	// Default is ring with nothing stored (no data-picture attribute on <html>).
	const fresh = createPictureEnv();
	assert.equal(fresh.prePaintPicture, undefined);
	assert.equal(fresh.root.dataset.picture, undefined);
	assert.equal(fresh.ringRadio.checked, true);
	assert.equal(fresh.barsRadio.checked, false);
	assert.equal(fresh.storage.has("picture"), false);

	// Switching to bars stores "bars" and sets html[data-picture="bars"]; switching back clears both.
	fresh.select(fresh.barsRadio);
	assert.equal(fresh.storage.get("picture"), "bars");
	assert.equal(fresh.root.dataset.picture, "bars");
	fresh.select(fresh.ringRadio);
	assert.equal(fresh.storage.has("picture"), false);
	assert.equal(fresh.root.dataset.picture, undefined);

	// Next page with stored "bars" sets html[data-picture="bars"] in <head> BEFORE DOMContentLoaded (L2),
	// and syncs radios on DOMContentLoaded and pageshow.
	const next = createPictureEnv({ stored: "bars" });
	assert.equal(next.prePaintPicture, "bars", "stored bars choice must apply to <html> in <head> before paint");
	assert.equal(next.root.dataset.picture, "bars");
	assert.equal(next.ringRadio.checked, false);
	assert.equal(next.barsRadio.checked, true);
	next.ringRadio.checked = true;
	next.barsRadio.checked = false;
	next.pageshow();
	assert.equal(next.barsRadio.checked, true);
	assert.equal(next.root.dataset.picture, "bars");

	// Blocked storage does not throw.
	const blocked = createPictureEnv({ storageThrows: true });
	assert.equal(blocked.ringRadio.checked, true);
	blocked.select(blocked.barsRadio);
	assert.equal(blocked.barsRadio.checked, true);
});

test("Requirements 9 & 10: print stylesheet hides navigation and preserves wide tables; base font size is relative (no fixed px)", async () => {
	const themeCss = await readFile(path.join(sharedSrcDir, "styles/theme.css"), "utf8");
	const sharedGlobalCss = await readFile(path.join(sharedSrcDir, "styles/global.css"), "utf8");
	const localGlobalCss = await readFile(path.join(srcDir, "styles/global.css"), "utf8");
	const globalCss = `${sharedGlobalCss}\n${localGlobalCss}`;

	// Requirement 10: --text is relative (rem/em/%), never a fixed px value; neither html nor body sets px font-size.
	assert.match(themeCss, /--text\s*:\s*1rem\s*;/, "Req 10: --text must be relative (1rem)");
	assert.doesNotMatch(themeCss, /--text\s*:\s*\d+(?:\.\d+)?px/i, "Req 10: --text must not be fixed px");
	assert.doesNotMatch(
		globalCss,
		/(?:^|\n)\s*(?:html|body)\s*\{[^}]*font-size\s*:\s*\d+(?:\.\d+)?px/is,
		"Req 10: html/body must not set a fixed px font-size",
	);

	// Requirement 9: @media print rule hides nav/tools, sets landscape @page, unclips tables, and shows .print-meta.
	const sharedPrintMatch = sharedGlobalCss.match(/@media\s+print\s*\{([\s\S]*)\}\s*$/);
	const localPrintMatch = localGlobalCss.match(/@media\s+print\s*\{([\s\S]*)\}\s*$/);
	assert.ok(
		sharedPrintMatch && localPrintMatch,
		"Req 9: shared and portal global.css must contain @media print blocks",
	);
	const printCss = `${sharedPrintMatch[1]}\n${localPrintMatch[1]}`;
	assert.match(printCss, /@page\s*\{[^}]*size\s*:\s*landscape/i, "Req 9: print @page must use landscape");
	assert.match(printCss, /\.site-nav[\s\S]*display\s*:\s*none/i, "Req 9: print must hide site navigation");
	assert.match(
		printCss,
		/\[data-control-bar\][\s\S]*display\s*:\s*none/i,
		"F6: print must hide interactive control bar",
	);
	assert.doesNotMatch(
		printCss,
		/\[data-control-bar-wrap\]|\.basis-note|\[data-basis-note\]/i,
		"F6: print must not hide .basis-note or [data-control-bar-wrap] so plan-only and fallback notes print",
	);
	assert.match(printCss, /\.table-wrap[\s\S]*overflow\s*:\s*visible/i, "Req 9: print must unclip wide tables");
	assert.match(printCss, /\.print-meta[\s\S]*display\s*:\s*block/i, "Req 9: print must show .print-meta footer");
});

test("Requirement 11: unused layercake, trailsHeading and dead prefers-color-scheme block are removed", async () => {
	const pkgJson = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	assert.equal(
		"layercake" in (pkgJson.dependencies ?? {}),
		false,
		"Req 11: layercake must be removed from package.json",
	);
	assert.equal(
		"layercake" in (pkgJson.devDependencies ?? {}),
		false,
		"Req 11: layercake must not be in devDependencies",
	);
	const globalCss = `${await readFile(path.join(sharedSrcDir, "styles/global.css"), "utf8")}\n${await readFile(path.join(srcDir, "styles/global.css"), "utf8")}`;
	assert.doesNotMatch(
		globalCss,
		/prefers-color-scheme\s*:\s*dark/i,
		"Req 11: dead prefers-color-scheme: dark block must be removed from global.css",
	);
	const deSrc = await readFile(path.join(srcDir, "copy/de.ts"), "utf8");
	const enSrc = await readFile(path.join(srcDir, "copy/en.ts"), "utf8");
	assert.doesNotMatch(deSrc, /\btrailsHeading\b/, "Req 11: unused trailsHeading must be removed from de.ts");
	assert.doesNotMatch(enSrc, /\btrailsHeading\b/, "Req 11: unused trailsHeading must be removed from en.ts");
	const ideaDoc = await readFile(path.join(pkgRoot, "../../docs/ideas/haushalt-portal.md"), "utf8");
	assert.doesNotMatch(ideaDoc, /Layer Cake/i, "Req 11: docs/ideas/haushalt-portal.md must not claim Layer Cake");
});
