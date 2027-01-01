// Shared frozen read-API mechanics for static portals.
// Centralises ARS validation, environment-directory resolution, JSON reading
// and single-area ARS detection shared across multiple portals.

import { readFileSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";

const ARS_PATTERN = /^[0-9]{12}$/;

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

/**
 * Synchronously read a JSON file under `apiDir` and return its sole 12-digit
 * ARS when exactly one area entry is present; otherwise null.
 */
export function readOptionalSingleArsSync(
	apiDir: string,
	relativePath: string,
	extract: (parsed: unknown) => Array<{ ars?: unknown; name?: unknown }> | null,
): string | null {
	try {
		const raw = readFileSync(path.join(apiDir, relativePath), "utf8");
		const parsed = JSON.parse(raw) as unknown;
		const rows = extract(parsed);
		if (!Array.isArray(rows)) return null;
		const valid: string[] = [];
		for (const entry of rows) {
			const ars = entry?.ars;
			if (typeof ars === "string" && ARS_PATTERN.test(ars.trim())) {
				valid.push(ars.trim());
			}
		}
		return valid.length === 1 ? valid[0] : null;
	} catch {
		return null;
	}
}
