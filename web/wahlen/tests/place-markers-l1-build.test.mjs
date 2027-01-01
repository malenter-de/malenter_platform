// Built-HTML regression test for Review 1 M5 (trends_review L1):
// Builds three places with two local parties that are absent from the
// municipality history — local_alpha on Places A & B, local_beta on Places B & C
// (in reverse order on Place B) — and verifies through the real Astro routing
// and PlaceView pipeline that each party keeps the exact same data-marker-shape
// across every built place page.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { placePath } from "../src/lib/pages.ts";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

function extractPanelShapes(html) {
	const out = new Map();
	for (const m of html.matchAll(/<label\b[^>]*class="[^"]*yp-opt[^"]*"[^>]*>([\s\S]*?)<\/label>/g)) {
		const key = m[1].match(/data-yp-party-key="([^"]+)"/)?.[1];
		const shape = m[1].match(/data-marker-shape="([^"]+)"/)?.[1];
		if (key && shape) out.set(key, shape);
	}
	return out;
}

test("M5 / L1 (built multi-place): place-only local parties receive identical data-marker-shape across built place pages", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-m5-place-l1-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");

	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));

		const catPath = path.join(apiDir, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));
		const alphaParty = {
			key: "local_alpha",
			short_name: "Alpha",
			name: "Wählergemeinschaft Alpha",
			kind: "voter_group",
		};
		const betaParty = { key: "local_beta", short_name: "Beta", name: "Wählergemeinschaft Beta", kind: "voter_group" };
		cat.parties.push(alphaParty, betaParty);
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const oberdorfRef = JSON.parse(
			await readFile(path.join(apiDir, "v1/elections/039990001001/places/oberdorf.json"), "utf8"),
		);
		const refFed = oberdorfRef.kinds.find((k) => k.kind === "federal");
		assert.ok(refFed && refFed.turnout.points.length >= 3);

		const addLocalSeries = async (placeSlug, partiesToAdd) => {
			const filePath = path.join(apiDir, `v1/elections/039990001001/places/${placeSlug}.json`);
			const place = JSON.parse(await readFile(filePath, "utf8"));
			const fed = place.kinds.find((k) => k.kind === "federal");
			assert.ok(fed && fed.series.length > 0, `${placeSlug}: missing federal kind`);
			if (fed.turnout.points.length < 3) {
				fed.turnout.points = structuredClone(refFed.turnout.points);
				for (const s of fed.series) {
					const extraPt = {
						...structuredClone(s.points[0]),
						election: refFed.turnout.points[0].election,
						date: refFed.turnout.points[0].date,
						joined: false,
					};
					s.points = [extraPt, ...s.points];
				}
			}
			const template = fed.series.find((s) => s.contest === "second_vote");
			assert.ok(template, `${placeSlug}: missing second_vote template`);
			const inserted = partiesToAdd.map(([party, share]) => ({
				...structuredClone(template),
				party,
				folded: false,
				points: template.points.map((pt) => ({ ...pt, share_percent: share, votes: 42 })),
			}));
			fed.series.splice(2, 0, ...inserted);
			await writeFile(filePath, JSON.stringify(place), "utf8");
		};

		// Place A: alpha only; Place B: beta FIRST, then alpha; Place C: beta only.
		// Shares stay high enough to sit within the unfolded panel cap on every place.
		await addLocalSeries("oberdorf", [[alphaParty, 19.5]]);
		await addLocalSeries("seefeld", [
			[betaParty, 21.2],
			[alphaParty, 18.1],
		]);
		await addLocalSeries("erlenhagen-mitte", [[betaParty, 20.4]]);

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Multi-place L1 build failed:\n${res.stderr}`);

		const readShapes = async (placeSlug) => {
			const rel = `${placePath("de", placeSlug).replace(/^\//, "")}index.html`;
			const html = await readFile(path.join(outDir, rel), "utf8");
			return extractPanelShapes(html);
		};

		const shapesA = await readShapes("oberdorf");
		const shapesB = await readShapes("seefeld");
		const shapesC = await readShapes("erlenhagen-mitte");

		const alphaA = shapesA.get("local_alpha");
		const alphaB = shapesB.get("local_alpha");
		const betaB = shapesB.get("local_beta");
		const betaC = shapesC.get("local_beta");

		assert.ok(alphaA && alphaB, `local_alpha panel missing: A=${alphaA}, B=${alphaB}`);
		assert.ok(betaB && betaC, `local_beta panel missing: B=${betaB}, C=${betaC}`);
		assert.equal(alphaA, alphaB, `local_alpha must keep one shape across places (A=${alphaA}, B=${alphaB})`);
		assert.equal(betaB, betaC, `local_beta must keep one shape across places (B=${betaB}, C=${betaC})`);
		assert.notEqual(alphaB, betaB, `local_alpha and local_beta must stay distinct on shared place (${alphaB})`);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
