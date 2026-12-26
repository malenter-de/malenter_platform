// Requirement 19: `termine-preview <folder>` in local.just builds and serves on 127.0.0.1 only.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { buildPreviewSite, startPreviewServer } from "../scripts/preview.mjs";
import { pkgRoot, repoRoot } from "./helpers/build.mjs";
import { generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

test("Requirement 19: local.just exposes termine-preview and preview.mjs builds & serves on 127.0.0.1 only", async () => {
	const localJust = await readFile(path.join(repoRoot, "local.just"), "utf8");
	assert.match(localJust, /^termine-preview\s+folder:/m);

	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-preview-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	let srv = null;
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const liveFixture = generateFixture(new Date().toISOString());
		writeFixtureBundle(apiDir, liveFixture);

		buildPreviewSite(apiDir, outDir);
		srv = await startPreviewServer(outDir, apiDir, 0);
		assert.equal(srv.host, "127.0.0.1");

		const homeRes = await fetch(`${srv.url}`);
		assert.equal(homeRes.status, 200);
		const homeHtml = await homeRes.text();
		assert.match(homeHtml, /Was ist los in Seedorf\?/);
		assert.match(homeHtml, /Hauptausschuss Gemeinde Seedorf/);

		const apiRes = await fetch(`${srv.url}api/v1/dates.json`);
		assert.equal(apiRes.status, 200);
		const apiJson = await apiRes.json();
		assert.ok(Array.isArray(apiJson.dates) && apiJson.dates.length >= 40);
	} finally {
		if (srv) await srv.close();
		await rm(tmp, { recursive: true, force: true });
	}
});
