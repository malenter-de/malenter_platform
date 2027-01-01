// Unit tests for shared Group 2 modules in web/_shared:
// frozen API helpers and instance portal-config parsing/resolution.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import {
	assertArs,
	formatAreaLabel,
	formatAvailableAreas,
	readFrozenJsonAt,
	readOptionalSingleArsSync,
	resolveOptionalApiDir,
	resolveRequiredApiDir,
} from "../src/lib/frozen.ts";
import {
	parsePortalConfig,
	parsePortalSectionOverrides,
	resolveInstanceLocationSync,
} from "../src/lib/portal-config.ts";

const SAMPLE_INSTANCE_TOML = `
[area]
ars = "999990000001"
name = "Testort"

[portal]
site = "https://primary.example.invalid/"
project_name = "Testprojekt"
source_code = "https://code.example.invalid/repo"

[portal.project]
de = "https://example.invalid/"
en = "https://example.invalid/en/"

[portal.imprint]
de = "https://example.invalid/impressum/"
en = "https://example.invalid/en/legal/"

[portal.privacy]
de = "https://example.invalid/datenschutz/"
en = "https://example.invalid/en/privacy/"

[portal.accessibility]
de = "https://example.invalid/barrierefreiheit/"
en = "https://example.invalid/en/accessibility/"

[portal.feedback]
de = "https://example.invalid/kontakt/"
en = "https://example.invalid/en/contact/"

[portals.sub]
site = "https://sub.example.invalid/"

[portals.sub.feedback]
de = "https://sub.example.invalid/kontakt/"
en = "https://sub.example.invalid/en/contact/"
`;

test("frozen helpers validate ARS, format labels, read JSON, and detect sole ARS", async () => {
	assert.doesNotThrow(() => assertArs("010550028028"));
	assert.throws(() => assertArs("12345"), /12-digit/);
	assert.equal(formatAreaLabel("010550028028", "Testort"), "010550028028 (Testort)");
	assert.equal(formatAreaLabel("010550028028"), "010550028028");
	assert.equal(formatAvailableAreas([]), "(none)");
	assert.equal(formatAvailableAreas([{ ars: "999990000001", name: "A" }]), "999990000001 (A)");

	const tmp = await mkdtemp(path.join(os.tmpdir(), "web-shared-frozen-"));
	try {
		const apiDir = path.join(tmp, "api");
		await mkdir(path.join(apiDir, "v1"), { recursive: true });
		await writeFile(
			path.join(apiDir, "v1/items.json"),
			JSON.stringify({ areas: [{ ars: "999990000001", name: "Testort" }] }),
			"utf8",
		);

		const data = await readFrozenJsonAt(apiDir, "/v1/items", { envVar: "TEST_API_DIR", label: "sample" });
		assert.equal(data.areas.length, 1);
		await assert.rejects(() => readFrozenJsonAt(apiDir, "/v1/missing", { envVar: "TEST_API_DIR" }), /TEST_API_DIR/);

		assert.equal(
			readOptionalSingleArsSync(apiDir, "v1/items.json", (p) => p?.areas ?? null),
			"999990000001",
		);

		assert.equal(resolveOptionalApiDir("WEB_SHARED_UNSET_TEST_ENV"), null);
		assert.throws(() => resolveRequiredApiDir("WEB_SHARED_UNSET_TEST_ENV"), /WEB_SHARED_UNSET_TEST_ENV/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("portal-config parses [portal], [portals.<key>] and resolves instance.toml by precedence", async () => {
	const portal = parsePortalConfig(SAMPLE_INSTANCE_TOML, "sample.toml");
	assert.equal(portal.site, "https://primary.example.invalid");
	assert.equal(portal.projectName, "Testprojekt");

	const sub = parsePortalSectionOverrides(SAMPLE_INSTANCE_TOML, "sub", "sample.toml");
	assert.equal(sub.site, "https://sub.example.invalid");
	assert.equal(sub.feedback.en, "https://sub.example.invalid/en/contact/");
	assert.throws(
		() => parsePortalSectionOverrides(SAMPLE_INSTANCE_TOML, "missing", "sample.toml"),
		/\[portals\.missing\]/,
	);

	const tmp = await mkdtemp(path.join(os.tmpdir(), "web-shared-inst-"));
	try {
		const instFile = path.join(tmp, "instances/testort/instance.toml");
		await mkdir(path.dirname(instFile), { recursive: true });
		await writeFile(instFile, SAMPLE_INSTANCE_TOML, "utf8");

		const found = resolveInstanceLocationSync({
			envVar: "TEST_INSTANCE_FILE",
			ars: "999990000001",
			cwd: tmp,
			searchModuleDir: false,
		});
		assert.equal(found?.filePath, instFile);

		const unmatched = resolveInstanceLocationSync({
			envVar: "TEST_INSTANCE_FILE",
			ars: "999990000099",
			cwd: tmp,
			searchModuleDir: false,
		});
		assert.equal(unmatched, null);

		assert.throws(
			() =>
				resolveInstanceLocationSync({
					envVar: "TEST_INSTANCE_FILE",
					instanceFile: instFile,
					ars: "999990000099",
				}),
			/expected "999990000099"/,
		);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("resolveInstanceLocationSync refuses any unreadable or unparsable instance.toml and names the broken file", async () => {
	const tmp = await mkdtemp(path.join(os.tmpdir(), "web-shared-inst-broken-"));
	try {
		const validFile = path.join(tmp, "instances/alpha/instance.toml");
		const brokenFile = path.join(tmp, "instances/beta/instance.toml");
		await mkdir(path.dirname(validFile), { recursive: true });
		await mkdir(path.dirname(brokenFile), { recursive: true });
		await writeFile(validFile, SAMPLE_INSTANCE_TOML, "utf8");
		await writeFile(brokenFile, "[area\nnot valid toml = = =\n", "utf8");

		// One valid + one broken file: allowSoleWhenNoArs must throw and name the broken file (never pick alpha).
		assert.throws(
			() =>
				resolveInstanceLocationSync({
					envVar: "TEST_INSTANCE_FILE",
					cwd: tmp,
					searchModuleDir: false,
					allowSoleWhenNoArs: true,
				}),
			(err) => err instanceof Error && err.message.includes(brokenFile),
			"must throw naming the broken instance.toml when allowSoleWhenNoArs is true",
		);

		// Even when an ARS matches alpha, a broken neighbour in instances/ must still throw and name the broken file.
		assert.throws(
			() =>
				resolveInstanceLocationSync({
					envVar: "TEST_INSTANCE_FILE",
					ars: "999990000001",
					cwd: tmp,
					searchModuleDir: false,
				}),
			(err) => err instanceof Error && err.message.includes(brokenFile),
			"must throw naming the broken instance.toml even when another instance matches the ARS",
		);

		// Explicitly named valid instance reads only that file, so a broken neighbour does not matter.
		const explicit = resolveInstanceLocationSync({
			envVar: "TEST_INSTANCE_FILE",
			instanceFile: validFile,
			ars: "999990000001",
			cwd: tmp,
			searchModuleDir: false,
		});
		assert.equal(explicit?.filePath, validFile);

		// Explicitly named broken instance throws and names the broken file even when ars is omitted.
		assert.throws(
			() =>
				resolveInstanceLocationSync({
					envVar: "TEST_INSTANCE_FILE",
					instanceFile: brokenFile,
					cwd: tmp,
					searchModuleDir: false,
				}),
			(err) => err instanceof Error && err.message.includes(brokenFile),
			"explicitly named broken instance.toml must throw and name the file",
		);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
