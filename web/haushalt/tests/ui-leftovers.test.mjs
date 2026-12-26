// Built-site and browser layout tests for hh-ui-leftovers (Brief items 3, 4, 5, 6 and open findings).

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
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

test("Brief 4 (browser): long ring labels fit cleanly from 320 to 1280 px without premature cuts or collisions", async (t) => {
	if (!browser || !server) {
		t.skip("headless Chromium not available");
		return;
	}
	// Build a temporary copy of the fixture with long department and colliding area names
	// (mirroring real names like "Sachbereich 3 – Bauen und Umwelt" and "Allgemeine Finanzwirtschaft").
	const longApiDir = path.join(tmpDir, "long-names-api");
	const longDistDir = path.join(tmpDir, "long-names-dist");
	await cp(fixtureApiRoot, longApiDir, { recursive: true });

	const taskPath = path.join(longApiDir, "v1/budget/999990000000/plans/2026/lenses/task.json");
	const taskData = JSON.parse(await readFile(taskPath, "utf8"));
	const renameMap = new Map([
		["area-1", "Allgemeine Finanzwirtschaft"],
		["area-2", "Sachbereich 3 – Bauen und Umwelt"],
		["group-1-1", "Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Nord"],
		["group-1-2", "Kinder- und Jugendbetreuung sowie frühkindliche Förderung im Ortsteil Süd"],
	]);
	for (const node of taskData.nodes) {
		const next = renameMap.get(node.id);
		if (next) {
			node.label = next;
			if (node.name) node.name = next;
		}
	}
	await writeFile(taskPath, JSON.stringify(taskData));

	buildSiteToOutDir(longApiDir, longDistDir, {
		BEVOELKERUNG_API_DIR: popApiRoot,
		FINANZSTATISTIK_API_DIR: financeStatsApiRoot,
	});

	const longServer = await startDistServer(longDistDir);
	try {
		const routesToMeasure = ["/2026/", "/2026/aufgabe/area-1/"];
		const widths = [320, 375, 560, 768, 960, 1080, 1280];

		for (const route of routesToMeasure) {
			await browser.goto(`${longServer.origin}${route}`);
			for (const w of widths) {
				await browser.setViewport(w, 900);
				const report = await browser.eval(`(() => {
					const overflow = Math.max(0, Math.round(document.documentElement.scrollWidth - document.documentElement.clientWidth));
					const svgs = [...document.querySelectorAll(".ring-svg")].filter((s) => {
						const r = s.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && getComputedStyle(s).display !== "none";
					});
					const issues = [];
					const visibleFullLabels = [];
					for (const svg of svgs) {
						const svgRect = svg.getBoundingClientRect();
						const texts = [...svg.querySelectorAll("text[data-ring-label]")];
						const rects = [];
						for (const el of texts) {
							const r = el.getBoundingClientRect();
							if (r.width === 0 || r.height === 0) continue;
							if (r.left < svgRect.left - 2 || r.right > svgRect.right + 2 || r.top < svgRect.top - 2 || r.bottom > svgRect.bottom + 2) {
								issues.push({ kind: "clip", text: el.textContent?.trim(), r: { left: r.left, right: r.right }, svg: { left: svgRect.left, right: svgRect.right } });
							}
							for (const prev of rects) {
								const overlapX = Math.min(r.right, prev.r.right) - Math.max(r.left, prev.r.left);
								const overlapY = Math.min(r.bottom, prev.r.bottom) - Math.max(r.top, prev.r.top);
								if (overlapX > 2 && overlapY > 2) {
									issues.push({ kind: "overlap", a: prev.text, b: el.textContent?.trim() });
								}
							}
							rects.push({ r, text: el.textContent?.trim() });
							if (el.dataset.ringLabel === "full") {
								const nameSpans = [...el.querySelectorAll("tspan.ring-label-name")].map((s) => s.textContent?.trim()).filter(Boolean);
								if (nameSpans.length > 0) visibleFullLabels.push(nameSpans.join(" "));
							}
						}
					}
					return { overflow, issues, visibleFullLabels };
				})()`);
				assert.equal(report.overflow, 0, `${route} @ ${w}px: horizontal overflow ${report.overflow}px`);
				assert.deepEqual(report.issues, [], `${route} @ ${w}px: ring label clip/overlap`);
				if (w >= 960) {
					assert.equal(
						new Set(report.visibleFullLabels).size,
						report.visibleFullLabels.length,
						`${route} @ ${w}px: ring labels collided: ${JSON.stringify(report.visibleFullLabels)}`,
					);
					if (route === "/2026/") {
						assert.ok(
							report.visibleFullLabels.some((l) => l === "Allgemeine Finanzwirtschaft"),
							`${route} @ ${w}px: Allgemeine Finanzwirtschaft must stay uncut, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
						assert.ok(
							report.visibleFullLabels.some((l) => l === "Sachbereich 3 – Bauen und Umwelt"),
							`${route} @ ${w}px: Sachbereich 3 – Bauen und Umwelt must stay uncut, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
					}
					if (route === "/2026/aufgabe/area-1/") {
						assert.ok(
							report.visibleFullLabels.some((l) => l.includes("Nord")),
							`${route} @ ${w}px: distinguishing part Nord must stay visible, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
						assert.ok(
							report.visibleFullLabels.some((l) => l.includes("Süd")),
							`${route} @ ${w}px: distinguishing part Süd must stay visible, got ${JSON.stringify(report.visibleFullLabels)}`,
						);
					}
				}
			}
		}
	} finally {
		await longServer.close();
	}
});
