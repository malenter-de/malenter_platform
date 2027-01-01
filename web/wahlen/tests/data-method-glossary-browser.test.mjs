// Headless Chromium verification for /daten/, /methode/, /glossar/ (DE & EN),
// election notes & summed valid votes:
// - Zero axe-core violations in light & dark themes
// - Zero horizontal overflow at 320 px, 390 px, and 1280 px
// - Works without JavaScript (folded files <details>, native popover terms, footer links)
// - Print media and forced-colors emulation.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const NEW_PAGES = ["/daten/", "/en/data/", "/methode/", "/en/method/", "/glossar/", "/en/glossary/"];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const violations = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
		});
		return r.violations.map((v) => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map((n) => n.html),
		}));
	})()`);
	assert.deepEqual(violations, [], `${label}: axe-core violations:\n${JSON.stringify(violations, null, 2)}`);
}

test("data, method, and glossary pages pass axe-core (light & dark) with zero overflow at 320, 390, and 1280 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 390, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of NEW_PAGES) {
				await browser.goto(`${server.origin}${route}`);
				if (theme === "dark") {
					await browser.eval(`document.documentElement.dataset.theme = "dark"`);
				}
				const metrics = await browser.eval(`(() => ({
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					scrollWidth: document.documentElement.scrollWidth,
					clientWidth: document.documentElement.clientWidth,
					headerHeight: Math.round(document.querySelector(".wa-header")?.getBoundingClientRect().height ?? 0),
				}))()`);
				assert.equal(
					metrics.overflow,
					false,
					`${route} (${theme} @${width}px): horizontal overflow (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);
				assert.ok(
					metrics.headerHeight <= 88,
					`${route} (${theme} @${width}px): header grew unexpectedly tall (${metrics.headerHeight}px)`,
				);
				if (width === 320 || width === 1280) {
					await runAxe(`${route} (${theme} @${width}px)`);
				}
			}
		}
	}
});

test("footer links stay reachable with >= 44 px tap targets and inline term popovers work without JavaScript", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(390, 844);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const initial = await page.eval(`(() => {
			const toggleHidden = getComputedStyle(document.querySelector(".wa-drawer-tools .theme-toggle")).display === "none";
			const footerLinks = [...document.querySelectorAll("footer .foot-nav a")];
			const hrefs = footerLinks.map((a) => a.getAttribute("href"));
			const minHeight = Math.min(...footerLinks.map((a) => Math.round(a.getBoundingClientRect().height)));
			const btn = document.querySelector(".wa-term-btn");
			const targetId = btn?.getAttribute("popovertarget") ?? null;
			const pop = targetId ? document.getElementById(targetId) : null;
			return {
				toggleHidden,
				hasData: hrefs.includes("/daten/"),
				hasMethod: hrefs.includes("/methode/"),
				hasGlossary: hrefs.includes("/glossar/"),
				minHeight,
				hasTermBtn: Boolean(btn && pop),
				targetId,
			};
		})()`);
		assert.equal(initial.toggleHidden, true, "Theme toggle must stay hidden without JS");
		assert.equal(
			initial.hasData && initial.hasMethod && initial.hasGlossary,
			true,
			"Footer missing data/method/glossary links",
		);
		assert.ok(initial.minHeight >= 44, `Footer touch target height must be >= 44 px, got ${initial.minHeight} px`);
		assert.equal(initial.hasTermBtn, true, "Expected at least one inline Term popover button on election page");

		// Click the native popover button with JS disabled -> browser opens popover without script.
		const opened = await page.eval(`(() => {
			const btn = document.querySelector(".wa-term-btn");
			const pop = document.getElementById(btn.getAttribute("popovertarget"));
			btn.click();
			const isOpen = pop.matches(":popover-open");
			const link = pop.querySelector("a");
			return {
				isOpen,
				href: link?.getAttribute("href") ?? null,
				textLen: (pop.textContent ?? "").trim().length,
			};
		})()`);
		assert.equal(opened.isOpen, true, "Native HTML term popover must open without JavaScript");
		assert.match(opened.href ?? "", /^\/glossar\/#[a-z0-9-]+$/);
		assert.ok(opened.textLen > 20, "Term popover must display definition text");

		// Follow the glossary anchor link and verify target element exists on /glossar/.
		await page.goto(`${server.origin}${opened.href}`);
		const anchorId = opened.href.split("#")[1];
		const targetFound = await page.eval(`Boolean(document.getElementById(${JSON.stringify(anchorId)}))`);
		assert.equal(targetFound, true, `Glossary anchor #${anchorId} missing on /glossar/`);
	});
});

test("print media and forced-colors emulation work cleanly on data, method, and glossary pages", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	for (const route of ["/daten/", "/methode/", "/glossar/"]) {
		await browser.goto(`${server.origin}${route}`);
		await browser.send("Emulation.setEmulatedMedia", { media: "print" });
		const printState = await browser.eval(`(() => ({
			headerHidden: getComputedStyle(document.querySelector(".wa-header")).display === "none",
			mainVisible: getComputedStyle(document.querySelector("main")).display !== "none",
		}))()`);
		assert.equal(printState.headerHidden, true, `${route}: print media must hide header`);
		assert.equal(printState.mainVisible, true, `${route}: print media must keep main visible`);

		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [{ name: "forced-colors", value: "active" }],
		});
		const overflow = await browser.eval("document.documentElement.scrollWidth > document.documentElement.clientWidth");
		assert.equal(overflow, false, `${route}: forced-colors must not overflow`);
	}
	await browser.send("Emulation.setEmulatedMedia", { media: "screen", features: [] });
});

test("populated release build: folded <details data-more-files> opens without script and election notes pass axe at 320 & 1280 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-wa-data-browser-"));
	const releaseDir = path.join(tmpBase, "release");
	const apiDir = path.join(releaseDir, "api");
	const datenDir = path.join(releaseDir, "daten");
	const outDir = path.join(tmpBase, "dist");
	let tmpServer;

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await mkdir(datenDir, { recursive: true });
		const files = [
			["votes.csv", "a,b\n1,2\n"],
			["turnout.csv", "a,b\n1,2\n"],
			["elections.csv", "a,b\n1,2\n"],
			["votes.parquet", "PAR1"],
			["LICENSE.txt", "CC BY 4.0\n"],
		];
		const manifestFiles = [];
		for (const [name, content] of files) {
			await writeFile(path.join(datenDir, name), content, "utf8");
			manifestFiles.push({ path: name, bytes: Buffer.byteLength(content, "utf8"), sha256: "0".repeat(64) });
		}
		await writeFile(path.join(datenDir, "manifest.json"), JSON.stringify({ files: manifestFiles }), "utf8");

		const electionPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const detail = JSON.parse(await readFile(electionPath, "utf8"));
		detail.notes = [
			{
				kind: "valid_votes_summed",
				de: "Die amtliche Datei nennt keine eigene Zahl der gültigen Stimmen; die gültigen Stimmen sind die Summe der ausgezählten Wahlvorschläge.",
				en: "The official file states no separate count of valid votes; the valid-vote figure is the sum of the reported options.",
			},
		];
		await writeFile(electionPath, JSON.stringify(detail, null, 2), "utf8");

		const build = runWahlenBuild(apiDir, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(build.status, 0, `Populated build failed:\n${build.stdout}\n${build.stderr}`);
		tmpServer = await startStaticServer(outDir);

		// Open <details data-more-files> without JavaScript at 320 px.
		await withoutScript(browser, async (page) => {
			await page.setViewport(320, 800);
			await page.goto(`${tmpServer.origin}/daten/`);
			const foldedCheck = await page.eval(`(() => {
				const details = document.querySelector("[data-more-files]");
				const initiallyOpen = details?.open ?? false;
				details?.querySelector("summary")?.click();
				const openedNow = details?.open ?? false;
				const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
				return { initiallyOpen, openedNow, overflow };
			})()`);
			assert.equal(foldedCheck.initiallyOpen, false, "More-files fold must start closed");
			assert.equal(foldedCheck.openedNow, true, "More-files fold must open without script");
			assert.equal(foldedCheck.overflow, false, "Opened /daten/ must not overflow at 320 px");
		});

		// Audit populated /daten/ and election with notes + summed valid votes at 320 & 1280 px in light & dark.
		for (const theme of ["light", "dark"]) {
			for (const width of [320, 1280]) {
				await browser.setViewport(width, 900);
				for (const route of [
					"/daten/",
					"/wahl/gemeindewahl-2023/",
					"/en/election/gemeindewahl-2023/",
					"/verlauf/wahlbeteiligung/",
				]) {
					await browser.goto(`${tmpServer.origin}${route}`);
					if (theme === "dark") {
						await browser.eval(`document.documentElement.dataset.theme = "dark"`);
					}
					const overflow = await browser.eval(
						"document.documentElement.scrollWidth > document.documentElement.clientWidth",
					);
					assert.equal(overflow, false, `${route} (${theme} @${width}px): horizontal overflow`);
					await runAxe(`populated ${route} (${theme} @${width}px)`);
				}
			}
		}

		// L4 (Review 1): Under print media, folded files inside closed <details data-more-files> must print visibly.
		await browser.setViewport(1280, 900);
		await browser.send("Emulation.setEmulatedMedia", { media: "print" });
		try {
			for (const route of ["/daten/", "/en/data/"]) {
				await browser.goto(`${tmpServer.origin}${route}`);
				const printFiles = await browser.eval(`(() => {
					const details = document.querySelector("[data-more-files]");
					const allCards = [...document.querySelectorAll("[data-dataset-file]")];
					const foldedCards = [...document.querySelectorAll("[data-more-files] [data-dataset-file]")];
					return {
						detailsInitiallyClosed: details ? !details.open : false,
						total: allCards.length,
						visibleTotal: allCards.filter((el) => el.getBoundingClientRect().height > 0).length,
						foldedTotal: foldedCards.length,
						visibleFolded: foldedCards.filter((el) => el.getBoundingClientRect().height > 0).length,
					};
				})()`);
				assert.equal(printFiles.detailsInitiallyClosed, true, `${route}: details starts closed`);
				assert.ok(printFiles.foldedTotal >= 1, `${route}: expected folded files`);
				assert.equal(
					printFiles.visibleFolded,
					printFiles.foldedTotal,
					`${route}: all folded files must render visibly in print media (${JSON.stringify(printFiles)})`,
				);
				assert.equal(printFiles.visibleTotal, printFiles.total, `${route}: all files must print`);
			}
		} finally {
			await browser.send("Emulation.setEmulatedMedia", { media: "" });
		}

		// L1: In a narrow box, "Wahlbezirk" + NBSP + "1" must stay on the exact same line.
		await browser.setViewport(320, 900);
		await browser.goto(`${tmpServer.origin}/ort/oberdorf/`);
		const wrapCheck = await browser.eval(`(() => {
			const meta = document.querySelector("[data-place-entitled-meta]");
			if (!meta) return { ok: false, reason: "missing meta" };
			meta.style.width = "105px";
			const btn = meta.querySelector('[data-term-trigger="wahlbezirk"]');
			if (!btn) return { ok: false, reason: "missing wahlbezirk trigger" };
			const termSpan = btn.closest(".wa-term");
			const next = termSpan?.nextSibling;
			if (!next || next.nodeType !== Node.TEXT_NODE) return { ok: false, reason: "missing text sibling" };
			const btnRange = document.createRange();
			btnRange.selectNodeContents(btn);
			const numRange = document.createRange();
			numRange.setStart(next, 1);
			numRange.setEnd(next, 2);
			const btnRect = btnRange.getBoundingClientRect();
			const numRect = numRange.getBoundingClientRect();
			return {
				ok: Math.abs(btnRect.top - numRect.top) < 4 && numRect.left >= btnRect.right - 1,
				btnTop: btnRect.top,
				numTop: numRect.top,
				btnRight: btnRect.right,
				numLeft: numRect.left,
				keepParent: Boolean(termSpan.closest(".wa-term-keep")),
			};
		})()`);
		assert.equal(wrapCheck.keepParent, true, "Wahlbezirk + NBSP + 1 must live inside .wa-term-keep");
		assert.equal(wrapCheck.ok, true, `Wahlbezirk and 1 broke onto different lines: ${JSON.stringify(wrapCheck)}`);
	} finally {
		if (tmpServer) await tmpServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
