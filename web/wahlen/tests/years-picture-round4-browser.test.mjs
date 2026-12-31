// Round-4 review reproduction and regression tests (M1).
// Verifies that long single-word ("Wählergemeinschaft") and 12-character spaced
// ("FREIE WÄHLER") party names at line ends wrap/hyphenate inside their card
// without widening the page or overlapping neighbours at 320, 360, 390 px and
// in print media across Start, History, and Place pages.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();

function renameTwoActiveParties(seriesList) {
	const active = seriesList.filter(
		(s) => s.contest === "second_vote" && !s.folded && s.latest_presence !== "ended_or_absent",
	);
	// Rename two neighbouring active parties to a long single word and a 12-char spaced name.
	if (active[2]) {
		active[2].party.short_name = "Wählergemeinschaft";
		active[2].party.name = "Wählergemeinschaft Erlenhagen";
	}
	if (active[3]) {
		active[3].party.short_name = "FREIE WÄHLER";
		active[3].party.name = "FREIE WÄHLER";
	}
}

let tmpBase = "";
let server = null;
let browser = null;

before(async () => {
	if (!chromeBin) return;
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-r4-m1-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

	const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
	const fed = JSON.parse(await readFile(fedPath, "utf8"));
	renameTwoActiveParties(fed.series);
	await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

	const placePath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
	const place = JSON.parse(await readFile(placePath, "utf8"));
	const placeFed = place.kinds.find((k) => k.kind === "federal");
	if (placeFed) renameTwoActiveParties(placeFed.series);
	await writeFile(placePath, JSON.stringify(place, null, 2), "utf8");

	const res = runWahlenBuild(apiDir, outDir);
	assert.equal(res.status, 0, `round4 M1 build failed:\n${res.stdout}\n${res.stderr}`);
	server = await startStaticServer(outDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await server?.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

async function measureEndLabels(route, label) {
	await browser.goto(`${server.origin}${route}`);
	const m = await browser.eval(`(() => {
		const root = document.querySelector("[data-years-picture]");
		const card = root?.closest(".chart-card, .home-trend-card") ?? root;
		const cardRect = card.getBoundingClientRect();
		const ends = [...root.querySelectorAll(".yp-end")]
			.filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== "none")
			.map((el) => {
				const range = document.createRange();
				range.selectNodeContents(el);
				const rr = range.getBoundingClientRect();
				const br = el.getBoundingClientRect();
				return {
					text: el.textContent.trim(),
					rangeRight: Math.round(rr.right * 10) / 10,
					box: { top: br.top, bottom: br.bottom, left: br.left, right: br.right },
				};
			});
		const escaped = ends.filter((e) => e.rangeRight > cardRect.right + 1);
		const overlaps = [];
		for (let i = 0; i < ends.length; i++) {
			for (let j = i + 1; j < ends.length; j++) {
				const a = ends[i].box;
				const b = ends[j].box;
				if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
					overlaps.push([ends[i].text, ends[j].text]);
				}
			}
		}
		return {
			sw: document.documentElement.scrollWidth,
			cw: document.documentElement.clientWidth,
			cardRight: Math.round(cardRect.right * 10) / 10,
			names: ends.map((e) => e.text),
			escaped: escaped.map((e) => ({ text: e.text, rangeRight: e.rangeRight, cardRight: Math.round(cardRect.right * 10) / 10 })),
			overlaps,
		};
	})()`);
	assert.ok(m.names.includes("Wählergemeinschaft"), `${label}: expected Wählergemeinschaft in end labels (${m.names})`);
	assert.ok(m.names.includes("FREIE WÄHLER"), `${label}: expected FREIE WÄHLER in end labels (${m.names})`);
	assert.ok(m.sw <= m.cw, `${label}: page overflows horizontally (${m.sw} > ${m.cw})`);
	assert.deepEqual(m.escaped, [], `${label}: end-label text range escaped card: ${JSON.stringify(m.escaped)}`);
	assert.deepEqual(m.overlaps, [], `${label}: wrapped end labels overlap neighbours: ${JSON.stringify(m.overlaps)}`);
}

test("round4 M1: Wählergemeinschaft and FREIE WÄHLER stay inside card without overflow or overlap at 320, 360, 390 px and in print", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	const routes = ["/", "/verlauf/bundestag/", "/ort/oberdorf/"];

	for (const width of [320, 360, 390]) {
		await browser.setViewport(width, 900);
		for (const route of routes) {
			await measureEndLabels(route, `${route} @ ${width}px`);
		}
	}

	await browser.setViewport(720, 900);
	await browser.send("Emulation.setEmulatedMedia", { media: "print" });
	try {
		for (const route of routes) {
			await measureEndLabels(route, `${route} (print)`);
		}
	} finally {
		await browser.send("Emulation.setEmulatedMedia", { media: "" });
	}
});

test("round5 M1: all-caps PIRATEN (7 chars) and BÜNDNIS 90 (10 chars) stay on one line with zero overlap at 480, 768, 1280 px", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpDir = await mkdtemp(path.join(astroCache, "test-r5-m1-"));
	const apiDir = path.join(tmpDir, "api");
	const outDir = path.join(tmpDir, "dist");
	let sServer = null;
	let sBrowser = null;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpDir, "instance.toml"));

		// Set PIRATEN as the longest active name on /verlauf/bundestag/ right below another active party.
		const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const fed = JSON.parse(await readFile(fedPath, "utf8"));
		for (const s of fed.series.filter((x) => x.contest === "second_vote" && !x.folded)) {
			if (s.party.key === "die-linke") {
				s.party.short_name = "PIRATEN";
				s.party.name = "PIRATEN";
			}
		}
		await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

		// Set BÜNDNIS 90 (10 chars) as the longest active name on /ort/oberdorf/ right below another active party.
		const placePath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		const placeFed = place.kinds.find((k) => k.kind === "federal");
		for (const s of (placeFed?.series ?? []).filter((x) => x.contest === "second_vote" && !x.folded)) {
			if (s.party.key === "die-linke") {
				s.party.short_name = "BÜNDNIS 90";
				s.party.name = "BÜNDNIS 90";
			}
		}
		await writeFile(placePath, JSON.stringify(place, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `round5 M1 build failed:\n${res.stdout}\n${res.stderr}`);
		sServer = await startStaticServer(outDir);
		sBrowser = await launchCdpBrowser(chromeBin);

		for (const [route, targetName] of [
			["/verlauf/bundestag/", "PIRATEN"],
			["/ort/oberdorf/", "BÜNDNIS 90"],
		]) {
			for (const width of [480, 768, 1280]) {
				await sBrowser.setViewport(width, 900);
				await sBrowser.goto(`${sServer.origin}${route}`);
				const check = await sBrowser.eval(`((targetName) => {
					const root = document.querySelector("[data-years-picture]");
					const cardRect = (root.closest(".chart-card") ?? root).getBoundingClientRect();
					const ends = [...root.querySelectorAll(".yp-end")]
						.filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== "none")
						.map((el) => {
							const range = document.createRange();
							range.selectNodeContents(el);
							const rr = range.getBoundingClientRect();
							const br = el.getBoundingClientRect();
							const lines = new Set(
								[...range.getClientRects()].filter((r) => r.width > 0.5).map((r) => Math.round(r.top / 4)),
							).size;
							return {
								text: el.textContent.trim(),
								lines,
								rangeRight: Math.round(rr.right * 10) / 10,
								box: { top: br.top, bottom: br.bottom, left: br.left, right: br.right },
							};
						});
					const overlaps = [];
					for (let i = 0; i < ends.length; i++) {
						for (let j = i + 1; j < ends.length; j++) {
							const a = ends[i].box;
							const b = ends[j].box;
							if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 && Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 1) {
								overlaps.push([ends[i].text, ends[j].text]);
							}
						}
					}
					return {
						target: ends.find((e) => e.text === targetName) ?? null,
						escaped: ends.filter((e) => e.rangeRight > cardRect.right + 1).map((e) => e.text),
						overlaps,
					};
				})(${JSON.stringify(targetName)})`);
				assert.ok(check.target, `M1 ${route} @ ${width}px: ${targetName} not found`);
				assert.equal(
					check.target.lines,
					1,
					`M1 ${route} @ ${width}px: ${targetName} must stay on 1 line, wrapped onto ${check.target.lines}`,
				);
				assert.deepEqual(check.escaped, [], `M1 ${route} @ ${width}px: label escaped card`);
				assert.deepEqual(check.overlaps, [], `M1 ${route} @ ${width}px: end labels overlap`);
			}
		}
	} finally {
		await sBrowser?.close();
		await sServer?.close();
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("round5 L2: two very long neighbouring names do not overlap at 600 px and 960 px with 200% text", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpDir = await mkdtemp(path.join(astroCache, "test-r5-l2-"));
	const apiDir = path.join(tmpDir, "api");
	const outDir = path.join(tmpDir, "dist");
	let sServer = null;
	let sBrowser = null;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpDir, "instance.toml"));

		const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const fed = JSON.parse(await readFile(fedPath, "utf8"));
		const active = fed.series.filter(
			(x) => x.contest === "second_vote" && !x.folded && x.latest_presence !== "ended_or_absent",
		);
		// Put two very long names on two close neighbouring lines.
		const byLastShare = [...active].sort((a, b) => {
			const av = [...a.points].reverse().find((p) => p.share_percent !== null)?.share_percent ?? 0;
			const bv = [...b.points].reverse().find((p) => p.share_percent !== null)?.share_percent ?? 0;
			return bv - av;
		});
		if (byLastShare[2]) {
			byLastShare[2].party.short_name = "Alternative Wählergemeinschaft";
			byLastShare[2].party.name = "Alternative Wählergemeinschaft";
		}
		if (byLastShare[3]) {
			byLastShare[3].party.short_name = "Unabhängige Wählergemeinschaft";
			byLastShare[3].party.name = "Unabhängige Wählergemeinschaft";
		}
		await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `round5 L2 build failed:\n${res.stdout}\n${res.stderr}`);
		sServer = await startStaticServer(outDir);
		sBrowser = await launchCdpBrowser(chromeBin);

		for (const width of [600, 960]) {
			await sBrowser.setViewport(width, 1200);
			await sBrowser.goto(`${sServer.origin}/verlauf/bundestag/`);
			for (const fontScale of ["100%", "200%"]) {
				const check = await sBrowser.eval(`((fontScale) => {
					document.documentElement.style.fontSize = fontScale;
					const root = document.querySelector("[data-years-picture]");
					const cardRect = (root.closest(".chart-card") ?? root).getBoundingClientRect();
					const ends = [...root.querySelectorAll(".yp-end")]
						.filter((el) => el.getClientRects().length > 0 && getComputedStyle(el).display !== "none")
						.map((el) => {
							const range = document.createRange();
							range.selectNodeContents(el);
							const rr = range.getBoundingClientRect();
							const br = el.getBoundingClientRect();
							return {
								text: el.textContent.trim(),
								rangeRight: Math.round(rr.right * 10) / 10,
								box: { top: br.top, bottom: br.bottom, left: br.left, right: br.right },
							};
						});
					const overlaps = [];
					for (let i = 0; i < ends.length; i++) {
						for (let j = i + 1; j < ends.length; j++) {
							const a = ends[i].box;
							const b = ends[j].box;
							const dy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
							const dx = Math.min(a.right, b.right) - Math.max(a.left, b.left);
							if (dx > 1 && dy > 1) {
								overlaps.push({ pair: [ends[i].text, ends[j].text], dy: Math.round(dy * 10) / 10 });
							}
						}
					}
					return {
						names: ends.map((e) => e.text),
						escaped: ends.filter((e) => e.rangeRight > cardRect.right + 1).map((e) => e.text),
						overlaps,
					};
				})(${JSON.stringify(fontScale)})`);
				assert.ok(
					check.names.includes("Alternative Wählergemeinschaft") &&
						check.names.includes("Unabhängige Wählergemeinschaft"),
					`L2 @ ${width}px/${fontScale}: expected both long names (${check.names})`,
				);
				assert.deepEqual(check.escaped, [], `L2 @ ${width}px/${fontScale}: label escaped card`);
				assert.deepEqual(
					check.overlaps,
					[],
					`L2 @ ${width}px/${fontScale}: wrapped four-line labels overlap: ${JSON.stringify(check.overlaps)}`,
				);
			}
		}
	} finally {
		await sBrowser?.close();
		await sServer?.close();
		await rm(tmpDir, { recursive: true, force: true });
	}
});
