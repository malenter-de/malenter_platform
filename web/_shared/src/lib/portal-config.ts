// Shared instance TOML parsing and file-location resolution for static portals.
// Knows no portal name and no portal-specific environment variable; callers
// pass their own env-var names and `[portals.<key>]` section key.

import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { parse as parseToml } from "smol-toml";
import type { Locale } from "../i18n/locales.ts";
import { resolveOptionalApiDir } from "./frozen.ts";

export interface PortalLocalizedLinks {
	readonly de: string;
	readonly en: string;
}

export interface PortalConfig {
	/** Portal's own public origin/address (no trailing slash), e.g. `https://portal.example.org`. */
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

export interface PortalSectionOverrides {
	readonly site: string;
	readonly feedback: PortalLocalizedLinks;
	readonly table: Record<string, unknown>;
	readonly portals: Record<string, unknown>;
}

export interface ResolvedInstance {
	readonly filePath: string;
	readonly dir: string;
	readonly explicit: boolean;
}

export interface InstanceCandidate {
	readonly dir: string;
	readonly filePath: string;
	readonly ars: string | null;
}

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

/** Extract `[area].name` from an `instance.toml` document. */
export function parseInstanceAreaName(raw: string): string | null {
	const doc = parseToml(raw);
	const area = doc.area;
	if (typeof area !== "object" || area === null || Array.isArray(area)) {
		return null;
	}
	const name = (area as Record<string, unknown>).name;
	return typeof name === "string" && name.trim() ? name.trim() : null;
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

/** Validate a required http(s) URL field in a TOML table. */
export function requireHttpUrl(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string {
	const value = table[key];
	if (typeof value !== "string" || !value.trim()) {
		throw new Error(`${sourceLabel}: missing required entry "${fieldPath}".`);
	}
	const trimmed = value.trim();
	let parsed: URL;
	try {
		parsed = new URL(trimmed);
	} catch {
		throw new Error(`${sourceLabel}: invalid URL for "${fieldPath}" (${JSON.stringify(trimmed)}).`);
	}
	if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
		throw new Error(`${sourceLabel}: "${fieldPath}" must use http:// or https://.`);
	}
	return trimmed;
}

/** Validate an optional http(s) URL field in a TOML table, stripping trailing slashes. */
export function parseOptionalHttpUrl(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string | undefined {
	if (table[key] === undefined) return undefined;
	return requireHttpUrl(table, key, fieldPath, sourceLabel).replace(/\/+$/, "");
}

/** Validate an optional `{ de, en }` localized string table. */
export function parseOptionalLocalizedText(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): Readonly<Record<Locale, string>> | undefined {
	const raw = table[key];
	if (raw === undefined) return undefined;
	if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
		throw new Error(`${sourceLabel}: "${fieldPath}" must be a table with "de" and "en" entries.`);
	}
	const rec = raw as Record<string, unknown>;
	const de = typeof rec.de === "string" ? rec.de.trim() : "";
	const en = typeof rec.en === "string" ? rec.en.trim() : "";
	if (!de || !en) {
		throw new Error(`${sourceLabel}: "${fieldPath}" must set non-empty "de" and "en" strings.`);
	}
	return { de, en };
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

/**
 * Parse and strictly validate `[portals.<sectionKey>]` (`site` and
 * `feedback.{de,en}`) from an `instance.toml` document. Returns the parsed
 * section table and outer `[portals]` table so callers can read any additional
 * portal-specific keys without re-parsing TOML.
 */
export function parsePortalSectionOverrides(
	raw: string,
	sectionKey: string,
	sourceLabel = "instance.toml",
): PortalSectionOverrides {
	const doc = parseToml(raw);
	const portals = doc.portals;
	if (typeof portals !== "object" || portals === null || Array.isArray(portals)) {
		throw new Error(`${sourceLabel}: missing required [portals.${sectionKey}] table (portal origin).`);
	}
	const portalsRec = portals as Record<string, unknown>;
	const section = portalsRec[sectionKey];
	if (typeof section !== "object" || section === null || Array.isArray(section)) {
		throw new Error(`${sourceLabel}: missing required [portals.${sectionKey}] table (portal origin).`);
	}
	const rec = section as Record<string, unknown>;
	const site = requireHttpUrl(rec, "site", `portals.${sectionKey}.site`, sourceLabel).replace(/\/+$/, "");
	const feedbackRaw = rec.feedback;
	if (typeof feedbackRaw !== "object" || feedbackRaw === null || Array.isArray(feedbackRaw)) {
		throw new Error(`${sourceLabel}: missing required [portals.${sectionKey}.feedback] table.`);
	}
	const fb = feedbackRaw as Record<string, unknown>;
	return {
		site,
		feedback: {
			de: requireHttpUrl(fb, "de", `portals.${sectionKey}.feedback.de`, sourceLabel),
			en: requireHttpUrl(fb, "en", `portals.${sectionKey}.feedback.en`, sourceLabel),
		},
		table: rec,
		portals: portalsRec,
	};
}

/** Localised root URL of a sister portal (`/` for German, `/en/` for English). */
export function localizedPortalUrl(origin: string, locale: Locale): string {
	const base = origin.replace(/\/+$/, "");
	return locale === "en" ? `${base}/en/` : `${base}/`;
}

function isFileSync(filePath: string): boolean {
	try {
		return statSync(filePath).isFile();
	} catch {
		return false;
	}
}

function isDirSync(dirPath: string): boolean {
	try {
		return statSync(dirPath).isDirectory();
	} catch {
		return false;
	}
}

/** Walk upwards from `startDir` looking for an `instances/` directory. */
export function findInstancesDirUpwards(startDir: string): string | null {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, "instances");
		if (isDirSync(candidate)) return candidate;
		const parent = path.dirname(dir);
		if (parent === dir) break;
		dir = parent;
	}
	return null;
}

/** Locate `instances/` upwards from `cwd` and optionally from `moduleDir`. */
export function findInstancesDirSync(
	opts: { cwd?: string; moduleDir?: string; searchModuleDir?: boolean } = {},
): string | null {
	const fromCwd = findInstancesDirUpwards(opts.cwd ?? process.cwd());
	if (fromCwd) return fromCwd;
	if (opts.searchModuleDir !== false && opts.moduleDir) {
		return findInstancesDirUpwards(opts.moduleDir);
	}
	return null;
}

/** List every `instances/<dir>/instance.toml` candidate with its parsed `[area].ars`. */
export function listInstanceCandidatesSync(instancesDir: string): InstanceCandidate[] {
	let entries: { name: string; isDirectory(): boolean }[];
	try {
		entries = readdirSync(instancesDir, { withFileTypes: true });
	} catch {
		return [];
	}
	const candidates: InstanceCandidate[] = [];
	for (const entry of entries) {
		if (!entry.isDirectory()) continue;
		const instDir = path.join(instancesDir, entry.name);
		const instPath = path.join(instDir, "instance.toml");
		if (!isFileSync(instPath)) continue;
		try {
			const raw = readFileSync(instPath, "utf8");
			candidates.push({ dir: instDir, filePath: instPath, ars: parseInstanceArs(raw) });
		} catch {
			// skip incomplete or unreadable instance directories
		}
	}
	return candidates;
}

export interface ResolveInstanceOptions {
	/** Name of the environment variable holding an explicit `instance.toml` override. */
	readonly envVar: string;
	/** Optional explicit path taking precedence over `process.env[envVar]`. */
	readonly instanceFile?: string;
	/** Optional environment variable holding the frozen API directory (checked for sibling `instance.toml`). */
	readonly apiDirEnvVar?: string;
	/** Optional explicit API directory taking precedence over `process.env[apiDirEnvVar]`. */
	readonly apiDir?: string;
	/** Optional 12-digit ARS that the resolved `instance.toml` must match. */
	readonly ars?: string | null;
	readonly cwd?: string;
	readonly moduleDir?: string;
	readonly searchModuleDir?: boolean;
	/** When true and `ars` is null, accept a sole `instances/<dir>/instance.toml`. */
	readonly allowSoleWhenNoArs?: boolean;
	/** When true, also check `<apiDir>/instance.toml` before `<dirname(apiDir)>/instance.toml`. */
	readonly checkApiDirItself?: boolean;
	/** Set false to skip reading `process.env[envVar]`. */
	readonly checkExplicitOverride?: boolean;
	readonly onSiblingMismatch?: (info: { filePath: string; fileArs: string | null }) => void;
	readonly onMissingInstancesDir?: (cwd: string) => void;
	readonly onUnmatchedArs?: (instancesDir: string) => void;
}

/**
 * Resolve the active municipality's `instance.toml` with consistent precedence:
 * 1. Explicit `instanceFile` or `process.env[envVar]` (throws if unreadable or if `ars` disagrees).
 * 2. Sibling `instance.toml` beside the API directory (matching `ars` when given).
 * 3. `instances/<dir>/instance.toml` upwards from `cwd` / `moduleDir` matching `ars`,
 *    or the sole instance when `ars` is null and `allowSoleWhenNoArs` is true.
 */
export function resolveInstanceLocationSync(opts: ResolveInstanceOptions): ResolvedInstance | null {
	const ars = opts.ars ?? null;
	const checkExplicit = opts.checkExplicitOverride !== false;
	const explicit = opts.instanceFile?.trim() || (checkExplicit ? process.env[opts.envVar]?.trim() : undefined);
	if (explicit) {
		const filePath = path.resolve(explicit);
		let raw: string;
		try {
			raw = readFileSync(filePath, "utf8");
		} catch (error) {
			throw new Error(`${opts.envVar}="${filePath}" could not be read.`, { cause: error });
		}
		if (ars) {
			const fileArs = parseInstanceArs(raw);
			if (fileArs !== ars) {
				throw new Error(
					`${opts.envVar}="${filePath}" has [area].ars=${fileArs ? `"${fileArs}"` : "missing"}, expected "${ars}".`,
				);
			}
		}
		return { filePath, dir: path.dirname(filePath), explicit: true };
	}

	let warnedSiblingMismatch = false;
	const apiDir = opts.apiDir?.trim()
		? path.resolve(opts.apiDir.trim())
		: opts.apiDirEnvVar
			? resolveOptionalApiDir(opts.apiDirEnvVar)
			: null;
	if (apiDir) {
		const candidates = opts.checkApiDirItself
			? [path.join(apiDir, "instance.toml"), path.join(path.dirname(apiDir), "instance.toml")]
			: [path.join(path.dirname(apiDir), "instance.toml")];
		for (const besideApi of candidates) {
			if (!isFileSync(besideApi)) continue;
			if (!ars) {
				return { filePath: besideApi, dir: path.dirname(besideApi), explicit: false };
			}
			const siblingRaw = readFileSync(besideApi, "utf8");
			const fileArs = parseInstanceArs(siblingRaw);
			if (fileArs === ars) {
				return { filePath: besideApi, dir: path.dirname(besideApi), explicit: false };
			}
			opts.onSiblingMismatch?.({ filePath: besideApi, fileArs });
			warnedSiblingMismatch = true;
		}
	}

	const instancesDir = findInstancesDirSync(opts);
	if (!instancesDir) {
		if (ars && !warnedSiblingMismatch) {
			opts.onMissingInstancesDir?.(opts.cwd ?? process.cwd());
		}
		return null;
	}

	const candidates = listInstanceCandidatesSync(instancesDir);
	if (ars) {
		const matched = candidates.find((c) => c.ars === ars);
		if (matched) {
			return { filePath: matched.filePath, dir: matched.dir, explicit: false };
		}
		if (!warnedSiblingMismatch) {
			opts.onUnmatchedArs?.(instancesDir);
		}
		return null;
	}

	if (opts.allowSoleWhenNoArs && candidates.length === 1) {
		return { filePath: candidates[0].filePath, dir: candidates[0].dir, explicit: false };
	}
	return null;
}
