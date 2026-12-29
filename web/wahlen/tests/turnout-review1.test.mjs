// Regression tests reproducing Review 1 turnout & start findings (H1, M1, M2, M3).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { buildHomeTurnoutSummary, buildTurnoutViewModel } from "../src/lib/history-view-models.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api/v1/elections/039990001001");

async function loadFixture() {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApi, "../039990001001.json"), "utf8"));
	const turnoutHistory = JSON.parse(await readFile(path.join(fixtureApi, "turnout.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(await readFile(path.join(fixtureApi, `elections/${ref.slug}.json`), "utf8")),
		);
	}
	return { catalogue, turnoutHistory, detailsBySlug };
}

function withGermanyRef(detail, turnoutPercent, withCardPercent) {
	return {
		...detail,
		references: [
			{
				area: { key: "germany", name: { de: "Deutschland", en: "Germany" } },
				result: [
					{
						kind: "second_vote",
						options: [],
						turnout: {
							basis: "all",
							entitled: 60000000,
							voters: 48000000,
							turnout_percent: turnoutPercent,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: withCardPercent,
							valid: null,
							invalid: null,
						},
					},
				],
			},
		],
	};
}

test("H1: turnout stepper never captions an election that took place as 'keine Wahl' / 'no election'", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const cat = structuredClone(catalogue);
	cat.gaps.push({
		kind: "municipal_council",
		from: "2013-05-26",
		to: "2013-05-26",
		missing: "votes",
		note: {
			de: "Gemeindewahl 2013: nur Gewählte veröffentlicht.",
			en: "2013 municipal council election: elected members only.",
		},
	});
	const th = {
		...turnoutHistory,
		series: [
			{
				kind: "federal",
				points: [
					{
						election: "bundestagswahl-2013",
						date: "2013-09-22",
						turnout: {
							basis: "all",
							entitled: 9000,
							voters: 6500,
							turnout_percent: 72.2,
							ballot_box_percent: null,
							with_card: 1200,
							with_card_percent: 13.3,
							valid: 6400,
							invalid: 100,
						},
						joined: true,
						break_reason: null,
					},
				],
			},
			{
				kind: "district_council",
				points: [
					{
						election: "kreiswahl-2008",
						date: "2008-05-25",
						turnout: {
							basis: "all",
							entitled: 9157,
							voters: 4652,
							turnout_percent: 50.8,
							ballot_box_percent: null,
							with_card: 527,
							with_card_percent: 5.8,
							valid: 4530,
							invalid: 122,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "kreiswahl-2013",
						date: "2013-05-26",
						turnout: {
							basis: "unknown",
							entitled: 9163,
							voters: 4285,
							turnout_percent: null,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4198,
							invalid: null,
						},
						joined: false,
						break_reason: {
							de: "Quelle nennt Briefwahlbasis nicht.",
							en: "Source does not state postal basis.",
						},
					},
					{
						election: "kreiswahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9237,
							voters: 4306,
							turnout_percent: 46.6,
							ballot_box_percent: null,
							with_card: 866,
							with_card_percent: 9.4,
							valid: 4241,
							invalid: 65,
						},
						joined: false,
						break_reason: null,
					},
				],
			},
			{
				kind: "municipal_council",
				points: [
					{
						election: "gemeindewahl-2008",
						date: "2008-05-25",
						turnout: {
							basis: "unknown",
							entitled: 9134,
							voters: 4644,
							turnout_percent: null,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4548,
							invalid: 96,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "gemeindewahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9228,
							voters: 4307,
							turnout_percent: 46.7,
							ballot_box_percent: null,
							with_card: 866,
							with_card_percent: 9.4,
							valid: 4246,
							invalid: 61,
						},
						joined: false,
						break_reason: {
							de: "Gemeindewahl 2013: nur Gewählte veröffentlicht.",
							en: "2013 municipal council election: elected members only.",
						},
					},
				],
			},
		],
	};

	for (const [locale, forbidden] of [
		["de", "keine Wahl"],
		["en", "no election"],
	]) {
		const vm = buildTurnoutViewModel(th, cat, locale);
		for (const panelGroup of [vm.turnoutPanels, vm.postalPanels]) {
			assert.ok(panelGroup);
			const muni = panelGroup.panels.find((p) => p.partyKey === "municipal_council");
			const dist = panelGroup.panels.find((p) => p.partyKey === "district_council");
			assert.ok(muni && dist);

			// 2008-05-25: municipal_council voted on the exact same date with unknown basis.
			const muni2008 = muni.captions.find((c) => c.key === "2008-05-25");
			assert.ok(muni2008);
			assert.notEqual(
				muni2008.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2008 municipal election must not say '${forbidden}'`,
			);

			// 2013-09-22 (sole step labelled "2013"): both municipal (in gaps) and district (in turnout.json) voted in 2013.
			const muni2013 = muni.captions.find((c) => c.key === "2013-09-22");
			const dist2013 = dist.captions.find((c) => c.key === "2013-09-22");
			assert.ok(muni2013 && dist2013);
			assert.notEqual(
				muni2013.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2013 municipal election must not say '${forbidden}'`,
			);
			assert.notEqual(
				dist2013.shareText,
				forbidden,
				`${locale} ${panelGroup.mode}: 2013 district election must not say '${forbidden}'`,
			);

			// Control: federal did NOT hold an election in 2008 -> 'keine Wahl' / 'no election' stays true there.
			const fed = panelGroup.panels.find((p) => p.partyKey === "federal");
			assert.equal(fed?.captions.find((c) => c.key === "2008-05-25")?.shareText, forbidden);
		}
	}
});

test("M1: buildTurnoutViewModel exposes reference turnout and polling-card shares in rows and CSV", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	detailsBySlug.set("bundestagswahl-2025", withGermanyRef(detailsBySlug.get("bundestagswahl-2025"), 82.5, 36.8));
	detailsBySlug.set("bundestagswahl-2021", withGermanyRef(detailsBySlug.get("bundestagswahl-2021"), 76.4, 47.3));

	for (const [locale, areaName, turnout2021, card2021] of [
		["de", "Deutschland", "76,4", "47,3"],
		["en", "Germany", "76.4", "47.3"],
	]) {
		const vm = buildTurnoutViewModel(turnoutHistory, catalogue, locale, detailsBySlug);
		const row2021 = vm.rows.find((r) => r.slug === "bundestagswahl-2021");
		assert.ok(row2021, `${locale}: missing bundestagswahl-2021 row`);
		assert.ok(
			Array.isArray(row2021.references) && row2021.references.length === 1,
			`${locale}: missing references on 2021 row`,
		);
		assert.equal(row2021.references[0].areaName, areaName);
		assert.ok(row2021.references[0].turnoutPercentText.includes(turnout2021));
		assert.ok(row2021.references[0].withCardPercentText.includes(card2021));

		const csv = decodeURIComponent(vm.csvHref.slice("data:text/csv;charset=utf-8,".length));
		assert.ok(
			csv.includes(areaName) && csv.includes("76.4") && csv.includes("47.3"),
			`${locale}: CSV missing 2021 reference`,
		);
	}
});

test("M2: buildHomeTurnoutSummary omits reference when latest election has no reference (never falls back to older election)", async () => {
	const { catalogue, turnoutHistory, detailsBySlug } = await loadFixture();
	detailsBySlug.set("bundestagswahl-2021", withGermanyRef(detailsBySlug.get("bundestagswahl-2021"), 76.4, 47.3));
	detailsBySlug.set("bundestagswahl-2025", { ...detailsBySlug.get("bundestagswahl-2025"), references: [] });

	const summary = buildHomeTurnoutSummary(turnoutHistory, "de", { catalogue, detailsBySlug });
	const fedRow = summary.rows.find((r) => r.kind === "federal");
	assert.ok(fedRow);
	assert.equal(fedRow.lastYear, "2025");
	assert.equal(fedRow.refText, null, `2025 has no reference, got "${fedRow.refText}"`);
});

test("M3: collectTurnoutBreaks preserves break_reason when series starts with a null point", async () => {
	const { catalogue, turnoutHistory } = await loadFixture();
	const th = {
		...turnoutHistory,
		series: [
			{
				kind: "municipal_council",
				points: [
					{
						election: "gemeindewahl-2008",
						date: "2008-05-25",
						turnout: {
							basis: "unknown",
							entitled: 9134,
							voters: 4644,
							turnout_percent: null,
							ballot_box_percent: null,
							with_card: null,
							with_card_percent: null,
							valid: 4548,
							invalid: 96,
						},
						joined: false,
						break_reason: null,
					},
					{
						election: "gemeindewahl-2018",
						date: "2018-05-06",
						turnout: {
							basis: "all",
							entitled: 9228,
							voters: 4307,
							turnout_percent: 46.7,
							ballot_box_percent: null,
							with_card: 866,
							with_card_percent: 9.4,
							valid: 4246,
							invalid: 61,
						},
						joined: false,
						break_reason: {
							de: "Gemeindewahl 2013: Die archivierte Bekanntmachung nennt nur die Gewählten.",
							en: "2013 municipal council election: archived notice lists elected members only.",
						},
					},
				],
			},
		],
	};

	const vmDe = buildTurnoutViewModel(th, catalogue, "de");
	assert.ok(
		vmDe.turnoutPanels?.breakReasons.some((b) => b.reason.startsWith("Gemeindewahl 2013:")),
		"DE turnout breakReasons must keep leading gap reason",
	);
	assert.ok(
		vmDe.postalPanels?.breakReasons.some((b) => b.reason.startsWith("Gemeindewahl 2013:")),
		"DE postal breakReasons must keep leading gap reason",
	);
});
