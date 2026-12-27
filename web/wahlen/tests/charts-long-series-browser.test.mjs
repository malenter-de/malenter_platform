// 16-election, 50-year stress test (1975–2025) at 320 px and 1280 px.
// Builds an isolated synthetic API copy with 16 federal elections over 50 years,
// verifies zero label overlap (X ticks, end labels, and dense Gains & Losses
// value labels across multiple chosen years), unified tick thinning, touch
// target minimums, selectability of all 16 elections, zero overflow, and axe.

import assert from "node:assert/strict";
import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import path from "node:path";
import { after, before, test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, loadAxeCoreSource, startStaticServer } from "./helpers/chrome.mjs";

const ARS = "039990001001";
const YEARS = [1975, 1978, 1981, 1984, 1988, 1991, 1994, 1998, 2002, 2005, 2009, 2013, 2017, 2020, 2022, 2025];
const PARTIES = [
	{ key: "cdu", short: "CDU", name: "Christlich Demokratische Union Deutschlands" },
	{ key: "spd", short: "SPD", name: "Sozialdemokratische Partei Deutschlands" },
	{ key: "fdp", short: "FDP", name: "Freie Demokratische Partei" },
	{ key: "gruene", short: "GRÜNE", name: "BÜNDNIS 90/DIE GRÜNEN" },
	{ key: "die-linke", short: "Die Linke", name: "Die Linke" },
	{ key: "afd", short: "AfD", name: "Alternative für Deutschland" },
];

const SHARE_TABLE = {
	cdu: [44.2, 42.1, 45.0, 41.3, 39.8, 40.5, 36.2, 34.1, 38.4, 35.9, 33.1, 41.8, 34.0, 29.5, 26.8, 31.2],
	spd: [41.5, 42.8, 38.0, 39.2, 37.5, 35.8, 38.9, 41.2, 36.7, 33.5, 23.8, 26.9, 21.4, 24.0, 27.6, 19.4],
	fdp: [8.1, 9.4, 7.2, 8.9, 10.2, 8.4, 6.8, 6.4, 7.8, 9.8, 14.9, 5.1, 11.4, 10.6, 11.9, 5.2],
	gruene: [null, null, 5.2, 6.8, 7.9, 8.6, 9.2, 8.7, 9.6, 10.2, 11.5, 9.4, 10.8, 14.2, 15.1, 13.8],
	"die-linke": [null, null, null, null, null, 2.4, 3.8, 4.5, 4.1, 7.8, 10.4, 7.6, 8.5, 6.9, 4.9, 7.1],
	afd: [null, null, null, null, null, null, null, null, null, null, null, 4.8, 10.1, 11.2, 10.4, 18.6],
};

function createSixteenElectionApi(targetDir) {
	rmSync(targetDir, { recursive: true, force: true });
	cpSync(fixtureApiDir, targetDir, { recursive: true });

	const areaRoot = path.join(targetDir, "v1/elections", ARS);
	const catPath = path.join(targetDir, "v1/elections", `${ARS}.json`);
	const catalogue = JSON.parse(readFileSync(catPath, "utf8"));
	const templateElection = JSON.parse(readFileSync(path.join(areaRoot, "elections/bundestagswahl-2025.json"), "utf8"));
	const historyPath = path.join(areaRoot, "history/federal.json");
	const history = JSON.parse(readFileSync(historyPath, "utf8"));

	const validTotal = 4000;
	const entitled = 5000;

	// Replace federal elections in catalogue with 16 synthetic elections (newest-first).
	const nonFederal = catalogue.elections.filter((e) => e.kind !== "federal");
	const newFederalCatalogue = YEARS.map((yr, idx) => ({
		slug: `bundestagswahl-${yr}`,
		kind: "federal",
		date: `${yr}-09-${String(12 + (idx % 12)).padStart(2, "0")}`,
		round: 1,
		title: { de: `Bundestagswahl ${yr}`, en: `Federal election ${yr}` },
		result_status: "final",
		coverage: "districts",
	})).reverse();
	catalogue.elections = [...newFederalCatalogue, ...nonFederal].sort((a, b) => b.date.localeCompare(a.date));
	writeFileSync(catPath, JSON.stringify(catalogue, null, 2));

	// Build each of the 16 election detail JSON files.
	for (let i = 0; i < YEARS.length; i++) {
		const yr = YEARS[i];
		const slug = `bundestagswahl-${yr}`;
		const prevSlug = i > 0 ? `bundestagswahl-${YEARS[i - 1]}` : null;
		const nextSlug = i + 1 < YEARS.length ? `bundestagswahl-${YEARS[i + 1]}` : null;
		const date = `${yr}-09-${String(12 + (i % 12)).padStart(2, "0")}`;
		const uncomparedMid = yr === 2005;

		const options = [];
		for (const p of PARTIES) {
			const share = SHARE_TABLE[p.key][i];
			if (share === null) continue;
			const votes = Math.round((share / 100) * validTotal);
			const prevShare = i > 0 ? SHARE_TABLE[p.key][i - 1] : null;
			const prevVotes = prevShare !== null ? Math.round((prevShare / 100) * validTotal) : null;
			let comparison;
			if (i === 0) {
				comparison = {
					with: null,
					points: null,
					votes: null,
					reason: { de: "Erste erfasste Wahl dieser Art.", en: "First recorded election of this kind." },
				};
			} else if (uncomparedMid) {
				comparison = {
					with: null,
					points: null,
					votes: null,
					reason: {
						de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
						en: "This election's source does not state whether postal votes are included.",
					},
				};
			} else if (prevShare === null || prevVotes === null) {
				comparison = {
					with: null,
					points: null,
					votes: null,
					reason: { de: "Trat bei der vorherigen Wahl nicht an.", en: "Did not stand in the previous election." },
				};
			} else {
				comparison = {
					with: prevSlug,
					points: Math.round((share - prevShare) * 10) / 10,
					votes: votes - prevVotes,
					reason: null,
				};
			}
			options.push({
				printed_name: p.name,
				printed_short: p.short,
				kind: "list",
				party_key: p.key,
				votes,
				share_percent: share,
				comparison,
				folded: false,
			});
		}
		options.sort((a, b) => b.votes - a.votes);

		const detail = structuredClone(templateElection);
		detail.election = {
			slug,
			kind: "federal",
			date,
			round: 1,
			title: { de: `Bundestagswahl ${yr}`, en: `Federal election ${yr}` },
			result_status: "final",
			coverage: "districts",
		};
		detail.previous = prevSlug;
		detail.next = nextSlug;
		detail.result = [
			{
				kind: "second_vote",
				leads: true,
				question: null,
				votes_per_voter: 1,
				turnout: {
					basis: "all",
					entitled,
					voters: 4050,
					turnout_percent: 81,
					ballot_box_percent: null,
					with_card: 900,
					with_card_percent: 18,
					invalid: 50,
					valid: validTotal,
				},
				options,
			},
		];
		detail.places = [];
		writeFileSync(path.join(areaRoot, "elections", `${slug}.json`), JSON.stringify(detail, null, 2));
	}

	// Build 16-election federal history using the fixture turnout point shape.
	const turnoutPointTpl = structuredClone(history.turnout.points.at(-1));
	history.turnout.points = YEARS.map((yr, i) => ({
		...structuredClone(turnoutPointTpl),
		election: `bundestagswahl-${yr}`,
		date: `${yr}-09-${String(12 + (i % 12)).padStart(2, "0")}`,
		joined: i > 0,
		break_reason: null,
	}));
	history.series = PARTIES.map((p) => ({
		party: { key: p.key, short_name: p.short, name: p.name, kind: "party" },
		contest: "second_vote",
		folded: false,
		points: YEARS.flatMap((yr, i) => {
			const share = SHARE_TABLE[p.key][i];
			if (share === null) return [];
			const prevShare = i > 0 ? SHARE_TABLE[p.key][i - 1] : null;
			return [
				{
					election: `bundestagswahl-${yr}`,
					date: `${yr}-09-${String(12 + (i % 12)).padStart(2, "0")}`,
					basis: "all",
					votes: Math.round((share / 100) * validTotal),
					share_percent: share,
					joined: prevShare !== null,
					break_reason: null,
				},
			];
		}),
	}));
	writeFileSync(historyPath, JSON.stringify(history, null, 2));
}

const tempRoot = path.join(pkgRoot, `.astro/test-long-series-${process.pid}`);
const tempApiDir = path.join(tempRoot, "api");
const tempDistDir = path.join(tempRoot, "dist");
let axeSource = null;
let server;
let browser;

before(async () => {
	mkdirSync(tempRoot, { recursive: true });
	createSixteenElectionApi(tempApiDir);
	const res = runWahlenBuild(tempApiDir, tempDistDir, {
		WAHLEN_INSTANCE_FILE: path.join(path.dirname(fixtureApiDir), "instance.toml"),
	});
	assert.equal(res.status, 0, `16-election astro build failed:\n${res.stdout}\n${res.stderr}`);
	server = await startStaticServer(tempDistDir);
	browser = await launchCdpBrowser(findHeadlessChrome());
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	await browser?.close();
	await server?.close();
	rmSync(tempRoot, { recursive: true, force: true });
});

test("16-election 50-year series at 320, 390, 768, 1280 px: zero pairwise text overlap across every chosen year and unit, width-independent targets, axe clean", async () => {
	for (const width of [320, 390, 768, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/verlauf/bundestag/`);

		if (width === 320 || width === 1280) {
			for (const theme of ["light", "dark"]) {
				await browser.eval(`(() => { document.documentElement.dataset.theme = ${JSON.stringify(theme)}; })()`);
				const overflow = await browser.eval(
					"document.documentElement.scrollWidth > document.documentElement.clientWidth",
				);
				assert.equal(overflow, false, `Overflow on 16-election page at ${width}px (${theme})`);

				await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
				const violations = await browser.eval(`(async () => {
					const res = await window.axe.run(document, { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] } });
					return res.violations.map((v) => ({ id: v.id, nodes: v.nodes.length }));
				})()`);
				assert.deepEqual(violations, [], `axe violations on 16-election page at ${width}px (${theme})`);
			}
		}

		await browser.eval('(() => { document.documentElement.dataset.theme = "light"; })()');
		const geom = await browser.eval(`(() => {
			function boxesOverlap(a, b, pad = 0.5) {
				return !(a.right <= b.left + pad || b.right <= a.left + pad || a.bottom <= b.top + pad || b.bottom <= a.top + pad);
			}
			function checkPairwise(els) {
				const rects = els
					.filter((el) => !el.classList.contains("gl-absent-dot") && getComputedStyle(el).display !== "none" && getComputedStyle(el).visibility !== "hidden")
					.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }))
					.filter((x) => x.r.width > 0 && x.r.height > 0);
				const overlaps = [];
				for (let i = 0; i < rects.length; i++) {
					for (let j = i + 1; j < rects.length; j++) {
						if (boxesOverlap(rects[i].r, rects[j].r)) {
							overlaps.push([rects[i].text, rects[j].text]);
						}
					}
				}
				return { count: rects.length, texts: rects.map((x) => x.text), overlaps };
			}

			const scope = document.querySelector("[data-chart-scope]");
			const visibleSvg = [...scope.querySelectorAll('[data-chart-unit-panel="share"] svg.line-chart-svg')].find(
				(s) => getComputedStyle(s).display !== "none",
			);
			const lineXTicks = checkPairwise([...visibleSvg.querySelectorAll(".axis-x")]);
			const endLabels = checkPairwise([...visibleSvg.querySelectorAll(".end-label")]);
			const targets = [...visibleSvg.querySelectorAll("[data-chart-year-target]")];
			visibleSvg.scrollIntoView({ block: "center" });
			const vb = visibleSvg.viewBox.baseVal;
			const sr = visibleSvg.getBoundingClientRect();
			const scale = sr.width / vb.width;
			const targetMetrics = targets.map((g) => {
				const key = g.getAttribute("data-chart-year-target");
				const r = g.querySelector("rect").getBoundingClientRect();
				const cursor = visibleSvg.querySelector('[data-chart-cursor="' + key + '"]');
				const x = sr.left + parseFloat(cursor.getAttribute("x1")) * scale;
				return { key, x, left: r.left, right: r.right, top: r.top, bottom: r.bottom, w: r.width, h: r.height };
			});
			const targetOverlaps = [];
			for (let i = 1; i < targetMetrics.length; i++) {
				if (targetMetrics[i - 1].right > targetMetrics[i].left + 0.5) {
					targetOverlaps.push([targetMetrics[i - 1].key, targetMetrics[i].key]);
				}
			}
			const missedHits = [];
			for (const tm of targetMetrics) {
				const hit = document.elementFromPoint((tm.left + tm.right) / 2, (tm.top + tm.bottom) / 2)?.closest("[data-chart-year-target]");
				const hitKey = hit?.getAttribute("data-chart-year-target") ?? null;
				if (hitKey !== tm.key) missedHits.push({ expected: tm.key, got: hitKey });
			}
			const prevStep = scope.querySelector("[data-chart-step='prev']");
			const nextStep = scope.querySelector("[data-chart-step='next']");
			const prevBox = prevStep.getBoundingClientRect();
			const nextBox = nextStep.getBoundingClientRect();

			// H3: check EVERY ONE of the 16 chosen years across ALL visible <text> elements of every field in BOTH units.
			const checkAllFields = (unit) => {
				const issues = [];
				for (const fieldSvg of scope.querySelectorAll('[data-gl-unit-panel="' + unit + '"] svg.gl-svg')) {
					const allCheck = checkPairwise([...fieldSvg.querySelectorAll("text")]);
					if (allCheck.overlaps.length > 0) issues.push({ unit, overlaps: allCheck.overlaps });
				}
				return issues;
			};

			const selectedKeys = [];
			const heights = new Set();
			const glOverlaps = [];
			const recordCurrentYear = () => {
				const active = scope.querySelector("[data-chart-readout].is-active")?.getAttribute("data-chart-readout");
				selectedKeys.push(active);
				heights.add(Math.round(scope.querySelector("[data-chart-readout-box]").getBoundingClientRect().height));
				scope.querySelector('[data-gl-unit-btn="pp"]').click();
				for (const issue of checkAllFields("pp")) glOverlaps.push({ year: active, ...issue });
				scope.querySelector('[data-gl-unit-btn="votes"]').click();
				for (const issue of checkAllFields("votes")) glOverlaps.push({ year: active, ...issue });
				scope.querySelector('[data-gl-unit-btn="pp"]').click();
			};
			recordCurrentYear();
			while (!prevStep.disabled) {
				prevStep.click();
				recordCurrentYear();
			}

			// H3: in > 8 election fields, missing comparisons use hollow marks on the zero line + legend below.
			const missingMarks = scope.querySelectorAll('[data-gl-unit-panel="pp"] .gl-missing-mark').length;
			const missingWordsInDense = scope.querySelectorAll('[data-gl-unit-panel="pp"] .gl-missing-word').length;
			const markLegend = scope.querySelector("[data-gl-missing-legend]")?.textContent?.trim() ?? "";

			scope.querySelector('[data-chart-unit-btn="votes"]').click();
			const visibleVotesSvg = [...scope.querySelectorAll('[data-chart-unit-panel="votes"] svg.line-chart-svg')].find(
				(s) => getComputedStyle(s).display !== "none",
			);
			const votesXTicks = checkPairwise([...visibleVotesSvg.querySelectorAll(".axis-x")]);
			const votesEndLabels = checkPairwise([...visibleVotesSvg.querySelectorAll(".end-label")]);

			return {
				lineXTicks,
				endLabels,
				votesXTicks,
				votesEndLabels,
				targetMetrics,
				targetOverlaps,
				missedHits,
				stepperSizes: [Math.round(prevBox.width), Math.round(prevBox.height), Math.round(nextBox.width), Math.round(nextBox.height)],
				selectedKeys,
				heights: [...heights],
				glOverlaps,
				missingMarks,
				missingWordsInDense,
				markLegend,
			};
		})()`);

		assert.deepEqual(geom.lineXTicks.overlaps, [], `LineChart X-ticks overlapped at ${width}px`);
		assert.deepEqual(geom.votesXTicks.overlaps, [], `Votes LineChart X-ticks overlapped at ${width}px`);
		assert.equal(geom.lineXTicks.texts[0], "1975");
		assert.equal(geom.lineXTicks.texts.at(-1), "2025");
		assert.ok(geom.lineXTicks.count < 16);
		assert.deepEqual(geom.endLabels.overlaps, [], `LineChart end labels overlapped at ${width}px`);
		assert.deepEqual(geom.votesEndLabels.overlaps, [], `Votes LineChart end labels overlapped at ${width}px`);
		assert.equal(geom.targetMetrics.length, 16);
		assert.deepEqual(geom.targetOverlaps, [], `H2: 16-election year targets overlapped at ${width}px`);
		assert.deepEqual(geom.missedHits, [], `H2: year target missed elementFromPoint at ${width}px`);
		// Width-independent H2 rule: >= 24 px wherever neighbours are >= 24 px apart; shared gap + 44 px steppers otherwise.
		for (let i = 0; i < geom.targetMetrics.length; i++) {
			const tm = geom.targetMetrics[i];
			assert.ok(tm.h >= 44, `Target ${tm.key} height ${tm.h} < 44px at ${width}px`);
			const prevGap = i > 0 ? tm.x - geom.targetMetrics[i - 1].x : Infinity;
			const nextGap = i + 1 < geom.targetMetrics.length ? geom.targetMetrics[i + 1].x - tm.x : Infinity;
			if (Math.min(prevGap, nextGap) >= 24) {
				assert.ok(tm.w >= 23.8, `H2 (${width}px): ${tm.key} width ${tm.w} < 24px despite >= 24px neighbour gap`);
			}
		}
		for (const s of geom.stepperSizes) {
			assert.ok(s >= 44, `Stepper button size ${s} < 44px at ${width}px`);
		}
		assert.equal(new Set(geom.selectedKeys).size, 16, `Every one of 16 elections must be selectable at ${width}px`);
		assert.equal(geom.heights.length, 1, `Readout height must stay constant across all 16 elections at ${width}px`);
		assert.deepEqual(
			geom.glOverlaps,
			[],
			`H3 (${width}px): Gains & Losses text overlaps across all 16 chosen years & both units: ${JSON.stringify(geom.glOverlaps.slice(0, 5))}`,
		);
		assert.ok(
			geom.missingMarks > 0,
			`H3 (${width}px): dense >8-bar fields must render hollow marks for missing comparisons`,
		);
		assert.equal(
			geom.missingWordsInDense,
			0,
			`H3 (${width}px): dense >8-bar fields must not print colliding missing words`,
		);
		assert.ok(geom.markLegend.length > 10, `H3 (${width}px): dense hollow mark must be explained once below`);
	}
});
