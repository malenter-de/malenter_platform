// Build-time frozen API reader, OpenAPI contract validator, and instance config
// loader for the calendar portal. Reads dates.json, feeds.json and sources.json
// from TERMINE_API_DIR and validates every file against
// spec/api/termine.openapi.yaml; any missing or invalid file stops
// the build naming the file.

import { createHash } from "node:crypto";
import { readFileSync, statSync } from "node:fs";
import { readFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import Ajv, { type ValidateFunction } from "ajv";
import addFormats from "ajv-formats";
import { parse as parseToml } from "smol-toml";
import {
	type PortalConfig,
	parsePortalConfig,
	parsePortalSectionOverrides,
	resolveInstanceLocationSync,
} from "web-shared/portal-config";
import { parse as parseYaml } from "yaml";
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
	const rel = "spec/api/termine.openapi.yaml";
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
	/** Root-relative path of the hashed static built copy of dates.json (F2). */
	readonly builtDatesUrl: string;
	/** Serialized JSON bytes for the hashed static built copy of dates.json. */
	readonly builtDatesJson: string;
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
	const builtDatesJson = JSON.stringify(dates);
	const builtDatesHash = createHash("sha256").update(builtDatesJson).digest("hex").slice(0, 12);
	const builtDatesUrl = `/_data/dates.${builtDatesHash}.json`;
	const bundle: CalendarDataBundle = {
		apiDir,
		dates,
		feeds,
		sources,
		buildNowIso,
		fixedNowIso,
		builtDatesUrl,
		builtDatesJson,
	};
	if (!opts.noCache) {
		cachedBundleKey = key;
		cachedBundle = bundle;
	}
	return bundle;
}

function resolveInstanceFileSync(opts: { apiDir?: string; instanceFile?: string; cwd?: string } = {}): string {
	const resolved = resolveInstanceLocationSync({
		envVar: "TERMINE_INSTANCE_FILE",
		apiDirEnvVar: "TERMINE_API_DIR",
		instanceFile: opts.instanceFile,
		apiDir: opts.apiDir,
		cwd: opts.cwd,
		moduleDir: pkgRoot,
		allowSoleWhenNoArs: true,
		checkApiDirItself: true,
	});
	if (!resolved) {
		throw new Error(
			"Could not resolve instance.toml for calendar portal configuration — set TERMINE_INSTANCE_FILE or place instance.toml beside TERMINE_API_DIR.",
		);
	}
	return resolved.filePath;
}

let cachedPortalKey: string | null = null;
let cachedPortal: CalendarPortalConfig | null = null;

/**
 * Load municipality name, shared `[portal]` legal/project addresses, and required
 * `[portals.termine]` (`site` + `feedback`) from the active `instance.toml`.
 * Never falls back to `[portal].site`.
 */
export function loadCalendarPortalConfigSync(
	opts: { apiDir?: string; instanceFile?: string; cwd?: string; noCache?: boolean } = {},
): CalendarPortalConfig {
	const filePath = resolveInstanceFileSync(opts);
	const info = statSync(filePath);
	const cacheKey = `${filePath}|${info.mtimeMs}|${info.size}`;
	if (!opts.noCache && cachedPortal && cachedPortalKey === cacheKey) {
		return cachedPortal;
	}
	const raw = readFileSync(filePath, "utf8");
	const portal = parsePortalConfig(raw, filePath);
	const areaDoc = parseToml(raw).area;
	const rawName =
		areaDoc && typeof areaDoc === "object" && !Array.isArray(areaDoc)
			? (areaDoc as Record<string, unknown>).name
			: null;
	const municipality = typeof rawName === "string" ? rawName.trim() : "";
	if (!municipality) {
		throw new Error(`${filePath}: missing required [area].name for calendar portal.`);
	}
	const termine = parsePortalSectionOverrides(raw, "termine", filePath);
	const result: CalendarPortalConfig = {
		...portal,
		site: termine.site,
		feedback: termine.feedback,
		municipality,
	};
	if (!opts.noCache) {
		cachedPortalKey = cacheKey;
		cachedPortal = result;
	}
	return result;
}
