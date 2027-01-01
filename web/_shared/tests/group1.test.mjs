// Unit tests for shared Group 1 modules in web/_shared:
// locales, text helpers, SPDX licence resolvers, CSV data-URI helper,
// theme.css invariants, and ThemeScript runtime behaviour.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdtemp, readFile, rm, symlink, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

import { defaultLocale, localeInfo, locales } from "../src/i18n/locales.ts";
import { csvDataHref } from "../src/lib/csv.ts";
import {
	fileNameFromUrl,
	isNoAttributionLicence,
	resolveFlexibleLicence,
	resolveLicence,
} from "../src/lib/licences.ts";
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

test("licences resolve strict SPDX ids, flexible variants, no-attribution flags, and URL filenames", () => {
	assert.equal(resolveLicence("CC-BY-4.0").url, "https://creativecommons.org/licenses/by/4.0/");
	assert.equal(resolveLicence("CC-BY-SA-4.0").url, "https://creativecommons.org/licenses/by-sa/4.0/");
	assert.equal(resolveLicence("DL-DE-BY-2.0").host, "www.govdata.de");
	assert.equal(resolveLicence("MIT").url, "https://opensource.org/license/mit");
	assert.throws(() => resolveLicence("UNKNOWN-9.9"), /UNKNOWN-9\.9/);

	assert.equal(isNoAttributionLicence("CC0-1.0"), true);
	assert.equal(isNoAttributionLicence("CC-PDM-1.0"), true);
	assert.equal(isNoAttributionLicence("DL-DE-ZERO-2.0"), true);
	assert.equal(isNoAttributionLicence("CC-BY-4.0"), false);

	assert.equal(resolveFlexibleLicence("CC 0").id, "CC0-1.0");
	assert.equal(resolveFlexibleLicence("DL DE BY 2.0").id, "DL-DE-BY-2.0");
	assert.equal(resolveFlexibleLicence("CC BY-SA 3.0 DE").url, "https://creativecommons.org/licenses/by-sa/3.0/de/");
	assert.equal(resolveFlexibleLicence("CC BY 4.0 ND").url, null);
	assert.equal(resolveFlexibleLicence("Custom Notice").url, null);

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
