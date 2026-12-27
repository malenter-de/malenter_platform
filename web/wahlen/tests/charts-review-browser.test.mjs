// Headless Chromium regression tests reproducing review_1 findings before fixing:
// - H1: Phone (375 px) with > 6 unfolded parties: votes switch & 7th party focus

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer, withoutScript } from "./helpers/chrome.mjs";

const distDir = ensureFixtureDist();
let server;
let browser;

before(async () => {
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(findHeadlessChrome());
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("H1: phone (375 px) with 7 unfolded parties keeps votes unit across all charts and reveals 7th party on focus", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-h1-seven-parties-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let sevenServer;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const histPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		const seventh = hist.series.find((s) => s.contest === "second_vote" && s.party.key === "bsw");
		assert.ok(seventh, "Expected BSW in federal history fixture");
		seventh.folded = false;
		await writeFile(histPath, JSON.stringify(hist), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `7-party build failed:\n${res.stderr}`);
		sevenServer = await startStaticServer(outDir);

		await browser.setViewport(375, 900);
		await browser.goto(`${sevenServer.origin}/verlauf/bundestag/`);

		const result = await browser.eval(`(() => {
			const scope = document.querySelector("[data-chart-scope]");
			scope.querySelector('[data-chart-unit-btn="votes"]').click();

			// Every visible or expandable narrow unfolded chart must have unit "Stimmen" (no "%" fold left outside).
			const visibleSvgs = [
				...scope.querySelectorAll("[data-line-chart] svg.chart-svg-narrow, [data-line-chart] svg.chart-svg-narrow-extra"),
			].filter((svg) => {
				if (svg.closest("[hidden]") || svg.closest(".folded-box")) return false;
				return getComputedStyle(svg).display !== "none" || Boolean(svg.closest("details[data-narrow-extra-series]"));
			});
			const units = visibleSvgs.map((svg) => svg.querySelector(".axis-unit")?.textContent?.trim() ?? "");

			const votesPanel = scope.querySelector('[data-chart-unit-panel="votes"]');
			const votesNarrowParties = [
				...votesPanel.querySelectorAll(".chart-svg-narrow [data-series-party], .chart-svg-narrow-extra [data-series-party]"),
			].map((el) => el.getAttribute("data-series-party"));

			// Click 7th party chip (bsw) and assert its highlighted line is actually visible on screen.
			scope.querySelector('[data-chart-party-btn="bsw"]').click();
			const bswLines = [...votesPanel.querySelectorAll('[data-series-party="bsw"].is-highlighted')].filter((el) => {
				const r = el.getBoundingClientRect();
				return r.width > 0 && r.height > 0;
			});
			return { units, votesNarrowParties, bswVisibleCount: bswLines.length };
		})()`);

		assert.ok(result.units.length > 0, "Expected at least one chart SVG in votes mode");
		assert.ok(
			result.units.every((u) => u === "Stimmen"),
			`Every showable chart in votes mode must have unit "Stimmen", got: ${JSON.stringify(result.units)}`,
		);
		assert.equal(
			new Set(result.votesNarrowParties).size,
			7,
			`Expected all 7 unfolded parties in votes narrow chart(s), got ${result.votesNarrowParties.length}`,
		);
		assert.ok(result.bswVisibleCount >= 1, "Clicking the 7th party chip must reveal its highlighted line on phone");
	} finally {
		if (sevenServer) await sevenServer.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("H2: year targets never overlap (verified by elementFromPoint) and 44px steppers are advertised in hint", async () => {
	await browser.setViewport(320, 900);
	await browser.goto(`${server.origin}/wahlbeteiligung/`);

	const check = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const svg = scope.querySelector("svg.chart-svg-narrow");
		svg.scrollIntoView({ block: "center" });
		const targets = [...svg.querySelectorAll("[data-chart-year-target]")];
		const rects = targets.map((g) => {
			const key = g.getAttribute("data-chart-year-target");
			const r = g.querySelector("rect").getBoundingClientRect();
			return { key, left: r.left, right: r.right, top: r.top, bottom: r.bottom, w: r.width, h: r.height };
		});
		const overlaps = [];
		for (let i = 1; i < rects.length; i++) {
			if (rects[i - 1].right > rects[i].left + 0.5) {
				overlaps.push([rects[i - 1].key, rects[i].key, rects[i - 1].right - rects[i].left]);
			}
		}
		// Verify real elementFromPoint at each target's center hits that exact target (never stolen by a neighbour).
		const missedHits = [];
		for (const r of rects) {
			const cx = (r.left + r.right) / 2;
			const cy = (r.top + r.bottom) / 2;
			const hit = document.elementFromPoint(cx, cy)?.closest("[data-chart-year-target]");
			const hitKey = hit?.getAttribute("data-chart-year-target") ?? null;
			if (hitKey !== r.key) missedHits.push({ expected: r.key, got: hitKey });
		}
		const prevBox = scope.querySelector("[data-chart-step='prev']").getBoundingClientRect();
		const nextBox = scope.querySelector("[data-chart-step='next']").getBoundingClientRect();
		const hintText = scope.querySelector(".chart-hint")?.textContent?.trim() ?? "";
		return {
			count: rects.length,
			overlaps,
			missedHits,
			prevSize: [Math.round(prevBox.width), Math.round(prevBox.height)],
			nextSize: [Math.round(nextBox.width), Math.round(nextBox.height)],
			hintText,
		};
	})()`);

	assert.ok(check.count >= 3);
	assert.deepEqual(check.overlaps, [], `H2: Year target rects must not overlap: ${JSON.stringify(check.overlaps)}`);
	assert.deepEqual(
		check.missedHits,
		[],
		`H2: Every year target must be directly reachable by elementFromPoint: ${JSON.stringify(check.missedHits)}`,
	);
	assert.ok(check.prevSize[0] >= 44 && check.prevSize[1] >= 44, `Prev stepper must be >= 44x44: ${check.prevSize}`);
	assert.ok(check.nextSize[0] >= 44 && check.nextSize[1] >= 44, `Next stepper must be >= 44x44: ${check.nextSize}`);
	assert.match(check.hintText, /‹.*›/, "Chart hint must tell readers about the ‹ / › steppers");
});

test("M1 & L6: place page has folded changes table + CSV usable without JS and shows reasons visibly (not title-only)", async () => {
	// Read oberdorf's actual comparison.votes from the fixture so the test checks every real figure.
	const b25 = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json"), "utf8"),
	);
	const oberdorfOpts =
		b25.places.find((p) => p.slug === "oberdorf")?.contests.find((c) => c.kind === "second_vote")?.options ?? [];
	const expectedVoteChanges = oberdorfOpts
		.map((o) => o.comparison?.votes)
		.filter((v) => typeof v === "number")
		.map((v) => (v > 0 ? `+${v}` : v < 0 ? `−${Math.abs(v)}` : "0"));
	assert.ok(expectedVoteChanges.length >= 4, "Fixture oberdorf must have numeric comparison.votes");

	await withoutScript(browser, async (page) => {
		await page.setViewport(390, 900);
		await page.goto(`${server.origin}/ort/oberdorf/`);
		const placeRes = await page.eval(`(() => {
			const fold = document.querySelector("[data-history-changes-table]");
			if (!fold) return { exists: false };
			fold.querySelector("summary").click();
			const csvHref = fold.querySelector("a[data-history-changes-csv]")?.getAttribute("href") ?? "";
			const tableText = fold.textContent ?? "";
			const reasonsText = fold.querySelector("[data-changes-reasons]")?.textContent?.trim() ?? "";
			return { exists: true, open: fold.open, csvOk: csvHref.startsWith("data:text/csv;charset=utf-8,"), tableText, reasonsText };
		})()`);
		assert.equal(placeRes.exists, true, "M1: /ort/oberdorf/ must include folded election-to-election changes table");
		assert.equal(placeRes.open, true, "M1: place changes table must open without script");
		assert.equal(placeRes.csvOk, true, "M1: place changes table must include CSV download");
		for (const val of expectedVoteChanges) {
			assert.ok(
				placeRes.tableText.includes(val),
				`M1: Without script, place comparison.votes "${val}" must appear in visible changes table text`,
			);
		}
		assert.ok(
			placeRes.reasonsText.length > 10,
			"L6: Place changes table must render missing-comparison reasons visibly (not title-only)",
		);
	});

	// L6 also checked on /verlauf/bundestag/ including folded parties (e.g. BSW).
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const histReasons = await browser.eval(`(() => {
		const fold = document.querySelector("[data-history-changes-table]");
		fold.querySelector("summary").click();
		return fold.querySelector("[data-changes-reasons]")?.textContent?.trim() ?? "";
	})()`);
	assert.ok(
		histReasons.length > 10,
		`L6: History changes table must show uncompared reasons visibly below the table, got "${histReasons}"`,
	);
});

test("M2: Gains & Losses bar values and missing statuses reach the browser accessibility tree", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const ax = await browser.send("Accessibility.getFullAXTree");
	const glImages = (ax.nodes ?? []).filter(
		(n) =>
			(n.role?.value === "image" || n.role?.value === "img") &&
			typeof n.name?.value === "string" &&
			n.name.value.includes("Gewinne und Verluste"),
	);
	assert.ok(glImages.length >= 4, `Expected >= 4 Gains & Losses img nodes in AX tree, got ${glImages.length}`);
	const cduNode = glImages.find((n) => n.name.value.startsWith("CDU:"));
	assert.ok(cduNode, "Expected CDU Gains & Losses img node in AX tree");
	const combined = `${cduNode.name?.value ?? ""} ${cduNode.description?.value ?? ""}`;
	assert.match(combined, /2025/, `M2: CDU AX name/description must include bar year 2025, got: "${combined}"`);
	assert.match(combined, /\+3,0/, `M2: CDU AX name/description must include bar value +3,0, got: "${combined}"`);
});

test("L1: Gains & Losses SVG text renders at >= 11 px across 320, 390, 768, and 1280 px", async () => {
	for (const width of [320, 390, 768, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/verlauf/bundestag/`);
		const minFont = await browser.eval(`(() => {
			let minPx = Infinity;
			let offender = null;
			for (const svg of document.querySelectorAll('[data-gl-unit-panel="pp"] svg.gl-svg')) {
				const vb = svg.viewBox.baseVal;
				const rect = svg.getBoundingClientRect();
				if (rect.width <= 0 || vb.width <= 0) continue;
				const scale = rect.width / vb.width;
				for (const t of svg.querySelectorAll("text")) {
					if (t.classList.contains("gl-absent-dot") || getComputedStyle(t).display === "none") continue;
					const px = parseFloat(getComputedStyle(t).fontSize) * scale;
					if (px < minPx) {
						minPx = px;
						offender = { text: t.textContent.trim(), cls: t.getAttribute("class"), px: Number(px.toFixed(2)) };
					}
				}
			}
			return { minPx: Number(minPx.toFixed(2)), offender };
		})()`);
		assert.ok(
			minFont.minPx >= 11,
			`L1: Gains & Losses text at ${width}px rendered at ${minFont.minPx}px (< 11px): ${JSON.stringify(minFont.offender)}`,
		);
	}
});

test("L2, L3, L4: mouse leave restores clicked year, readout names wrap without ellipsis, and stepper preserves focus", async () => {
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);

	// L2: click 2017, hover over 2025 while moving toward readout link, then pointerleave SVG -> restores 2017.
	const afterLeave = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const svg = scope.querySelector('[data-chart-unit-panel="share"] .chart-svg-wide');
		svg.querySelector('[data-chart-year-target="bundestagswahl-2017"]').dispatchEvent(new MouseEvent("click", { bubbles: true }));
		svg.querySelector('[data-chart-year-target="bundestagswahl-2025"]').dispatchEvent(new PointerEvent("pointerenter", { bubbles: true, pointerType: "mouse" }));
		const previewKey = scope.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		svg.dispatchEvent(new PointerEvent("pointerleave", { bubbles: false, pointerType: "mouse" }));
		const restoredKey = scope.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
		const linkHref = scope.querySelector("[data-chart-readout].is-active a.readout-link")?.getAttribute("href") ?? "";
		return { previewKey, restoredKey, linkHref };
	})()`);
	assert.equal(afterLeave.previewKey, "bundestagswahl-2025", "Mouse hover previews hovered year");
	assert.equal(afterLeave.restoredKey, "bundestagswahl-2017", "L2: Pointer leave restores clicked year");
	assert.match(afterLeave.linkHref, /bundestagswahl-2017/, "L2: Readout link still targets clicked election");

	// L4: focus prev step button and step all the way to earliest election -> focus stays on sibling step button, not BODY.
	const focusAfterDisable = await browser.eval(`(() => {
		const scope = document.querySelector("[data-chart-scope]");
		const nextBtn = scope.querySelector("[data-chart-step='next']");
		const prevBtn = scope.querySelector("[data-chart-step='prev']");
		// Ensure we start at latest (2025), then focus prev and step to first (2017).
		while (!nextBtn.disabled) nextBtn.click();
		prevBtn.focus();
		while (!prevBtn.disabled) prevBtn.click();
		return {
			prevDisabled: prevBtn.disabled,
			activeTag: document.activeElement?.tagName,
			activeStep: document.activeElement?.getAttribute("data-chart-step") ?? null,
		};
	})()`);
	assert.equal(focusAfterDisable.prevDisabled, true);
	assert.notEqual(
		focusAfterDisable.activeTag,
		"BODY",
		"L4: Keyboard focus must not fall to BODY when step button disables",
	);
	assert.equal(focusAfterDisable.activeStep, "next", "L4: Focus should move to the enabled sibling step button");

	// L3: readout party names wrap instead of clipping with text-overflow: ellipsis.
	await browser.setViewport(768, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	const nameWrap = await browser.eval(`(() => {
		const names = [...document.querySelectorAll("[data-chart-readout].is-active .readout-name")];
		return names.map((el) => ({
			text: el.textContent.trim(),
			textOverflow: getComputedStyle(el).textOverflow,
			whiteSpace: getComputedStyle(el).whiteSpace,
			clipped: el.scrollWidth > el.clientWidth + 1,
		}));
	})()`);
	assert.ok(nameWrap.length >= 4);
	for (const item of nameWrap) {
		assert.notEqual(item.textOverflow, "ellipsis", `L3: Readout party name "${item.text}" must not clip with ellipsis`);
		assert.equal(item.clipped, false, `L3: Readout party name "${item.text}" must not clip horizontally`);
	}
});
