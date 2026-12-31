// Live headless Chromium verification for Review 2 findings (F1, F2, F6, F7):
// - F1: place contest switch navigates between second-vote and first-vote pages
//       without script in both German and English, updating federal election rows.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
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

test("R2-F6 & L2: no chart text is drawn below 11 px at 320, 375, 576, 600, or 768 px and no label clips", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const width of [320, 375, 576, 600, 768]) {
		await browser.setViewport(width, 900);
		for (const route of ["/", "/ort/oberdorf/", "/verlauf/bundestag/", "/wahlbeteiligung/"]) {
			await browser.goto(`${server.origin}${route}`);
			const report = await browser.eval(`(() => {
				const root = document.querySelector("[data-years-picture]");
				const card = root?.closest(".chart-card, .home-trend-card") ?? root;
				const cardRect = card ? card.getBoundingClientRect() : null;
				const tooSmall = [];
				const clipped = [];
				let checked = 0;
				for (const el of root ? root.querySelectorAll(".yp-g > em, .yp-ax, .yp-end, .yp-val") : []) {
					if (!el.textContent?.trim()) continue;
					const cs = getComputedStyle(el);
					if (cs.display === "none" || cs.visibility === "hidden" || el.getClientRects().length === 0) continue;
					checked++;
					const fontPx = Number.parseFloat(cs.fontSize);
					if (fontPx < 11) {
						tooSmall.push({
							cls: el.getAttribute("class") ?? el.tagName,
							text: el.textContent.trim(),
							fontPx: Math.round(fontPx * 10) / 10,
						});
					}
					if (cardRect) {
						const range = document.createRange();
						range.selectNodeContents(el);
						const r = range.getBoundingClientRect();
						if (r.right > cardRect.right + 2 || r.left < cardRect.left - 2) {
							clipped.push({
								text: el.textContent.trim(),
								left: Math.round(r.left),
								right: Math.round(r.right),
								cardLeft: Math.round(cardRect.left),
								cardRight: Math.round(cardRect.right),
							});
						}
					}
				}
				return {
					checked,
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					tooSmall: tooSmall.slice(0, 6),
					clipped: clipped.slice(0, 6),
				};
			})()`);
			assert.ok(report.checked >= 1, `${route} @ ${width}px: expected >= 1 visible YearsPicture text element`);
			assert.equal(report.overflow, false, `${route} @ ${width}px must not overflow`);
			assert.deepEqual(report.tooSmall, [], `${route} @ ${width}px has chart text < 11 px`);
			assert.deepEqual(report.clipped, [], `${route} @ ${width}px has clipped chart labels`);
		}
	}
});

function findPdfOverlaps(pdfPath) {
	const xml = execFileSync("pdftotext", ["-bbox-layout", pdfPath, "-"], { encoding: "utf8" });
	const overlaps = [];
	let pageNum = 0;
	for (const pageMatch of xml.matchAll(/<page\b[^>]*>([\s\S]*?)<\/page>/g)) {
		pageNum++;
		const words = [];
		for (const w of pageMatch[1].matchAll(
			/<word\s+xMin="([^"]+)"\s+yMin="([^"]+)"\s+xMax="([^"]+)"\s+yMax="([^"]+)">([^<]*)<\/word>/g,
		)) {
			words.push({
				xMin: Number(w[1]),
				yMin: Number(w[2]),
				xMax: Number(w[3]),
				yMax: Number(w[4]),
				text: w[5].trim(),
			});
		}
		for (let i = 0; i < words.length; i++) {
			for (let j = i + 1; j < words.length; j++) {
				const a = words[i];
				const b = words[j];
				const xOverlap = Math.min(a.xMax, b.xMax) - Math.max(a.xMin, b.xMin);
				const yOverlap = Math.min(a.yMax, b.yMax) - Math.max(a.yMin, b.yMin);
				if (xOverlap > 1.5 && yOverlap > 2.5) {
					overlaps.push({ page: pageNum, a: a.text, b: b.text });
				}
			}
		}
	}
	return overlaps;
}

test("H1: printing a place page with a multi-page folded table draws no overlapping text", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	const tmpBase = path.join(pkgRoot, ".tmp-tests");
	await mkdir(tmpBase, { recursive: true });
	const scratch = await mkdtemp(path.join(tmpBase, "h1-print-"));
	const apiCopy = path.join(scratch, "api");
	const distOut = path.join(scratch, "dist");
	let synthServer;
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const oberdorfPath = path.join(apiCopy, "v1/elections/039990001001/places/oberdorf.json");
		const oberdorf = JSON.parse(await readFile(oberdorfPath, "utf8"));
		const fed = oberdorf.kinds.find((k) => k.kind === "federal");
		const templatePts = fed.series[0].points;
		for (let i = 1; i <= 25; i++) {
			const key = `klein_${String(i).padStart(2, "0")}`;
			fed.series.push({
				party: { key, short_name: `KLEIN-${i}`, name: `Kleine Partei ${i}`, kind: "party" },
				contest: "second_vote",
				folded: true,
				latest_presence: "stood",
				points: templatePts.map((pt) => ({
					...pt,
					votes: i,
					share_percent: 0.4,
					joined: true,
					break_reason: null,
				})),
			});
		}
		await writeFile(oberdorfPath, JSON.stringify(oberdorf));
		const built = runWahlenBuild(apiCopy, distOut, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(built.status, 0, built.stderr);

		synthServer = await startStaticServer(distOut);
		await browser.setViewport(1280, 900);
		await browser.send("Emulation.setEmulatedMedia", {
			media: "print",
			features: [{ name: "prefers-color-scheme", value: "light" }],
		});
		await browser.goto(`${synthServer.origin}/ort/oberdorf/`);
		const pdf = await browser.send("Page.printToPDF", {
			printBackground: true,
			preferCSSPageSize: false,
			paperWidth: 8.27,
			paperHeight: 11.69,
			marginTop: 0.4,
			marginBottom: 0.4,
			marginLeft: 0.4,
			marginRight: 0.4,
		});
		const pdfPath = path.join(scratch, "oberdorf-print.pdf");
		await writeFile(pdfPath, Buffer.from(pdf.data, "base64"));
		const overlaps = findPdfOverlaps(pdfPath);
		assert.deepEqual(
			overlaps,
			[],
			`Printed place PDF has overlapping text across pages: ${JSON.stringify(overlaps.slice(0, 8))}`,
		);
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "screen", features: [] });
		if (synthServer) await synthServer.close();
		await rm(scratch, { recursive: true, force: true });
	}
});

test("L1: no kind label on Start or Turnout contains an ellipsis or clips in DE or EN", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}
	const routes = ["/", "/en/", "/verlauf/wahlbeteiligung/", "/en/history/turnout/"];
	for (const width of [320, 375, 1280]) {
		await browser.setViewport(width, 900);
		for (const route of routes) {
			await browser.goto(`${server.origin}${route}`);
			const labels = await browser.eval(`(() => {
				const out = [];
				for (const el of document.querySelectorAll("[data-home-turnout-rows] .ht-kind, [data-turnout-chart] .yp-opt > span, [data-turnout-chart] .yp-end")) {
					const r = el.getBoundingClientRect();
					if (r.width <= 0 || r.height <= 0) continue;
					out.push({
						text: el.textContent.replace(/\\s+/g, " ").trim(),
						clipped: el.scrollWidth > el.clientWidth + 2,
					});
				}
				return out;
			})()`);
			assert.ok(labels.length > 0, `${route} @ ${width}px: expected turnout kind labels`);
			for (const lbl of labels) {
				assert.doesNotMatch(lbl.text, /…/, `${route} @ ${width}px: kind label must not truncate: "${lbl.text}"`);
				assert.equal(lbl.clipped, false, `${route} @ ${width}px: kind label must not clip: "${lbl.text}"`);
			}
		}
	}
});
