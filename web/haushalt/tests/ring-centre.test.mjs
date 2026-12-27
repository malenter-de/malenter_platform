// Requirement 2 (hh-ci-green): ring centre labels and SVG ring labels keep
// enough horizontal margin to survive cross-browser font rendering differences
// and browsers without automatic hyphenation dictionaries (such as Linux Chrome).
// Any centre label or parent link that does not fit at 320 or 375 px wraps or
// shortens cleanly while keeping its full text accessible, never clipped.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { buildSiteToOutDir } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startDistServer } from "./helpers/chrome.mjs";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");

async function loadLevelExplorerModule() {
	const filePath = path.join(pkgRoot, "src/components/LevelExplorer.svelte");
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	const barPath = path.join(pkgRoot, "src/components/BarRow.svelte");
	const barCompiled = compile(await readFile(barPath, "utf8"), {
		filename: barPath,
		generate: "server",
		css: "injected",
	});
	let barCode = barCompiled.js.code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(barPath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});
	const perResidentPath = path.join(pkgRoot, "src/components/PerResidentAmount.svelte");
	const perResidentCompiled = compile(await readFile(perResidentPath, "utf8"), {
		filename: perResidentPath,
		generate: "server",
		css: "injected",
	});
	let perResidentCode = perResidentCompiled.js.code;
	const termPath = path.join(pkgRoot, "src/components/Term.svelte");
	const termCompiled = compile(await readFile(termPath, "utf8"), {
		filename: termPath,
		generate: "server",
		css: "injected",
	});
	let termCode = termCompiled.js.code;
	for (const spec of ["svelte/internal/server", "d3-scale", "d3-shape"]) {
		const resolved = import.meta.resolve(spec);
		barCode = barCode
			.replaceAll(`'${spec}'`, JSON.stringify(resolved))
			.replaceAll(`"${spec}"`, JSON.stringify(resolved));
		perResidentCode = perResidentCode
			.replaceAll(`'${spec}'`, JSON.stringify(resolved))
			.replaceAll(`"${spec}"`, JSON.stringify(resolved));
		termCode = termCode
			.replaceAll(`'${spec}'`, JSON.stringify(resolved))
			.replaceAll(`"${spec}"`, JSON.stringify(resolved));
		code = code.replaceAll(`'${spec}'`, JSON.stringify(resolved)).replaceAll(`"${spec}"`, JSON.stringify(resolved));
	}
	const termUrl = `data:text/javascript;base64,${Buffer.from(termCode, "utf8").toString("base64")}`;
	barCode = barCode
		.replaceAll("'./Term.svelte'", JSON.stringify(termUrl))
		.replaceAll('"./Term.svelte"', JSON.stringify(termUrl));
	const barUrl = `data:text/javascript;base64,${Buffer.from(barCode, "utf8").toString("base64")}`;
	const perResidentUrl = `data:text/javascript;base64,${Buffer.from(perResidentCode, "utf8").toString("base64")}`;
	code = code
		.replaceAll("'./BarRow.svelte'", JSON.stringify(barUrl))
		.replaceAll('"./BarRow.svelte"', JSON.stringify(barUrl))
		.replaceAll("'./PerResidentAmount.svelte'", JSON.stringify(perResidentUrl))
		.replaceAll('"./PerResidentAmount.svelte"', JSON.stringify(perResidentUrl))
		.replaceAll("'./Term.svelte'", JSON.stringify(termUrl))
		.replaceAll('"./Term.svelte"', JSON.stringify(termUrl));
	return import(`data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`);
}

test("Requirement 2 (unit): ring-text wraps multi-word labels, shortens at word boundaries when possible, and preserves margin", async () => {
	const { estimateCentreTextPx, fitsCentreLines, planCentreTextFit, shortenCentreText } =
		await loadLevelExplorerModule();

	// 1. Short multi-word label that comfortably fits within available width stays full.
	const twoWordLabel = "Schule und Kultur";
	const widestWord = Math.max(estimateCentreTextPx("↑ Schule", 12, 1.04), estimateCentreTextPx("und Kultur", 12, 1.04));
	const twoWords = planCentreTextFit(twoWordLabel, {
		availAt288: widestWord + 12,
		availAt328: widestWord + 24,
		availAt448: widestWord + 48,
		maxLines: 2,
		weightFactor: 1.04,
		prefix: "↑ ",
	});
	assert.equal(twoWords.mode, "full", "two-line wrappable label must stay full");

	// 2. Multi-word label exceeding the 2-line budget shortens at a whole-word boundary, never mid-word.
	const phrase = "Kultur Sport und Freizeit Angebote";
	const twoWordWidth = estimateCentreTextPx("Kultur Sport…", 12, 1);
	const budget = twoWordWidth + 6;
	const multiWord = shortenCentreText(phrase, budget, {
		maxLines: 2,
		fontPx: 12,
		weightFactor: 1,
	});
	assert.ok(multiWord.endsWith("…"), `expected ellipsis, got "${multiWord}"`);
	assert.equal(
		fitsCentreLines(multiWord, budget, { maxLines: 2, fontPx: 12, weightFactor: 1 }),
		true,
		`shortened multi-word label "${multiWord}" must fit within ${budget} px`,
	);
	const cutPrefix = multiWord.slice(0, -1);
	assert.ok(phrase.startsWith(`${cutPrefix} `), `expected whole-word cut of "${phrase}", got "${multiWord}"`);

	// 3. Overlong single compound word compacts at narrow widths and shows full when wide enough.
	const compound = "Schulträgeraufgaben";
	const fullPx = estimateCentreTextPx(`↑ ${compound}`, 12, 1.04);
	const narrowPx = Math.floor(fullPx * 0.65);
	const longCompound = planCentreTextFit(compound, {
		availAt288: narrowPx,
		availAt328: narrowPx + 10,
		availAt448: fullPx + 20,
		maxLines: 2,
		weightFactor: 1.04,
		prefix: "↑ ",
	});
	assert.notEqual(longCompound.mode, "full", "overlong single word must compact at narrow widths");
	assert.ok(longCompound.compactText.endsWith("…"));
	assert.ok(
		compound.startsWith(longCompound.compactText.slice(0, -1)),
		`compact text "${longCompound.compactText}" must be a prefix of "${compound}"`,
	);
	assert.ok(
		estimateCentreTextPx(`↑ ${longCompound.compactText}`, 12, 1.04) <= narrowPx,
		`compact "${longCompound.compactText}" must fit within ${narrowPx} px`,
	);
});

function runAstroBuild(apiDir, outDir) {
	buildSiteToOutDir(apiDir, outDir);
}

test("Requirement 2 (live Chromium): ring centre & outer labels survive hyphens:none and +6% font expansion at 320 and 375 px with full text accessible", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.CI) {
			assert.fail("No headless Chromium binary found in CI for ring-centre margin verification");
		}
		t.skip("No headless Chromium binary found; skipping ring-centre margin verification");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const distDir = await mkdtemp(path.join(astroCache, "test-ring-centre-"));
	let server;
	let browser;
	try {
		runAstroBuild(fixtureApiRoot, distDir);
		server = await startDistServer(distDir);
		browser = await launchCdpBrowser(chromeBin);
		await browser.send("Accessibility.enable");

		const routes = [
			"/2024/aufgabe/area-1/",
			"/2024/aufgabe/area-2/",
			"/2024/plan/amt/",
			"/2025/",
			"/2026/aufgabe/group-2-1/",
			"/2026/einheit/produktbudget-21101/",
			"/2026/einheit/produktbudget-21109/",
			"/en/2024/plan/task/unit-produktbudget-11201/",
			"/en/2024/unit/produktbudget-21103/",
			"/en/2026/unit/produktbudget-21109/",
		];

		const failures = [];

		for (const route of routes) {
			for (const vw of [375, 320]) {
				await browser.setViewport(vw, 900);
				await browser.goto(`${server.origin}${route}`);

				const res = await browser.eval(
					`(() => {
					// Simulate browsers without hyphenation dictionaries AND ~6% wider font rendering.
					const style = document.createElement("style");
					style.textContent =
						".ring-centre, .ring-centre * { hyphens: none !important; } " +
						".ring-centre .rc-amt, .ring-centre .rc-lbl, .ring-centre .rc-parent { letter-spacing: 0.03em !important; } " +
						".ring-svg text[data-ring-label] { letter-spacing: 0.03em !important; }";
					document.head.appendChild(style);
					void document.body.offsetWidth;

					const issues = [];
					const svg = [...document.querySelectorAll(".ring-svg")].find((s) => s.getBoundingClientRect().width > 0);
					const centre = document.querySelector(".ring-centre");
					if (!svg || !centre) return { issues: ["missing ring"], parentFull: null, parentVisible: null };

					const sr = svg.getBoundingClientRect();
					const vb = svg.viewBox.baseVal;
					const scale = vb && vb.width ? sr.width / vb.width : 1;
					const group = svg.querySelector("g");
					const gr = group ? group.getBoundingClientRect() : sr;
					const cx = gr.left + gr.width / 2;
					const cy = gr.top + gr.height / 2;
					const innerRUnits = Number(svg.dataset.innerR) || (svg.closest(".ring-box-outer") ? 138 : 144);
					const innerR = innerRUnits * scale;

					// Outer SVG ring labels must not clip even with +6% wider text.
					if (vw === 375) {
						for (const el of svg.querySelectorAll("text[data-ring-label]")) {
							const r = el.getBoundingClientRect();
							if (r.width <= 0) continue;
							if (r.left < sr.left - 1.5 || r.right > sr.right + 1.5 || r.top < sr.top - 1.5 || r.bottom > sr.bottom + 1.5) {
								issues.push("svg-clip [" + (el.textContent || "").replace(/\\s+/g, " ").trim() + "]");
							}
						}
					}

					if (centre.scrollHeight > centre.clientHeight + 1) {
						issues.push("centre-scroll " + centre.scrollHeight + ">" + centre.clientHeight);
					}

					for (const child of centre.querySelectorAll(".rc-amt,.rc-lbl,.rc-parent,.rc-parent-text")) {
						const r = child.getBoundingClientRect();
						if (r.width <= 0 || r.height <= 0) continue;
						if (child.scrollWidth > child.clientWidth + 1 || child.scrollHeight > child.clientHeight + 1) {
							issues.push(
								"centre-truncated " +
									child.className +
									" (" +
									child.scrollWidth +
									"x" +
									child.scrollHeight +
									" > " +
									child.clientWidth +
									"x" +
									child.clientHeight +
									")",
							);
						}
						const maxCorner = Math.max(
							Math.hypot(r.left - cx, r.top - cy),
							Math.hypot(r.right - cx, r.top - cy),
							Math.hypot(r.left - cx, r.bottom - cy),
							Math.hypot(r.right - cx, r.bottom - cy),
						);
						if (maxCorner > innerR - 0.5) {
							issues.push("centre-outside " + child.className + " (" + maxCorner.toFixed(1) + ">" + innerR.toFixed(1) + ")");
						}
						// Ensure no single unbroken word is split mid-word inside .rc-lbl or .rc-parent.
						if (child.classList.contains("rc-lbl") || child.classList.contains("rc-parent")) {
							const visibleRoot = child.querySelector(".rc-short") && getComputedStyle(child.querySelector(".rc-short")).display !== "none"
								? child.querySelector(".rc-short")
								: child.querySelector(".rc-full") && getComputedStyle(child.querySelector(".rc-full")).display !== "none"
									? child.querySelector(".rc-full")
									: child;
							const walker = document.createTreeWalker(visibleRoot, 4);
							let node;
							while ((node = walker.nextNode())) {
								if (node.parentElement?.closest(".sr-only")) continue;
								const text = node.nodeValue || "";
								for (const wm of text.matchAll(/[^\\s-]+/g)) {
									if (wm[0].length < 4) continue;
									const range = document.createRange();
									range.setStart(node, wm.index);
									range.setEnd(node, wm.index + wm[0].length);
									const rects = [...range.getClientRects()].filter((rc) => rc.width > 0 && rc.height > 0);
									const lines = [];
									for (const rc of rects) {
										if (!lines.some((y) => Math.abs(y - rc.top) <= 4)) lines.push(rc.top);
									}
									if (lines.length > 1) {
										issues.push("centre-mid-word-break " + child.className + " [" + wm[0] + "]");
									}
								}
							}
						}
					}

					const parentLink = centre.querySelector("a.rc-parent[data-ring-parent]");
					const parentInfo = parentLink
						? {
								title: parentLink.getAttribute("title") || "",
								srText: parentLink.querySelector(".sr-only")?.textContent?.trim() || "",
								fullText: parentLink.textContent?.replace(/\\s+/g, " ").trim() || "",
							}
						: null;

					return { issues, parentInfo };
				})()`.replace("if (vw === 375)", `if (${vw} === 375)`),
				);

				for (const issue of res.issues) {
					failures.push(`${route}@${vw}: ${issue}`);
				}
			}
		}

		assert.deepEqual(
			failures,
			[],
			`Ring centre / outer labels failed under hyphens:none + 6% wider text:\n${failures.join("\n")}`,
		);

		// Accessibility check: at 320 px, visually shortened parent links must expose their
		// exact full accessible name strictly once in the live Chromium AXTree (no duplication).
		for (const [route, expectedName] of [
			["/2026/einheit/produktbudget-21101/", "↑ Schulträgeraufgaben"],
			["/2026/aufgabe/area-1/", "↑ Alle Aufgaben"],
		]) {
			await browser.setViewport(320, 900);
			await browser.goto(`${server.origin}${route}`);
			const axTree = await browser.send("Accessibility.getFullAXTree");
			const matchingLinks = axTree.nodes.filter((n) => n.role?.value === "link" && n.name?.value === expectedName);
			assert.equal(
				matchingLinks.length,
				1,
				`AXTree on ${route} at 320 px must expose exact parent link name "${expectedName}" strictly once, got ${matchingLinks.length}`,
			);
		}
	} finally {
		if (browser) await browser.close();
		if (server) await server.close();
		await rm(distDir, { recursive: true, force: true });
	}
});
