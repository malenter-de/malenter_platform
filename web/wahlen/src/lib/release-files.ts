// Open release file discovery and OpenAPI specification loader for web/wahlen.
// Locates optional release data files beside WAHLEN_API_DIR (either `<release>/daten/`
// unpacked from wahlen-release.tar.gz or `<release>/` written by `wahlen release`)
// and reads spec/api/wahlen.openapi.yaml with zero arithmetic operators.

import { statSync } from "node:fs";
import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { resolveApiDir } from "./api/client.ts";

export interface ReleaseDataFile {
	readonly path: string;
	readonly bytes: number | null;
	readonly sha256: string | null;
	readonly formatKey: "csv" | "parquet" | "json" | "txt" | "other";
	readonly mediaType: string;
	readonly primary: boolean;
}

/** Top three files most residents and analysts want first on /daten/. */
export const PRIMARY_RELEASE_FILES: readonly string[] = ["votes.csv", "turnout.csv", "elections.csv"];

/** Deterministic display order for every file in spec/release/wahlen/README.md. */
const PREFERRED_RELEASE_FILE_ORDER: readonly string[] = [
	"votes.csv",
	"turnout.csv",
	"elections.csv",
	"votes.parquet",
	"turnout.parquet",
	"options.csv",
	"units.csv",
	"places.csv",
	"seats.csv",
	"council.csv",
	"dates.csv",
	"gaps.csv",
	"sources.csv",
	"checks.csv",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

const PRIMARY_SET = new Set(PRIMARY_RELEASE_FILES);
const SAFE_FLAT_FILE_RE = /^[A-Za-z0-9][A-Za-z0-9._-]*\.(?:csv|parquet|json|txt)$/;
const SERVERS_BLOCK_RE = /^servers:\r?\n(?:(?:[ \t]+.*|)\r?\n)*/m;

function isFile(filePath: string): boolean {
	try {
		return statSync(filePath).isFile();
	} catch {
		return false;
	}
}

function formatKeyForFile(fileName: string): ReleaseDataFile["formatKey"] {
	if (fileName.endsWith(".csv")) return "csv";
	if (fileName.endsWith(".parquet")) return "parquet";
	if (fileName.endsWith(".json")) return "json";
	if (fileName.endsWith(".txt")) return "txt";
	return "other";
}

export function mediaTypeForFile(fileName: string): string {
	if (fileName.endsWith(".csv")) return "text/csv";
	if (fileName.endsWith(".parquet")) return "application/vnd.apache.parquet";
	if (fileName.endsWith(".json")) return "application/json";
	if (fileName.endsWith(".txt")) return "text/plain";
	return "application/octet-stream";
}

/**
 * Locate the optional directory containing `manifest.json` and open release files.
 * Checks WAHLEN_DATA_DIR, then `<apiDir>/../daten/`, then `<apiDir>/..`.
 */
export function resolveOptionalDataDir(apiDir: string = resolveApiDir()): string | null {
	const explicit = process.env.WAHLEN_DATA_DIR?.trim();
	if (explicit) {
		const resolved = path.resolve(explicit);
		return isFile(path.join(resolved, "manifest.json")) ? resolved : null;
	}
	const parentDir = path.dirname(path.resolve(apiDir));
	const nestedDaten = path.join(parentDir, "daten");
	if (isFile(path.join(nestedDaten, "manifest.json"))) {
		return nestedDaten;
	}
	if (isFile(path.join(parentDir, "manifest.json"))) {
		return parentDir;
	}
	return null;
}

/**
 * Read the open release files declared by `manifest.json` (plus `manifest.json` itself).
 * Returns an empty list when the archive carries frozen API answers only.
 */
export async function listReleaseDataFiles(apiDir: string = resolveApiDir()): Promise<ReleaseDataFile[]> {
	const dataDir = resolveOptionalDataDir(apiDir);
	if (!dataDir) return [];

	const manifestPath = path.join(dataDir, "manifest.json");
	let raw: string;
	let manifestBytes: number | null = null;
	try {
		const [content, info] = await Promise.all([readFile(manifestPath, "utf8"), stat(manifestPath)]);
		raw = content;
		manifestBytes = info.size;
	} catch {
		return [];
	}

	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return [];
	}
	if (typeof parsed !== "object" || parsed === null) return [];
	const rawFiles = (parsed as { files?: unknown }).files;
	if (!Array.isArray(rawFiles) || rawFiles.length === 0) return [];

	const byPath = new Map<string, ReleaseDataFile>();
	for (const item of rawFiles) {
		if (typeof item !== "object" || item === null) continue;
		const rec = item as { path?: unknown; bytes?: unknown; sha256?: unknown };
		if (typeof rec.path !== "string" || !SAFE_FLAT_FILE_RE.test(rec.path)) continue;
		if (byPath.has(rec.path)) continue;
		byPath.set(rec.path, {
			path: rec.path,
			bytes: typeof rec.bytes === "number" && Number.isFinite(rec.bytes) ? rec.bytes : null,
			sha256: typeof rec.sha256 === "string" ? rec.sha256 : null,
			formatKey: formatKeyForFile(rec.path),
			mediaType: mediaTypeForFile(rec.path),
			primary: PRIMARY_SET.has(rec.path),
		});
	}

	if (!byPath.has("manifest.json")) {
		byPath.set("manifest.json", {
			path: "manifest.json",
			bytes: manifestBytes,
			sha256: null,
			formatKey: "json",
			mediaType: "application/json",
			primary: false,
		});
	}

	const ordered: ReleaseDataFile[] = [];
	const seen = new Set<string>();
	for (const name of PREFERRED_RELEASE_FILE_ORDER) {
		const found = byPath.get(name);
		if (found) {
			ordered.push(found);
			seen.add(name);
		}
	}
	for (const [name, entry] of byPath.entries()) {
		if (!seen.has(name)) ordered.push(entry);
	}
	return ordered;
}

/** Locate `spec/api/wahlen.openapi.yaml` walking upward from this package. */
export function resolveWahlenOpenApiPath(): string {
	const here = path.dirname(fileURLToPath(import.meta.url));
	for (let cur = path.resolve(here); ; cur = path.dirname(cur)) {
		const candidate = path.join(cur, "spec", "api", "wahlen.openapi.yaml");
		if (isFile(candidate)) return candidate;
		if (path.dirname(cur) === cur) break;
	}
	throw new Error(`Could not locate spec/api/wahlen.openapi.yaml above ${here}.`);
}

/** Read the single-source OpenAPI 3.1 YAML specification for the elections read API. */
export async function readWahlenOpenApiSpec(): Promise<string> {
	return readFile(resolveWahlenOpenApiPath(), "utf8");
}

export interface OpenApiPathAvailability {
	readonly hasPlaces?: boolean;
	readonly hasCouncil?: boolean;
	readonly hasComing?: boolean;
	readonly hasDirectVotes?: boolean;
}

function isPathOfferedOnSite(
	pathKey: string,
	blockLines: readonly string[],
	availability?: OpenApiPathAvailability,
): boolean {
	if (!blockLines.some((line) => /^\s+x-frozen:\s*true\s*$/.test(line))) return false;
	if (!availability) return true;
	if (availability.hasPlaces === false && (pathKey.endsWith("/places") || pathKey.endsWith("/places/{place}"))) {
		return false;
	}
	if (availability.hasCouncil === false && pathKey.endsWith("/council")) return false;
	if (availability.hasComing === false && pathKey.endsWith("/coming")) return false;
	if (availability.hasDirectVotes === false && pathKey.endsWith("/direct-votes")) return false;
	return true;
}

function filterServedOpenApiPaths(specYaml: string, availability?: OpenApiPathAvailability): string {
	const lines = specYaml.split("\n");
	const out: string[] = [];
	let inPaths = false;
	let currentKey: string | null = null;
	let currentBlock: string[] = [];

	const flushBlock = (): void => {
		if (currentKey !== null && isPathOfferedOnSite(currentKey, currentBlock, availability)) {
			out.push(...currentBlock);
		}
		currentKey = null;
		currentBlock = [];
	};

	for (const line of lines) {
		if (!inPaths) {
			out.push(line);
			if (/^paths:\s*$/.test(line)) inPaths = true;
			continue;
		}
		if (/^[A-Za-z0-9_-]+:/.test(line)) {
			flushBlock();
			inPaths = false;
			out.push(line);
			continue;
		}
		const pathMatch = line.match(/^ {2}(\/[^:\s]*):\s*$/);
		if (pathMatch) {
			flushBlock();
			currentKey = pathMatch[1];
			currentBlock = [line];
			continue;
		}
		if (currentKey !== null) {
			currentBlock.push(line);
		} else {
			out.push(line);
		}
	}
	flushBlock();
	return out.join("\n");
}

/**
 * Bind `spec/api/wahlen.openapi.yaml` for serving on this static site:
 * - `servers:` lists only the active release's dated frozen prefix and (when
 *   provided) the fixed `/daten/wahlen/aktuell/api` prefix — never a running `/`.
 * - `paths:` keeps only frozen endpoints that actually answer on this site.
 */
export function bindWahlenOpenApiServer(
	specYaml: string,
	frozenServerUrl: string,
	releaseLabel: string,
	latestServerUrl?: string,
	availability?: OpenApiPathAvailability,
): string {
	if (!SERVERS_BLOCK_RE.test(specYaml)) {
		throw new Error("OpenAPI specification is missing a top-level `servers:` block.");
	}
	const cleanUrl = frozenServerUrl.replace(/\/+$/, "");
	const latestEntries = latestServerUrl
		? [
				`  - url: ${latestServerUrl.replace(/\/+$/, "")}`,
				'    description: "Fixed address for the newest release\'s frozen JSON answers (append `.json` to each path; always points to the current release without redirect)."',
			]
		: [];
	const replacement = [
		"servers:",
		`  - url: ${cleanUrl}`,
		`    description: "Frozen release ${releaseLabel} answers served as static JSON files (append \`.json\` to each path). Cite this versioned address for permanent references because its contents never change."`,
		...latestEntries,
		"",
	].join("\n");
	const served = filterServedOpenApiPaths(specYaml.replace(SERVERS_BLOCK_RE, replacement), availability);
	// The released rows are files beside the answers on this site; there is no `/results` to ask.
	return served.replace(/(released rows as they are)(\s+)\(`\/results`\)/, "$1$2(here the CSV files of the release)");
}
