// Instance topic catalogue loader (filesystem & env boundary inside src/lib/api/).
// Reads curated everyday topics from:
// 1. HAUSHALT_TOPICS_FILE (when explicitly set, e.g. in tests or custom builds),
// 2. `topics.toml` beside HAUSHALT_API_DIR (for self-contained fixture directories), or
// 3. the matching `instances/<dir>/topics.toml` whose sibling `instance.toml`
//    carries `[area].ars == ars`.
// Names no municipality statically.

import { readdir, readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { extractInstanceArs, parseTopicsToml, type TopicConfig } from "../topics-toml.ts";
import { resolveApiDir } from "./client.ts";

export type { TopicConfig };

async function findInstancesDir(): Promise<string | null> {
	let dir = process.cwd();
	for (let depth = 0; depth < 6; depth++) {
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

async function resolveTopicsFilePath(ars: string): Promise<string | null> {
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
	const instancesDir = await findInstancesDir();
	if (!instancesDir) return null;
	let entries: { name: string; isDirectory(): boolean }[];
	try {
		entries = await readdir(instancesDir, { withFileTypes: true });
	} catch {
		return null;
	}
	for (const entry of entries) {
		if (!entry.isDirectory()) continue;
		const instDir = path.join(instancesDir, entry.name);
		try {
			const instRaw = await readFile(path.join(instDir, "instance.toml"), "utf8");
			if (extractInstanceArs(instRaw) !== ars) continue;
			const topicsPath = path.join(instDir, "topics.toml");
			const info = await stat(topicsPath);
			if (info.isFile()) return topicsPath;
		} catch {
			// skip incomplete instance directories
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
export async function loadTopics(ars: string): Promise<TopicConfig[]> {
	const filePath = await resolveTopicsFilePath(ars);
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
