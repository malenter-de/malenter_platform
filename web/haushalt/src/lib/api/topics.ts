// Instance topic catalogue loader (filesystem & env boundary inside src/lib/api/).
// Reads curated everyday topics from:
// 1. HAUSHALT_TOPICS_FILE (when explicitly set, e.g. in tests or custom builds),
// 2. `topics.toml` beside HAUSHALT_API_DIR (for self-contained fixture directories), or
// 3. the matching `instances/<dir>/topics.toml` whose sibling `instance.toml`
//    carries `[area].ars == ars`, searching upwards from `cwd` and from this
//    package's own location so builds launched from another working directory
//    never silently drop topics. When `instances/` cannot be located anywhere,
//    emits an explicit warning naming `instances/` and `HAUSHALT_TOPICS_FILE`.
// Names no municipality statically.

import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import {
	type AccountingSwitchConfig,
	extractInstanceArs,
	parseInstanceAccounting,
	parseTopicsToml,
	type TopicConfig,
} from "../topics-toml.ts";
import { resolveApiDir } from "./client.ts";

export type { AccountingSwitchConfig, TopicConfig };

export interface LoadTopicsOptions {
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

async function findInstancesDir(opts: LoadTopicsOptions): Promise<string | null> {
	const fromCwd = await findInstancesDirFrom(opts.cwd ?? process.cwd());
	if (fromCwd) return fromCwd;
	if (opts.searchModuleDir !== false) {
		try {
			const moduleDir = path.dirname(fileURLToPath(import.meta.url));
			const fromModule = await findInstancesDirFrom(moduleDir);
			if (fromModule) return fromModule;
		} catch {
			// fall through to missing-instances warning
		}
	}
	return null;
}

const warnedMissingInstances = new Set<string>();

async function resolveTopicsFilePath(ars: string, opts: LoadTopicsOptions): Promise<string | null> {
	const explicit = process.env.HAUSHALT_TOPICS_FILE?.trim();
	if (explicit) {
		return path.resolve(explicit);
	}

	// 1. Check sibling `topics.toml` beside HAUSHALT_API_DIR (self-contained test fixtures).
	try {
		const apiDir = resolveApiDir();
		const besideApi = path.join(path.dirname(apiDir), "topics.toml");
		const info = await stat(besideApi);
		if (info.isFile()) return besideApi;
	} catch {
		// fall through to instances/ lookup
	}

	// 2. Match `instances/<dir>/instance.toml` by `[area].ars` and read its sibling `topics.toml`.
	const instancesDir = await findInstancesDir(opts);
	if (!instancesDir) {
		const cwd = opts.cwd ?? process.cwd();
		const msg =
			`loadTopics(${ars}): could not locate an instances/ directory above "${cwd}"` +
			` — set HAUSHALT_TOPICS_FILE or place topics.toml beside HAUSHALT_API_DIR so curated topics are not silently omitted.`;
		if (opts.warn) {
			opts.warn(msg);
		} else {
			const warnKey = `${ars}|${cwd}`;
			if (!warnedMissingInstances.has(warnKey)) {
				warnedMissingInstances.add(warnKey);
				console.warn(msg);
			}
		}
		return null;
	}
	let entries: { name: string; isDirectory(): boolean }[];
	try {
		entries = await readdir(instancesDir, { withFileTypes: true });
	} catch {
		return null;
	}
	let matchedInstance = false;
	for (const entry of entries) {
		if (!entry.isDirectory()) continue;
		const instDir = path.join(instancesDir, entry.name);
		try {
			const instRaw = await readFile(path.join(instDir, "instance.toml"), "utf8");
			if (extractInstanceArs(instRaw) !== ars) continue;
			matchedInstance = true;
			const topicsPath = path.join(instDir, "topics.toml");
			const info = await stat(topicsPath);
			if (info.isFile()) return topicsPath;
		} catch {
			// skip incomplete instance directories
		}
	}
	if (!matchedInstance) {
		const msg =
			`loadTopics(${ars}): no instance.toml under "${instancesDir}" matched [area].ars = "${ars}"` +
			` — set HAUSHALT_TOPICS_FILE or check [area].ars so curated topics are not silently omitted.`;
		if (opts.warn) {
			opts.warn(msg);
		} else {
			const warnKey = `unmatched|${ars}|${instancesDir}`;
			if (!warnedMissingInstances.has(warnKey)) {
				warnedMissingInstances.add(warnKey);
				console.warn(msg);
			}
		}
	}
	return null;
}

let cachedTopicsKey: string | null = null;
let cachedTopicsValue: TopicConfig[] = [];

/**
 * Load the curated topic catalogue for the active municipality ARS.
 * Returns an empty array when no `topics.toml` is configured for this instance.
 */
export async function loadTopics(ars: string, opts: LoadTopicsOptions = {}): Promise<TopicConfig[]> {
	const filePath = await resolveTopicsFilePath(ars, opts);
	if (!filePath) return [];
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(filePath);
	} catch (error) {
		if (process.env.HAUSHALT_TOPICS_FILE?.trim()) {
			throw new Error(`HAUSHALT_TOPICS_FILE="${filePath}" could not be read.`, { cause: error });
		}
		return [];
	}
	const cacheKey = `${filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedTopicsKey === cacheKey) {
		return cachedTopicsValue;
	}
	const raw = await readFile(filePath, "utf8");
	const parsed = parseTopicsToml(raw);
	cachedTopicsKey = cacheKey;
	cachedTopicsValue = parsed;
	return parsed;
}

async function resolveInstanceFilePath(ars: string, opts: LoadTopicsOptions): Promise<string | null> {
	const explicit = process.env.HAUSHALT_INSTANCE_FILE?.trim();
	if (explicit) {
		return path.resolve(explicit);
	}

	// 1. Check sibling `instance.toml` beside HAUSHALT_API_DIR (self-contained test fixtures).
	try {
		const apiDir = resolveApiDir();
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		const info = await stat(besideApi);
		if (info.isFile()) return besideApi;
	} catch {
		// fall through to instances/ lookup
	}

	// 2. Match `instances/<dir>/instance.toml` by `[area].ars`.
	const instancesDir = await findInstancesDir(opts);
	if (!instancesDir) return null;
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
			const instRaw = await readFile(instPath, "utf8");
			if (extractInstanceArs(instRaw) === ars) return instPath;
		} catch {
			// skip incomplete instance directories
		}
	}
	return null;
}

let cachedAccountingKey: string | null = null;
let cachedAccountingValue: AccountingSwitchConfig | null = null;

/**
 * Load optional `[accounting]` switchover metadata (Kameralistik -> Doppik)
 * from the active municipality's `instance.toml`. Returns `null` when absent.
 */
export async function loadAccountingSwitch(
	ars: string,
	opts: LoadTopicsOptions = {},
): Promise<AccountingSwitchConfig | null> {
	const filePath = await resolveInstanceFilePath(ars, opts);
	if (!filePath) return null;
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(filePath);
	} catch {
		return null;
	}
	const cacheKey = `${filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedAccountingKey === cacheKey) {
		return cachedAccountingValue;
	}
	const raw = await readFile(filePath, "utf8");
	const parsed = parseInstanceAccounting(raw);
	cachedAccountingKey = cacheKey;
	cachedAccountingValue = parsed;
	return parsed;
}
