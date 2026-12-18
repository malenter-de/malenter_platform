// Requirement 14: internal charges (`feeds === 26`) shown beside expenses on
// level and unit pages whose `kinds` carry them, ring legend noting ordinary
// expenses basis, glossary entry in both languages, and nothing shown on nodes
// without `kinds` (or without `feeds === 26` rows).

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import { de } from "../src/copy/de.ts";
import { en } from "../src/copy/en.ts";
import { extractInternalCharges } from "../src/lib/explain.ts";
import { formatEuroExact } from "../src/lib/format.ts";

const execFileAsync = promisify(execFile);

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const fixtureApiDir = path.join(here, "fixture", "api");
const astroCache = path.join(pkgRoot, ".astro");

function decodeEntities(str) {
	return str
		.replace(/&nbsp;|&#160;/gi, "\u00a0")
		.replace(/&amp;/gi, "&")
		.replace(/&lt;/gi, "<")
		.replace(/&gt;/gi, ">")
		.replace(/&quot;/gi, '"');
}

function normalizeSpaces(str) {
	return decodeEntities(str).replace(/\s+/g, " ").trim();
}

describe("extractInternalCharges helper (Requirement 14)", () => {
	const baseFigures = [{ fiscal_year: 2026, role: "plan", income: 1000, expenses: 2000, result: -900 }];

	it("sums feeds 26 rows by sign -1 (charged internally) and sign 1 (charged to others)", () => {
		const node = {
			id: "n1",
			parent: null,
			kind: "unit",
			label: "Test",
			code: "1",
			unit: null,
			figures: baseFigures,
			kinds: [
				{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [2000] },
				{ row: 24, label: "Erträge aus internen Leistungsbeziehungen", sign: 1, feeds: 26, amounts: [150] },
				{ row: 25, label: "Aufwendungen aus internen Leistungsbeziehungen", sign: -1, feeds: 26, amounts: [50] },
			],
		};
		assert.deepEqual(extractInternalCharges(node, { fiscalYear: 2026, role: "plan" }), {
			chargedInternally: 50,
			chargedToOthers: 150,
		});
	});

	it("returns null when kinds are absent, lack feeds 26, or have only null feeds 26 amounts", () => {
		const noKinds = {
			id: "n0",
			parent: null,
			kind: "unit",
			label: "No kinds",
			code: null,
			unit: null,
			figures: baseFigures,
		};
		assert.equal(extractInternalCharges(noKinds, { fiscalYear: 2026, role: "plan" }), null);

		const noFeeds26 = {
			...noKinds,
			kinds: [{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 18, amounts: [2000] }],
		};
		assert.equal(extractInternalCharges(noFeeds26, { fiscalYear: 2026, role: "plan" }), null);

		const nullFeeds26 = {
			...noKinds,
			kinds: [
				{ row: 25, label: "Aufwendungen aus internen Leistungsbeziehungen", sign: -1, feeds: 26, amounts: [null] },
			],
		};
		assert.equal(extractInternalCharges(nullFeeds26, { fiscalYear: 2026, role: "plan" }), null);
	});

	it("keeps printed zero-sum feeds 26 rows as {0, 0} per Requirement 14 (Review 2 L5)", () => {
		const zeroFeeds26 = {
			id: "n0-zero",
			parent: null,
			kind: "unit",
			label: "Zero internal charges",
			code: null,
			unit: null,
			figures: baseFigures,
			kinds: [
				{ row: 24, label: "Erträge aus internen Leistungsbeziehungen", sign: 1, feeds: 26, amounts: [0] },
				{ row: 25, label: "Aufwendungen aus internen Leistungsbeziehungen", sign: -1, feeds: 26, amounts: [0] },
			],
		};
		assert.deepEqual(extractInternalCharges(zeroFeeds26, { fiscalYear: 2026, role: "plan" }), {
			chargedInternally: 0,
			chargedToOthers: 0,
		});
	});
});

describe("Internal charges in built site (Requirement 14)", () => {
	let distDir;

	before(async () => {
		await mkdir(astroCache, { recursive: true });
		distDir = await mkdtemp(path.join(astroCache, "internal-charges-dist-"));
		await execFileAsync("pnpm", ["exec", "astro", "build", "--outDir", distDir], {
			cwd: pkgRoot,
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: fixtureApiDir,
			},
		});
	});

	after(async () => {
		if (distDir) {
			await rm(distDir, { recursive: true, force: true });
		}
	});

	it("omits InternalChargesNote from level heads, keeps internal charges in Explain bridge, and folds ring basis note below the list", async () => {
		const checks = [
			{ file: "2026/index.html", locale: "de", net: 80000, copy: de },
			{ file: "en/2026/index.html", locale: "en", net: 80000, copy: en },
			{ file: "2026/aufgabe/area-2/index.html", locale: "de", net: 0, copy: de },
			{ file: "en/2026/task/area-2/index.html", locale: "en", net: 0, copy: en },
			{ file: "2026/amt/index.html", locale: "de", net: 80000, copy: de },
		];

		for (const c of checks) {
			const html = await readFile(path.join(distDir, c.file), "utf8");
			// hh-web-order Req 2: no standalone InternalChargesNote in the level head.
			assert.doesNotMatch(html, /data-internal-charges/, `${c.file}: level page must not render InternalChargesNote`);
			assert.doesNotMatch(html, /data-internal-charged/, `${c.file}: level page must not render head internal charges`);
			// Amounts stand in Explain's bridge table — and nowhere else on the level page (M1).
			const bridgeTableRe = /<table\b[^>]*data-explain-bridge[^>]*>[\s\S]*?<\/table>/i;
			const bridgeTable = html.match(bridgeTableRe);
			assert.ok(bridgeTable, `${c.file}: Explain bridge table must exist`);
			const bridgeRow = bridgeTable[0].match(/<tr\b[^>]*data-bridge-row="internal_charges"[^>]*>([\s\S]*?)<\/tr>/i);
			assert.ok(bridgeRow, `${c.file}: Explain bridge table must hold internal_charges row`);
			if (c.net !== 0) {
				assert.ok(
					normalizeSpaces(bridgeRow[1]).includes(normalizeSpaces(formatEuroExact(c.net, c.locale))),
					`${c.file}: bridge row must carry net internal charges ${c.net}`,
				);
			}
			if (c.file === "2026/index.html" || c.file === "en/2026/index.html") {
				const outsideBridge = normalizeSpaces(html.replace(bridgeTableRe, ""));
				for (const forbidden of [
					formatEuroExact(140_000, c.locale),
					formatEuroExact(60_000, c.locale),
					"140.000",
					"140,000",
					"60.000",
					"60,000",
				]) {
					assert.equal(
						outsideBridge.includes(normalizeSpaces(forbidden)),
						false,
						`${c.file}: internal-charges amount "${forbidden}" must stand only in the Explain bridge table`,
					);
				}
				assert.doesNotMatch(
					outsideBridge,
					/data-accounts-group="internal"/,
					`${c.file}: flow statement table must not repeat an internal-charges group`,
				);
			}
			// hh-web-order Req 5: ring note sits in a closed "Was zählt hier mit?" fold below the list.
			const basisFold = html.match(/<details\b([^>]*data-ring-basis-details[^>]*)>([\s\S]*?)<\/details>/i);
			assert.ok(basisFold, `${c.file}: ring basis note must sit in closed <details> fold`);
			assert.doesNotMatch(basisFold[1], /\bopen\b/i, `${c.file}: ring basis fold must start closed`);
			assert.ok(
				basisFold[2].includes(c.copy.explorer.ringBasisSummary) &&
					basisFold[2].includes("data-ring-basis-note") &&
					basisFold[2].includes(c.copy.lensView.ringOrdinaryExpensesNote),
				`${c.file}: ring basis fold must carry summary and ordinary expenses basis note`,
			);
			assert.ok(
				html.indexOf("data-ring-basis-details") > html.indexOf('class="rank-sum'),
				`${c.file}: ring basis fold must stand below the list`,
			);
		}
	});

	it("shows internal charges inside the Explain bridge on unit pages with feeds 26 (no standalone box)", async () => {
		const checks = [
			{ file: "2026/einheit/produktbudget-21101/index.html", locale: "de", received: 0, charged: 40000, net: -40000 },
			{ file: "en/2026/unit/produktbudget-21101/index.html", locale: "en", received: 0, charged: 40000, net: -40000 },
			{ file: "2026/einheit/produktbudget-21103/index.html", locale: "de", received: 40000, charged: 0, net: 40000 },
			{
				file: "2026/einheit/produktbudget-90001/index.html",
				locale: "de",
				received: 100000,
				charged: 20000,
				net: 80000,
			},
			{
				file: "en/2026/unit/produktbudget-90001/index.html",
				locale: "en",
				received: 100000,
				charged: 20000,
				net: 80000,
			},
		];

		for (const c of checks) {
			const html = await readFile(path.join(distDir, c.file), "utf8");
			// hh-web-totals Req 3: no standalone InternalChargesNote box anywhere; explanation + glossary link live in the Explain bridge.
			assert.doesNotMatch(html, /data-internal-charges/, `${c.file}: must not render standalone InternalChargesNote`);
			const bridgeIdx = html.indexOf('data-explain-part="bridge"');
			const footnoteIdx = html.indexOf("data-explain-footnote");
			assert.ok(bridgeIdx >= 0 && footnoteIdx > bridgeIdx, `${c.file}: must render Explain bridge`);
			const bridgeHtml = html.slice(bridgeIdx, footnoteIdx);
			assert.match(bridgeHtml, /data-bridge-internal-note/, `${c.file}: bridge must carry internal charges note`);
			assert.ok(
				bridgeHtml.includes("#interne-leistungsbeziehungen"),
				`${c.file}: bridge must link #interne-leistungsbeziehungen glossary entry`,
			);
			// Review 1 F4: verify exact net balance AND both received and charged amounts inside the internal_charges bridge row.
			const rowMatch = bridgeHtml.match(/<tr\b[^>]*data-bridge-row="internal_charges"[^>]*>([\s\S]*?)<\/tr>/i);
			assert.ok(rowMatch, `${c.file}: bridge must contain data-bridge-row="internal_charges"`);
			const rowNorm = normalizeSpaces(rowMatch[1]);
			const expectedNet = formatEuroExact(c.net, c.locale).replace("-", "\u2212");
			const expectedWithSign = c.net > 0 ? `+${expectedNet}` : expectedNet;
			assert.ok(
				rowNorm.includes(normalizeSpaces(expectedWithSign)),
				`${c.file}: bridge row must contain exact internal charges balance ${expectedWithSign}`,
			);
			const expectedReceived = formatEuroExact(c.received, c.locale);
			const expectedCharged = formatEuroExact(c.charged, c.locale);
			assert.ok(
				rowNorm.includes(normalizeSpaces(expectedReceived)),
				`${c.file}: bridge row must contain exact received amount ${expectedReceived}`,
			);
			assert.ok(
				rowNorm.includes(normalizeSpaces(expectedCharged)),
				`${c.file}: bridge row must contain exact charged amount ${expectedCharged}`,
			);
		}
	});

	it("shows none of this on nodes without kinds (2025) or nodes without feeds 26 rows (area-1, 11101)", async () => {
		const absentFiles = [
			"2025/index.html",
			"en/2025/index.html",
			"2025/aufgabe/area-2/index.html",
			"2025/einheit/produktbudget-21101/index.html",
			"en/2025/unit/produktbudget-21101/index.html",
			"2026/aufgabe/area-1/index.html",
			"en/2026/task/area-1/index.html",
			"2026/einheit/produktbudget-11101/index.html",
			"en/2026/unit/produktbudget-11101/index.html",
		];

		for (const relPath of absentFiles) {
			const html = await readFile(path.join(distDir, relPath), "utf8");
			assert.doesNotMatch(html, /data-internal-charges/, `${relPath}: must not render internal charges note`);
			assert.doesNotMatch(html, /data-ring-basis-note/, `${relPath}: must not render ring basis note`);
		}
	});

	it("adds Interne Leistungsbeziehungen to the glossary in both German and English", async () => {
		const deGlossary = await readFile(path.join(distDir, "glossar", "index.html"), "utf8");
		assert.match(
			deGlossary,
			/id="interne-leistungsbeziehungen"/,
			"DE glossary must define #interne-leistungsbeziehungen",
		);
		assert.ok(
			deGlossary.includes("Interne Leistungsbeziehungen"),
			"DE glossary must name Interne Leistungsbeziehungen",
		);

		const enGlossary = await readFile(path.join(distDir, "en", "glossary", "index.html"), "utf8");
		assert.match(
			enGlossary,
			/id="interne-leistungsbeziehungen"/,
			"EN glossary must define #interne-leistungsbeziehungen",
		);
		assert.ok(enGlossary.includes("Internal charges"), "EN glossary must name Internal charges");
		assert.ok(
			enGlossary.includes("Interne Leistungsbeziehungen"),
			"EN glossary must keep the official German term Interne Leistungsbeziehungen",
		);
	});
});
