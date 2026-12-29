// CSV builders for overall election results and council seat distributions.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import type { ContestResult, ElectionDetail } from "./api/client.ts";
import { csvDataHref, electionCsvFileName, serializeCsv } from "./csv.ts";
import { contestOrdinalInKind } from "./pages.ts";

/** Build a fallback CSV download for elections without places (overall contest table). */
export function buildOverallResultsCsv(
	detail: ElectionDetail,
	activeContest: ContestResult,
	locale: Locale,
	activeContestIndex?: number,
): { csvHref: string; csvFileName: string } {
	const t = copy[locale];
	const resolvedIdx = activeContestIndex ?? detail.result.indexOf(activeContest);
	const { ordinal, totalOfKind } =
		resolvedIdx >= 0 ? contestOrdinalInKind(detail.result, resolvedIdx) : { ordinal: 1, totalOfKind: 1 };
	const csvContestSuffix = totalOfKind > 1 ? `${activeContest.kind}-${ordinal}` : activeContest.kind;
	const headers = [
		t.election.colGroup,
		t.election.csvColPartyKey,
		"%",
		t.election.votesUnit,
		t.election.csvColPointsChange,
		t.election.csvColVotesChange,
	];
	const rows = activeContest.options.map((opt) => [
		opt.printed_name,
		opt.party_key,
		opt.share_percent,
		opt.votes,
		opt.comparison.points,
		opt.comparison.votes,
	]);
	return {
		csvHref: csvDataHref(serializeCsv({ headers, rows })),
		csvFileName: electionCsvFileName(locale, detail.election.slug, csvContestSuffix),
	};
}

/** Build a CSV download for the seat distribution table (used on seats_only elections). */
export function buildSeatsCsv(detail: ElectionDetail, locale: Locale): { csvHref: string; csvFileName: string } | null {
	if (!detail.seats) return null;
	const t = copy[locale];
	const headers = [t.election.colGroup, t.election.csvColPartyKey, t.election.colSeats, t.election.colDirectSeats];
	const rows = detail.seats.groups.map((g) => [g.name, g.party_key, g.seats, g.direct_seats]);
	return {
		csvHref: csvDataHref(serializeCsv({ headers, rows })),
		csvFileName: electionCsvFileName(locale, detail.election.slug, "seats"),
	};
}
