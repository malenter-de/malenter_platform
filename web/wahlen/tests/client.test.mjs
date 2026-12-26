// Verifies the frozen API client (src/lib/api/client.ts):
// reads from WAHLEN_API_DIR, validates against spec/api/wahlen.openapi.yaml,
// and fails naming the exact file path on missing, corrupt or schema-invalid answers.

import assert from "node:assert/strict";
import { cp, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	getElection,
	getElections,
	getHistory,
	getPlace,
	getTurnoutHistory,
	listElectionAreas,
	listPlaces,
	resolveMunicipality,
} from "../src/lib/api/client.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApi = path.join(pkgRoot, "tests/fixture/api");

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

test("client reads valid fixture answers cleanly from WAHLEN_API_DIR", async () => {
	await withEnv({ WAHLEN_API_DIR: fixtureApi, WAHLEN_ARS: undefined }, async () => {
		const areas = await listElectionAreas();
		assert.equal(areas.areas.length, 1);
		const selected = await resolveMunicipality();
		assert.equal(selected.area.ars, "039990001001");
		const catalogue = await getElections(selected.area.ars);
		assert.equal(catalogue.elections.length, 5);
		const detail = await getElection(selected.area.ars, "bundestagswahl-2025");
		assert.equal(detail.result.length, 2);
		const places = await listPlaces(selected.area.ars, catalogue.release.label);
		assert.equal(places.places.length, 3);
		const place = await getPlace(selected.area.ars, "oberdorf", catalogue.release.label);
		assert.equal(place.slug, "oberdorf");
		const history = await getHistory(selected.area.ars, "federal", catalogue.release.label);
		assert.equal(history.kind, "federal");
		const turnout = await getTurnoutHistory(selected.area.ars, catalogue.release.label);
		assert.equal(turnout.series.length, 3);
	});
});

test("client fails with file name on missing, invalid JSON, or contract-invalid answers", async () => {
	const tmpDir = await mkdtemp(path.join(os.tmpdir(), "wahlen-client-test-"));
	try {
		await cp(fixtureApi, tmpDir, { recursive: true });

		// 1. Missing election file names the missing path.
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getElection("039990001001", "does-not-exist"),
				(err) => err instanceof Error && err.message.includes("does-not-exist.json"),
			);
		});

		// 2. Corrupt JSON fails naming the file.
		const corruptPath = path.join(tmpDir, "v1/elections/039990001001/elections/europawahl-2024.json");
		await writeFile(corruptPath, "{ not valid json", "utf8");
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => getElection("039990001001", "europawahl-2024"),
				(err) => err instanceof Error && err.message.includes("europawahl-2024.json"),
			);
		});

		// 3. Schema-invalid JSON (unexpected extra property) fails naming the file.
		const invalidPath = path.join(tmpDir, "v1/elections.json");
		await writeFile(
			invalidPath,
			JSON.stringify({
				release: { label: "2026-03-01.1", released_at: "2026-03-01T10:00:00Z", licence: "CC-BY-4.0" },
				areas: [{ ars: "039990001001", name: "Erlenhagen" }],
				unexpected_field: true,
			}),
			"utf8",
		);
		await withEnv({ WAHLEN_API_DIR: tmpDir, WAHLEN_ARS: undefined }, async () => {
			await assert.rejects(
				() => listElectionAreas(),
				(err) => err instanceof Error && err.message.includes("v1/elections.json"),
			);
		});
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
