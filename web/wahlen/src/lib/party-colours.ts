// Single source of truth mapping Party.key to CSS colour classes defined in
// src/styles/party-colours.css. Any unknown party key, null key, or local voter
// group (Party.kind === "voter_group") receives the neutral class.

import type { ElectionKind, Party } from "./api/client.ts";

export const KNOWN_PARTY_KEYS = [
	"cdu",
	"csu",
	"spd",
	"gruene",
	"fdp",
	"afd",
	"die-linke",
	"bsw",
	"ssw",
	"freie-waehler",
	"volt",
	"tierschutzpartei",
	"piraten",
	"die-partei",
] as const;

export type KnownPartyKey = (typeof KNOWN_PARTY_KEYS)[number];

const KNOWN_PARTY_SET: ReadonlySet<string> = new Set(KNOWN_PARTY_KEYS);

export function indexParties(parties: readonly Party[]): ReadonlyMap<string, Party> {
	return new Map(parties.map((party) => [party.key, party]));
}

/**
 * Resolve the CSS class (`party-<key>` or `party-neutral`) for an option or
 * seat group. Every voter group (`kind === "voter_group"`), null key, and
 * unrecognised party key resolves to `party-neutral`.
 */
export function resolvePartyColourClass(partyKey: string | null, partiesByKey: ReadonlyMap<string, Party>): string {
	if (!partyKey) return "party-neutral";
	const entry = partiesByKey.get(partyKey);
	if (entry?.kind === "voter_group") return "party-neutral";
	if (KNOWN_PARTY_SET.has(partyKey)) return `party-${partyKey}`;
	return "party-neutral";
}

export const KIND_COLOUR_CLASSES: Record<ElectionKind, string> = {
	federal: "kind-federal",
	european: "kind-european",
	state: "kind-state",
	district_council: "kind-district-council",
	municipal_council: "kind-municipal-council",
	mayor: "kind-mayor",
	district_administrator: "kind-district-administrator",
	state_referendum: "kind-state-referendum",
	municipal_referendum: "kind-municipal-referendum",
};

export function resolveKindColourClass(kind: ElectionKind): string {
	return KIND_COLOUR_CLASSES[kind] ?? "party-neutral";
}
