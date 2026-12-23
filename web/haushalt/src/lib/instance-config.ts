// Pure TOML 1.0 parser for instance configuration fields read by the portal
// (`[area].ars`, `[portal]` addresses and project name, optional
// `[framework.areas_en]` English names for top-level municipal product areas,
// and optional `[accounting]` switchover metadata). Touches no filesystem or
// environment.

import { parse as parseToml } from "smol-toml";
import type { NodeKind } from "./api/index.ts";

export type AreaEnglishNames = Readonly<Record<string, string>>;

const AREA_CODE_RE = /^[1-9][0-9]*$/;
const AREA_ID_RE = /^area-([1-9][0-9]*)$/;

/** Extract `[area].ars` from an `instance.toml` document. */
export function parseInstanceArs(raw: string): string | null {
	const doc = parseToml(raw);
	const area = doc.area;
	if (typeof area !== "object" || area === null || Array.isArray(area)) {
		return null;
	}
	const ars = (area as Record<string, unknown>).ars;
	return typeof ars === "string" && ars.trim() ? ars.trim() : null;
}

/**
 * Parse optional `[framework.areas_en]` table from an `instance.toml` document.
 * Returns a map from product area code (e.g. `"1"`..`"6"`) to its English name.
 */
export function parseInstanceAreaNamesEn(raw: string): Record<string, string> {
	const doc = parseToml(raw);
	const framework = doc.framework;
	if (framework === undefined) return {};
	if (typeof framework !== "object" || framework === null || Array.isArray(framework)) {
		throw new Error('Expected "[framework]" in instance.toml to be a table.');
	}
	const rawAreas = (framework as Record<string, unknown>).areas_en;
	if (rawAreas === undefined) return {};
	if (typeof rawAreas !== "object" || rawAreas === null || Array.isArray(rawAreas)) {
		throw new Error('Expected "[framework.areas_en]" in instance.toml to be a table.');
	}
	const out: Record<string, string> = {};
	for (const [key, value] of Object.entries(rawAreas as Record<string, unknown>)) {
		const code = key.trim();
		if (!AREA_CODE_RE.test(code)) {
			throw new Error(`Invalid area code "${key}" in [framework.areas_en] of instance.toml.`);
		}
		if (typeof value !== "string" || !value.trim()) {
			throw new Error(`Expected non-empty English name for area "${code}" in [framework.areas_en] of instance.toml.`);
		}
		out[code] = value.trim();
	}
	return out;
}

/**
 * Resolve the configured English name for a top-level product area (`kind === "area"`).
 * Matches `node.code` first, falling back to `area-<code >` in `node.id` for `NodeRef`s
 * that omit `code`. Returns null for every non-area node or unconfigured code.
 */
export function resolveAreaEnglishName(
	node: { id?: string; kind: NodeKind; code?: string | null },
	areasEn?: AreaEnglishNames | null,
): string | null {
	if (node.kind !== "area" || !areasEn) return null;
	const code = node.code?.trim() || (node.id ? (AREA_ID_RE.exec(node.id)?.[1] ?? null) : null);
	if (!code) return null;
	const translated = areasEn[code]?.trim();
	return translated ? translated : null;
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

export interface PortalLocalizedLinks {
	readonly de: string;
	readonly en: string;
}

export interface PortalConfig {
	/** Portal's own public origin/address (no trailing slash), e.g. `https://budget.example.org`. */
	readonly site: string;
	/** Display name of the project shown beside the project link in the footer. */
	readonly projectName: string;
	/** Public source code repository URL. */
	readonly sourceCode: string;
	readonly project: PortalLocalizedLinks;
	readonly imprint: PortalLocalizedLinks;
	readonly privacy: PortalLocalizedLinks;
	readonly accessibility: PortalLocalizedLinks;
	readonly feedback: PortalLocalizedLinks;
}

function requirePortalString(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string {
	const value = table[key];
	if (typeof value !== "string" || !value.trim()) {
		throw new Error(`${sourceLabel}: missing required [portal] entry "${fieldPath}".`);
	}
	return value.trim();
}

function requirePortalUrl(table: Record<string, unknown>, key: string, fieldPath: string, sourceLabel: string): string {
	const value = requirePortalString(table, key, fieldPath, sourceLabel);
	let parsed: URL;
	try {
		parsed = new URL(value);
	} catch {
		throw new Error(`${sourceLabel}: invalid URL for [portal] entry "${fieldPath}" (${JSON.stringify(value)}).`);
	}
	if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
		throw new Error(`${sourceLabel}: [portal] entry "${fieldPath}" must use http:// or https://.`);
	}
	return value;
}

function requirePortalLocalizedUrls(
	portal: Record<string, unknown>,
	key: string,
	sourceLabel: string,
): PortalLocalizedLinks {
	const sub = portal[key];
	if (typeof sub !== "object" || sub === null || Array.isArray(sub)) {
		throw new Error(`${sourceLabel}: missing required [portal] entry "portal.${key}".`);
	}
	const rec = sub as Record<string, unknown>;
	return {
		de: requirePortalUrl(rec, "de", `portal.${key}.de`, sourceLabel),
		en: requirePortalUrl(rec, "en", `portal.${key}.en`, sourceLabel),
	};
}

/**
 * Parse and strictly validate the `[portal]` section of an `instance.toml` file.
 * Any missing or malformed entry throws an Error naming the exact field path
 * so the portal build stops loudly.
 */
export function parsePortalConfig(raw: string, sourceLabel = "instance.toml"): PortalConfig {
	const doc = parseToml(raw);
	const portal = doc.portal;
	if (typeof portal !== "object" || portal === null || Array.isArray(portal)) {
		throw new Error(`${sourceLabel}: missing required [portal] table.`);
	}
	const rec = portal as Record<string, unknown>;
	const rawSite = requirePortalUrl(rec, "site", "portal.site", sourceLabel);
	return {
		site: rawSite.replace(/\/+$/, ""),
		projectName: requirePortalString(rec, "project_name", "portal.project_name", sourceLabel),
		sourceCode: requirePortalUrl(rec, "source_code", "portal.source_code", sourceLabel),
		project: requirePortalLocalizedUrls(rec, "project", sourceLabel),
		imprint: requirePortalLocalizedUrls(rec, "imprint", sourceLabel),
		privacy: requirePortalLocalizedUrls(rec, "privacy", sourceLabel),
		accessibility: requirePortalLocalizedUrls(rec, "accessibility", sourceLabel),
		feedback: requirePortalLocalizedUrls(rec, "feedback", sourceLabel),
	};
}
