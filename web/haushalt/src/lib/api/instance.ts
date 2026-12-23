// Instance configuration loader (filesystem & env boundary inside src/lib/api/).
// Reads optional `[framework.areas_en]` English product-area names from:
// 1. HAUSHALT_INSTANCE_FILE (when explicitly set, e.g. in tests or custom builds),
// 2. `instance.toml` beside HAUSHALT_API_DIR (self-contained fixture directories), or
// 3. the matching `instances/<dir>/instance.toml` whose `[area].ars == ars`,
//    searching upwards from `cwd` and from this package's own location.
// Names no municipality statically.

import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import {
	type AccountingSwitchConfig,
	type AreaEnglishNames,
	parseInstanceAccounting,
	parseInstanceAreaNamesEn,
	parseInstanceArs,
} from "../instance-config.ts";
import { resolveApiDir } from "./client.ts";

export type { AccountingSwitchConfig, AreaEnglishNames };

export interface LoadInstanceOptions {
	cwd?: string;
	searchModuleDir?: boolean;
	warn?: (message: string) => void;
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
	let entries: { name: string; isDirectory(): boolean }[];
	try {
		entries = await readdir(instancesDir, { withFileTypes: true });
	} catch {
		return null;
	}
	for (const entry of entries) {
		if (!entry.isDirectory()) continue;
		const instPath = path.join(instancesDir, entry.name, "instance.toml");
		try {
			const raw = await readFile(instPath, "utf8");
			if (parseInstanceArs(raw) === ars) return instPath;
		} catch {
			// skip incomplete instance directories
		}
	}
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
