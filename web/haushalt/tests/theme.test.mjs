// Verifies theme token coverage in both light and dark modes, theme.css rules,
// and ThemeScript's runtime behaviour (automatic device tracking, toggling, and
// removing stored choice when returning to the device's theme).

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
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

test("every CSS custom property used by components, layouts and pages is defined in light, dark, and no-JS dark themes", async () => {
	const stylesheetPaths = [
		path.join(srcDir, "styles/arbo/tokens.css"),
		path.join(srcDir, "styles/arbo/site.css"),
		path.join(srcDir, "styles/theme.css"),
		path.join(srcDir, "styles/global.css"),
	];

	const lightDefs = new Map();
	const darkDefs = new Map();
	const noJsDarkOverrides = new Map();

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
			if (selectorMatchesMode(block.selector, block.media, "dark-no-js")) {
				for (const [prop, val] of block.declarations) {
					noJsDarkOverrides.set(prop, val);
				}
			}
		}
	}

	// In dark mode without JS, :root inherits light defaults unless overridden in @media (prefers-color-scheme: dark).
	const noJsDarkDefs = new Map([...lightDefs, ...noJsDarkOverrides]);

	// Recursively verify a property and all var(--...) dependencies resolve in the given map.
	function assertDefinedIn(prop, defs, themeName, origin, seen = new Set()) {
		assert.ok(defs.has(prop), `${origin}: custom property "${prop}" is not defined for ${themeName} theme`);
		if (seen.has(prop)) return;
		seen.add(prop);
		for (const dep of extractVarRefs(defs.get(prop))) {
			assertDefinedIn(dep, defs, themeName, `${origin} -> ${prop}`, seen);
		}
	}

	// Verify that any property whose light and dark values differ is also redeclared for dark-without-script.
	function assertNoJsDarkCovered(prop, origin, seen = new Set()) {
		assert.ok(noJsDarkDefs.has(prop), `${origin}: custom property "${prop}" is not defined for dark without script`);
		if (seen.has(prop)) return;
		seen.add(prop);
		if (lightDefs.get(prop) !== darkDefs.get(prop)) {
			assert.ok(
				noJsDarkOverrides.has(prop),
				`${origin}: custom property "${prop}" differs between light and dark but is not redeclared under @media (prefers-color-scheme: dark) :root:not([data-theme])`,
			);
		}
		for (const dep of extractVarRefs(noJsDarkDefs.get(prop))) {
			assertNoJsDarkCovered(dep, `${origin} -> ${prop}`, seen);
		}
	}

	const arboDir = path.join(srcDir, "styles/arbo");
	const files = await collectFiles(srcDir);
	let checkedRefs = 0;

	for (const filePath of files) {
		if (filePath.startsWith(`${arboDir}${path.sep}`)) continue;
		if (!/\.(css|astro|svelte)$/.test(filePath)) continue;
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		for (const prop of extractVarRefs(content)) {
			assertDefinedIn(prop, lightDefs, "light", rel);
			assertDefinedIn(prop, darkDefs, "dark", rel);
			assertNoJsDarkCovered(prop, rel);
			checkedRefs += 1;
		}
	}

	assert.ok(checkedRefs > 0, "Expected to verify at least one CSS custom property reference");
});

test("theme.css does not repeat :root aliases in a dark block and makes no unchecked contrast claim", async () => {
	const css = await readFile(path.join(srcDir, "styles/theme.css"), "utf8");
	assert.doesNotMatch(css, /\[data-theme[^\]]*dark/, "theme.css must not repeat :root in a dark block");
	assert.doesNotMatch(
		css,
		/verified\s+7:1/i,
		"theme.css must not claim contrast verification the package does not run",
	);
});

test("ThemeScript follows device preference, toggles, and clears storage when returning to device preference", async () => {
	const astroSource = await readFile(path.join(srcDir, "components/ThemeScript.astro"), "utf8");
	const scriptMatch = astroSource.match(/<script\b[^>]*>([\s\S]*?)<\/script>/i);
	assert.ok(scriptMatch, "ThemeScript.astro must contain an inline <script>");
	const scriptCode = scriptMatch[1];

	function createEnv({ systemDark = false, stored = null, storageThrows = false } = {}) {
		const storage = new Map(stored === null ? [] : [["theme", stored]]);
		const docListeners = new Map();
		const mediaListeners = [];
		const root = { dataset: {} };
		const button = {
			dataset: { labelDark: "Switch to dark view", labelLight: "Switch to light view" },
			attributes: { "aria-label": "Switch between light and dark view" },
			setAttribute(name, value) {
				this.attributes[name] = value;
			},
			closest(selector) {
				return selector === ".theme-toggle" ? this : null;
			},
		};
		const media = {
			matches: systemDark,
			addEventListener(type, fn) {
				if (type === "change") mediaListeners.push(fn);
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
		const document = {
			documentElement: root,
			querySelectorAll(selector) {
				return selector === ".theme-toggle" ? [button] : [];
			},
			addEventListener(type, fn) {
				const list = docListeners.get(type) ?? [];
				list.push(fn);
				docListeners.set(type, list);
			},
		};
		const windowObj = {
			matchMedia: () => media,
			localStorage,
			document,
		};
		vm.runInNewContext(scriptCode, { window: windowObj, document, localStorage });
		for (const fn of docListeners.get("DOMContentLoaded") ?? []) fn();
		return {
			root,
			button,
			storage,
			clickToggle() {
				for (const fn of docListeners.get("click") ?? []) fn({ target: button });
			},
			setSystemDark(nextDark) {
				media.matches = nextDark;
				for (const fn of mediaListeners) fn({ matches: nextDark });
			},
		};
	}

	// Automatic on light device: follows device, stores nothing, button advertises switching to dark.
	const lightAuto = createEnv({ systemDark: false });
	assert.equal(lightAuto.root.dataset.theme, "light");
	assert.equal(lightAuto.storage.size, 0);
	assert.equal(lightAuto.button.attributes["aria-label"], "Switch to dark view");

	// Device switches to dark while automatic -> theme follows automatically.
	lightAuto.setSystemDark(true);
	assert.equal(lightAuto.root.dataset.theme, "dark");
	assert.equal(lightAuto.storage.size, 0);
	assert.equal(lightAuto.button.attributes["aria-label"], "Switch to light view");

	// Click toggle while device is dark -> switches to light and stores "light".
	lightAuto.clickToggle();
	assert.equal(lightAuto.root.dataset.theme, "light");
	assert.equal(lightAuto.storage.get("theme"), "light");
	assert.equal(lightAuto.button.attributes["aria-label"], "Switch to dark view");

	// Click toggle again -> returns to dark (= device theme) -> removes stored choice (automatic again!).
	lightAuto.clickToggle();
	assert.equal(lightAuto.root.dataset.theme, "dark");
	assert.equal(lightAuto.storage.has("theme"), false);
	assert.equal(lightAuto.button.attributes["aria-label"], "Switch to light view");

	// Since it is automatic again, device switching to light updates theme automatically.
	lightAuto.setSystemDark(false);
	assert.equal(lightAuto.root.dataset.theme, "light");

	// Explicit stored override on light device stays dark even if OS changes, until toggled back.
	const storedDark = createEnv({ systemDark: false, stored: "dark" });
	assert.equal(storedDark.root.dataset.theme, "dark");
	assert.equal(storedDark.button.attributes["aria-label"], "Switch to light view");
	storedDark.setSystemDark(true);
	assert.equal(storedDark.root.dataset.theme, "dark");

	// Blocked storage (e.g. strict privacy mode) does not throw.
	const blocked = createEnv({ systemDark: true, storageThrows: true });
	assert.equal(blocked.root.dataset.theme, "dark");
	blocked.clickToggle();
	assert.equal(blocked.root.dataset.theme, "light");
});
