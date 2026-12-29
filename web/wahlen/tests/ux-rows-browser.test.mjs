// Browser tests for the unified PartyRows, larger-area references, CountingBasis,
// headline finding sentences, PlacesStripChart, 320 px longest-name zero-overlap
// geometry, and 390 px default-state page height limits.
// Uses an invented cloned fixture (never mutating tests/fixture/) with another
// state name, two reference areas (state + country with CDU/CSU alliance),
// zero reference areas with references_reason, vanished parties, and a long
// party name.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const ARS = "039990001001";
const LONG_PARTY_NAME = "Bündnis Sahra Wagenknecht – Vernunft und Gerechtigkeit";
const STATE_KEY = "990000000000";
const COUNTRY_KEY = "000000000000";

let tmpBase;
let distDir;
let server;
let browser;
let axeSource;

function buildInventedReferences(contest, allianceReason, isBallotBox) {
	const makeOpts = (withAlliance) =>
		contest.options.map((opt) => ({
			party_key: withAlliance && opt.party_key === "cdu" ? null : opt.party_key,
			alliance_key: withAlliance && opt.party_key === "cdu" ? "cdu_csu" : null,
			printed_short: withAlliance && opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
			votes: opt.votes !== null ? opt.votes * 100 : null,
			share_percent:
				opt.share_percent !== null
					? Number(Math.max(0.5, opt.share_percent - (withAlliance ? 2.2 : 1.1)).toFixed(1))
					: null,
		}));

	const makeRefContest = (withAlliance, turnoutPct) => ({
		kind: contest.kind,
		turnout: {
			basis: isBallotBox ? "ballot_box" : "all",
			entitled: 100000,
			voters: 62000,
			turnout_percent: isBallotBox ? null : turnoutPct,
			ballot_box_percent: isBallotBox ? turnoutPct : null,
			with_card: null,
			with_card_percent: null,
			valid: 61500,
			invalid: 500,
		},
		options: makeOpts(withAlliance),
	});

	return [
		{
			area: { level: "state", key: STATE_KEY, name: { de: "Nordland", en: "Nordland" } },
			result: isBallotBox ? [] : [makeRefContest(false, 80.5)],
			ballot_box_result: [makeRefContest(false, 56.2)],
			reason: null,
			source_id: "src-nordland",
		},
		{
			area: { level: "country", key: COUNTRY_KEY, name: { de: "Republik", en: "Republic" } },
			result: isBallotBox ? [] : [makeRefContest(true, 79.4)],
			ballot_box_result: [makeRefContest(true, 55.1)],
			reason: allianceReason,
			source_id: "src-republic",
		},
	];
}

async function prepareInventedApi(apiDir) {
	const allianceReason = {
		de: "CDU und CSU treten nie im selben Bundesland an; im übergeordneten Vergleich werden ihre Stimmen zusammen als CDU/CSU gezählt.",
		en: "CDU and CSU never stand in the same state; their votes are counted together as CDU/CSU.",
	};

	const btwPath = path.join(apiDir, `v1/elections/${ARS}/elections/bundestagswahl-2025.json`);
	const btw = JSON.parse(await readFile(btwPath, "utf8"));
	const secondVote = btw.result[0];
	const bbSecond = btw.ballot_box_result[0];

	// Make BSW carry the longest party name in the fixture so 320 px wrapping is stressed.
	const bswOpt = secondVote.options.find((o) => o.party_key === "bsw");
	if (bswOpt) {
		bswOpt.printed_name = LONG_PARTY_NAME;
		bswOpt.printed_short = LONG_PARTY_NAME;
	}
	const bbBsw = bbSecond?.options.find((o) => o.party_key === "bsw");
	if (bbBsw) {
		bbBsw.printed_name = LONG_PARTY_NAME;
		bbBsw.printed_short = LONG_PARTY_NAME;
	}

	// Attach 2 invented reference areas (Nordland + Republik with CDU/CSU alliance).
	btw.references = buildInventedReferences(secondVote, allianceReason, false);
	for (const opt of secondVote.options) {
		const base = opt.share_percent ?? 0;
		opt.against = [
			{
				area_key: STATE_KEY,
				name: opt.printed_short ?? opt.printed_name,
				share_percent: Number(Math.max(0.5, base - 1.1).toFixed(1)),
				points: 1.1,
				reason: null,
			},
			{
				area_key: COUNTRY_KEY,
				name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
				share_percent: Number(Math.max(0.5, base - 2.2).toFixed(1)),
				points: 2.2,
				reason: opt.party_key === "cdu" ? allianceReason : null,
			},
		];
	}
	if (bbSecond) {
		for (const opt of bbSecond.options) {
			const base = opt.share_percent ?? 0;
			opt.against = [
				{
					area_key: STATE_KEY,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 1.0).toFixed(1)),
					points: 1.0,
					reason: null,
				},
				{
					area_key: COUNTRY_KEY,
					name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
					share_percent: Number(Math.max(0.5, base - 2.0).toFixed(1)),
					points: 2.0,
					reason: opt.party_key === "cdu" ? allianceReason : null,
				},
			];
		}
	}

	// Add vanished party & larger-area findings to bundestagswahl-2025 second_vote.
	secondVote.findings = {
		...secondVote.findings,
		gone: [
			{
				party_key: "piraten",
				printed_name: "PIRATEN",
				printed_short: "PIRATEN",
				share_percent: 1.2,
				votes: 48,
			},
		],
		against: [
			{
				area_key: STATE_KEY,
				most_above: [
					{
						option: {
							party_key: "cdu",
							printed_name: "CDU",
							printed_short: "CDU",
							share_percent: secondVote.options[0].share_percent,
							votes: secondVote.options[0].votes,
						},
						points: 1.1,
						against_name: "CDU",
						against_share_percent: Number((secondVote.options[0].share_percent - 1.1).toFixed(1)),
					},
				],
				most_below: [
					{
						option: {
							party_key: "spd",
							printed_name: "SPD",
							printed_short: "SPD",
							share_percent: secondVote.options[1].share_percent,
							votes: secondVote.options[1].votes,
						},
						points: -1.4,
						against_name: "SPD",
						against_share_percent: Number((secondVote.options[1].share_percent + 1.4).toFixed(1)),
					},
				],
			},
			{
				area_key: COUNTRY_KEY,
				most_above: [
					{
						option: {
							party_key: "cdu",
							printed_name: "CDU",
							printed_short: "CDU",
							share_percent: secondVote.options[0].share_percent,
							votes: secondVote.options[0].votes,
						},
						points: 2.2,
						against_name: "CDU/CSU",
						against_share_percent: Number((secondVote.options[0].share_percent - 2.2).toFixed(1)),
					},
				],
				most_below: [],
			},
		],
	};

	// Attach municipality + reference marks on places (including Oberdorf) and places_findings.
	for (const place of btw.places) {
		const pc = place.contests.find((c) => c.kind === secondVote.kind);
		if (!pc) continue;
		const pBsw = pc.options.find((o) => o.party_key === "bsw");
		if (pBsw) {
			pBsw.printed_name = LONG_PARTY_NAME;
			pBsw.printed_short = LONG_PARTY_NAME;
		}
		for (const opt of pc.options) {
			const base = opt.share_percent ?? 0;
			opt.against = [
				{
					area_key: btw.area.ars,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 0.8).toFixed(1)),
					points: 0.8,
					reason: null,
				},
				{
					area_key: STATE_KEY,
					name: opt.printed_short ?? opt.printed_name,
					share_percent: Number(Math.max(0.5, base - 1.5).toFixed(1)),
					points: 1.5,
					reason: null,
				},
				{
					area_key: COUNTRY_KEY,
					name: opt.party_key === "cdu" ? "CDU/CSU" : (opt.printed_short ?? opt.printed_name),
					share_percent: Number(Math.max(0.5, base - 2.5).toFixed(1)),
					points: 2.5,
					reason: opt.party_key === "cdu" ? allianceReason : null,
				},
			];
		}
		pc.findings = {
			...pc.findings,
			against: [
				{
					area_key: btw.area.ars,
					most_above: [
						{
							option: {
								party_key: "cdu",
								printed_name: "CDU",
								printed_short: "CDU",
								share_percent: pc.options[0].share_percent,
								votes: pc.options[0].votes,
							},
							points: 2.8,
							against_name: "CDU",
							against_share_percent: 29.2,
						},
					],
					most_below: [],
				},
			],
		};
	}

	if (btw.places_findings?.[0]) {
		for (const p of btw.places_findings[0].parties) {
			if (p.party_key === "bsw") {
				p.printed_name = LONG_PARTY_NAME;
				p.printed_short = LONG_PARTY_NAME;
			}
			const muniShare = p.municipality?.share_percent ?? 10;
			p.references = [
				{
					area_key: STATE_KEY,
					name: p.printed_short ?? p.printed_name,
					share_percent: Number(Math.max(0.5, muniShare - 1.0).toFixed(1)),
					votes: 50000,
				},
				{
					area_key: COUNTRY_KEY,
					name: p.party_key === "cdu" ? "CDU/CSU" : (p.printed_short ?? p.printed_name),
					share_percent: Number(Math.max(0.5, muniShare - 2.0).toFixed(1)),
					votes: 200000,
				},
			];
		}
	}
	await writeFile(btwPath, JSON.stringify(btw, null, 2), "utf8");

	// Give europawahl-2024 zero reference areas and an explicit bilingual references_reason.
	const euPath = path.join(apiDir, `v1/elections/${ARS}/elections/europawahl-2024.json`);
	const eu = JSON.parse(await readFile(euPath, "utf8"));
	eu.references = [];
	eu.references_reason = {
		de: "Für diese Wahl liegt kein übergeordnetes Vergleichsergebnis in derselben Zählgrundlage vor.",
		en: "No larger-area comparison on the same counting basis is published for this election.",
	};
	await writeFile(euPath, JSON.stringify(eu, null, 2), "utf8");

	// Populate history/federal.json reference_series so desktop sparklines draw a dotted reference line (M2).
	const histPath = path.join(apiDir, `v1/elections/${ARS}/history/federal.json`);
	const hist = JSON.parse(await readFile(histPath, "utf8"));
	const secondSeries = hist.series.filter((s) => s.contest === "second_vote");
	hist.reference_series = [
		{
			area: { level: "country", key: COUNTRY_KEY, name: { de: "Republik", en: "Republic" } },
			series: secondSeries.map((s) => ({
				...structuredClone(s),
				points: s.points.map((pt) => ({
					...pt,
					share_percent: pt.share_percent !== null ? Number(Math.max(0.5, pt.share_percent - 2.0).toFixed(1)) : null,
					printed_name: s.party.key === "cdu" ? "CDU/CSU" : null,
				})),
			})),
		},
	];
	await writeFile(histPath, JSON.stringify(hist, null, 2), "utf8");
}

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary for ux-rows browser tests");

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	tmpBase = await mkdtemp(path.join(astroCache, "test-ux-rows-"));
	const apiDir = path.join(tmpBase, "api");
	distDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await prepareInventedApi(apiDir);

	const res = runWahlenBuild(apiDir, distDir);
	assert.equal(res.status, 0, `Invented-fixture build failed:\n${res.stdout}\n${res.stderr}`);

	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loadedAxe = await loadAxeCoreSource();
	axeSource = loadedAxe?.source ?? "";
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
	if (tmpBase) await rm(tmpBase, { recursive: true, force: true });
});

async function runAxe() {
	await browser.eval(`if (!window.axe) { ${axeSource} }`);
	return browser.eval(`(async () => {
		const res = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
		});
		return res.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
	})()`);
}

test("Req 2, 4, 5, 6: Invented 2-area (Nordland + Republik) & 0-area fixtures render without hardcoded names", async () => {
	await browser.setViewport(1280, 900);

	// 1. Election page with 2 invented larger areas + CDU/CSU alliance + vanished party.
	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const deCheck = await browser.eval(`(() => {
		const text = document.querySelector("main").textContent;
		const partyRows = document.querySelector("[data-party-rows]");
		const strip = document.querySelector("[data-places-strip]");
		const basisTexts = [...document.querySelectorAll("[data-counting-basis]")].map((el) => el.textContent);
		const refMarks = partyRows.querySelectorAll("[data-ref-mark]").length;
		const triangles = partyRows.querySelectorAll('[data-ref-shape="triangle"]').length;
		const diamonds = partyRows.querySelectorAll('[data-ref-shape="diamond"]').length;
		const stripRefMarks = strip.querySelectorAll("[data-strip-ref-mark]").length;
		const tableFold = strip.querySelector("[data-places-table-fold]");
		const refRowsInTable = [...tableFold.querySelectorAll("tr.is-reference th")].map((th) => th.textContent.trim());
		const vanishedText = partyRows.querySelector("[data-vanished-parties]")?.textContent ?? "";
		const sparkScaleEl = partyRows.querySelector("[data-spark-scale]");
		const sparkScaleVisible = Boolean(sparkScaleEl && getComputedStyle(sparkScaleEl).display !== "none");
		const sparkScaleText = sparkScaleEl?.textContent?.trim() ?? "";
		const sparkScaleMax = partyRows.dataset.sparkScaleMax ?? "";
		const sparkRefLegendEl = partyRows.querySelector("[data-legend-spark-ref]");
		const sparkRefLegendVisible = Boolean(sparkRefLegendEl && getComputedStyle(sparkRefLegendEl).display !== "none");
		const sparkRefLegendText = sparkRefLegendEl?.textContent?.trim() ?? "";
		return {
			hasNordland: text.includes("Nordland"),
			hasRepublik: text.includes("Republik"),
			hasAllianceInBasis: basisTexts.some((t) => t.includes("CDU/CSU")),
			stripBasisMentionsBothAreas: (basisTexts[1] ?? "").includes("Nordland") && (basisTexts[1] ?? "").includes("Republik"),
			refMarks,
			triangles,
			diamonds,
			stripRefMarks,
			refRowsInTable,
			vanishedText,
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
			sparkScaleVisible,
			sparkScaleText,
			sparkScaleMax,
			sparkRefLegendVisible,
			sparkRefLegendText,
		};
	})()`);
	assert.equal(deCheck.hasNordland, true, "Invented state name Nordland must render from API");
	assert.equal(deCheck.hasRepublik, true, "Invented country name Republik must render from API");
	assert.equal(deCheck.hasAllianceInBasis, true, "CDU/CSU alliance explanation must appear in CountingBasis");
	assert.equal(deCheck.stripBasisMentionsBothAreas, true, "Ballot-box CountingBasis must name both larger areas");
	assert.ok(
		deCheck.triangles >= 5 && deCheck.diamonds >= 5,
		"Two reference areas use distinct triangle & diamond marks",
	);
	assert.ok(deCheck.stripRefMarks >= 10, "Place strip draws reference marks for both invented areas");
	assert.equal(deCheck.refRowsInTable.length, 2, "Folded places table includes one row per larger area");
	assert.match(deCheck.vanishedText, /PIRATEN/, "Vanished party sentence must appear below party rows");
	assert.equal(deCheck.partyListCount, 1, "Party list appears exactly once on election page");
	assert.equal(deCheck.sparkScaleVisible, true, "M2: desktop sparkline scale must be visible at 1280px");
	assert.ok(
		deCheck.sparkScaleMax && deCheck.sparkScaleText.includes(deCheck.sparkScaleMax),
		`M2: sparkline axis must print sparkline max "${deCheck.sparkScaleMax}", got "${deCheck.sparkScaleText}"`,
	);
	assert.equal(deCheck.sparkRefLegendVisible, true, "M2: dotted sparkline reference line must have a legend entry");
	assert.match(
		deCheck.sparkRefLegendText,
		/Republik[\s\S]*CDU\/CSU/,
		`M2: sparkline reference legend must name Republik and CDU/CSU, got "${deCheck.sparkRefLegendText}"`,
	);

	// 2. English election page translates Republik -> Republic from API.
	await browser.goto(`${server.origin}/en/election/bundestagswahl-2025/`);
	const enText = await browser.eval(`document.querySelector("main").textContent`);
	assert.ok(enText.includes("Nordland") && enText.includes("Republic"), "EN election page uses EN area names");

	// 3. Zero-reference-areas election shows references_reason cleanly with zero reference marks.
	await browser.goto(`${server.origin}/wahl/europawahl-2024/`);
	const zeroRef = await browser.eval(`(() => ({
		reason: document.querySelector("[data-references-reason]")?.textContent?.trim() ?? "",
		refMarks: document.querySelectorAll("[data-ref-mark]").length,
	}))()`);
	assert.match(zeroRef.reason, /kein übergeordnetes Vergleichsergebnis/);
	assert.equal(zeroRef.refMarks, 0);

	// 4. Place page shows BOTH municipality tick AND reference marks on the same bar, and opens with headline sentences.
	await browser.goto(`${server.origin}/ort/oberdorf/`);
	const placeCheck = await browser.eval(`(() => {
		const pr = document.querySelector("[data-party-rows]");
		const findings = document.querySelector("[data-place-findings]")?.textContent ?? "";
		return {
			partyListCount: document.querySelectorAll("[data-party-rows]").length,
			hasFindings: findings.length > 20,
			muniMarks: pr.querySelectorAll("[data-muni-mark]").length,
			refMarks: pr.querySelectorAll("[data-ref-mark]").length,
			hasBasisAbove: Boolean(pr.querySelector("[data-counting-basis]")),
			hasAllPlacesLink: Boolean(document.querySelector('[data-place-all-places-link]')),
		};
	})()`);
	assert.equal(placeCheck.partyListCount, 1, "Party list appears exactly once on place page");
	assert.equal(placeCheck.hasFindings, true, "Place page opens with headline finding sentences");
	assert.ok(placeCheck.muniMarks >= 5, "Place page draws municipality tick on every row");
	assert.ok(placeCheck.refMarks >= 10, "Place page draws reference marks beside municipality tick");
	assert.equal(placeCheck.hasBasisAbove, true, "Counting basis stands above place PartyRows");
	assert.equal(placeCheck.hasAllPlacesLink, true, "Place page links to all places of the election");
});

test("Req 7: At 320 px with the longest party name, zero marks overlap any letter and bars share one 0-based scale", async () => {
	await browser.setViewport(320, 844);
	for (const route of ["/wahl/bundestagswahl-2025/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const geom = await browser.eval(`(() => {
			const block = document.querySelector("[data-party-rows]");
			const scaleMax = Number(block.dataset.barScaleMax);
			const bars = [...block.querySelectorAll(".pr-bar-fill")];
			const allStartAtZero = bars.length > 0 && bars.every((r) => r.getAttribute("x") === "0");
			const names = [...block.querySelectorAll(".pr-list > .pr-row .pr-name")];
			const hasLongName = names.some((n) => n.textContent.trim().length >= 45);
			const overlaps = [];
			for (const row of block.querySelectorAll(".pr-list > .pr-row")) {
				const labels = [...row.querySelectorAll(".pr-name, .pr-share")].map((el) => ({
					text: el.textContent.trim().slice(0, 24),
					r: el.getBoundingClientRect(),
				}));
				const marks = [...row.querySelectorAll(".pr-ref-mark, .pr-muni-tick")].map((el) => ({
					kind: el.className,
					r: el.getBoundingClientRect(),
				}));
				for (const m of marks) {
					for (const l of labels) {
						const hitX = m.r.left < l.r.right && m.r.right > l.r.left;
						const hitY = m.r.top < l.r.bottom && m.r.bottom > l.r.top;
						if (hitX && hitY) overlaps.push({ kind: m.kind, label: l.text });
					}
				}
			}
			const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
			const sparkScaleHidden = [...block.querySelectorAll("[data-spark-scale]")].every(
				(el) => getComputedStyle(el).display === "none",
			);
			const sparkLegendHidden = [...block.querySelectorAll("[data-legend-spark-ref]")].every(
				(el) => getComputedStyle(el).display === "none",
			);
			return { scaleMax, allStartAtZero, hasLongName, overlaps, overflow, sparkScaleHidden, sparkLegendHidden };
		})()`);
		assert.ok([50, 75, 100].includes(geom.scaleMax), `${route}: bar scale max ${geom.scaleMax} must be 50, 75, or 100`);
		assert.equal(geom.allStartAtZero, true, `${route}: every bar must start at x=0`);
		assert.equal(geom.hasLongName, true, `${route}: expected longest party name in fixture`);
		assert.deepEqual(geom.overlaps, [], `${route} @ 320px: marks overlapped letters: ${JSON.stringify(geom.overlaps)}`);
		assert.equal(geom.overflow, false, `${route} @ 320px: zero horizontal overflow`);
		assert.equal(geom.sparkScaleHidden, true, `${route} @ 320px: sparkline scale must stay hidden on phones`);
		assert.equal(
			geom.sparkLegendHidden,
			true,
			`${route} @ 320px: sparkline reference legend must stay hidden on phones`,
		);
	}
});

test("Req 9 & Picture rules: 390 px default heights (< 4500 / < 5000), axe-core light/dark, and without-script completeness", async () => {
	await browser.setViewport(390, 844);

	await browser.goto(`${server.origin}/`);
	const startHeight = await browser.eval(`document.documentElement.scrollHeight`);
	assert.ok(startHeight < 5000, `Start page height at 390px is ${startHeight} px (must be < 5000 px)`);

	await browser.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
	const electionHeight = await browser.eval(`document.documentElement.scrollHeight`);
	assert.ok(electionHeight < 4500, `Election page height at 390px is ${electionHeight} px (must be < 4500 px)`);

	// Light and dark axe-core & zero overflow across 320, 390, 768, 1280 px on Start, Election, and Place.
	for (const route of ["/", "/wahl/bundestagswahl-2025/", "/ort/oberdorf/"]) {
		for (const width of [320, 390, 768, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			for (const theme of ["light", "dark"]) {
				await browser.eval(`document.documentElement.dataset.theme = ${JSON.stringify(theme)}`);
				const overflow = await browser.eval(
					`document.documentElement.scrollWidth > document.documentElement.clientWidth`,
				);
				assert.equal(overflow, false, `${route} (${theme} @ ${width}px) overflows horizontally`);
				const violations = await runAxe();
				assert.deepEqual(violations, [], `${route} (${theme} @ ${width}px) axe violations`);
			}
		}
	}

	// Without script: Start, Election, and Place remain complete with folded details interactive natively.
	await withoutScript(browser, async (page) => {
		await page.setViewport(390, 844);
		await page.goto(`${server.origin}/wahl/bundestagswahl-2025/`);
		const noJs = await page.eval(`(() => ({
			rows: document.querySelectorAll("[data-party-rows] .pr-list > [data-party-row]").length,
			hasBasis: Boolean(document.querySelector("[data-counting-basis]")),
			hasFoldedTable: Boolean(document.querySelector("[data-places-table-fold] table")),
			selectHidden: getComputedStyle(document.querySelector("[data-places-strip] [data-chart-control]")).display === "none",
		}))()`);
		assert.ok(noJs.rows >= 5);
		assert.equal(noJs.hasBasis, true);
		assert.equal(noJs.hasFoldedTable, true);
		assert.equal(noJs.selectHidden, true);
	});
});
