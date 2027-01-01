// Built-HTML regression test for Decisions #1 / Review 2 M1:
// One mark per party across ALL election kinds and ALL built pages, assigned
// once for the whole release from stable data, with zero collisions within any
// single picture.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

async function listHtmlPages(dir, rel = "") {
	const out = [];
	for (const entry of await readdir(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) out.push(...(await listHtmlPages(full, `${rel}${entry.name}/`)));
		else if (entry.name === "index.html") out.push({ route: `/${rel}`, full });
	}
	return out.sort((a, b) => a.route.localeCompare(b.route));
}

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

function collectPagePartyMarks(html, route, nameToKey) {
	const entries = [];
	const pictures = [];

	// 1. YearsPicture party buttons (skip Turnout pages whose chips are election kinds, not parties).
	if (!/^\/(?:en\/history\/turnout|verlauf\/wahlbeteiligung)\/$/.test(route)) {
		const panelPic = new Map();
		for (const m of html.matchAll(/<label\b[^>]*class="[^"]*yp-opt[^"]*"[^>]*>([\s\S]*?)<\/label>/g)) {
			const key = m[1].match(/data-yp-party-key="([^"]+)"/)?.[1];
			const shape = m[1].match(/data-marker-shape="([^"]+)"/)?.[1];
			if (key && shape) {
				entries.push({ key, shape, where: `${route} [years-picture]` });
				panelPic.set(key, shape);
			}
		}
		if (panelPic.size > 0) pictures.push({ where: `${route} [years-picture]`, byParty: panelPic });
	}

	// 2. Hemicycle legend (Council and Start council card).
	const hemiPic = new Map();
	for (const m of html.matchAll(/<li\b[^>]*class="[^"]*hemicycle-legend-item[^"]*"[^>]*>([\s\S]*?)<\/li>/g)) {
		const shape = m[1].match(/data-marker-shape="([^"]+)"/)?.[1];
		const rawName = m[1].match(/class="legend-name"[^>]*>([\s\S]*?)<\/span>/)?.[1];
		const name = rawName ? stripTags(rawName) : "";
		if (shape && name) {
			const key = nameToKey.get(name) ?? `unmapped:${name}`;
			entries.push({ key, shape, where: `${route} [hemicycle]` });
			hemiPic.set(key, shape);
		}
	}
	if (hemiPic.size > 0) pictures.push({ where: `${route} [hemicycle]`, byParty: hemiPic });

	// 3. Council comparison table rows.
	const tablePic = new Map();
	for (const m of html.matchAll(/<tr\b[^>]*data-council-seat-row="([^"]+)"[^>]*>([\s\S]*?)<\/tr>/g)) {
		const name = m[1];
		const shape = m[2].match(/data-marker-shape="([^"]+)"/)?.[1];
		if (shape) {
			const key = nameToKey.get(name) ?? `unmapped:${name}`;
			entries.push({ key, shape, where: `${route} [council-table]` });
			tablePic.set(key, shape);
		}
	}
	if (tablePic.size > 0) pictures.push({ where: `${route} [council-table]`, byParty: tablePic });

	// 4. Council seat strips.
	for (const sm of html.matchAll(/<li\b[^>]*data-council-strip="([^"]+)"[^>]*>([\s\S]*?)<\/li>/g)) {
		const year = sm[1];
		const stripPic = new Map();
		for (const im of sm[2].matchAll(
			/<span\b[^>]*class="strip-foot-item"[^>]*>([\s\S]*?)<\/span>\s*(?=<span\b[^>]*class="strip-sep"|<\/div>)/g,
		)) {
			const shape = im[1].match(/data-marker-shape="([^"]+)"/)?.[1];
			const rawName = im[1].match(/data-strip-group-name[^>]*>([\s\S]*?)<\/span>/)?.[1];
			const name = rawName ? stripTags(rawName) : "";
			if (shape && name) {
				const key = nameToKey.get(name) ?? `unmapped:${name}`;
				entries.push({ key, shape, where: `${route} [strip:${year}]` });
				stripPic.set(key, shape);
			}
		}
		if (stripPic.size > 0) pictures.push({ where: `${route} [strip:${year}]`, byParty: stripPic });
	}

	// 5. Election SeatsSummary words list.
	const seatsPic = new Map();
	for (const m of html.matchAll(/<li\b[^>]*data-seat-words-group="([^"]+)"[^>]*>([\s\S]*?)<\/li>/g)) {
		const name = m[1];
		const shape = m[2].match(/data-marker-shape="([^"]+)"/)?.[1];
		if (shape) {
			const key = nameToKey.get(name) ?? `unmapped:${name}`;
			entries.push({ key, shape, where: `${route} [seats]` });
			seatsPic.set(key, shape);
		}
	}
	if (seatsPic.size > 0) pictures.push({ where: `${route} [seats]`, byParty: seatsPic });

	return { entries, pictures };
}

test("M1 (built, release-wide): every party keeps one mark across ALL kinds and ALL built pages without colliding in any picture", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m1-release-marks-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		// Make gruene active in federal AND ended in municipal_council (present in 2018, 0/null in 2023,
		// alongside extra local voter groups), reproducing the exact cross-kind mark drift from real data.
		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const dieLinke = cat.parties.find((p) => p.key === "die-linke");
		assert.ok(dieLinke, "Fixture must have die-linke party");
		const extraLocalParties = [
			{ key: "local_vg_1", short_name: "LVG 1", name: "Lokale Wählergruppe 1", kind: "voter_group" },
			{ key: "local_vg_2", short_name: "LVG 2", name: "Lokale Wählergruppe 2", kind: "voter_group" },
			{ key: "local_vg_3", short_name: "LVG 3", name: "Lokale Wählergruppe 3", kind: "voter_group" },
		];
		cat.parties.push(...extraLocalParties);
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const muniHistPath = path.join(apiDir, "v1/elections/039990001001/history/municipal_council.json");
		const muniHist = JSON.parse(await readFile(muniHistPath, "utf8"));
		const muniTemplate = muniHist.series[0];
		// Ensure municipal_council has 3 elections so /verlauf/gemeinde/ renders TrendPanels too.
		const extraMuniDates = [
			["gemeindewahl-2013", "2013-05-26"],
			["gemeindewahl-2018", "2018-05-06"],
		];
		if (muniHist.turnout.points.length < 3) {
			const tp0 = muniHist.turnout.points[0];
			muniHist.turnout.points = [
				...extraMuniDates.map(([slug, date]) => ({ ...structuredClone(tp0), election: slug, date, joined: false })),
				...muniHist.turnout.points,
			];
			for (const s of muniHist.series) {
				const p0 = s.points[0];
				s.points = [
					...extraMuniDates.map(([slug, date]) => ({ ...structuredClone(p0), election: slug, date, joined: false })),
					...s.points,
				];
			}
		}
		// Mark gruene as ended in 2023 in municipal_council (present in 2013/2018, null in 2023)
		// while adding active local groups + die-linke, so per-kind Tier 1/Tier 2 shifts gruene's mark.
		const muniGruene = muniHist.series.find((s) => s.party.key === "gruene");
		assert.ok(muniGruene);
		muniGruene.points[muniGruene.points.length - 1] = {
			...muniGruene.points[muniGruene.points.length - 1],
			share_percent: null,
			votes: null,
		};
		for (const p of [...extraLocalParties, dieLinke]) {
			muniHist.series.push({
				...structuredClone(muniTemplate),
				party: p,
				folded: false,
				points: muniHist.turnout.points.map((tp) => ({
					...structuredClone(muniTemplate.points[0]),
					election: tp.election,
					date: tp.date,
					share_percent: 6.5,
					votes: 210,
					joined: false,
				})),
			});
		}
		await writeFile(muniHistPath, JSON.stringify(muniHist), "utf8");

		// Also include die-linke and extra local groups in council.json and gemeindewahl-2023.json seats.
		const councilPath = path.join(apiDir, "v1/elections/039990001001/council.json");
		const council = JSON.parse(await readFile(councilPath, "utf8"));
		council.seats.groups = council.seats.groups.filter((g) => g.party_key !== "gruene");
		council.seats.groups.push(
			{
				name: dieLinke.short_name,
				party_key: "die-linke",
				seats: 1,
				direct_seats: 0,
				seat_change: 0,
			},
			...extraLocalParties.map((p) => ({
				name: p.short_name,
				party_key: p.key,
				seats: 1,
				direct_seats: 0,
				seat_change: 0,
			})),
		);
		council.seats.total = council.seats.groups.reduce((a, g) => a + g.seats, 0);
		await writeFile(councilPath, JSON.stringify(council), "utf8");

		const gwPath = path.join(apiDir, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const gw = JSON.parse(await readFile(gwPath, "utf8"));
		gw.seats.groups.push({ name: dieLinke.short_name, party_key: "die-linke", seats: 1, direct_seats: 0 });
		gw.seats.total += 1;
		await writeFile(gwPath, JSON.stringify(gw), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Release marks build failed:\n${res.stderr}`);

		const nameToKey = new Map();
		for (const p of cat.parties) {
			nameToKey.set(p.short_name, p.key);
			if (!nameToKey.has(p.name)) nameToKey.set(p.name, p.key);
		}

		const pages = await listHtmlPages(outDir);
		assert.ok(pages.length > 20, `Expected > 20 built pages, got ${pages.length}`);

		const shapesByParty = new Map();
		const allPictures = [];
		for (const page of pages) {
			const html = await readFile(page.full, "utf8");
			const { entries, pictures } = collectPagePartyMarks(html, page.route, nameToKey);
			for (const { key, shape, where } of entries) {
				if (!shapesByParty.has(key)) shapesByParty.set(key, new Map());
				const map = shapesByParty.get(key);
				if (!map.has(shape)) map.set(shape, []);
				map.get(shape).push(where);
			}
			allPictures.push(...pictures);
		}

		// Sanity: gruene and die-linke must both appear across federal AND council/municipal pages.
		for (const partyKey of ["gruene", "die-linke"]) {
			const seen = shapesByParty.get(partyKey);
			assert.ok(seen && seen.size > 0, `${partyKey} must appear in built pages`);
			const places = [...seen.values()].flat();
			assert.ok(
				places.some((w) => w.includes("/verlauf/bundestag/")),
				`${partyKey} must appear on /verlauf/bundestag/`,
			);
			assert.ok(
				places.some((w) => w.includes("/gemeindevertretung/") || w.includes("/verlauf/gemeinde/")),
				`${partyKey} must appear on council or municipal history`,
			);
		}

		// Every party must keep EXACTLY ONE mark across all kinds and all built pages.
		const conflicts = [];
		for (const [partyKey, byShape] of shapesByParty.entries()) {
			if (byShape.size > 1) {
				conflicts.push({
					partyKey,
					shapes: Object.fromEntries([...byShape.entries()].map(([s, list]) => [s, list.slice(0, 3)])),
				});
			}
		}
		assert.deepEqual(conflicts, [], `Parties with multiple marks across pages:\n${JSON.stringify(conflicts, null, 2)}`);

		// Within every single picture, no two distinct parties may share a mark.
		const collisions = [];
		for (const pic of allPictures) {
			const byShape = new Map();
			for (const [partyKey, shape] of pic.byParty.entries()) {
				const prev = byShape.get(shape);
				if (prev && prev !== partyKey) collisions.push({ where: pic.where, shape, parties: [prev, partyKey] });
				byShape.set(shape, partyKey);
			}
		}
		assert.deepEqual(collisions, [], `Same-picture mark collisions:\n${JSON.stringify(collisions, null, 2)}`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
