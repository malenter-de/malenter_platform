// Requirement 13: machine-readable entry points generated from the frozen
// release answers — `/llms.txt`, `/openapi.yaml` (copied from
// `spec/api/haushalt.openapi.yaml`), `schema.org/Dataset` JSON-LD on the data
// page, and `<link rel="alternate" type="application/json">` on every plan page.

import assert from "node:assert/strict";
import { execFile } from "node:child_process";
import { access, cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { after, before, describe, it } from "node:test";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";
import YAML from "yaml";

import astroConfig from "../astro.config.mjs";

const execFileAsync = promisify(execFile);

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const repoRoot = path.resolve(pkgRoot, "..", "..");
const fixtureApiDir = path.join(here, "fixture", "api");
const repoOpenApiPath = path.join(repoRoot, "spec", "api", "haushalt.openapi.yaml");
const astroCache = path.join(pkgRoot, ".astro");

const siteOrigin = new URL(astroConfig.site).origin;

async function collectFiles(dir, prefix = "") {
	const entries = await readdir(dir, { withFileTypes: true });
	const files = [];
	for (const entry of entries) {
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			files.push(...(await collectFiles(full, rel)));
		} else {
			files.push(rel);
		}
	}
	return files.sort();
}

async function runBuild(outDir, apiDir, extraEnv = {}) {
	await execFileAsync("pnpm", ["exec", "astro", "build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: {
			...process.env,
			ASTRO_TELEMETRY_DISABLED: "1",
			HAUSHALT_API_DIR: apiDir,
			...extraEnv,
		},
	});
}

describe("Machine discovery endpoints (Requirement 13)", () => {
	let distDir;
	let fixtureBudgets;
	let selected;
	let releaseLabel;
	let allDistFiles;

	before(async () => {
		await mkdir(astroCache, { recursive: true });
		distDir = await mkdtemp(path.join(astroCache, "discovery-dist-"));
		await runBuild(distDir, fixtureApiDir);
		allDistFiles = await collectFiles(distDir);
		fixtureBudgets = JSON.parse(await readFile(path.join(fixtureApiDir, "v1", "budget.json"), "utf8"));
		selected = fixtureBudgets.budgets[0];
		releaseLabel = fixtureBudgets.release.label;
	});

	after(async () => {
		if (distDir) {
			await rm(distDir, { recursive: true, force: true });
		}
	});

	it("serves /openapi.yaml from spec/api/haushalt.openapi.yaml with servers bound to the frozen prefix", async () => {
		const [builtYaml, specYaml] = await Promise.all([
			readFile(path.join(distDir, "openapi.yaml"), "utf8"),
			readFile(repoOpenApiPath, "utf8"),
		]);
		const builtDoc = YAML.parse(builtYaml);
		const specDoc = YAML.parse(specYaml);
		assert.equal(
			builtDoc.servers?.[0]?.url,
			`${siteOrigin}/daten/${releaseLabel}/api`,
			"/openapi.yaml servers[0].url must name the active release's frozen API prefix",
		);
		const { servers: _bs, ...builtRest } = builtDoc;
		const { servers: _ss, ...specRest } = specDoc;
		assert.deepEqual(
			builtRest,
			specRest,
			"/openapi.yaml must match spec/api/haushalt.openapi.yaml in every section outside servers",
		);
	});

	it("generates /llms.txt from the frozen answers with resolvable addresses", async () => {
		const llmsTxt = await readFile(path.join(distDir, "llms.txt"), "utf8");

		assert.ok(llmsTxt.includes(selected.area.name), "llms.txt must name the municipality from the fixture");
		assert.ok(llmsTxt.includes(selected.area.ars), "llms.txt must include the municipality ARS key");
		assert.ok(llmsTxt.includes(releaseLabel), "llms.txt must include the release label");
		assert.ok(llmsTxt.includes(fixtureBudgets.release.licence), "llms.txt must include the licence");
		for (const planYear of selected.plan_years) {
			assert.ok(llmsTxt.includes(String(planYear)), `llms.txt must list plan year ${planYear}`);
		}
		assert.match(llmsTxt, /amounts\.csv/i, "llms.txt must describe amounts.csv");
		assert.match(
			llmsTxt,
			/SHA-256|checksum/i,
			"llms.txt must mention document checksum in amounts.csv row description",
		);
		assert.match(llmsTxt, /page/i, "llms.txt must mention PDF page in amounts.csv row description");
		assert.match(llmsTxt, /column/i, "llms.txt must mention column kind/role in amounts.csv row description");
		assert.match(llmsTxt, /no live query server|no query server/i, "llms.txt must state that no query server runs yet");

		// Extract every https:// URL and verify it resolves to a real target.
		const urls = [...new Set([...llmsTxt.matchAll(/https:\/\/[^\s)>\]`]+/g)].map((m) => m[0].replace(/[.,;:]+$/, "")))];
		assert.ok(
			urls.length >= 12,
			`llms.txt should list portal pages, machine catalogues, dataset files, all frozen API endpoints, and OpenAPI spec (found ${urls.length})`,
		);

		const apiPrefix = `/daten/${releaseLabel}/api/`;
		const filePrefix = `/daten/${releaseLabel}/`;
		let sawOpenApi = false;
		let sawApiEntry = false;
		const listedFiles = new Set();

		for (const rawUrl of urls) {
			const parsed = new URL(rawUrl);
			assert.equal(parsed.origin, siteOrigin, `llms.txt URL must use configured site origin: ${rawUrl}`);
			if (parsed.pathname === "/openapi.yaml") {
				sawOpenApi = true;
				await access(path.join(distDir, "openapi.yaml"));
			} else if (parsed.pathname.startsWith(apiPrefix)) {
				const relApi = parsed.pathname.slice(apiPrefix.length);
				if (relApi === "v1/budget.json") sawApiEntry = true;
				await access(path.join(fixtureApiDir, relApi));
			} else if (parsed.pathname.startsWith(filePrefix)) {
				listedFiles.add(parsed.pathname.slice(filePrefix.length));
			} else if (parsed.pathname.endsWith("/")) {
				const relHtml = path.join(distDir, parsed.pathname.slice(1), "index.html");
				await access(relHtml);
			} else {
				await access(path.join(distDir, parsed.pathname.slice(1)));
			}
		}

		assert.ok(sawOpenApi, "llms.txt must link /openapi.yaml");
		assert.ok(sawApiEntry, "llms.txt must link the frozen API entry point (/v1/budget.json)");
		for (const expected of ["amounts.csv", "units.csv", "documents.csv", "manifest.json", "LICENSE.txt"]) {
			assert.ok(listedFiles.has(expected), `llms.txt must link release file ${expected}`);
		}
		assert.ok(
			!listedFiles.has("amounts.parquet"),
			"llms.txt must not claim amounts.parquet without a manifest listing it",
		);
	});

	it("embeds valid schema.org/Dataset JSON-LD on /daten/ and /en/data/", async () => {
		for (const relPath of ["daten/index.html", "en/data/index.html"]) {
			const html = await readFile(path.join(distDir, relPath), "utf8");
			const matches = [...html.matchAll(/<script\b[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/gi)];
			assert.equal(matches.length, 1, `${relPath}: expected exactly one JSON-LD script`);
			const data = JSON.parse(matches[0][1]);
			assert.equal(data["@context"], "https://schema.org", `${relPath}: schema.org context`);
			assert.equal(data["@type"], "Dataset", `${relPath}: @type Dataset`);
			assert.ok(typeof data.name === "string" && data.name.includes(selected.area.name), `${relPath}: Dataset name`);
			assert.ok(
				typeof data.description === "string" && data.description.length > 10,
				`${relPath}: Dataset description`,
			);
			assert.equal(data.version, releaseLabel, `${relPath}: version must equal release label`);
			assert.equal(data.license, fixtureBudgets.release.licence, `${relPath}: license must equal release licence`);
			assert.equal(data.datePublished, fixtureBudgets.release.released_at, `${relPath}: datePublished`);
			assert.equal(data.spatialCoverage?.identifier, selected.area.ars, `${relPath}: spatialCoverage identifier`);
			assert.ok(Array.isArray(data.distribution) && data.distribution.length >= 5, `${relPath}: distribution entries`);

			const byName = new Map(data.distribution.map((d) => [d.name, d]));
			assert.equal(byName.get("amounts.csv")?.encodingFormat, "text/csv");
			assert.equal(byName.get("manifest.json")?.encodingFormat, "application/json");
			assert.equal(byName.get("LICENSE.txt")?.encodingFormat, "text/plain");
			for (const entry of data.distribution) {
				assert.equal(entry["@type"], "DataDownload", `${relPath}: distribution item @type`);
				const url = new URL(entry.contentUrl);
				assert.equal(url.origin, siteOrigin, `${relPath}: distribution contentUrl origin`);
				assert.equal(url.pathname, `/daten/${releaseLabel}/${entry.name}`, `${relPath}: distribution contentUrl path`);
			}
		}
	});

	it("emits <link rel='alternate' type='application/json'> on every plan page pointing to an existing frozen JSON", async () => {
		const htmlFiles = allDistFiles.filter((f) => f.endsWith(".html"));
		const apiPrefix = `/daten/${releaseLabel}/api/`;
		let planPageCount = 0;

		for (const relPath of htmlFiles) {
			const html = await readFile(path.join(distDir, relPath), "utf8");
			if (/<meta\b[^>]*http-equiv="refresh"/i.test(html)) continue;
			const isPlanPage = /^(?:en\/)?\d{4}\//.test(relPath);
			const altJsonLinks = [
				...html.matchAll(/<link\b[^>]*rel="alternate"[^>]*type="application\/json"[^>]*href="([^"]+)"[^>]*>/gi),
			].map((m) => m[1]);

			if (isPlanPage) {
				planPageCount += 1;
				assert.equal(altJsonLinks.length, 1, `${relPath}: plan page must carry one alternate application/json link`);
				const parsed = new URL(altJsonLinks[0]);
				assert.equal(parsed.origin, siteOrigin, `${relPath}: alternate JSON origin`);
				assert.ok(parsed.pathname.startsWith(apiPrefix), `${relPath}: alternate JSON path under ${apiPrefix}`);
				const relApi = parsed.pathname.slice(apiPrefix.length);
				assert.ok(relApi.endsWith(".json"), `${relPath}: alternate JSON must end with .json`);
				await access(path.join(fixtureApiDir, relApi));
			} else {
				assert.equal(altJsonLinks.length, 0, `${relPath}: non-plan page should not emit a plan alternate JSON link`);
			}
		}

		assert.ok(planPageCount > 0, "expected at least one built plan page");
	});

	it("reflects release manifest files in both /llms.txt and Dataset JSON-LD when a release folder has manifest.json", async () => {
		const workRoot = await mkdtemp(path.join(astroCache, "discovery-manifest-"));
		try {
			const releaseDir = path.join(workRoot, "release");
			const synApiDir = path.join(releaseDir, "api");
			const synDistDir = path.join(workRoot, "dist");
			await cp(fixtureApiDir, synApiDir, { recursive: true });
			const manifestFiles = ["amounts.csv", "amounts.parquet", "units.csv", "documents.csv", "LICENSE.txt"];
			for (const name of manifestFiles) {
				await writeFile(path.join(releaseDir, name), `stub ${name}\n`, "utf8");
			}
			await writeFile(
				path.join(releaseDir, "manifest.json"),
				JSON.stringify(
					{
						release: releaseLabel,
						files: manifestFiles.map((filePath) => ({ path: filePath, sha256: "0".repeat(64), bytes: 12 })),
					},
					null,
					2,
				),
				"utf8",
			);

			await runBuild(synDistDir, synApiDir);

			const llmsTxt = await readFile(path.join(synDistDir, "llms.txt"), "utf8");
			const dataHtml = await readFile(path.join(synDistDir, "daten", "index.html"), "utf8");
			const jsonLdMatch = dataHtml.match(/<script\b[^>]*type="application\/ld\+json"[^>]*>([\s\S]*?)<\/script>/i);
			assert.ok(jsonLdMatch, "synthetic build: missing JSON-LD on /daten/");
			const dataset = JSON.parse(jsonLdMatch[1]);

			const filePrefix = `/daten/${releaseLabel}/`;
			const apiPrefix = `/daten/${releaseLabel}/api/`;
			for (const entry of dataset.distribution) {
				const parsed = new URL(entry.contentUrl);
				const relFile = parsed.pathname.slice(filePrefix.length);
				await access(path.join(releaseDir, relFile));
			}
			const parquetEntry = dataset.distribution.find((d) => d.name === "amounts.parquet");
			assert.ok(parquetEntry, "synthetic build: JSON-LD must include amounts.parquet listed in manifest.json");
			assert.equal(parquetEntry.encodingFormat, "application/vnd.apache.parquet");
			assert.ok(
				llmsTxt.includes(`${siteOrigin}${filePrefix}amounts.parquet`),
				"synthetic build: llms.txt must link amounts.parquet listed in manifest.json",
			);

			// Review 2 L3: resolve every URL printed in /llms.txt to an actual file on disk.
			const llmsUrls = [
				...new Set([...llmsTxt.matchAll(/https:\/\/[^\s)>\]`]+/g)].map((m) => m[0].replace(/[.,;:]+$/, ""))),
			];
			assert.ok(
				llmsUrls.length >= 15,
				`synthetic build: expected portal pages + release files + API + openapi URLs in llms.txt (got ${llmsUrls.length})`,
			);
			let resolvedReleaseFiles = 0;
			for (const rawUrl of llmsUrls) {
				const parsed = new URL(rawUrl);
				assert.equal(parsed.origin, siteOrigin, `synthetic llms.txt URL origin: ${rawUrl}`);
				if (parsed.pathname === "/openapi.yaml") {
					await access(path.join(synDistDir, "openapi.yaml"));
				} else if (parsed.pathname.startsWith(apiPrefix)) {
					await access(path.join(synApiDir, parsed.pathname.slice(apiPrefix.length)));
				} else if (parsed.pathname.startsWith(filePrefix)) {
					await access(path.join(releaseDir, parsed.pathname.slice(filePrefix.length)));
					resolvedReleaseFiles += 1;
				} else if (parsed.pathname.endsWith("/")) {
					await access(path.join(synDistDir, parsed.pathname.slice(1), "index.html"));
				} else {
					await access(path.join(synDistDir, parsed.pathname.slice(1)));
				}
			}
			assert.equal(
				resolvedReleaseFiles,
				6,
				"synthetic build: all 5 manifest files + manifest.json must resolve in llms.txt",
			);
		} finally {
			await rm(workRoot, { recursive: true, force: true });
		}
	});

	it("keeps llms.txt prose inside the src/copy/ catalogues (Review 2 L3, percapita L2)", async () => {
		const src = await readFile(path.join(pkgRoot, "src/pages/llms.txt.ts"), "utf8");
		assert.match(src, /from\s+["']\.\.\/copy\/index\.ts["']/, "llms.txt.ts must read prose from src/copy/");
		assert.doesNotMatch(
			src,
			/Open, machine-verified|no live query server runs yet|Each row of amounts\.csv/i,
			"llms.txt.ts must not hardcode prose sentences outside src/copy/",
		);
		// Every static text fragment inside template literals (outside ${...} interpolations
		// and /v1/... API paths) must contain no prose words; all visible wording belongs in src/copy/.
		const withoutComments = src.replace(/\/\/.*$/gm, "");
		for (const tplMatch of withoutComments.matchAll(/`((?:\\.|[^`])*)`/g)) {
			const staticText = tplMatch[1].replace(/\$\{[^}]*\}/g, " ").replace(/\/v\d+\/[a-z/]+/gi, " ");
			assert.doesNotMatch(
				staticText,
				/\b[A-Za-z]{2,}\b/,
				`llms.txt.ts template literal contains literal word outside src/copy/: \`${tplMatch[1]}\``,
			);
		}
	});

	it("keeps visible localized wording in src/lib/*.ts inside src/copy/ catalogues (review_3 F4)", async () => {
		const libDir = path.join(pkgRoot, "src/lib");
		const tsFiles = (await readdir(libDir)).filter((f) => f.endsWith(".ts")).sort();
		assert.ok(tsFiles.length > 0, "expected src/lib/*.ts modules");
		// Match inline `locale === "de" | "en" ? <literal> : <literal>` branches carrying prose
		// (ignoring BCP-47 tags like "de", "de-DE", "en-GB", punctuation, and `copy.*` lookups).
		const localeBranchRe =
			/locale\s*===\s*["'](?:de|en)["']\s*\?\s*(`(?:\\.|[^`])*`|"(?:\\.|[^"])*"|'(?:\\.|[^'])*')\s*:\s*(`(?:\\.|[^`])*`|"(?:\\.|[^"])*"|'(?:\\.|[^'])*')/g;
		const allowedTags = new Set(["de", "en", "de-DE", "en-GB"]);
		for (const file of tsFiles) {
			const src = await readFile(path.join(libDir, file), "utf8");
			const noComments = src.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/.*$/gm, "");
			for (const m of noComments.matchAll(localeBranchRe)) {
				for (const rawBranch of [m[1], m[2]]) {
					const inner = rawBranch
						.slice(1, -1)
						.replace(/\$\{[^}]*\}/g, " ")
						.trim();
					if (allowedTags.has(inner)) continue;
					assert.doesNotMatch(
						inner,
						/[A-Za-zÄÖÜäöüß]{2,}|\b[A-Za-z]\./,
						`src/lib/${file} hard-codes localized prose outside src/copy/: ${rawBranch}`,
					);
				}
			}
		}
	});
});
