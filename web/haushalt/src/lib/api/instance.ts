// Single instance-file loader (filesystem & env boundary inside src/lib/api/).
// One resolver locates and reads `instance.toml` for the active municipality from:
// 1. HAUSHALT_INSTANCE_FILE (explicit override),
// 2. sibling `instance.toml` beside HAUSHALT_API_DIR (fixtures), or
// 3. `instances/<dir>/instance.toml` matching `[area].ars`, searching upwards
//    from `cwd` and from this package's own location.
// Names no municipality statically and never silently substitutes a foreign
// municipality when an ARS is known.

import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { formatAvailableAreas, readOptionalSingleArsSync, resolveOptionalApiDir } from "web-shared/frozen";
import {
	type PortalConfig,
	type PortalLocalizedLinks,
	parsePortalConfig,
	type ResolvedInstance,
	resolveInstanceLocationSync as resolveSharedInstanceLocationSync,
} from "web-shared/portal-config";
import {
	type AccountingSwitchConfig,
	type AreaEnglishNames,
	type LevelConfig,
	type LevelPlainNames,
	type OutsideCoreBudgetNoteConfig,
	parseInstanceAccounting,
	parseInstanceAreaNamesEn,
	parseInstanceOutsideCoreBudgetNotes,
	parseInstanceQuestions,
	parseInstanceSearchHints,
	parseInstanceUnitSynonyms,
	parseLevelConfig,
	QUESTION_TARGET_KEYS,
	type QuestionsConfig,
	type QuestionTarget,
	type QuestionTargetKey,
	type SearchHintConfig,
	type UnitSynonymConfig,
} from "../instance-config.ts";
import { readOptionalAreasFromJsonSync } from "./frozen.ts";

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
	SearchHintConfig,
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

const moduleDir = path.dirname(fileURLToPath(import.meta.url));

function extractBudgetAreas(parsed: unknown): Array<{ ars?: unknown; name?: unknown }> | null {
	const budgets = (parsed as { budgets?: Array<{ area?: { ars?: unknown; name?: unknown } }> })?.budgets;
	if (!Array.isArray(budgets)) return null;
	return budgets.map((entry) => entry?.area ?? {});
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

/**
 * Budget portal wrapper around `web-shared/portal-config`'s shared
 * `resolveInstanceLocationSync`, binding `HAUSHALT_INSTANCE_FILE`,
 * `HAUSHALT_API_DIR`, and budget-specific warning diagnostics.
 */
function resolveInstanceLocationSync(
	ars: string | null,
	opts: LoadInstanceOptions & {
		warnContext?: WarnContext;
		allowSoleWhenNoArs?: boolean;
		checkExplicitOverride?: boolean;
	} = {},
): ResolvedInstance | null {
	const warnContext = opts.warnContext;
	return resolveSharedInstanceLocationSync({
		envVar: "HAUSHALT_INSTANCE_FILE",
		apiDirEnvVar: "HAUSHALT_API_DIR",
		ars,
		cwd: opts.cwd,
		moduleDir,
		searchModuleDir: opts.searchModuleDir,
		allowSoleWhenNoArs: opts.allowSoleWhenNoArs,
		checkExplicitOverride: opts.checkExplicitOverride,
		onSiblingMismatch:
			warnContext && ars
				? ({ filePath, fileArs }) => {
						emitInstanceWarning(
							opts,
							`sibling-mismatch|${warnContext.caller}|${ars}|${filePath}|${fileArs ?? "missing"}`,
							`${warnContext.caller}(${ars}): refusing sibling "${filePath}" whose [area].ars is ${fileArs ? `"${fileArs}"` : "missing"} (expected "${ars}").`,
						);
					}
				: undefined,
		onMissingInstancesDir:
			warnContext && ars
				? (cwd) => {
						emitInstanceWarning(
							opts,
							`missing|${warnContext.caller}|${ars}|${cwd}`,
							`${warnContext.caller}(${ars}): could not locate an instances/ directory above "${cwd}"` +
								` — set ${warnContext.envVar} or place instance.toml beside HAUSHALT_API_DIR ${warnContext.effect}.`,
						);
					}
				: undefined,
		onUnmatchedArs:
			warnContext && ars
				? (instancesDir) => {
						emitInstanceWarning(
							opts,
							`unmatched|${warnContext.caller}|${ars}|${instancesDir}`,
							`${warnContext.caller}(${ars}): no instance.toml under "${instancesDir}" matched [area].ars = "${ars}"` +
								` — set ${warnContext.envVar} or check [area].ars ${warnContext.effect}.`,
						);
					}
				: undefined,
	});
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

let cachedSearchHintsKey: string | null = null;
let cachedSearchHintsValue: SearchHintConfig[] = [];

/**
 * Load optional `[[search_hints]]` entries from the active municipality's
 * `instance.toml`. Returns `[]` when none are configured.
 */
export async function loadSearchHints(ars: string, opts: LoadInstanceOptions = {}): Promise<SearchHintConfig[]> {
	const resolved = resolveInstanceLocationSync(ars, opts);
	if (!resolved) return [];
	let info: { mtimeMs: number; size: number };
	try {
		info = statSync(resolved.filePath);
	} catch {
		return [];
	}
	const cacheKey = `${ars}|${resolved.filePath}|${info.mtimeMs}|${info.size}`;
	if (cachedSearchHintsKey === cacheKey) {
		return cachedSearchHintsValue;
	}
	const raw = readFileSync(resolved.filePath, "utf8");
	const parsed = parseInstanceSearchHints(raw, resolved.filePath);
	cachedSearchHintsKey = cacheKey;
	cachedSearchHintsValue = parsed;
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
		opts.ars?.trim() ||
		process.env.HAUSHALT_ARS?.trim() ||
		(apiDir ? readOptionalSingleArsSync(apiDir, "v1/budget.json", extractBudgetAreas) : null);

	const resolved = resolveInstanceLocationSync(activeArs, {
		...opts,
		allowSoleWhenNoArs: true,
	});
	if (!resolved) {
		if (activeArs && apiDir) {
			const availableAreas = readOptionalAreasFromJsonSync(apiDir, "v1/budget.json", extractBudgetAreas);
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
