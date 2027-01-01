// Pure zero-arithmetic helpers for ElectionView navigation links.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ContestResult, Council, ElectionDetail, History } from "./api/client.ts";
import { isoYear } from "./format.ts";
import { councilPath, distinctSeriesContests, historyPath, historyYearToken, pointsWithContest } from "./pages.ts";

/**
 * Resolve the follow-on "over the years" link for an election.
 * Seats-only elections never link to a vote history that lacks them; municipal
 * seats-only elections link only to the council section that actually holds them.
 */
export function resolveElectionHistoryLink(params: {
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult | null;
	readonly history?: History;
	readonly council?: Council | null;
	readonly locale: Locale;
}): { href: string; label: string } | null {
	const { detail, activeContest, history, council = null, locale } = params;
	const t = copy[locale];
	const fr = t.findings.rows;
	const kind = detail.election.kind;

	const isSeatsOnly =
		detail.election.coverage === "seats_only" || (detail.result.length === 0 && detail.seats !== null);
	if (isSeatsOnly) {
		if (kind === "municipal_council" && council) {
			const slug = detail.election.slug;
			let earliestDate = detail.election.date;
			for (const entry of council.earlier) {
				if (entry.date < earliestDate) earliestDate = entry.date;
			}
			const sinceLabel = fill(fr.historySinceLink, { year: isoYear(earliestDate) });
			if (council.earlier.some((entry) => entry.election === slug)) {
				return {
					href: `${councilPath(locale)}#earlier-heading`,
					label: sinceLabel,
				};
			}
			if (council.election === slug) {
				return {
					href: `${councilPath(locale)}#council-seats-heading`,
					label: sinceLabel,
				};
			}
		}
		return null;
	}

	if (!history || history.turnout.points.length === 0) return null;
	const inHistory = history.turnout.points.some((pt) => pt.election === detail.election.slug);
	if (!inHistory) return null;

	const firstPt = history.turnout.points[0];
	const sinceLabel = fill(fr.historySinceLink, { year: isoYear(firstPt.date) });

	const contests = distinctSeriesContests(history.series);
	const leadingContest = contests[0];
	const matchingContest =
		activeContest &&
		(activeContest.kind === "first_vote" || activeContest.kind === "second_vote" || activeContest.kind === "single") &&
		contests.includes(activeContest.kind)
			? activeContest.kind
			: leadingContest;
	const isLeading = !matchingContest || matchingContest === leadingContest;
	const baseHref = historyPath(locale, kind, matchingContest, isLeading);
	const contestPoints = matchingContest
		? pointsWithContest(history.turnout.points, history.series, matchingContest)
		: history.turnout.points;
	const isLatest = contestPoints.at(-1)?.election === detail.election.slug;
	const hasSeries =
		matchingContest !== undefined && history.series.some((s) => s.contest === matchingContest && !s.folded);
	if (!isLatest && hasSeries && contestPoints.some((p) => p.election === detail.election.slug)) {
		const allToken = locale === "de" ? "alle" : "all";
		const yearToken = historyYearToken(history.turnout.points, detail.election.slug);
		return { href: `${baseHref}#${allToken}-${yearToken}`, label: sinceLabel };
	}
	return { href: baseHref, label: sinceLabel };
}
