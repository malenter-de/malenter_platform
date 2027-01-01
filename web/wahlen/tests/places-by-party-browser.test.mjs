// Headless Chromium tests for wa-ux-places (P4): 3/9/30 places (9 parties,
// 30-char place names), "Anderer Ort" select (< 60 KB compressed), URL hashes,
// missing-figures & mixed-basis edge cases, without-JS CSS :has(), 320px/200%,
// WCAG 2.2 AA light/dark axe, and real multi-page PDF pagination.

import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { brotliCompressSync, gzipSync } from "node:zlib";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const ARS = "039990001001";
const LONG_PLACE_30 = "Niedergremsmühlen-Obersiedlung";
const LONG_PARTY_WG = "Wählergemeinschaft";

let tmpBase;
let browser;
let axeSource = "";

async function runAxe() {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`if (!window.axe) { ${axeSource} }`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"] },
		});
		return res.violations.map((v) => ({ id: v.id, impact: v.impact, nodes: v.nodes.length, help: v.help }));
	})()`);
}

/** Build a cloned fixture API with N places, 9 parties, optional missing-figures place, and mixed-basis election. */
async function buildStressFixture({ placeCount, includeMissingPlace = false, includeMixedElection = false }) {
	const dir = await mkdtemp(path.join(tmpBase, `case-${placeCount}-`));
	const apiDir = path.join(dir, "api");
	const distDir = path.join(dir, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(dir, "instance.toml"));

	const base = path.join(apiDir, `v1/elections/${ARS}`);
	const catPath = path.join(apiDir, `v1/elections/${ARS}.json`);
	const cat = JSON.parse(await readFile(catPath, "utf8"));
	const btw25Path = path.join(base, "elections/bundestagswahl-2025.json");
	const btw25 = JSON.parse(await readFile(btw25Path, "utf8"));
	const placesListPath = path.join(base, "places.json");
	const placesList = JSON.parse(await readFile(placesListPath, "utf8"));
	const templatePlaceDetail = JSON.parse(await readFile(path.join(base, "places/oberdorf.json"), "utf8"));

	// Ensure 9 unfolded parties on bundestagswahl-2025, including "Wählergemeinschaft".
	const extraParties = [
		{ key: "wg_nord", short_name: LONG_PARTY_WG, name: `${LONG_PARTY_WG} Nord`, kind: "voter_group" },
		{ key: "freie_waehler", short_name: "FREIE WÄHLER", name: "FREIE WÄHLER", kind: "party" },
		{ key: "ssw", short_name: "SSW", name: "Südschleswigscher Wählerverband", kind: "party" },
	];
	for (const ep of extraParties) {
		if (!cat.parties.some((p) => p.key === ep.key)) cat.parties.push(ep);
	}

	const baseSecond = btw25.result[0];
	const baseBbSecond = btw25.ballot_box_result[0];
	const existingVisible = baseSecond.options.filter((o) => !o.folded);
	const foldedOpts = baseSecond.options.filter((o) => o.folded);
	const addedOpts = extraParties.slice(0, Math.max(0, 9 - existingVisible.length)).map((ep, idx) => ({
		printed_name: ep.name,
		printed_short: ep.short_name,
		kind: "list",
		party_key: ep.key,
		votes: 180 - idx * 10,
		share_percent: Number((5.8 - idx * 0.3).toFixed(1)),
		comparison: { with: "bundestagswahl-2021", points: 0.4, previous_share_percent: 5.4, votes: 12, reason: null },
		against: [],
		folded: false,
	}));
	baseSecond.options = [...existingVisible, ...addedOpts, ...foldedOpts];
	if (baseBbSecond) {
		const bbVis = baseBbSecond.options.filter((o) => !o.folded);
		const bbFold = baseBbSecond.options.filter((o) => o.folded);
		baseBbSecond.options = [...bbVis, ...addedOpts, ...bbFold];
	}

	// Build `placeCount` places (first is 30-char name, last optionally has no figures).
	const generatedPlaces = [];
	const generatedPlaceListEntries = [];
	const generatedPfEntries = [];
	const missingSlug = includeMissingPlace ? `ort-${String(placeCount).padStart(2, "0")}` : null;
	const missingReason = {
		de: "Für diesen Ort liegen zu dieser Wahl keine Zahlen vor.",
		en: "No figures are on file for this place in this election.",
	};

	const templatePlaceContest = btw25.places[0].contests[0];
	for (let i = 0; i < placeCount; i++) {
		const slug = `ort-${String(i + 1).padStart(2, "0")}`;
		const name = i === 0 ? LONG_PLACE_30 : i === 1 ? "Timmdorf-Ost" : `Gemeindeteil ${String(i + 1).padStart(2, "0")}`;
		const isMissing = slug === missingSlug;

		const opts = baseSecond.options.map((opt, optIdx) => {
			if (isMissing) {
				return {
					...opt,
					votes: null,
					share_percent: null,
					against: [],
				};
			}
			const baseShare = opt.share_percent ?? 2.0;
			const delta = ((i % 7) - 3) * 0.9 + (optIdx % 2 === 0 ? 0.4 : -0.3);
			const share = Number(Math.max(0.5, Math.min(48.0, baseShare + delta)).toFixed(1));
			return {
				...opt,
				votes: Math.max(1, Math.round(share * 8)),
				share_percent: share,
				against: [
					{
						area_key: ARS,
						name: opt.printed_short ?? opt.printed_name,
						share_percent: opt.share_percent,
						points: opt.share_percent !== null ? Number((share - opt.share_percent).toFixed(1)) : null,
						reason: null,
					},
				],
			};
		});

		const placeContest = {
			...structuredClone(templatePlaceContest),
			options: opts,
		};
		generatedPlaces.push({
			slug,
			name,
			basis: "ballot_box",
			unit_numbers: [`00${i + 1}`],
			contests: [placeContest],
		});
		generatedPlaceListEntries.push({
			...structuredClone(placesList.places[0]),
			slug,
			name,
			entitled: 320 + i * 15,
			entitled_in: "bundestagswahl-2025",
		});
		generatedPfEntries.push({
			slug,
			name,
			basis: "ballot_box",
			comparable: !isMissing,
			reason: isMissing ? missingReason : null,
		});

		// Write individual place detail JSON for the first 3 places + missing place (plus keep oberdorf/seefeld/erlenhagen-mitte)
		const pd = structuredClone(templatePlaceDetail);
		pd.slug = slug;
		pd.name = name;
		await writeFile(path.join(base, `places/${slug}.json`), JSON.stringify(pd), "utf8");
	}

	btw25.places = generatedPlaces;
	placesList.places = generatedPlaceListEntries;

	// Build places_findings with ranked places (strongest down) and missing_places.
	const visibleOpts = baseSecond.options.filter((o) => !o.folded);
	const spreads = visibleOpts.map((opt) => {
		const present = [];
		const missing = [];
		for (const pl of generatedPlaces) {
			const match = pl.contests[0].options.find((o) => o.printed_name === opt.printed_name);
			if (!match || match.share_percent === null) {
				missing.push({ slug: pl.slug, name: pl.name, reason: missingReason });
			} else {
				present.push({ slug: pl.slug, name: pl.name, share_percent: match.share_percent, votes: match.votes });
			}
		}
		present.sort((a, b) => b.share_percent - a.share_percent);
		const muniOpt = (baseBbSecond ?? baseSecond).options.find((o) => o.printed_name === opt.printed_name);
		return {
			party_key: opt.party_key,
			printed_name: opt.printed_name,
			printed_short: opt.printed_short,
			places: present,
			missing_places: missing,
			ranking_municipality: {
				share_percent: muniOpt?.share_percent ?? opt.share_percent,
				votes: muniOpt?.votes ?? opt.votes,
			},
			ranking_municipality_reason: null,
			ranking_references: [],
			ranking_references_reason: null,
			lowest: present.length > 0 ? [present.at(-1)] : [],
			highest: present.length > 0 ? [present[0]] : [],
			municipality: { share_percent: muniOpt?.share_percent ?? opt.share_percent, votes: muniOpt?.votes ?? opt.votes },
			references: [],
		};
	});

	btw25.places_findings = [
		{
			contest: "second_vote",
			basis: "ballot_box",
			shared_basis: "ballot_box",
			comparable: true,
			comparison_reason: null,
			places: generatedPfEntries,
			places_count: generatedPlaces.filter((p) => p.slug !== missingSlug).length,
			led: [
				{
					party_key: visibleOpts[0].party_key,
					printed_name: visibleOpts[0].printed_name,
					printed_short: visibleOpts[0].printed_short,
					count: generatedPlaces.filter((p) => p.slug !== missingSlug).length,
					places: generatedPlaces
						.filter((p) => p.slug !== missingSlug)
						.map((p) => ({ slug: p.slug, name: p.name, tied: false })),
				},
			],
			parties: spreads,
		},
	];

	// Optionally convert gemeindewahl-2023 into a 2-place mixed-basis election (1 ballot_box, 1 all).
	if (includeMixedElection) {
		const gwPath = path.join(base, "elections/gemeindewahl-2023.json");
		const gw = JSON.parse(await readFile(gwPath, "utf8"));
		const mixedReason = {
			de: "Die Orte wurden auf unterschiedlichen Zählgrundlagen gezählt; sie können nicht nebeneinander verglichen werden.",
			en: "The places were counted on different counting bases and cannot be compared side by side.",
		};
		const p0 = { ...structuredClone(gw.places[0]), slug: "ort-01", name: LONG_PLACE_30, basis: "ballot_box" };
		const p1 = {
			...structuredClone(gw.places[1]),
			slug: "ort-02",
			name: "Timmdorf-Ost",
			basis: "all",
			contests: gw.places[1].contests.map((c) => ({ ...c, turnout: { ...c.turnout, basis: "all" } })),
		};
		gw.places = [p0, p1];
		gw.places_findings = [
			{
				contest: "single",
				basis: "unknown",
				shared_basis: "mixed",
				comparable: false,
				comparison_reason: mixedReason,
				places: [
					{ slug: p0.slug, name: p0.name, basis: "ballot_box", comparable: false, reason: mixedReason },
					{ slug: p1.slug, name: p1.name, basis: "all", comparable: false, reason: mixedReason },
				],
				places_count: 2,
				led: [],
				parties: gw.result[0].options
					.filter((o) => !o.folded)
					.map((opt) => ({
						party_key: opt.party_key,
						printed_name: opt.printed_name,
						printed_short: opt.printed_short,
						places: [],
						missing_places: [
							{ slug: p0.slug, name: p0.name, reason: mixedReason },
							{ slug: p1.slug, name: p1.name, reason: mixedReason },
						],
						ranking_municipality: null,
						ranking_municipality_reason: mixedReason,
						ranking_references: [],
						ranking_references_reason: mixedReason,
						lowest: [],
						highest: [],
						municipality: null,
						references: [],
					})),
			},
		];
		await writeFile(gwPath, JSON.stringify(gw), "utf8");
	}

	await writeFile(catPath, JSON.stringify(cat), "utf8");
	await writeFile(btw25Path, JSON.stringify(btw25), "utf8");
	await writeFile(placesListPath, JSON.stringify(placesList), "utf8");

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Stress build (${placeCount} places) failed:\n${res.stdout}\n${res.stderr}`);
	return distDir;
}

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for wa-ux-places browser tests");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-wa-ux-places-"));
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? "";
});

after(async () => {
	await browser?.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

test("30 places + 9 parties (incl. Wählergemeinschaft & 30-char place): < 60 KB compressed, zero overflow at 320px/200%, WCAG 2.2 AA, and clean print pagination", async () => {
	const distDir = await buildStressFixture({ placeCount: 30, includeMissingPlace: false, includeMixedElection: false });

	// Requirement 2: place page stays under 60 KB compressed with 30 places!
	for (const rel of ["ort/ort-01/index.html", "en/place/ort-01/index.html"]) {
		const buf = await readFile(path.join(distDir, rel));
		const gz = gzipSync(buf, { level: 9 }).byteLength;
		const br = brotliCompressSync(buf).byteLength;
		assert.ok(gz < 60 * 1024, `${rel}: gzip size ${gz} bytes >= 60 KB with 30 places`);
		assert.ok(br < 60 * 1024, `${rel}: brotli size ${br} bytes >= 60 KB with 30 places`);
	}

	const server = await startStaticServer(distDir);
	try {
		// 1. Election page with 30 places & 9 parties at 320 px (all folds open) and 390 px @ 200% text.
		await browser.setViewport(320, 844);
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const el320 = await browser.eval(`(() => {
			for (const d of document.querySelectorAll("details")) d.open = true;
			const pbp = document.querySelector("[data-places-by-party]");
			const cardRect = pbp.getBoundingClientRect();
			const pills = [...pbp.querySelectorAll(".pbp-pill")];
			const activePanel = [...pbp.querySelectorAll("[data-pbp-panel]")].find(
				(el) => getComputedStyle(el).display !== "none",
			);
			const placeRows = [...activePanel.querySelectorAll("[data-pbp-place-row]")];
			const shares = placeRows.map((r) =>
				Number.parseFloat(r.querySelector(".pbp-share").textContent.replace(",", ".")),
			);
			const ordered = shares.every((v, i) => i === 0 || shares[i - 1] >= v);
			const longLink = placeRows.find((r) => r.textContent.includes(${JSON.stringify(LONG_PLACE_30)}))?.querySelector("a");
			const leavesCard = [...pbp.querySelectorAll(".pbp-pill, .pbp-row, .pbp-name")].some(
				(el) => el.getBoundingClientRect().right > cardRect.right + 1,
			);
			return {
				partyCount: pills.length,
				hasWg: pills.some((p) => p.textContent.includes(${JSON.stringify(LONG_PARTY_WG)})),
				placeCount: placeRows.length,
				ordered,
				longLinkHref: longLink?.getAttribute("href") ?? "",
				leavesCard,
				overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
			};
		})()`);
		assert.equal(el320.partyCount, 9, "All 9 unfolded parties offered in radio group");
		assert.equal(el320.hasWg, true, "Wählergemeinschaft party appears in radio group");
		assert.equal(el320.placeCount, 30, "All 30 places appear by name");
		assert.equal(el320.ordered, true, "30 places ordered from strongest down");
		assert.equal(el320.longLinkHref, "/ort/ort-01/");
		assert.equal(el320.leavesCard, false, "No pill or 30-char place name leaves its card at 320 px");
		assert.equal(el320.overflow, false, "Zero horizontal overflow at 320 px with all folds open");

		// 390 px @ 200% text scaling on election (with all folds open!) and place pages
		for (const route of ["/wahl/bundestagswahl-2025/", "/ort/ort-01/"]) {
			await browser.setViewport(390, 844);
			await browser.goto(`${server.origin}${route}`);
			const zoom = await browser.eval(`(() => {
				document.documentElement.style.fontSize = "200%";
				for (const d of document.querySelectorAll("details")) d.open = true;
				const otherRadio = document.querySelector("[data-cmp-kind='other_place']");
				if (otherRadio) {
					otherRadio.checked = true;
					otherRadio.dispatchEvent(new Event("change", { bubbles: true }));
				}
				return {
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
				};
			})()`);
			assert.equal(zoom.overflow, false, `${route} @ 390px 200% text with folds open must not scroll sideways`);
		}

		// Light & dark axe WCAG 2.2 AA on 30-place election & place pages
		for (const route of ["/wahl/bundestagswahl-2025/", "/ort/ort-01/"]) {
			await browser.setViewport(1280, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
				const violations = await runAxe();
				assert.deepEqual(violations, [], `${route} (${theme}) axe violations`);
			}
		}

		// Real multi-page PDF print check (Page.printToPDF + pdftotext -bbox):
		// proves the 30-place list breaks across pages with zero overlapping words and names the chosen party.
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const pickedParty = await browser.eval(`(() => {
			const opt = document.querySelectorAll("[data-places-by-party] .pbp-opt")[1];
			opt.click();
			return opt.querySelector(".pbp-pill-name").textContent.trim();
		})()`);
		const pdf = await browser.send("Page.printToPDF", { printBackground: true, preferCSSPageSize: false });
		const pdfPath = path.join(tmpBase, "places-30.pdf");
		await writeFile(pdfPath, Buffer.from(pdf.data, "base64"));
		const bboxXml = execFileSync("pdftotext", ["-bbox", pdfPath, "-"], { encoding: "utf8" });
		const pageBlocks = [...bboxXml.matchAll(/<page\b[^>]*>([\s\S]*?)<\/page>/g)].map((m) => m[1]);
		assert.ok(pageBlocks.length >= 2, `30-place PDF must span >= 2 pages, got ${pageBlocks.length}`);
		const overlaps = [];
		for (let pIdx = 0; pIdx < pageBlocks.length; pIdx += 1) {
			const words = [
				...pageBlocks[pIdx].matchAll(/xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">([^<]*)/g),
			].map((m) => ({ x0: +m[1], y0: +m[2], x1: +m[3], y1: +m[4], text: m[5] }));
			for (let i = 0; i < words.length; i += 1) {
				for (let j = i + 1; j < words.length; j += 1) {
					const a = words[i];
					const b = words[j];
					const ox = Math.min(a.x1, b.x1) - Math.max(a.x0, b.x0);
					const oy = Math.min(a.y1, b.y1) - Math.max(a.y0, b.y0);
					if (ox > 1 && oy > 0.5 * Math.min(a.y1 - a.y0, b.y1 - b.y0)) {
						overlaps.push({ page: pIdx + 1, a: a.text, b: b.text });
					}
				}
			}
		}
		assert.deepEqual(overlaps, [], `Printed 30-place PDF overlaps: ${JSON.stringify(overlaps.slice(0, 5))}`);
		const pdfText = execFileSync("pdftotext", [pdfPath, "-"], { encoding: "utf8" });
		assert.ok(pdfText.includes(pickedParty), `Printed 30-place PDF must name chosen party "${pickedParty}"`);
		assert.ok(pdfText.includes("Ganz Erlenhagen"), "Printed 30-place PDF must include municipality row");
		assert.ok(pdfText.includes("Gemeindeteil 30"), "Printed 30-place PDF must include the 30th place");
	} finally {
		await server.close();
	}
});

test("9 places with a missing-figures place, 2 places on different bases, URL hash persistence, and without-JS select switching", async () => {
	const distDir = await buildStressFixture({ placeCount: 9, includeMissingPlace: true, includeMixedElection: true });
	const server = await startStaticServer(distDir);
	try {
		// 1. Missing-figures place (ort-09): listed in missing_places with reason, never 0%, omitted from select!
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const missingCheck = await browser.eval(`(() => {
			const panel0 = document.querySelector("[data-pbp-panel='0']");
			const rankedSlugs = [...panel0.querySelectorAll("[data-pbp-place-row]")].map((r) => r.dataset.pbpPlaceRow);
			const missingItem = panel0.querySelector("[data-pbp-missing-place='ort-09']");
			return {
				rankedCount: rankedSlugs.length,
				missingInRanked: rankedSlugs.includes("ort-09"),
				missingText: missingItem?.textContent?.trim() ?? "",
			};
		})()`);
		assert.equal(missingCheck.rankedCount, 8);
		assert.equal(missingCheck.missingInRanked, false, "Place without figures must not appear as a bar");
		assert.match(missingCheck.missingText, /keine Zahlen/);

		// 2. Two places on different bases (gemeindewahl-2023): no cross-basis ranking, no "Anderer Ort" on place page!
		await browser.goto(`${server.origin}/wahl/gemeindewahl-2023/`);
		const mixedEl = await browser.eval(`(() => ({
			panelCount: document.querySelectorAll("[data-places-by-party] [data-pbp-panel]").length,
			reason: document.querySelector("[data-pbp-comparison-reason]")?.textContent?.trim() ?? "",
			hasDirectTable: Boolean(document.querySelector("[data-places-table-direct] [data-places-table]")),
		}))()`);
		assert.equal(mixedEl.panelCount, 0, "Mixed-basis places must not be ranked together");
		assert.match(mixedEl.reason, /unterschiedlichen Zählgrundlagen/);
		assert.equal(mixedEl.hasDirectTable, true);

		await browser.goto(`${server.origin}/ort/ort-01/gemeinde/`);
		const mixedPlace = await browser.eval(`(() => ({
			otherRadios: document.querySelectorAll("[data-cmp-kind='other_place']").length,
			otherSelects: document.querySelectorAll("[data-other-place-select]").length,
		}))()`);
		assert.equal(mixedPlace.otherRadios, 0, "Different-basis place must not offer Anderer Ort");
		assert.equal(mixedPlace.otherSelects, 0);

		// 3. Place page with 8 comparable places: ort-09 omitted from select, URL hash keeps party + year + place, old links work!
		await browser.goto(`${server.origin}/ort/ort-01/`);
		const placeOpts = await browser.eval(`(() => {
			const sel = document.querySelector("[data-other-place-select]");
			return [...sel.options].map((o) => o.value);
		})()`);
		assert.equal(placeOpts.length, 7, "7 other comparable places (excludes self and missing-figures ort-09)");
		assert.equal(placeOpts.includes("ort-09"), false, "Place without figures excluded from Anderer Ort select");

		// Choose Anderer Ort -> ort-04, then highlight CDU in YearsPicture -> hash keeps both!
		const hashFlow = await browser.eval(`(async () => {
			const otherRadio = document.querySelector("[data-cmp-kind='other_place']");
			const otherLabel = document.querySelector("label[for='" + otherRadio.id + "']");
			otherLabel.click();
			const sel = document.querySelector("[data-other-place-select]");
			sel.value = "ort-04";
			sel.dispatchEvent(new Event("change", { bubbles: true }));
			const hashAfterPlace = location.hash;

			const cduRadio = document.querySelector(".yp-p[data-yp-party-key='cdu']");
			cduRadio.checked = true;
			cduRadio.dispatchEvent(new Event("change", { bubbles: true }));
			const hashAfterParty = location.hash;

			// Switch comparison back to municipality -> drops -ort-04, keeps #cdu-<year>!
			const muniRadio = document.querySelector("[data-cmp-kind='municipality']");
			muniRadio.checked = true;
			muniRadio.dispatchEvent(new Event("change", { bubbles: true }));
			const hashAfterMuni = location.hash;

			return { hashAfterPlace, hashAfterParty, hashAfterMuni };
		})()`);
		assert.match(hashFlow.hashAfterPlace, /^#alle-\d{4}-ort-04$/);
		assert.match(hashFlow.hashAfterParty, /^#cdu-\d{4}-ort-04$/);
		assert.match(hashFlow.hashAfterMuni, /^#cdu-\d{4}$/);

		// Reload from another page with combined hash #cdu-2021-ort-04 -> restores BOTH YearsPicture AND Anderer Ort!
		await browser.goto(`${server.origin}/orte/`);
		await browser.goto(`${server.origin}/ort/ort-01/#cdu-2021-ort-04`);
		const restored = await browser.eval(`(() => ({
			otherChecked: document.querySelector("[data-cmp-kind='other_place']")?.checked ?? false,
			selectedPlace: document.querySelector("[data-other-place-select]")?.value ?? "",
			ypParty: document.querySelector(".yp-p:checked")?.dataset.ypPartyKey ?? "",
			ypYear: document.querySelector(".yp-y:checked")?.dataset.ypYearToken ?? "",
			visibleCellText: [...document.querySelector("[data-party-rows] .pr-row").querySelectorAll("[data-cmp-cell]")]
				.filter((el) => getComputedStyle(el).display !== "none")
				.map((el) => el.textContent.replace(/\\s+/g, " ").trim()),
		}))()`);
		assert.equal(restored.otherChecked, true);
		assert.equal(restored.selectedPlace, "ort-04");
		assert.equal(restored.ypParty, "cdu");
		assert.equal(restored.ypYear, "2021");
		assert.equal(restored.visibleCellText.length, 1);
		assert.match(restored.visibleCellText[0], /Gemeindeteil 04/);

		// Old link #cdu-2021 keeps working cleanly without triggering other_place!
		await browser.goto(`${server.origin}/orte/`);
		await browser.goto(`${server.origin}/ort/ort-01/#cdu-2021`);
		const oldLink = await browser.eval(`(() => ({
			muniChecked: document.querySelector("[data-cmp-kind='municipality']")?.checked ?? false,
			otherChecked: document.querySelector("[data-cmp-kind='other_place']")?.checked ?? false,
			ypParty: document.querySelector(".yp-p:checked")?.dataset.ypPartyKey ?? "",
			ypYear: document.querySelector(".yp-y:checked")?.dataset.ypYearToken ?? "",
		}))()`);
		assert.equal(oldLink.muniChecked, true);
		assert.equal(oldLink.otherChecked, false);
		assert.equal(oldLink.ypParty, "cdu");
		assert.equal(oldLink.ypYear, "2021");

		// Election page URL hash restores chosen party!
		await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/#spd`);
		const elHash = await browser.eval(`(() => {
			const visible = [...document.querySelectorAll("[data-places-by-party] [data-pbp-panel]")].filter(
				(el) => getComputedStyle(el).display !== "none",
			);
			return {
				count: visible.length,
				key: visible[0]?.dataset.pbpPartyKey ?? "",
			};
		})()`);
		assert.equal(elHash.count, 1);
		assert.equal(elHash.key, "spd");

		// 4. Without JavaScript: "Anderer Ort" radio + <select> switch cells & ticks purely via CSS :has()!
		await withoutScript(browser, async (page) => {
			await page.setViewport(390, 844);
			await page.goto(`${server.origin}/ort/ort-01/`);
			const noJsPlace = await page.eval(`(() => {
				const otherRadio = document.querySelector("[data-cmp-kind='other_place']");
				const otherLabel = document.querySelector("label[for='" + otherRadio.id + "']");
				otherLabel.click();
				const wrapVisible = getComputedStyle(document.querySelector("[data-other-place-wrap]")).display !== "none";
				const sel = document.querySelector("[data-other-place-select]");
				const row0 = document.querySelector("[data-party-rows] .pr-row");
				const firstText = [...row0.querySelectorAll("[data-cmp-cell]")]
					.filter((el) => getComputedStyle(el).display !== "none")
					.map((el) => el.textContent.replace(/\\s+/g, " ").trim());
				sel.selectedIndex = 2;
				const thirdText = [...row0.querySelectorAll("[data-cmp-cell]")]
					.filter((el) => getComputedStyle(el).display !== "none")
					.map((el) => el.textContent.replace(/\\s+/g, " ").trim());
				const thirdTicks = [...row0.querySelectorAll("[data-cmp-tick]")]
					.filter((el) => getComputedStyle(el).display !== "none").length;
				return { wrapVisible, firstText, thirdText, thirdTicks };
			})()`);
			assert.equal(noJsPlace.wrapVisible, true, "Select must appear without JS when Anderer Ort is checked");
			assert.equal(noJsPlace.firstText.length, 1);
			assert.equal(noJsPlace.thirdText.length, 1);
			assert.notEqual(
				noJsPlace.thirdText[0],
				noJsPlace.firstText[0],
				"Changing select switches visible other-place cell without JS",
			);
			assert.equal(noJsPlace.thirdTicks, 1, "Exactly one tick visible for the chosen other place without JS");
		});
	} finally {
		await server.close();
	}
});
