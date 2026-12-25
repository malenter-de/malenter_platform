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

function readSingleElectionArsSync(apiDir: string): string | null {
	try {
		const raw = readFileSync(path.join(apiDir, "v1/elections.json"), "utf8");
		const parsed = JSON.parse(raw) as { areas?: Array<{ ars?: unknown }> };
		if (!Array.isArray(parsed.areas) || parsed.areas.length !== 1) return null;
		const ars = parsed.areas[0]?.ars;
		return typeof ars === "string" && ARS_PATTERN.test(ars.trim()) ? ars.trim() : null;
	} catch {
		return null;
	}
}

function findInstancesDirFromSync(startDir: string): string | null {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, "instances");
		try {
			if (statSync(candidate).isDirectory()) return candidate;
		} catch {
			// keep walking upwards
		}
		const parent = path.dirname(dir);
		if (parent === dir) break;
		dir = parent;
	}
	return null;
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
		try {
			if (statSync(besideApi).isFile()) {
				const raw = readFileSync(besideApi, "utf8");
				if (!ars || parseInstanceArs(raw) === ars) return besideApi;
			}
		} catch {
			// no sibling instance.toml
		}
	}

	const here = path.dirname(fileURLToPath(import.meta.url));
	const instancesDir = findInstancesDirFromSync(process.cwd()) ?? findInstancesDirFromSync(here);
	if (!instancesDir) return null;

	const candidates: Array<{ filePath: string; ars: string | null }> = [];
	for (const entry of readdirSync(instancesDir, { withFileTypes: true })) {
		if (!entry.isDirectory()) continue;
		const instPath = path.join(instancesDir, entry.name, "instance.toml");
		try {
			if (!statSync(instPath).isFile()) continue;
			candidates.push({ filePath: instPath, ars: parseInstanceArs(readFileSync(instPath, "utf8")) });
		} catch {
			// skip unreadable entry
		}
	}

	if (ars) {
		return candidates.find((c) => c.ars === ars)?.filePath ?? null;
	}
	return candidates.length === 1 ? candidates[0].filePath : null;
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
export function urlHost(url: string): string {
	try {
		return new URL(url).hostname || url;
	} catch {
		return url;
	}
}
