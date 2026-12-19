// Verification tests for hh-web-colours (Requirements 1–10):
// - Req 1: areaSlot(node) and nodeColour(index, nodeId, rank) in src/lib/colours.ts;
//          no other file computes a slot; same node id returns the same slot across
//          every year and both bases of the fixture.
// - Req 2: src/styles/chart-colours.css is the only file under src/ (outside styles/arbo/)
//          containing --arbo-chart- and defines all required tokens, slots, shades, textures.
// - Req 3: ring, list swatch and bar of top-level nodes carry slot-<code>; across all
//          year roots, /plan/ roots, start page and both languages (including rank swaps),
//          every area label maps to a single slot class.
// - Req 4: children of an area use the area's slot + shade by rank; every shade meets >= 3:1
//          against --ground (and --surface) in both themes and adjacent shades differ by >= 8
//          OKLCH lightness points; highlighted outer arc uses the area's base colour.
// - Req 5: flow picture uses --hh-income, --hh-whole middle bar, area slots for task bands
//          matching each node's ring segment on the page, --hh-whole for by-kind expense
//          bands, and the required legend texts.
// - Req 6: year chart & sparklines use --hh-whole on roots and the area's slot below root
//          and per row in "Die Teile über die Jahre"; unit chart uses unit's area slot for
//          expenses and --hh-income for income.
// - Req 7: every chart uses the shared .is-actual, .is-plan, and (where planning columns
//          appear, i.e. UnitColumnsChart) .is-planning classes and legend texts from one
//          catalogue entry; no hatch pattern id in UnitColumnsChart; hatching only in
//          flow shortfall/surplus bands.
// - Req 8: "Nach Amt" uses a 5-step neutral slate ramp, never slots 1–8; dark-theme
//          --hh-corrected differs from every slot by >= 15 L or >= 60° hue (and >= 4.5:1 text).
// - Req 9: docs/ideas/haushalt-portal.md documents rules 1–7 and the 2 % segment rule.
// - Req 10: individual segment only if among first 7 AND >= 2 %, rest "Übrige (n)" with n >= 2,
//           list unchanged, bars carry the same slot class as the ring segment of the same node.

import assert from "node:assert/strict";
import { execFile, spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { countIndividualSegments, groupLevelChildren, indexLensTree, resolveYearContext } from "../src/lib/budget.ts";
import { areaSlot, nodeColour, SHADE_STEPS } from "../src/lib/colours.ts";
import { findHeadlessChrome } from "./helpers/chrome.mjs";

const execFileAsync = promisify(execFile);
const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const srcDir = path.join(pkgRoot, "src");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
}

function routeToDistFile(distDir, routePath) {
	const trimmed = routePath.replace(/^\/+|\/+$/g, "");
	return trimmed === "" ? path.join(distDir, "index.html") : path.join(distDir, trimmed, "index.html");
}

async function collectFiles(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			out.push(...(await collectFiles(full)));
		} else if (entry.isFile()) {
			out.push(full);
		}
	}
	return out.sort();
}

function oklchToOklab(L, C, hDeg) {
	const rad = (hDeg * Math.PI) / 180;
	return [L, C * Math.cos(rad), C * Math.sin(rad)];
}

function oklabToOklch(L, a, b) {
	const C = Math.hypot(a, b);
	let h = (Math.atan2(b, a) * 180) / Math.PI;
	if (h < 0) h += 360;
	return { L, C, h };
}

function oklchToLinearRgbRaw(L, C, hDeg) {
	const [l0, a, b] = oklchToOklab(L, C, hDeg);
	const l_ = l0 + 0.3963377774 * a + 0.2158037573 * b;
	const m_ = l0 - 0.1055613458 * a - 0.0638541728 * b;
	const s_ = l0 - 0.0894841775 * a - 1.291485548 * b;
	const l = l_ ** 3;
	const m = m_ ** 3;
	const s = s_ ** 3;
	return [
		+4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
		-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
		-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
	];
}

function gamutMapOklchToLinearRgb(L, C, hDeg) {
	const inGamut = (rgb) => rgb.every((v) => v >= -1e-6 && v <= 1 + 1e-6);
	const raw = oklchToLinearRgbRaw(L, C, hDeg);
	if (inGamut(raw)) return raw.map((v) => Math.min(1, Math.max(0, v)));
	let lo = 0;
	let hi = C;
	for (let i = 0; i < 32; i++) {
		const mid = (lo + hi) / 2;
		if (inGamut(oklchToLinearRgbRaw(L, mid, hDeg))) lo = mid;
		else hi = mid;
	}
	return oklchToLinearRgbRaw(L, lo, hDeg).map((v) => Math.min(1, Math.max(0, v)));
}

function relativeLuminance([r, g, b]) {
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function srgbByteToLinear(u8) {
	const c = u8 / 255;
	return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function srgbBytesToLinearRgb([r, g, b]) {
	return [srgbByteToLinear(r), srgbByteToLinear(g), srgbByteToLinear(b)];
}

function linearRgbToOklab([r, g, b]) {
	const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b);
	const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b);
	const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b);
	return [
		0.2104542553 * l + 0.793617785 * m - 0.0040720468 * s,
		1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s,
		0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s,
	];
}

function oklabDistance(a, b) {
	return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2]);
}

function linearRgbToOklch(rgb) {
	const [L, a, bLab] = linearRgbToOklab(rgb);
	const out = oklabToOklch(L, a, bLab);
	return { L: out.L * 100, C: out.C, h: out.h };
}

function contrastRatio(rgb1, rgb2) {
	const l1 = relativeLuminance(rgb1);
	const l2 = relativeLuminance(rgb2);
	return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
}

function hueDiff(a, b) {
	const d = Math.abs(a - b) % 360;
	return d > 180 ? 360 - d : d;
}

function parseOklchMap(cssBlock) {
	const map = new Map();
	for (const m of cssBlock.matchAll(/(--[a-z0-9-]+)\s*:\s*oklch\(\s*([\d.]+)%\s+([\d.]+)\s+([\d.]+)\s*\)/gi)) {
		map.set(m[1], {
			L: Number.parseFloat(m[2]),
			C: Number.parseFloat(m[3]),
			h: Number.parseFloat(m[4]),
		});
	}
	return map;
}

function extractSlotAndShade(classList) {
	const slot = classList.match(/\bslot-([a-z0-9]+)\b/)?.[1] ?? null;
	const shade = classList.match(/\bshade-([1-5])\b/)?.[1] ?? null;
	return { slot, shade };
}

function extractRingAndBarClasses(html) {
	// Collect ring segments keyed by data-seg
	const ringBySeg = new Map();
	for (const m of html.matchAll(
		/<(?:a|g)\b[^>]*\bdata-ring-segment="([^"]+)"[^>]*>[\s\S]*?<title\b[^>]*>([\s\S]*?)<\/title>[\s\S]*?<path\b[^>]*\bclass="([^"]*)"/gi,
	)) {
		const segKey = m[1];
		const titleLabel = m[2].split(":")[0].replace(/\s+/g, " ").trim();
		ringBySeg.set(segKey, { label: titleLabel, ...extractSlotAndShade(m[3]) });
	}

	// Collect bar rows keyed by <li data-seg="...">
	const rows = [];
	for (const m of html.matchAll(/<li\b[^>]*\bdata-seg="([^"]+)"[^>]*>([\s\S]*?)<\/li>/gi)) {
		const segKey = m[1];
		const body = m[2];
		const rowClass = body.match(/<div\b[^>]*\bclass="([^"]*bar-row[^"]*)"/i)?.[1] ?? "";
		const markClass = body.match(/<span\b[^>]*\bclass="([^"]*bar-mark[^"]*)"/i)?.[1] ?? "";
		const fillClass = body.match(/<rect\b[^>]*\bclass="([^"]*bar-fill-share[^"]*)"/i)?.[1] ?? "";
		const scaledFillClass = body.match(/<rect\b[^>]*\bclass="([^"]*bar-fill-scaled[^"]*)"/i)?.[1] ?? "";
		const labelRaw =
			body.match(/<(?:a|span)\b[^>]*\bclass="(?:bar-link|bar-name)[^"]*"[^>]*>([\s\S]*?)<\/(?:a|span)>/i)?.[1] ?? "";
		const label = labelRaw
			.replace(/<[^>]+>/g, "")
			.replace(/\s+/g, " ")
			.trim();
		rows.push({
			segKey,
			label,
			row: extractSlotAndShade(rowClass),
			mark: markClass ? extractSlotAndShade(markClass) : null,
			fill: fillClass ? extractSlotAndShade(fillClass) : null,
			scaledFill: scaledFillClass ? extractSlotAndShade(scaledFillClass) : null,
		});
	}

	return { ringBySeg, rows };
}

test("Req 1: areaSlot and nodeColour assign stable area slots across all fixture years and bases, and no other file computes a slot", async () => {
	for (const code of ["1", "2", "3", "4", "5", "6", "7"]) {
		assert.equal(areaSlot({ code }), code);
	}
	for (const code of [null, "", "8", "1.1", "2.1.1", "area-1"]) {
		assert.equal(areaSlot({ code }), "unassigned");
	}
	assert.equal(areaSlot(null), "unassigned");
	assert.equal(areaSlot(undefined), "unassigned");

	const budget = JSON.parse(await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000.json"), "utf8"));
	const plansByYear = new Map();
	for (const plan of budget.plans) {
		const task = JSON.parse(
			await readFile(
				path.join(fixtureApiRoot, `v1/budget/999990000000/plans/${plan.plan_year}/lenses/task.json`),
				"utf8",
			),
		);
		const dept = JSON.parse(
			await readFile(
				path.join(fixtureApiRoot, `v1/budget/999990000000/plans/${plan.plan_year}/lenses/department.json`),
				"utf8",
			),
		);
		plansByYear.set(plan.plan_year, { task: indexLensTree(task), dept: indexLensTree(dept) });
	}

	// Across every navigable year and both views (default & plan), the same node id returns the exact same slot.
	const slotsByNodeId = new Map();
	for (const fy of budget.years.filter((y) => y.status === "actual" || y.status === "plan")) {
		const views = fy.planned ? ["default", "plan"] : ["default"];
		for (const view of views) {
			const ctx = resolveYearContext(budget, fy.fiscal_year, view);
			const taskIdx = plansByYear.get(ctx.source.plan_year).task;
			for (const node of taskIdx.byId.values()) {
				const cBase = nodeColour(taskIdx, node.id);
				const cRanked = nodeColour(taskIdx, node.id, 3);
				assert.equal(cBase.slot, cRanked.slot, `slot for ${node.id} must not depend on rank`);
				const set = slotsByNodeId.get(node.id) ?? new Set();
				set.add(cBase.slot);
				slotsByNodeId.set(node.id, set);
			}
		}
	}

	assert.ok(slotsByNodeId.size >= 8, "Expected fixture nodes across years");
	for (const [nodeId, set] of slotsByNodeId) {
		assert.equal(set.size, 1, `node ${nodeId} must have exactly one slot across all years/bases, got ${[...set]}`);
	}
	assert.deepEqual([...slotsByNodeId.get("root")], ["neutral"]);
	assert.deepEqual([...slotsByNodeId.get("area-1")], ["1"]);
	assert.deepEqual([...slotsByNodeId.get("group-1-1")], ["1"]);
	assert.deepEqual([...slotsByNodeId.get("unit-produktbudget-11101")], ["1"]);
	assert.deepEqual([...slotsByNodeId.get("area-2")], ["2"]);
	assert.deepEqual([...slotsByNodeId.get("group-2-1")], ["2"]);
	assert.deepEqual([...slotsByNodeId.get("unit-produktbudget-21101")], ["2"]);
	assert.deepEqual([...slotsByNodeId.get("unassigned")], ["unassigned"]);

	// Department lens never returns slots 1..8.
	const deptIdx = plansByYear.get(2026).dept;
	for (const node of deptIdx.byId.values()) {
		const c = nodeColour(deptIdx, node.id, 0);
		assert.equal(c.slot, "neutral", `department node ${node.id} must use neutral slot`);
		assert.equal(c.shade, 1);
	}

	// Source invariant (Req 1 & Review 2 F2): no file under src/ outside src/lib/colours.ts
	// (and src/styles/chart-colours.css) may compute, index, or hard-code numeric chart slots.
	const srcFiles = await collectFiles(srcDir);
	const coloursFile = path.join(srcDir, "lib/colours.ts");
	const chartColoursFile = path.join(srcDir, "styles/chart-colours.css");
	const allowedSlotInterpolation =
		/^[a-zA-Z0-9_.]*(?:colorSlot|expensesColorSlot)(?:\s*\?\?\s*["'](?:neutral|other)["'])?$/;
	for (const filePath of srcFiles) {
		if (filePath === coloursFile || filePath === chartColoursFile) continue;
		if (!/\.(ts|js|mjs|astro|svelte|css)$/.test(filePath)) continue;
		const content = await readFile(filePath, "utf8");
		const rel = path.relative(pkgRoot, filePath);
		assert.doesNotMatch(content, /\b(?:CHART_SLOTS|AREA_SLOTS)\s*\[/, `${rel} must not index slot arrays directly`);
		assert.doesNotMatch(content, /\bfunction\s+(?:areaSlot|nodeColour)\b/, `${rel} must not redefine slot functions`);
		assert.doesNotMatch(content, /\bslot-[1-8]\b/, `${rel} must not hard-code a numeric slot class`);
		assert.doesNotMatch(
			content,
			/\bcolorSlot\s*[:=]\s*["'][1-8]["']/,
			`${rel} must not hard-code a numeric colorSlot literal`,
		);
		for (const m of content.matchAll(/slot-\$\{([^}]+)\}/g)) {
			const expr = m[1].trim();
			assert.match(
				expr,
				allowedSlotInterpolation,
				`${rel} interpolates slot-\${${expr}} from something other than a colour-slot field`,
			);
		}
	}
});

test("Req 2: chart-colours.css is the sole file under src/ (outside styles/arbo/) referencing --arbo-chart- and defines every required token and class", async () => {
	const arboDir = path.join(srcDir, "styles/arbo");
	const chartColoursPath = path.join(srcDir, "styles/chart-colours.css");
	const files = await collectFiles(srcDir);
	const matches = [];
	for (const filePath of files) {
		if (filePath.startsWith(`${arboDir}${path.sep}`)) continue;
		const content = await readFile(filePath, "utf8");
		if (content.includes("--arbo-chart-")) {
			matches.push(path.relative(pkgRoot, filePath));
		}
	}
	assert.deepEqual(matches, ["src/styles/chart-colours.css"]);

	const css = await readFile(chartColoursPath, "utf8");
	for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other", "unassigned", "neutral"]) {
		assert.match(css, new RegExp(`\\.slot-${slot}\\b`), `missing .slot-${slot}`);
	}
	for (const step of SHADE_STEPS) {
		assert.match(css, new RegExp(`\\.shade-${step}\\b`), `missing .shade-${step}`);
	}
	assert.match(css, /--hh-income\s*:\s*var\(--arbo-chart-8\)/);
	assert.match(css, /--hh-whole\s*:\s*var\(--arbo-cat-slate\)/);
	assert.match(css, /--hh-unassigned\s*:\s*oklch\(/);
	assert.match(css, /--hh-held-back\s*:\s*var\(--arbo-warning-text\)/);
	assert.match(css, /--hh-corrected\s*:/);
	for (const cls of ["is-actual", "is-plan", "is-planning"]) {
		assert.match(css, new RegExp(`\\.${cls}\\b`), `missing .${cls}`);
	}
});

test("Req 4, Req 8 & hh-web-colours-2 Req 1–4 (colour math): all slot pairs >= ΔE_OK 0.10, area 6 vs income >= 0.12 & distinct hue, light shade-1 >= 32% L, >= 8 L spacing, --hh-other >= 8 L from all shades, dark --hh-corrected separation", async () => {
	const tokensCss = await readFile(path.join(srcDir, "styles/arbo/tokens.css"), "utf8");
	const chartCss = await readFile(path.join(srcDir, "styles/chart-colours.css"), "utf8");

	const lightIdx = tokensCss.indexOf('[data-theme$="light"]');
	const mediaDarkIdx = tokensCss.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = tokensCss.indexOf('[data-theme$="dark"]');
	const sharedIdx = tokensCss.indexOf("[data-theme] {");
	const lightTok = parseOklchMap(tokensCss.slice(lightIdx, mediaDarkIdx));
	const darkTok = parseOklchMap(tokensCss.slice(darkIdx, sharedIdx));

	const darkChartIdx = chartCss.indexOf('[data-theme$="dark"]');
	assert.ok(darkChartIdx > 0, "chart-colours.css must define a [data-theme$='dark'] block");
	const lightChartBlock = chartCss.slice(0, darkChartIdx);
	const darkChartBlock = chartCss.slice(darkChartIdx, chartCss.indexOf("}", darkChartIdx) + 1);
	const lightChartTok = parseOklchMap(lightChartBlock);
	const darkChartTok = parseOklchMap(darkChartBlock);
	for (const [k, v] of lightChartTok) lightTok.set(k, v);
	for (const [k, v] of darkChartTok) darkTok.set(k, v);
	for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8"]) {
		if (!lightTok.has(`--hh-slot-${slot}`)) lightTok.set(`--hh-slot-${slot}`, lightTok.get(`--arbo-chart-${slot}`));
		if (!darkTok.has(`--hh-slot-${slot}`)) darkTok.set(`--hh-slot-${slot}`, darkTok.get(`--arbo-chart-${slot}`));
	}
	assert.ok(lightTok.has("--hh-unassigned") && darkTok.has("--hh-unassigned"), "missing --hh-unassigned");
	assert.ok(lightTok.has("--hh-other") && darkTok.has("--hh-other"), "missing --hh-other");

	const parseShadeLs = (block) =>
		SHADE_STEPS.map((step) => {
			const m = block.match(new RegExp(`--hh-shade-${step}-l\\s*:\\s*([\\d.]+)%`));
			assert.ok(m, `missing --hh-shade-${step}-l`);
			return Number.parseFloat(m[1]);
		});

	const parseShadeCs = (block) =>
		SHADE_STEPS.map((step) => {
			const m = block.match(new RegExp(`--hh-shade-${step}-c\\s*:\\s*([\\d.]+)`));
			assert.ok(m, `missing --hh-shade-${step}-c`);
			return Number.parseFloat(m[1]);
		});

	const lightShadeLs = parseShadeLs(lightChartBlock);
	const darkShadeLs = parseShadeLs(darkChartBlock);
	const lightShadeCs = parseShadeCs(lightChartBlock);
	const darkShadeCs = parseShadeCs(darkChartBlock);

	// hh-web-colours-2 Req 3: darkest light-theme shade step must be >= 32 % OKLab L.
	assert.ok(Math.min(...lightShadeLs) >= 32.0, `light darkest shade L (${Math.min(...lightShadeLs)}%) must be >= 32 %`);

	const baseTokens = [
		"--hh-slot-1",
		"--hh-slot-2",
		"--hh-slot-3",
		"--hh-slot-4",
		"--hh-slot-5",
		"--hh-slot-6",
		"--hh-slot-7",
		"--hh-slot-8",
		"--hh-other",
		"--hh-unassigned",
		"--arbo-cat-slate",
	];

	for (const [themeName, tok, shadeLs, shadeCs] of [
		["light", lightTok, lightShadeLs, lightShadeCs],
		["dark", darkTok, darkShadeLs, darkShadeCs],
	]) {
		// Declared lightness steps must differ by at least 8 points (including wrap 5->1).
		for (let i = 0; i < shadeLs.length; i++) {
			const next = shadeLs[(i + 1) % shadeLs.length];
			const diff = Math.abs(shadeLs[i] - next);
			assert.ok(
				diff >= 8,
				`${themeName}: shade ${i + 1} (${shadeLs[i]}%) vs shade ${((i + 1) % shadeLs.length) + 1} (${next}%) differs by ${diff.toFixed(1)} < 8 L`,
			);
		}

		const ground = tok.get("--arbo-bg");
		const surface = tok.get("--arbo-surface");
		const groundRgb = gamutMapOklchToLinearRgb(ground.L / 100, ground.C, ground.h);
		const surfaceRgb = gamutMapOklchToLinearRgb(surface.L / 100, surface.C, surface.h);

		// hh-web-colours-2 Req 2 & Req 4: every pair of chart slots 1..8 differs by >= ΔE_OK 0.10,
		// every slot keeps >= 3:1 vs --ground and --surface, and slot 6 vs income (slot 8) clears >= 0.12 & >= 60 deg hue.
		const slotLabs = new Map();
		const slotChs = new Map();
		for (const s of ["1", "2", "3", "4", "5", "6", "7", "8"]) {
			const st = tok.get(`--hh-slot-${s}`);
			assert.ok(st, `${themeName}: missing --hh-slot-${s}`);
			const rgb = gamutMapOklchToLinearRgb(st.L / 100, st.C, st.h);
			assert.ok(
				contrastRatio(rgb, groundRgb) >= 3.0,
				`${themeName}: slot-${s} vs --ground contrast ${contrastRatio(rgb, groundRgb).toFixed(2)}:1 < 3:1`,
			);
			assert.ok(
				contrastRatio(rgb, surfaceRgb) >= 3.0,
				`${themeName}: slot-${s} vs --surface contrast ${contrastRatio(rgb, surfaceRgb).toFixed(2)}:1 < 3:1`,
			);
			slotLabs.set(s, linearRgbToOklab(rgb));
			slotChs.set(s, linearRgbToOklch(rgb));
		}
		for (let i = 1; i <= 8; i++) {
			for (let j = i + 1; j <= 8; j++) {
				const a = String(i);
				const b = String(j);
				const dist = oklabDistance(slotLabs.get(a), slotLabs.get(b));
				assert.ok(dist >= 0.1, `${themeName}: slot-${a} vs slot-${b} ΔE_OK = ${dist.toFixed(4)} (must be >= 0.10)`);
			}
		}
		const dist68 = oklabDistance(slotLabs.get("6"), slotLabs.get("8"));
		const dh68 = hueDiff(slotChs.get("6").h, slotChs.get("8").h);
		assert.ok(dist68 >= 0.12, `${themeName}: slot-6 vs income slot-8 ΔE_OK = ${dist68.toFixed(4)} (< 0.12)`);
		assert.ok(dh68 >= 60, `${themeName}: slot-6 vs income slot-8 hue diff = ${dh68.toFixed(1)} deg (< 60 deg)`);

		// hh-web-polish Req 8a: --hh-unassigned meets >= 3:1 against --ground and --surface.
		const unTok = tok.get("--hh-unassigned");
		const unRgb = gamutMapOklchToLinearRgb(unTok.L / 100, unTok.C, unTok.h);
		assert.ok(
			contrastRatio(unRgb, groundRgb) >= 3.0,
			`${themeName}: --hh-unassigned vs --ground must be >= 3:1 (got ${contrastRatio(unRgb, groundRgb).toFixed(2)}:1)`,
		);
		assert.ok(
			contrastRatio(unRgb, surfaceRgb) >= 3.0,
			`${themeName}: --hh-unassigned vs --surface must be >= 3:1 (got ${contrastRatio(unRgb, surfaceRgb).toFixed(2)}:1)`,
		);

		// hh-web-colours-2 Req 1: --hh-other differs from every shade step by >= 8 OKLab L points,
		// and its striped effective luminance (40% --arbo-cat-slate-text stripe over --hh-other) clears >= 3:1 vs --ground/--surface.
		const othTok = tok.get("--hh-other");
		const stripeTok = tok.get("--arbo-cat-slate-text");
		const othRgb = gamutMapOklchToLinearRgb(othTok.L / 100, othTok.C, othTok.h);
		const stripeRgb = gamutMapOklchToLinearRgb(stripeTok.L / 100, stripeTok.C, stripeTok.h);
		const othL = linearRgbToOklch(othRgb).L;
		const effOthLum = 0.6 * relativeLuminance(othRgb) + 0.4 * relativeLuminance(stripeRgb);
		const effVsGround =
			(Math.max(effOthLum, relativeLuminance(groundRgb)) + 0.05) /
			(Math.min(effOthLum, relativeLuminance(groundRgb)) + 0.05);
		const effVsSurface =
			(Math.max(effOthLum, relativeLuminance(surfaceRgb)) + 0.05) /
			(Math.min(effOthLum, relativeLuminance(surfaceRgb)) + 0.05);
		assert.ok(effVsGround >= 3.0, `${themeName}: striped --hh-other vs --ground = ${effVsGround.toFixed(2)}:1 < 3:1`);
		assert.ok(
			effVsSurface >= 3.0,
			`${themeName}: striped --hh-other vs --surface = ${effVsSurface.toFixed(2)}:1 < 3:1`,
		);

		for (const name of baseTokens) {
			const base = tok.get(name);
			assert.ok(base, `${themeName}: missing ${name}`);
			let prevClippedL = null;
			for (let s = 0; s < shadeLs.length; s++) {
				const scaledC = base.C * shadeCs[s];
				const clippedRgb = oklchToLinearRgbRaw(shadeLs[s] / 100, scaledC, base.h).map((v) =>
					Math.min(1, Math.max(0, v)),
				);
				const vsGround = contrastRatio(clippedRgb, groundRgb);
				const vsSurface = contrastRatio(clippedRgb, surfaceRgb);
				assert.ok(
					vsGround >= 3.0,
					`${themeName}: ${name} shade-${s + 1} (L=${shadeLs[s]}%) vs --ground contrast ${vsGround.toFixed(2)}:1 < 3:1`,
				);
				assert.ok(
					vsSurface >= 3.0,
					`${themeName}: ${name} shade-${s + 1} (L=${shadeLs[s]}%) vs --surface contrast ${vsSurface.toFixed(2)}:1 < 3:1`,
				);
				const clippedL = linearRgbToOklch(clippedRgb).L;
				if (themeName === "light" && s === 0) {
					assert.ok(
						clippedL >= 32.0,
						`${themeName}: ${name} shade-1 clipped L = ${clippedL.toFixed(2)}% (must be >= 32.0%)`,
					);
				}
				assert.ok(
					Math.abs(clippedL - othL) >= 8.0,
					`${themeName}: ${name} shade-${s + 1} (L=${clippedL.toFixed(2)}) too close to --hh-other (L=${othL.toFixed(2)})`,
				);
				if (prevClippedL !== null) {
					const deltaL = Math.abs(clippedL - prevClippedL);
					assert.ok(deltaL >= 8.0, `${themeName}: ${name} shade-${s}→${s + 1} clipped ΔL = ${deltaL.toFixed(2)} < 8.0`);
				}
				prevClippedL = clippedL;
			}
		}
	}

	// Req 8: dark-theme --hh-corrected must differ from every chart slot (1..8, other) by >= 15 L or >= 60 deg hue
	// AND meet >= 4.5:1 text contrast against dark bg, surface, surface-2.
	const corrMatch = darkChartBlock.match(
		/--hh-corrected\s*:\s*color-mix\(\s*in\s+oklab\s*,\s*var\((--[a-z0-9-]+)\)\s+([\d.]+)%\s*,\s*var\((--[a-z0-9-]+)\)\s*\)/i,
	);
	assert.ok(corrMatch, "dark --hh-corrected must be defined via color-mix(in oklab, var(...), var(...))");
	const c1 = darkTok.get(corrMatch[1]);
	const w1 = Number.parseFloat(corrMatch[2]) / 100;
	const c2 = darkTok.get(corrMatch[3]);
	assert.ok(c1 && c2, `dark --hh-corrected references unknown tokens ${corrMatch[1]} / ${corrMatch[3]}`);
	const [L1, a1, b1] = oklchToOklab(c1.L, c1.C, c1.h);
	const [L2, a2, b2] = oklchToOklab(c2.L, c2.C, c2.h);
	const darkCorr = oklabToOklch(w1 * L1 + (1 - w1) * L2, w1 * a1 + (1 - w1) * a2, w1 * b1 + (1 - w1) * b2);

	for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other"]) {
		const sc = slot === "other" ? darkTok.get("--hh-other") : darkTok.get(`--hh-slot-${slot}`);
		const dL = Math.abs(darkCorr.L - sc.L);
		const dh = hueDiff(darkCorr.h, sc.h);
		assert.ok(
			dL >= 15 || dh >= 60,
			`dark --hh-corrected (L=${darkCorr.L.toFixed(1)}, h=${darkCorr.h.toFixed(1)}) too close to slot-${slot} (L=${sc.L}, h=${sc.h}): dL=${dL.toFixed(1)}, dh=${dh.toFixed(1)}`,
		);
	}

	const corrRgb = gamutMapOklchToLinearRgb(darkCorr.L / 100, darkCorr.C, darkCorr.h);
	for (const bgName of ["--arbo-bg", "--arbo-surface", "--arbo-surface-2"]) {
		const bg = darkTok.get(bgName);
		const ratio = contrastRatio(corrRgb, gamutMapOklchToLinearRgb(bg.L / 100, bg.C, bg.h));
		assert.ok(ratio >= 4.5, `dark --hh-corrected vs ${bgName} text contrast ${ratio.toFixed(2)}:1 < 4.5:1`);
	}
});

test("Req 10 (unit): segment cutoff requires first 7 AND >= 2 %, rest is 'Übrige (n)' with n >= 2, list keeps all rows", () => {
	const makeTree = (amounts) => {
		const total = amounts.reduce((s, a) => s + a, 0);
		const col = { fiscal_year: 2026, role: "plan", income: 0, expenses: total, result: -total };
		return indexLensTree({
			release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: 2026,
			lens: "task",
			nodes: [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [col] },
				{
					id: "area-2",
					parent: "root",
					kind: "area",
					label: "Schule und Kultur",
					code: "2",
					unit: null,
					figures: [col],
				},
				...amounts.map((exp, idx) => ({
					id: `group-2-${idx + 1}`,
					parent: "area-2",
					kind: "group",
					label: `Gruppe ${idx + 1}`,
					code: `2.${idx + 1}`,
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: exp, result: -exp }],
				})),
			],
		});
	};
	const col = { fiscalYear: 2026, role: "plan" };

	// Case 1: 5 entries with one < 2% -> never a rest of 1, so all 5 stay individual.
	{
		const idx = makeTree([400, 300, 200, 90, 10]);
		const kids = idx.childrenByParent.get("area-2");
		assert.equal(countIndividualSegments(kids, col, 1000), 5);
		const g = groupLevelChildren(kids, idx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 5);
		assert.equal(g.segments.length, 5);
		assert.equal(g.otherCount, 0);
		assert.equal(
			g.segments.some((s) => s.isOther),
			false,
		);
	}

	// Case 2: 6 entries where 2 are < 2% -> 4 individual + "Übrige (2)", list keeps all 6.
	{
		const idx = makeTree([400, 300, 200, 80, 10, 10]);
		const kids = idx.childrenByParent.get("area-2");
		const g = groupLevelChildren(kids, idx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 6);
		assert.equal(g.segments.length, 5);
		assert.equal(g.otherCount, 2);
		assert.equal(g.segments[4].isOther, true);
		assert.equal(g.segments[4].expenses, 20);
		for (let i = 0; i < 4; i++) {
			assert.equal(g.rows[i].colorSlot, g.segments[i].colorSlot);
			assert.equal(g.rows[i].colorShade, g.segments[i].colorShade);
		}
		assert.equal(g.rows[4].colorSlot, "other");
		assert.equal(g.rows[5].colorSlot, "other");
	}

	// Case 3: 8 shaded siblings under area-2 all >= 2% -> max 5 shaded segments + "Übrige (3)" (no duplicate shades).
	{
		const idx = makeTree([125, 125, 125, 125, 125, 125, 125, 125]);
		const kids = idx.childrenByParent.get("area-2");
		const g = groupLevelChildren(kids, idx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 8);
		assert.equal(g.segments.length, 6);
		assert.equal(g.otherCount, 3);
		assert.equal(g.segments[5].isOther, true);
		const namedShades = g.segments.filter((s) => !s.isOther).map((s) => s.colorShade);
		assert.deepEqual(namedShades, [1, 2, 3, 4, 5], "each named sibling segment gets a unique shade 1..5");
	}

	// Case 3b: 6 shaded siblings all >= 2% -> never a rest of 1 -> 4 individual + "Übrige (2)".
	{
		const idx = makeTree([200, 180, 170, 160, 150, 140]);
		const kids = idx.childrenByParent.get("area-2");
		const g = groupLevelChildren(kids, idx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 6);
		assert.equal(g.segments.length, 5);
		assert.equal(g.otherCount, 2);
		assert.equal(g.segments[4].isOther, true);
	}

	// Case 3c: 8 top-level task areas all >= 2% -> max 7 distinct hue slots AND rest >= 2 -> 6 individual + "Übrige (2)".
	{
		const total = 1000;
		const rootCol = { fiscal_year: 2026, role: "plan", income: 0, expenses: total, result: -total };
		const rootIdx = indexLensTree({
			release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: 2026,
			lens: "task",
			nodes: [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [rootCol] },
				...[1, 2, 3, 4, 5, 6, 7].map((n) => ({
					id: `area-${n}`,
					parent: "root",
					kind: "area",
					label: `Bereich ${n}`,
					code: String(n),
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 125, result: -125 }],
				})),
				{
					id: "unassigned",
					parent: "root",
					kind: "unassigned",
					label: "Ohne Zuordnung",
					code: null,
					unit: null,
					figures: [{ fiscal_year: 2026, role: "plan", income: 0, expenses: 125, result: -125 }],
				},
			],
		});
		const g = groupLevelChildren(rootIdx.childrenByParent.get("root"), rootIdx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 8);
		assert.equal(g.segments.length, 7);
		assert.equal(g.otherCount, 2);
		assert.equal(g.segments[6].isOther, true);
	}

	// Case 4: 9 entries where 5 are < 2% -> 4 individual + "Übrige (5)", list keeps all 9.
	{
		const idx = makeTree([350, 300, 200, 100, 15, 12, 10, 8, 5]);
		const kids = idx.childrenByParent.get("area-2");
		const g = groupLevelChildren(kids, idx, "de", 2026, "task", "Übrige", col);
		assert.equal(g.rows.length, 9);
		assert.equal(g.segments.length, 5);
		assert.equal(g.otherCount, 5);
		assert.equal(g.segments[4].isOther, true);
		assert.equal(g.segments[4].expenses, 50);
	}
});

test("Review 2 F1 (Req 3 & Req 5): top-level task areas folded into Übrige keep their fixed area slot on list rows and bars", () => {
	const makeRootTree = (fiscalYear, amounts) => {
		const total = amounts.reduce((s, a) => s + a, 0);
		const col = { fiscal_year: fiscalYear, role: "plan", income: 0, expenses: total, result: -total };
		return indexLensTree({
			release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
			area: { ars: "999990000000", name: "Musterstadt" },
			plan_year: fiscalYear,
			lens: "task",
			nodes: [
				{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [col] },
				...amounts.map((exp, idx) => ({
					id: `area-${idx + 1}`,
					parent: "root",
					kind: "area",
					label: `Bereich ${idx + 1}`,
					code: String(idx + 1),
					unit: null,
					figures: [{ fiscal_year: fiscalYear, role: "plan", income: 0, expenses: exp, result: -exp }],
				})),
			],
		});
	};

	// Year 2025: all four areas >= 2% -> each gets an individual ring segment and its fixed code slot.
	const idx2025 = makeRootTree(2025, [500, 300, 100, 100]);
	const g2025 = groupLevelChildren(idx2025.childrenByParent.get("root"), idx2025, "de", 2025, "task", "Übrige", {
		fiscalYear: 2025,
		role: "plan",
	});
	// Year 2026: area-3 and area-4 drop to 1.5% each -> combined into one "Übrige (2)" ring segment,
	// yet their own list rows and bars must keep slot "3" and slot "4" (matching flow bands and 2025).
	const idx2026 = makeRootTree(2026, [700, 270, 15, 15]);
	const g2026 = groupLevelChildren(idx2026.childrenByParent.get("root"), idx2026, "de", 2026, "task", "Übrige", {
		fiscalYear: 2026,
		role: "plan",
	});

	assert.equal(g2026.segments.length, 3, "2 individual segments + 1 Übrige (2) segment");
	assert.equal(g2026.otherCount, 2);
	assert.equal(g2026.segments[2].isOther, true);
	assert.equal(g2026.segments[2].colorSlot, "other", "combined Übrige ring segment stays slot-other");

	const byId2025 = new Map(g2025.rows.map((r) => [r.node.id, r]));
	const byId2026 = new Map(g2026.rows.map((r) => [r.node.id, r]));

	assert.equal(byId2026.get("area-3").segmentKey, "other", "area-3 is folded into the ring Übrige segment");
	assert.equal(byId2026.get("area-4").segmentKey, "other", "area-4 is folded into the ring Übrige segment");

	for (const [id, expectedSlot] of [
		["area-1", "1"],
		["area-2", "2"],
		["area-3", "3"],
		["area-4", "4"],
	]) {
		assert.equal(byId2025.get(id).colorSlot, expectedSlot, `2025 ${id} keeps slot ${expectedSlot}`);
		assert.equal(
			byId2026.get(id).colorSlot,
			expectedSlot,
			`2026 ${id} must keep slot ${expectedSlot} even when folded into Übrige`,
		);
		assert.equal(byId2026.get(id).colorShade, undefined, `top-level ${id} has no shade step`);
		assert.equal(
			byId2026.get(id).colorSlot,
			nodeColour(idx2026, id).slot,
			`2026 ${id} list/bar slot must match nodeColour (and flow band slot)`,
		);
	}
});

test("Req 3, 4, 5, 6, 7, 8, 10 (built multi-year & rank-swapping fixture): consistent slots, shades, flow parity, trends, units, neutral department lens, unified textures", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-colours-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, tmpApi, { recursive: true });

		// Swap rank of area-1 and area-2 in plan 2025 (so 2023/2024 plan/2025 have area-1 > area-2,
		// while 2024 actual & 2026 have area-2 > area-1) to prove slot never follows rank.
		const task2025Path = path.join(tmpApi, "v1/budget/999990000000/plans/2025/lenses/task.json");
		const task2025 = JSON.parse(await readFile(task2025Path, "utf8"));
		const a1 = task2025.nodes.find((n) => n.id === "area-1");
		const a2 = task2025.nodes.find((n) => n.id === "area-2");
		for (let i = 0; i < a1.figures.length; i++) {
			const tmpExp = a1.figures[i].expenses;
			a1.figures[i].expenses = a2.figures[i].expenses;
			a2.figures[i].expenses = tmpExp;
		}
		await writeFile(task2025Path, JSON.stringify(task2025, null, 2), "utf8");

		runAstroBuild(tmpApi, tmpOut);

		// Req 3: Across ALL year roots, /plan/ roots, start page, and both languages, every area label has exactly 1 slot class.
		const rootRoutes = [
			"/",
			"/en/",
			"/2026/",
			"/en/2026/",
			"/2025/",
			"/en/2025/",
			"/2024/",
			"/en/2024/",
			"/2024/plan/",
			"/en/2024/plan/",
			"/2023/",
			"/en/2023/",
		];
		// Derive any single-child unassigned label/slug from the fixture's task lens instead of hard-coding.
		const fixtureTask2026 = JSON.parse(
			await readFile(path.join(fixtureApiRoot, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
		);
		const fixtureUnassignedChildren = fixtureTask2026.nodes.filter((n) => n.parent === "unassigned");
		const soleUnassignedChild = fixtureUnassignedChildren.length === 1 ? fixtureUnassignedChildren[0] : null;
		const soleUnassignedSlug = soleUnassignedChild?.unit?.slug ?? null;

		const slotsByAreaLabel = new Map();
		const normalizeAreaLabel = (lbl) =>
			lbl === "Not assigned" || (soleUnassignedChild && lbl === soleUnassignedChild.label) ? "Ohne Zuordnung" : lbl;

		for (const route of rootRoutes) {
			const html = await readFile(routeToDistFile(tmpOut, route), "utf8");
			const { ringBySeg, rows } = extractRingAndBarClasses(html);
			assert.ok(ringBySeg.size >= 2, `${route}: expected ring segments`);
			assert.ok(rows.length >= 2, `${route}: expected ranked rows`);

			// Req 10: every reported row's bar carries the same slot class as its ring segment.
			for (const row of rows) {
				const ring = ringBySeg.get(row.segKey);
				assert.ok(ring, `${route}: missing ring segment for segKey=${row.segKey}`);
				assert.equal(row.row.slot, ring.slot, `${route}: bar-row slot mismatch for ${row.label}`);
				assert.equal(row.mark?.slot, ring.slot, `${route}: bar-mark slot mismatch for ${row.label}`);
				assert.equal(row.fill?.slot, ring.slot, `${route}: bar-fill-share slot mismatch for ${row.label}`);
				assert.equal(
					row.scaledFill?.slot,
					ring.slot,
					`${route}: bar-fill-scaled (bar view) slot mismatch for ${row.label}`,
				);
				assert.equal(ring.shade, null, `${route}: top-level area ${row.label} must not carry a shade class`);

				const key = normalizeAreaLabel(row.label);
				const set = slotsByAreaLabel.get(key) ?? new Set();
				set.add(ring.slot);
				slotsByAreaLabel.set(key, set);
			}
		}

		assert.deepEqual([...slotsByAreaLabel.get("Innere Verwaltung")], ["1"]);
		assert.deepEqual([...slotsByAreaLabel.get("Schule und Kultur")], ["2"]);
		assert.deepEqual([...slotsByAreaLabel.get("Ohne Zuordnung")], ["unassigned"]);
		for (const [label, set] of slotsByAreaLabel) {
			assert.equal(set.size, 1, `Area "${label}" must keep one slot across all pages, got ${[...set]}`);
		}

		// Verify "Ohne Zuordnung" at /2026/ root is NOT mislabelled as grouped under "Übrige".
		const root2026Html = await readFile(routeToDistFile(tmpOut, "/2026/"), "utf8");
		assert.doesNotMatch(root2026Html, /in der Grafik unter „Übrige“/, "/2026/ root has no Übrige segment");

		// Req 4 & Req 10 on child level /2026/aufgabe/group-2-1/ (under area-2, 9 children -> 5 unique shades + Übrige(4)).
		const group21Html = await readFile(routeToDistFile(tmpOut, "/2026/aufgabe/group-2-1/"), "utf8");
		const { ringBySeg: g21Ring, rows: g21Rows } = extractRingAndBarClasses(group21Html);
		assert.equal(g21Ring.size, 6, "group-2-1 has 5 individual segments + Übrige(4)");
		assert.equal(g21Rows.length, 9, "group-2-1 list keeps all 9 rows");
		for (let i = 0; i < 5; i++) {
			const seg = g21Ring.get(String(i));
			assert.equal(seg.slot, "2", `group-2-1 segment ${i} must use area-2 slot-2`);
			assert.equal(seg.shade, String(i + 1), `group-2-1 segment ${i} unique shade`);
		}
		assert.equal(g21Ring.get("other").slot, "other");
		assert.equal(g21Ring.get("other").shade, null);
		for (const row of g21Rows) {
			const seg = g21Ring.get(row.segKey);
			assert.equal(row.row.slot, seg.slot, `group-2-1 bar slot must match ring for ${row.label}`);
			assert.equal(row.fill?.slot, seg.slot, `group-2-1 bar-fill-share slot must match ring for ${row.label}`);
			assert.equal(row.scaledFill?.slot, seg.slot, `group-2-1 bar-fill-scaled slot must match ring for ${row.label}`);
			assert.equal(row.row.shade, seg.shade, `group-2-1 bar shade must match ring for ${row.label}`);
		}
		// Outer ring highlight uses area-2's base colour (slot-2, no shade).
		const hlClass = group21Html.match(/<path\b[^>]*\bclass="([^"]*ring-hl[^"]*)"/i)?.[1] ?? "";
		assert.deepEqual(extractSlotAndShade(hlClass), { slot: "2", shade: null });

		// Req 5: Flow picture task bands carry the EXACT same slot class as the ring segment on the page.
		for (const route of ["/2026/", "/2024/", "/en/2026/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(tmpOut, route), "utf8");
			const { ringBySeg, rows } = extractRingAndBarClasses(html);
			const slotById = new Map();
			for (const row of rows) {
				const seg = ringBySeg.get(row.segKey);
				const targetPattern = soleUnassignedSlug
					? `area-\\d+|unassigned|${soleUnassignedSlug.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}`
					: "area-\\d+|unassigned";
				const hrefMatch = html.match(
					new RegExp(`<li\\b[^>]*data-seg="${row.segKey}"[^>]*>[\\s\\S]*?href="[^"]*/(${targetPattern})/(?:#bild)?"`),
				);
				if (hrefMatch) {
					const nodeId = soleUnassignedSlug && hrefMatch[1] === soleUnassignedSlug ? "unassigned" : hrefMatch[1];
					slotById.set(nodeId, seg.slot);
				}
			}
			assert.ok(slotById.size >= 2, `${route}: expected area ring ids`);
			for (const [nodeId, ringSlot] of slotById) {
				const bandMatches = [
					...html.matchAll(
						new RegExp(`<(?:a|g)\\b[^>]*class="([^"]*flow-band[^"]*)"[^>]*data-flow-id="${nodeId}"`, "gi"),
					),
				];
				assert.equal(bandMatches.length, 2, `${route}: expected desktop + mobile flow bands for ${nodeId}`);
				for (const bm of bandMatches) {
					assert.equal(
						extractSlotAndShade(bm[1]).slot,
						ringSlot,
						`${route}: flow band ${nodeId} slot must equal ring segment slot-${ringSlot}`,
					);
				}
			}
			const expectedIncomeLegend = route.startsWith("/en/") ? en.flow.legendIncome : de.flow.legendIncome;
			const expectedTasksLegend = route.startsWith("/en/") ? en.flow.legendExpensesTasks : de.flow.legendExpensesTasks;
			assert.ok(html.includes(expectedIncomeLegend), `${route}: missing flow income legend`);
			assert.ok(html.includes(expectedTasksLegend), `${route}: missing flow task-colour legend`);
		}

		// Req 6: Year chart and sparklines.
		const homeHtml = await readFile(routeToDistFile(tmpOut, "/"), "utf8");
		assert.match(homeHtml, /<figure\b[^>]*class="years-chart slot-neutral\b/);

		const trendRootHtml = await readFile(routeToDistFile(tmpOut, "/verlauf/aufgabe/"), "utf8");
		assert.match(trendRootHtml, /<figure\b[^>]*class="years-chart slot-neutral\b/);
		assert.match(trendRootHtml, /<li\b[^>]*class="[^"]*\bslot-1\b[^"]*"[^>]*data-trend-part="area-1"/);
		assert.match(trendRootHtml, /<li\b[^>]*class="[^"]*\bslot-2\b[^"]*"[^>]*data-trend-part="area-2"/);
		assert.match(trendRootHtml, /<svg\b[^>]*class="trend-spark slot-1\b[^>]*data-trend-spark="area-1"/);
		assert.match(trendRootHtml, /<svg\b[^>]*class="trend-spark slot-2\b[^>]*data-trend-spark="area-2"/);

		const trendArea1Html = await readFile(routeToDistFile(tmpOut, "/verlauf/aufgabe/area-1/"), "utf8");
		assert.match(trendArea1Html, /<figure\b[^>]*class="years-chart slot-1\b/);
		assert.match(trendArea1Html, /<li\b[^>]*class="[^"]*\bslot-1\b[^"]*"[^>]*data-trend-part="group-1-1"/);

		const trendGroup21Html = await readFile(routeToDistFile(tmpOut, "/verlauf/aufgabe/group-2-1/"), "utf8");
		assert.match(trendGroup21Html, /<figure\b[^>]*class="years-chart slot-2\b/);

		// Req 6 & Req 7: Unit chart uses area slot for expenses, --hh-income for income, unified textures, NO hatch pattern.
		for (const [slug, expectedSlot] of [
			["produktbudget-11101", "1"],
			["produktbudget-21101", "2"],
			["produktbudget-90001", "unassigned"],
		]) {
			const unitHtml = await readFile(routeToDistFile(tmpOut, `/2026/einheit/${slug}/`), "utf8");
			assert.match(unitHtml, new RegExp(`<figure\\b[^>]*class="unit-chart slot-${expectedSlot}\\b`));
			// Unit composition ring/bars (hh-web-picture) use the unit's area slot + shade steps, never foreign slots.
			const { ringBySeg: unitRing, rows: unitRows } = extractRingAndBarClasses(unitHtml);
			if (unitRing.size > 0) {
				for (const [k, seg] of unitRing) {
					if (k === "other") continue;
					assert.equal(seg.slot, expectedSlot, `${slug}: unit composition ring seg ${k} must use slot-${expectedSlot}`);
					assert.ok(seg.shade !== null, `${slug}: unit composition ring seg ${k} must carry a shade step`);
				}
				for (const row of unitRows) {
					if (row.segKey === "negative" || row.segKey === "other") continue;
					assert.equal(row.row.slot, expectedSlot, `${slug}: unit composition row must use slot-${expectedSlot}`);
					assert.equal(
						row.fill?.slot,
						expectedSlot,
						`${slug}: unit composition bar-fill-share must use slot-${expectedSlot}`,
					);
					assert.equal(
						row.scaledFill?.slot,
						expectedSlot,
						`${slug}: unit composition bar-fill-scaled must use slot-${expectedSlot}`,
					);
				}
			}
			assert.doesNotMatch(unitHtml, /hatch/i, `${slug}: UnitColumnsChart must contain no hatch pattern id`);
			assert.ok(unitHtml.includes(de.chartTextures.actual), `${slug}: missing unified actual texture legend`);
			assert.ok(unitHtml.includes(de.chartTextures.plan), `${slug}: missing unified plan texture legend`);
			assert.ok(unitHtml.includes(de.chartTextures.planning), `${slug}: missing unified planning texture legend`);
			assert.match(unitHtml, /class="bar-exp is-actual\b/);
			assert.match(unitHtml, /class="bar-exp is-plan\b/);
			assert.match(unitHtml, /class="bar-exp is-planning\b/);
		}

		// Req 7: single catalogue entry for chart textures in both languages.
		assert.equal(de.chartTextures.actual, "tatsächlich (gefüllt)");
		assert.equal(de.chartTextures.plan, "geplant (Umriss)");
		assert.equal(de.chartTextures.planning, "Finanzplanung (gestrichelt)");
		assert.equal(en.chartTextures.actual, "actual (filled)");
		assert.equal(en.chartTextures.plan, "planned (outline)");
		assert.equal(en.chartTextures.planning, "financial planning (dashed)");

		// Req 8: "Nach Amt" lens uses neutral ramp (slot-neutral + shade-1..5 / slot-other), NEVER slots 1..8.
		for (const route of ["/2026/amt/", "/en/2026/department/", "/2026/amt/unit-produktbudget-11201/"]) {
			const html = await readFile(routeToDistFile(tmpOut, route), "utf8");
			assert.doesNotMatch(html, /\bslot-[1-8]\b/, `${route}: department lens must never use slots 1..8`);
			assert.match(html, /\bslot-neutral\b/, `${route}: department lens must use slot-neutral`);
			assert.match(html, /\bshade-1\b/, `${route}: department lens must use neutral shade steps`);
		}
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("Req 5 (annual accounts flow): expense-kind bands use slot-neutral (--hh-whole), never task slots", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCache, "test-colours-acc-"));
	try {
		runAstroBuild(accountsApiRoot, tmpOut);
		const html = await readFile(routeToDistFile(tmpOut, "/2024/"), "utf8");
		const flowBlock = html.match(/<div\b[^>]*data-flow-wrap[\s\S]*?<\/figure>/i)?.[0] ?? "";
		assert.ok(flowBlock.length > 0, "Expected flow figure on /2024/ accounts root");
		assert.doesNotMatch(flowBlock, /\bslot-[1-7]\b/, "accounts flow expense-kind bands must not use task slots 1..7");
		assert.match(flowBlock, /class="flow-band flow-band-expense slot-neutral\b/);
		assert.ok(flowBlock.includes(de.flow.legendIncome));
		assert.ok(flowBlock.includes(de.flow.legendExpenses));
		assert.equal(flowBlock.includes(de.flow.legendExpensesTasks), false);
	} finally {
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("Review 3 F3 (built fixture with top-level areas < 2 %): ring folds them into Übrige (slot-other) while list, bars, bar view and flow keep area slots across years and languages", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-colours-f3-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiRoot, tmpApi, { recursive: true });

		// Mutate 2026 task tree: add top-level area-3 (code "3", 1.5 % in 2026, 5.4 % in 2024)
		// and area-4 (code "4", 1.0 % in 2026, 3.3 % in 2024) so they fold into "Übrige (2)" in 2026
		// while unassigned (15 %) stays an individual slot-other segment, and both area-3 and area-4
		// get individual ring segments in 2024. Keep root totals and area sums exact.
		const area3ByYear = new Map([
			[2023, 900_000],
			[2024, 1_000_000],
			[2025, 300_000],
			[2026, 300_000],
			[2027, 300_000],
		]);
		const area4ByYear = new Map([
			[2023, 550_000],
			[2024, 600_000],
			[2025, 200_000],
			[2026, 200_000],
			[2027, 200_000],
		]);

		for (const planYear of [2025, 2026]) {
			const taskPath = path.join(tmpApi, `v1/budget/999990000000/plans/${planYear}/lenses/task.json`);
			const taskTree = JSON.parse(await readFile(taskPath, "utf8"));
			const area2 = taskTree.nodes.find((n) => n.id === "area-2");
			assert.ok(area2, `Expected fixture node area-2 in plan ${planYear}`);

			for (const fig of area2.figures) {
				const shift = (area3ByYear.get(fig.fiscal_year) ?? 0) + (area4ByYear.get(fig.fiscal_year) ?? 0);
				if (fig.expenses !== null) {
					fig.expenses -= shift;
					if (fig.result !== null) fig.result += shift;
				}
			}

			const years = area2.figures.map((f) => ({ fiscal_year: f.fiscal_year, role: f.role }));
			for (const [id, code, label, byYear] of [
				["area-3", "3", "Soziales und Jugend", area3ByYear],
				["area-4", "4", "Gesundheit und Sport", area4ByYear],
			]) {
				taskTree.nodes.push({
					id,
					parent: "root",
					kind: "area",
					label,
					code,
					unit: null,
					figures: years.map(({ fiscal_year, role }) => {
						const exp = byYear.get(fiscal_year);
						return { fiscal_year, role, income: 0, expenses: exp, result: -exp };
					}),
				});
			}
			await writeFile(taskPath, `${JSON.stringify(taskTree, null, "\t")}\n`, "utf8");
		}

		runAstroBuild(tmpApi, tmpOut);

		// 1. In 2026 (start page and year root, DE and EN): area-3 (1.5 %) and area-4 (1.0 %)
		// fold into one "Übrige (2)" / "Other (2)" ring segment (slot-other),
		// while each folded area's list row, swatch, ring-mode bar, bar-view bar, and flow bands
		// keep its fixed framework-code slot (slot-3 / slot-4).
		for (const route of ["/", "/2026/", "/en/", "/en/2026/"]) {
			const html = await readFile(routeToDistFile(tmpOut, route), "utf8");
			const { ringBySeg, rows } = extractRingAndBarClasses(html);
			const isEn = route.startsWith("/en/");

			assert.equal(
				ringBySeg.size,
				4,
				`${route}: expected 3 individual segments (area-2, area-1, unassigned) + Übrige (2)`,
			);
			assert.equal(ringBySeg.get("other")?.slot, "other", `${route}: Übrige ring segment must carry slot-other`);
			assert.equal(ringBySeg.get("other")?.shade, null, `${route}: Übrige ring segment has no shade`);

			const expectedOtherTag = isEn ? en.explorer.otherRowTag : de.explorer.otherRowTag;
			for (const [id, label, expectedSlot] of [
				["area-3", "Soziales und Jugend", "3"],
				["area-4", "Gesundheit und Sport", "4"],
			]) {
				const areaRow = rows.find((r) => r.label === label);
				assert.ok(areaRow, `${route}: missing list row for ${id}`);
				assert.equal(areaRow.segKey, "other", `${route}: ${id} (< 2 %) must be mapped to ring segment "other"`);
				assert.equal(areaRow.row.slot, expectedSlot, `${route}: ${id} bar-row must keep fixed slot-${expectedSlot}`);
				assert.equal(areaRow.row.shade, null, `${route}: top-level ${id} has no shade`);
				assert.equal(
					areaRow.mark?.slot,
					expectedSlot,
					`${route}: ${id} bar-mark swatch must keep fixed slot-${expectedSlot}`,
				);
				assert.equal(
					areaRow.fill?.slot,
					expectedSlot,
					`${route}: ${id} bar-fill-share must keep fixed slot-${expectedSlot}`,
				);
				assert.equal(
					areaRow.scaledFill?.slot,
					expectedSlot,
					`${route}: ${id} bar-fill-scaled (bar view) must keep fixed slot-${expectedSlot}`,
				);

				const areaLi =
					html.match(new RegExp(`<li\\b[^>]*data-seg="other"[^>]*>[\\s\\S]*?${label}[\\s\\S]*?<\\/li>`, "i"))?.[0] ??
					"";
				assert.ok(areaLi.includes(expectedOtherTag), `${route}: ${id} row must note it is under Übrige in the ring`);
				// hh-web-polish Req 8a: folded top-level area row pairs its own colour swatch with the grey Übrige ring indicator.
				assert.match(
					areaLi,
					/data-folded-swatch[^>]*>[\s\S]*?bar-mark\s+slot-\d[\s\S]*?folded-other-ring/,
					`${route}: folded row ${id} must render area swatch paired with small --hh-other ring (data-folded-swatch)`,
				);

				// Flow bands on year roots (/2026/, /en/2026/) keep slot-3 / slot-4, matching list/bars.
				if (route === "/2026/" || route === "/en/2026/") {
					const bands = [
						...html.matchAll(
							new RegExp(`<(?:a|g)\\b[^>]*class="([^"]*flow-band[^"]*)"[^>]*data-flow-id="${id}"`, "gi"),
						),
					];
					assert.equal(bands.length, 2, `${route}: expected desktop + mobile flow bands for ${id}`);
					for (const bm of bands) {
						assert.equal(
							extractSlotAndShade(bm[1]).slot,
							expectedSlot,
							`${route}: ${id} flow band must carry slot-${expectedSlot}`,
						);
					}
				}
			}

			// Unassigned (15 %) is NOT in Übrige; it keeps its own slot-other segment.
			const f3Task2026 = JSON.parse(
				await readFile(path.join(tmpApi, "v1/budget/999990000000/plans/2026/lenses/task.json"), "utf8"),
			);
			const f3UnassignedKids = f3Task2026.nodes.filter((n) => n.parent === "unassigned");
			const f3SoleUnassignedLabel = f3UnassignedKids.length === 1 ? f3UnassignedKids[0].label : null;
			const unassignedRow = rows.find(
				(r) =>
					r.label === "Ohne Zuordnung" ||
					r.label === "Not assigned" ||
					(f3SoleUnassignedLabel !== null && r.label === f3SoleUnassignedLabel),
			);
			assert.ok(unassignedRow, `${route}: missing list row for unassigned`);
			assert.notEqual(unassignedRow.segKey, "other", `${route}: unassigned (15 %) keeps its own ring segment`);
			assert.equal(unassignedRow.row.slot, "unassigned", `${route}: unassigned uses its own distinct slot-unassigned`);
			assert.equal(
				ringBySeg.get(unassignedRow.segKey)?.slot,
				"unassigned",
				`${route}: unassigned ring segment uses slot-unassigned (distinct from Übrige slot-other)`,
			);
		}

		// 2. In 2024 (DE and EN): area-3 (5.4 %) and area-4 (3.3 %) are >= 2 % -> each gets its OWN ring segment
		// with slot-3 / slot-4, matching their 2026 list rows, bars, bar view and flow bands.
		for (const route of ["/2024/", "/en/2024/"]) {
			const html = await readFile(routeToDistFile(tmpOut, route), "utf8");
			const { ringBySeg, rows } = extractRingAndBarClasses(html);
			for (const [label, expectedSlot] of [
				["Soziales und Jugend", "3"],
				["Gesundheit und Sport", "4"],
			]) {
				const areaRow = rows.find((r) => r.label === label);
				assert.ok(areaRow, `${route}: missing list row for ${label}`);
				assert.notEqual(areaRow.segKey, "other", `${route}: ${label} (>= 2 %) must have its own ring segment`);
				assert.equal(
					ringBySeg.get(areaRow.segKey)?.slot,
					expectedSlot,
					`${route}: ${label} ring segment must carry slot-${expectedSlot}`,
				);
				assert.equal(areaRow.row.slot, expectedSlot, `${route}: ${label} bar-row must carry slot-${expectedSlot}`);
				assert.equal(
					areaRow.scaledFill?.slot,
					expectedSlot,
					`${route}: ${label} bar-view must carry slot-${expectedSlot}`,
				);
			}
		}

		// 3. Trend page for area-3 uses slot-3.
		const trendArea3 = await readFile(routeToDistFile(tmpOut, "/verlauf/aufgabe/area-3/"), "utf8");
		assert.match(trendArea3, /<figure\b[^>]*class="years-chart slot-3\b/);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-web-polish Req 9 (CSS parser): every oklch(from …) rule in chart-colours.css is preceded by a plain precomputed colour fallback in the same block, and every slot x shade has distinct precomputed sRGB fallbacks", async () => {
	const css = await readFile(path.join(srcDir, "styles/chart-colours.css"), "utf8");
	const stripped = css.replace(/\/\*[\s\S]*?\*\//g, "");

	// Strip outer @supports wrapper header/footer so inner rule blocks can be parsed cleanly.
	assert.match(
		stripped,
		/@supports\s*\(\s*color\s*:\s*oklch\(\s*from\b/i,
		"chart-colours.css must gate relative-colour custom properties with @supports to prevent IACVT in older browsers",
	);
	const blockRe = /([^{}]+)\{([^{}]*)\}/g;
	let relativeCount = 0;
	const fallbacksBySelector = new Map();

	for (const m of stripped.matchAll(blockRe)) {
		const selector = m[1].trim();
		const decls = m[2]
			.split(";")
			.map((d) => d.trim())
			.filter(Boolean)
			.map((d) => {
				const colon = d.indexOf(":");
				return colon >= 0 ? { prop: d.slice(0, colon).trim(), val: d.slice(colon + 1).trim() } : null;
			})
			.filter(Boolean);

		// Capture standalone per-slot precomputed fallback blocks outside @supports.
		if (decls.length === 1 && decls[0].prop === "--hh-color" && /^#[0-9a-f]{6}$/i.test(decls[0].val)) {
			fallbacksBySelector.set(selector, decls[0].val.toLowerCase());
		}

		for (let i = 0; i < decls.length; i++) {
			if (!/\boklch\(\s*from\b/i.test(decls[i].val)) continue;
			relativeCount += 1;
			assert.ok(
				i > 0,
				`${selector}: oklch(from …) declaration for ${decls[i].prop} must be preceded by a fallback in the same block`,
			);
			const prev = decls[i - 1];
			assert.equal(
				prev.prop,
				decls[i].prop,
				`${selector}: preceding fallback must set the same property (${decls[i].prop}), got ${prev.prop}`,
			);
			assert.match(
				prev.val,
				/^#[0-9a-f]{6}$/i,
				`${selector}: fallback value "${prev.val}" must be a plain precomputed sRGB hex colour`,
			);
		}
	}

	assert.equal(relativeCount, 5, `expected 5 oklch(from …) shade rules (shade-1..5), got ${relativeCount}`);

	// Within every slot and theme, all 5 precomputed sRGB hex fallbacks outside @supports must be pairwise distinct.
	for (const prefix of ["", '[data-theme$="dark"] ']) {
		for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other", "unassigned", "neutral"]) {
			const hexes = SHADE_STEPS.map((s) => fallbacksBySelector.get(`${prefix}.slot-${slot}.shade-${s}`));
			assert.equal(
				hexes.filter(Boolean).length,
				5,
				`${prefix}.slot-${slot}: missing one or more precomputed shade fallbacks`,
			);
			assert.equal(
				new Set(hexes).size,
				5,
				`${prefix}.slot-${slot}: all 5 precomputed shade fallbacks must be distinct (${hexes.join(", ")})`,
			);
		}
	}
});

test("review_1 L1 (Req 8a): slot-unassigned uses a non-colour dot pattern over --surface so it clears >= 3:1 against every adjacent area slot, --hh-other, and --ground/--surface in both themes", async () => {
	const tokensCss = await readFile(path.join(srcDir, "styles/arbo/tokens.css"), "utf8");
	const chartCss = await readFile(path.join(srcDir, "styles/chart-colours.css"), "utf8");

	// 1. Swatches (.bar-mark and .dir-swatch) for top-level unassigned must carry a dot pattern over var(--surface).
	assert.match(
		chartCss,
		/\.bar-mark\.slot-unassigned[\s\S]*?\.dir-swatch\.slot-unassigned[\s\S]*?radial-gradient\(/,
		"L1: chart-colours.css must give .bar-mark.slot-unassigned and .dir-swatch.slot-unassigned a radial-gradient dot pattern over --surface",
	);

	// 2. Contrast math: every solid area slot 1..8 and --arbo-chart-other clears >= 3:1 against --surface
	// (the dotted pattern's interior), while --hh-unassigned clears >= 3:1 against --ground, --surface and --hh-other.
	const lightIdx = tokensCss.indexOf('[data-theme$="light"]');
	const mediaDarkIdx = tokensCss.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = tokensCss.indexOf('[data-theme$="dark"]');
	const sharedIdx = tokensCss.indexOf("[data-theme] {");
	const lightTok = parseOklchMap(tokensCss.slice(lightIdx, mediaDarkIdx));
	const darkTok = parseOklchMap(tokensCss.slice(darkIdx, sharedIdx));
	const chartDarkSplit = chartCss.indexOf('[data-theme$="dark"]');
	const lightUn = parseOklchMap(chartCss.slice(0, chartDarkSplit)).get("--hh-unassigned");
	const darkUn = parseOklchMap(chartCss.slice(chartDarkSplit, chartCss.indexOf("}", chartDarkSplit) + 1)).get(
		"--hh-unassigned",
	);
	assert.ok(lightUn && darkUn, "L1: --hh-unassigned must be declared in both light and dark themes");

	for (const [themeName, tok, unTok] of [
		["light", lightTok, lightUn],
		["dark", darkTok, darkUn],
	]) {
		const ground = tok.get("--arbo-bg");
		const surface = tok.get("--arbo-surface");
		const groundRgb = gamutMapOklchToLinearRgb(ground.L / 100, ground.C, ground.h);
		const surfaceRgb = gamutMapOklchToLinearRgb(surface.L / 100, surface.C, surface.h);
		const unRgb = gamutMapOklchToLinearRgb(unTok.L / 100, unTok.C, unTok.h);
		assert.ok(
			contrastRatio(unRgb, groundRgb) >= 3.0,
			`L1 (${themeName}): --hh-unassigned dots vs --ground must be >= 3:1`,
		);
		assert.ok(
			contrastRatio(unRgb, surfaceRgb) >= 3.0,
			`L1 (${themeName}): --hh-unassigned dots vs --surface must be >= 3:1`,
		);
		for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other"]) {
			const slotTok = tok.get(`--arbo-chart-${slot}`);
			assert.ok(slotTok, `${themeName}: missing --arbo-chart-${slot}`);
			const slotRgb = gamutMapOklchToLinearRgb(slotTok.L / 100, slotTok.C, slotTok.h);
			const ratio = contrastRatio(slotRgb, surfaceRgb);
			assert.ok(
				ratio >= 3.0,
				`L1 (${themeName}): slot-${slot} vs dotted unassigned interior (--surface) contrast = ${ratio.toFixed(2)}:1 < 3:1`,
			);
		}
	}

	// 3. Built fixture (/2026/): unassigned ring segment, flow bar, and bar track carry the dot pattern (no diagonal hatching).
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCache, "test-l1-unassigned-"));
	try {
		runAstroBuild(fixtureApiRoot, tmpOut);
		const html = await readFile(routeToDistFile(tmpOut, "/2026/"), "utf8");
		assert.match(
			html,
			/<pattern\b[^>]*id="[^"]*-unassigned-dots"[^>]*>[\s\S]*?<circle\b/,
			"L1: ring SVG must define a dot <pattern> (not diagonal hatching) for unassigned",
		);
		assert.match(
			html,
			/<path\b[^>]*class="ring-seg\s+slot-unassigned\b[^"]*"[^>]*fill="url\(#[^"]*-unassigned-dots\)"/i,
			"L1: unassigned ring segment must use the dot pattern fill",
		);
		assert.match(
			html,
			/<rect\b[^>]*class="flow-bar\b[^"]*\bslot-unassigned\b[^"]*"[^>]*fill="url\(#[^"]*-unassigned-dots\)"/i,
			"L1: unassigned flow bar must use the dot pattern fill",
		);
		assert.match(
			html,
			/<span\b[^>]*class="bar-dots\s+bar-fill-share\s+slot-unassigned\b/i,
			"L1: unassigned bar track must render non-stretching CSS dot overlay",
		);
	} finally {
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("Req 9: docs/ideas/haushalt-portal.md documents colour rules 1–7 and the 2 % segment rule", async () => {
	const doc = await readFile(path.join(repoRoot, "docs/ideas/haushalt-portal.md"), "utf8");
	assert.match(doc, /One thing, one colour/i);
	assert.match(doc, /src\/lib\/colours\.ts/);
	assert.match(doc, /src\/styles\/chart-colours\.css/);
	assert.match(doc, /--hh-income/);
	assert.match(doc, /--hh-whole/);
	assert.match(doc, /--hh-corrected/);
	assert.match(doc, /tatsächlich \(gefüllt\)/);
	assert.match(doc, /geplant \(Umriss\)/);
	assert.match(doc, /Finanzplanung \(gestrichelt\)/);
	assert.match(doc, /at least 2 %/);
});

test("Req 3, 4, 5, 8 (live Chromium): computed colours match between ring, bar, and flow bands, shades are distinct, and dark --hh-corrected differs from slots", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("REQUIRE_CHROMIUM=1 is set but no headless Chromium binary was found");
		}
		t.skip("No headless Chromium binary found; skipping live computed-colour verification");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCache, "test-colours-chrome-"));

	const PROBE_SCRIPT = `<script>addEventListener("load",()=>{
		const params=new URLSearchParams(location.search);
		if(params.get("dark")==="1") document.documentElement.dataset.theme="dark";
		const out={};
		const seg0=document.querySelector('[data-ring-segment="0"] .ring-seg');
		const seg1=document.querySelector('[data-ring-segment="1"] .ring-seg');
		const fill0=document.querySelector('li[data-seg="0"] .bar-fill');
		const mark0=document.querySelector('li[data-seg="0"] .bar-mark');
		const hl=document.querySelector('.ring-hl');
		const flowA2=document.querySelector('[data-flow-svg="desktop"] [data-flow-id="area-2"] .flow-bar');
		const flowMid=document.querySelector('[data-flow-svg="desktop"] .flow-middle-bar');
		const flowInc=document.querySelector('[data-flow-svg="desktop"] .bar-income');
		if(seg0) out.seg0=getComputedStyle(seg0).fill;
		if(seg1) out.seg1=getComputedStyle(seg1).fill;
		if(fill0) out.fill0=getComputedStyle(fill0).fill;
		if(mark0) out.mark0=getComputedStyle(mark0).backgroundColor;
		if(hl) out.hl=getComputedStyle(hl).fill;
		if(flowA2) out.flowA2=getComputedStyle(flowA2).fill;
		if(flowMid) out.flowMid=getComputedStyle(flowMid).fill;
		if(flowInc) out.flowInc=getComputedStyle(flowInc).fill;
		if(params.get("bars")==="1"){
			const barsRadio=document.querySelector('input[type="radio"][value="bars"]');
			if(barsRadio){barsRadio.click();barsRadio.dispatchEvent(new Event("change",{bubbles:true}));}
			out.barMarks=[...document.querySelectorAll("li[data-seg] .bar-mark")].map((el)=>{
				const r=el.getBoundingClientRect();
				return {
					seg: el.closest("li[data-seg]")?.getAttribute("data-seg"),
					display: getComputedStyle(el).display,
					width: Math.round(r.width),
					height: Math.round(r.height),
					bg: getComputedStyle(el).backgroundColor,
				};
			});
		}
		if(params.get("matrix")==="1"){
			const cv=document.createElement("canvas");
			cv.width=1;cv.height=1;
			const ctx=cv.getContext("2d",{willReadFrequently:true});
			const toRgb=(c)=>{ctx.clearRect(0,0,1,1);ctx.fillStyle="#000";ctx.fillStyle=c;ctx.fillRect(0,0,1,1);const d=ctx.getImageData(0,0,1,1).data;return [d[0],d[1],d[2]];};
			const measure=(cls,bg)=>{const el=document.createElement("div");if(cls) el.className=cls;el.style.backgroundColor=bg;document.body.appendChild(el);const comp=getComputedStyle(el).backgroundColor;el.remove();return toRgb(comp);};
			out.groundRgb=measure("","var(--ground)");
			out.surfaceRgb=measure("","var(--surface)");
			out.surface2Rgb=measure("","var(--arbo-surface-2)");
			out.correctedRgb=measure("","var(--hh-corrected)");
			out.baseSlots={};
			out.shades={};
			for(const slot of ["1","2","3","4","5","6","7","8","other","unassigned","neutral"]){
				out.baseSlots[slot]=measure("slot-"+slot,"var(--hh-color)");
				out.shades[slot]=[1,2,3,4,5].map((sh)=>measure("slot-"+slot+" shade-"+sh,"var(--hh-color)"));
			}
		}
		document.title="PROBE "+JSON.stringify(out);
	});</script>`;

	const MIME = {
		".html": "text/html; charset=utf-8",
		".css": "text/css; charset=utf-8",
		".js": "text/javascript; charset=utf-8",
		".svg": "image/svg+xml",
		".woff2": "font/woff2",
	};

	let server;
	try {
		runAstroBuild(fixtureApiRoot, tmpOut);
		server = http.createServer(async (req, res) => {
			try {
				const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
				let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
				if (rel === "" || rel.endsWith("/")) rel += "index.html";
				const filePath = path.resolve(tmpOut, rel);
				if (!filePath.startsWith(tmpOut)) {
					res.writeHead(403).end();
					return;
				}
				const ext = path.extname(filePath).toLowerCase();
				let buf = await readFile(filePath);
				if (ext === ".html" && urlObj.searchParams.get("probe") === "1") {
					buf = Buffer.from(buf.toString("utf8").replace("</body>", `${PROBE_SCRIPT}</body>`), "utf8");
				}
				res.writeHead(200, { "Content-Type": MIME[ext] ?? "application/octet-stream" });
				res.end(buf);
			} catch {
				res.writeHead(404).end();
			}
		});
		await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
		const { port } = server.address();

		const probe = async (route, dark = false, matrix = false, bars = false) => {
			const url = `http://127.0.0.1:${port}${route}?probe=1${dark ? "&dark=1" : ""}${matrix ? "&matrix=1" : ""}${bars ? "&bars=1" : ""}`;
			const { stdout } = await execFileAsync(
				chromeBin,
				["--headless", "--disable-gpu", "--no-sandbox", "--window-size=1280,900", "--dump-dom", url],
				{ maxBuffer: 16 * 1024 * 1024 },
			);
			const m = stdout.match(/<title>PROBE (\{[\s\S]*?\})<\/title>/);
			assert.ok(m, `Missing PROBE title for ${route}`);
			return JSON.parse(m[1].replaceAll("&quot;", '"'));
		};

		// On /2026/: seg0 is area-2 (largest); ring, bar-fill, bar-mark and flow area-2 band must compute identically;
		// flow middle bar and income band must differ from area-2 and from each other.
		const r2026 = await probe("/2026/");
		assert.equal(r2026.fill0, r2026.seg0, "bar-fill must compute to same colour as ring segment");
		assert.equal(r2026.mark0, r2026.seg0, "bar-mark must compute to same colour as ring segment");
		assert.equal(r2026.flowA2, r2026.seg0, "flow task band area-2 must compute to same colour as ring segment");
		assert.notEqual(r2026.flowMid, r2026.flowA2, "flow middle bar (--hh-whole) must differ from area-2");
		assert.notEqual(r2026.flowInc, r2026.flowA2, "flow income (--hh-income) must differ from area-2");
		assert.notEqual(r2026.flowInc, r2026.flowMid, "flow income must differ from flow middle bar");

		// On /2026/aufgabe/group-2-1/ (light & dark): adjacent shades compute to distinct colours,
		// outer ring highlight computes to area-2's base colour, AND every rendered slot x shade
		// meets >= 3:1 WCAG contrast against rendered --ground (Review 2 F3) while dark --hh-corrected
		// meets >= 4.5:1 against --arbo-surface-2 and stays >= 15 L or >= 60 deg hue from every slot (Req 8).
		for (const dark of [false, true]) {
			const rRoot = await probe("/2026/", dark, true);
			const rChild = await probe("/2026/aufgabe/group-2-1/", dark);
			assert.notEqual(rChild.seg0, rChild.seg1, `dark=${dark}: adjacent shades must compute to different colours`);
			assert.equal(rChild.fill0, rChild.seg0, `dark=${dark}: child bar-fill must match child ring shade`);
			assert.equal(rChild.hl, rRoot.seg0, `dark=${dark}: outer ring highlight must match area-2 base colour`);

			const groundLin = srgbBytesToLinearRgb(rRoot.groundRgb);
			const surfaceLin = srgbBytesToLinearRgb(rRoot.surfaceRgb);
			const otherL = linearRgbToOklch(srgbBytesToLinearRgb(rRoot.baseSlots.other)).L;

			// hh-web-colours-2 Req 2 & Req 4 (Chromium): every pair of slots 1..8 clears ΔE_OK >= 0.10,
			// every slot clears >= 3:1 vs --ground and --surface, and slot 6 vs income (slot 8) clears >= 0.12 & >= 60 deg hue.
			const renderedSlotLabs = new Map();
			const renderedSlotChs = new Map();
			for (const s of ["1", "2", "3", "4", "5", "6", "7", "8"]) {
				const lin = srgbBytesToLinearRgb(rRoot.baseSlots[s]);
				assert.ok(
					contrastRatio(lin, groundLin) >= 3.0,
					`Chromium dark=${dark} slot-${s} contrast vs --ground = ${contrastRatio(lin, groundLin).toFixed(2)}:1 < 3:1`,
				);
				assert.ok(
					contrastRatio(lin, surfaceLin) >= 3.0,
					`Chromium dark=${dark} slot-${s} contrast vs --surface = ${contrastRatio(lin, surfaceLin).toFixed(2)}:1 < 3:1`,
				);
				renderedSlotLabs.set(s, linearRgbToOklab(lin));
				renderedSlotChs.set(s, linearRgbToOklch(lin));
			}
			for (let i = 1; i <= 8; i++) {
				for (let j = i + 1; j <= 8; j++) {
					const a = String(i);
					const b = String(j);
					const dist = oklabDistance(renderedSlotLabs.get(a), renderedSlotLabs.get(b));
					assert.ok(
						dist >= 0.1,
						`Chromium dark=${dark} slot-${a} vs slot-${b} ΔE_OK = ${dist.toFixed(4)} (must be >= 0.10)`,
					);
				}
			}
			const renderedDist68 = oklabDistance(renderedSlotLabs.get("6"), renderedSlotLabs.get("8"));
			const renderedDh68 = hueDiff(renderedSlotChs.get("6").h, renderedSlotChs.get("8").h);
			assert.ok(
				renderedDist68 >= 0.12 && renderedDh68 >= 60,
				`Chromium dark=${dark} slot-6 vs income slot-8 must clear ΔE_OK >= 0.12 & Δh >= 60 deg (got ΔE=${renderedDist68.toFixed(4)}, Δh=${renderedDh68.toFixed(1)} deg)`,
			);

			for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other", "unassigned", "neutral"]) {
				const renderedShades = rRoot.shades[slot];
				assert.equal(renderedShades.length, 5, `dark=${dark} slot-${slot}: expected 5 rendered shades`);
				let prevL = null;
				for (let i = 0; i < renderedShades.length; i++) {
					const shadeLin = srgbBytesToLinearRgb(renderedShades[i]);
					const ratio = contrastRatio(shadeLin, groundLin);
					assert.ok(
						ratio >= 3.0,
						`Chromium dark=${dark} slot-${slot} shade-${i + 1} contrast vs --ground = ${ratio.toFixed(2)}:1 (must be >= 3:1)`,
					);
					const renderedL = linearRgbToOklch(shadeLin).L;
					if (!dark && i === 0) {
						assert.ok(
							renderedL >= 32.0,
							`Chromium light slot-${slot} shade-1 rendered L = ${renderedL.toFixed(2)}% (must be >= 32.0%)`,
						);
					}
					assert.ok(
						Math.abs(renderedL - otherL) >= 8.0,
						`Chromium dark=${dark} slot-${slot} shade-${i + 1} (L=${renderedL.toFixed(2)}) too close to --hh-other (L=${otherL.toFixed(2)})`,
					);
					if (prevL !== null) {
						assert.notDeepEqual(
							renderedShades[i],
							renderedShades[i - 1],
							`Chromium dark=${dark} slot-${slot} shade-${i} and shade-${i + 1} must render distinct RGB`,
						);
						const deltaL = Math.abs(renderedL - prevL);
						assert.ok(
							deltaL >= 8.0,
							`Chromium dark=${dark} slot-${slot} shade-${i}→${i + 1} rendered ΔL = ${deltaL.toFixed(2)} (must be >= 8.0 OKLab L points)`,
						);
					}
					prevL = renderedL;
				}
			}

			// hh-web-colours-2 Req 3 (Chromium): in bar mode, every row keeps a visible .bar-mark swatch beside its name.
			const rChildBars = await probe("/2026/aufgabe/group-2-1/", dark, false, true);
			assert.equal(
				rChildBars.barMarks.length,
				9,
				`dark=${dark}: group-2-1 must keep all 9 .bar-mark swatches in bar mode`,
			);
			for (const bm of rChildBars.barMarks) {
				assert.notEqual(bm.display, "none", `dark=${dark}: .bar-mark must stay visible in bar mode (seg=${bm.seg})`);
				assert.ok(
					bm.width >= 10 && bm.height >= 10,
					`dark=${dark}: .bar-mark must render with visible size (${bm.width}x${bm.height})`,
				);
			}
			assert.equal(
				rChildBars.barMarks[0].bg,
				rChild.seg0,
				`dark=${dark}: bar-mode .bar-mark must match ring segment colour`,
			);

			if (dark) {
				const corrLin = srgbBytesToLinearRgb(rRoot.correctedRgb);
				const surf2Lin = srgbBytesToLinearRgb(rRoot.surface2Rgb);
				const corrContrast = contrastRatio(corrLin, surf2Lin);
				assert.ok(
					corrContrast >= 4.5,
					`Chromium dark --hh-corrected contrast vs --arbo-surface-2 = ${corrContrast.toFixed(2)}:1 (must be >= 4.5:1)`,
				);
				const corrOklch = linearRgbToOklch(corrLin);
				for (const slot of ["1", "2", "3", "4", "5", "6", "7", "8", "other"]) {
					const slotOklch = linearRgbToOklch(srgbBytesToLinearRgb(rRoot.baseSlots[slot]));
					const dL = Math.abs(corrOklch.L - slotOklch.L);
					const dh = hueDiff(corrOklch.h, slotOklch.h);
					assert.ok(
						dL >= 15 || dh >= 60,
						`Chromium dark --hh-corrected too close to slot-${slot}: dL=${dL.toFixed(1)}, dh=${dh.toFixed(1)} deg`,
					);
				}
			}
		}
	} finally {
		if (server) await new Promise((resolve) => server.close(resolve));
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("hh-web-colours-2 Req 1 (live Chromium, 7-department fixture): no two named ring segments share a colour, all pairs differ by >= 8 L, and Übrige differs from every named segment by >= 8 L in both themes", async (t) => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		if (process.env.REQUIRE_CHROMIUM === "1") {
			assert.fail("REQUIRE_CHROMIUM=1 is set but no headless Chromium binary was found");
		}
		t.skip("No headless Chromium binary found; skipping live 7-department Chromium verification");
		return;
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-colours-dept7-"));
	const tmpApi = path.join(tmpBase, "api");
	const tmpOut = path.join(tmpBase, "dist");

	const DEPT_PROBE_SCRIPT = `<script>addEventListener("load",()=>{
		const params=new URLSearchParams(location.search);
		if(params.get("dark")==="1") document.documentElement.dataset.theme="dark";
		const cv=document.createElement("canvas");
		cv.width=1;cv.height=1;
		const ctx=cv.getContext("2d",{willReadFrequently:true});
		const toRgb=(c)=>{ctx.clearRect(0,0,1,1);ctx.fillStyle="#000";ctx.fillStyle=c;ctx.fillRect(0,0,1,1);const d=ctx.getImageData(0,0,1,1).data;return [d[0],d[1],d[2]];};
		const namedSegs=[];
		let otherSeg=null;
		for(const wrap of document.querySelectorAll("[data-ring-segment]")){
			const key=wrap.getAttribute("data-ring-segment");
			const pathEl=wrap.querySelector(".ring-seg");
			if(!pathEl) continue;
			if(key==="other"){
				const bgRect=document.querySelector(".other-stripe-bg");
				otherSeg={
					key,
					hasPattern: pathEl.hasAttribute("data-other-pattern"),
					fillAttr: pathEl.getAttribute("fill")||"",
					rgb: bgRect ? toRgb(getComputedStyle(bgRect).fill) : toRgb(getComputedStyle(pathEl).fill),
				};
			} else {
				namedSegs.push({
					key,
					rgb: toRgb(getComputedStyle(pathEl).fill),
				});
			}
		}
		const listRowCount=document.querySelectorAll("li[data-seg]").length;
		const barsRadio=document.querySelector('input[type="radio"][value="bars"]');
		if(barsRadio){barsRadio.click();barsRadio.dispatchEvent(new Event("change",{bubbles:true}));}
		const barMarksVisible=[...document.querySelectorAll("li[data-seg] .bar-mark")].every((el)=>{
			const r=el.getBoundingClientRect();
			return getComputedStyle(el).display!=="none"&&r.width>=10&&r.height>=10;
		});
		document.title="DEPT7 "+JSON.stringify({namedSegs,otherSeg,listRowCount,barMarksVisible});
	});</script>`;

	const MIME = {
		".html": "text/html; charset=utf-8",
		".css": "text/css; charset=utf-8",
		".js": "text/javascript; charset=utf-8",
		".svg": "image/svg+xml",
		".woff2": "font/woff2",
	};

	let server;
	try {
		await cp(fixtureApiRoot, tmpApi, { recursive: true });
		const dept2026Path = path.join(tmpApi, "v1/budget/999990000000/plans/2026/lenses/department.json");
		const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
		const rootNode = dept2026.nodes.find((n) => n.kind === "root");
		assert.ok(rootNode, "Expected root node in department.json");
		const shares = [0.28, 0.22, 0.17, 0.13, 0.09, 0.06, 0.05];
		const deptNames = [
			"Sachbereich 1 Hauptamt",
			"Sachbereich 2 Finanzen",
			"Sachbereich 3 Bürgerservice",
			"Sachbereich 4 Bauen und Umwelt",
			"Sachbereich 5 Schulen und Jugend",
			"Sachbereich 6 Kultur und Sport",
			"Sachbereich 7 Kurbetrieb",
		];
		const newDeptNodes = deptNames.map((label, idx) => ({
			id: `dept-${idx + 1}`,
			parent: rootNode.id,
			kind: "department",
			label,
			code: String(idx + 1),
			unit: null,
			figures: rootNode.figures.map((f) => {
				const exp = f.expenses === null ? null : Math.round(f.expenses * shares[idx]);
				const inc = f.income === null ? null : Math.round(f.income * shares[idx]);
				return {
					fiscal_year: f.fiscal_year,
					role: f.role,
					income: inc,
					expenses: exp,
					result: inc !== null && exp !== null ? inc - exp : null,
				};
			}),
		}));
		// Keep existing non-root nodes reparented under dept-1 so unit pages still resolve cleanly.
		const keptDescendants = dept2026.nodes
			.filter((n) => n.kind !== "root")
			.map((n) => (n.parent === rootNode.id ? { ...n, parent: "dept-1" } : n));
		dept2026.nodes = [rootNode, ...newDeptNodes, ...keptDescendants];
		await writeFile(dept2026Path, `${JSON.stringify(dept2026, null, "\t")}\n`, "utf8");

		runAstroBuild(tmpApi, tmpOut);

		server = http.createServer(async (req, res) => {
			try {
				const urlObj = new URL(req.url ?? "/", "http://127.0.0.1");
				let rel = decodeURIComponent(urlObj.pathname).replace(/^\/+/, "");
				if (rel === "" || rel.endsWith("/")) rel += "index.html";
				const filePath = path.resolve(tmpOut, rel);
				if (!filePath.startsWith(tmpOut)) {
					res.writeHead(403).end();
					return;
				}
				const ext = path.extname(filePath).toLowerCase();
				let buf = await readFile(filePath);
				if (ext === ".html" && urlObj.searchParams.get("probe") === "1") {
					buf = Buffer.from(buf.toString("utf8").replace("</body>", `${DEPT_PROBE_SCRIPT}</body>`), "utf8");
				}
				res.writeHead(200, { "Content-Type": MIME[ext] ?? "application/octet-stream" });
				res.end(buf);
			} catch {
				res.writeHead(404).end();
			}
		});
		await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
		const { port } = server.address();

		for (const dark of [false, true]) {
			const url = `http://127.0.0.1:${port}/2026/amt/?probe=1${dark ? "&dark=1" : ""}`;
			const { stdout } = await execFileAsync(
				chromeBin,
				["--headless", "--disable-gpu", "--no-sandbox", "--window-size=1280,900", "--dump-dom", url],
				{ maxBuffer: 16 * 1024 * 1024 },
			);
			const m = stdout.match(/<title>DEPT7 (\{[\s\S]*?\})<\/title>/);
			assert.ok(m, `Missing DEPT7 probe output (dark=${dark})`);
			const data = JSON.parse(m[1].replaceAll("&quot;", '"'));

			assert.equal(data.listRowCount, 7, `dark=${dark}: all 7 departments must appear in list`);
			assert.equal(data.namedSegs.length, 5, `dark=${dark}: 5 named segments on ring (more than 5 fold into Übrige)`);
			assert.ok(data.otherSeg, `dark=${dark}: Übrige segment must be rendered for 7 departments`);
			assert.equal(data.otherSeg.hasPattern, true, `dark=${dark}: Übrige segment must carry stripe pattern`);
			assert.match(data.otherSeg.fillAttr, /other-stripes/, `dark=${dark}: Übrige fill must use other-stripes pattern`);
			assert.equal(
				data.barMarksVisible,
				true,
				`dark=${dark}: all 7 department rows keep visible .bar-mark in bar mode`,
			);

			// No two named segments share a rendered RGB, and EVERY pair (adjacent & non-adjacent) differs by >= 8 OKLab L.
			const rgbKeys = data.namedSegs.map((s) => s.rgb.join(","));
			assert.equal(
				new Set(rgbKeys).size,
				data.namedSegs.length,
				`dark=${dark}: no two named department segments may share a rendered RGB (${rgbKeys.join(" | ")})`,
			);
			const namedLs = data.namedSegs.map((s) => linearRgbToOklch(srgbBytesToLinearRgb(s.rgb)).L);
			for (let i = 0; i < namedLs.length; i++) {
				for (let j = i + 1; j < namedLs.length; j++) {
					const diff = Math.abs(namedLs[i] - namedLs[j]);
					assert.ok(
						diff >= 8.0,
						`dark=${dark}: department segments ${i} (L=${namedLs[i].toFixed(2)}) and ${j} (L=${namedLs[j].toFixed(2)}) differ by ${diff.toFixed(2)} < 8.0 L`,
					);
				}
			}

			// Übrige differs from EVERY named segment by >= 8 OKLab L points.
			const otherL = linearRgbToOklch(srgbBytesToLinearRgb(data.otherSeg.rgb)).L;
			for (let i = 0; i < namedLs.length; i++) {
				const diff = Math.abs(otherL - namedLs[i]);
				assert.ok(
					diff >= 8.0,
					`dark=${dark}: Übrige (L=${otherL.toFixed(2)}) vs department segment ${i} (L=${namedLs[i].toFixed(2)}) differs by ${diff.toFixed(2)} < 8.0 L`,
				);
			}
			t.diagnostic(
				`dept7 dark=${dark}: namedLs=[${namedLs.map((x) => x.toFixed(1)).join(", ")}] otherL=${otherL.toFixed(1)}`,
			);
		}
	} finally {
		if (server) await new Promise((resolve) => server.close(resolve));
		await rm(tmpBase, { recursive: true, force: true });
	}
});
