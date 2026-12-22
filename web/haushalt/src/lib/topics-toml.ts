// Pure TOML 1.0 schema validator for curated everyday topics (`topics.toml`)
// and `[area].ars` extraction from `instance.toml`, backed by `smol-toml`.
// Performs no filesystem or environment access so it stays outside `src/lib/api/`.

import { parse as parseToml } from "smol-toml";

export type TopicMeasure = "expenses" | "income" | "interest";

export interface TopicConfig {
	id: string;
	nameDe: string;
	nameEn: string;
	descriptionDe: string;
	descriptionEn: string;
	measure: TopicMeasure;
	synonymsDe: string[];
	synonymsEn: string[];
	codes: string[];
	unitNames: string[];
	/** Optional account numbers or case-insensitive label patterns for breaking down matched units into printed account lines. */
	items?: string[];
	/** When true alongside `items`, unmatched reported account lines for the same measure are grouped into one "Sonstige" / "Other" entry. */
	itemsGroupRest?: boolean;
	/** Whether the topic is eligible for the start-page "Häufig gesucht" / "Frequently searched" row (defaults to true; capped at 8). */
	featured?: boolean;
}

function asString(value: unknown, field: string, topicId: string): string {
	if (value === undefined) return "";
	if (typeof value !== "string") {
		throw new Error(`Expected string for "${field}" in topic "${topicId}".`);
	}
	return value.trim();
}

function asStringList(value: unknown, field: string, topicId: string): string[] {
	if (value === undefined) return [];
	if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
		throw new Error(`Expected array of strings for "${field}" in topic "${topicId}".`);
	}
	return (value as string[]).map((s) => s.trim()).filter(Boolean);
}

function asOptionalBoolean(value: unknown, field: string, topicId: string, fallback: boolean): boolean {
	if (value === undefined) return fallback;
	if (typeof value !== "boolean") {
		throw new Error(`Expected boolean for "${field}" in topic "${topicId}".`);
	}
	return value;
}

function asMeasure(value: unknown, topicId: string): TopicMeasure {
	if (value === undefined) return "expenses";
	if (value === "expenses" || value === "income" || value === "interest") return value;
	throw new Error(
		`Invalid measure "${String(value)}" in topic "${topicId}" (expected "expenses", "income" or "interest").`,
	);
}

/**
 * Parse a `topics.toml` file containing `[[topics]]` entries.
 */
export function parseTopicsToml(raw: string): TopicConfig[] {
	const doc = parseToml(raw);
	const rawTopics = doc.topics;
	if (rawTopics === undefined) return [];
	if (!Array.isArray(rawTopics)) {
		throw new Error('Expected "topics" to be an array of tables ([[topics]]) in topics.toml.');
	}

	const topics: TopicConfig[] = [];
	const seenIds = new Set<string>();
	for (const entry of rawTopics) {
		if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
			throw new Error("Each [[topics]] entry must be a TOML table.");
		}
		const rec = entry as Record<string, unknown>;
		const id = asString(rec.id, "id", "<unnamed>");
		if (!id || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) {
			throw new Error(`Invalid or missing topic id "${id}" in topics.toml (expected lowercase kebab-case).`);
		}
		if (seenIds.has(id)) {
			throw new Error(`Duplicate topic id "${id}" in topics.toml.`);
		}
		seenIds.add(id);

		const nameDe = asString(rec.name_de, "name_de", id);
		const nameEn = asString(rec.name_en, "name_en", id);
		if (!nameDe || !nameEn) {
			throw new Error(`Topic "${id}" in topics.toml requires both name_de and name_en.`);
		}

		const measure = asMeasure(rec.measure, id);
		const codes = asStringList(rec.codes, "codes", id);
		const unitNames = asStringList(rec.unit_names, "unit_names", id);
		const items = asStringList(rec.items, "items", id);
		const itemsGroupRest = asOptionalBoolean(rec.items_group_rest, "items_group_rest", id, false);
		const featured = asOptionalBoolean(rec.featured, "featured", id, true);
		if (measure !== "interest" && codes.length === 0 && unitNames.length === 0) {
			throw new Error(`Topic "${id}" in topics.toml must specify at least one code or unit_name.`);
		}

		topics.push({
			id,
			nameDe,
			nameEn,
			descriptionDe: asString(rec.description_de, "description_de", id),
			descriptionEn: asString(rec.description_en, "description_en", id),
			measure,
			synonymsDe: asStringList(rec.synonyms_de, "synonyms_de", id),
			synonymsEn: asStringList(rec.synonyms_en, "synonyms_en", id),
			codes,
			unitNames,
			...(items.length > 0 ? { items } : {}),
			...(itemsGroupRest ? { itemsGroupRest: true } : {}),
			...(featured === false ? { featured: false } : {}),
		});
	}
	return topics;
}

/** Extract `[area].ars` from an `instance.toml` file (supports table, dotted key and inline table forms). */
export function extractInstanceArs(raw: string): string | null {
	const doc = parseToml(raw);
	const area = doc.area;
	if (typeof area !== "object" || area === null || Array.isArray(area)) {
		return null;
	}
	const ars = (area as Record<string, unknown>).ars;
	return typeof ars === "string" && ars.trim() ? ars.trim() : null;
}

export interface AccountingSwitchConfig {
	/** ISO date (`YYYY-MM-DD`) when the municipality switched from Kameralistik to Doppik. */
	doppikSince: string;
	/** Four-digit year extracted from `doppikSince`. */
	doppikSinceYear: number;
	sourceDe: string;
	sourceEn: string;
}

/** Extract optional `[accounting]` switchover metadata from an `instance.toml` file. */
export function parseInstanceAccounting(raw: string): AccountingSwitchConfig | null {
	const doc = parseToml(raw);
	const accounting = doc.accounting;
	if (typeof accounting !== "object" || accounting === null || Array.isArray(accounting)) {
		return null;
	}
	const rec = accounting as Record<string, unknown>;
	const rawDate = rec.doppik_since;
	let doppikSince: string | null = null;
	if (typeof rawDate === "string" && /^\d{4}-\d{2}-\d{2}$/.test(rawDate.trim())) {
		doppikSince = rawDate.trim();
	} else if (rawDate instanceof Date && !Number.isNaN(rawDate.getTime())) {
		doppikSince = rawDate.toISOString().slice(0, 10);
	}
	if (!doppikSince) return null;
	const year = Number.parseInt(doppikSince.slice(0, 4), 10);
	if (!Number.isFinite(year)) return null;
	const sourceDe = typeof rec.source_de === "string" ? rec.source_de.trim() : "";
	const sourceEn = typeof rec.source_en === "string" ? rec.source_en.trim() : "";
	if (!sourceDe || !sourceEn) return null;
	return {
		doppikSince,
		doppikSinceYear: year,
		sourceDe,
		sourceEn,
	};
}
