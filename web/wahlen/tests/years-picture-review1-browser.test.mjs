// Synthetic browser reproduction tests for review_1 findings H1 (EN turnout
// wrapping end-label overlap & long party names) and L3 (focused ended-party
// end label, per-party reference legend visibility, and distinct reference
// legend swatch patterns).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();

test("review_1 H1 & L3: EN turnout two-line end labels never overlap, focused ended party keeps its label and truthful legend, and 2-reference legend swatches differ", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-yp-r1-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let server;
	let browser;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const ars = "039990001001";

		// 1. Add a county election in 2023 with turnout 44.8% beside municipal 44.9%
		//    so EN turnout renders "District council" and "Municipal council" at nearly identical Y.
		const catPath = path.join(apiDir, `v1/elections/${ars}.json`);
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const muniDetail = JSON.parse(
			await readFile(path.join(apiDir, `v1/elections/${ars}/elections/gemeindewahl-2023.json`), "utf8"),
		);
		const countyRef = {
			slug: "kreiswahl-2023",
			kind: "district_council",
			date: "2023-05-14",
			round: 1,
			title: { de: "Kreistagswahl 2023", en: "District council election 2023" },
			result_status: "final",
			coverage: "districts",
		};
		cat.elections.push(countyRef);
		await writeFile(catPath, JSON.stringify(cat, null, 2), "utf8");

		const countyDetail = {
			...structuredClone(muniDetail),
			election: countyRef,
			result: [
				{
					...structuredClone(muniDetail.result[0]),
					turnout: {
						...muniDetail.result[0].turnout,
						basis: "all",
						turnout_percent: 44.8,
						turnout_of_100: 45,
					},
				},
			],
		};
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/elections/${countyRef.slug}.json`),
			JSON.stringify(countyDetail, null, 2),
			"utf8",
		);
		const countyHist = JSON.parse(
			await readFile(path.join(apiDir, `v1/elections/${ars}/history/municipal_council.json`), "utf8"),
		);
		countyHist.kind = "district_council";
		countyHist.turnout = {
			kind: "district_council",
			points: [
				{
					election: countyRef.slug,
					date: countyRef.date,
					turnout: countyDetail.result[0].turnout,
					turnout_of_100: 45,
					joined: false,
					break_reason: null,
				},
			],
		};
		await writeFile(
			path.join(apiDir, `v1/elections/${ars}/history/district_council.json`),
			JSON.stringify(countyHist, null, 2),
			"utf8",
		);

		const turnoutPath = path.join(apiDir, `v1/elections/${ars}/turnout.json`);
		const turnoutData = JSON.parse(await readFile(turnoutPath, "utf8"));
		for (const s of turnoutData.series) {
			if (s.kind === "municipal_council") {
				for (const pt of s.points) {
					pt.turnout.basis = "all";
					pt.turnout.turnout_percent = 44.9;
					pt.turnout.turnout_of_100 = 45;
					pt.turnout_of_100 = 45;
				}
			}
		}
		turnoutData.series.push({
			kind: "district_council",
			points: [
				{
					election: "kreiswahl-2023",
					date: "2023-05-14",
					turnout: countyDetail.result[0].turnout,
					turnout_of_100: 45,
					joined: false,
					break_reason: null,
				},
			],
		});
		await writeFile(turnoutPath, JSON.stringify(turnoutData, null, 2), "utf8");

		// 2. Add an ended party ("shb", no reference line) and TWO reference areas (nordland + republik)
		//    on federal history so L3 checks all three naming/legend properties.
		const fedHistPath = path.join(apiDir, `v1/elections/${ars}/history/federal.json`);
		const fedHist = JSON.parse(await readFile(fedHistPath, "utf8"));
		const cduSeries = fedHist.series.find((s) => s.contest === "second_vote" && s.party.key === "cdu");
		assert.ok(cduSeries);
		const endedPoints = cduSeries.points.map((pt, idx) =>
			idx === 0
				? { ...pt, share_percent: 12.4, votes: 210, joined: false }
				: { ...pt, share_percent: null, votes: null, joined: false, break_code: "party_did_not_stand" },
		);
		fedHist.series.push({
			party: { key: "shb", name: "SHB Historisch", short_name: "SHB", kind: "party" },
			contest: "second_vote",
			folded: false,
			latest_presence: "ended_or_absent",
			points: endedPoints,
		});
		fedHist.reference_series = [
			{
				area: { key: "nordland", level: "state", name: { de: "Nordland", en: "Nordland" } },
				series: [structuredClone(cduSeries)],
			},
			{
				area: { key: "republik", level: "country", name: { de: "Republik", en: "Republic" } },
				series: [
					{
						...structuredClone(cduSeries),
						points: cduSeries.points.map((pt) => ({ ...pt, share_percent: (pt.share_percent ?? 20) - 2 })),
					},
				],
			},
		];
		await writeFile(fedHistPath, JSON.stringify(fedHist, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Synthetic H1/L3 build failed:\n${res.stdout}\n${res.stderr}`);

		server = await startStaticServer(outDir);
		browser = await launchCdpBrowser(chromeBin);

		// H1: EN turnout with "District council" (44.8%) & "Municipal council" (44.9%) at 320, 390, 1280 px & 200% text
		for (const [width, fontSize] of [
			[320, "100%"],
			[390, "100%"],
			[1280, "100%"],
			[390, "200%"],
			[320, "200%"],
		]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}/en/history/turnout/`);
			await browser.eval(`document.documentElement.style.fontSize = ${JSON.stringify(fontSize)}`);
			const check = await browser.eval(`(() => {
				const ends = [...document.querySelectorAll(".yp-end, .yp-below-item")]
					.filter((el) => {
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== "none";
					})
					.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }));
				const overlaps = [];
				for (let i = 0; i < ends.length; i++) {
					for (let j = i + 1; j < ends.length; j++) {
						const a = ends[i];
						const b = ends[j];
						const ox = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
						const oy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
						if (ox > 1 && oy > 1) overlaps.push([a.text, b.text]);
					}
				}
				return { count: ends.length, labels: ends.map((e) => e.text), overlaps };
			})()`);
			assert.ok(check.labels.includes("District council") && check.labels.includes("Municipal council"));
			assert.deepEqual(
				check.overlaps,
				[],
				`H1 EN turnout @ ${width}px (${fontSize}) end-label overlap: ${JSON.stringify(check.overlaps)}`,
			);
		}

		// L3: focused ended party keeps its end label, hides absent reference legend items, and 2 ref swatches differ
		await browser.setViewport(1280, 900);
		await browser.goto(`${server.origin}/verlauf/bundestag/`);
		await browser.eval(`document.documentElement.style.fontSize = "100%"`);

		const l3Check = await browser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			// Focus CDU (has both Nordland & Republik reference lines)
			root.querySelector('.yp-p[data-yp-party-key="cdu"]').click();
			const cduLegendRefs = [...root.querySelectorAll("[data-yp-leg-ref]")]
				.filter((el) => getComputedStyle(el).display !== "none")
				.map((el) => el.getAttribute("data-yp-leg-ref"));
			const rf1 = root.querySelector(".yp-k.is-rf");
			const rf2 = root.querySelector(".yp-k.is-rf-wide");
			const rf1Style = rf1 ? getComputedStyle(rf1).backgroundImage + "|" + getComputedStyle(rf1).borderTopStyle : "";
			const rf2Style = rf2 ? getComputedStyle(rf2).backgroundImage + "|" + getComputedStyle(rf2).borderTopStyle : "";

			// Focus ended party SHB (has NO reference lines)
			root.querySelector('.yp-p[data-yp-party-key="shb"]').click();
			const shbEnd = root.querySelector('.yp-end[data-yp-end-label="shb"]');
			const shbEndVisible = Boolean(shbEnd && getComputedStyle(shbEnd).display !== "none" && shbEnd.getBoundingClientRect().height > 0);
			const shbLegendRefs = [...root.querySelectorAll("[data-yp-leg-ref]")]
				.filter((el) => getComputedStyle(el).display !== "none")
				.map((el) => el.getAttribute("data-yp-leg-ref"));

			return { cduLegendRefs, rf1Style, rf2Style, shbEndVisible, shbLegendRefs };
		})()`);

		assert.deepEqual(l3Check.cduLegendRefs, ["nordland", "republik"], "L3: CDU must show both reference legend items");
		assert.notEqual(
			l3Check.rf1Style,
			l3Check.rf2Style,
			`L3: .yp-k.is-rf and .yp-k.is-rf-wide must be visually distinct (${l3Check.rf1Style} vs ${l3Check.rf2Style})`,
		);
		assert.equal(l3Check.shbEndVisible, true, "L3: focused ended party (SHB) must display its end label");
		assert.deepEqual(
			l3Check.shbLegendRefs,
			[],
			`L3: focused ended party without reference lines must hide reference legend items, got ${JSON.stringify(l3Check.shbLegendRefs)}`,
		);
	} finally {
		await browser?.close();
		await server?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});
