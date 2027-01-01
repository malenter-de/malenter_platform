// Instance portal-configuration loader for web/wahlen.
// Locates instance.toml via WAHLEN_INSTANCE_FILE, sibling beside WAHLEN_API_DIR,
// or instances/<dir>/instance.toml matching the active municipality's ARS.
// Reuses parsePortalConfig and parseInstanceArs via src/shared/instance-config.ts.

import { readdirSync, readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import { parse as parseToml } from "smol-toml";
import { resolveOptionalApiDir } from "../shared/frozen.ts";
import { type PortalConfig, parseInstanceArs, parsePortalConfig } from "../shared/instance-config.ts";
import type { Locale } from "../shared/locales.ts";

export interface WahlenPortalConfig extends PortalConfig {
	readonly budgetSite?: string;
	readonly calendarSite?: string;
	readonly seatsMunicipalNote?: Readonly<Record<Locale, string>>;
}

export type { PortalConfig };

const ARS_PATTERN = /^[0-9]{12}$/;

function requireHttpUrl(table: Record<string, unknown>, key: string, fieldPath: string, source: string): string {
	const value = table[key];
	if (typeof value !== "string" || !value.trim()) {
		throw new Error(`${source}: missing required entry "${fieldPath}".`);
	}
	const trimmed = value.trim();
	if (!URL.canParse(trimmed)) {
		throw new Error(`${source}: invalid URL for "${fieldPath}" (${JSON.stringify(trimmed)}).`);
	}
	const parsed = new URL(trimmed);
	if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
		throw new Error(`${source}: "${fieldPath}" must use http:// or https://.`);
	}
	return trimmed;
}

function parseOptionalLocalizedText(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	source: string,
): Readonly<Record<Locale, string>> | undefined {
	const raw = table[key];
	if (raw === undefined) return undefined;
	if (typeof raw !== "object" || raw === null || Array.isArray(raw)) {
		throw new Error(`${source}: "${fieldPath}" must be a table with "de" and "en" entries.`);
	}
	const rec = raw as Record<string, unknown>;
	const de = typeof rec.de === "string" ? rec.de.trim() : "";
	const en = typeof rec.en === "string" ? rec.en.trim() : "";
	if (!de || !en) {
		throw new Error(`${source}: "${fieldPath}" must set non-empty "de" and "en" strings.`);
	}
	return { de, en };
}

function parseOptionalHttpUrl(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	source: string,
): string | undefined {
	if (table[key] === undefined) return undefined;
	return requireHttpUrl(table, key, fieldPath, source).replace(/\/+$/, "");
}

function parseWahlenPortalOverrides(
	raw: string,
	source: string,
): Pick<WahlenPortalConfig, "site" | "feedback" | "calendarSite" | "seatsMunicipalNote"> {
	const doc = parseToml(raw);
	const portals = doc.portals;
	if (typeof portals !== "object" || portals === null || Array.isArray(portals)) {
		throw new Error(`${source}: missing required [portals.wahlen] table (elections portal origin).`);
	}
	const portalsRec = portals as Record<string, unknown>;
	const wahlen = portalsRec.wahlen;
	if (typeof wahlen !== "object" || wahlen === null || Array.isArray(wahlen)) {
		throw new Error(`${source}: missing required [portals.wahlen] table (elections portal origin).`);
	}
	const rec = wahlen as Record<string, unknown>;
	const site = requireHttpUrl(rec, "site", "portals.wahlen.site", source).replace(/\/+$/, "");
	const feedbackRaw = rec.feedback;
	if (typeof feedbackRaw !== "object" || feedbackRaw === null || Array.isArray(feedbackRaw)) {
		throw new Error(`${source}: missing required [portals.wahlen.feedback] table.`);
	}
	const fb = feedbackRaw as Record<string, unknown>;
	const seatsMunicipalNote = parseOptionalLocalizedText(
		rec,
		"seats_municipal_note",
		"portals.wahlen.seats_municipal_note",
		source,
	);
	const termine = portalsRec.termine;
	const calendarSite =
		typeof termine === "object" && termine !== null && !Array.isArray(termine)
			? parseOptionalHttpUrl(termine as Record<string, unknown>, "site", "portals.termine.site", source)
			: undefined;
	return {
		site,
		feedback: {
			de: requireHttpUrl(fb, "de", "portals.wahlen.feedback.de", source),
			en: requireHttpUrl(fb, "en", "portals.wahlen.feedback.en", source),
		},
		calendarSite,
		seatsMunicipalNote,
	};
}

function isFile(filePath: string): boolean {
	try {
		return statSync(filePath).isFile();
	} catch {
		return false;
	}
}

function isDir(dirPath: string): boolean {
	try {
		return statSync(dirPath).isDirectory();
	} catch {
		return false;
	}
}

function readSingleElectionArsSync(apiDir: string): string | null {
	const indexFile = path.join(apiDir, "v1/elections.json");
	if (!isFile(indexFile)) return null;
	try {
		const parsed = JSON.parse(readFileSync(indexFile, "utf8")) as { areas?: Array<{ ars?: unknown }> };
		if (!Array.isArray(parsed.areas) || parsed.areas.length !== 1) return null;
		const ars = parsed.areas[0]?.ars;
		return typeof ars === "string" && ARS_PATTERN.test(ars.trim()) ? ars.trim() : null;
	} catch {
		return null;
	}
}

function locateInstancesDir(startDir: string): string | null {
	for (let cur = path.resolve(startDir); ; cur = path.dirname(cur)) {
		const hit = path.join(cur, "instances");
		if (isDir(hit)) return hit;
		if (path.dirname(cur) === cur) return null;
	}
}

function resolveInstanceFileSync(ars: string | null): string | null {
	const explicit = process.env.WAHLEN_INSTANCE_FILE?.trim();
	if (explicit) {
		const filePath = path.resolve(explicit);
		const raw = readFileSync(filePath, "utf8");
		if (ars && parseInstanceArs(raw) !== ars) {
			throw new Error(`WAHLEN_INSTANCE_FILE="${filePath}" does not match [area].ars="${ars}".`);
		}
		return filePath;
	}

	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	if (apiDir) {
		const besideApi = path.join(path.dirname(apiDir), "instance.toml");
		if (isFile(besideApi)) {
			const raw = readFileSync(besideApi, "utf8");
			if (!ars || parseInstanceArs(raw) === ars) return besideApi;
		}
	}

	const here = path.dirname(fileURLToPath(import.meta.url));
	const instancesDir = locateInstancesDir(process.cwd()) ?? locateInstancesDir(here);
	if (!instancesDir) return null;

	const matches: Array<{ filePath: string; ars: string | null }> = [];
	for (const entry of readdirSync(instancesDir, { withFileTypes: true })) {
		if (!entry.isDirectory()) continue;
		const instPath = path.join(instancesDir, entry.name, "instance.toml");
		if (!isFile(instPath)) continue;
		matches.push({ filePath: instPath, ars: parseInstanceArs(readFileSync(instPath, "utf8")) });
	}

	if (ars) return matches.find((c) => c.ars === ars)?.filePath ?? null;
	return matches.length === 1 ? matches[0].filePath : null;
}

/**
 * Load `[portal]` links and origin from the active municipality's `instance.toml`.
 * Never hardcodes a municipality domain.
 */
export function loadWahlenPortalConfigSync(): WahlenPortalConfig {
	const apiDir = resolveOptionalApiDir("WAHLEN_API_DIR");
	const activeArs = process.env.WAHLEN_ARS?.trim() || (apiDir ? readSingleElectionArsSync(apiDir) : null);
	const filePath = resolveInstanceFileSync(activeArs);
	if (!filePath) {
		throw new Error(
			activeArs
				? `Could not locate instance.toml matching [area].ars="${activeArs}" — set WAHLEN_INSTANCE_FILE or place instance.toml beside WAHLEN_API_DIR.`
				: "Could not locate instance.toml for [portal] configuration — set WAHLEN_INSTANCE_FILE or WAHLEN_API_DIR.",
		);
	}
	const raw = readFileSync(filePath, "utf8");
	const shared = parsePortalConfig(raw, filePath);
	const wahlen = parseWahlenPortalOverrides(raw, filePath);
	const sharedSite = shared.site.replace(/\/+$/, "");
	return {
		...shared,
		site: wahlen.site,
		budgetSite: sharedSite !== wahlen.site ? sharedSite : undefined,
		calendarSite: wahlen.calendarSite && wahlen.calendarSite !== wahlen.site ? wahlen.calendarSite : undefined,
		feedback: wahlen.feedback,
		seatsMunicipalNote: wahlen.seatsMunicipalNote,
	};
}

/** Localised root URL of a sister portal (`/` for German, `/en/` for English). */
export function localizedPortalUrl(origin: string, locale: Locale): string {
	const base = origin.replace(/\/+$/, "");
	return locale === "en" ? `${base}/en/` : `${base}/`;
}

/** Hostname of an external URL for visible host disclosure in link text. */
export function urlHost(rawUrl: string): string {
	return URL.canParse(rawUrl) ? new URL(rawUrl).hostname || rawUrl : rawUrl;
}
