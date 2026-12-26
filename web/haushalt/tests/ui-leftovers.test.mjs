// Built-site and browser layout tests for hh-ui-leftovers (Brief items 3, 4, 5, 6 and open findings).

import assert from "node:assert/strict";
import { mkdtemp, rm } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { after, before, test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const popApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const financeStatsApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

let tmpDir = "";
let distDir = "";
let server = null;
let browser = null;
let chromeBin = null;

before(async () => {
	tmpDir = await mkdtemp(path.join(os.tmpdir(), "hh-ui-leftovers-"));
	distDir = path.join(tmpDir, "dist");
	buildSiteToOutDir(fixtureApiRoot, distDir, {
		BEVOELKERUNG_API_DIR: popApiRoot,
		FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
	});
	chromeBin = findHeadlessChrome();
	if (chromeBin) {
		server = await startDistServer(distDir);
		browser = await launchCdpBrowser(chromeBin);
	}
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpDir) await rm(tmpDir, { recursive: true, force: true });
});

test("Brief 3 (browser): punctuation immediately after a Term popover never starts a new line", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	await browser.setViewport(1280, 900);
	const routesToCheck = [
		"/2024/einheit/produktbudget-11101/",
		"/2024/aufgabe/area-1/",
		"/en/2024/unit/produktbudget-11101/",
	];

	for (const route of routesToCheck) {
		await browser.goto(`${server.origin}${route}`);
		const failures = await browser.eval(`(() => {
			const bad = [];
			const inlineTerms = [...document.querySelectorAll(".term-inline")];
			for (const ti of inlineTerms) {
				const parent = ti.closest("p, li, dt, dd, td, th, figcaption");
				if (!parent) continue;
				const trig = ti.querySelector(".term-trigger");
				if (!trig || getComputedStyle(trig).display === "none") continue;
				// Check both internal .term-punct and any immediately following text node starting with closing punctuation.
				const internalPunct = ti.querySelectorAll(".term-punct");
				const trailingInternal = [...internalPunct].filter((el) => {
					const txt = (el.textContent || "").trim();
					return /^[.,;:!?)\\]“”"]/.test(txt);
				});
				const nextNode = ti.nextSibling;
				const hasExternalTrailingPunct =
					nextNode &&
					nextNode.nodeType === Node.TEXT_NODE &&
					/^[.,;:!?)\\]“”"]/.test(nextNode.textContent || "");

				if (trailingInternal.length === 0 && !hasExternalTrailingPunct) continue;

				// Sweep the container width across realistic line-wrap boundaries and verify punctuation stays on the button's last line.
				const origWidth = parent.style.width;
				const origFlex = parent.style.flex;
				const origMaxWidth = parent.style.maxWidth;
				const naturalW = Math.max(220, Math.min(720, Math.round(parent.getBoundingClientRect().width)));
				for (let w = Math.max(220, naturalW - 260); w <= naturalW + 40; w += 3) {
					parent.style.width = w + "px";
					parent.style.maxWidth = w + "px";
					parent.style.flex = "none";
					const trigRects = [...trig.getClientRects()];
					if (trigRects.length === 0) continue;
					const lastTrig = trigRects[trigRects.length - 1];

					for (const el of trailingInternal) {
						const r = el.getBoundingClientRect();
						if (r.width > 0 && r.left < lastTrig.right - 5) {
							bad.push({ route: location.pathname, term: ti.dataset.term, w, punct: el.textContent, kind: "internal" });
							break;
						}
					}
					if (hasExternalTrailingPunct) {
						const range = document.createRange();
						range.setStart(nextNode, 0);
						range.setEnd(nextNode, 1);
						const r = range.getBoundingClientRect();
						if (r.width > 0 && r.left < lastTrig.right - 5) {
							bad.push({ route: location.pathname, term: ti.dataset.term, w, punct: (nextNode.textContent || "").slice(0, 3), kind: "external" });
							break;
						}
					}
					if (bad.length >= 3) break;
				}
				parent.style.width = origWidth;
				parent.style.flex = origFlex;
				parent.style.maxWidth = origMaxWidth;
				if (bad.length >= 3) break;
			}
			return bad;
		})()`);
		assert.deepEqual(failures, [], `${route}: punctuation broke onto a new line after Term popover`);
	}
});
