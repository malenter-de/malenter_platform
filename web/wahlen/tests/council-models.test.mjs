// Unit tests for council view models, coming-elections view models, optional
// council/coming API loaders, and archive source-link labels.

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { getOptionalComingElections, getOptionalCouncil } from "../src/lib/api/client.ts";
import { buildComingViewModel } from "../src/lib/coming-models.ts";
import {
	buildCouncilViewModel,
	formatSeatGroupWords,
	memberSinceLinkLabel,
	resolveSeatGroupMarkers,
} from "../src/lib/council-models.ts";
import { indexParties } from "../src/lib/party-colours.ts";
import { formatSourceLinkLabel, isArchiveHost } from "../src/lib/source-links.ts";
import { buildHistoryYearsModel } from "../src/lib/years-picture-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");
const FIXTURE_ARS = "039990001001";

async function withEnv(overrides, fn) {
	const prev = {};
	for (const [k, v] of Object.entries(overrides)) {
		prev[k] = process.env[k];
		if (v === undefined) delete process.env[k];
		else process.env[k] = v;
	}
	try {
		return await fn();
	} finally {
		for (const [k, v] of Object.entries(prev)) {
			if (v === undefined) delete process.env[k];
			else process.env[k] = v;
		}
	}
}

test("buildCouncilViewModel keeps null since/profile/direct_seats truthful, unifies party marks, preserves Wählergruppen verbatim, and shows lost-all-seats groups", async () => {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}.json`), "utf8"));
	const council = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"));
	const municipalHistory = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/history/municipal_council.json`), "utf8"),
	);

	// Add a group that lost all seats (only in earlier council) + a source-grouped "Wählergruppen" entry.
	const councilWithLost = structuredClone(council);
	councilWithLost.earlier[0].seats.groups.push({
		name: "DIE LINKE",
		party_key: "linke",
		seats: 2,
		direct_seats: null,
	});
	councilWithLost.earlier.push({
		election: "gemeindewahl-1994",
		date: "1994-03-20",
		seats: {
			total: 19,
			majority: 10,
			groups: [
				{ name: "CDU", party_key: "cdu", seats: 9, direct_seats: null },
				{ name: "SPD", party_key: "spd", seats: 7, direct_seats: null },
				{ name: "Wählergruppen", party_key: null, seats: 3, direct_seats: null },
			],
		},
		source_url: "https://erlenhagen.example/wahlen/1994",
	});

	const vmDe = buildCouncilViewModel(councilWithLost, catalogue, "de", { municipalHistory });
	const vmEn = buildCouncilViewModel(councilWithLost, catalogue, "en", { municipalHistory });

	assert.equal(vmDe.seatsTotal, 19);
	assert.equal(vmDe.seatsMajority, 10);
	assert.equal(vmDe.electionHref, "/wahl/gemeindewahl-2023/");
	assert.equal(vmEn.electionHref, "/en/election/gemeindewahl-2023/");

	// Local group without party_key and local voter_group both use party-neutral, and carry distinct unified shapes.
	const bfRow = vmDe.seatRows.find((r) => r.name === "Bürgerforum Erlenhagen");
	const ubeRow = vmDe.seatRows.find((r) => r.name === "UBE");
	assert.ok(bfRow && ubeRow);
	assert.equal(bfRow.colourClass, "party-neutral");
	assert.equal(ubeRow.colourClass, "party-neutral");
	assert.notEqual(bfRow.shape, ubeRow.shape);

	// Party marks match both YearsPicture (municipal_council history) and SeatsSummary on ElectionView.
	const historyModel = buildHistoryYearsModel({
		history: municipalHistory,
		activeContest: "single",
		catalogue,
		locale: "de",
	});
	const partyMap = indexParties(catalogue.parties);
	const electionSeatShapes = resolveSeatGroupMarkers({
		groups: councilWithLost.seats.groups,
		partyMap,
		municipalHistory,
	});
	for (let i = 0; i < vmDe.seatRows.length; i++) {
		const row = vmDe.seatRows[i];
		const partyKey = councilWithLost.seats.groups[i]?.party_key;
		assert.equal(row.shape, electionSeatShapes[i], `Shape for ${row.name} must match ElectionView SeatsSummary`);
		const histSeries = partyKey ? historyModel.series.find((s) => s.key === partyKey) : undefined;
		if (histSeries) {
			assert.equal(row.shape, histSeries.markerShape, `Shape for ${row.name} must match History YearsPicture`);
		}
	}

	// Lost-all-seats list includes DIE LINKE which held seats in the previous council.
	const linkeLost = vmDe.lostAllSeats.find((r) => r.name === "DIE LINKE");
	assert.ok(linkeLost, "lostAllSeats must include group that lost all seats since previous council");
	assert.equal(linkeLost.seatsText, "2 Sitze");

	// Earlier strips exclude the current council and preserve source-grouped "Wählergruppen" verbatim.
	assert.equal(
		vmDe.earlierStrips.some((s) => s.year === "2023"),
		false,
		"earlierStrips must not repeat the current council",
	);
	const strip1994 = vmDe.earlierStrips.find((s) => s.year === "1994");
	assert.ok(strip1994);
	assert.ok(
		strip1994.groups.some((g) => g.name === "Wählergruppen" && g.seats === 3),
		'"Wählergruppen" must stay printed verbatim',
	);
	assert.ok(
		vmDe.earlierLegend.some((item) => item.name === "Wählergruppen"),
		"Shared earlierLegend must include groups from earlier councils",
	);

	// Members are grouped by parliamentary group; null since/profile stay null.
	const allMembers = vmDe.memberGroups.flatMap((g) => g.members);
	const noSince = allMembers.find((m) => m.name === "Svenja Brandt");
	assert.ok(noSince);
	assert.equal(noSince.sinceIso, null);
	assert.equal(noSince.sinceFormatted, null);
	assert.equal(noSince.sinceUrl, null);
	assert.equal(noSince.sinceMissing, true);

	const noProfile = allMembers.find((m) => m.name === "Dirk Engel");
	assert.ok(noProfile);
	assert.equal(noProfile.profileUrl, null);

	// German public office names in fixture name the office rather than using slash forms.
	for (const member of allMembers) {
		if (member.role !== null) {
			assert.equal(member.role.includes("/"), false, `German office name must not use slash form: ${member.role}`);
		}
	}

	// Note-only change keeps date/sourceUrl null and is merged into its group's member list.
	const allGroupChanges = [...vmDe.memberGroups.flatMap((g) => g.otherChanges), ...vmDe.unmatchedChanges];
	const noteOnly = allGroupChanges.find((c) => c.sourceUrl === null);
	assert.ok(noteOnly);
	assert.equal(noteOnly.dateIso, null);
	assert.match(noteOnly.note ?? "", /Bekanntmachung/);

	// Four elsewhere levels in API order.
	assert.deepEqual(
		vmEn.elsewhere.map((e) => e.level),
		["district", "state", "federal", "european"],
	);

	// Election seats in words formatter.
	assert.equal(
		formatSeatGroupWords({ name: "CDU", seats: 11, direct_seats: 11 }, "de"),
		"CDU 11 Sitze, alle direkt gewählt",
	);
	assert.equal(formatSeatGroupWords({ name: "SPD", seats: 6, direct_seats: 1 }, "de"), "SPD 6 Sitze, 1 direkt gewählt");
	assert.equal(formatSeatGroupWords({ name: "FDP", seats: 2, direct_seats: 0 }, "de"), "FDP 2 Sitze");
	assert.equal(
		formatSeatGroupWords({ name: "CDU", seats: 11, direct_seats: 11 }, "en"),
		"CDU 11 seats, all directly elected",
	);
});

test("buildComingViewModel preserves order, explains all four certainty kinds, and never renders a span as a single day", async () => {
	const coming = JSON.parse(await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/coming.json`), "utf8"));
	const vmDe = buildComingViewModel(coming, "de", "https://wahlen.erlenhagen.example");
	const vmEn = buildComingViewModel(coming, "en", "https://wahlen.erlenhagen.example");

	assert.equal(vmDe.entries.length, 4);
	assert.equal(vmDe.fixedCount, 1);
	assert.equal(vmDe.icsHref, "/termine/wahlen.ics");
	assert.equal(vmDe.icsSubscribeUrl, "https://wahlen.erlenhagen.example/termine/wahlen.ics");
	assert.equal(vmEn.icsHref, "/en/dates/elections.ics");
	assert.equal(vmEn.icsSubscribeUrl, "https://wahlen.erlenhagen.example/en/dates/elections.ics");

	assert.deepEqual(
		vmDe.entries.map((e) => e.certainty),
		["fixed", "calculated", "announced", "window"],
	);

	// Fixed has fixedIsoDate; non-fixed entries keep fixedIsoDate null and rely on `when` without a duplicate span line.
	assert.equal(vmDe.entries[0].fixedIsoDate, "2027-04-18");
	assert.equal("spanText" in vmDe.entries[0], false);

	assert.equal(vmDe.entries[1].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[1], false);
	assert.match(vmDe.entries[1].when, /November 2027 und April 2028/);
	assert.match(vmDe.entries[1].certaintyLabel, /nicht amtlich/i);
	assert.match(vmEn.entries[1].certaintyLabel, /not official/i);

	assert.equal(vmDe.entries[2].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[2], false);

	assert.equal(vmDe.entries[3].fixedIsoDate, null);
	assert.equal("spanText" in vmDe.entries[3], false);
	assert.match(vmDe.entries[3].when, /Ende Januar und Ende März 2029/);
});

test("getOptionalCouncil and getOptionalComingElections return null when absent and fail loudly on invalid, wrong ARS, or wrong release", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-optional-client-"));
	const councilFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/council.json`);
	const comingFile = path.join(tmpDir, `v1/elections/${FIXTURE_ARS}/coming.json`);
	const validCouncil = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"),
	);
	const validComing = JSON.parse(
		await readFile(path.join(fixtureApi, `v1/elections/${FIXTURE_ARS}/coming.json`), "utf8"),
	);
	try {
		await cp(fixtureApi, tmpDir, { recursive: true });
		await rm(councilFile);
		await rm(comingFile);

		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			assert.equal(await getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), null);
			assert.equal(await getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), null);
		});

		// Corrupt / schema-invalid JSON fails loudly for both loaders.
		await writeFile(councilFile, '{"bad":true}', "utf8");
		await writeFile(comingFile, "{not-json", "utf8");
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("council.json"),
			);
			await assert.rejects(
				() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"),
				(err) => err instanceof Error && err.message.includes("coming.json"),
			);
		});

		// Mismatched area.ars fails loudly for both loaders.
		await writeFile(
			councilFile,
			JSON.stringify({ ...validCouncil, area: { ars: "999999999999", name: "Other" } }),
			"utf8",
		);
		await writeFile(
			comingFile,
			JSON.stringify({ ...validComing, area: { ars: "999999999999", name: "Other" } }),
			"utf8",
		);
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), /area\.ars|ARS/i);
			await assert.rejects(() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), /area\.ars|ARS/i);
		});

		// Mismatched release.label fails loudly for both loaders.
		await writeFile(
			councilFile,
			JSON.stringify({ ...validCouncil, release: { ...validCouncil.release, label: "2099-01-01.1" } }),
			"utf8",
		);
		await writeFile(
			comingFile,
			JSON.stringify({ ...validComing, release: { ...validComing.release, label: "2099-01-01.1" } }),
			"utf8",
		);
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(() => getOptionalCouncil(FIXTURE_ARS, "2026-03-01.1"), /release/i);
			await assert.rejects(() => getOptionalComingElections(FIXTURE_ARS, "2026-03-01.1"), /release/i);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});

test("formatSourceLinkLabel and memberSinceLinkLabel label web.archive.org as archived official page in DE and EN", () => {
	const archivedUrl = "https://web.archive.org/web/20191122003241/https://erlenhagen.example/docs/gw2013.pdf";
	const officialUrl = "https://erlenhagen.example/wahlen/gw-2018.pdf";

	assert.equal(isArchiveHost(archivedUrl), true);
	assert.equal(isArchiveHost("web.archive.org"), true);
	assert.equal(isArchiveHost(officialUrl), false);

	assert.equal(
		formatSourceLinkLabel(archivedUrl, "de", "Amtliche Quelle 2013 auf web.archive.org öffnen"),
		"Archivierte amtliche Seite (web.archive.org)",
	);
	assert.equal(
		formatSourceLinkLabel(archivedUrl, "en", "Open official source 2013 on web.archive.org"),
		"Archived official page (web.archive.org)",
	);
	assert.equal(
		formatSourceLinkLabel(officialUrl, "de", "Amtliche Quelle 2018 auf erlenhagen.example öffnen"),
		"Amtliche Quelle 2018 auf erlenhagen.example öffnen",
	);

	// Mirrored copy must never be labelled as an official original file.
	const mirrorUrl = "https://github.com/example/election_data/blob/deadbeef/ltw_2000.xls";
	assert.equal(
		formatSourceLinkLabel(mirrorUrl, "de", "Amtliche Originaldatei auf github.com öffnen", "mirror"),
		"Aufbewahrte Kopie auf github.com öffnen",
	);
	assert.equal(
		formatSourceLinkLabel(mirrorUrl, "en", "Open official file on github.com", "mirror"),
		"Open kept copy on github.com",
	);

	// Member `since_url` hosted on web.archive.org must announce archived official page, not official notice on archive.
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14. Mai 2023", archivedUrl, "de"),
		"14. Mai 2023 – Archivierte amtliche Seite (web.archive.org) (Katrin Albrecht)",
	);
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14 May 2023", archivedUrl, "en"),
		"14 May 2023 – Archived official page (web.archive.org) (Katrin Albrecht)",
	);
	assert.equal(
		memberSinceLinkLabel("Katrin Albrecht", "14. Mai 2023", "erlenhagen.example", "de"),
		"14. Mai 2023 – amtliche Bekanntmachung für Katrin Albrecht auf erlenhagen.example öffnen",
	);
});
