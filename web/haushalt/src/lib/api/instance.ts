// Single instance-files loader (filesystem & env boundary inside src/lib/api/).
// One resolver locates and reads `instance.toml` (and its sibling `topics.toml`)
// for the active municipality from:
// 1. HAUSHALT_INSTANCE_FILE / HAUSHALT_TOPICS_FILE (explicit override),
// 2. sibling `instance.toml` / `topics.toml` beside HAUSHALT_API_DIR (fixtures), or
// 3. `instances/<dir>/instance.toml` matching `[area].ars`, searching upwards
//    from `cwd` and from this package's own location.
// Names no municipality statically and never silently substitutes a foreign
// municipality when an ARS is known.

import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import {
	type AccountingSwitchConfig,
	type AreaEnglishNames,
	type LevelConfig,
	type LevelPlainNames,
	type OutsideCoreBudgetNoteConfig,
	type PortalConfig,
	type PortalLocalizedLinks,
	parseInstanceAccounting,
	parseInstanceAreaNamesEn,
	parseInstanceArs,
	parseInstanceOutsideCoreBudgetNotes,
	parseInstanceQuestions,
	parseInstanceUnitSynonyms,
	parseLevelConfig,
	parsePortalConfig,
	QUESTION_TARGET_KEYS,
	type QuestionsConfig,
	type QuestionTarget,
	type QuestionTargetKey,
	type UnitSynonymConfig,
} from "../instance-config.ts";
import {
	formatAvailableAreas,
	readOptionalBudgetAreasSync,
	readOptionalSingleBudgetArsSync,
	resolveOptionalApiDir,
} from "./frozen.ts";

export type {
	AccountingSwitchConfig,
	AreaEnglishNames,
	LevelConfig,
	LevelPlainNames,
	OutsideCoreBudgetNoteConfig,
	PortalConfig,
	PortalLocalizedLinks,
	QuestionsConfig,
	QuestionTarget,
	QuestionTargetKey,
	UnitSynonymConfig,
};
export { QUESTION_TARGET_KEYS };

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

interface WarnContext {
	caller: string;
	envVar: string;
	effect: string;
}

interface ResolvedInstance {
	filePath: string;
	dir: string;
	explicit: boolean;
}

interface InstanceCandidate {
	dir: string;
	filePath: string;
	ars: string | null;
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

function listInstancesInDirSync(instancesDir: string): InstanceCandidate[] {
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
		try {
			if (!statSync(instPath).isFile()) continue;
			const raw = readFileSync(instPath, "utf8");
			candidates.push({ dir: instDir, filePath: instPath, ars: parseInstanceArs(raw) });
		} catch {
			// skip incomplete instance directories
		}
	}
	return candidates;
}

/**
 * Single resolver locating the active municipality's `instance.toml` (and its
 * directory). Every loader in this module — portal config, English area names,
 * accounting switchover, and topics — resolves through this function with the
 * same precedence and ARS-matching rules:
 * 1. `HAUSHALT_INSTANCE_FILE` (explicit override; refused when `ars` is given
 *    and disagrees with `[area].ars`).
 * 2. Sibling `instance.toml` beside `HAUSHALT_API_DIR` when its `[area].ars`
 *    matches `ars` (or when `ars` is unknown).
 * 3. `instances/<dir>/instance.toml` matching `[area].ars === ars` (never
 *    falling back to a foreign municipality when `ars` is known; only picking a
 *    sole `instances/<dir>/instance.toml` when `ars` is `null` and
 *    `allowSoleWhenNoArs` is true).
 */
function resolveInstanceLocationSync(
	ars: string | null,
	opts: LoadInstanceOptions & {
		warnContext?: WarnContext;
		allowSoleWhenNoArs?: boolean;
		checkExplicitOverride?: boolean;
	} = {},
): ResolvedInstance | null {
	const checkExplicit = opts.checkExplicitOverride !== false;
	const explicit = checkExplicit ? process.env.HAUSHALT_INSTANCE_FILE?.trim() : undefined;
	if (explicit) {
		const filePath = path.resolve(explicit);
		let raw: string;
		try {
			raw = readFileSync(filePath, "utf8");
		} catch (error) {
			throw new Error(`HAUSHALT_INSTANCE_FILE="${filePath}" could not be read.`, { cause: error });
		}
		if (ars) {
			const fileArs = parseInstanceArs(raw);
			if (fileArs !== ars) {
				throw new Error(
					`HAUSHALT_INSTANCE_FILE="${filePath}" has [area].ars=${fileArs ? `"${fileArs}"` : "missing"}, expected "${ars}".`,
				);
			}
		}
		return { filePath, dir: path.dirname(filePath), explicit: true };
	}

	// 1. Sibling `instance.toml` beside HAUSHALT_API_DIR (self-contained fixtures).
	let warnedSiblingMismatch = false;
	const apiDir = resolveOptionalApiDir("HAUSHALT_API_DIR");
	if (apiDir) {
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		let isSiblingFile = false;
		try {
			isSiblingFile = statSync(besideApi).isFile();
		} catch {
			isSiblingFile = false;
		}
		if (isSiblingFile) {
			if (!ars) {
				return { filePath: besideApi, dir: path.dirname(besideApi), explicit: false };
			}
			const siblingRaw = readFileSync(besideApi, "utf8");
			const fileArs = parseInstanceArs(siblingRaw);
			if (fileArs === ars) {
				return { filePath: besideApi, dir: path.dirname(besideApi), explicit: false };
			}
			if (opts.warnContext) {
				emitInstanceWarning(
					opts,
					`sibling-mismatch|${opts.warnContext.caller}|${ars}|${besideApi}|${fileArs ?? "missing"}`,
					`${opts.warnContext.caller}(${ars}): refusing sibling "${besideApi}" whose [area].ars is ${fileArs ? `"${fileArs}"` : "missing"} (expected "${ars}").`,
				);
				warnedSiblingMismatch = true;
			}
		}
	}

	// 2. Search `instances/<dir>/instance.toml` upwards from cwd and module dir.
	const instancesDir = findInstancesDirSync(opts);
	if (!instancesDir) {
		if (opts.warnContext && ars && !warnedSiblingMismatch) {
			const cwd = opts.cwd ?? process.cwd();
			emitInstanceWarning(
				opts,
				`missing|${opts.warnContext.caller}|${ars}|${cwd}`,
				`${opts.warnContext.caller}(${ars}): could not locate an instances/ directory above "${cwd}"` +
					` — set ${opts.warnContext.envVar} or place instance.toml beside HAUSHALT_API_DIR ${opts.warnContext.effect}.`,
			);
		}
		return null;
	}

	const candidates = listInstancesInDirSync(instancesDir);
	if (ars) {
		const matched = candidates.find((c) => c.ars === ars);
		if (matched) {
			return { filePath: matched.filePath, dir: matched.dir, explicit: false };
		}
		if (opts.warnContext && !warnedSiblingMismatch) {
			emitInstanceWarning(
				opts,
				`unmatched|${opts.warnContext.caller}|${ars}|${instancesDir}`,
				`${opts.warnContext.caller}(${ars}): no instance.toml under "${instancesDir}" matched [area].ars = "${ars}"` +
					` — set ${opts.warnContext.envVar} or check [area].ars ${opts.warnContext.effect}.`,
			);
		}
		return null;
	}

	if (opts.allowSoleWhenNoArs && candidates.length === 1) {
		return { filePath: candidates[0].filePath, dir: candidates[0].dir, explicit: false };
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
		const apiDir = resolveOptionalApiDir("HAUSHALT_API_DIR");
		if (apiDir) {
			const besideApi = path.join(path.dirname(apiDir), "topics.toml");
			try {
				if (statSync(besideApi).isFile()) filePath = besideApi;
			} catch {
				// fall through to unified instance directory lookup
			}
		}

		// 2. Ask the single instance resolver for the municipality's directory and read its `topics.toml`.
		if (!filePath) {
			const resolved = resolveInstanceLocationSync(ars, {
				...opts,
				checkExplicitOverride: false,
				warnContext: {
					caller: "loadTopics",
					envVar: "HAUSHALT_TOPICS_FILE",
					effect: "so curated topics are not silently omitted",
				},
			});
			if (!resolved) return null;
			const candidate = path.join(resolved.dir, "topics.toml");
			try {
				if (statSync(candidate).isFile()) filePath = candidate;
			} catch {
				return null;
			}
		}
	}

	if (!filePath) return null;
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(filePath);
	} catch (error) {
		if (explicit) {
			throw new Error(`HAUSHALT_TOPICS_FILE="${filePath}" could not be read.`, { cause: error });
		}
		return null;
	}
	const raw = readFileSync(filePath, "utf8");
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
	const resolved = resolveInstanceLocationSync(ars, {
		...opts,
		warnContext: {
			caller: "loadAreaEnglishNames",
			envVar: "HAUSHALT_INSTANCE_FILE",
			effect: "so English area names are not silently omitted",
		},
	});
	if (!resolved) return {};
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch (error) {
		if (resolved.explicit) {
			throw new Error(`HAUSHALT_INSTANCE_FILE="${resolved.filePath}" could not be read.`, { cause: error });
		}
		return {};
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedKey === cacheKey) {
		return cachedAreasEn;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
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
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) return null;
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch {
		return null;
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedAccountingKey === cacheKey) {
		return cachedAccountingValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseInstanceAccounting(raw);
	cachedAccountingKey = cacheKey;
	cachedAccountingValue = parsed;
	return parsed;
}

let cachedUnitSynonymsKey: string | null = null;
let cachedUnitSynonymsValue: UnitSynonymConfig[] = [];

/**
 * Load optional `[[unit_synonyms]]` entries from the active municipality's
 * `instance.toml`. Returns `[]` when none are configured.
 */
export async function loadUnitSynonyms(ars: string, opts: LoadInstanceOptions = {}): Promise<UnitSynonymConfig[]> {
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) return [];
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch {
		return [];
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedUnitSynonymsKey === cacheKey) {
		return cachedUnitSynonymsValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseInstanceUnitSynonyms(raw, resolved.filePath);
	cachedUnitSynonymsKey = cacheKey;
	cachedUnitSynonymsValue = parsed;
	return parsed;
}

let cachedOutsideCoreKey: string | null = null;
let cachedOutsideCoreValue: OutsideCoreBudgetNoteConfig[] = [];

/**
 * Load optional `[[outside_core_budget]]` notes from the active municipality's
 * `instance.toml`. Returns `[]` when none are configured.
 */
export async function loadOutsideCoreBudgetNotes(
	ars: string,
	opts: LoadInstanceOptions = {},
): Promise<OutsideCoreBudgetNoteConfig[]> {
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) return [];
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch {
		return [];
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedOutsideCoreKey === cacheKey) {
		return cachedOutsideCoreValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseInstanceOutsideCoreBudgetNotes(raw, resolved.filePath);
	cachedOutsideCoreKey = cacheKey;
	cachedOutsideCoreValue = parsed;
	return parsed;
}

let cachedQuestionsKey: string | null = null;
let cachedQuestionsValue: QuestionsConfig = {};

/**
 * Load and parse the optional `[questions]` mapping table from the active
 * municipality's `instance.toml`. Returns `{}` when no `[questions]` table is
 * configured; throws on invalid keys or malformed entries.
 */
export async function loadQuestionsConfig(ars: string, opts: LoadInstanceOptions = {}): Promise<QuestionsConfig> {
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) return {};
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch {
		return {};
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedQuestionsKey === cacheKey) {
		return cachedQuestionsValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseInstanceQuestions(raw, resolved.filePath);
	cachedQuestionsKey = cacheKey;
	cachedQuestionsValue = parsed;
	return parsed;
}

let cachedPortalKey: string | null = null;
let cachedPortalValue: PortalConfig | null = null;

/**
 * Synchronously load and validate the portal's `[portal]` configuration from
 * the active `instance.toml` through the single instance-file resolver. Throws
 * when no `instance.toml` declares the requested ARS (never silently picking a
 * foreign municipality) or when any required `[portal]` entry is missing.
 */
export function loadPortalConfigSync(opts: LoadPortalOptions = {}): PortalConfig {
	const apiDir = resolveOptionalApiDir("HAUSHALT_API_DIR");
	const activeArs =
		opts.ars?.trim() || process.env.HAUSHALT_ARS?.trim() || (apiDir ? readOptionalSingleBudgetArsSync(apiDir) : null);

	const resolved = resolveInstanceLocationSync(activeArs, {
		...opts,
		allowSoleWhenNoArs: true,
	});
	if (!resolved) {
		if (activeArs && apiDir) {
			const availableAreas = readOptionalBudgetAreasSync(apiDir);
			if (availableAreas && availableAreas.length > 0 && !availableAreas.some((a) => a.ars === activeArs)) {
				throw new Error(
					`Budget release at "${apiDir}" does not contain area ${activeArs}. Available areas: ${formatAvailableAreas(availableAreas)}.`,
				);
			}
		}
		if (activeArs) {
			throw new Error(
				`Could not locate an instance.toml matching [area].ars = "${activeArs}" for [portal] configuration — set HAUSHALT_INSTANCE_FILE or add an instance.toml beside HAUSHALT_API_DIR declaring [area].ars = "${activeArs}".`,
			);
		}
		throw new Error(
			"Could not uniquely resolve instance.toml for [portal] configuration — set HAUSHALT_INSTANCE_FILE or HAUSHALT_ARS.",
		);
	}

	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch (error) {
		throw new Error(`Could not read instance.toml at "${resolved.filePath}" for [portal] configuration.`, {
			cause: error,
		});
	}
	const cacheKey = `${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedPortalKey === cacheKey && cachedPortalValue !== null) {
		return cachedPortalValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parsePortalConfig(raw, resolved.filePath);
	cachedPortalKey = cacheKey;
	cachedPortalValue = parsed;
	return parsed;
}

let cachedLevelKey: string | null = null;
let cachedLevelValue: LevelConfig | null = null;

/**
 * Load and validate `[framework.level_names]` and `[framework.department_heading]`
 * from the active municipality's `instance.toml` through the single instance-file
 * resolver. Throws when no matching `instance.toml` exists or required level
 * names / headings are missing.
 */
export async function loadLevelConfig(ars: string, opts: LoadInstanceOptions = {}): Promise<LevelConfig> {
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) {
		throw new Error(
			`Could not locate an instance.toml matching [area].ars = "${ars}" for [framework.level_names] and [framework.department_heading] — set HAUSHALT_INSTANCE_FILE or add an instance.toml beside HAUSHALT_API_DIR.`,
		);
	}
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch (error) {
		throw new Error(`Could not read instance.toml at "${resolved.filePath}" for level configuration.`, {
			cause: error,
		});
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedLevelKey === cacheKey && cachedLevelValue !== null) {
		return cachedLevelValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseLevelConfig(raw, resolved.filePath);
	cachedLevelKey = cacheKey;
	cachedLevelValue = parsed;
	return parsed;
}
