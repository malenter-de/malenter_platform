// Unit tests for release-file discovery, OpenAPI server binding, shared data-guide
// and llms.txt generation, reader-facing election notes, and method view models.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseYaml } from "yaml";
import { dataDe } from "../src/copy/data-de.ts";
import { dataEn } from "../src/copy/data-en.ts";
import { buildDataGuideModel, renderLlmsTxt } from "../src/lib/data-models.ts";
import { extractElectionNotes, hasSummedValidVotes } from "../src/lib/election-notes.ts";
import { formatBytes } from "../src/lib/format.ts";
import { buildTurnoutViewModel } from "../src/lib/history-view-models.ts";
import { buildMethodViewModel } from "../src/lib/method-models.ts";
import {
	bindWahlenOpenApiServer,
	listReleaseDataFiles,
	PRIMARY_RELEASE_FILES,
	readWahlenOpenApiSpec,
} from "../src/lib/release-files.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiDir = path.join(pkgRoot, "tests/fixture/api");
const fixturePortal = {
	projectName: "erlenhagen.example",
	siteUrl: "https://wahlen.erlenhagen.example",
	siteHost: "wahlen.erlenhagen.example",
	projectHome: "https://erlenhagen.example",
	sourceCode: "https://github.com/example/erlenhagen",
	imprint: { de: "https://erlenhagen.example/impressum/", en: "https://erlenhagen.example/en/legal/" },
	privacy: { de: "https://erlenhagen.example/datenschutz/", en: "https://erlenhagen.example/en/privacy/" },
};

async function loadFixtureData() {
	const catalogue = JSON.parse(await readFile(path.join(fixtureApiDir, "v1/elections/039990001001.json"), "utf8"));
	const detailsBySlug = new Map();
	for (const ref of catalogue.elections) {
		detailsBySlug.set(
			ref.slug,
			JSON.parse(
				await readFile(path.join(fixtureApiDir, `v1/elections/039990001001/elections/${ref.slug}.json`), "utf8"),
			),
		);
	}
	const placeList = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/places.json"), "utf8"),
	);
	const placesBySlug = new Map();
	for (const p of placeList.places) {
		placesBySlug.set(
			p.slug,
			JSON.parse(await readFile(path.join(fixtureApiDir, `v1/elections/039990001001/places/${p.slug}.json`), "utf8")),
		);
	}
	const council = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/council.json"), "utf8"),
	);
	const coming = JSON.parse(await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/coming.json"), "utf8"));
	const directVotes = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/direct-votes.json"), "utf8"),
	);
	const turnoutHistory = JSON.parse(
		await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/turnout.json"), "utf8"),
	);
	return { catalogue, detailsBySlug, placeList, placesBySlug, council, coming, directVotes, turnoutHistory };
}

async function readBackendValidDerivedNote() {
	const preparePy = await readFile(path.resolve(pkgRoot, "../../packages/wahlen/src/wahlen/prepare.py"), "utf8");
	const block = preparePy.match(/READER_NOTE_VALID_DERIVED_FROM_OPTIONS\s*=\s*ElectionNote\(([\s\S]*?)\)/)?.[1] ?? "";
	const kind = block.match(/kind="([^"]+)"/)?.[1] ?? "";
	const de = block.match(/de="([^"]+)"/)?.[1] ?? "";
	const en = block.match(/en="([^"]+)"/)?.[1] ?? "";
	assert.ok(
		de.length > 0 && en.length > 0 && kind === "valid_votes_summed",
		"Could not extract READER_NOTE_VALID_DERIVED_FROM_OPTIONS from prepare.py",
	);
	return { kind, de, en };
}

test("formatBytes formats byte sizes in German and English without arithmetic", () => {
	assert.equal(formatBytes(null, "de"), "–");
	assert.equal(formatBytes(0, "de"), "0\u00A0B");
	assert.equal(formatBytes(512, "en"), "512\u00A0B");
	assert.equal(formatBytes(1024, "de"), "1,0\u00A0kB");
	assert.equal(formatBytes(1500, "en"), "1.5\u00A0kB");
	assert.equal(formatBytes(2_500_000, "de"), "2,5\u00A0MB");
	assert.equal(formatBytes(2_500_000, "en"), "2.5\u00A0MB");
});

test("listReleaseDataFiles returns [] without manifest and orders primary files first for both archive layouts", async () => {
	assert.deepEqual(await listReleaseDataFiles(fixtureApiDir), []);

	for (const layout of ["daten-subdir", "flat-parent"]) {
		const root = await mkdtemp(path.join(tmpdir(), `wa-files-${layout}-`));
		try {
			const apiDir = path.join(root, "api");
			const dataDir = layout === "daten-subdir" ? path.join(root, "daten") : root;
			await mkdir(apiDir, { recursive: true });
			await mkdir(dataDir, { recursive: true });
			const manifest = {
				files: [
					{ path: "sources.csv", bytes: 420, sha256: "a".repeat(64) },
					{ path: "elections.csv", bytes: 1200, sha256: "b".repeat(64) },
					{ path: "../escape.csv", bytes: 10, sha256: "c".repeat(64) },
					{ path: "votes.csv", bytes: 45_000, sha256: "d".repeat(64) },
					{ path: "turnout.csv", bytes: 12_300, sha256: "e".repeat(64) },
					{ path: "LICENSE.txt", bytes: 380, sha256: "f".repeat(64) },
				],
			};
			await writeFile(path.join(dataDir, "manifest.json"), JSON.stringify(manifest), "utf8");

			const files = await listReleaseDataFiles(apiDir);
			assert.deepEqual(
				files.filter((f) => f.primary).map((f) => f.path),
				[...PRIMARY_RELEASE_FILES],
				`${layout}: top 3 primary files must be votes.csv, turnout.csv, elections.csv`,
			);
			assert.equal(
				files.some((f) => f.path.includes("..")),
				false,
				`${layout}: unsafe manifest paths must be ignored`,
			);
			assert.equal(
				files.some((f) => f.path === "manifest.json"),
				true,
				`${layout}: manifest.json itself must be listed`,
			);
		} finally {
			await rm(root, { recursive: true, force: true });
		}
	}
});

test("bindWahlenOpenApiServer binds static servers, drops non-frozen /results, and yields valid OpenAPI YAML", async () => {
	const raw = await readWahlenOpenApiSpec();
	const bound = bindWahlenOpenApiServer(
		raw,
		"https://wahlen.erlenhagen.example/daten/wahlen/2026-03-01.1/api/",
		"2026-03-01.1",
		"https://wahlen.erlenhagen.example/daten/wahlen/aktuell/api/",
	);
	const doc = parseYaml(bound);
	assert.equal(doc.openapi, "3.1.0");
	assert.equal(doc.servers.length, 2);
	assert.equal(doc.servers[0].url, "https://wahlen.erlenhagen.example/daten/wahlen/2026-03-01.1/api");
	assert.equal(doc.servers[1].url, "https://wahlen.erlenhagen.example/daten/wahlen/aktuell/api");
	assert.ok(doc.paths["/v1/elections"], "Frozen OpenAPI paths must stay intact");
	assert.equal("/v1/elections/{ars}/results" in doc.paths, false, "Running-API-only /results must be omitted");
	assert.throws(() => bindWahlenOpenApiServer("openapi: 3.1.0\npaths: {}\n", "https://a.example", "1"), /servers:/);
});

test("buildDataGuideModel and renderLlmsTxt stay consistent for empty and populated release archives", async () => {
	const fix = await loadFixtureData();
	const site = new URL(fixturePortal.siteUrl);

	for (const locale of ["de", "en"]) {
		const emptyModel = buildDataGuideModel({
			locale,
			site,
			portal: fixturePortal,
			catalogue: fix.catalogue,
			placeList: fix.placeList,
			council: fix.council,
			coming: fix.coming,
			directVotes: fix.directVotes,
			releaseFiles: [],
		});
		assert.equal(emptyModel.primaryFiles.length, 0);
		assert.equal(emptyModel.allFiles.length, 0);
		assert.equal(
			emptyModel.githubReleaseUrl,
			"https://github.com/example/erlenhagen/releases/tag/wahlen-data-2026-03-01.1",
		);
		assert.equal(emptyModel.apiPrefixUrl, "https://wahlen.erlenhagen.example/daten/wahlen/2026-03-01.1/api");
		assert.ok(emptyModel.workedElectionUrl?.endsWith(".json"));

		const llmsEmpty = renderLlmsTxt(emptyModel, locale, site);
		assert.ok(llmsEmpty.startsWith("# "));
		assert.ok(llmsEmpty.includes(emptyModel.releaseLabel));
		assert.ok(llmsEmpty.includes(emptyModel.openApiUrl));
		assert.ok(llmsEmpty.includes(emptyModel.workedCatalogueUrl));
		assert.ok(llmsEmpty.includes(emptyModel.githubReleaseUrl));
		assert.ok(llmsEmpty.includes(emptyModel.citationText));

		const populatedFiles = [
			{ path: "votes.csv", bytes: 45_000, sha256: null, formatKey: "csv", mediaType: "text/csv", primary: true },
			{ path: "turnout.csv", bytes: 12_300, sha256: null, formatKey: "csv", mediaType: "text/csv", primary: true },
			{ path: "elections.csv", bytes: 1200, sha256: null, formatKey: "csv", mediaType: "text/csv", primary: true },
			{
				path: "votes.parquet",
				bytes: 19_000,
				sha256: null,
				formatKey: "parquet",
				mediaType: "application/vnd.apache.parquet",
				primary: false,
			},
			{ path: "LICENSE.txt", bytes: 380, sha256: null, formatKey: "txt", mediaType: "text/plain", primary: false },
		];
		const fullModel = buildDataGuideModel({
			locale,
			site,
			portal: fixturePortal,
			catalogue: fix.catalogue,
			placeList: fix.placeList,
			council: fix.council,
			coming: fix.coming,
			directVotes: fix.directVotes,
			releaseFiles: populatedFiles,
		});
		assert.equal(fullModel.primaryFiles.length, 3);
		assert.equal(fullModel.moreFiles.length, 2);
		assert.equal(fullModel.hasLicenceFile, true);
		const llmsFull = renderLlmsTxt(fullModel, locale, site);
		for (const f of fullModel.allFiles) {
			assert.ok(llmsFull.includes(f.fullUrl), `${locale}: llms.txt missing ${f.fullUrl}`);
		}
	}
});

test("extractElectionNotes and hasSummedValidVotes match prepare.py READER_NOTE_VALID_DERIVED_FROM_OPTIONS (L4)", async () => {
	const realValidDerivedNote = await readBackendValidDerivedNote();
	const detailWithNotes = {
		notes: [
			realValidDerivedNote,
			{
				kind: "reading",
				de: "Die Sitze gelten für den gesamten Kreistag, nicht nur für diese Gemeinde.",
				en: "Seats are for the whole county council, not just this municipality.",
			},
		],
	};
	assert.equal(hasSummedValidVotes(detailWithNotes), true);
	const deNotes = extractElectionNotes(detailWithNotes, "de");
	assert.equal(deNotes.length, 2);
	assert.equal(deNotes[0].isValidSummed, true);
	assert.equal(deNotes[1].isValidSummed, false);

	const enNotes = extractElectionNotes(detailWithNotes, "en");
	assert.equal(enNotes.length, 2);
	assert.equal(enNotes[0].isValidSummed, true);
	assert.equal(enNotes[1].isValidSummed, false);

	assert.equal(hasSummedValidVotes({ notes: [detailWithNotes.notes[1]] }), false);
	assert.equal(hasSummedValidVotes({}), false);
	assert.deepEqual(extractElectionNotes({}, "de"), []);
});

test("M1: buildTurnoutViewModel marks summed valid votes on the row and in its CSV", async () => {
	const fix = await loadFixtureData();
	const realValidDerivedNote = await readBackendValidDerivedNote();
	const details = new Map(fix.detailsBySlug);
	const gem = structuredClone(details.get("gemeindewahl-2023"));
	gem.notes = [realValidDerivedNote];
	details.set("gemeindewahl-2023", gem);

	for (const [locale, expectedMark] of [
		["de", "aus den Wahlvorschlägen aufsummiert"],
		["en", "summed from reported options"],
	]) {
		const vm = buildTurnoutViewModel(fix.turnoutHistory, fix.catalogue, locale, details);
		const gemRow = vm.rows.find((r) => r.slug === "gemeindewahl-2023");
		const btwRow = vm.rows.find((r) => r.slug === "bundestagswahl-2025");
		assert.equal(gemRow?.validDerived, true, `${locale}: gemeindewahl-2023 turnout row must flag validDerived`);
		assert.equal(btwRow?.validDerived, false, `${locale}: bundestagswahl-2025 must not flag validDerived`);
		const csvText = decodeURIComponent(vm.csvHref.slice("data:text/csv;charset=utf-8,".length));
		assert.ok(csvText.includes(expectedMark), `${locale}: turnout CSV must mark summed valid votes`);
	}
});

test("buildMethodViewModel emits all 8 sections with live portal links and release publishers", async () => {
	const fix = await loadFixtureData();
	for (const locale of ["de", "en"]) {
		const vm = buildMethodViewModel({
			locale,
			catalogue: fix.catalogue,
			detailsBySlug: fix.detailsBySlug,
			placeList: fix.placeList,
			placesBySlug: fix.placesBySlug,
			directVotes: fix.directVotes,
		});
		assert.equal(vm.sections.length, 8, `${locale}: expected 8 method sections`);
		assert.ok(vm.publishers.length > 0, `${locale}: expected discovered publishers`);
		for (const sec of vm.sections) {
			assert.ok(sec.heading.length > 0);
			assert.ok(sec.paragraphs.length > 0);
			assert.ok(sec.links.length > 0, `${locale}:${sec.id}: every method rule must link to a portal page`);
			for (const link of sec.links) {
				assert.ok(link.href.startsWith("/"), `${locale}:${sec.id}: link must be internal: ${link.href}`);
			}
		}
	}
});

test("H1: method checks section counts checks from detail.checks, omits 0-count checks, and links only matching elections", async () => {
	const fix = await loadFixtureData();
	const details = new Map();
	for (const [slug, orig] of fix.detailsBySlug.entries()) {
		const clone = structuredClone(orig);
		// Keep units_equal_total ONLY on gemeindewahl-2023; remove second_source from all elections.
		clone.checks = (clone.checks ?? []).filter(
			(c) => c.name !== "second_source" && (c.name !== "units_equal_total" || slug === "gemeindewahl-2023"),
		);
		clone.sources = (clone.sources ?? []).map((s) => ({ ...s, role: "primary" }));
		details.set(slug, clone);
	}

	for (const [locale, expectedUnitsCount, forbiddenHeading, forbiddenAll] of [
		["de", "bei 1 von 5 Wahlen", /jede Zahl/i, /alle Summen/i],
		["en", "in 1 of 5 elections", /every figure/i, /every sum/i],
	]) {
		const vm = buildMethodViewModel({
			locale,
			catalogue: fix.catalogue,
			detailsBySlug: details,
			placeList: fix.placeList,
			placesBySlug: fix.placesBySlug,
			directVotes: fix.directVotes,
		});
		const checksSec = vm.sections.find((s) => s.id === "pruefungen" || s.id === "checks");
		assert.ok(checksSec, `${locale}: missing checks section`);
		assert.doesNotMatch(checksSec.heading, forbiddenHeading, `${locale}: heading must not claim every figure`);
		const joinedProse = checksSec.paragraphs.join(" ");
		assert.doesNotMatch(
			joinedProse,
			forbiddenAll,
			`${locale}: prose must not claim all sums checked on every election`,
		);
		assert.ok(Array.isArray(checksSec.checkItems) && checksSec.checkItems.length > 0, `${locale}: missing checkItems`);

		const itemsJoined = checksSec.checkItems.join("\n");
		assert.ok(
			itemsJoined.includes(expectedUnitsCount),
			`${locale}: expected "${expectedUnitsCount}" in:\n${itemsJoined}`,
		);
		// Zero-count checks (second_source, voters_within_entitled) must not be claimed or linked.
		assert.doesNotMatch(itemsJoined, /Zweitquelle|second/i, `${locale}: 0-count second_source must not appear`);
		assert.equal(
			checksSec.links.some((l) => /Zweitquelle|second/i.test(l.label)),
			false,
			`${locale}: must not emit a second-source link when 0 elections have second_source`,
		);
		// The units_equal_total link (or sum-check link) must point to an election that actually holds that check.
		for (const link of checksSec.links) {
			const slug = link.href.match(/\/(?:wahl|election)\/([^/#]+)\//)?.[1];
			assert.ok(slug, `${locale}: unexpected checks link ${link.href}`);
			const target = details.get(slug);
			assert.ok(target && target.checks.length > 0, `${locale}: link ${link.href} must target an election with checks`);
		}
	}
});

test("M2/L1/L3: method page avoids narrow rounding bounds, unbuilt election-night links, and hardcoded postal/street claims", async () => {
	const fix = await loadFixtureData();

	// Build a variant with no pooled postal districts (all places basis="all", no ballot_box_result, no postal units)
	// and a contest whose share_percent values sum to 100.4% (outside 99.9..100.1).
	const noPostalDetails = new Map();
	for (const [slug, orig] of fix.detailsBySlug.entries()) {
		const clone = structuredClone(orig);
		clone.ballot_box_result = [];
		clone.places = (clone.places ?? []).map((p) => ({ ...p, basis: "all" }));
		clone.units = (clone.units ?? []).filter((u) => u.basis !== "postal").map((u) => ({ ...u, basis: "all" }));
		for (const contest of clone.result ?? []) {
			contest.turnout.basis = "all";
			if (slug === "bundestagswahl-2025" && contest.options.length > 0) {
				contest.options[0].share_percent = Number((contest.options[0].share_percent + 0.4).toFixed(1));
			}
		}
		noPostalDetails.set(slug, clone);
	}

	for (const locale of ["de", "en"]) {
		const vmDefault = buildMethodViewModel({
			locale,
			catalogue: fix.catalogue,
			detailsBySlug: fix.detailsBySlug,
			placeList: fix.placeList,
			placesBySlug: fix.placesBySlug,
			directVotes: fix.directVotes,
		});
		const allDefaultText = vmDefault.sections.flatMap((s) => s.paragraphs).join(" ");

		// M2: no narrow 99.9 / 100.1 rounding bounds that real releases can exceed.
		assert.doesNotMatch(
			allDefaultText,
			/99[,.]9|100[,.]1/,
			`${locale}: rounding must not state narrow 99.9/100.1 bounds`,
		);
		// L1: no unbuilt election-night live-link claim.
		assert.doesNotMatch(
			allDefaultText,
			/Wahlabend|election night/i,
			`${locale}: must not claim unbuilt election-night links`,
		);
		// L3: no municipality-specific generalizations hardcoded in package copy.
		assert.doesNotMatch(
			allDefaultText,
			/Bundestags- und Europawahlen|federal and European elections|stark gestiegen|grown sharply|archivierter amtlicher Straßenverzeichnisse|archived official street lists/i,
			`${locale}: must not hardcode municipality-specific postal or street-list facts`,
		);

		// L3: when a release has no pooled postal districts, the pooled-postal explanation is absent.
		const vmNoPostal = buildMethodViewModel({
			locale,
			catalogue: fix.catalogue,
			detailsBySlug: noPostalDetails,
			placeList: fix.placeList,
			placesBySlug: fix.placesBySlug,
			directVotes: fix.directVotes,
		});
		const postalSec = vmNoPostal.sections.find((s) => s.id === "briefwahl" || s.id === "postal-votes");
		assert.ok(postalSec, `${locale}: missing postal section`);
		const postalText = postalSec.paragraphs.join(" ");
		assert.doesNotMatch(
			postalText,
			/Briefwahlbezirk|postal district|Urnenanteil|ballot-box share|Vergleichswert|yardstick/i,
			`${locale}: pooled-postal sentences must be absent when no election pools postal votes`,
		);
	}
});

test("every released CSV file has a plain-language DE and EN description and datapackage omits a stale table count", async () => {
	const specFiles = [
		path.resolve(pkgRoot, "../../packages/wahlen/src/wahlen/_release_spec.py"),
		path.resolve(pkgRoot, "../../packages/wahlen/src/wahlen/_release_extra_spec.py"),
	];
	const csvFiles = new Set();
	for (const specPath of specFiles) {
		const src = await readFile(specPath, "utf8");
		for (const match of src.matchAll(/file="([a-z0-9_]+\.csv)"/g)) {
			csvFiles.add(match[1]);
		}
	}
	assert.ok(csvFiles.size >= 23, `Expected at least 23 release CSVs, found ${csvFiles.size}`);
	for (const [locale, copyObj] of [
		["de", dataDe],
		["en", dataEn],
	]) {
		for (const csvName of csvFiles) {
			const desc = copyObj.fileDescriptions[csvName];
			assert.ok(
				typeof desc === "string" && desc.trim().length > 0,
				`${locale}: missing fileDescriptions entry for ${csvName}`,
			);
		}
		const dpDesc = copyObj.fileDescriptions["datapackage.json"] ?? "";
		assert.doesNotMatch(
			dpDesc,
			/\b(vierzehn|fourteen)\b/i,
			`${locale}: datapackage.json description must not hardcode a stale CSV count`,
		);
	}
});
