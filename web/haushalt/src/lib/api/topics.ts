// Instance topic catalogue loader.
// Delegates instance directory discovery and `topics.toml` reading to the
// single instance-files module (`./instance.ts`), then parses the TOML with
// `../topics-toml.ts`. Names no municipality statically.

import { parseTopicsToml, type TopicConfig } from "../topics-toml.ts";
import { type LoadInstanceOptions, readInstanceTopicsFile } from "./instance.ts";

export type { TopicConfig };

export type LoadTopicsOptions = LoadInstanceOptions;

let cachedTopicsKey: string | null = null;
let cachedTopicsValue: TopicConfig[] = [];

/**
 * Load the curated topic catalogue for the active municipality ARS.
 * Returns an empty array when no `topics.toml` is configured for this instance.
 */
export async function loadTopics(ars: string, opts: LoadTopicsOptions = {}): Promise<TopicConfig[]> {
	const loaded = await readInstanceTopicsFile(ars, opts);
	if (!loaded) return [];
	if (cachedTopicsKey === loaded.cacheKey) {
		return cachedTopicsValue;
	}
	const parsed = parseTopicsToml(loaded.raw);
	cachedTopicsKey = loaded.cacheKey;
	cachedTopicsValue = parsed;
	return parsed;
}
