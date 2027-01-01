// Shared frozen read-API mechanics for static portals.
// Centralises ARS validation, environment-directory resolution, JSON reading,
// release manifest parsing and optional per-area dataset client construction.

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";

export const ARS_PATTERN = /^[0-9]{12}$/;

export interface ReleaseManifestFile {
	path: string;
	bytes?: number;
	sha256?: string;
}

export interface BasicReleaseManifest {
	files: ReleaseManifestFile[];
}

export interface AreaListEntry {
	ars: string;
	name: string;
}

export interface AreaListResponse {
	areas: readonly AreaListEntry[];
}

/** Validate that `ars` is a 12-digit German regional key (Amtlicher Regionalschlüssel). */
export function assertArs(ars: string): void {
	if (!ARS_PATTERN.test(ars)) {
		throw new Error(`Invalid ARS "${ars}": expected a 12-digit regional key.`);
	}
}

/** Format an ARS with an optional human-readable area name for error messages. */
export function formatAreaLabel(ars: string, areaName?: string): string {
	return areaName ? `${ars} (${areaName})` : ars;
}

/** Format a list of available areas for error messages. */
export function formatAvailableAreas(areas: readonly AreaListEntry[]): string {
	if (areas.length === 0) return "(none)";
	return areas.map((entry) => `${entry.ars} (${entry.name})`).join(", ");
}

/** Resolve a required frozen-API directory from `envVar`, throwing when unset or blank. */
export function resolveRequiredApiDir(envVar: string): string {
	const raw = process.env[envVar];
	if (!raw || raw.trim() === "") {
		throw new Error(`Environment variable ${envVar} is not set; point it at the directory of frozen API answers.`);
	}
	return path.resolve(raw.trim());
}

/** Resolve an optional frozen-API directory from `envVar`, or null when unset or blank. */
export function resolveOptionalApiDir(envVar: string): string | null {
	const raw = process.env[envVar];
	if (!raw || raw.trim() === "") {
		return null;
	}
	return path.resolve(raw.trim());
}

/** Read and parse `<apiDir>/<operationPath>.json` with descriptive read and JSON errors. */
export async function readFrozenJsonAt<T>(
	apiDir: string,
	operationPath: string,
	options: { envVar: string; label?: string },
): Promise<T> {
	const relativeFile = `${operationPath.replace(/^\/+/, "")}.json`;
	const filePath = path.join(apiDir, relativeFile);
	const kind = options.label ? `frozen ${options.label} API answer` : "frozen API answer";
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		throw new Error(`Failed to read ${kind} at "${filePath}" (${options.envVar}="${apiDir}").`, {
			cause: error,
		});
	}
	try {
		return JSON.parse(content) as T;
	} catch (error) {
		throw new Error(`Invalid JSON in ${kind} at "${filePath}".`, { cause: error });
	}
}

/** Extract validated `files` entries from a parsed `manifest.json`, or null when malformed. */
export function parseReleaseManifestFiles(parsed: unknown): ReleaseManifestFile[] | null {
	if (typeof parsed !== "object" || parsed === null || !Array.isArray((parsed as { files?: unknown }).files)) {
		return null;
	}
	const files: ReleaseManifestFile[] = [];
	for (const entry of (parsed as { files: unknown[] }).files) {
		if (typeof entry === "object" && entry !== null && typeof (entry as { path?: unknown }).path === "string") {
			const item = entry as { path: string; bytes?: unknown; sha256?: unknown };
			files.push({
				path: item.path,
				bytes: typeof item.bytes === "number" ? item.bytes : undefined,
				sha256: typeof item.sha256 === "string" ? item.sha256 : undefined,
			});
		}
	}
	return files;
}

/** Read `manifest.json` beside `apiDir` when present, returning null when absent or invalid. */
export async function readOptionalReleaseManifest(apiDir: string): Promise<BasicReleaseManifest | null> {
	const manifestPath = path.join(path.dirname(apiDir), "manifest.json");
	let raw: string;
	try {
		raw = await readFile(manifestPath, "utf8");
	} catch {
		return null;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return null;
	}
	const files = parseReleaseManifestFiles(parsed);
	return files ? { files } : null;
}

/** Return the ordered list of top-level files deployed for a release manifest. */
export function orderReleaseFileList(
	manifest: BasicReleaseManifest | null,
	preferredOrder: readonly string[],
): string[] {
	if (!manifest) return [];
	return [...new Set([...manifest.files.map((f) => f.path).filter((p) => !p.includes("/")), "manifest.json"])].sort(
		(a, b) => {
			const ia = preferredOrder.indexOf(a);
			const ib = preferredOrder.indexOf(b);
			if (ia !== -1 && ib !== -1) return ia - ib;
			if (ia !== -1) return -1;
			if (ib !== -1) return 1;
			return a.localeCompare(b);
		},
	);
}

export interface OptionalAreaClientConfig {
	envVar: string;
	jsonLabel: string;
	datasetTitle: string;
	listPath: string;
	fileOrder: readonly string[];
}

export interface OptionalAreaClient<TList extends AreaListResponse, TArea> {
	resolveApiDir(): string | null;
	listAreas(): Promise<TList | null>;
	getArea(ars: string, areaName?: string): Promise<TArea | null>;
	readReleaseManifest(): Promise<BasicReleaseManifest | null>;
	getReleaseFileList(): Promise<string[]>;
}

/** Build the standard optional frozen-API client for a per-area dataset. */
export function createOptionalAreaClient<TList extends AreaListResponse, TArea>(
	config: OptionalAreaClientConfig,
): OptionalAreaClient<TList, TArea> {
	const jsonOpts = { envVar: config.envVar, label: config.jsonLabel };

	function resolveApiDir(): string | null {
		return resolveOptionalApiDir(config.envVar);
	}

	async function listAreas(): Promise<TList | null> {
		const apiDir = resolveApiDir();
		if (!apiDir) return null;
		return readFrozenJsonAt<TList>(apiDir, config.listPath, jsonOpts);
	}

	async function getArea(ars: string, areaName?: string): Promise<TArea | null> {
		assertArs(ars);
		const apiDir = resolveApiDir();
		if (!apiDir) return null;

		const areaList = await readFrozenJsonAt<TList>(apiDir, config.listPath, jsonOpts);
		const listed = areaList.areas.find((entry) => entry.ars === ars);
		if (!listed) {
			throw new Error(
				`${config.datasetTitle} release at "${apiDir}" does not contain area ${formatAreaLabel(ars, areaName)}. Available areas: ${formatAvailableAreas(areaList.areas)}.`,
			);
		}

		try {
			return await readFrozenJsonAt<TArea>(apiDir, `${config.listPath}/${ars}`, jsonOpts);
		} catch (error) {
			throw new Error(
				`${config.datasetTitle} release at "${apiDir}" is missing ${config.listPath}/${ars}.json for area ${formatAreaLabel(ars, areaName ?? listed.name)}.`,
				{ cause: error },
			);
		}
	}

	async function readReleaseManifest(): Promise<BasicReleaseManifest | null> {
		const apiDir = resolveApiDir();
		if (!apiDir) return null;
		return readOptionalReleaseManifest(apiDir);
	}

	async function getReleaseFileList(): Promise<string[]> {
		return orderReleaseFileList(await readReleaseManifest(), config.fileOrder);
	}

	return {
		resolveApiDir,
		listAreas,
		getArea,
		readReleaseManifest,
		getReleaseFileList,
	};
}

/**
 * Synchronously read a JSON file under `apiDir` and extract validated 12-digit
 * ARS area entries through a caller-provided extractor, returning null when
 * unreadable or malformed.
 */
export function readOptionalAreasFromJsonSync(
	apiDir: string,
	relativePath: string,
	extract: (parsed: unknown) => Array<{ ars?: unknown; name?: unknown }> | null,
): AreaListEntry[] | null {
	try {
		const raw = readFileSync(path.join(apiDir, relativePath), "utf8");
		const parsed = JSON.parse(raw) as unknown;
		const rows = extract(parsed);
		if (!Array.isArray(rows)) return null;
		const areas: AreaListEntry[] = [];
		for (const entry of rows) {
			const ars = entry?.ars;
			const name = entry?.name;
			if (typeof ars === "string" && ARS_PATTERN.test(ars.trim())) {
				areas.push({ ars: ars.trim(), name: typeof name === "string" ? name : "" });
			}
		}
		return areas;
	} catch {
		return null;
	}
}

/**
 * Synchronously read a JSON file under `apiDir` and return its sole 12-digit
 * ARS when exactly one area entry is present; otherwise null.
 */
export function readOptionalSingleArsSync(
	apiDir: string,
	relativePath: string,
	extract: (parsed: unknown) => Array<{ ars?: unknown; name?: unknown }> | null,
): string | null {
	const areas = readOptionalAreasFromJsonSync(apiDir, relativePath, extract);
	if (areas?.length !== 1) return null;
	return areas[0].ars;
}
