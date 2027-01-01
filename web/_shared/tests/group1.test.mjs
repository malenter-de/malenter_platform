// Unit tests for shared Group 1 modules in web/_shared:
// locales, text helpers, SPDX licence resolvers, CSV data-URI helper,
// theme.css invariants, and ThemeScript runtime behaviour.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdtemp, readdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

import { defaultLocale, localeInfo, locales } from "../src/i18n/locales.ts";
import { csvDataHref } from "../src/lib/csv.ts";
import { fileNameFromUrl, resolveLicence } from "../src/lib/licences.ts";
import { fill, tokenize, urlHost } from "../src/lib/text.ts";
import { buildThemeScript } from "../src/lib/theme-script.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("locales exports de and en with de as default", () => {
	assert.deepEqual(locales, ["de", "en"]);
	assert.equal(defaultLocale, "de");
	assert.equal(localeInfo.de.htmlLang, "de");
	assert.equal(localeInfo.en.htmlLang, "en-GB");
});

test("text helpers fill placeholders, tokenize spans, and extract URL hosts", () => {
	assert.equal(fill("Hello {name} ({count})", { name: "Test", count: 3 }), "Hello Test (3)");
	assert.equal(fill("Keep {unknown}", {}), "Keep {unknown}");
	assert.deepEqual(tokenize("A {x} B {y}"), [
		{ kind: "text", value: "A " },
		{ kind: "slot", key: "x" },
		{ kind: "text", value: " B " },
		{ kind: "slot", key: "y" },
	]);
	assert.equal(urlHost("https://example.invalid/path/file.pdf"), "example.invalid");
	assert.equal(urlHost("not-a-url"), "not-a-url");
});

test("licences resolve strict SPDX ids, refuse non-strict ids, and extract URL filenames", () => {
	assert.equal(resolveLicence("CC-BY-4.0").url, "https://creativecommons.org/licenses/by/4.0/");
	assert.equal(resolveLicence("DL-DE-BY-2.0").host, "www.govdata.de");
	assert.equal(resolveLicence("CC0-1.0").url, "https://creativecommons.org/publicdomain/zero/1.0/");
	assert.equal(resolveLicence("CC-PDM-1.0").url, "https://creativecommons.org/publicdomain/mark/1.0/");
	assert.equal(resolveLicence("MIT").url, "https://opensource.org/license/mit");
	assert.throws(() => resolveLicence("UNKNOWN-9.9"), /UNKNOWN-9\.9/);

	for (const refused of [
		"CC-BY-NC-4.0",
		"CC-BY-ND-4.0",
		"CC-BY-NC-ND-4.0",
		"CC-BY-NC-SA-4.0",
		"CC-BY-SA-4.0",
		"ODbL-1.0",
		"DL-DE-ZERO-2.0",
	]) {
		assert.throws(() => resolveLicence(refused), new RegExp(refused.replace(/\./g, "\\.")));
	}

	assert.equal(fileNameFromUrl("https://example.invalid/files/report%202026.pdf"), "report 2026.pdf");
	assert.equal(fileNameFromUrl("https://example.invalid/"), "example.invalid");
	assert.equal(fileNameFromUrl("plain-name"), "plain-name");
});

test("csvDataHref produces a decodeURIComponent-compatible data URI keeping safe delimiters unencoded", () => {
	const csv = "a,b\r\n1,2\r\n";
	const href = csvDataHref(csv);
	assert.ok(href.startsWith("data:text/csv;charset=utf-8,"));
	assert.ok(href.includes("a,b"), "comma delimiter stays unencoded");
	assert.equal(decodeURIComponent(href.slice("data:text/csv;charset=utf-8,".length)), csv);
});

test("theme.css keeps relative base font size, no dark-block alias repeat, and neutral sticky token", async () => {
	const css = await readFile(path.join(pkgRoot, "src/styles/theme.css"), "utf8");
	assert.match(css, /--text\s*:\s*1rem\s*;/);
	assert.match(css, /--sticky-bg\s*:/);
	assert.doesNotMatch(css, /\[data-theme[^\]]*dark/);
});

test("every CSS custom property referenced in web/_shared/src resolves in light and dark themes", async () => {
	function parseBlocks(css, media = null) {
		const clean = css.replace(/\/\*[\s\S]*?\*\//g, "");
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
				blocks.push(...parseBlocks(body, header));
				continue;
			}
			if (header.startsWith("@")) continue;
			const declarations = new Map();
			for (const match of body.matchAll(/(--[a-zA-Z0-9-]+)\s*:\s*([^;]+);/g)) {
				declarations.set(match[1], match[2].trim());
			}
			if (declarations.size > 0) blocks.push({ media, selector: header, declarations });
		}
		return blocks;
	}
	function matchesMode(selector, media, mode) {
		if (media !== null && /prefers-color-scheme\s*:\s*dark/.test(media)) return false;
		const parts = selector.split(",").map((s) => s.trim());
		if (mode === "dark" && parts.some((s) => s === '[data-theme$="light"]')) return false;
		const wanted = mode === "light" ? '[data-theme$="light"]' : '[data-theme$="dark"]';
		return parts.some(
			(s) =>
				s === ":root" ||
				s === wanted ||
				s === "[data-theme]" ||
				s === '[data-area="arbosphere"]' ||
				s === '[data-area="arbosphere"] [data-theme]',
		);
	}
	async function walk(dir) {
		const out = [];
		for (const ent of await readdir(dir, { withFileTypes: true })) {
			const full = path.join(dir, ent.name);
			if (ent.isDirectory()) out.push(...(await walk(full)));
			else if (ent.isFile()) out.push(full);
		}
		return out;
	}

	const lightDefs = new Map();
	const darkDefs = new Map();
	for (const rel of [
		"src/styles/arbo/tokens.css",
		"src/styles/arbo/site.css",
		"src/styles/theme.css",
		"src/styles/global.css",
	]) {
		for (const block of parseBlocks(await readFile(path.join(pkgRoot, rel), "utf8"))) {
			if (matchesMode(block.selector, block.media, "light")) {
				for (const [k, v] of block.declarations) lightDefs.set(k, v);
			}
			if (matchesMode(block.selector, block.media, "dark")) {
				for (const [k, v] of block.declarations) darkDefs.set(k, v);
			}
		}
	}

	function assertDefined(prop, defs, mode, origin, seen = new Set()) {
		assert.ok(defs.has(prop), `${origin}: custom property "${prop}" is not defined for ${mode} theme`);
		if (seen.has(prop)) return;
		seen.add(prop);
		for (const m of defs.get(prop).matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)) {
			assertDefined(m[1], defs, mode, `${origin} -> ${prop}`, seen);
		}
	}

	let checked = 0;
	for (const filePath of await walk(path.join(pkgRoot, "src"))) {
		if (!/\.(css|astro)$/.test(filePath)) continue;
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		for (const m of content.matchAll(/var\(\s*(--[a-zA-Z0-9-]+)/g)) {
			assertDefined(m[1], lightDefs, "light", rel);
			assertDefined(m[1], darkDefs, "dark", rel);
			checked += 1;
		}
	}
	assert.ok(checked > 0, "Expected to verify CSS custom property references in web/_shared/src");
});

test("buildThemeScript defaults to light, toggles and stores dark, and closes open header menus on Escape/outside click", () => {
	const code = buildThemeScript();
	const storage = new Map();
	const docListeners = new Map();
	const root = { dataset: {} };
	const button = {
		dataset: { labelDark: "Dark", labelLight: "Light" },
		attributes: {},
		setAttribute(name, value) {
			this.attributes[name] = value;
		},
		closest(selector) {
			return selector === ".theme-toggle" ? this : null;
		},
	};
	let summaryFocus = 0;
	const phoneSummary = {
		focus() {
			summaryFocus += 1;
		},
		closest(sel) {
			return sel === "details" ? phoneMenu : null;
		},
	};
	const phoneMenu = {
		open: true,
		querySelector(sel) {
			return sel === "summary" ? phoneSummary : null;
		},
		contains(el) {
			return el === phoneMenu || el === phoneSummary;
		},
	};
	const document = {
		documentElement: root,
		activeElement: phoneSummary,
		querySelectorAll(selector) {
			if (selector === ".theme-toggle") return [button];
			if (selector.includes("details.phone-menu[open]") && phoneMenu.open) return [phoneMenu];
			return [];
		},
		addEventListener(type, fn) {
			const list = docListeners.get(type) ?? [];
			list.push(fn);
			docListeners.set(type, list);
		},
	};
	const localStorage = {
		getItem: (k) => (storage.has(k) ? storage.get(k) : null),
		setItem: (k, v) => storage.set(k, v),
		removeItem: (k) => storage.delete(k),
	};

	vm.runInNewContext(code, { window: { document, localStorage }, document, localStorage });
	assert.equal(root.dataset.theme, "light");
	assert.equal(button.attributes["aria-label"], "Dark");

	for (const fn of docListeners.get("keydown") ?? []) fn({ key: "Escape" });
	assert.equal(phoneMenu.open, false);
	assert.equal(summaryFocus, 1);

	for (const fn of docListeners.get("click") ?? []) fn({ target: button });
	assert.equal(root.dataset.theme, "dark");
	assert.equal(storage.get("theme"), "dark");
	assert.equal(button.attributes["aria-label"], "Light");

	for (const fn of docListeners.get("click") ?? []) fn({ target: button });
	assert.equal(root.dataset.theme, "light");
	assert.equal(storage.has("theme"), false);
});

test("buildThemeScript tolerates blocked storage, ignores device scheme changes, and closes custom menus with focus restore", () => {
	const scriptCode = buildThemeScript("details.custom-picker[open], details.phone-menu[open]");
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
		vm.runInNewContext(scriptCode, {
			window: { matchMedia: () => media, localStorage, document },
			document,
			localStorage,
		});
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

	for (const systemDark of [false, true]) {
		const fresh = createEnv({ systemDark });
		assert.equal(fresh.root.dataset.theme, "light");
		assert.equal(fresh.storage.size, 0);
		assert.equal(fresh.button.attributes["aria-label"], "Switch to dark view");
	}
	const steady = createEnv({ systemDark: false });
	steady.setSystemDark(true);
	assert.equal(steady.root.dataset.theme, "light");
	steady.clickToggle();
	assert.equal(steady.root.dataset.theme, "dark");
	assert.equal(steady.storage.get("theme"), "dark");
	assert.equal(steady.button.attributes["aria-label"], "Switch to light view");
	steady.clickToggle();
	assert.equal(steady.root.dataset.theme, "light");
	assert.equal(steady.storage.has("theme"), false);
	assert.equal(createEnv({ stored: "dark" }).root.dataset.theme, "dark");
	assert.equal(createEnv({ systemDark: true, stored: "light" }).root.dataset.theme, "light");
	const blocked = createEnv({ systemDark: true, storageThrows: true });
	assert.equal(blocked.root.dataset.theme, "light");
	blocked.clickToggle();
	assert.equal(blocked.root.dataset.theme, "dark");

	const docListeners = new Map();
	const root = { dataset: {} };
	let summaryFocusCount = 0;
	const summary = {
		focus() {
			summaryFocusCount += 1;
		},
		closest(selector) {
			return selector === "details.custom-picker" || selector === "details" ? picker : null;
		},
	};
	const menuLink = {
		closest(selector) {
			return selector === "details.custom-picker" || selector === "details" ? picker : null;
		},
	};
	const menuTextNode = { nodeType: 3, parentElement: menuLink };
	let phoneSummaryFocusCount = 0;
	const phoneSummary = {
		focus() {
			phoneSummaryFocusCount += 1;
		},
		closest(selector) {
			return selector === "details.phone-menu" || selector === "details" ? phoneMenu : null;
		},
	};
	const phoneLink = {
		closest(selector) {
			return selector === "details.phone-menu" || selector === "details" ? phoneMenu : null;
		},
	};
	const phoneMenu = {
		open: false,
		querySelector(selector) {
			return selector === "summary" ? phoneSummary : null;
		},
		contains(el) {
			return el === phoneMenu || el === phoneSummary || el === phoneLink;
		},
	};
	const outsideEl = { closest: () => null };
	const themeButton = {
		dataset: { labelDark: "Switch to dark view", labelLight: "Switch to light view" },
		attributes: {},
		setAttribute(name, value) {
			this.attributes[name] = value;
		},
		closest(selector) {
			return selector === ".theme-toggle" ? this : null;
		},
	};
	const picker = {
		open: true,
		querySelector(selector) {
			return selector === "summary" ? summary : null;
		},
		contains(el) {
			return el === picker || el === summary || el === menuLink;
		},
	};
	const document = {
		documentElement: root,
		activeElement: menuLink,
		querySelectorAll(selector) {
			if (selector === ".theme-toggle") return [themeButton];
			if (selector.includes("details.custom-picker[open]") || selector.includes("details.phone-menu[open]")) {
				const openMenus = [];
				if (selector.includes("details.custom-picker[open]") && picker.open) openMenus.push(picker);
				if (selector.includes("details.phone-menu[open]") && phoneMenu.open) openMenus.push(phoneMenu);
				return openMenus;
			}
			return [];
		},
		addEventListener(type, fn) {
			const list = docListeners.get(type) ?? [];
			list.push(fn);
			docListeners.set(type, list);
		},
	};
	const localStorage = { getItem: () => null, setItem() {}, removeItem() {} };
	vm.runInNewContext(scriptCode, { window: { document, localStorage }, document, localStorage });
	const click = (target) => {
		for (const fn of docListeners.get("click") ?? []) fn({ target });
	};
	const keydown = (key) => {
		for (const fn of docListeners.get("keydown") ?? []) fn({ key });
	};
	click(summary);
	assert.equal(picker.open, true, "click on summary must not be intercepted");
	click(menuLink);
	assert.equal(picker.open, true, "click on menu link must not prematurely close picker");
	click(menuTextNode);
	assert.equal(picker.open, true, "click on text node inside menu must not close picker");
	click(outsideEl);
	assert.equal(picker.open, false, "click outside must close open custom-picker");

	// Click on .theme-toggle closes an open picker AND still toggles the theme.
	picker.open = true;
	click(themeButton);
	assert.equal(picker.open, false, "click on theme toggle must close open custom-picker");
	assert.equal(root.dataset.theme, "dark", "click on theme toggle must still toggle theme");

	picker.open = true;
	keydown("ArrowDown");
	assert.equal(picker.open, true, "non-Escape key must not close custom-picker");
	document.activeElement = menuLink;
	summaryFocusCount = 0;
	keydown("Escape");
	assert.equal(picker.open, false, "Escape must close open custom-picker");
	assert.equal(summaryFocusCount, 1, "Escape must return focus to <summary> when focus was inside");
	picker.open = true;
	document.activeElement = outsideEl;
	summaryFocusCount = 0;
	keydown("Escape");
	assert.equal(picker.open, false, "Escape must close open custom-picker even when focus is outside");
	assert.equal(summaryFocusCount, 0, "Escape must not steal focus when focus was outside the picker");

	// Phone menu (.phone-menu) shares the same Escape and click-outside dismissal.
	phoneMenu.open = true;
	click(phoneSummary);
	assert.equal(phoneMenu.open, true, "click on phone-menu summary must not be intercepted");
	click(phoneLink);
	assert.equal(phoneMenu.open, true, "click on phone-menu link must not prematurely close menu");
	click(outsideEl);
	assert.equal(phoneMenu.open, false, "click outside must close open .phone-menu");

	phoneMenu.open = true;
	document.activeElement = phoneLink;
	phoneSummaryFocusCount = 0;
	keydown("Escape");
	assert.equal(phoneMenu.open, false, "Escape must close open .phone-menu");
	assert.equal(phoneSummaryFocusCount, 1, "Escape must return focus to phone-menu <summary> when focus was inside");

	phoneMenu.open = true;
	document.activeElement = outsideEl;
	phoneSummaryFocusCount = 0;
	keydown("Escape");
	assert.equal(phoneMenu.open, false, "Escape must close open .phone-menu even when focus is outside");
	assert.equal(phoneSummaryFocusCount, 0, "Escape must not steal focus when focus was outside .phone-menu");
});

test("web/_shared check script runs astro check and catches type errors in shared .astro components", async () => {
	const pkg = JSON.parse(await readFile(path.join(pkgRoot, "package.json"), "utf8"));
	assert.match(pkg.scripts?.check ?? "", /\bastro check\b/, "web/_shared check must run astro check");
	assert.ok(pkg.devDependencies?.["@astrojs/check"], "web/_shared devDependencies must declare @astrojs/check");

	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "web-shared-astro-check-"));
	try {
		await cp(path.join(pkgRoot, "src"), path.join(tmpDir, "src"), { recursive: true });
		await cp(path.join(pkgRoot, "tsconfig.json"), path.join(tmpDir, "tsconfig.json"));
		await cp(path.join(pkgRoot, "package.json"), path.join(tmpDir, "package.json"));
		await symlink(path.join(pkgRoot, "node_modules"), path.join(tmpDir, "node_modules"));

		const trailPath = path.join(tmpDir, "src/components/Trail.astro");
		const trailSrc = await readFile(trailPath, "utf8");
		const injected = trailSrc.replace(
			"---\n",
			'---\nconst plantedTypeError: number = "not a number";\nvoid plantedTypeError;\n',
		);
		assert.notEqual(injected, trailSrc, "Trail.astro must have frontmatter fence");
		await writeFile(trailPath, injected, "utf8");

		const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");
		const run = spawnSync(astroBin, ["check", "--root", tmpDir], {
			cwd: tmpDir,
			encoding: "utf8",
			env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1" },
		});
		const combined = `${run.stdout ?? ""}\n${run.stderr ?? ""}`;
		assert.notEqual(run.status, 0, "astro check must fail on a planted type error in Trail.astro");
		assert.match(combined, /Trail\.astro/, `expected Trail.astro diagnostic, got:\n${combined}`);
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
