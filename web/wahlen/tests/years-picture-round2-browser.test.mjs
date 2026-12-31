// Round-2 review reproduction and regression tests (H1, M1, M2, L2).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, test } from "node:test";
import { gzipSync } from "node:zlib";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

const chromeBin = findHeadlessChrome();
let distDir = "";
let server = null;
let browser = null;

before(async () => {
	distDir = ensureFixtureDist();
	if (!chromeBin) return;
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("round2 H1: active dots are visibly displayed on /, kind, place, and on an unjoined compact series", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);

	for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const dotCheck = await browser.eval(`(() => {
			const dots = [...document.querySelectorAll(".yp-dot:not(.is-ended)")];
			const visible = dots.filter((el) => {
				const cs = getComputedStyle(el);
				const r = el.getBoundingClientRect();
				return cs.display !== "none" && cs.visibility !== "hidden" && r.width > 0 && r.height > 0;
			});
			return { total: dots.length, visible: visible.length };
		})()`);
		assert.ok(dotCheck.total >= 6, `${route}: expected >= 6 active dots, got ${dotCheck.total}`);
		assert.equal(
			dotCheck.visible,
			dotCheck.total,
			`H1 ${route}: all ${dotCheck.total} active dots must be displayed on screen, got ${dotCheck.visible}`,
		);
	}

	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-r2-unjoined-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synthServer;
	let synthBrowser;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const fed = JSON.parse(await readFile(fedPath, "utf8"));
		for (const s of fed.series) {
			for (const pt of s.points) pt.joined = false;
		}
		await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Unjoined build failed:\n${res.stdout}\n${res.stderr}`);

		synthServer = await startStaticServer(outDir);
		synthBrowser = await launchCdpBrowser(chromeBin);
		await synthBrowser.setViewport(1280, 900);
		await synthBrowser.goto(`${synthServer.origin}/`);
		const unjoined = await synthBrowser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			const dots = [...root.querySelectorAll(".yp-dot:not(.is-ended)")];
			const visible = dots.filter((el) => {
				const cs = getComputedStyle(el);
				const r = el.getBoundingClientRect();
				return cs.display !== "none" && r.width > 0 && r.height > 0;
			});
			return { total: dots.length, visible: visible.length };
		})()`);
		assert.ok(unjoined.total >= 6);
		assert.equal(
			unjoined.visible,
			unjoined.total,
			`H1: unjoined compact series on / must display all ${unjoined.total} dots on screen, got ${unjoined.visible}`,
		);
	} finally {
		await synthBrowser?.close();
		await synthServer?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("round2 M1: end labels sit on one line at their line ends with thin leaders when displaced, and move below picture with marker shapes at 320px/200%", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/bundestag/`);
	await browser.eval(`document.documentElement.style.fontSize = "100%"`);

	const m1Desktop = await browser.eval(`(() => {
		const root = document.querySelector("[data-years-picture]");
		const ends = [...root.querySelectorAll(".yp-end:not(.is-ended)")];
		return ends.map((el) => {
			const key = el.getAttribute("data-yp-end-label");
			const sIdx = el.getAttribute("data-yp-s");
			const er = el.getBoundingClientRect();
			const dots = [...root.querySelectorAll('.yp-dot[data-yp-dot-party="' + key + '"]')];
			const lastDot = dots.at(-1);
			const dr = lastDot?.getBoundingClientRect();
			const leader = root.querySelector('.yp-leader[data-yp-s="' + sIdx + '"]');
			const hasLeader = Boolean(leader && getComputedStyle(leader).display !== "none");
			const distPx = dr ? Math.abs((er.top + er.bottom) / 2 - (dr.top + dr.bottom) / 2) : 999;
			return {
				key,
				heightPx: Math.round(er.height),
				distPx: Math.round(distPx),
				hasLeader,
			};
		});
	})()`);
	assert.ok(m1Desktop.length >= 3);
	for (const item of m1Desktop) {
		assert.ok(item.heightPx <= 24, `M1: end label "${item.key}" wrapped at 1280px/100% (height ${item.heightPx}px)`);
		assert.ok(
			item.distPx <= 32,
			`M1: end label "${item.key}" sits too far from its line end (${item.distPx}px at 1280px/100%)`,
		);
		if (item.distPx >= 8) {
			assert.equal(
				item.hasLeader,
				true,
				`M1: displaced end label "${item.key}" (${item.distPx}px) must have a visible leader line`,
			);
		}
	}

	// Narrow 320px/200%: side end labels hide and below-picture list with marker shapes is displayed
	for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/"]) {
		await browser.setViewport(320, 900);
		await browser.goto(`${server.origin}${route}`);
		await browser.eval(`document.documentElement.style.fontSize = "200%"`);
		const narrow = await browser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			const endsEl = root.querySelector(".yp-ends");
			const endsHidden = !endsEl || getComputedStyle(endsEl).display === "none";
			const belowList = root.querySelector("[data-yp-below-list]");
			const belowVisible = Boolean(
				belowList && getComputedStyle(belowList).display !== "none" && belowList.getBoundingClientRect().height > 0,
			);
			const belowShapes = belowList ? belowList.querySelectorAll("[data-marker-shape]").length : 0;
			const visible = (el) => Boolean(el && el.getClientRects().length > 0);
			const listed = [...root.querySelectorAll("[data-yp-below-list] li")].map((li) => ({
				name: li.textContent.trim(),
				shape: li.querySelector("[data-marker-shape]").getAttribute("data-marker-shape"),
				colour: getComputedStyle(li.querySelector(".party-shape-mark")).getPropertyValue("--wa-party-color"),
			}));
			const drawn = [...root.querySelectorAll(".yp-overlay .yp-dot [data-marker-shape]")].filter(visible).map((el) => ({
				party: el.closest(".yp-dot").getAttribute("data-yp-dot-party"),
				shape: el.getAttribute("data-marker-shape"),
				colour: getComputedStyle(el).getPropertyValue("--wa-party-color"),
			}));
			const unmarked = listed.filter((l) => !drawn.some((d) => d.shape === l.shape && d.colour === l.colour));
			const drawnParties = new Set(drawn.map((d) => d.party)).size;
			return { endsHidden, belowVisible, belowShapes, listed: listed.length, drawnParties, unmarked };
		})()`);
		assert.equal(narrow.endsHidden, true, `M1 ${route} @ 320px/200%: side end labels must move below the picture`);
		assert.equal(narrow.belowVisible, true, `M1 ${route} @ 320px/200%: below-picture label list must be visible`);
		assert.ok(narrow.belowShapes >= 3, `M1 ${route} @ 320px/200%: below-picture list must include marker shapes`);
		assert.deepEqual(narrow.unmarked, [], `${route}: every listed party's shape must also stand on its line`);
		assert.equal(narrow.drawnParties, narrow.listed, `${route}: one marked line per listed party`);
	}
});

test("round2 M2: turnout lines carry each kind's own marker shape on the plotted dots themselves", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);
	await browser.goto(`${server.origin}/verlauf/wahlbeteiligung/`);
	await browser.eval(`document.documentElement.style.fontSize = "100%"`);

	const m2Turnout = await browser.eval(`(() => {
		const root = document.querySelector("[data-years-picture]");
		const kinds = [...root.querySelectorAll('.yp-p:not([data-yp-p="all"])')].map((inp) => ({
			key: inp.getAttribute("data-yp-party-key"),
			chipShape: inp.closest("label")?.querySelector("[data-marker-shape]")?.getAttribute("data-marker-shape") ?? null,
		}));
		return kinds.map((k) => {
			const dot = root.querySelector('.yp-dot[data-yp-dot-party="' + k.key + '"]');
			const dotShape = dot?.querySelector("[data-marker-shape]")?.getAttribute("data-marker-shape") ?? null;
			const dotVisible = Boolean(dot && getComputedStyle(dot).display !== "none" && dot.getBoundingClientRect().width > 0);
			return { ...k, dotShape, dotVisible };
		});
	})()`);
	assert.ok(m2Turnout.length >= 2, "Expected >= 2 turnout kinds");
	const distinctDotShapes = new Set(m2Turnout.map((k) => k.dotShape).filter(Boolean));
	assert.equal(
		distinctDotShapes.size,
		m2Turnout.length,
		`M2: every turnout kind must carry a distinct marker shape on its plotted dots: ${JSON.stringify(m2Turnout)}`,
	);
	for (const k of m2Turnout) {
		assert.equal(k.dotVisible, true, `M2: turnout dot for ${k.key} must be visible`);
		assert.equal(k.dotShape, k.chipShape, `M2: turnout dot shape for ${k.key} must match its chip shape`);
	}
});

test("round2 L2: x-axis year labels show first and last year without touching at 320px/200%", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	for (const route of ["/", "/verlauf/bundestag/", "/ort/oberdorf/", "/verlauf/wahlbeteiligung/"]) {
		await browser.setViewport(390, 900);
		await browser.goto(`${server.origin}${route}`);
		const yClip = await browser.eval(`(() => {
			const fig = document.querySelector(".yp-fig");
			const fr = fig.getBoundingClientRect();
			return [...fig.querySelectorAll(".yp-g > em")]
				.map((el) => ({ text: el.textContent.trim(), left: Math.round(el.getBoundingClientRect().left), figLeft: Math.round(fr.left) }))
				.filter((item) => item.left < item.figLeft - 1);
		})()`);
		assert.deepEqual(yClip, [], `y-axis label clipped outside .yp-fig on ${route} @ 390px: ${JSON.stringify(yClip)}`);

		await browser.setViewport(320, 900);
		await browser.goto(`${server.origin}${route}`);
		await browser.eval(`document.documentElement.style.fontSize = "200%"`);
		const tickCheck = await browser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			const ticks = [...root.querySelectorAll(".yp-ax")].map((el) => ({
				text: el.textContent.trim(),
				r: el.getBoundingClientRect(),
			}));
			const overlaps = [];
			for (let i = 0; i < ticks.length; i++) {
				for (let j = i + 1; j < ticks.length; j++) {
					const a = ticks[i];
					const b = ticks[j];
					const ox = Math.min(a.r.right, b.r.right) - Math.max(a.r.left, b.r.left);
					const oy = Math.min(a.r.bottom, b.r.bottom) - Math.max(a.r.top, b.r.top);
					if (ox > 0 && oy > 0) overlaps.push([a.text, b.text]);
				}
			}
			return { count: ticks.length, overlaps };
		})()`);
		assert.ok(tickCheck.count >= 1 && tickCheck.count <= 2);
		assert.deepEqual(
			tickCheck.overlaps,
			[],
			`L2 ${route} @ 320px/200%: x-axis year labels overlap: ${JSON.stringify(tickCheck.overlaps)}`,
		);
	}
});

test("round2 M3 / review M2: ballot-box place reading names polling station in DE and EN", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);
	for (const [route, wantRe] of [
		["/ort/oberdorf/", /im Wahllokal gewählt/i],
		["/en/place/oberdorf/", /voted at the polling station/i],
	]) {
		await browser.goto(`${server.origin}${route}`);
		const sub = await browser.eval(`(() => {
			const ro = [...document.querySelectorAll(".yp-ro")].find((el) => getComputedStyle(el).display !== "none");
			return ro?.querySelector(".yp-sub")?.textContent?.trim() ?? "";
		})()`);
		assert.ok(sub.length > 0, `${route}: missing reading subtitle`);
		assert.doesNotMatch(sub, /\d\s*%$/, `M3 ${route}: reading subtitle must not end with a bare percentage: "${sub}"`);
		assert.match(sub, wantRe, `M2 ${route}: ballot-box reading must name the polling station: "${sub}"`);
	}
});

test("round2 M4 & L5: smaller parties stand in a closed reading fold (absent when none) and contest notes stand visibly under the picture outside the gap fold", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");

	// M4 on fixture federal history (which has folded parties) & absence on turnout (no folded parties)
	await browser.setViewport(1280, 900);
	for (const [route, wantSummary] of [
		["/verlauf/bundestag/", "Kleinere Parteien"],
		["/en/history/federal/", "Smaller parties"],
	]) {
		await browser.goto(`${server.origin}${route}`);
		const m4 = await browser.eval(`(() => {
			const ro = [...document.querySelectorAll(".yp-ro")].find((el) => getComputedStyle(el).display !== "none");
			const fold = ro?.querySelector("[data-yp-folded-parties]");
			return {
				hasFold: Boolean(fold),
				isOpen: Boolean(fold?.open),
				summary: fold?.querySelector("summary")?.textContent?.trim() ?? "",
				rows: fold ? fold.querySelectorAll("tbody tr").length : 0,
			};
		})()`);
		assert.equal(m4.hasFold, true, `M4 ${route}: expected closed smaller-parties fold in reading`);
		assert.equal(m4.isOpen, false, `M4 ${route}: smaller-parties fold must start closed`);
		assert.equal(m4.summary, wantSummary, `M4 ${route}: fold summary mismatch`);
		assert.ok(m4.rows >= 1, `M4 ${route}: smaller-parties fold must list folded parties with figures`);
	}

	await browser.goto(`${server.origin}/verlauf/wahlbeteiligung/`);
	const turnoutFold = await browser.eval(`document.querySelectorAll("[data-yp-folded-parties]").length`);
	assert.equal(turnoutFold, 0, "M4: fold must be absent when no smaller parties exist");

	// L5: synthetic federal history with a contest note (not a gap) must render [data-yp-contest-note] outside [data-yp-gaps-fold]
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-r2-l5-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	let synthServer;
	let synthBrowser;
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const fedPath = path.join(apiDir, "v1/elections/039990001001/history/federal.json");
		const fed = JSON.parse(await readFile(fedPath, "utf8"));
		fed.notes = [
			{
				de: "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Verglichen wird mit der Zweitstimme.",
				en: "Until 1996 voters had one vote, since 2000 two. Comparisons use the second vote.",
			},
		];
		const secondVoteSeries = fed.series.find((s) => s.contest === "second_vote" && s.points.length > 0);
		if (secondVoteSeries) secondVoteSeries.points[0].source_contest = "single";
		// M1 setup: add a Schleswig-Holstein reference column + wide folded party so col 1 exceeds 320/390px at 200%
		const foldedSeries = fed.series.find((s) => s.contest === "second_vote" && s.folded);
		if (foldedSeries) foldedSeries.party.short_name = "BasisdemokratischeBürgerlisteSH";
		fed.reference_series = [
			{
				area: { key: "sh", level: "state", name: { de: "Schleswig-Holstein", en: "Schleswig-Holstein" } },
				series: fed.series.filter((s) => s.contest === "second_vote").slice(0, 2),
			},
		];
		await writeFile(fedPath, JSON.stringify(fed, null, 2), "utf8");
		const placePath = path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		const placeFederal = place.kinds.find((k) => k.kind === "federal");
		placeFederal.notes = fed.notes;
		placeFederal.series.find((s) => s.contest === "second_vote").points[0].source_contest = "single";
		await writeFile(placePath, JSON.stringify(place, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `L5 build failed:\n${res.stdout}\n${res.stderr}`);
		synthServer = await startStaticServer(outDir);
		synthBrowser = await launchCdpBrowser(chromeBin);
		await synthBrowser.setViewport(1280, 900);
		await synthBrowser.goto(`${synthServer.origin}/verlauf/bundestag/`);
		const l5 = await synthBrowser.eval(`(() => {
			const note = document.querySelector("[data-yp-contest-note]");
			const insideGapFold = Boolean(note?.closest("[data-yp-gaps-fold]"));
			const visible = Boolean(note && note.getBoundingClientRect().height > 0 && getComputedStyle(note).display !== "none");
			return { found: Boolean(note), insideGapFold, visible, text: note?.textContent?.trim() ?? "" };
		})()`);
		assert.equal(l5.found, true, "L5: contest note must be rendered");
		assert.equal(l5.insideGapFold, false, "L5: contest note must stand outside the gaps fold");
		assert.equal(l5.visible, true, "L5: contest note must be visible directly under the picture");
		await synthBrowser.goto(`${synthServer.origin}/ort/oberdorf/`);
		const told = await synthBrowser.eval(`document.querySelector("main").innerText.split("seit 2000 zwei").length - 1`);
		assert.equal(told, 1, "a place page must tell the contest note once");

		// Review M1: opening the smaller-parties fold with a wide table must not widen the document at 200% text
		for (const width of [390, 320]) {
			await synthBrowser.setViewport(width, 900);
			await synthBrowser.goto(`${synthServer.origin}/verlauf/bundestag/`);
			const ov = await synthBrowser.eval(`(() => {
				document.documentElement.style.fontSize = "200%";
				for (const d of document.querySelectorAll("[data-yp-folded-parties]")) d.open = true;
				return { sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth };
			})()`);
			assert.ok(
				ov.sw <= ov.cw,
				`M1 @ ${width}px/200%: opening Kleinere Parteien widened document (${ov.sw} > ${ov.cw})`,
			);
		}
	} finally {
		await synthBrowser?.close();
		await synthServer?.close();
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("round2 L3: party survives History -> Turnout -> History and unknown year falls back to latest year keeping party", async (t) => {
	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);

	// Path 1: History (#cdu-2021) -> Wahlbeteiligung -> Gemeinde keeps CDU
	await browser.goto(`${server.origin}/`);
	await browser.goto(`${server.origin}/verlauf/bundestag/#cdu-2021`);
	const turnoutLink = await browser.eval(`(() => {
		const link = document.querySelector('[data-history-kind-switch] a[href*="/verlauf/wahlbeteiligung/"]');
		return {
			found: Boolean(link),
			hasKeepAttr: Boolean(link?.hasAttribute("data-keep-party")),
			href: link?.href ?? "",
			hash: link?.hash ?? "",
		};
	})()`);
	assert.equal(turnoutLink.found, true, "L3: Wahlbeteiligung pill not found on History page");
	assert.equal(turnoutLink.hasKeepAttr, true, "L3: Wahlbeteiligung pill must carry data-keep-party");
	assert.equal(turnoutLink.hash, "#cdu", `L3: Wahlbeteiligung pill must carry #cdu, got ${turnoutLink.hash}`);

	await browser.goto(turnoutLink.href);
	const onTurnout = await browser.eval(`(() => {
		const links = [...document.querySelectorAll('[data-turnout-kind-switch] a[href*="/verlauf/"]')].filter(
			(a) => !a.getAttribute("href")?.includes("wahlbeteiligung"),
		);
		const gemeinde = links.find((a) => a.getAttribute("href")?.includes("/verlauf/gemeinde/"));
		return {
			count: links.length,
			allKeep: links.every((a) => a.hasAttribute("data-keep-party")),
			hashes: links.map((a) => a.hash),
			gemeindeHref: gemeinde?.href ?? "",
		};
	})()`);
	assert.ok(onTurnout.count >= 2, "L3: Turnout kind switch should link to >= 2 history kinds");
	assert.equal(onTurnout.allKeep, true, "L3: Turnout kind links must carry data-keep-party");
	assert.ok(
		onTurnout.hashes.every((h) => h === "#cdu"),
		`L3: Turnout kind links must preserve #cdu, got ${JSON.stringify(onTurnout.hashes)}`,
	);

	// Picking a kind chip on Turnout must still keep #cdu on history kind links
	const afterTurnoutChip = await browser.eval(`(() => {
		const bt = document.querySelector('.yp-p[data-yp-party-key="bundestag"]');
		bt?.click();
		const gemeinde = document.querySelector('[data-turnout-kind-switch] a[href*="/verlauf/gemeinde/"]');
		const bundestag = document.querySelector('[data-turnout-kind-switch] a[href*="/verlauf/bundestag/"]');
		return {
			hash: window.location.hash,
			gemeindeHash: gemeinde?.hash ?? "",
			bundestagHref: bundestag?.href ?? "",
		};
	})()`);
	assert.equal(
		afterTurnoutChip.gemeindeHash,
		"#cdu",
		`L3: Turnout kind links must keep #cdu even after picking a turnout kind chip, got ${afterTurnoutChip.gemeindeHash}`,
	);

	await browser.goto(afterTurnoutChip.bundestagHref);
	const backOnHistory = await browser.eval(`(() => ({
		p: document.querySelector(".yp-p:checked")?.getAttribute("data-yp-party-key") ?? "",
	}))()`);
	assert.equal(backOnHistory.p, "cdu", "L3: navigating History -> Turnout -> History must keep CDU selected");

	// Path 2: Unknown year in hash (#cdu-1961) keeps party and falls back to latest year (2025)
	for (const route of ["/verlauf/bundestag/#cdu-1961", "/en/history/federal/#cdu-1961"]) {
		await browser.goto(`${server.origin}/`);
		await browser.goto(`${server.origin}${route}`);
		const missingYear = await browser.eval(`(() => {
			const root = document.querySelector("[data-years-picture]");
			const visRo = [...root.querySelectorAll(".yp-ro")].find((el) => getComputedStyle(el).display !== "none");
			return {
				p: root.querySelector(".yp-p:checked")?.getAttribute("data-yp-party-key") ?? "",
				y: root.querySelector(".yp-y:checked")?.getAttribute("data-yp-year-token") ?? "",
				roYear: visRo?.getAttribute("data-yp-reading-year") ?? "",
			};
		})()`);
		assert.equal(missingYear.p, "cdu", `L3 ${route}: missing year must keep party cdu, got ${missingYear.p}`);
		assert.equal(missingYear.y, "2025", `L3 ${route}: missing year must fall back to latest year 2025`);
		assert.equal(missingYear.roYear, "2025", `L3 ${route}: visible reading must show latest year 2025`);
	}
});

test("review L1, L3, L4: party survives non-chart/missing-party kinds, script stays < 4 KB gzip, phone plot >= 55%", async (t) => {
	// L3: script size budget (< 4 KB gzip) and no extra inline scripts
	const astroFiles = await readdir(path.join(distDir, "_astro"));
	const ctrlFile = astroFiles.find((f) => f.includes("ChartControlsScript") && f.endsWith(".js"));
	assert.ok(ctrlFile, "L3: ChartControlsScript bundle not found in dist/_astro");
	const gzBytes = gzipSync(await readFile(path.join(distDir, "_astro", ctrlFile))).length;
	assert.ok(gzBytes < 4096, `L3: ChartControlsScript must stay below 4 KB gzip (got ${gzBytes} B)`);
	const fedHtml = await readFile(path.join(distDir, "verlauf/bundestag/index.html"), "utf8");
	const inlineScripts = [...fedHtml.matchAll(/<script\b(?![^>]*\bsrc=)(?![^>]*application\/ld\+json)[^>]*>/gi)];
	assert.ok(inlineScripts.length <= 1, `L3: expected <= 1 inline script (ThemeScript), found ${inlineScripts.length}`);

	if (!chromeBin) return t.skip("No headless Chromium");
	await browser.setViewport(1280, 900);

	// L1a: Bundestag #cdu-2021 -> Europa (1-election, no chart) -> Bundestag keeps CDU
	await browser.goto(`${server.origin}/`);
	await browser.goto(`${server.origin}/verlauf/bundestag/#cdu-2021`);
	const europaHref = await browser.eval(
		`document.querySelector('[data-history-kind-switch] a[href*="/verlauf/europa/"]')?.href ?? ""`,
	);
	assert.ok(europaHref.endsWith("#cdu"), `L1: Europa link must carry #cdu, got ${europaHref}`);
	await browser.goto(europaHref);
	const backBtHref = await browser.eval(
		`document.querySelector('[data-history-kind-switch] a[href*="/verlauf/bundestag/"]')?.href ?? ""`,
	);
	assert.ok(
		backBtHref.endsWith("#cdu"),
		`L1: single-election kind must preserve #cdu on onward links, got ${backBtHref}`,
	);

	// L1b: History page whose chips lack the incoming party (#piraten-2025) preserves #piraten on onward links
	await browser.goto(`${server.origin}/`);
	await browser.goto(`${server.origin}/verlauf/bundestag/#piraten-2025`);
	const onwardPiraten = await browser.eval(`[...document.querySelectorAll("[data-keep-party]")].map((a) => a.hash)`);
	assert.ok(
		onwardPiraten.length >= 2 && onwardPiraten.every((h) => h === "#piraten"),
		`L1: unknown party #piraten must stay on onward links, got ${JSON.stringify(onwardPiraten)}`,
	);

	// L4: at 390 px, plot canvas width is at least 55% of the plot container
	await browser.setViewport(390, 900);
	for (const route of ["/", "/verlauf/bundestag/", "/verlauf/wahlbeteiligung/", "/ort/oberdorf/"]) {
		await browser.goto(`${server.origin}${route}`);
		const ratio = await browser.eval(`(() => {
			const plot = document.querySelector(".yp-plot");
			const canvas = document.querySelector(".yp-canvas");
			const pw = plot.getBoundingClientRect().width;
			const cw = canvas.getBoundingClientRect().width;
			return { pw: Math.round(pw), cw: Math.round(cw), pct: Math.round((cw / pw) * 1000) / 10 };
		})()`);
		assert.ok(
			ratio.pct >= 55,
			`L4 ${route} @ 390px: canvas width must be >= 55% of plot (got ${ratio.cw}/${ratio.pw} = ${ratio.pct}%)`,
		);
	}
});
