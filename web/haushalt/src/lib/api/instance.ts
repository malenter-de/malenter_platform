// Single instance-files loader (filesystem & env boundary inside src/lib/api/).
// Locates and reads `instance.toml` (and its sibling `topics.toml`) for the
// active municipality from:
// 1. HAUSHALT_INSTANCE_FILE / HAUSHALT_TOPICS_FILE (explicit override),
// 2. sibling `instance.toml` / `topics.toml` beside HAUSHALT_API_DIR (fixtures), or
// 3. `instances/<dir>/instance.toml` matching `[area].ars`, searching upwards
//    from `cwd` and from this package's own location.
// Names no municipality statically.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import {
	type AccountingSwitchConfig,
	type AreaEnglishNames,
	type PortalConfig,
	type PortalLocalizedLinks,
	parseInstanceAccounting,
	parseInstanceAreaNamesEn,
	parseInstanceArs,
	parsePortalConfig,
} from "../instance-config.ts";
import { resolveApiDir } from "./client.ts";
import { readOptionalSingleBudgetArsSync, resolveOptionalApiDir } from "./frozen.ts";

export type { AccountingSwitchConfig, AreaEnglishNames, PortalConfig, PortalLocalizedLinks };

export interface LoadInstanceOptions {
	cwd?: string;
	searchModuleDir?: boolean;
	warn?: (message: string) => void;
}

export interface LoadPortalOptions {
	ars?: string;
	cwd?: string;
	searchModuleDir?: boolean;
}

export interface LoadedInstanceText {
	filePath: string;
	cacheKey: string;
	raw: string;
}

function findInstancesDirFromSync(startDir: string): string | null {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, "instances");
		try {
			if (statSync(candidate).isDirectory()) return candidate;
		} catch {
			// continue walking up
		}
		const parent = path.dirname(dir);
		if (parent === dir) break;
		dir = parent;
	}
	return null;
}

function findInstancesDirSync(opts: { cwd?: string; searchModuleDir?: boolean }): string | null {
	const fromCwd = findInstancesDirFromSync(opts.cwd ?? process.cwd());
	if (fromCwd) return fromCwd;
	if (opts.searchModuleDir !== false) {
		try {
			const moduleDir = path.dirname(fileURLToPath(import.meta.url));
			const fromModule = findInstancesDirFromSync(moduleDir);
			if (fromModule) return fromModule;
		} catch {
			// fall through
		}
	}
	return null;
}

async function findInstancesDirFrom(startDir: string): Promise<string | null> {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, "instances");
		try {
			const info = await stat(candidate);
			if (info.isDirectory()) return candidate;
		} catch {
			// continue walking up
		}
		const parent = path.dirname(dir);
		if (parent === dir) break;
		dir = parent;
	}
	return null;
}

async function findInstancesDir(opts: LoadInstanceOptions): Promise<string | null> {
	const fromCwd = await findInstancesDirFrom(opts.cwd ?? process.cwd());
	if (fromCwd) return fromCwd;
	if (opts.searchModuleDir !== false) {
		try {
			const moduleDir = path.dirname(fileURLToPath(import.meta.url));
			const fromModule = await findInstancesDirFrom(moduleDir);
			if (fromModule) return fromModule;
		} catch {
			// fall through
		}
	}
	return null;
}

const warnedMissingInstances = new Set<string>();

function emitInstanceWarning(opts: LoadInstanceOptions, warnKey: string, msg: string): void {
	if (opts.warn) {
		opts.warn(msg);
		return;
	}
	if (!warnedMissingInstances.has(warnKey)) {
		warnedMissingInstances.add(warnKey);
		console.warn(msg);
	}
}

async function findMatchingInstanceDirIn(instancesDir: string, ars: string): Promise<string | null> {
	let entries: { name: string; isDirectory(): boolean }[];
	try {
		entries = await readdir(instancesDir, { withFileTypes: true });
	} catch {
		return null;
	}
	for (const entry of entries) {
		if (!entry.isDirectory()) continue;
		const instDir = path.join(instancesDir, entry.name);
		const instPath = path.join(instDir, "instance.toml");
		try {
			const raw = await readFile(instPath, "utf8");
			if (parseInstanceArs(raw) === ars) return instDir;
		} catch {
			// skip incomplete instance directories
		}
	}
	return null;
}

async function resolveInstanceFilePath(ars: string, opts: LoadInstanceOptions): Promise<string | null> {
	const explicit = process.env.HAUSHALT_INSTANCE_FILE?.trim();
	if (explicit) {
		return path.resolve(explicit);
	}

	// 1. Check sibling `instance.toml` beside HAUSHALT_API_DIR (self-contained test fixtures),
	// verifying that its `[area].ars` matches the municipality being built.
	let siblingPath: string | null = null;
	try {
		const apiDir = resolveApiDir();
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		const info = await stat(besideApi);
		if (info.isFile()) siblingPath = besideApi;
	} catch {
		// fall through to instances/ lookup
	}
	let warnedSiblingMismatch = false;
	if (siblingPath) {
		const raw = await readFile(siblingPath, "utf8");
		const fileArs = parseInstanceArs(raw);
		if (fileArs === ars) return siblingPath;
		emitInstanceWarning(
			opts,
			`sibling-mismatch|${ars}|${siblingPath}|${fileArs ?? "missing"}`,
			`loadAreaEnglishNames(${ars}): refusing sibling "${siblingPath}" whose [area].ars is ${fileArs ? `"${fileArs}"` : "missing"} (expected "${ars}").`,
		);
		warnedSiblingMismatch = true;
	}

	// 2. Match `instances/<dir>/instance.toml` by `[area].ars`.
	const instancesDir = await findInstancesDir(opts);
	if (!instancesDir) {
		if (!warnedSiblingMismatch) {
			const cwd = opts.cwd ?? process.cwd();
			emitInstanceWarning(
				opts,
				`missing|${ars}|${cwd}`,
				`loadAreaEnglishNames(${ars}): could not locate an instances/ directory above "${cwd}"` +
					` — set HAUSHALT_INSTANCE_FILE or place instance.toml beside HAUSHALT_API_DIR so English area names are not silently omitted.`,
			);
		}
		return null;
	}
	const matchedDir = await findMatchingInstanceDirIn(instancesDir, ars);
	if (matchedDir) return path.join(matchedDir, "instance.toml");

	if (!warnedSiblingMismatch) {
		emitInstanceWarning(
			opts,
			`unmatched|${ars}|${instancesDir}`,
			`loadAreaEnglishNames(${ars}): no instance.toml under "${instancesDir}" matched [area].ars = "${ars}"` +
				` — set HAUSHALT_INSTANCE_FILE or check [area].ars so English area names are not silently omitted.`,
		);
	}
	return null;
}

/**
 * Locate and read the active municipality's `topics.toml` through the single
 * instance-file resolver. Returns `null` when no topics file is configured.
 */
export async function readInstanceTopicsFile(
	ars: string,
	opts: LoadInstanceOptions = {},
): Promise<LoadedInstanceText | null> {
	const explicit = process.env.HAUSHALT_TOPICS_FILE?.trim();
	let filePath: string | null = null;
	if (explicit) {
		filePath = path.resolve(explicit);
	} else {
		// 1. Sibling `topics.toml` beside HAUSHALT_API_DIR (self-contained fixtures).
		try {
			const apiDir = resolveApiDir();
			const besideApi = path.join(path.dirname(apiDir), "topics.toml");
			const info = await stat(besideApi);
			if (info.isFile()) filePath = besideApi;
		} catch {
			// fall through to instances/ lookup
		}

		// 2. Match `instances/<dir>/instance.toml` by `[area].ars` and read its sibling `topics.toml`.
		if (!filePath) {
			const instancesDir = await findInstancesDir(opts);
			if (!instancesDir) {
				const cwd = opts.cwd ?? process.cwd();
				emitInstanceWarning(
					opts,
					`topics-missing|${ars}|${cwd}`,
					`loadTopics(${ars}): could not locate an instances/ directory above "${cwd}"` +
						` — set HAUSHALT_TOPICS_FILE or place topics.toml beside HAUSHALT_API_DIR so curated topics are not silently omitted.`,
				);
				return null;
			}
			const matchedDir = await findMatchingInstanceDirIn(instancesDir, ars);
			if (!matchedDir) {
				emitInstanceWarning(
					opts,
					`topics-unmatched|${ars}|${instancesDir}`,
					`loadTopics(${ars}): no instance.toml under "${instancesDir}" matched [area].ars = "${ars}"` +
						` — set HAUSHALT_TOPICS_FILE or check [area].ars so curated topics are not silently omitted.`,
				);
				return null;
			}
			const candidate = path.join(matchedDir, "topics.toml");
			try {
				const info = await stat(candidate);
				if (info.isFile()) filePath = candidate;
			} catch {
				return null;
			}
		}
	}

	if (!filePath) return null;
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(filePath);
	} catch (error) {
		if (explicit) {
			throw new Error(`HAUSHALT_TOPICS_FILE="${filePath}" could not be read.`, { cause: error });
		}
		return null;
	}
	const raw = await readFile(filePath, "utf8");
	return {
		filePath,
		cacheKey: `${filePath}|${info.mtimeMs}|${info.size}`,
		raw,
	};
}

let cachedKey: string | null = null;
let cachedAreasEn: Record<string, string> = {};

/**
 * Load optional English names for the top-level product areas from the active
 * instance's `instance.toml` (`[framework.areas_en]`). Returns `{}` when none
 * are configured.
 */
export async function loadAreaEnglishNames(
	ars: string,
	opts: LoadInstanceOptions = {},
): Promise<Record<string, string>> {
	const filePath = await resolveInstanceFilePath(ars, opts);
	if (!filePath) return {};
	const explicit = Boolean(process.env.HAUSHALT_INSTANCE_FILE?.trim());
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(filePath);
	} catch (error) {
		if (explicit) {
			throw new Error(`HAUSHALT_INSTANCE_FILE="${filePath}" could not be read.`, { cause: error });
		}
		return {};
	}
	const cacheKey = `${ars}|${filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedKey === cacheKey) {
		return cachedAreasEn;
	}
	const raw = await readFile(filePath, "utf8");
	if (explicit) {
		const fileArs = parseInstanceArs(raw);
		if (fileArs !== ars) {
			throw new Error(
				`HAUSHALT_INSTANCE_FILE="${filePath}" has [area].ars=${fileArs ? `"${fileArs}"` : "missing"}, expected "${ars}".`,
			);
		}
	}
	const parsed = parseInstanceAreaNamesEn(raw);
	cachedKey = cacheKey;
	cachedAreasEn = parsed;
	return parsed;
}

let cachedAccountingKey: string | null = null;
let cachedAccountingValue: AccountingSwitchConfig | null = null;

/**
 * Load optional `[accounting]` switchover metadata (Kameralistik -> Doppik)
 * from the active municipality's `instance.toml`. Returns `null` when absent.
 */
export async function loadAccountingSwitch(
	ars: string,
	opts: LoadInstanceOptions = {},
): Promise<AccountingSwitchConfig | null> {
	const filePath = await resolveInstanceFilePath(ars, opts);
	if (!filePath) return null;
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(filePath);
	} catch {
		return null;
	}
	const cacheKey = `${ars}|${filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedAccountingKey === cacheKey) {
		return cachedAccountingValue;
	}
	const raw = await readFile(filePath, "utf8");
	const parsed = parseInstanceAccounting(raw);
	cachedAccountingKey = cacheKey;
	cachedAccountingValue = parsed;
	return parsed;
}

function resolvePortalInstancePathSync(opts: LoadPortalOptions): string {
	const explicit = process.env.HAUSHALT_INSTANCE_FILE?.trim();
	if (explicit) {
		return path.resolve(explicit);
	}

	const apiDir = resolveOptionalApiDir("HAUSHALT_API_DIR");
	const activeArs =
		opts.ars?.trim() || process.env.HAUSHALT_ARS?.trim() || (apiDir ? readOptionalSingleBudgetArsSync(apiDir) : null);

	// 1. Check sibling `instance.toml` beside HAUSHALT_API_DIR (self-contained fixtures).
	if (apiDir) {
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		try {
			if (statSync(besideApi).isFile()) {
				if (!activeArs) return besideApi;
				const siblingRaw = readFileSync(besideApi, "utf8");
				if (parseInstanceArs(siblingRaw) === activeArs) return besideApi;
			}
		} catch {
			// fall through to instances/ lookup
		}
	}

	// 2. Search `instances/<dir>/instance.toml`, matching `[area].ars` when known
	//    or selecting the sole configured instance when no ARS-matched file exists.
	const instancesDir = findInstancesDirSync(opts);
	if (!instancesDir) {
		throw new Error(
			"Could not locate an instances/ directory for [portal] configuration — set HAUSHALT_INSTANCE_FILE to an instance.toml with a complete [portal] section.",
		);
	}

	const candidates: { filePath: string; ars: string | null }[] = [];
	for (const entry of readdirSync(instancesDir, { withFileTypes: true })) {
		if (!entry.isDirectory()) continue;
		const instPath = path.join(instancesDir, entry.name, "instance.toml");
		try {
			if (!statSync(instPath).isFile()) continue;
			const raw = readFileSync(instPath, "utf8");
			const ars = parseInstanceArs(raw);
			candidates.push({ filePath: instPath, ars });
		} catch {
			// skip incomplete instance directories
		}
	}

	if (activeArs) {
		const matched = candidates.find((c) => c.ars === activeArs);
		if (matched) return matched.filePath;
	}
	if (candidates.length === 1) {
		return candidates[0].filePath;
	}
	throw new Error(
		`Could not uniquely resolve instance.toml under "${instancesDir}" for [portal] configuration (${candidates.length} candidate(s)) — set HAUSHALT_INSTANCE_FILE or HAUSHALT_ARS.`,
	);
}

let cachedPortalKey: string | null = null;
let cachedPortalValue: PortalConfig | null = null;

/**
 * Synchronously load and validate the portal's `[portal]` configuration from
 * the active `instance.toml`. Throws with the missing field's name if any
 * required `[portal]` entry is absent or invalid.
 */
export function loadPortalConfigSync(opts: LoadPortalOptions = {}): PortalConfig {
	const filePath = resolvePortalInstancePathSync(opts);
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(filePath);
	} catch (error) {
		throw new Error(`Could not read instance.toml at "${filePath}" for [portal] configuration.`, { cause: error });
	}
	const cacheKey = `${filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedPortalKey === cacheKey && cachedPortalValue !== null) {
		return cachedPortalValue;
	}
	const raw = readFileSync(filePath, "utf8");
	const parsed = parsePortalConfig(raw, filePath);
	cachedPortalKey = cacheKey;
	cachedPortalValue = parsed;
	return parsed;
}
