// Shared basis-aware CSV and timeline helpers for time-series views
// (places, place-vs-municipality comparison, and municipality history).
// Zero arithmetic: every figure, basis label, and ordering comes directly from
// validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import type { Basis, PartySeries, Text } from "./api/client.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";

export interface TimelineElectionInfo {
	readonly slug: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
	readonly basis: Basis;
}

/** Build unique column labels for a timeline (year alone, or date when a year repeats). */
export function timelineColumnLabels(
	items: readonly { readonly date: string; readonly year: string }[],
	locale: Locale,
): string[] {
	const seenYears = new Set<string>();
	const duplicateYears = new Set<string>();
	for (const item of items) {
		if (seenYears.has(item.year)) duplicateYears.add(item.year);
		else seenYears.add(item.year);
	}
	return items.map((item) => {
		if (!duplicateYears.has(item.year)) return item.year;
		const [y, m, d] = item.date.split("-");
		if (!y || !m || !d) return item.date;
		return locale === "de" ? `${d}.${m}.${y}` : item.date;
	});
}

export interface SeriesBasisSummary {
	readonly hasMixedBases: boolean;
	readonly singleBasisShort: string;
	readonly columnBases: readonly string[];
}

/** Resolve per-election counting bases across a timeline and its party series. */
export function resolveSeriesBases(
	timeline: readonly TimelineElectionInfo[],
	seriesList: readonly PartySeries[],
	locale: Locale,
): SeriesBasisSummary {
	const t = copy[locale];
	const pointBasisBySlug = new Map<string, Basis>();
	const allBases = new Set<Basis>();

	for (const s of seriesList) {
		for (const pt of s.points) {
			allBases.add(pt.basis);
			if (!pointBasisBySlug.has(pt.election)) {
				pointBasisBySlug.set(pt.election, pt.basis);
			}
		}
	}
	if (allBases.size === 0) {
		for (const e of timeline) allBases.add(e.basis);
	}

	const columnBases = timeline.map((e) => t.basisShort[pointBasisBySlug.get(e.slug) ?? e.basis]);
	const hasMixedBases = allBases.size > 1;
	const singleBasisShort = hasMixedBases
		? t.election.mixedBasisLabel
		: allBases.size === 1
			? t.basisShort[[...allBases][0]]
			: "";

	return { hasMixedBases, singleBasisShort, columnBases };
}

/** Build a CSV data URI for wide year-column party series, always including counting basis. */
export function buildWideSeriesCsvHref(params: {
	readonly prefixHeaders: readonly string[];
	readonly timeline: readonly TimelineElectionInfo[];
	readonly basisSummary: SeriesBasisSummary;
	readonly rows: readonly {
		readonly prefixValues: readonly (string | number | null)[];
		readonly cells: readonly {
			readonly rawShare: number | null;
			readonly rawVotes: number | null;
			readonly basisLabel?: string | null;
		}[];
	}[];
	readonly locale: Locale;
}): string {
	const t = copy[params.locale];
	const basisCol = t.election.csvColBasis;
	const votesUnit = t.election.votesUnit;

	const headers = params.basisSummary.hasMixedBases
		? [
				...params.prefixHeaders,
				...params.timeline.flatMap((e) => [`${e.label} (%)`, `${e.label} (${votesUnit})`, `${e.label} (${basisCol})`]),
			]
		: [
				...params.prefixHeaders,
				...params.timeline.flatMap((e) => [`${e.label} (%)`, `${e.label} (${votesUnit})`]),
				basisCol,
			];

	const csvRows = params.rows.map((r) =>
		params.basisSummary.hasMixedBases
			? [
					...r.prefixValues,
					...r.cells.flatMap((c, idx) => [
						c.rawShare,
						c.rawVotes,
						c.basisLabel ?? params.basisSummary.columnBases[idx],
					]),
				]
			: [...r.prefixValues, ...r.cells.flatMap((c) => [c.rawShare, c.rawVotes]), params.basisSummary.singleBasisShort],
	);

	return csvDataHref(serializeCsv({ headers, rows: csvRows }));
}

// Conservative classification: only unambiguous "did not stand / first time"
// reasons get the short "neu" / "new" label. Ambiguous reasons such as
// "keine Stimmen ... oder nicht angetreten" ("no votes ... or did not stand")
// stay "keine Angabe" / "not stated" so the short label never over-claims.
const NEW_PARTY_DE_RE = /^(?:trat\b[^\n]*\bnicht\s+an|erstmals\s+angetreten)\b/i;
const NEW_PARTY_EN_RE = /^(?:did\s+not\s+stand|stood\s+for\s+the\s+first\s+time|first\s+time)\b/i;
const PLAIN_NEW_PARTY_DE_RE = /^(?:trat\s+bei\s+der\s+[^.,;:\n]+\s+nicht\s+an|erstmals\s+angetreten)\.?$/i;
const PLAIN_NEW_PARTY_EN_RE =
	/^(?:did\s+not\s+stand\s+(?:in|at)\s+the\s+[^.,;:\n]+|stood\s+for\s+the\s+first\s+time)\.?$/i;
const AMBIGUOUS_ZERO_RE = /\bkeine\s+stimmen\b|\bno\s+votes\b/i;

/** Whether an API comparison.reason unambiguously states the party did not stand previously. */
export function isNewPartyReason(reason: Text | null | undefined): boolean {
	if (!reason) return false;
	if (AMBIGUOUS_ZERO_RE.test(reason.de) || AMBIGUOUS_ZERO_RE.test(reason.en)) return false;
	return NEW_PARTY_DE_RE.test(reason.de.trim()) || NEW_PARTY_EN_RE.test(reason.en.trim());
}

/** Whether a new-party reason says nothing beyond "did not stand in that previous election". */
export function isPlainNewPartyReason(reason: Text | null | undefined): boolean {
	if (!isNewPartyReason(reason) || !reason) return false;
	return PLAIN_NEW_PARTY_DE_RE.test(reason.de.trim()) && PLAIN_NEW_PARTY_EN_RE.test(reason.en.trim());
}
