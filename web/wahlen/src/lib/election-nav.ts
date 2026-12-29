// Pure zero-arithmetic helpers for ElectionView navigation links.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { ContestResult, ElectionDetail, History } from "./api/client.ts";
import { isoYear } from "./format.ts";
import { distinctSeriesContests, historyPath, historyYearToken } from "./pages.ts";

/** Resolve the "History since <year>" link for an election, pointing to the chosen election year when not latest. */
export function resolveElectionHistoryLink(params: {
	readonly detail: ElectionDetail;
	readonly activeContest: ContestResult | null;
	readonly history?: History;
	readonly locale: Locale;
}): { href: string; label: string } {
	const { detail, activeContest, history, locale } = params;
	const t = copy[locale];
	const fr = t.findings.rows;
	const kind = detail.election.kind;
	const firstPt = history?.turnout.points[0];
	const sinceLabel = firstPt
		? fill(fr.historySinceLink, { year: isoYear(firstPt.date) })
		: fill(t.footer.links.history, { kind: t.kinds[kind] });

	if (!history || history.turnout.points.length === 0) {
		return { href: historyPath(locale, kind), label: sinceLabel };
	}
	const inHistory = history.turnout.points.some((pt) => pt.election === detail.election.slug);
	if (!inHistory) return { href: historyPath(locale, kind), label: sinceLabel };

	const contests = distinctSeriesContests(history.series);
	const leadingContest = contests[0];
	const matchingContest =
		activeContest &&
		(activeContest.kind === "first_vote" || activeContest.kind === "second_vote" || activeContest.kind === "single") &&
		contests.includes(activeContest.kind)
			? activeContest.kind
			: leadingContest;
	const isLeading = !matchingContest || matchingContest === leadingContest;
	const hasUnfolded = matchingContest ? history.series.some((s) => s.contest === matchingContest && !s.folded) : false;
	const isLatest = history.turnout.points.at(-1)?.election === detail.election.slug;
	const yearToken =
		hasUnfolded && !isLatest && history.turnout.points.length > 1
			? historyYearToken(history.turnout.points, detail.election.slug)
			: undefined;
	return { href: historyPath(locale, kind, matchingContest, isLeading, yearToken), label: sinceLabel };
}
