// Build-time frozen API reader, OpenAPI contract validator, and instance config
// loader for the calendar portal. Reads dates.json, feeds.json and sources.json
// from TERMINE_API_DIR and validates every file against
// spec/draft/termine/termine.openapi.yaml; any missing or invalid file stops
// the build naming the file.

import { readdirSync, readFileSync, statSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import Ajv, { type ValidateFunction } from "ajv";
import addFormats from "ajv-formats";
import { parse as parseToml } from "smol-toml";
import { parse as parseYaml } from "yaml";
import { type PortalConfig, parsePortalConfig } from "../../shared/portal-config.ts";
import type { DateList, FeedList, SourceList } from "./types.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "../../..");

function findUpwardsFile(startDir: string, relativePath: string): string | null {
	let dir = path.resolve(startDir);
	while (true) {
		const candidate = path.join(dir, relativePath);
		try {
			if (statSync(candidate).isFile()) return candidate;
		} catch {
			// continue walking up
		}
		const parent = path.dirname(dir);
		if (parent === dir) break;
		dir = parent;
	}
	return null;
}

function resolveDefaultSpecPath(): string {
	const rel = "spec/draft/termine/termine.openapi.yaml";
	const found = findUpwardsFile(process.cwd(), rel) ?? findUpwardsFile(__dirname, rel);
	if (!found) {
		throw new Error(`Could not locate OpenAPI contract "${rel}" above "${process.cwd()}".`);
	}
	return found;
}

export interface CalendarPortalConfig extends PortalConfig {
	/** Official name of the municipality from `[area].name` in `instance.toml`. */
	readonly municipality: string;
}

export interface CalendarDataBundle {
	readonly apiDir: string;
	readonly dates: DateList;
	readonly feeds: FeedList;
	readonly sources: SourceList;
	readonly buildNowIso: string;
	readonly fixedNowIso: string | null;
}

type SchemaName = "DateList" | "FeedList" | "SourceList";

let cachedValidators: { specPath: string; map: Record<SchemaName, ValidateFunction> } | null = null;

function getContractValidators(specPath?: string): Record<SchemaName, ValidateFunction> {
	const resolvedSpec = specPath ?? resolveDefaultSpecPath();
	if (cachedValidators && cachedValidators.specPath === resolvedSpec) {
		return cachedValidators.map;
	}
	const rawSpec = readFileSync(resolvedSpec, "utf8");
	const doc = parseYaml(rawSpec) as { components?: { schemas?: Record<string, unknown> } };
	const schemas = doc?.components?.schemas;
	if (!schemas || typeof schemas !== "object") {
		throw new Error(`OpenAPI contract at "${resolvedSpec}" is missing components.schemas.`);
	}
	const ajv = new Ajv({ strict: false, allErrors: true });
	addFormats(ajv);

	const compile = (name: SchemaName): ValidateFunction =>
		ajv.compile({
			components: { schemas },
			$ref: `#/components/schemas/${name}`,
		});

	const map: Record<SchemaName, ValidateFunction> = {
		DateList: compile("DateList"),
		FeedList: compile("FeedList"),
		SourceList: compile("SourceList"),
	};
	cachedValidators = { specPath: resolvedSpec, map };
	return map;
}

function formatAjvErrors(validate: ValidateFunction): string {
	const errors = validate.errors ?? [];
	return errors
		.slice(0, 8)
		.map((err) => `${err.instancePath || "/"}: ${err.message ?? "invalid"}`)
		.join("; ");
}

/** Validate a parsed payload against one schema of the draft OpenAPI contract. */
export function validateContractPayload<T>(
	schemaName: SchemaName,
	fileName: string,
	payload: unknown,
	specPath?: string,
): T {
	const validate = getContractValidators(specPath)[schemaName];
	if (!validate(payload)) {
		throw new Error(`Invalid calendar answer "${fileName}" (${schemaName}): ${formatAjvErrors(validate)}`);
	}
	return payload as T;
}

/** Resolve TERMINE_API_DIR from the environment or explicit override. */
export function resolveTermineApiDir(explicitDir?: string): string {
	const raw = explicitDir ?? process.env.TERMINE_API_DIR;
	if (!raw || raw.trim() === "") {
		throw new Error(
			"Environment variable TERMINE_API_DIR is not set; point it at the folder containing dates.json, feeds.json and sources.json.",
		);
	}
	return path.resolve(raw.trim());
}

/** Resolve build-time "now" ISO string (TERMINE_NOW override for deterministic builds/tests, else current clock). */
export function resolveBuildNowIso(explicitNow?: string): string {
	const raw = explicitNow ?? process.env.TERMINE_NOW;
	if (raw && raw.trim() !== "") {
		const trimmed = raw.trim();
		const parsed = new Date(trimmed);
		if (Number.isNaN(parsed.getTime())) {
			throw new Error(`Invalid TERMINE_NOW "${trimmed}": expected an ISO-8601 date or date-time.`);
		}
		return trimmed;
	}
	return new Date().toISOString();
}

async function readValidatedFile<T>(
	apiDir: string,
	fileName: string,
	schemaName: SchemaName,
	specPath?: string,
): Promise<T> {
	const filePath = path.join(apiDir, fileName);
	let raw: string;
	try {
		raw = await readFile(filePath, "utf8");
	} catch (error) {
		throw new Error(`Missing or unreadable calendar answer "${fileName}" at "${filePath}".`, { cause: error });
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch (error) {
		throw new Error(`Invalid JSON in calendar answer "${fileName}" at "${filePath}".`, { cause: error });
	}
	return validateContractPayload<T>(schemaName, fileName, parsed, specPath);
}

let cachedBundleKey: string | null = null;
let cachedBundle: CalendarDataBundle | null = null;

/** Load and contract-validate dates.json, feeds.json and sources.json from TERMINE_API_DIR. */
export async function loadCalendarData(
	opts: { apiDir?: string; nowIso?: string; specPath?: string; noCache?: boolean } = {},
): Promise<CalendarDataBundle> {
	const apiDir = resolveTermineApiDir(opts.apiDir);
	const explicitRaw = opts.nowIso ?? process.env.TERMINE_NOW;
	const fixedNowIso = explicitRaw && explicitRaw.trim() !== "" ? resolveBuildNowIso(explicitRaw) : null;
	const buildNowIso = fixedNowIso ?? new Date().toISOString();
	const specPath = opts.specPath ?? resolveDefaultSpecPath();
	const key = `${apiDir}|${buildNowIso}|${specPath}`;
	if (!opts.noCache && cachedBundle && cachedBundleKey === key) {
		return cachedBundle;
	}
	const [dates, feeds, sources] = await Promise.all([
		readValidatedFile<DateList>(apiDir, "dates.json", "DateList", specPath),
		readValidatedFile<FeedList>(apiDir, "feeds.json", "FeedList", specPath),
		readValidatedFile<SourceList>(apiDir, "sources.json", "SourceList", specPath),
	]);
	const bundle: CalendarDataBundle = { apiDir, dates, feeds, sources, buildNowIso, fixedNowIso };
	if (!opts.noCache) {
		cachedBundleKey = key;
		cachedBundle = bundle;
	}
	return bundle;
}

function findInstancesDirUpwards(startDir: string): string | null {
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

function resolveInstanceFileSync(opts: { apiDir?: string; instanceFile?: string; cwd?: string } = {}): string {
	const explicit = opts.instanceFile?.trim() || process.env.TERMINE_INSTANCE_FILE?.trim();
	if (explicit) {
		const resolved = path.resolve(explicit);
		if (!statSync(resolved).isFile()) {
			throw new Error(`TERMINE_INSTANCE_FILE="${resolved}" is not a file.`);
		}
		return resolved;
	}

	const rawApiDir = opts.apiDir ?? process.env.TERMINE_API_DIR;
	if (rawApiDir?.trim()) {
		const resolvedApi = path.resolve(rawApiDir.trim());
		for (const candidate of [
			path.join(resolvedApi, "instance.toml"),
			path.join(path.dirname(resolvedApi), "instance.toml"),
		]) {
			try {
				if (statSync(candidate).isFile()) return candidate;
			} catch {
				// try next
			}
		}
	}

	const instancesDir = findInstancesDirUpwards(opts.cwd ?? process.cwd()) ?? findInstancesDirUpwards(pkgRoot);
	if (instancesDir) {
		const matches: string[] = [];
		for (const entry of readdirSync(instancesDir, { withFileTypes: true })) {
			if (!entry.isDirectory()) continue;
			const instPath = path.join(instancesDir, entry.name, "instance.toml");
			try {
				if (statSync(instPath).isFile()) matches.push(instPath);
			} catch {
				// ignore incomplete dir
			}
		}
		if (matches.length === 1) return matches[0];
	}

	throw new Error(
		"Could not resolve instance.toml for calendar portal configuration — set TERMINE_INSTANCE_FILE or place instance.toml beside TERMINE_API_DIR.",
	);
}

let cachedPortalKey: string | null = null;
let cachedPortal: CalendarPortalConfig | null = null;

/**
 * Load municipality name and `[portal]` legal/project addresses from the active
 * `instance.toml`. Optional `TERMINE_SITE` or `[portal].calendar_site` sets the
 * calendar portal's canonical origin; otherwise falls back to `[portal].site`.
 */
export function loadCalendarPortalConfigSync(
	opts: { apiDir?: string; instanceFile?: string; cwd?: string; noCache?: boolean } = {},
): CalendarPortalConfig {
	const filePath = resolveInstanceFileSync(opts);
	const info = statSync(filePath);
	const envSite = process.env.TERMINE_SITE?.trim() ?? "";
	const cacheKey = `${filePath}|${info.mtimeMs}|${info.size}|${envSite}`;
	if (!opts.noCache && cachedPortal && cachedPortalKey === cacheKey) {
		return cachedPortal;
	}
	const raw = readFileSync(filePath, "utf8");
	const portal = parsePortalConfig(raw, filePath);
	const doc = parseToml(raw);
	const area = doc.area as Record<string, unknown> | undefined;
	const municipality = typeof area?.name === "string" && area.name.trim() ? area.name.trim() : "";
	if (!municipality) {
		throw new Error(`${filePath}: missing required [area].name for calendar portal.`);
	}
	const portalTable = doc.portal as Record<string, unknown> | undefined;
	const calendarSiteRaw =
		envSite || (typeof portalTable?.calendar_site === "string" ? portalTable.calendar_site.trim() : "");
	let site = portal.site;
	if (calendarSiteRaw) {
		const parsed = new URL(calendarSiteRaw);
		if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
			throw new Error(`${filePath}: calendar site must use http:// or https://.`);
		}
		site = calendarSiteRaw.replace(/\/+$/, "");
	}
	const result: CalendarPortalConfig = {
		...portal,
		site,
		municipality,
	};
	if (!opts.noCache) {
		cachedPortalKey = cacheKey;
		cachedPortal = result;
	}
	return result;
}
