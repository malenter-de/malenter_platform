// Instance portal-configuration loader for web/wahlen.
// Locates instance.toml via WAHLEN_INSTANCE_FILE, sibling beside WAHLEN_API_DIR,
// or instances/<dir>/instance.toml matching the active municipality's ARS.
// Reuses parsePortalConfig and parseInstanceArs via src/shared/instance-config.ts.

import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { resolveOptionalApiDir } from "../shared/frozen.ts";
import { type PortalConfig, parseInstanceArs, parsePortalConfig } from "../shared/instance-config.ts";

export type { PortalConfig };

const ARS_PATTERN = /^[0-9]{12}$/;

function isFile(filePath: string): boolean {
	try {
		return statSync(filePath).isFile();
	} catch {
		return false;
	}
}

function isDir(dirPath: string): boolean {
	try {
		return statSync(dirPath).isDirectory();
	} catch {
		return false;
	}
}

function readSingleElectionArsSync(apiDir: string): string | null {
	const indexFile = path.join(apiDir, "v1/elections.json");
	if (!isFile(indexFile)) return null;
	try {
		const parsed = JSON.parse(readFileSync(indexFile, "utf8")) as { areas?: Array<{ ars?: unknown }> };
		if (!Array.isArray(parsed.areas) || parsed.areas.length !== 1) return null;
		const ars = parsed.areas[0]?.ars;
		return typeof ars === "string" && ARS_PATTERN.test(ars.trim()) ? ars.trim() : null;
	} catch {
		return null;
	}
}

function locateInstancesDir(startDir: string): string | null {
	for (let cur = path.resolve(startDir); ; cur = path.dirname(cur)) {
		const hit = path.join(cur, "instances");
		if (isDir(hit)) return hit;
		if (path.dirname(cur) === cur) return null;
	}
}

function resolveInstanceFileSync(ars: string | null): string | null {
	const explicit = process.env.WAHLEN_INSTANCE_FILE?.trim();
	if (explicit) {
		const filePath = path.resolve(explicit);
		const raw = readFileSync(filePath, "utf8");
		if (ars && parseInstanceArs(raw) !== ars) {
			throw new Error(`WAHLEN_INSTANCE_FILE="${filePath}" does not match [area].ars="${ars}".`);
		}
		return filePath;
	}

	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	if (apiDir) {
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		if (isFile(besideApi)) {
			const raw = readFileSync(besideApi, "utf8");
			if (!ars || parseInstanceArs(raw) === ars) return besideApi;
		}
	}

	const here = path.dirname(fileURLToPath(import.meta.url));
	const instancesDir = locateInstancesDir(process.cwd()) ?? locateInstancesDir(here);
	if (!instancesDir) return null;

	const matches: Array<{ filePath: string; ars: string | null }> = [];
	for (const entry of readdirSync(instancesDir, { withFileTypes: true })) {
		if (!entry.isDirectory()) continue;
		const instPath = path.join(instancesDir, entry.name, "instance.toml");
		if (!isFile(instPath)) continue;
		matches.push({ filePath: instPath, ars: parseInstanceArs(readFileSync(instPath, "utf8")) });
	}

	if (ars) return matches.find((c) => c.ars === ars)?.filePath ?? null;
	return matches.length === 1 ? matches[0].filePath : null;
}

/**
 * Load `[portal]` links and origin from the active municipality's `instance.toml`.
 * Never hardcodes a municipality domain.
 */
export function loadWahlenPortalConfigSync(): PortalConfig {
	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	const activeArs = process.env.WAHLEN_ARS?.trim() || (apiDir ? readSingleElectionArsSync(apiDir) : null);
	const filePath = resolveInstanceFileSync(activeArs);
	if (!filePath) {
		throw new Error(
			activeArs
				? `Could not locate instance.toml matching [area].ars="${activeArs}" — set WAHLEN_INSTANCE_FILE or place instance.toml beside WAHLEN_API_DIR.`
				: "Could not locate instance.toml for [portal] configuration — set WAHLEN_INSTANCE_FILE or WAHLEN_API_DIR.",
		);
	}
	const raw = readFileSync(filePath, "utf8");
	return parsePortalConfig(raw, filePath);
}

/** Hostname of an external URL for visible host disclosure in link text. */
export function urlHost(rawUrl: string): string {
	return URL.canParse(rawUrl) ? new URL(rawUrl).hostname || rawUrl : rawUrl;
}
