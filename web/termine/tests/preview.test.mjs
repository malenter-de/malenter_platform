// Requirement 19: `termine-preview <folder>` in local.just builds and serves on 127.0.0.1 only.

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import http from "node:http";
import path from "node:path";
import { test } from "node:test";
import { buildPreviewSite, DEFAULT_PREVIEW_PORT, startPreviewServer } from "../scripts/preview.mjs";
import { pkgRoot, repoRoot } from "./helpers/build.mjs";
import { generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

test("Requirement 19: local.just exposes termine-preview and preview.mjs builds & serves on 127.0.0.1 only", async () => {
	const localJust = await readFile(path.join(repoRoot, "local.just"), "utf8");
	assert.match(localJust, /^termine-preview\s+folder:/m);
	assert.notEqual(DEFAULT_PREVIEW_PORT, 4322, "calendar preview default port must differ from web/wahlen (4322)");

	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-preview-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	let srv = null;
	let blocker = null;
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const liveFixture = generateFixture(new Date().toISOString());
		writeFixtureBundle(apiDir, liveFixture);

		buildPreviewSite(apiDir, outDir);
		// Occupy a port on 127.0.0.1 and verify startPreviewServer falls back to a free port.
		blocker = http.createServer((_, res) => res.end("busy"));
		await new Promise((resolve) => blocker.listen(0, "127.0.0.1", resolve));
		const busyPort = blocker.address().port;

		srv = await startPreviewServer(outDir, apiDir, busyPort);
		assert.equal(srv.host, "127.0.0.1");
		assert.notEqual(srv.port, busyPort, "must pick a free port when requested port is busy");
		assert.equal(srv.url, `http://127.0.0.1:${srv.port}/`);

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
		if (blocker) await new Promise((resolve) => blocker.close(resolve));
		await rm(tmp, { recursive: true, force: true });
	}
});
