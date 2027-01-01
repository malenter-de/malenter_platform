// Budget-portal-only licence classification helper.
// Strict SPDX resolution and URL filename extraction live in web-shared/licences.

const NO_ATTRIBUTION_LICENCES: ReadonlySet<string> = new Set(["CC0-1.0", "CC-PDM-1.0"]);

/**
 * Return true when an SPDX identifier represents a public-domain dedication or
 * public-domain mark that requires no legal attribution (named for provenance only).
 */
export function isNoAttributionLicence(spdxId: string): boolean {
	return NO_ATTRIBUTION_LICENCES.has(spdxId);
}
