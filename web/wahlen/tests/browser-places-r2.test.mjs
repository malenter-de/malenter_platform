// Live headless Chromium verification for Review 2 findings (F1, F2, F6, F7):
// - F1: place contest switch navigates between second-vote and first-vote pages
//       without script in both German and English, updating federal election rows.

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer, withoutScript } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();
let server;
let browser;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

test("R2-F1: place contest switch navigates to first-vote page without script in DE and EN", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(1280, 900);
		for (const cfg of [
			{
				start: "/ort/oberdorf/",
				targetHref: "/ort/oberdorf/erststimme/",
				label: "Erststimme",
				expectedVotes: "(212)",
			},
			{
				start: "/en/place/oberdorf/",
				targetHref: "/en/place/oberdorf/first-vote/",
				label: "First vote",
				expectedVotes: "(212)",
			},
		]) {
			await page.goto(`${server.origin}${cfg.start}`);
			const switchHref = await page.eval(
				`document.querySelector('[data-place-contest-switch] a:not([aria-current="page"])')?.getAttribute("href")`,
			);
			assert.equal(switchHref, cfg.targetHref, `${cfg.start}: contest switch must link to ${cfg.targetHref}`);

			await page.goto(`${server.origin}${switchHref}`);
			const state = await page.eval(`(() => {
				const current = document.querySelector('[data-place-contest-switch] a[aria-current="page"]')?.textContent?.trim();
				const rowText = document.querySelector('[data-place-election-row="bundestagswahl-2025"]')?.textContent ?? "";
				return { current, rowText };
			})()`);
			assert.equal(state.current, cfg.label);
			assert.ok(
				state.rowText.includes(cfg.expectedVotes) && state.rowText.includes(cfg.label),
				`${cfg.targetHref}: federal row must show first-vote leader ${cfg.expectedVotes} and label "${cfg.label}"`,
			);
		}
	});
});

test("R2-F2: print media names the vote in the place chart heading and hides empty history-links heading on turnout", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		for (const [route, expected] of [
			["/ort/oberdorf/", "Zweitstimme"],
			["/ort/oberdorf/erststimme/", "Erststimme"],
			["/en/place/oberdorf/first-vote/", "First vote"],
		]) {
			await browser.goto(`${server.origin}${route}`);
			const heading = await browser.eval(`(() => {
				const h = document.querySelector("[data-place-series-card] h2");
				if (!h || getComputedStyle(h).display === "none") return "";
				return h.textContent.trim();
			})()`);
			assert.ok(heading.includes(expected), `${route} in print: chart heading "${heading}" must name "${expected}"`);
		}

		await browser.goto(`${server.origin}/wahlbeteiligung/`);
		const emptyHeadingVisible = await browser.eval(`(() => {
			const box = document.querySelector(".history-links-box");
			if (!box) return false;
			return getComputedStyle(box).display !== "none" && box.getBoundingClientRect().height > 0;
		})()`);
		assert.equal(
			emptyHeadingVisible,
			false,
			"/wahlbeteiligung/ must not print an empty 'Stimmenverlauf nach Wahlart' heading",
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});
