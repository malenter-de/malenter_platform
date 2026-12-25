// Pure view-model shapers for the elections portal.
// Zero arithmetic: every share, vote count, turnout percentage and comparison
// comes directly from the validated read-API answers.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Basis,
	ContestResult,
	ElectionDetail,
	ElectionRef,
	OptionResult,
	Party,
	PlaceResult,
	UnitResult,
} from "./api/client.ts";
import { csvDataHref, electionCsvFileName, serializeCsv } from "./csv.ts";
import { formatCount, formatPercent, formatPoints, formatSignedCount } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";

export interface BarItem {
	id: string;
	shortName: string;
	fullName: string;
	colourClass: string;
	sharePercent: number | null;
	shareText: string;
	votesText: string;
	votesUnit: string;
	comparisonText: string | null;
	comparisonReason: string | null;
	folded: boolean;
}

export interface StrongestEntry {
	label: string;
	shareText: string;
	votesText: string;
	colourClass: string;
}

export interface PlacePartyColumn {
	key: string;
	shortName: string;
	fullName: string;
	colourClass: string;
}

export interface PlaceCell {
	shareText: string;
	votesText: string;
	rawShare: number | null;
	rawVotes: number | null;
}

export interface PlaceTableRow {
	id: string;
	label: string;
	kind: "yardstick" | "place" | "district" | "postal";
	parentToggleIndex?: number;
	toggleIndex?: number;
	districtCount?: number;
	cells: PlaceCell[];
	primaryTurnoutText: string;
	primaryVotersText: string;
	secondaryTurnoutText: string;
	secondaryCountText: string;
	rawPrimaryTurnout: number | null;
	rawVoters: number | null;
	rawSecondaryTurnout: number | null;
	rawSecondaryCount: number | null;
}

export interface PlacesTableModel {
	basis: Basis;
	basisLabel: string;
	parties: PlacePartyColumn[];
	rows: PlaceTableRow[];
	primaryTurnoutHeader: string;
	secondaryTurnoutHeader: string;
	hasSecondaryTurnout: boolean;
	csvHref: string;
	csvFileName: string;
}

export function pickLeadingContest(detail: ElectionDetail): ContestResult | null {
	return detail.result.find((c) => c.leads) ?? detail.result[0] ?? null;
}

export function pickContest(detail: ElectionDetail, contestKind?: ContestResult["kind"]): ContestResult | null {
	if (contestKind) {
		const exact = detail.result.find((c) => c.kind === contestKind);
		if (exact) return exact;
	}
	return pickLeadingContest(detail);
}

export function optionLookupKey(option: Pick<OptionResult, "party_key" | "printed_name">): string {
	return option.party_key ?? option.printed_name;
}

export function buildBarItems(
	contest: ContestResult,
	parties: readonly Party[],
	locale: Locale,
	electionTitlesBySlug: ReadonlyMap<string, string>,
	includeComparison: boolean,
): BarItem[] {
	const t = copy[locale];
	const partyMap = indexParties(parties);

	return contest.options.map((opt, idx) => {
		const shortName = opt.printed_short ?? opt.printed_name;
		const votesText = opt.votes !== null ? formatCount(opt.votes, locale) : t.election.notReported;
		const votesUnit = opt.votes === 1 ? t.election.voteSingular : t.election.votesUnit;
		let comparisonText: string | null = null;
		let comparisonReason: string | null = null;

		if (includeComparison) {
			if (opt.comparison.reason !== null) {
				comparisonReason = opt.comparison.reason[locale];
			} else if (opt.comparison.points !== null || opt.comparison.votes !== null) {
				const parts: string[] = [];
				if (opt.comparison.points !== null) parts.push(formatPoints(opt.comparison.points, locale));
				if (opt.comparison.votes !== null) {
					parts.push(`${formatSignedCount(opt.comparison.votes, locale)} ${t.election.votesUnit}`);
				}
				const refTitle = opt.comparison.with
					? (electionTitlesBySlug.get(opt.comparison.with) ?? opt.comparison.with)
					: null;
				const suffix = refTitle ? ` (${fill(t.election.comparedWith, { title: refTitle })})` : "";
				comparisonText = `${parts.join(" · ")}${suffix}`;
			}
		}

		return {
			id: `opt-${idx}`,
			shortName,
			fullName: opt.printed_name,
			colourClass: resolvePartyColourClass(opt.party_key, partyMap),
			sharePercent: opt.share_percent,
			shareText: formatPercent(opt.share_percent, locale),
			votesText,
			votesUnit,
			comparisonText,
			comparisonReason,
			folded: opt.folded,
		};
	});
}

export function buildStrongestThree(
	detail: ElectionDetail,
	parties: readonly Party[],
	locale: Locale,
): StrongestEntry[] {
	const partyMap = indexParties(parties);
	const contest = pickLeadingContest(detail);
	if (!contest) return [];
	return contest.options.slice(0, 3).map((opt) => ({
		label: opt.printed_short ?? opt.printed_name,
		shareText: formatPercent(opt.share_percent, locale),
		votesText: formatCount(opt.votes, locale),
		colourClass: resolvePartyColourClass(opt.party_key, partyMap),
	}));
}

export function formatHomeTurnoutLine(contest: ContestResult, locale: Locale): string {
	const t = copy[locale];
	const to = contest.turnout;
	if (to.basis === "all" && to.turnout_percent !== null && to.voters !== null && to.entitled !== null) {
		return fill(t.home.turnoutAll, {
			percent: formatPercent(to.turnout_percent, locale),
			voters: formatCount(to.voters, locale),
			entitled: formatCount(to.entitled, locale),
		});
	}
	if (to.basis === "ballot_box" && to.ballot_box_percent !== null && to.voters !== null && to.entitled !== null) {
		return fill(t.home.turnoutBallotBox, {
			percent: formatPercent(to.ballot_box_percent, locale),
			voters: formatCount(to.voters, locale),
			entitled: formatCount(to.entitled, locale),
		});
	}
	if (to.basis === "without_postal" && to.voters !== null) {
		return fill(t.home.turnoutWithoutPostal, {
			voters: formatCount(to.voters, locale),
			basis: t.basisShort[to.basis],
		});
	}
	return t.home.turnoutFallback;
}

function buildPlaceCells(
	columns: readonly PlacePartyColumn[],
	contest: ContestResult | undefined,
	locale: Locale,
): PlaceCell[] {
	const byKey = new Map((contest?.options ?? []).map((opt) => [optionLookupKey(opt), opt]));
	return columns.map((col) => {
		const match = byKey.get(col.key);
		return {
			shareText: formatPercent(match?.share_percent, locale),
			votesText: formatCount(match?.votes, locale),
			rawShare: match?.share_percent ?? null,
			rawVotes: match?.votes ?? null,
		};
	});
}

function buildTurnoutCells(
	contest: ContestResult | undefined,
	useBallotBox: boolean,
	locale: Locale,
): Pick<
	PlaceTableRow,
	| "primaryTurnoutText"
	| "primaryVotersText"
	| "secondaryTurnoutText"
	| "secondaryCountText"
	| "rawPrimaryTurnout"
	| "rawVoters"
	| "rawSecondaryTurnout"
	| "rawSecondaryCount"
> {
	const to = contest?.turnout;
	const primaryPct = useBallotBox ? (to?.ballot_box_percent ?? null) : (to?.turnout_percent ?? null);
	return {
		primaryTurnoutText: formatPercent(primaryPct, locale),
		primaryVotersText: formatCount(to?.voters, locale),
		secondaryTurnoutText: formatPercent(to?.with_card_percent, locale),
		secondaryCountText: formatCount(to?.with_card, locale),
		rawPrimaryTurnout: primaryPct,
		rawVoters: to?.voters ?? null,
		rawSecondaryTurnout: to?.with_card_percent ?? null,
		rawSecondaryCount: to?.with_card ?? null,
	};
}

/** Build the places table model (yardstick, places, child districts, postal units, and CSV). */
export function buildPlacesTable(
	detail: ElectionDetail,
	activeContest: ContestResult,
	parties: readonly Party[],
	locale: Locale,
): PlacesTableModel | null {
	if (detail.places.length === 0) return null;

	const t = copy[locale];
	const partyMap = indexParties(parties);
	const placeBasis: Basis = detail.places[0].basis;
	const useBallotBox = placeBasis === "ballot_box";

	// Columns: all non-folded options of the active municipality contest (capped cleanly at 12 for CSS picker).
	const visibleOptions = activeContest.options.filter((opt) => !opt.folded).slice(0, 12);
	const partyCols: PlacePartyColumn[] = visibleOptions.map((opt) => ({
		key: optionLookupKey(opt),
		shortName: opt.printed_short ?? opt.printed_name,
		fullName: opt.printed_name,
		colourClass: resolvePartyColourClass(opt.party_key, partyMap),
	}));

	const yardstickContest = useBallotBox
		? (detail.ballot_box_result.find((c) => c.kind === activeContest.kind) ?? activeContest)
		: activeContest;
	const yardstickLabel = fill(useBallotBox ? t.election.yardstickBallotBox : t.election.yardstickTotal, {
		municipality: detail.area.name,
	});

	const unitsByNumber = new Map<string, UnitResult>();
	const postalUnits: UnitResult[] = [];
	for (const unit of detail.units) {
		if (unit.basis === "postal") {
			postalUnits.push(unit);
		} else {
			unitsByNumber.set(unit.number, unit);
		}
	}

	const rows: PlaceTableRow[] = [
		{
			id: "yardstick",
			label: yardstickLabel,
			kind: "yardstick",
			cells: buildPlaceCells(partyCols, yardstickContest, locale),
			...buildTurnoutCells(yardstickContest, useBallotBox, locale),
		},
	];

	for (const [placeIdx, place] of (detail.places as readonly PlaceResult[]).entries()) {
		const placeContest = place.contests.find((c) => c.kind === activeContest.kind);
		const childUnits =
			place.unit_numbers.length > 1
				? place.unit_numbers.map((num) => unitsByNumber.get(num)).filter((u): u is UnitResult => u !== undefined)
				: [];

		const toggleIdx = childUnits.length > 0 ? placeIdx : undefined;

		rows.push({
			id: `place-${place.slug}`,
			label: place.name,
			kind: "place",
			toggleIndex: toggleIdx,
			districtCount: childUnits.length > 0 ? childUnits.length : undefined,
			cells: buildPlaceCells(partyCols, placeContest, locale),
			...buildTurnoutCells(placeContest, useBallotBox, locale),
		});

		for (const unit of childUnits) {
			const unitContest = unit.contests.find((c) => c.kind === activeContest.kind);
			const unitTitle = unit.printed_name
				? `${unit.number} · ${unit.printed_name}`
				: fill(t.election.districtUnitFallback, { number: unit.number });
			rows.push({
				id: `unit-${place.slug}-${unit.number}`,
				label: unitTitle,
				kind: "district",
				parentToggleIndex: toggleIdx,
				cells: buildPlaceCells(partyCols, unitContest, locale),
				...buildTurnoutCells(unitContest, useBallotBox, locale),
			});
		}
	}

	for (const postal of postalUnits) {
		const postalContest = postal.contests.find((c) => c.kind === activeContest.kind);
		const postalLabel = postal.printed_name
			? `${postal.printed_name} (${postal.number})`
			: fill(t.election.postalUnitFallback, { number: postal.number });
		rows.push({
			id: `postal-${postal.number}`,
			label: postalLabel,
			kind: "postal",
			cells: buildPlaceCells(partyCols, postalContest, locale),
			...buildTurnoutCells(postalContest, useBallotBox, locale),
		});
	}

	const primaryTurnoutHeader = useBallotBox ? t.election.colBallotBox : t.election.colTurnoutAll;
	const secondaryTurnoutHeader = t.election.colWithCard;
	const hasSecondaryTurnout = rows.some((r) => r.rawSecondaryTurnout !== null || r.rawSecondaryCount !== null);

	const csvHeaders = [
		t.election.colPlace,
		"basis",
		...partyCols.flatMap((p) => [`${p.shortName} (%)`, `${p.shortName} (${t.election.votesUnit})`]),
		`${primaryTurnoutHeader} (%)`,
		t.election.colVoters,
		...(hasSecondaryTurnout ? [`${secondaryTurnoutHeader} (%)`, secondaryTurnoutHeader] : []),
	];
	const csvRows = rows.map((r) => [
		r.label,
		r.kind === "postal" ? "postal" : placeBasis,
		...r.cells.flatMap((c) => [c.rawShare, c.rawVotes]),
		r.rawPrimaryTurnout,
		r.rawVoters,
		...(hasSecondaryTurnout ? [r.rawSecondaryTurnout, r.rawSecondaryCount] : []),
	]);

	return {
		basis: placeBasis,
		basisLabel: t.basisShort[placeBasis],
		parties: partyCols,
		rows,
		primaryTurnoutHeader,
		secondaryTurnoutHeader,
		hasSecondaryTurnout,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: electionCsvFileName(locale, detail.election.slug, activeContest.kind),
	};
}

/** Build a fallback CSV download for elections without places (overall contest table). */
export function buildOverallResultsCsv(
	detail: ElectionDetail,
	activeContest: ContestResult,
	locale: Locale,
): { csvHref: string; csvFileName: string } {
	const t = copy[locale];
	const headers = [t.election.colGroup, "party_key", "%", t.election.votesUnit, "points_change", "votes_change"];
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
		csvFileName: electionCsvFileName(locale, detail.election.slug, activeContest.kind),
	};
}

export function buildElectionTitleIndex(elections: readonly ElectionRef[], locale: Locale): Map<string, string> {
	return new Map(elections.map((ref) => [ref.slug, ref.title[locale]]));
}
