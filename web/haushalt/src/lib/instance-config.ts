// Pure TOML 1.0 parser for instance configuration fields read by the portal
// (`[area].ars`, `[portal]` addresses and project name, optional
// `[framework.areas_en]` English names for top-level municipal product areas,
// and optional `[accounting]` switchover metadata). Touches no filesystem or
// environment.

import { parse as parseToml } from "smol-toml";
import type { FigureMode } from "../copy/explain-de.ts";
import type { Locale } from "../i18n/locales.ts";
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

export interface UnitSynonymConfig {
	readonly codes: readonly string[];
	readonly unitNames: readonly string[];
	readonly termsDe: readonly string[];
	readonly termsEn: readonly string[];
}

export interface SearchHintConfig {
	readonly id: string;
	readonly termsDe: readonly string[];
	readonly termsEn: readonly string[];
	readonly titleDe: string;
	readonly titleEn: string;
	readonly noteDe: string;
	readonly noteEn: string;
	readonly targetCode?: string;
}

export interface OutsideCoreBudgetNoteConfig {
	readonly codes: readonly string[];
	readonly unitKeys: readonly string[];
	readonly noteDe: string;
	readonly noteEn: string;
}

export const QUESTION_TARGET_KEYS = [
	"childcare",
	"schools",
	"administration",
	"council",
	"fire",
	"roads",
	"sport",
	"culture",
] as const;

export type QuestionTargetKey = (typeof QUESTION_TARGET_KEYS)[number];

export type QuestionTarget = { readonly topic: string } | { readonly codes: readonly string[] };

export type QuestionsConfig = Partial<Readonly<Record<QuestionTargetKey, QuestionTarget>>>;

const QUESTION_TARGET_KEY_SET: ReadonlySet<string> = new Set(QUESTION_TARGET_KEYS);

/**
 * Parse and strictly validate the optional `[questions]` table in `instance.toml`.
 * Each entry binds one resident-question slot to either a curated topic id
 * (`{ topic = "..." }`) or one or more product-framework code patterns
 * (`{ codes = ["..."] }`). Unknown keys or malformed entries throw naming the
 * offending slot.
 */
export function parseInstanceQuestions(raw: string, sourceLabel = "instance.toml"): QuestionsConfig {
	const doc = parseToml(raw);
	const rawQuestions = doc.questions;
	if (rawQuestions === undefined) return {};
	if (typeof rawQuestions !== "object" || rawQuestions === null || Array.isArray(rawQuestions)) {
		throw new Error(`${sourceLabel}: expected "[questions]" to be a TOML table.`);
	}
	const out: Partial<Record<QuestionTargetKey, QuestionTarget>> = {};
	for (const [key, value] of Object.entries(rawQuestions as Record<string, unknown>)) {
		if (!QUESTION_TARGET_KEY_SET.has(key)) {
			throw new Error(
				`${sourceLabel}: unknown key "${key}" in [questions] (allowed: ${QUESTION_TARGET_KEYS.join(", ")}).`,
			);
		}
		const ctx = `${sourceLabel}: [questions].${key}`;
		if (typeof value !== "object" || value === null || Array.isArray(value)) {
			throw new Error(`${ctx}: must be a table with either "topic" or "codes".`);
		}
		const rec = value as Record<string, unknown>;
		for (const field of Object.keys(rec)) {
			if (field !== "topic" && field !== "codes") {
				throw new Error(`${ctx}: unknown field "${field}" (expected "topic" or "codes").`);
			}
		}
		const hasTopic = rec.topic !== undefined;
		const hasCodes = rec.codes !== undefined;
		if (hasTopic === hasCodes) {
			throw new Error(`${ctx}: must specify exactly one of "topic" or "codes".`);
		}
		const typedKey = key as QuestionTargetKey;
		if (hasTopic) {
			if (typeof rec.topic !== "string" || !rec.topic.trim()) {
				throw new Error(`${ctx}: "topic" must be a non-empty string.`);
			}
			out[typedKey] = { topic: rec.topic.trim() };
		} else {
			if (!Array.isArray(rec.codes) || rec.codes.some((item) => typeof item !== "string")) {
				throw new Error(`${ctx}: "codes" must be an array of non-empty strings.`);
			}
			const codes = (rec.codes as string[]).map((s) => s.trim()).filter(Boolean);
			if (codes.length === 0) {
				throw new Error(`${ctx}: "codes" must contain at least one non-empty code.`);
			}
			out[typedKey] = { codes };
		}
	}
	return out;
}

function parseOptionalStringArray(table: Record<string, unknown>, key: string, context: string): string[] {
	const value = table[key];
	if (value === undefined) return [];
	if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
		throw new Error(`${context}: expected array of strings for "${key}".`);
	}
	return (value as string[]).map((s) => s.trim()).filter(Boolean);
}

/**
 * Parse optional `[[unit_synonyms]]` entries from an `instance.toml` file.
 * Each entry binds everyday German and English search words to product-framework
 * codes and/or unit-name substrings, validated against released plan trees at
 * build time.
 */
export function parseInstanceUnitSynonyms(raw: string, sourceLabel = "instance.toml"): UnitSynonymConfig[] {
	const doc = parseToml(raw);
	const rawList = doc.unit_synonyms;
	if (rawList === undefined) return [];
	if (!Array.isArray(rawList)) {
		throw new Error(`${sourceLabel}: expected "unit_synonyms" to be an array of tables ([[unit_synonyms]]).`);
	}
	const out: UnitSynonymConfig[] = [];
	rawList.forEach((entry, idx) => {
		const ctx = `${sourceLabel}: unit_synonyms[${idx}]`;
		if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
			throw new Error(`${ctx} must be a TOML table.`);
		}
		const rec = entry as Record<string, unknown>;
		const codes = parseOptionalStringArray(rec, "codes", ctx);
		const unitNames = parseOptionalStringArray(rec, "unit_names", ctx);
		const termsDe = parseOptionalStringArray(rec, "terms_de", ctx);
		const termsEn = parseOptionalStringArray(rec, "terms_en", ctx);
		if (codes.length === 0 && unitNames.length === 0) {
			throw new Error(`${ctx}: must specify at least one code or unit_name.`);
		}
		if (termsDe.length === 0 && termsEn.length === 0) {
			throw new Error(`${ctx}: must specify at least one term in terms_de or terms_en.`);
		}
		out.push({ codes, unitNames, termsDe, termsEn });
	});
	return out;
}

/**
 * Parse optional `[[search_hints]]` entries from an `instance.toml` file.
 * Each entry carries municipality-specific search terms whose subject is not
 * itemised separately in the budget (or needs a plain-language pointer to a
 * grouped framework code), keeping municipality words strictly out of code.
 */
export function parseInstanceSearchHints(raw: string, sourceLabel = "instance.toml"): SearchHintConfig[] {
	const doc = parseToml(raw);
	const rawList = doc.search_hints;
	if (rawList === undefined) return [];
	if (!Array.isArray(rawList)) {
		throw new Error(`${sourceLabel}: expected "search_hints" to be an array of tables ([[search_hints]]).`);
	}
	const out: SearchHintConfig[] = [];
	const seenIds = new Set<string>();
	rawList.forEach((entry, idx) => {
		const ctx = `${sourceLabel}: search_hints[${idx}]`;
		if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
			throw new Error(`${ctx} must be a TOML table.`);
		}
		const rec = entry as Record<string, unknown>;
		const id = typeof rec.id === "string" ? rec.id.trim() : "";
		if (!id) {
			throw new Error(`${ctx}: requires a non-empty "id".`);
		}
		if (seenIds.has(id)) {
			throw new Error(`${ctx}: duplicate search_hints id "${id}".`);
		}
		seenIds.add(id);
		const termsDe = parseOptionalStringArray(rec, "terms_de", ctx);
		const termsEn = parseOptionalStringArray(rec, "terms_en", ctx);
		if (termsDe.length === 0 && termsEn.length === 0) {
			throw new Error(`${ctx}: must specify at least one term in terms_de or terms_en.`);
		}
		const titleDe = typeof rec.title_de === "string" ? rec.title_de.trim() : "";
		const titleEn = typeof rec.title_en === "string" ? rec.title_en.trim() : "";
		const noteDe = typeof rec.note_de === "string" ? rec.note_de.trim() : "";
		const noteEn = typeof rec.note_en === "string" ? rec.note_en.trim() : "";
		if (!titleDe || !titleEn || !noteDe || !noteEn) {
			throw new Error(`${ctx}: requires non-empty title_de, title_en, note_de and note_en.`);
		}
		const rawTargetCode = rec.target_code;
		if (rawTargetCode !== undefined && (typeof rawTargetCode !== "string" || !rawTargetCode.trim())) {
			throw new Error(`${ctx}: "target_code" must be a non-empty string when given.`);
		}
		out.push({
			id,
			termsDe,
			termsEn,
			titleDe,
			titleEn,
			noteDe,
			noteEn,
			...(typeof rawTargetCode === "string" ? { targetCode: rawTargetCode.trim() } : {}),
		});
	});
	return out;
}

/**
 * Parse optional `[[outside_core_budget]]` entries from an `instance.toml` file.
 * Each entry explains in one documented sentence why a 0 € unit's task lies
 * outside the core budget.
 */
export function parseInstanceOutsideCoreBudgetNotes(
	raw: string,
	sourceLabel = "instance.toml",
): OutsideCoreBudgetNoteConfig[] {
	const doc = parseToml(raw);
	const rawList = doc.outside_core_budget;
	if (rawList === undefined) return [];
	if (!Array.isArray(rawList)) {
		throw new Error(
			`${sourceLabel}: expected "outside_core_budget" to be an array of tables ([[outside_core_budget]]).`,
		);
	}
	const out: OutsideCoreBudgetNoteConfig[] = [];
	rawList.forEach((entry, idx) => {
		const ctx = `${sourceLabel}: outside_core_budget[${idx}]`;
		if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
			throw new Error(`${ctx} must be a TOML table.`);
		}
		const rec = entry as Record<string, unknown>;
		const codes = parseOptionalStringArray(rec, "codes", ctx);
		const unitKeys = parseOptionalStringArray(rec, "unit_keys", ctx);
		const noteDe = typeof rec.note_de === "string" ? rec.note_de.trim() : "";
		const noteEn = typeof rec.note_en === "string" ? rec.note_en.trim() : "";
		if (codes.length === 0 && unitKeys.length === 0) {
			throw new Error(`${ctx}: must specify at least one code or unit_key.`);
		}
		if (!noteDe || !noteEn) {
			throw new Error(`${ctx}: requires both non-empty note_de and note_en.`);
		}
		out.push({ codes, unitKeys, noteDe, noteEn });
	});
	return out;
}

/**
 * Resolve the configured outside-core-budget note for a unit whose running
 * expenses in the active column are 0 €. Matches exact product-framework code
 * or unit key; returns null when no entry matches.
 */
export function resolveOutsideCoreBudgetNote(
	unit: { code?: string | null; key?: string | null },
	notes: readonly OutsideCoreBudgetNoteConfig[],
	locale: "de" | "en",
): string | null {
	const code = unit.code?.trim() ?? "";
	const key = unit.key?.trim() ?? "";
	for (const entry of notes) {
		const codeHit = code.length > 0 && entry.codes.includes(code);
		const keyHit = key.length > 0 && entry.unitKeys.includes(key);
		if (codeHit || keyHit) {
			return locale === "de" ? entry.noteDe : entry.noteEn;
		}
	}
	return null;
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

export type LevelPlainNames = Readonly<Record<string, string>>;

export interface LevelConfig {
	/** Plain-language display names for printed budget-plan unit levels per locale. */
	readonly levelNames: Readonly<Record<Locale, LevelPlainNames>>;
	/** Department-lens root heading templates (`actual` and `planned`, with `{year}`) per locale. */
	readonly departmentHeading: Readonly<Record<Locale, Readonly<Record<FigureMode, string>>>>;
}

function parseLocalizedLevelNames(
	table: Record<string, unknown>,
	lang: Locale,
	sourceLabel: string,
): Record<string, string> {
	const rawLang = table[lang];
	if (typeof rawLang !== "object" || rawLang === null || Array.isArray(rawLang)) {
		throw new Error(`${sourceLabel}: missing required [framework.level_names.${lang}] table.`);
	}
	const entries = Object.entries(rawLang as Record<string, unknown>);
	if (entries.length === 0) {
		throw new Error(`${sourceLabel}: [framework.level_names.${lang}] must not be empty.`);
	}
	const out: Record<string, string> = {};
	for (const [printedLevel, value] of entries) {
		const key = printedLevel.trim();
		if (!key) {
			throw new Error(`${sourceLabel}: [framework.level_names.${lang}] contains an empty level key.`);
		}
		if (typeof value !== "string" || !value.trim()) {
			throw new Error(`${sourceLabel}: [framework.level_names.${lang}.${printedLevel}] must be a non-empty string.`);
		}
		out[key] = value.trim();
	}
	return out;
}

function parseLocalizedDepartmentHeading(
	table: Record<string, unknown>,
	lang: Locale,
	sourceLabel: string,
): Record<FigureMode, string> {
	const rawLang = table[lang];
	if (typeof rawLang !== "object" || rawLang === null || Array.isArray(rawLang)) {
		throw new Error(`${sourceLabel}: missing required [framework.department_heading.${lang}] table.`);
	}
	const rec = rawLang as Record<string, unknown>;
	const out = {} as Record<FigureMode, string>;
	for (const mode of ["actual", "planned"] as const) {
		const rawVal = rec[mode];
		if (typeof rawVal !== "string" || !rawVal.trim()) {
			throw new Error(`${sourceLabel}: missing required [framework.department_heading.${lang}] entry "${mode}".`);
		}
		const cleaned = rawVal.trim();
		if (!cleaned.includes("{year}")) {
			throw new Error(
				`${sourceLabel}: [framework.department_heading.${lang}.${mode}] must include the {year} placeholder.`,
			);
		}
		out[mode] = cleaned;
	}
	return out;
}

/**
 * Parse and strictly validate `[framework.level_names]` and
 * `[framework.department_heading]` from an `instance.toml` file.
 * Any missing or malformed entry throws naming the exact field path.
 */
export function parseLevelConfig(raw: string, sourceLabel = "instance.toml"): LevelConfig {
	const doc = parseToml(raw);
	const framework = doc.framework;
	if (typeof framework !== "object" || framework === null || Array.isArray(framework)) {
		throw new Error(`${sourceLabel}: missing required [framework] table for level names and headings.`);
	}
	const rec = framework as Record<string, unknown>;
	const rawLevelNames = rec.level_names;
	if (typeof rawLevelNames !== "object" || rawLevelNames === null || Array.isArray(rawLevelNames)) {
		throw new Error(`${sourceLabel}: missing required [framework.level_names] table.`);
	}
	const rawDeptHeading = rec.department_heading;
	if (typeof rawDeptHeading !== "object" || rawDeptHeading === null || Array.isArray(rawDeptHeading)) {
		throw new Error(`${sourceLabel}: missing required [framework.department_heading] table.`);
	}
	const lnRec = rawLevelNames as Record<string, unknown>;
	const dhRec = rawDeptHeading as Record<string, unknown>;
	return {
		levelNames: {
			de: parseLocalizedLevelNames(lnRec, "de", sourceLabel),
			en: parseLocalizedLevelNames(lnRec, "en", sourceLabel),
		},
		departmentHeading: {
			de: parseLocalizedDepartmentHeading(dhRec, "de", sourceLabel),
			en: parseLocalizedDepartmentHeading(dhRec, "en", sourceLabel),
		},
	};
}

/** Match a framework code (e.g. "3.6.5.01") against a configured prefix pattern (e.g. "3.6.5" or "3.6.5.x"). */
export function codeMatchesPattern(nodeCode: string | null | undefined, pattern: string): boolean {
	if (!nodeCode) return false;
	const cleanNode = nodeCode.trim().replace(/\.+$/, "");
	const cleanPattern = pattern
		.trim()
		.replace(/\.(?:x|\*)$/i, "")
		.replace(/\.+$/, "");
	if (!cleanNode || !cleanPattern) return false;
	return cleanNode === cleanPattern || cleanNode.startsWith(`${cleanPattern}.`);
}
