// Deterministic packer and safe unpacker/validator for wahlen-release.tar.gz.
//
// Subcommands:
//   node web/wahlen/scripts/release-archive.mjs pack <folder> [--out <archive>] [--spec <openapi>]
//   node web/wahlen/scripts/release-archive.mjs unpack <archive> --out <new-dir> [--expected-label <label>] [--spec <openapi>]
//
// Archive layout:
//   SHA256SUMS               sorted "<sha256>  <path>" lines for api/v1/... and daten/...
//   api/v1/...               frozen read-API answers written by `wahlen freeze` or `wahlen release`
//   daten/...                optional open release files (CSVs, Parquet, datapackage.json, LICENSE.txt, manifest.json)

import { createHash } from "node:crypto";
import { existsSync } from "node:fs";
import { lstat, mkdir, readdir, readFile, stat, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import YAML from "yaml";
import { createDeterministicTarGz, normalizeSafeArchivePath, parseSafeTarGz } from "./tar-codec.mjs";

export { createDeterministicTarGz, normalizeSafeArchivePath, parseSafeTarGz };
export const ARCHIVE_FILENAME = "wahlen-release.tar.gz";
export const CHECKSUM_FILENAME = "SHA256SUMS";
export const RELEASE_LABEL_RE = /^[0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+$/;
export const RELEASE_TAG_RE = /^wahlen-data-([0-9]{4}-[0-9]{2}-[0-9]{2}\.[0-9]+)$/;

const SPEC_DOC_ID = "https://wahlen.malenter.local/spec/wahlen.openapi.json";
const DEFAULT_SPEC_REL = "spec/api/wahlen.openapi.yaml";
const SHA256_LINE_RE = /^([0-9a-f]{64}) {2}(.+)$/;
const MANIFEST_FILENAME = "manifest.json";
const DATEN_PREFIX = "daten/";
const SAFE_FLAT_DATA_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:csv|parquet|json|txt)$/;
const SHA256_HEX_RE = /^[0-9a-f]{64}$/;

function isSafeDatenArchivePath(relPath) {
	if (!relPath.startsWith(DATEN_PREFIX)) return false;
	const base = relPath.slice(DATEN_PREFIX.length);
	return SAFE_FLAT_DATA_FILE_RE.test(base);
}

function byCodePoint(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

function sha256Hex(buf) {
	return createHash("sha256").update(buf).digest("hex");
}

function resolveDefaultSpecPath() {
	const here = path.dirname(fileURLToPath(import.meta.url));
	for (let cur = path.resolve(here); ; cur = path.dirname(cur)) {
		const candidate = path.join(cur, DEFAULT_SPEC_REL);
		if (existsSync(candidate)) return candidate;
		if (path.dirname(cur) === cur) break;
	}
	throw new Error(`Could not locate ${DEFAULT_SPEC_REL} above ${here}.`);
}

function schemaForApiRelPath(relPath) {
	if (relPath === "v1/elections.json") return { schema: "AreaList" };
	let m = relPath.match(/^v1\/elections\/([0-9]{12})\.json$/);
	if (m) return { schema: "Catalogue", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/places\.json$/);
	if (m) return { schema: "PlaceList", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/turnout\.json$/);
	if (m) return { schema: "TurnoutHistory", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/council\.json$/);
	if (m) return { schema: "Council", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/coming\.json$/);
	if (m) return { schema: "ComingList", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/direct-votes\.json$/);
	if (m) return { schema: "DirectVotes", ars: m[1] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/elections\/([a-z0-9-]+)\.json$/);
	if (m) return { schema: "ElectionDetail", ars: m[1], electionSlug: m[2] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/places\/([a-z0-9-]+)\.json$/);
	if (m) return { schema: "PlaceDetail", ars: m[1], placeSlug: m[2] };
	m = relPath.match(/^v1\/elections\/([0-9]{12})\/history\/([a-z_]+)\.json$/);
	if (m) return { schema: "History", ars: m[1], kind: m[2] };
	return null;
}

async function createSpecValidator(specPath) {
	const spec = YAML.parse(await readFile(specPath, "utf8"));
	const ajv = new Ajv2020({ allErrors: true, strict: true });
	addFormats(ajv);
	ajv.addKeyword("components");
	ajv.addSchema({ $id: SPEC_DOC_ID, components: { schemas: spec.components.schemas } });
	return (schemaName, payload, fileLabel) => {
		const validate = ajv.getSchema(`${SPEC_DOC_ID}#/components/schemas/${schemaName}`);
		if (!validate) throw new Error(`Unknown OpenAPI schema "${schemaName}" in ${specPath}.`);
		if (!validate(payload)) {
			const details = (validate.errors ?? [])
				.map((err) => `${err.instancePath || "/"} ${err.message ?? "invalid"}`)
				.join("; ");
			throw new Error(`Contract validation failed for ${fileLabel} (${schemaName}): ${details}`);
		}
	};
}

async function walkRegularFiles(rootDir, currentDir = rootDir, prefix = "") {
	const entries = await readdir(currentDir, { withFileTypes: true });
	const out = [];
	for (const entry of entries) {
		const full = path.join(currentDir, entry.name);
		const info = await lstat(full);
		if (info.isSymbolicLink()) throw new Error(`Refusing symbolic link in release folder: ${full}`);
		const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
		if (info.isDirectory()) out.push(...(await walkRegularFiles(rootDir, full, rel)));
		else if (info.isFile()) out.push({ rel, full });
		else throw new Error(`Refusing non-regular file in release folder: ${full}`);
	}
	return out.sort((a, b) => byCodePoint(a.rel, b.rel));
}

/**
 * Validate every frozen JSON answer under `apiDir` against `spec/api/wahlen.openapi.yaml`
 * and verify release label, ARS, slug, and cross-file completeness.
 * @param {string} apiDir
 * @param {{ specPath?: string; expectedLabel?: string }} [options]
 */
export async function validateFrozenApiDir(apiDir, options = {}) {
	const specPath = options.specPath ?? resolveDefaultSpecPath();
	const validate = await createSpecValidator(specPath);
	const v1Dir = path.join(apiDir, "v1");
	if (!existsSync(v1Dir)) throw new Error(`Missing v1/ directory inside ${apiDir}.`);

	const rawFiles = await walkRegularFiles(v1Dir, v1Dir, "v1");
	if (rawFiles.length === 0) throw new Error(`No files found under ${v1Dir}.`);

	const parsedByRel = new Map();
	let detectedLabel = options.expectedLabel ?? null;

	for (const { rel, full } of rawFiles) {
		const route = schemaForApiRelPath(rel);
		if (!route) throw new Error(`Unexpected file under frozen API directory: ${rel}`);
		let payload;
		try {
			payload = JSON.parse(await readFile(full, "utf8"));
		} catch (err) {
			throw new Error(`Invalid JSON in ${rel}: ${err instanceof Error ? err.message : String(err)}`);
		}
		validate(route.schema, payload, rel);

		const label = payload?.release?.label;
		if (typeof label !== "string" || !RELEASE_LABEL_RE.test(label)) {
			throw new Error(`${rel}: invalid release.label ${JSON.stringify(label)}`);
		}
		if (detectedLabel === null) detectedLabel = label;
		else if (label !== detectedLabel) {
			throw new Error(`${rel}: release.label "${label}" does not match expected "${detectedLabel}".`);
		}
		if (route.ars && payload?.area?.ars !== route.ars) {
			throw new Error(`${rel}: area.ars "${payload?.area?.ars}" does not match path "${route.ars}".`);
		}
		if (route.electionSlug && payload?.election?.slug !== route.electionSlug) {
			throw new Error(
				`${rel}: election.slug "${payload?.election?.slug}" does not match path "${route.electionSlug}".`,
			);
		}
		if (route.placeSlug && payload?.slug !== route.placeSlug) {
			throw new Error(`${rel}: place slug "${payload?.slug}" does not match path "${route.placeSlug}".`);
		}
		if (route.kind && payload?.kind !== route.kind) {
			throw new Error(`${rel}: history kind "${payload?.kind}" does not match path "${route.kind}".`);
		}
		parsedByRel.set(rel, payload);
	}

	const areaList = parsedByRel.get("v1/elections.json");
	if (!areaList) throw new Error("Missing required frozen answer: v1/elections.json");
	for (const area of areaList.areas) {
		const catRel = `v1/elections/${area.ars}.json`;
		const cat = parsedByRel.get(catRel);
		if (!cat) throw new Error(`Missing required frozen answer: ${catRel}`);
		const turnoutRel = `v1/elections/${area.ars}/turnout.json`;
		if (!parsedByRel.has(turnoutRel)) throw new Error(`Missing required frozen answer: ${turnoutRel}`);
		const placesList = parsedByRel.get(`v1/elections/${area.ars}/places.json`);
		if (placesList) {
			for (const place of placesList.places) {
				const placeRel = `v1/elections/${area.ars}/places/${place.slug}.json`;
				if (!parsedByRel.has(placeRel)) throw new Error(`Missing required frozen answer: ${placeRel}`);
			}
		}
		for (const election of cat.elections) {
			const elRel = `v1/elections/${area.ars}/elections/${election.slug}.json`;
			if (!parsedByRel.has(elRel)) throw new Error(`Missing required frozen answer: ${elRel}`);
		}
	}

	return { releaseLabel: detectedLabel, fileCount: rawFiles.length };
}

/**
 * Read and verify open release files described by `<dataDir>/manifest.json`
 * and return sorted `{ rel: "daten/<file>", data: Buffer }` entries.
 * @param {string} dataDir
 * @param {{ expectedLabel: string; allowedExtra?: Set<string> }} options
 */
async function collectAndValidateOpenDataFiles(dataDir, { expectedLabel, allowedExtra = new Set() }) {
	const manifestFull = path.join(dataDir, MANIFEST_FILENAME);
	if (!existsSync(manifestFull)) {
		throw new Error(`Open data directory "${dataDir}" is missing required ${MANIFEST_FILENAME}.`);
	}
	const manifestStat = await lstat(manifestFull);
	if (manifestStat.isSymbolicLink() || !manifestStat.isFile()) {
		throw new Error(`Refusing non-regular ${MANIFEST_FILENAME}: ${manifestFull}`);
	}
	const manifestBuf = await readFile(manifestFull);
	let manifest;
	try {
		manifest = JSON.parse(manifestBuf.toString("utf8"));
	} catch (err) {
		throw new Error(`Invalid JSON in ${MANIFEST_FILENAME}: ${err instanceof Error ? err.message : String(err)}`);
	}
	if (manifest?.dataset !== "wahlen") {
		throw new Error(`${MANIFEST_FILENAME}: expected dataset "wahlen", got ${JSON.stringify(manifest?.dataset)}`);
	}
	if (manifest?.release !== expectedLabel) {
		throw new Error(
			`${MANIFEST_FILENAME}: release "${manifest?.release}" does not match frozen API label "${expectedLabel}".`,
		);
	}
	if (!Array.isArray(manifest.files) || manifest.files.length === 0) {
		throw new Error(`${MANIFEST_FILENAME}: files must be a non-empty array.`);
	}

	const entries = [{ rel: `${DATEN_PREFIX}${MANIFEST_FILENAME}`, data: manifestBuf }];
	const listed = new Set([MANIFEST_FILENAME]);
	for (const item of manifest.files) {
		const name = item?.path;
		if (typeof name !== "string" || !SAFE_FLAT_DATA_FILE_RE.test(name) || name === MANIFEST_FILENAME) {
			throw new Error(`${MANIFEST_FILENAME}: invalid data file path ${JSON.stringify(name)}`);
		}
		if (listed.has(name)) {
			throw new Error(`${MANIFEST_FILENAME}: duplicate data file entry ${JSON.stringify(name)}`);
		}
		if (typeof item.sha256 !== "string" || !SHA256_HEX_RE.test(item.sha256)) {
			throw new Error(`${MANIFEST_FILENAME}: invalid sha256 for ${name}`);
		}
		if (!Number.isInteger(item.bytes) || item.bytes < 0) {
			throw new Error(`${MANIFEST_FILENAME}: invalid byte count for ${name}`);
		}
		const full = path.join(dataDir, name);
		if (!existsSync(full)) {
			throw new Error(`${MANIFEST_FILENAME} lists missing open data file: ${name}`);
		}
		const info = await lstat(full);
		if (info.isSymbolicLink() || !info.isFile()) {
			throw new Error(`Refusing non-regular open data file: ${full}`);
		}
		const data = await readFile(full);
		if (data.length !== item.bytes) {
			throw new Error(`Size mismatch for ${name}: manifest has ${item.bytes}, actual is ${data.length}`);
		}
		const actualHex = sha256Hex(data);
		if (actualHex !== item.sha256) {
			throw new Error(`SHA-256 mismatch for ${name}: manifest has ${item.sha256}, actual is ${actualHex}`);
		}
		listed.add(name);
		entries.push({ rel: `${DATEN_PREFIX}${name}`, data });
	}

	for (const dirent of await readdir(dataDir, { withFileTypes: true })) {
		if (!listed.has(dirent.name) && !allowedExtra.has(dirent.name)) {
			throw new Error(`Open data directory "${dataDir}" contains unlisted entry: ${dirent.name}`);
		}
	}

	return entries.sort((a, b) => byCodePoint(a.rel, b.rel));
}

/**
 * Pack frozen election answers from `sourceDir` (`<dir>/v1/`, `<dir>/api/v1/`, or a full
 * release folder with `manifest.json` or `daten/` beside `api/v1/`) into a deterministic
 * `wahlen-release.tar.gz` with `api/v1/...`, optional `daten/...`, and `SHA256SUMS`.
 * @param {{ sourceDir: string; outFile?: string; specPath?: string }} options
 */
export async function packReleaseArchive({ sourceDir, outFile, specPath }) {
	const resolvedSource = path.resolve(sourceDir);
	const hasDirectV1 = existsSync(path.join(resolvedSource, "v1"));
	const hasApiV1 = existsSync(path.join(resolvedSource, "api", "v1"));
	if (hasDirectV1 && hasApiV1) {
		throw new Error(`Ambiguous release folder "${resolvedSource}": contains both v1/ and api/v1/.`);
	}
	if (!hasDirectV1 && !hasApiV1) {
		throw new Error(`Release folder "${resolvedSource}" contains neither v1/ nor api/v1/.`);
	}
	const apiRoot = hasApiV1 ? path.join(resolvedSource, "api") : resolvedSource;
	const validation = await validateFrozenApiDir(apiRoot, { specPath });

	const hasRootManifest = existsSync(path.join(resolvedSource, MANIFEST_FILENAME));
	const hasDatenDir = existsSync(path.join(resolvedSource, "daten"));
	if (hasRootManifest && hasDatenDir) {
		throw new Error(`Ambiguous release folder "${resolvedSource}": contains both ${MANIFEST_FILENAME} and daten/.`);
	}
	if ((hasRootManifest || hasDatenDir) && !hasApiV1) {
		throw new Error(`Release folder "${resolvedSource}" with open data files must place frozen answers under api/v1/.`);
	}
	if (!hasRootManifest && !hasDatenDir) {
		const orphanOpenData = (await readdir(resolvedSource, { withFileTypes: true }))
			.filter(
				(entry) =>
					!entry.isDirectory() &&
					(/\.(?:csv|parquet)$/i.test(entry.name) || entry.name === "datapackage.json" || entry.name === "LICENSE.txt"),
			)
			.map((entry) => entry.name)
			.sort(byCodePoint);
		if (orphanOpenData.length > 0) {
			throw new Error(
				`Release folder "${resolvedSource}" contains open data files (${orphanOpenData.join(", ")}) but is missing required ${MANIFEST_FILENAME}.`,
			);
		}
	}

	const datenEntries = hasRootManifest
		? await collectAndValidateOpenDataFiles(resolvedSource, {
				expectedLabel: validation.releaseLabel,
				allowedExtra: new Set(["api"]),
			})
		: hasDatenDir
			? await collectAndValidateOpenDataFiles(path.join(resolvedSource, "daten"), {
					expectedLabel: validation.releaseLabel,
				})
			: [];

	const v1Files = await walkRegularFiles(path.join(apiRoot, "v1"), path.join(apiRoot, "v1"), "api/v1");
	const payloadFiles = [
		...(await Promise.all(v1Files.map(async ({ rel, full }) => ({ rel, data: await readFile(full) })))),
		...datenEntries,
	].sort((a, b) => byCodePoint(a.rel, b.rel));

	const entries = [];
	const sumLines = [];
	for (const { rel, data } of payloadFiles) {
		sumLines.push(`${sha256Hex(data)}  ${rel}`);
		entries.push({ name: rel, data });
	}
	entries.push({ name: CHECKSUM_FILENAME, data: Buffer.from(`${sumLines.join("\n")}\n`, "utf8") });

	const defaultOutDir = hasRootManifest ? path.dirname(resolvedSource) : resolvedSource;
	const targetFile = path.resolve(outFile ?? path.join(defaultOutDir, ARCHIVE_FILENAME));
	if (hasRootManifest && (targetFile === resolvedSource || targetFile.startsWith(`${resolvedSource}${path.sep}`))) {
		throw new Error(
			`Refusing to write archive inside the release folder "${resolvedSource}": pass an --out path outside it.`,
		);
	}
	const archiveBuf = createDeterministicTarGz(entries);
	await mkdir(path.dirname(targetFile), { recursive: true });
	await writeFile(targetFile, archiveBuf);

	return {
		archivePath: targetFile,
		archiveSha256: sha256Hex(archiveBuf),
		releaseLabel: validation.releaseLabel,
		tag: `wahlen-data-${validation.releaseLabel}`,
		fileCount: validation.fileCount,
		dataFileCount: datenEntries.length,
	};
}

/**
 * Safely unpack `archivePath` into a new/empty `outDir`, verify `SHA256SUMS`,
 * validate every frozen answer against `spec/api/wahlen.openapi.yaml`, and
 * verify optional `daten/` open release files against `daten/manifest.json`.
 * @param {{ archivePath: string; outDir: string; expectedLabel?: string; specPath?: string }} options
 */
export async function unpackAndVerifyReleaseArchive({ archivePath, outDir, expectedLabel, specPath }) {
	const resolvedOut = path.resolve(outDir);
	if (existsSync(resolvedOut)) {
		const info = await stat(resolvedOut);
		if (!info.isDirectory()) throw new Error(`Extraction target "${resolvedOut}" exists and is not a directory.`);
		if ((await readdir(resolvedOut)).length > 0) {
			throw new Error(`Extraction target "${resolvedOut}" must be a new or empty folder.`);
		}
	}

	const members = parseSafeTarGz(await readFile(path.resolve(archivePath)));
	const byName = new Map(members.map((m) => [m.name, m.data]));
	const sumsRaw = byName.get(CHECKSUM_FILENAME);
	if (!sumsRaw) throw new Error(`Release archive is missing required ${CHECKSUM_FILENAME}.`);

	const expectedSums = new Map();
	let hasDatenMembers = false;
	for (const rawLine of sumsRaw.toString("utf8").split(/\r?\n/)) {
		if (!rawLine) continue;
		const m = SHA256_LINE_RE.exec(rawLine);
		if (!m) throw new Error(`Malformed line in ${CHECKSUM_FILENAME}: ${JSON.stringify(rawLine)}`);
		const relPath = normalizeSafeArchivePath(m[2]);
		const isApiJson = relPath.startsWith("api/v1/") && relPath.endsWith(".json");
		const isDatenFile = isSafeDatenArchivePath(relPath);
		if (!isApiJson && !isDatenFile) {
			throw new Error(`Refusing unexpected checksum entry outside api/v1/*.json and daten/*: ${relPath}`);
		}
		if (isDatenFile) hasDatenMembers = true;
		if (expectedSums.has(relPath)) throw new Error(`Duplicate path in ${CHECKSUM_FILENAME}: ${relPath}`);
		expectedSums.set(relPath, m[1]);
	}
	if (expectedSums.size === 0) throw new Error(`${CHECKSUM_FILENAME} lists zero files.`);

	for (const name of byName.keys()) {
		if (name !== CHECKSUM_FILENAME && !expectedSums.has(name)) {
			throw new Error(`Archive contains unlisted file not covered by ${CHECKSUM_FILENAME}: ${name}`);
		}
	}
	for (const [relPath, expectedHex] of expectedSums.entries()) {
		const data = byName.get(relPath);
		if (!data) throw new Error(`File listed in ${CHECKSUM_FILENAME} is missing from archive: ${relPath}`);
		const actualHex = sha256Hex(data);
		if (actualHex !== expectedHex) {
			throw new Error(`SHA-256 mismatch for ${relPath}: expected ${expectedHex}, got ${actualHex}`);
		}
	}

	await mkdir(resolvedOut, { recursive: true });
	for (const { name, data } of members) {
		const dest = path.resolve(resolvedOut, ...name.split("/"));
		if (!dest.startsWith(`${resolvedOut}${path.sep}`)) {
			throw new Error(`Refusing extraction path outside target directory: ${name}`);
		}
		await mkdir(path.dirname(dest), { recursive: true });
		await writeFile(dest, data, { mode: 0o644 });
	}

	const validation = await validateFrozenApiDir(path.join(resolvedOut, "api"), { specPath, expectedLabel });
	let dataFileCount = 0;
	let datenDir = null;
	if (hasDatenMembers) {
		datenDir = path.join(resolvedOut, "daten");
		const datenEntries = await collectAndValidateOpenDataFiles(datenDir, {
			expectedLabel: validation.releaseLabel,
		});
		dataFileCount = datenEntries.length;
	}
	return {
		outDir: resolvedOut,
		apiDir: path.join(resolvedOut, "api"),
		datenDir,
		releaseLabel: validation.releaseLabel,
		fileCount: validation.fileCount,
		dataFileCount,
	};
}

function parseFlags(args) {
	const out = { _: [] };
	for (let i = 0; i < args.length; i += 1) {
		const token = args[i];
		if (token.startsWith("--")) {
			const value = args[i + 1];
			if (value === undefined || value.startsWith("--")) throw new Error(`Missing value for ${token}`);
			out[token.slice(2)] = value;
			i += 1;
		} else {
			out._.push(token);
		}
	}
	return out;
}

async function main(argv) {
	const [cmd, ...rest] = argv;
	const flags = parseFlags(rest);
	if (cmd === "pack") {
		const [sourceDir, positionalOut] = flags._;
		if (!sourceDir) {
			console.error("Usage: release-archive.mjs pack <folder> [--out <archive>] [--spec <openapi>]");
			process.exit(2);
		}
		const result = await packReleaseArchive({
			sourceDir,
			outFile: typeof flags.out === "string" ? flags.out : positionalOut,
			specPath: typeof flags.spec === "string" ? flags.spec : undefined,
		});
		console.log(`Archive: ${result.archivePath}`);
		console.log(`SHA-256: ${result.archiveSha256}`);
		console.log(`Files:   ${result.fileCount}`);
		if (result.dataFileCount > 0) console.log(`Data:    ${result.dataFileCount}`);
		console.log(`Tag:     ${result.tag}`);
		return;
	}
	if (cmd === "unpack") {
		const [archivePath] = flags._;
		const outDir = typeof flags.out === "string" ? flags.out : "";
		if (!archivePath || !outDir) {
			console.error(
				"Usage: release-archive.mjs unpack <archive> --out <new-dir> [--expected-label <label>] [--spec <openapi>]",
			);
			process.exit(2);
		}
		const result = await unpackAndVerifyReleaseArchive({
			archivePath,
			outDir,
			expectedLabel: typeof flags["expected-label"] === "string" ? flags["expected-label"] : undefined,
			specPath: typeof flags.spec === "string" ? flags.spec : undefined,
		});
		const dataSuffix = result.dataFileCount > 0 ? ` and ${result.dataFileCount} open data file(s)` : "";
		console.log(
			`Verified ${result.fileCount} frozen answer(s)${dataSuffix} for release ${result.releaseLabel} in ${result.outDir}`,
		);
		return;
	}
	console.error("Usage: release-archive.mjs <pack|unpack> ...");
	process.exit(2);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	main(process.argv.slice(2)).catch((err) => {
		console.error(err instanceof Error ? err.message : String(err));
		process.exit(1);
	});
}
