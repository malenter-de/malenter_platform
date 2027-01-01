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
	localizedPortalUrl,
	type PortalConfig,
	parseOptionalHttpUrl,
	parseOptionalLocalizedText,
	parsePortalConfig,
	parsePortalSectionOverrides,
	resolveInstanceLocationSync,
} from "web-shared/portal-config";
import { urlHost } from "web-shared/text";

export interface WahlenPortalConfig extends PortalConfig {
	readonly budgetSite?: string;
	readonly calendarSite?: string;
	readonly seatsMunicipalNote?: Readonly<Record<Locale, string>>;
}

export type { PortalConfig };
export { localizedPortalUrl, urlHost };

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
	};
}
