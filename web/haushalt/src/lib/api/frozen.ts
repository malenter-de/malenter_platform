// Budget-portal optional per-area dataset client, release manifest helpers,
// and synchronous area-list reader (used by client.ts, instance.ts,
// population.ts, and finance-stats.ts).
// Delegates core ARS validation, env lookup, and JSON reading to web-shared/frozen.

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import {
	type AreaListEntry,
	type AreaListResponse,
	assertArs,
	formatAreaLabel,
	formatAvailableAreas,
	readFrozenJsonAt,
	resolveOptionalApiDir,
} from "web-shared/frozen";

export interface ReleaseManifestFile {
	path: string;
	bytes?: number;
	sha256?: string;
}

export interface BasicReleaseManifest {
	files: ReleaseManifestFile[];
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
	let parsed: unknown;
	try {
		parsed = JSON.parse(await readFile(manifestPath, "utf8"));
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

/** Synchronously extract validated 12-digit ARS area entries from a frozen JSON file, or null on error. */
export function readOptionalAreasFromJsonSync(
	apiDir: string,
	relativePath: string,
	extract: (parsed: unknown) => Array<{ ars?: unknown; name?: unknown }> | null,
): AreaListEntry[] | null {
	try {
		const rows = extract(JSON.parse(readFileSync(path.join(apiDir, relativePath), "utf8")));
		if (!Array.isArray(rows)) return null;
		return rows
			.filter((r): r is { ars: string; name?: unknown } => typeof r?.ars === "string" && /^\d{12}$/.test(r.ars.trim()))
			.map((r) => ({ ars: r.ars.trim(), name: typeof r.name === "string" ? r.name : "" }));
	} catch {
		return null;
	}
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
