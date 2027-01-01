// Instance portal-configuration loader for web/wahlen.
// Locates instance.toml via WAHLEN_INSTANCE_FILE, sibling beside WAHLEN_API_DIR,
// or instances/<dir>/instance.toml matching the active municipality's ARS.
// Delegates shared TOML parsing and location lookup to web-shared/portal-config.

import { readFileSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { readOptionalSingleArsSync, resolveOptionalApiDir } from "web-shared/frozen";
import type { Locale } from "web-shared/locales";
import {
	type PortalConfig,
	parsePortalConfig,
	parsePortalSectionOverrides,
	resolveInstanceLocationSync,
} from "web-shared/portal-config";
import { urlHost } from "web-shared/text";
import { DEFAULT_WORDS, type InstanceWords, parseWordsConfig } from "./words.ts";

export interface WahlenPortalConfig extends PortalConfig {
	readonly budgetSite?: string;
	readonly calendarSite?: string;
	readonly seatsMunicipalNote?: Readonly<Record<Locale, string>>;
	readonly words: InstanceWords;
}

export type { InstanceWords, PortalConfig };
export { urlHost };

/** Localised root URL of a sister portal (`/` for German, `/en/` for English). */
export function localizedPortalUrl(origin: string, locale: Locale): string {
	const base = origin.replace(/\/+$/, "");
	return locale === "en" ? `${base}/en/` : `${base}/`;
}

function parseOptionalHttpUrl(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string | undefined {
	const raw = table[key];
	if (raw === undefined) return undefined;
	const value = typeof raw === "string" ? raw.trim() : "";
	if (!value) throw new Error(`${sourceLabel}: missing required entry "${fieldPath}".`);
	let url: URL;
	try {
		url = new URL(value);
	} catch {
		throw new Error(`${sourceLabel}: invalid URL for "${fieldPath}" (${JSON.stringify(value)}).`);
	}
	if (!["http:", "https:"].includes(url.protocol)) {
		throw new Error(`${sourceLabel}: "${fieldPath}" must use http:// or https://.`);
	}
	return value.replace(/\/+$/, "");
}

function parseOptionalLocalizedText(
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

const moduleDir = path.dirname(fileURLToPath(import.meta.url));

function extractElectionAreas(parsed: unknown): Array<{ ars?: unknown }> | null {
	const areas = (parsed as { areas?: Array<{ ars?: unknown }> })?.areas;
	return Array.isArray(areas) ? areas : null;
}

/**
 * Load `[portal]` links and origin from the active municipality's `instance.toml`.
 * Never hardcodes a municipality domain.
 */
export function loadWahlenPortalConfigSync(): WahlenPortalConfig {
	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	const activeArs =
		process.env.WAHLEN_ARS?.trim() ||
		(apiDir ? readOptionalSingleArsSync(apiDir, "v1/elections.json", extractElectionAreas) : null);
	const resolved = resolveInstanceLocationSync({
		envVar: "WAHLEN_INSTANCE_FILE",
		apiDirEnvVar: "WAHLEN_API_DIR",
		ars: activeArs,
		moduleDir,
		allowSoleWhenNoArs: true,
	});
	if (!resolved) {
		throw new Error(
			activeArs
				? `Could not locate instance.toml matching [area].ars="${activeArs}" — set WAHLEN_INSTANCE_FILE or place instance.toml beside WAHLEN_API_DIR.`
				: "Could not locate instance.toml for [portal] configuration — set WAHLEN_INSTANCE_FILE or WAHLEN_API_DIR.",
		);
	}
	const filePath = resolved.filePath;
	const raw = readFileSync(filePath, "utf8");
	const shared = parsePortalConfig(raw, filePath);
	const wahlen = parsePortalSectionOverrides(raw, "wahlen", filePath);
	const seatsMunicipalNote = parseOptionalLocalizedText(
		wahlen.table,
		"seats_municipal_note",
		"portals.wahlen.seats_municipal_note",
		filePath,
	);
	const words = parseWordsConfig(wahlen.doc.words, filePath);
	const termine = wahlen.portals.termine;
	const calendarSite =
		typeof termine === "object" && termine !== null && !Array.isArray(termine)
			? parseOptionalHttpUrl(termine as Record<string, unknown>, "site", "portals.termine.site", filePath)
			: undefined;
	const sharedSite = shared.site.replace(/\/+$/, "");
	return {
		...shared,
		site: wahlen.site,
		budgetSite: sharedSite !== wahlen.site ? sharedSite : undefined,
		calendarSite: calendarSite && calendarSite !== wahlen.site ? calendarSite : undefined,
		feedback: wahlen.feedback,
		seatsMunicipalNote,
		words,
	};
}

/**
 * Load `[words]` from the active instance's `instance.toml` when one exists,
 * falling back to `DEFAULT_WORDS` when no `instance.toml` is resolvable
 * (for example in isolated API-client unit tests). Invalid `[words]` inside
 * an existing `instance.toml` still throws.
 */
export function loadOptionalWahlenWordsSync(): InstanceWords {
	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	const activeArs =
		process.env.WAHLEN_ARS?.trim() ||
		(apiDir ? readOptionalSingleArsSync(apiDir, "v1/elections.json", extractElectionAreas) : null);
	const resolved = resolveInstanceLocationSync({
		envVar: "WAHLEN_INSTANCE_FILE",
		apiDirEnvVar: "WAHLEN_API_DIR",
		ars: activeArs,
		moduleDir,
		allowSoleWhenNoArs: true,
	});
	if (!resolved) return DEFAULT_WORDS;
	const raw = readFileSync(resolved.filePath, "utf8");
	const wahlen = parsePortalSectionOverrides(raw, "wahlen", resolved.filePath);
	return parseWordsConfig(wahlen.doc.words, resolved.filePath);
}

/** Load the active instance's `[words]` configuration (defaults when undeclared). */
export function loadWahlenWordsSync(): InstanceWords {
	return loadWahlenPortalConfigSync().words;
}
