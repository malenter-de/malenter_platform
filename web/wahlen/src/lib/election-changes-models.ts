// Pure zero-arithmetic view-model builder for "Gewinne und Verluste gegenüber <year>"
// on /wahl/<slug>/ (single-election horizontal diverging bars + folded options table).
// Reads pre-computed comparison fields straight from ContestResult.options[].

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, ContestResult, ElectionDetail, OptionResult } from "./api/client.ts";
import type { ElectionChangeRowInput, ElectionChangeStatus } from "./election-changes-layout.ts";
import { formatPoints, formatSignedCount, formatSignedDecimal, isoYear } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { isNewPartyReason } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface ElectionChangeReasonItem {
	readonly key: string;
	readonly partyLabels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface ElectionChangeFoldedRow {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly pointsText: string;
	readonly votesText: string;
	readonly reason: string | null;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface ElectionChangesModel {
	readonly hasComparison: boolean;
	readonly hasChartBars: boolean;
	readonly scaleMode: "points" | "count";
	readonly heading: string;
	readonly chartAriaLabel: string;
	readonly leadText: string | null;
	readonly leadSegments?: readonly TermTextSegment[];
	readonly noComparisonReason: string | null;
	readonly noComparisonReasonSegments?: readonly TermTextSegment[];
	readonly rows: readonly ElectionChangeRowInput[];
	readonly reasons: readonly ElectionChangeReasonItem[];
	readonly foldedRows: readonly ElectionChangeFoldedRow[];
	readonly foldedToggleLabel: string;
	readonly foldedLeadSegments?: readonly TermTextSegment[];
}

function resolveComparisonRefLabel(
	detail: ElectionDetail,
	contest: ContestResult,
	catalogue: Catalogue,
	locale: Locale,
): string | null {
	const slugs = new Set<string>();
	for (const opt of contest.options) {
		if (opt.comparison.points !== null || opt.comparison.votes !== null) {
			if (opt.comparison.with) slugs.add(opt.comparison.with);
		}
	}
	if (slugs.size !== 1) return null;
	const [slug] = slugs;
	const ref = catalogue.elections.find((e) => e.slug === slug);
	if (!ref) return slug;
	const refYear = isoYear(ref.date);
	if (refYear !== isoYear(detail.election.date)) return refYear;
	return ref.title[locale];
}

function pickNoComparisonReason(options: readonly OptionResult[], locale: Locale): string {
	let firstFallback: string | null = null;
	for (const opt of options) {
		if (!opt.comparison.reason) continue;
		const text = opt.comparison.reason[locale];
		if (!isNewPartyReason(opt.comparison.reason)) return text;
		firstFallback ??= text;
	}
	return firstFallback ?? copy[locale].charts.ecNoComparisonFallback;
}

/** Build the single-election gains and losses model for ElectionView. */
export function buildElectionChangesModel(params: {
	readonly detail: ElectionDetail;
	readonly contest: ContestResult;
	readonly catalogue: Catalogue;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): ElectionChangesModel {
	const { detail, contest, catalogue, locale, termTracker } = params;
	const t = copy[locale];
	const ct = t.charts;
	const partyMap = indexParties(catalogue.parties);

	const anyNumeric = contest.options.some((o) => o.comparison.points !== null || o.comparison.votes !== null);
	if (!anyNumeric) {
		const reason = pickNoComparisonReason(contest.options, locale);
		return {
			hasComparison: false,
			hasChartBars: false,
			scaleMode: "points",
			heading: ct.ecHeadingPlain,
			chartAriaLabel: ct.ecChartAriaPlain,
			leadText: null,
			noComparisonReason: reason,
			noComparisonReasonSegments: termTracker ? annotateTextWithTerms(reason, termTracker) : undefined,
			rows: [],
			reasons: [],
			foldedRows: [],
			foldedToggleLabel: "",
		};
	}

	const refLabel = resolveComparisonRefLabel(detail, contest, catalogue, locale);
	const heading = refLabel ? fill(ct.ecHeadingCompared, { ref: refLabel }) : ct.ecHeadingPlain;
	const chartAriaLabel = refLabel ? fill(ct.ecChartAria, { ref: refLabel }) : ct.ecChartAriaPlain;

	const unfolded = contest.options.filter((o) => !o.folded);
	const folded = contest.options.filter((o) => o.folded);

	const hasPoints = unfolded.some((o) => o.comparison.points !== null);
	const hasVotes = unfolded.some((o) => o.comparison.votes !== null);
	const scaleMode: "points" | "count" = hasPoints ? "points" : "count";

	const basisText = t.basis[contest.turnout.basis];
	const leadText =
		hasPoints && hasVotes
			? fill(ct.ecLeadPointsAndVotes, { basis: basisText })
			: hasPoints
				? fill(ct.ecLeadPointsOnly, { basis: basisText })
				: fill(ct.ecLeadVotesOnly, { basis: basisText });
	const leadSegments = termTracker ? annotateTextWithTerms(leadText, termTracker) : undefined;

	const reasonAcc = new Map<string, { reason: string; partyLabels: string[] }>();
	const recordReason = (partyLabel: string, reasonText: string) => {
		const existing = reasonAcc.get(reasonText);
		if (existing) {
			if (!existing.partyLabels.includes(partyLabel)) existing.partyLabels.push(partyLabel);
		} else {
			reasonAcc.set(reasonText, { reason: reasonText, partyLabels: [partyLabel] });
		}
	};

	const rows: ElectionChangeRowInput[] = unfolded.map((opt, idx) => {
		const shortName = opt.printed_short ?? opt.printed_name;
		const colourClass = resolvePartyColourClass(opt.party_key, partyMap);
		const pts = opt.comparison.points;
		const vts = opt.comparison.votes;

		if (scaleMode === "points" && pts !== null) {
			const primaryText = formatPoints(pts, locale);
			const secondaryText = vts !== null ? `${formatSignedCount(vts, locale)} ${t.election.votesUnit}` : "";
			const ariaLabel = secondaryText
				? fill(ct.ecBarAriaBoth, { party: shortName, points: primaryText, votes: secondaryText })
				: fill(ct.ecBarAriaSingle, { party: shortName, value: primaryText });
			return {
				id: `ec-${idx}`,
				shortName,
				fullName: opt.printed_name,
				colourClass,
				value: pts,
				primaryText,
				secondaryText,
				status: "value",
				statusWord: "",
				ariaLabel,
			};
		}

		if (scaleMode === "count" && vts !== null) {
			const primaryText = `${formatSignedCount(vts, locale)} ${t.election.votesUnit}`;
			return {
				id: `ec-${idx}`,
				shortName,
				fullName: opt.printed_name,
				colourClass,
				value: vts,
				primaryText,
				secondaryText: "",
				status: "value",
				statusWord: "",
				ariaLabel: fill(ct.ecBarAriaSingle, { party: shortName, value: primaryText }),
			};
		}

		// Points mode where points is null but votes is numeric: never plot votes on
		// the points scale and never draw null as zero, yet still surface the vote change.
		if (scaleMode === "points" && vts !== null) {
			const votesText = `${formatSignedCount(vts, locale)} ${t.election.votesUnit}`;
			if (opt.comparison.reason) recordReason(shortName, opt.comparison.reason[locale]);
			return {
				id: `ec-${idx}`,
				shortName,
				fullName: opt.printed_name,
				colourClass,
				value: null,
				primaryText: votesText,
				secondaryText: "",
				status: "votes_only",
				statusWord: votesText,
				ariaLabel: fill(ct.ecBarAriaSingle, { party: shortName, value: votesText }),
			};
		}

		const reasonObj = opt.comparison.reason;
		const status: ElectionChangeStatus = isNewPartyReason(reasonObj) ? "new" : "not_stated";
		const statusWord = status === "new" ? ct.glSlotNew : ct.glSlotNotStated;
		const reasonText = reasonObj ? reasonObj[locale] : statusWord;
		if (reasonObj) recordReason(shortName, reasonObj[locale]);
		return {
			id: `ec-${idx}`,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			value: null,
			primaryText: "",
			secondaryText: "",
			status,
			statusWord,
			ariaLabel: fill(ct.ecMissingAria, { party: shortName, reason: reasonText }),
		};
	});

	const uncomparedCount = rows.filter((r) => r.status !== "value").length;
	const reasons: ElectionChangeReasonItem[] = [...reasonAcc.values()].map((item) => ({
		key: item.reason,
		partyLabels: item.partyLabels,
		isShared: uncomparedCount > 1 && item.partyLabels.length >= uncomparedCount,
		reason: item.reason,
		reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
	}));

	const foldedLeadSegments =
		folded.length > 0 && termTracker ? annotateTextWithTerms(ct.ecFoldedLead, termTracker) : undefined;
	const foldedRows: ElectionChangeFoldedRow[] = folded.map((opt, idx) => {
		const shortName = opt.printed_short ?? opt.printed_name;
		const colourClass = resolvePartyColourClass(opt.party_key, partyMap);
		const pts = opt.comparison.points;
		const vts = opt.comparison.votes;
		const reason = opt.comparison.reason ? opt.comparison.reason[locale] : null;
		return {
			id: `ec-folded-${idx}`,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			pointsText: pts !== null ? formatSignedDecimal(pts, locale) : ct.readoutNoChange,
			votesText: vts !== null ? formatSignedCount(vts, locale) : ct.readoutNoChange,
			reason,
			reasonSegments: reason && termTracker ? annotateTextWithTerms(reason, termTracker) : undefined,
		};
	});

	const foldedToggleLabel =
		folded.length === 1
			? ct.ecFoldedToggleSingular
			: folded.length > 1
				? fill(ct.ecFoldedToggle, { count: folded.length })
				: "";

	return {
		hasComparison: true,
		hasChartBars: rows.some((r) => r.status === "value"),
		scaleMode,
		heading,
		chartAriaLabel,
		leadText,
		leadSegments,
		noComparisonReason: null,
		rows,
		reasons,
		foldedRows,
		foldedToggleLabel,
		foldedLeadSegments,
	};
}
