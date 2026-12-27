// Headless Chromium tests reproducing and verifying review_1 (round 3) findings:
// - H1: End labels with uppercase names ("FREIE WÄHLER 300", "GRÜNE 10,3 %") inside SVG at 736, 820, 959 px (share & votes)
// - M1: Gains & Losses text >= 11 px at 640, 960, 1024 px in both pp and votes
// - M2: 8 elections (7 bars) with two adjacent uncompared elections: zero pairwise text overlap at 320 & 390 px
// - M3: 7 elections (2002..2025-02-23) in votes view at 320 px: every year target >= 24 px wide
// - M4: Turnout readout links on multi-election dates >= 44 px tall at 320 px
// - L1: Folded "Übrige" chart switches to "Stimmen" (no "%" axis unit left in votes mode)
// - L2: No .gl-name clipped (scrollWidth <= clientWidth) at 320 px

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

async function buildVariant(prefix, mutateFn) {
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

/** Build an 8-election federal fixture (7 comparison bars with two adjacent uncompared elections,
 *  uppercase "FREIE WÄHLER" + long "Bürger-innen für Erlenhagen" + folded party + multi-election turnout date). */
async function mutateRound3Fixture(apiDir) {
	const areaRoot = path.join(apiDir, "v1/elections", ARS);
	const catPath = path.join(apiDir, "v1/elections", `${ARS}.json`);
	const cat = JSON.parse(await readFile(catPath, "utf8"));
	const tpl = JSON.parse(await readFile(path.join(areaRoot, "elections/bundestagswahl-2025.json"), "utf8"));
	const histPath = path.join(areaRoot, "history/federal.json");
	const hist = JSON.parse(await readFile(histPath, "utf8"));
	const turnoutPath = path.join(areaRoot, "turnout.json");
	const turnout = JSON.parse(await readFile(turnoutPath, "utf8"));

	const years = [1998, 2002, 2005, 2009, 2013, 2017, 2021, 2025];
	const dates = [
		"1998-09-27",
		"2002-09-22",
		"2005-09-18",
		"2009-09-27",
		"2013-09-22",
		"2017-09-24",
		"2021-09-26",
		"2025-02-23",
	];
	const shares = {
		cdu: [38.0, 41.6, 41.1, 34.5, 42.3, 36.8, 25.7, 30.7],
		spd: [42.0, 40.1, 34.7, 24.0, 27.1, 21.6, 27.8, 17.4],
		gruene: [7.0, 7.5, 7.2, 11.3, 9.2, 11.1, 16.5, 10.3],
		"freie-waehler": [4.0, 4.2, 4.5, 5.1, 4.9, 5.2, 4.8, 3.0],
		"buerger-innen-erlenhagen": [3.5, 3.8, 4.1, 4.4, 4.6, 4.9, 5.1, 5.5],
		fdp: [5.0, 2.3, 7.9, 19.7, 7.3, 14.0, 12.7, 5.5],
		bsw: [0.5, 0.5, 0.5, 1.0, 4.6, 6.4, 7.4, 2.6],
	};
	const partyMeta = [
		{ key: "cdu", short: "CDU", name: "Christlich Demokratische Union Deutschlands", folded: false },
		{ key: "spd", short: "SPD", name: "Sozialdemokratische Partei Deutschlands", folded: false },
		{ key: "gruene", short: "GRÜNE", name: "BÜNDNIS 90/DIE GRÜNEN", folded: false },
		{ key: "freie-waehler", short: "FREIE WÄHLER", name: "FREIE WÄHLER", folded: false },
		{
			key: "buerger-innen-erlenhagen",
			short: "Bürger-innen für Erlenhagen",
			name: "Bürger-innen für Erlenhagen",
			folded: false,
		},
		{ key: "fdp", short: "FDP", name: "Freie Demokratische Partei", folded: false },
		{ key: "bsw", short: "BSW", name: "Bündnis Sahra Wagenknecht", folded: true },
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
		// Two adjacent elections without comparison (2013 and 2017) to test M2!
		const uncompared = yr === 2013 || yr === 2017;
		const opts = partyMeta.map((p) => {
			const s = shares[p.key][i];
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
					: uncompared
						? {
								with: null,
								points: null,
								votes: null,
								reason: {
									de: "Die Quelle dieser Wahl gibt nicht an, ob Briefwahlstimmen enthalten sind.",
									en: "This election's source does not state whether postal votes are included.",
								},
							}
						: { with: prevSlug, points: Math.round((s - ps) * 10) / 10, votes: v - pv, reason: null };
			return {
				printed_name: p.name,
				printed_short: p.short,
				kind: "list",
				party_key: p.key,
				votes: v,
				share_percent: s,
				comparison,
				folded: p.folded,
			};
		});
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
		folded: p.folded,
		points: years.map((yr, i) => ({
			election: `bundestagswahl-${yr}`,
			date: dates[i],
			basis: "all",
			votes: Math.round((shares[p.key][i] / 100) * valid),
			share_percent: shares[p.key][i],
			joined: i > 0,
			break_reason: null,
		})),
	}));
	await writeFile(histPath, JSON.stringify(hist, null, 2));

	// Add a multi-election turnout date (2023-05-14 has municipal + federal on the same date, both with turnout_percent) for M4!
	const fedT = turnout.series.find((s) => s.kind === "federal");
	const muniT = turnout.series.find((s) => s.kind === "municipal_council");
	if (fedT && muniT && muniT.points.length > 0) {
		const sameDate = muniT.points[0].date;
		const fTpl = structuredClone(fedT.points.at(-1));
		fedT.points.push({ ...fTpl, election: "bundestagswahl-2021", date: sameDate });
		await writeFile(turnoutPath, JSON.stringify(turnout, null, 2));
	}
}

test("review_1 round 3 regressions (H1, M1, M2, M3, M4, L1, L2)", async (t) => {
	const site = await buildVariant("test-r3-main-", mutateRound3Fixture);
	try {
		await t.test("H1: uppercase/long end labels stay inside SVG at 736, 820, and 959 px (share & votes)", async () => {
			for (const width of [736, 820, 959]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${site.origin}/verlauf/bundestag/`);
				for (const unit of ["share", "votes"]) {
					const clipped = await browser.eval(`(() => {
						const scope = document.querySelector("[data-chart-scope]");
						scope.querySelector('[data-chart-unit-btn="${unit}"]').click();
						const svg = [...scope.querySelectorAll('[data-chart-unit-panel="${unit}"] svg.line-chart-svg')].find(
							(s) => !s.closest(".folded-box") && getComputedStyle(s).display !== "none",
						);
						const sr = svg.getBoundingClientRect();
						return [...svg.querySelectorAll(".end-label")]
							.map((el) => ({ text: el.textContent.trim(), overBy: Number((el.getBoundingClientRect().right - sr.right).toFixed(1)) }))
							.filter((x) => x.overBy > 0.5);
					})()`);
					assert.deepEqual(
						clipped,
						[],
						`H1 (${width}px ${unit}): end labels clipped past SVG edge: ${JSON.stringify(clipped)}`,
					);
				}
			}
		});

		await t.test("M1: Gains & Losses text stays >= 11 px at 640, 960, and 1024 px in both pp and votes", async () => {
			for (const width of [640, 960, 1024]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${site.origin}/verlauf/bundestag/`);
				for (const unit of ["pp", "votes"]) {
					const check = await browser.eval(`(() => {
						const scope = document.querySelector("[data-chart-scope]");
						scope.querySelector('[data-gl-unit-btn="${unit}"]').click();
						let minPx = Infinity;
						let offender = null;
						for (const svg of scope.querySelectorAll('[data-gl-unit-panel="${unit}"] svg.gl-svg')) {
							const scale = svg.getBoundingClientRect().width / svg.viewBox.baseVal.width;
							for (const t of svg.querySelectorAll("text")) {
								if (t.classList.contains("gl-absent-dot") || getComputedStyle(t).display === "none") continue;
								const px = parseFloat(getComputedStyle(t).fontSize) * scale;
								if (px < minPx) {
									minPx = px;
									offender = { text: t.textContent.trim(), px: Number(px.toFixed(2)) };
								}
							}
						}
						return { minPx: Number(minPx.toFixed(2)), offender };
					})()`);
					assert.ok(
						check.minPx >= 11,
						`M1 (${width}px ${unit}): Gains & Losses text ${check.minPx}px < 11px (${JSON.stringify(check.offender)})`,
					);
				}
			}
		});

		await t.test(
			"M2: 8 elections (7 bars) with two adjacent uncompared elections have zero text overlap at 320 and 390 px",
			async () => {
				for (const width of [320, 390]) {
					await browser.setViewport(width, 900);
					await browser.goto(`${site.origin}/verlauf/bundestag/`);
					for (const unit of ["pp", "votes"]) {
						const overlaps = await browser.eval(`(() => {
						const scope = document.querySelector("[data-chart-scope]");
						scope.querySelector('[data-gl-unit-btn="${unit}"]').click();
						const found = [];
						for (const svg of scope.querySelectorAll('[data-gl-unit-panel="${unit}"] svg.gl-svg')) {
							const rects = [...svg.querySelectorAll("text")]
								.filter((t) => !t.classList.contains("gl-absent-dot") && getComputedStyle(t).display !== "none")
								.map((t) => ({ text: t.textContent.trim(), r: t.getBoundingClientRect() }));
							for (let i = 0; i < rects.length; i++) {
								for (let j = i + 1; j < rects.length; j++) {
									const a = rects[i].r;
									const b = rects[j].r;
									if (!(a.right <= b.left + 0.5 || b.right <= a.left + 0.5 || a.bottom <= b.top + 0.5 || b.bottom <= a.top + 0.5)) {
										found.push([rects[i].text, rects[j].text]);
									}
								}
							}
						}
						return found;
					})()`);
						assert.deepEqual(
							overlaps,
							[],
							`M2 (${width}px ${unit}): adjacent uncompared slots overlapped: ${JSON.stringify(overlaps.slice(0, 5))}`,
						);
					}
				}
			},
		);

		await t.test("M3: 8 elections at 320 px have every year target >= 24 px in both share and votes", async () => {
			await browser.setViewport(320, 900);
			await browser.goto(`${site.origin}/verlauf/bundestag/`);
			for (const unit of ["share", "votes"]) {
				const targets = await browser.eval(`(() => {
					const scope = document.querySelector("[data-chart-scope]");
					scope.querySelector('[data-chart-unit-btn="${unit}"]').click();
					const svg = [...scope.querySelectorAll('[data-chart-unit-panel="${unit}"] svg.line-chart-svg')].find(
						(s) => !s.closest(".folded-box") && getComputedStyle(s).display !== "none",
					);
					return [...svg.querySelectorAll("[data-chart-year-target]")].map((g) => ({
						key: g.getAttribute("data-chart-year-target"),
						w: Number(g.querySelector("rect").getBoundingClientRect().width.toFixed(1)),
					}));
				})()`);
				for (const target of targets) {
					assert.ok(target.w >= 24, `M3 (320px ${unit}): target ${target.key} width ${target.w}px < 24px`);
				}
			}
		});

		await t.test(
			"L1: in votes mode no showable .axis-unit inside [data-chart-scope] (including folded Übrige) reads '%'",
			async () => {
				await browser.setViewport(1280, 900);
				await browser.goto(`${site.origin}/verlauf/bundestag/`);
				const foldedUnits = await browser.eval(`(() => {
				const scope = document.querySelector("[data-chart-scope]");
				scope.querySelector('[data-chart-unit-btn="votes"]').click();
				const fold = scope.querySelector("details.folded-box");
				if (fold) fold.open = true;
				return [...scope.querySelectorAll(".axis-unit")]
					.filter((el) => !el.closest("[hidden]") && getComputedStyle(el.closest("svg")).display !== "none")
					.map((el) => el.textContent.trim());
			})()`);
				assert.ok(foldedUnits.length >= 2, "Expected both main and folded charts to render axis units in votes mode");
				assert.equal(
					foldedUnits.includes("%"),
					false,
					`L1: No showable chart in votes mode may read "%", got: ${JSON.stringify(foldedUnits)}`,
				);
			},
		);

		await t.test("L2: no .gl-name is clipped horizontally at 320 px", async () => {
			await browser.setViewport(320, 900);
			await browser.goto(`${site.origin}/verlauf/bundestag/`);
			const clippedNames = await browser.eval(`(() =>
				[...document.querySelectorAll(".gl-name")]
					.filter((el) => el.scrollWidth > el.clientWidth + 1)
					.map((el) => ({ text: el.textContent.trim(), sw: el.scrollWidth, cw: el.clientWidth }))
			)()`);
			assert.deepEqual(clippedNames, [], `L2 (320px): .gl-name clipped: ${JSON.stringify(clippedNames)}`);
		});

		await t.test(
			"M4a: every visible link/button in /wahlbeteiligung/ active readout (all dates) >= 44 px",
			async () => {
				await browser.setViewport(320, 900);
				await browser.goto(`${site.origin}/wahlbeteiligung/`);
				const turnoutCheck = await browser.eval(`(() => {
				const scope = document.querySelector("[data-chart-scope]");
				const prev = scope.querySelector("[data-chart-step='prev']");
				const bad = [];
				let multiDateSeen = false;
				const inspect = () => {
					const panel = scope.querySelector("[data-chart-readout].is-active");
					const key = panel?.getAttribute("data-chart-readout");
					const nameLinks = [...(panel?.querySelectorAll(".readout-name a") ?? [])];
					if (nameLinks.length >= 2) multiDateSeen = true;
					for (const el of panel?.querySelectorAll("a, button") ?? []) {
						if (el.classList.contains("wa-term-btn")) continue;
						const r = el.getBoundingClientRect();
						if (r.height < 44) bad.push({ key, text: el.textContent.trim(), h: Number(r.height.toFixed(1)) });
					}
				};
				inspect();
				while (prev && !prev.disabled) {
					prev.click();
					inspect();
				}
				return { multiDateSeen, bad };
			})()`);
				assert.equal(turnoutCheck.multiDateSeen, true, "Expected at least one multi-election date in turnout readout");
				assert.deepEqual(
					turnoutCheck.bad,
					[],
					`M4 (320px /wahlbeteiligung/): readout links/buttons < 44 px: ${JSON.stringify(turnoutCheck.bad)}`,
				);
			},
		);

		await t.test("M4b: changes CSV link >= 44 px at 320 and 1280 px", async () => {
			for (const width of [320, 1280]) {
				await browser.setViewport(width, 900);
				await browser.goto(`${site.origin}/verlauf/bundestag/`);
				const csvLinkHeight = await browser.eval(`(() => {
					const fold = document.querySelector(".changes-table-fold");
					if (fold) fold.open = true;
					const a = fold?.querySelector(".csv-bar a");
					return a ? Number(a.getBoundingClientRect().height.toFixed(1)) : null;
				})()`);
				assert.ok(
					csvLinkHeight !== null && csvLinkHeight >= 44,
					`M4 (${width}px): changes CSV link height ${csvLinkHeight}px < 44px`,
				);
			}
		});
	} finally {
		await site.close();
	}
});
