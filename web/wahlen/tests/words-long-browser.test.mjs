// Browser verification for long instance words ("Stadtverordnetenversammlung"):
// - Zero horizontal overflow at 320 px width (100% text)
// - Zero horizontal overflow at 200% text (at 320 px and 1280 px)
// - Verified with browser hyphenation disabled (hyphens: none !important),
//   confirming overflow-wrap: anywhere keeps long words and tables on the page.

import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const LONG_WORDS_TOML = `
[words.municipality.de]
article = "die"
singular = "Kreisstadt"
genitive = "Kreisstadt"
dative = "Kreisstadt"
plural = "Kreisstädte"
slug = "kreisstadt"

[words.municipality.en]
singular = "district town"
plural = "district towns"
adjective = "district-town"

[words.council.de]
article = "die"
singular = "Stadtverordnetenversammlung"
genitive = "Stadtverordnetenversammlung"
dative = "Stadtverordnetenversammlung"
plural = "Stadtverordnetenversammlungen"
slug = "stadtverordnetenversammlung"
short = "Stadtverordnetenversammlung"

[words.council.en]
singular = "city assembly"
plural = "city assemblies"
short = "city assembly"
slug = "city-assembly"
brief_slug = "city-assembly-seats"

[words.member.de]
article = "das"
singular = "Stadtverordnetenmitglied"
genitive = "Stadtverordnetenmitglieds"
dative = "Stadtverordnetenmitglied"
plural = "Stadtverordnetenmitglieder"

[words.member.en]
singular = "assembly member"
plural = "assembly members"

[words.part.de]
article = "der"
singular = "Stadtbezirk"
genitive = "Stadtbezirks"
dative = "Stadtbezirk"
accusative = "Stadtbezirk"
plural = "Stadtbezirke"
dative_plural = "Stadtbezirken"

[words.part.en]
singular = "borough"
plural = "boroughs"
`;

const ROUTES = [
	"/",
	"/en/",
	"/stadtverordnetenversammlung/",
	"/en/city-assembly/",
	"/wahlen/",
	"/verlauf/kreisstadt/",
	"/orte/",
	"/ort/oberdorf/kreisstadt/",
	"/wahl/gemeindewahl-2023/",
	"/wahl/bundestagswahl-2025/",
	"/daten/",
	"/ki-fragen/",
	"/methode/",
	"/glossar/",
	"/en/glossary/",
	"/termine/",
	"/abstimmungen/",
];

const chromeBin = findHeadlessChrome();
let tmpRoot = null;
let server = null;
let browser = null;

before(async () => {
	if (!chromeBin) return;
	tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-long-words-"));
	const baseToml = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
	const tomlPath = path.join(tmpRoot, "instance.toml");
	await writeFile(tomlPath, `${baseToml}\n${LONG_WORDS_TOML}`, "utf8");
	const outDir = path.join(tmpRoot, "dist");
	const res = runWahlenBuild(fixtureApiDir, outDir, { WAHLEN_INSTANCE_FILE: tomlPath });
	assert.equal(res.status, 0, `Long-word astro build failed:\n${res.stdout}\n${res.stderr}`);
	server = await startStaticServer(outDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpRoot) await rm(tmpRoot, { recursive: true, force: true });
});

async function injectNoHyphensAndScale(fontSizePercent) {
	await browser.eval(`(() => {
		let style = document.getElementById("test-no-hyphens");
		if (!style) {
			style = document.createElement("style");
			style.id = "test-no-hyphens";
			style.textContent = "*, *::before, *::after { hyphens: none !important; -webkit-hyphens: none !important; }";
			document.head.appendChild(style);
		}
		document.documentElement.style.fontSize = ${JSON.stringify(`${fontSizePercent}%`)};
		return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
	})()`);
}

async function checkOverflow(label) {
	const info = await browser.eval(`(() => {
		const cw = document.documentElement.clientWidth;
		const sw = document.documentElement.scrollWidth;
		const offenders = [];
		if (sw > cw) {
			for (const el of document.querySelectorAll("*")) {
				const rect = el.getBoundingClientRect();
				if (rect.right > cw + 1) {
					offenders.push({
						tag: el.tagName.toLowerCase(),
						cls: typeof el.className === "string" ? el.className : "",
						right: Math.round(rect.right),
						text: (el.textContent || "").trim().slice(0, 60),
					});
					if (offenders.length >= 6) break;
				}
			}
		}
		return { cw, sw, offenders };
	})()`);
	assert.ok(
		info.sw <= info.cw,
		`${label}: horizontal overflow (${info.sw} > ${info.cw}); offenders:\n${JSON.stringify(info.offenders, null, 2)}`,
	);
}

test("long word Stadtverordnetenversammlung stays on the page at 320 px and at 200% text without hyphenation", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const cases = [
		{ width: 320, fontPct: 100, label: "320px @ 100%" },
		{ width: 320, fontPct: 200, label: "320px @ 200%" },
		{ width: 768, fontPct: 200, label: "768px @ 200%" },
		{ width: 1024, fontPct: 100, label: "1024px @ 100%" },
		{ width: 1024, fontPct: 200, label: "1024px @ 200%" },
		{ width: 1280, fontPct: 200, label: "1280px @ 200%" },
	];

	for (const { width, fontPct, label } of cases) {
		await browser.setViewport(width, 900);
		for (const route of ROUTES) {
			await browser.goto(`${server.origin}${route}`);
			await injectNoHyphensAndScale(fontPct);
			await checkOverflow(`${route} (${label})`);
		}
	}

	// Open the mobile nav drawer and <details> folds at 320 px @ 200% text without hyphenation.
	await browser.setViewport(320, 900);
	for (const route of ["/stadtverordnetenversammlung/", "/daten/", "/wahl/bundestagswahl-2025/"]) {
		await browser.goto(`${server.origin}${route}`);
		await injectNoHyphensAndScale(200);
		if (route === "/stadtverordnetenversammlung/") {
			const bodyText = await browser.eval("document.body.innerText");
			assert.ok(
				bodyText.includes("Stadtverordnetenversammlung"),
				"Council page must actually display Stadtverordnetenversammlung",
			);
		}
		await browser.eval(`(() => {
			const menu = document.querySelector("details[data-phone-menu]");
			if (menu) menu.open = true;
			for (const d of document.querySelectorAll("main details")) d.open = true;
			return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
		})()`);
		await checkOverflow(`${route} open drawer & details (320px @ 200%)`);
	}
});

test("L2: party rows stay stacked at 700 px and switch to 4-column grid at 704 px (100% text)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const route of ["/", "/wahl/bundestagswahl-2025/", "/en/election/bundestagswahl-2025/"]) {
		await browser.setViewport(700, 900);
		await browser.goto(`${server.origin}${route}`);
		await injectNoHyphensAndScale(100);
		const at700 = await browser.eval(`(() => {
			const head = document.querySelector(".pr-has-cmp .pr-head");
			const res = document.querySelector(".pr-res");
			return {
				display: head ? getComputedStyle(head).display : null,
				resWidth: res ? res.getBoundingClientRect().width : null,
			};
		})()`);
		assert.equal(
			at700.display,
			"flex",
			`${route} @ 700px (pr-res width ${at700.resWidth}px): expected stacked rows (pr-head display: flex), got "${at700.display}"`,
		);

		await browser.setViewport(704, 900);
		await injectNoHyphensAndScale(100);
		const at704 = await browser.eval(`(() => {
			const head = document.querySelector(".pr-has-cmp .pr-head");
			const res = document.querySelector(".pr-res");
			return {
				display: head ? getComputedStyle(head).display : null,
				resWidth: res ? res.getBoundingClientRect().width : null,
			};
		})()`);
		assert.equal(
			at704.display,
			"grid",
			`${route} @ 704px (pr-res width ${at704.resWidth}px): expected 4-column grid (pr-head display: grid), got "${at704.display}"`,
		);
	}
});
