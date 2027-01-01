// Built-site verification for Review 1 Finding 1 (wa-reference-state):
// When single-vote state elections continue into the two-vote second_vote line,
// the bilingual continuation note appears not only on the single-vote election
// page, but also on the history page, the place page, and the first two-vote
// election page (in both German and English).

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

const CONTINUATION_NOTE = {
	de: "Bis 1996 hatte man eine Stimme, seit 2000 zwei. Verglichen wird mit der Zweitstimme.",
	en: "Until 1996 voters had one vote, since 2000 two. Comparisons are made against the second vote.",
};

test("Review 1 Finding 1: single-to-two-vote continuation note renders on history, place and transition election pages (DE & EN)", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-cont-note-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-cont-note-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const baseDir = path.join(apiCopy, "v1/elections/039990001001");
		const catPath = path.join(apiCopy, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));

		const specs = [
			["bundestagswahl-2017", "landtagswahl-1996", "1996-03-24", "Landtagswahl 1996", "State election 1996"],
			["bundestagswahl-2021", "landtagswahl-2000", "2000-02-27", "Landtagswahl 2000", "State election 2000"],
			["bundestagswahl-2025", "landtagswahl-2005", "2005-02-20", "Landtagswahl 2005", "State election 2005"],
		];
		const slugMap = new Map(specs.map(([oldS, newS]) => [oldS, newS]));
		const dateMap = new Map(specs.map(([oldS, , dt]) => [oldS, dt]));

		for (const [idx, [srcSlug, newSlug, dt, titleDe, titleEn]] of specs.entries()) {
			const el = JSON.parse(await readFile(path.join(baseDir, `elections/${srcSlug}.json`), "utf8"));
			el.election = {
				...el.election,
				slug: newSlug,
				kind: "state",
				date: dt,
				title: { de: titleDe, en: titleEn },
			};
			el.previous = idx > 0 ? specs[idx - 1][1] : null;
			el.next = idx + 1 < specs.length ? specs[idx + 1][1] : null;
			if (idx === 0) {
				el.result = [{ ...el.result[0], kind: "single" }];
				el.ballot_box_result = el.ballot_box_result.length > 0 ? [{ ...el.ballot_box_result[0], kind: "single" }] : [];
				for (const pl of el.places) {
					pl.contests = [{ ...pl.contests[0], kind: "single" }];
				}
				for (const u of el.units) {
					u.contests = [{ ...u.contests[0], kind: "single" }];
				}
				for (const pf of el.places_findings ?? []) {
					pf.contest = "single";
				}
				el.notes = [{ ...CONTINUATION_NOTE, kind: "reading" }];
			} else if (idx === 1) {
				el.notes = [{ ...CONTINUATION_NOTE, kind: "reading" }];
			}
			await writeFile(path.join(baseDir, `elections/${newSlug}.json`), JSON.stringify(el), "utf8");
			cat.elections.push(el.election);
		}
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const remapPoints = (points, markFirstSingle) =>
			points.map((p, i) => ({
				...p,
				election: slugMap.get(p.election) ?? p.election,
				date: dateMap.get(p.election) ?? p.date,
				...(markFirstSingle && i === 0 ? { source_contest: "single" } : {}),
			}));

		const histFed = JSON.parse(await readFile(path.join(baseDir, "history/federal.json"), "utf8"));
		const histState = {
			...histFed,
			kind: "state",
			notes: [CONTINUATION_NOTE],
			series: histFed.series.map((s) => ({
				...s,
				points: remapPoints(s.points, s.contest === "second_vote"),
			})),
			reference_series: [],
			turnout: {
				kind: "state",
				points: remapPoints(histFed.turnout.points, false),
			},
		};
		await writeFile(path.join(baseDir, "history/state.json"), JSON.stringify(histState), "utf8");

		const placePath = path.join(baseDir, "places/erlenhagen-mitte.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		const fedKind = place.kinds.find((k) => k.kind === "federal");
		place.kinds.push({
			...fedKind,
			kind: "state",
			notes: [CONTINUATION_NOTE],
			series: fedKind.series.map((s) => ({
				...s,
				points: remapPoints(s.points, s.contest === "second_vote"),
			})),
			municipality_series: fedKind.municipality_series.map((s) => ({
				...s,
				points: remapPoints(s.points, s.contest === "second_vote"),
			})),
			reference_series: [],
			turnout: {
				kind: "state",
				points: remapPoints(fedKind.turnout.points, false),
			},
		});
		await writeFile(placePath, JSON.stringify(place), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		for (const [label, relPath, expected] of [
			["DE history", "verlauf/landtag/index.html", CONTINUATION_NOTE.de],
			["EN history", "en/history/state/index.html", CONTINUATION_NOTE.en],
			["DE place", "ort/erlenhagen-mitte/landtag/index.html", CONTINUATION_NOTE.de],
			["EN place", "en/place/erlenhagen-mitte/state/index.html", CONTINUATION_NOTE.en],
			["DE transition election", "wahl/landtagswahl-2000/index.html", CONTINUATION_NOTE.de],
			["EN transition election", "en/election/landtagswahl-2000/index.html", CONTINUATION_NOTE.en],
		]) {
			const html = await readFile(path.join(outDir, relPath), "utf8");
			assert.ok(visibleText(html).includes(expected), `${label} must render the continuation note`);
		}
		// The first votes began with the two-vote ballot: their line crosses no change.
		for (const [relPath, note] of [
			["verlauf/landtag/erststimme/index.html", CONTINUATION_NOTE.de],
			["en/history/state/first-vote/index.html", CONTINUATION_NOTE.en],
			["ort/erlenhagen-mitte/landtag/erststimme/index.html", CONTINUATION_NOTE.de],
			["en/place/erlenhagen-mitte/state/first-vote/index.html", CONTINUATION_NOTE.en],
		]) {
			const html = await readFile(path.join(outDir, relPath), "utf8");
			assert.ok(!visibleText(html).includes(note), `${relPath} compares first votes and must not carry the note`);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});
