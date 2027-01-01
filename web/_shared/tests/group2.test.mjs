// Unit tests for shared Group 2 modules in web/_shared:
// frozen API helpers, instance portal-config parsing/resolution, and gen-api.mjs.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import {
	assertArs,
	formatAreaLabel,
	formatAvailableAreas,
	orderReleaseFileList,
	readFrozenJsonAt,
	readOptionalAreasFromJsonSync,
	readOptionalReleaseManifest,
	readOptionalSingleArsSync,
	resolveOptionalApiDir,
	resolveRequiredApiDir,
} from "../src/lib/frozen.ts";
import {
	localizedPortalUrl,
	parseInstanceAreaName,
	parseInstanceArs,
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

test("frozen helpers validate ARS, format labels, read JSON/manifests, and order release files", async () => {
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
		await writeFile(
			path.join(tmp, "manifest.json"),
			JSON.stringify({
				files: [
					{ path: "b.csv", bytes: 10 },
					{ path: "a.csv", bytes: 5 },
					{ path: "api/v1/items.json", bytes: 20 },
				],
			}),
			"utf8",
		);

		const data = await readFrozenJsonAt(apiDir, "/v1/items", { envVar: "TEST_API_DIR", label: "sample" });
		assert.equal(data.areas.length, 1);
		await assert.rejects(() => readFrozenJsonAt(apiDir, "/v1/missing", { envVar: "TEST_API_DIR" }), /TEST_API_DIR/);

		const areas = readOptionalAreasFromJsonSync(apiDir, "v1/items.json", (p) => p?.areas ?? null);
		assert.deepEqual(areas, [{ ars: "999990000001", name: "Testort" }]);
		assert.equal(
			readOptionalSingleArsSync(apiDir, "v1/items.json", (p) => p?.areas ?? null),
			"999990000001",
		);

		const manifest = await readOptionalReleaseManifest(apiDir);
		assert.ok(manifest);
		assert.deepEqual(orderReleaseFileList(manifest, ["a.csv"]), ["a.csv", "b.csv", "manifest.json"]);

		assert.equal(resolveOptionalApiDir("WEB_SHARED_UNSET_TEST_ENV"), null);
		assert.throws(() => resolveRequiredApiDir("WEB_SHARED_UNSET_TEST_ENV"), /WEB_SHARED_UNSET_TEST_ENV/);
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});

test("portal-config parses [area], [portal], [portals.<key>] and resolves instance.toml by precedence", async () => {
	assert.equal(parseInstanceArs(SAMPLE_INSTANCE_TOML), "999990000001");
	assert.equal(parseInstanceAreaName(SAMPLE_INSTANCE_TOML), "Testort");

	const portal = parsePortalConfig(SAMPLE_INSTANCE_TOML, "sample.toml");
	assert.equal(portal.site, "https://primary.example.invalid");
	assert.equal(portal.projectName, "Testprojekt");
	assert.equal(localizedPortalUrl(portal.site, "de"), "https://primary.example.invalid/");
	assert.equal(localizedPortalUrl(portal.site, "en"), "https://primary.example.invalid/en/");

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
