// Built-site verification for Requirement 7 (wa-reference-state):
// With the invented municipality (039990001001), a state election carrying a
// reference for an invented state ("Musterland" / "Sample State") renders the
// area name from the answer in both German and English across election, history,
// and place pages, and never prints a fixed "Deutschland" / "Germany" beside it.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

const STATE_AREA = {
	level: "state",
	key: "030000000000",
	name: { de: "Musterland", en: "Sample State" },
};

function makeStateRefContest(contest) {
	return {
		kind: contest.kind,
		turnout: {
			...contest.turnout,
			entitled: (contest.turnout.entitled ?? 1000) * 100,
			voters: (contest.turnout.voters ?? 700) * 100,
			invalid: (contest.turnout.invalid ?? 10) * 100,
			valid: (contest.turnout.valid ?? 690) * 100,
		},
		options: contest.options.map((o, idx) => ({
			party_key: o.party_key,
			alliance_key: null,
			printed_short: o.printed_short ?? o.printed_name,
			votes: (o.votes ?? 100) * 100,
			share_percent: idx === 0 ? Math.max(0, Number(((o.share_percent ?? 20) - 4.0).toFixed(1))) : o.share_percent,
		})),
	};
}

function attachStateReference(el) {
	const refRes = el.result.map(makeStateRefContest);
	const refBb = el.ballot_box_result.map(makeStateRefContest);
	el.references = [
		{
			area: STATE_AREA,
			result: refRes,
			ballot_box_result: refBb,
			reason: null,
			source_id: el.sources[0]?.id ?? "src-state",
		},
	];
	el.references_reason = null;

	const attachToContest = (c, refPool) => {
		const rc = refPool.find((r) => r.kind === c.kind);
		if (!rc) return;
		for (const opt of c.options) {
			const ro = rc.options.find((r) => r.party_key && r.party_key === opt.party_key);
			if (!ro) continue;
			const pts =
				opt.share_percent !== null && ro.share_percent !== null
					? Number((opt.share_percent - ro.share_percent).toFixed(1))
					: null;
			opt.against = [
				...(opt.against ?? []),
				{
					area_key: STATE_AREA.key,
					name: ro.printed_short,
					share_percent: ro.share_percent,
					points: pts,
					reason: null,
				},
			];
		}
		if (c.findings) {
			const top = c.options[0];
			const roTop = rc.options.find((r) => r.party_key && r.party_key === top?.party_key);
			if (top && roTop) {
				c.findings.against = [
					...(c.findings.against ?? []),
					{
						area_key: STATE_AREA.key,
						most_above: [
							{
								option: {
									party_key: top.party_key,
									printed_name: top.printed_name,
									printed_short: top.printed_short,
									share_percent: top.share_percent,
									votes: top.votes,
								},
								points: 4.0,
								against_name: roTop.printed_short,
								against_share_percent: roTop.share_percent,
							},
						],
						most_below: [],
					},
				];
			}
		}
	};

	for (const c of el.result) attachToContest(c, refRes);
	for (const c of el.ballot_box_result) attachToContest(c, refBb);
	for (const p of el.places) {
		for (const c of p.contests) {
			attachToContest(c, c.turnout.basis === "ballot_box" ? refBb : refRes);
		}
	}
	for (const pf of el.places_findings ?? []) {
		const rc = (pf.basis === "ballot_box" ? refBb : refRes).find((r) => r.kind === pf.contest);
		if (!rc) continue;
		for (const entry of pf.parties ?? []) {
			const ro = rc.options.find((r) => r.party_key && r.party_key === entry.party_key);
			if (!ro) continue;
			entry.references = [
				{
					area_key: STATE_AREA.key,
					name: ro.printed_short,
					share_percent: ro.share_percent,
					votes: ro.votes,
				},
			];
		}
	}
}

test("Req 7: state election with invented state renders Musterland / Sample State in DE and EN with no Germany beside it", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-state-ref-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-state-ref-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const baseDir = path.join(apiCopy, "v1/elections/039990001001");
		const catPath = path.join(apiCopy, "v1/elections/039990001001.json");
		const cat = JSON.parse(await readFile(catPath, "utf8"));

		// Create 3 invented state elections (2012, 2017, 2022) so history & place render full trend panels + legend.
		const specs = [
			["bundestagswahl-2017", "landtagswahl-2012", "2012-05-06", "Landtagswahl 2012", "State election 2012"],
			["bundestagswahl-2021", "landtagswahl-2017", "2017-05-07", "Landtagswahl 2017", "State election 2017"],
			["bundestagswahl-2025", "landtagswahl-2022", "2022-05-08", "Landtagswahl 2022", "State election 2022"],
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
			attachStateReference(el);
			await writeFile(path.join(baseDir, `elections/${newSlug}.json`), JSON.stringify(el), "utf8");
			cat.elections.push(el.election);
		}
		await writeFile(catPath, JSON.stringify(cat), "utf8");

		const remapPoints = (points) =>
			points.map((p) => ({
				...p,
				election: slugMap.get(p.election) ?? p.election,
				date: dateMap.get(p.election) ?? p.date,
			}));

		// Create history/state.json with reference_series for Musterland / Sample State
		const histFed = JSON.parse(await readFile(path.join(baseDir, "history/federal.json"), "utf8"));
		const stateSeries = histFed.series.map((s) => ({ ...s, points: remapPoints(s.points) }));
		const histState = {
			...histFed,
			kind: "state",
			series: stateSeries,
			reference_series: [
				{
					area: STATE_AREA,
					series: stateSeries.map((s) => ({
						...s,
						points: s.points.map((p) => ({
							...p,
							votes: p.votes !== null ? p.votes * 100 : null,
							share_percent: p.share_percent !== null ? Math.max(0, Number((p.share_percent - 2.0).toFixed(1))) : null,
						})),
					})),
					findings: [],
				},
			],
			turnout: {
				kind: "state",
				points: remapPoints(histFed.turnout.points),
			},
		};
		await writeFile(path.join(baseDir, "history/state.json"), JSON.stringify(histState), "utf8");

		// Attach state kind with Musterland / Sample State reference_series to erlenhagen-mitte
		const placePath = path.join(baseDir, "places/erlenhagen-mitte.json");
		const place = JSON.parse(await readFile(placePath, "utf8"));
		const fedKind = place.kinds.find((k) => k.kind === "federal");
		const plSeries = fedKind.series.map((s) => ({ ...s, points: remapPoints(s.points) }));
		const muniSeries = fedKind.municipality_series.map((s) => ({ ...s, points: remapPoints(s.points) }));
		place.kinds.push({
			...fedKind,
			kind: "state",
			series: plSeries,
			municipality_series: muniSeries,
			reference_series: [
				{
					area: STATE_AREA,
					series: muniSeries.map((s) => ({
						...s,
						points: s.points.map((p) => ({
							...p,
							votes: p.votes !== null ? p.votes * 100 : null,
							share_percent: p.share_percent !== null ? Math.max(0, Number((p.share_percent - 2.0).toFixed(1))) : null,
						})),
					})),
					findings: [],
				},
			],
			turnout: {
				kind: "state",
				points: remapPoints(fedKind.turnout.points),
			},
		});
		await writeFile(placePath, JSON.stringify(place), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		const stripPartyAndLicenceDe = (text) =>
			text
				.replace(/Alternative für Deutschland/g, "")
				.replace(/Volt Deutschland/g, "")
				.replace(/Datenlizenz Deutschland/g, "")
				.replace(/Deutschlands/g, "");
		const stripLicenceEn = (text) => text.replace(/Data licence Germany/g, "");

		// Election page (DE & EN): names Musterland / Sample State, never Deutschland / Germany
		const elDe = visibleText(await readFile(path.join(outDir, "wahl/landtagswahl-2022/index.html"), "utf8"));
		const elEn = visibleText(await readFile(path.join(outDir, "en/election/landtagswahl-2022/index.html"), "utf8"));
		assert.ok(elDe.includes("Musterland"), "DE state election page must name Musterland");
		assert.ok(elEn.includes("Sample State"), "EN state election page must name Sample State");
		assert.ok(
			!stripPartyAndLicenceDe(elDe).includes("Deutschland"),
			"DE state election page must not print Deutschland beside state reference",
		);
		assert.ok(
			!stripLicenceEn(elEn).includes("Germany"),
			"EN state election page must not print Germany beside state reference",
		);

		// History page (DE & EN)
		const hDe = visibleText(await readFile(path.join(outDir, "verlauf/landtag/index.html"), "utf8"));
		const hEn = visibleText(await readFile(path.join(outDir, "en/history/state/index.html"), "utf8"));
		assert.ok(hDe.includes("Musterland"), "DE state history page must name Musterland");
		assert.ok(hEn.includes("Sample State"), "EN state history page must name Sample State");
		assert.ok(!stripPartyAndLicenceDe(hDe).includes("Deutschland"), "DE state history page must not print Deutschland");
		assert.ok(!stripLicenceEn(hEn).includes("Germany"), "EN state history page must not print Germany");

		// Place page (DE & EN)
		const pDe = visibleText(await readFile(path.join(outDir, "ort/erlenhagen-mitte/landtag/index.html"), "utf8"));
		const pEn = visibleText(await readFile(path.join(outDir, "en/place/erlenhagen-mitte/state/index.html"), "utf8"));
		assert.ok(pDe.includes("Musterland"), "DE state place page must name Musterland");
		assert.ok(pEn.includes("Sample State"), "EN state place page must name Sample State");
		assert.ok(!stripPartyAndLicenceDe(pDe).includes("Deutschland"), "DE state place page must not print Deutschland");
		assert.ok(!stripLicenceEn(pEn).includes("Germany"), "EN state place page must not print Germany");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});
