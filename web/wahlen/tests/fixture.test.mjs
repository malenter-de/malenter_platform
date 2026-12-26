// Validates every frozen API fixture file in web/wahlen/tests/fixture/api
// against spec/api/wahlen.openapi.yaml using AJV (JSON Schema Draft 2020-12)
// and verifies the structural invariants required by the brief.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import YAML from "yaml";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api");
const specPath = path.resolve(pkgRoot, "../../spec/api/wahlen.openapi.yaml");
const OPENAPI_DOC_ID = "https://wahlen.example.org/spec/wahlen.openapi.json";

const ROUTE_SCHEMAS = [
	{ pattern: /^v1\/elections\.json$/, schema: "AreaList" },
	{ pattern: /^v1\/elections\/[0-9]{12}\.json$/, schema: "Catalogue" },
	{ pattern: /^v1\/elections\/[0-9]{12}\/elections\/[a-z0-9-]+?\.json$/, schema: "ElectionDetail" },
	{ pattern: /^v1\/elections\/[0-9]{12}\/coming\.json$/, schema: "ComingList" },
	{ pattern: /^v1\/elections\/[0-9]{12}\/council\.json$/, schema: "Council" },
];

async function collectJsonFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const fullPath = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectJsonFiles(fullPath, baseDir)));
		} else if (entry.isFile() && entry.name.endsWith(".json")) {
			files.push(path.relative(baseDir, fullPath).split(path.sep).join("/"));
		}
	}
	return files.sort();
}

async function buildValidator() {
	const spec = YAML.parse(await readFile(specPath, "utf8"));
	const ajv = new Ajv2020({ allErrors: true, strict: true });
	addFormats(ajv);
	ajv.addKeyword("components");
	ajv.addSchema({
		$id: OPENAPI_DOC_ID,
		components: { schemas: spec.components.schemas },
	});
	return (schemaName) => {
		const validate = ajv.getSchema(`${OPENAPI_DOC_ID}#/components/schemas/${schemaName}`);
		assert.ok(validate, `Expected OpenAPI schema "${schemaName}" to compile`);
		return validate;
	};
}

test("every frozen wahlen fixture file matches spec/api/wahlen.openapi.yaml (draft 2020-12)", async () => {
	const getValidator = await buildValidator();
	const files = await collectJsonFiles(fixtureRoot);
	assert.ok(files.length >= 6, `Expected at least 6 fixture files, got ${files.length}`);

	for (const relPath of files) {
		const match = ROUTE_SCHEMAS.find((route) => route.pattern.test(relPath));
		assert.ok(match, `Unexpected fixture file path without matching OpenAPI route: ${relPath}`);
		const payload = JSON.parse(await readFile(path.join(fixtureRoot, relPath), "utf8"));
		const validate = getValidator(match.schema);
		assert.equal(
			validate(payload),
			true,
			`Schema validation failed for ${relPath} (${match.schema}): ${JSON.stringify(validate.errors, null, 2)}`,
		);
	}

	// Confirm additionalProperties: false is enforced.
	const areaList = JSON.parse(await readFile(path.join(fixtureRoot, "v1/elections.json"), "utf8"));
	assert.equal(getValidator("AreaList")({ ...areaList, unexpected_extra_field: true }), false);
});

test("fixture covers all brief Req 11 scenarios and exact vote summation invariants", async () => {
	const areaList = JSON.parse(await readFile(path.join(fixtureRoot, "v1/elections.json"), "utf8"));
	assert.equal(areaList.areas.length, 1);
	const { ars, name } = areaList.areas[0];
	assert.ok(!ars.startsWith("01"), `Invented municipality must be in another state, not SH (got ${ars})`);
	assert.notEqual(name.toLowerCase(), "malente");

	const catalogue = JSON.parse(await readFile(path.join(fixtureRoot, `v1/elections/${ars}.json`), "utf8"));
	assert.equal(catalogue.parties.length, 12, "Fixture must hold twelve parties");
	assert.ok(catalogue.gaps.length >= 1, "Fixture must hold at least one gap");

	const federal = catalogue.elections.filter((e) => e.kind === "federal");
	assert.equal(federal.length, 2, "Fixture must hold two federal elections");

	let hasPlacesAndTwoPostal = false;
	let hasMunicipalWithSeats = false;
	let hasElectionWithoutPlaces = false;
	let hasUncomparableShare = false;

	for (const ref of catalogue.elections) {
		const detail = JSON.parse(
			await readFile(path.join(fixtureRoot, `v1/elections/${ars}/elections/${ref.slug}.json`), "utf8"),
		);

		const postalUnits = detail.units.filter((u) => u.basis === "postal");
		if (detail.places.length > 0 && postalUnits.length === 2) {
			hasPlacesAndTwoPostal = true;
			assert.ok(
				detail.ballot_box_result.length > 0,
				`${ref.slug}: pooled postal election must carry ballot_box_result`,
			);
		}
		if (ref.kind === "municipal_council" && detail.seats !== null) {
			hasMunicipalWithSeats = true;
			const seatSum = detail.seats.groups.reduce((acc, g) => acc + g.seats, 0);
			assert.equal(seatSum, detail.seats.total, `${ref.slug}: group seats must sum to seats.total`);
		}
		if (detail.places.length === 0) {
			hasElectionWithoutPlaces = true;
		}

		// Verify vote sums in every contest of result, ballot_box_result, places, and units.
		const allContests = [
			...detail.result,
			...detail.ballot_box_result,
			...detail.places.flatMap((p) => p.contests),
			...detail.units.flatMap((u) => u.contests),
		];
		for (const contest of allContests) {
			const optionSum = contest.options.reduce((acc, o) => acc + (o.votes ?? 0), 0);
			assert.equal(optionSum, contest.turnout.valid, `${ref.slug} (${contest.kind}): option votes must sum to valid`);
			if (contest.votes_per_voter === 1 && contest.turnout.invalid !== null) {
				assert.equal(
					contest.turnout.valid + contest.turnout.invalid,
					contest.turnout.voters,
					`${ref.slug} (${contest.kind}): valid + invalid must equal voters`,
				);
			}
			for (const opt of contest.options) {
				if (opt.comparison.reason !== null) {
					hasUncomparableShare = true;
				}
			}
		}
	}

	assert.equal(hasPlacesAndTwoPostal, true, "Missing election with places and pooled postal votes in two districts");
	assert.equal(hasMunicipalWithSeats, true, "Missing municipal election with seats");
	assert.equal(hasElectionWithoutPlaces, true, "Missing election without places");
	assert.equal(hasUncomparableShare, true, "Missing share with comparison.reason (must not be compared)");
});
