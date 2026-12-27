// Headless Chromium tests reproducing and verifying input/review-round-1.md
// findings and input/decisions.md rules:
// - H1: <= 8 elections show every bar value & every year, omit Y scale/unit/lines, >= 11 px
// - H2: >= 24 px at 320 px for <= 8 elections; width-independent Voronoi+gap rule on turnout
// - M1: two-line long end label next to equal value at 390 & 768 px: disjoint, inside SVG
// - M2: every visible [data-chart-scope] button and readout link >= 44 px tall
// - L1: narrow primary and extra-parties fold charts share identical Y-axis ticks (share & votes)

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const ARS = "039990001001";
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

async function buildSyntheticVariant(prefix, mutateFn) {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, prefix));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	await cp(fixtureApiDir, apiDir, { recursive: true });
	await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
	await mutateFn(apiDir);
	const res = runWahlenBuild(apiDir, outDir);
	assert.equal(res.status, 0, `${prefix} build failed:\n${res.stderr}`);
	const srv = await startStaticServer(outDir);
	return {
		origin: srv.origin,
		close: async () => {
			await srv.close();
			await rm(tmpBase, { recursive: true, force: true });
		},
	};
}

/** Generate a 7-election federal history (6 comparison bars, with -12.4 and +1234 values) + 7th party + close turnout dates. */
async function mutateSevenElectionFixture(apiDir) {
	const areaRoot = path.join(apiDir, "v1/elections", ARS);
	const catPath = path.join(apiDir, "v1/elections", `${ARS}.json`);
	const cat = JSON.parse(await readFile(catPath, "utf8"));
	const tpl = JSON.parse(await readFile(path.join(areaRoot, "elections/bundestagswahl-2025.json"), "utf8"));
	const histPath = path.join(areaRoot, "history/federal.json");
	const hist = JSON.parse(await readFile(histPath, "utf8"));
	const turnoutPath = path.join(areaRoot, "turnout.json");
	const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));

	const years = [2002, 2005, 2009, 2013, 2017, 2021, 2025];
	const dates = ["2002-09-22", "2005-09-18", "2009-09-27", "2013-09-22", "2017-09-24", "2021-09-26", "2025-02-23"];
	const shares = {
		cdu: [41.6, 41.1, 34.5, 42.3, 36.8, 24.4, 30.7],
		spd: [40.1, 34.7, 24.0, 27.1, 21.6, 27.8, 17.4],
		fdp: [8.2, 11.8, 19.7, 7.3, 14.0, 12.7, 5.5],
		gruene: [7.5, 7.2, 11.3, 9.2, 11.1, 16.5, 13.7],
		"die-linke": [1.4, 4.3, 7.4, 5.0, 6.8, 3.3, 6.5],
		afd: [null, null, null, 4.8, 7.5, 6.7, 18.1],
		bsw: [null, null, null, null, null, null, 4.2],
	};
	const partyMeta = [
		{ key: "cdu", short: "CDU", name: "Christlich Demokratische Union Deutschlands" },
		{ key: "spd", short: "SPD", name: "Sozialdemokratische Partei Deutschlands" },
		{ key: "fdp", short: "FDP", name: "Freie Demokratische Partei" },
		{ key: "gruene", short: "GRÜNE", name: "BÜNDNIS 90/DIE GRÜNEN" },
		{ key: "die-linke", short: "Die Linke", name: "Die Linke" },
		{ key: "afd", short: "AfD", name: "Alternative für Deutschland" },
		{ key: "bsw", short: "BSW", name: "Bündnis Sahra Wagenknecht" },
	];
	const valid = 10000;
	const nonFed = cat.elections.filter((e) => e.kind !== "federal");
	const newFed = years
		.map((yr, i) => ({
			slug: `bundestagswahl-${yr}`,
			kind: "federal",
			date: dates[i],
			round: 1,
			title: { de: `Bundestagswahl ${yr}`, en: `Federal election ${yr}` },
			result_status: "final",
			coverage: "districts",
		}))
		.reverse();
	cat.elections = [...newFed, ...nonFed].sort((a, b) => b.date.localeCompare(a.date));
	await writeFile(catPath, JSON.stringify(cat, null, 2));

	for (let i = 0; i < years.length; i++) {
		const yr = years[i];
		const slug = `bundestagswahl-${yr}`;
		const prevSlug = i > 0 ? `bundestagswahl-${years[i - 1]}` : null;
		const nextSlug = i + 1 < years.length ? `bundestagswahl-${years[i + 1]}` : null;
		const opts = [];
		for (const p of partyMeta) {
			const s = shares[p.key][i];
			if (s === null) continue;
			const v = Math.round((s / 100) * valid);
			const ps = i > 0 ? shares[p.key][i - 1] : null;
			const pv = ps !== null ? Math.round((ps / 100) * valid) : null;
			const comparison =
				i === 0
					? {
							with: null,
							points: null,
							votes: null,
							reason: { de: "Erste erfasste Wahl dieser Art.", en: "First recorded election of this kind." },
						}
					: ps === null || pv === null
						? {
								with: null,
								points: null,
								votes: null,
								reason: { de: "Trat bei der vorherigen Wahl nicht an.", en: "Did not stand in the previous election." },
							}
						: { with: prevSlug, points: Math.round((s - ps) * 10) / 10, votes: v - pv, reason: null };
			opts.push({
				printed_name: p.name,
				printed_short: p.short,
				kind: "list",
				party_key: p.key,
				votes: v,
				share_percent: s,
				comparison,
				folded: false,
			});
		}
		opts.sort((a, b) => b.votes - a.votes);
		const d = structuredClone(tpl);
		d.election = {
			slug,
			kind: "federal",
			date: dates[i],
			round: 1,
			title: { de: `Bundestagswahl ${yr}`, en: `Federal election ${yr}` },
			result_status: "final",
			coverage: "districts",
		};
		d.previous = prevSlug;
		d.next = nextSlug;
		d.result = [{ ...d.result[0], kind: "second_vote", options: opts }];
		d.places = [];
		await writeFile(path.join(areaRoot, "elections", `${slug}.json`), JSON.stringify(d, null, 2));
	}

	const ptTpl = structuredClone(hist.turnout.points.at(-1));
	hist.turnout.points = years.map((yr, i) => ({
		...structuredClone(ptTpl),
		election: `bundestagswahl-${yr}`,
		date: dates[i],
		joined: i > 0,
		break_reason: null,
	}));
	hist.series = partyMeta.map((p) => ({
		party: { key: p.key, short_name: p.short, name: p.name, kind: "party" },
		contest: "second_vote",
		folded: false,
		points: years.flatMap((yr, i) => {
			const s = shares[p.key][i];
			if (s === null) return [];
			const ps = i > 0 ? shares[p.key][i - 1] : null;
			return [
				{
					election: `bundestagswahl-${yr}`,
					date: dates[i],
					basis: "all",
					votes: Math.round((s / 100) * valid),
					share_percent: s,
					joined: ps !== null,
					break_reason: null,
				},
			];
		}),
	}));
	await writeFile(histPath, JSON.stringify(hist, null, 2));

	// Add two elections months apart on turnout (2009-06-07 & 2009-09-27) alongside well-spaced federal dates.
	const fedTurnout = turnout.series.find((s) => s.kind === "federal");
	const euroTurnout = turnout.series.find((s) => s.kind === "european");
	if (fedTurnout && euroTurnout) {
		const fTpl = structuredClone(fedTurnout.points.at(-1));
		fedTurnout.points = years.map((yr, i) => ({
			...structuredClone(fTpl),
			election: `bundestagswahl-${yr}`,
			date: dates[i],
			joined: i > 0,
			break_reason: null,
		}));
		const eTpl = structuredClone(euroTurnout.points.at(-1));
		euroTurnout.points = [
			{ ...structuredClone(eTpl), election: "europawahl-2024", date: "2009-06-07", joined: false, break_reason: null },
			{ ...structuredClone(eTpl), election: "europawahl-2024", date: "2019-05-26", joined: true, break_reason: null },
			{ ...structuredClone(eTpl), election: "europawahl-2024", date: "2024-06-09", joined: true, break_reason: null },
		];
		await writeFile(turnoutPath, JSON.stringify(turnout, null, 2));
	}
}

test("H1, H2, L1: 6-bar GainsLosses shows every value/year without Y scale, >= 24px targets at 320px, shared extra scale", async () => {
	const site = await buildSyntheticVariant("test-r2-h1h2l1-", mutateSevenElectionFixture);
	try {
		for (const width of [320, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${site.origin}/verlauf/bundestag/`);

			const res = await browser.eval(`(() => {
				const scope = document.querySelector("[data-chart-scope]");
				const checkField = (svg) => {
					const vb = svg.viewBox.baseVal;
					const rect = svg.getBoundingClientRect();
					const scale = rect.width / vb.width;
					const vals = [...svg.querySelectorAll(".gl-val")].filter((t) => getComputedStyle(t).display !== "none");
					const years = [...svg.querySelectorAll(".gl-axis-x")].filter((t) => getComputedStyle(t).display !== "none");
					const yAxisTexts = [...svg.querySelectorAll(".gl-axis-y, .gl-axis-unit")];
					const nonZeroGrid = [...svg.querySelectorAll(".gl-grid-line:not(.gl-zero-line)")];
					const allTexts = [...svg.querySelectorAll("text")].filter((t) => !t.classList.contains("gl-absent-dot") && getComputedStyle(t).display !== "none");
					let minPx = Infinity;
					const rects = allTexts.map((t) => {
						const px = parseFloat(getComputedStyle(t).fontSize) * scale;
						if (px < minPx) minPx = px;
						return { text: t.textContent.trim(), r: t.getBoundingClientRect() };
					});
					const overlaps = [];
					for (let i = 0; i < rects.length; i++) {
						for (let j = i + 1; j < rects.length; j++) {
							const a = rects[i].r;
							const b = rects[j].r;
							if (!(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5)) {
								overlaps.push([rects[i].text, rects[j].text]);
							}
						}
					}
					return { valCount: vals.length, yearCount: years.length, yAxisCount: yAxisTexts.length, nonZeroGrid: nonZeroGrid.length, minPx: Number(minPx.toFixed(2)), overlaps };
				};

				const cduPp = checkField(scope.querySelector('[data-gl-party="cdu"] [data-gl-unit-panel="pp"] svg.gl-svg'));
				scope.querySelector('[data-gl-unit-btn="votes"]').click();
				const cduVotes = checkField(scope.querySelector('[data-gl-party="cdu"] [data-gl-unit-panel="votes"] svg.gl-svg'));

				// H2: measure rendered target widths on the visible LineChart SVG.
				const lineSvg = [...scope.querySelectorAll('[data-chart-unit-panel="share"] svg.line-chart-svg')].find(
					(s) => getComputedStyle(s).display !== "none",
				);
				lineSvg.scrollIntoView({ block: "center" });
				const targets = [...lineSvg.querySelectorAll("[data-chart-year-target]")].map((g) => {
					const r = g.querySelector("rect").getBoundingClientRect();
					return { key: g.getAttribute("data-chart-year-target"), w: Number(r.width.toFixed(1)), h: Number(r.height.toFixed(1)) };
				});

				// L1: compare Y ticks of narrow primary and narrow extra charts in share and votes.
				let l1ShareTicks = null;
				let l1VotesTicks = null;
				if (${width} <= 390) {
					const extraShare = scope.querySelector('[data-chart-unit-panel="share"] [data-narrow-extra-series]');
					extraShare.open = true;
					l1ShareTicks = {
						main: [...scope.querySelectorAll('[data-chart-unit-panel="share"] .chart-svg-narrow .axis-y')].map((t) => t.textContent.trim()),
						extra: [...extraShare.querySelectorAll('.chart-svg-narrow-extra .axis-y')].map((t) => t.textContent.trim()),
					};
					scope.querySelector('[data-chart-unit-btn="votes"]').click();
					const extraVotes = scope.querySelector('[data-chart-unit-panel="votes"] [data-narrow-extra-series]');
					extraVotes.open = true;
					l1VotesTicks = {
						main: [...scope.querySelectorAll('[data-chart-unit-panel="votes"] .chart-svg-narrow .axis-y')].map((t) => t.textContent.trim()),
						extra: [...extraVotes.querySelectorAll('.chart-svg-narrow-extra .axis-y')].map((t) => t.textContent.trim()),
					};
				}
				return { cduPp, cduVotes, targets, l1ShareTicks, l1VotesTicks };
			})()`);

			// H1 assertions (6 bars in CDU: every bar has its value & year, no Y scale, >= 11 px, zero overlap).
			assert.equal(res.cduPp.valCount, 6, `H1 (${width}px pp): expected all 6 bar values, got ${res.cduPp.valCount}`);
			assert.equal(res.cduPp.yearCount, 6, `H1 (${width}px pp): expected all 6 years, got ${res.cduPp.yearCount}`);
			assert.equal(res.cduPp.yAxisCount, 0, `H1 (${width}px pp): <=8 bars must omit Y-axis numbers and unit`);
			assert.equal(res.cduPp.nonZeroGrid, 0, `H1 (${width}px pp): <=8 bars must omit non-zero Y grid lines`);
			assert.ok(res.cduPp.minPx >= 11, `H1 (${width}px pp): text ${res.cduPp.minPx}px < 11px`);
			assert.deepEqual(
				res.cduPp.overlaps,
				[],
				`H1 (${width}px pp): text overlaps ${JSON.stringify(res.cduPp.overlaps)}`,
			);

			assert.equal(res.cduVotes.valCount, 6, `H1 (${width}px votes): expected all 6 bar values`);
			assert.equal(res.cduVotes.yearCount, 6, `H1 (${width}px votes): expected all 6 years`);
			assert.equal(res.cduVotes.yAxisCount, 0, `H1 (${width}px votes): <=8 bars must omit Y-axis numbers and unit`);
			assert.ok(res.cduVotes.minPx >= 11, `H1 (${width}px votes): text ${res.cduVotes.minPx}px < 11px`);
			assert.deepEqual(
				res.cduVotes.overlaps,
				[],
				`H1 (${width}px votes): text overlaps ${JSON.stringify(res.cduVotes.overlaps)}`,
			);

			// H2 assertion: 7-election history has >= 24 px target width even at 320 px!
			for (const tm of res.targets) {
				assert.ok(tm.h >= 44, `H2 (${width}px): target ${tm.key} height ${tm.h} < 44px`);
				assert.ok(tm.w >= 24, `H2 (${width}px): 7-election target ${tm.key} width ${tm.w} < 24px`);
			}

			// L1 assertion: narrow primary and extra fold share one scale in both share and votes.
			if (width <= 390) {
				assert.deepEqual(
					res.l1ShareTicks.extra,
					res.l1ShareTicks.main,
					"L1: narrow share charts must share one Y scale",
				);
				assert.deepEqual(
					res.l1VotesTicks.extra,
					res.l1VotesTicks.main,
					"L1: narrow votes charts must share one Y scale",
				);
			}
		}

		// H2 turnout rule (width-independent): wherever neighbours are >= 24 px apart, band >= 24 px; zero overlap.
		for (const width of [320, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${site.origin}/wahlbeteiligung/`);
			const turnoutTargets = await browser.eval(`(() => {
				const scope = document.querySelector("[data-chart-scope]");
				const svg = [...scope.querySelectorAll("svg.line-chart-svg")].find((s) => getComputedStyle(s).display !== "none");
				const vb = svg.viewBox.baseVal;
				const sr = svg.getBoundingClientRect();
				const scale = sr.width / vb.width;
				const list = [...svg.querySelectorAll("[data-chart-year-target]")].map((g) => {
					const r = g.querySelector("rect").getBoundingClientRect();
					const key = g.getAttribute("data-chart-year-target");
					const cursor = svg.querySelector('[data-chart-cursor="' + key + '"]');
					const x = sr.left + parseFloat(cursor.getAttribute("x1")) * scale;
					return { key, x, left: r.left, right: r.right, w: r.width, h: r.height };
				});
				return list;
			})()`);
			for (let i = 0; i < turnoutTargets.length; i++) {
				const curr = turnoutTargets[i];
				assert.ok(curr.h >= 44, `H2 turnout (${width}px): ${curr.key} height < 44px`);
				if (i > 0) {
					assert.ok(turnoutTargets[i - 1].right <= curr.left + 0.5, `H2 turnout (${width}px): overlap`);
				}
				const prevGap = i > 0 ? curr.x - turnoutTargets[i - 1].x : Infinity;
				const nextGap = i + 1 < turnoutTargets.length ? turnoutTargets[i + 1].x - curr.x : Infinity;
				if (Math.min(prevGap, nextGap) >= 24) {
					assert.ok(
						curr.w >= 23.8,
						`H2 turnout (${width}px): ${curr.key} has >= 24px neighbour gap (${Math.min(prevGap, nextGap).toFixed(1)}px) but width ${curr.w.toFixed(1)}px`,
					);
				}
			}
		}
	} finally {
		await site.close();
	}
});

test("M1: two-line long end label next to equal value at 390 and 768 px stays disjoint and inside SVG", async () => {
	const site = await buildSyntheticVariant("test-r2-m1-endlabels-", async (apiDir) => {
		const areaRoot = path.join(apiDir, "v1/elections", ARS);
		const histPath = path.join(areaRoot, "history/federal.json");
		const hist = JSON.parse(await readFile(histPath, "utf8"));
		const cdu = hist.series.find((s) => s.contest === "second_vote" && s.party.key === "cdu");
		const gruene = hist.series.find((s) => s.contest === "second_vote" && s.party.key === "gruene");
		// Two parties both ending in 2021 (before latest 2025) at identical 12.3 %, one with a long hyphenated name.
		gruene.points = gruene.points.slice(0, 2).map((p) => ({ ...p, share_percent: 12.3, votes: 420 }));
		const longParty = structuredClone(cdu);
		longParty.party = {
			key: "buerger-innen-test",
			short_name: "Bürger-innen für Erlenhagen",
			name: "Bürger-innen für Erlenhagen",
			kind: "party",
		};
		longParty.folded = false;
		longParty.points = longParty.points.slice(0, 2).map((p) => ({ ...p, share_percent: 12.3, votes: 420 }));
		hist.series.push(longParty);
		await writeFile(histPath, JSON.stringify(hist, null, 2));
	});
	try {
		for (const width of [390, 768]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${site.origin}/verlauf/bundestag/`);
			const check = await browser.eval(`(() => {
				const svg = [...document.querySelectorAll('[data-chart-unit-panel="share"] svg.line-chart-svg')].find(
					(s) => getComputedStyle(s).display !== "none",
				);
				const sr = svg.getBoundingClientRect();
				const labels = [...svg.querySelectorAll(".end-label")].map((el) => ({
					text: el.textContent.trim(),
					r: el.getBoundingClientRect(),
				}));
				const clipped = labels.filter((l) => l.r.right > sr.right + 1).map((l) => ({ text: l.text, overBy: Number((l.r.right - sr.right).toFixed(1)) }));
				const overlaps = [];
				for (let i = 0; i < labels.length; i++) {
					for (let j = i + 1; j < labels.length; j++) {
						const a = labels[i].r;
						const b = labels[j].r;
						if (!(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5)) {
							overlaps.push([labels[i].text, labels[j].text]);
						}
					}
				}
				return { clipped, overlaps };
			})()`);
			assert.deepEqual(
				check.clipped,
				[],
				`M1 (${width}px): end labels clipped past SVG edge: ${JSON.stringify(check.clipped)}`,
			);
			assert.deepEqual(check.overlaps, [], `M1 (${width}px): end labels overlapped: ${JSON.stringify(check.overlaps)}`);
		}
	} finally {
		await site.close();
	}
});

test("M2: every visible [data-chart-scope] button and readout link is at least 44 px high", async () => {
	for (const width of [320, 1280]) {
		await browser.setViewport(width, 900);
		await browser.goto(`${server.origin}/verlauf/bundestag/`);
		const small = await browser.eval(`(() => {
			const bad = [];
			for (const el of document.querySelectorAll("[data-chart-scope] button:not(.wa-term-btn), [data-chart-scope] [data-chart-readout].is-active a.readout-link")) {
				if (el.closest("[hidden]") || el.closest("[inert]")) continue;
				const r = el.getBoundingClientRect();
				if (r.width <= 0 && r.height <= 0) continue;
				if (r.height < 44) bad.push({ text: el.textContent.trim(), h: Number(r.height.toFixed(1)) });
			}
			return bad;
		})()`);
		assert.deepEqual(small, [], `M2 (${width}px): controls below 44 px high: ${JSON.stringify(small)}`);
	}
});
