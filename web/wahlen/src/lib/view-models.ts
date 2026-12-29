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
	ElectionKind,
	ElectionRef,
	OptionResult,
	Party,
	PlaceResult,
	PlacesPartySpread,
	ReferenceContestResult,
	UnitResult,
} from "./api/client.ts";
import { csvDataHref, electionCsvFileName, serializeCsv } from "./csv.ts";
import { formatCount, formatPercent, formatSharePercent, readableUnitNumber } from "./format.ts";
import { contestOrdinalInKind, pickLeadingContestIndex, placePath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";

export interface StrongestEntry {
	label: string;
	shareText: string;
	votesText: string;
	hasVotes: boolean;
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
	subLabel?: string;
	rawShare: number | null;
	rawVotes: number | null;
}

export interface PlaceTableRow {
	id: string;
	label: string;
	href?: string;
	kind: "yardstick" | "reference" | "place" | "district" | "postal";
	basis: Basis;
	basisBadge?: string;
	postalVotersText?: string;
	secondaryInlineText?: string;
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
	hasMixedBases: boolean;
	basisLabel: string;
	missingYardstickNote: string | null;
	csvIncludesFolded: boolean;
	parties: PlacePartyColumn[];
	rows: PlaceTableRow[];
	primaryTurnoutHeader: string;
	secondaryTurnoutHeader: string;
	hasSecondaryTurnout: boolean;
	csvHref: string;
	csvFileName: string;
}

export function pickLeadingContest(detail: ElectionDetail): ContestResult | null {
	return detail.result[pickLeadingContestIndex(detail.result)] ?? null;
}

export function pickContest(
	detail: ElectionDetail,
	contestKind?: ContestResult["kind"],
	contestIndex?: number,
): ContestResult | null {
	if (contestIndex !== undefined && detail.result[contestIndex]) {
		return detail.result[contestIndex];
	}
	if (contestKind) {
		const exact = detail.result.find((c) => c.kind === contestKind);
		if (exact) return exact;
	}
	return pickLeadingContest(detail);
}

function findMatchingContest(
	contests: readonly ContestResult[],
	target: ContestResult,
	ordinalInKind = 1,
): ContestResult | undefined {
	const sameKind = contests.filter((c) => c.kind === target.kind);
	if (sameKind.length <= 1) return sameKind[0];
	if (target.question !== null) {
		const byQuestion = sameKind.find((c) => c.question === target.question);
		if (byQuestion) return byQuestion;
	}
	const seen: ContestResult[] = [];
	for (const item of sameKind) {
		if (seen.push(item) === ordinalInKind) return item;
	}
	return sameKind[0];
}

export function optionLookupKey(option: Pick<OptionResult, "kind" | "party_key" | "printed_name">): string {
	return `${option.kind}\0${option.party_key ?? ""}\0${option.printed_name}`;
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
		shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
		votesText: formatCount(opt.votes, locale),
		hasVotes: opt.votes !== null,
		colourClass: resolvePartyColourClass(opt.party_key, partyMap),
	}));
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
			shareText: formatSharePercent(match?.share_percent, match?.votes, locale),
			votesText: formatCount(match?.votes, locale),
			rawShare: match?.share_percent ?? null,
			rawVotes: match?.votes ?? null,
		};
	});
}

function formatSecondaryInline(
	withCardPercent: number | null | undefined,
	withCard: number | null | undefined,
	locale: Locale,
): string | undefined {
	const t = copy[locale].election;
	const hasPct = withCardPercent !== null && withCardPercent !== undefined;
	const hasCount = withCard !== null && withCard !== undefined;
	if (!hasPct && !hasCount) return undefined;
	if (hasPct && hasCount) {
		return fill(t.phoneSecondaryBoth, {
			label: t.colWithCard,
			percent: formatPercent(withCardPercent, locale),
			count: formatCount(withCard, locale),
		});
	}
	if (hasPct) {
		return fill(t.phoneSecondaryPercent, {
			label: t.colWithCard,
			percent: formatPercent(withCardPercent, locale),
		});
	}
	return fill(t.phoneSecondaryCount, {
		label: t.colWithCard,
		count: formatCount(withCard, locale),
	});
}

function buildTurnoutCells(
	contest: ContestResult | undefined,
	rowBasis: Basis,
	locale: Locale,
): Pick<
	PlaceTableRow,
	| "postalVotersText"
	| "secondaryInlineText"
	| "primaryTurnoutText"
	| "primaryVotersText"
	| "secondaryTurnoutText"
	| "secondaryCountText"
	| "rawPrimaryTurnout"
	| "rawVoters"
	| "rawSecondaryTurnout"
	| "rawSecondaryCount"
> {
	const t = copy[locale];
	const to = contest?.turnout;
	const secondaryInlineText = formatSecondaryInline(to?.with_card_percent, to?.with_card, locale);
	// Postal districts never belong in the ballot-box column (L2): leave the
	// primary turnout/voters cell blank and surface postal voters separately.
	if (rowBasis === "postal") {
		return {
			postalVotersText:
				to?.voters !== null && to?.voters !== undefined
					? fill(t.election.postalVotersMeta, { voters: formatCount(to.voters, locale) })
					: "",
			secondaryInlineText,
			primaryTurnoutText: "",
			primaryVotersText: "",
			secondaryTurnoutText: formatPercent(to?.with_card_percent, locale),
			secondaryCountText: formatCount(to?.with_card, locale),
			rawPrimaryTurnout: null,
			rawVoters: to?.voters ?? null,
			rawSecondaryTurnout: to?.with_card_percent ?? null,
			rawSecondaryCount: to?.with_card ?? null,
		};
	}

	const primaryPct =
		rowBasis === "ballot_box"
			? (to?.ballot_box_percent ?? null)
			: rowBasis === "all"
				? (to?.turnout_percent ?? null)
				: null;
	return {
		secondaryInlineText,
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

function buildReferenceCells(params: {
	readonly options: readonly OptionResult[];
	readonly areaKey: string;
	readonly refContest: ReferenceContestResult;
	readonly yardstickContest: ContestResult | null;
	readonly spreads: readonly PlacesPartySpread[];
	readonly locale: Locale;
}): PlaceCell[] {
	const { options, areaKey, refContest, yardstickContest, spreads, locale } = params;
	const yardstickByKey = new Map((yardstickContest?.options ?? []).map((opt) => [optionLookupKey(opt), opt]));
	const refOptByPartyKey = new Map(
		refContest.options.filter((o) => o.party_key !== null).map((o) => [o.party_key as string, o]),
	);
	return options.map((opt) => {
		const shortName = opt.printed_short ?? opt.printed_name;
		const spread =
			(opt.party_key ? spreads.find((s) => s.party_key === opt.party_key) : undefined) ??
			spreads.find((s) => s.printed_name === opt.printed_name);
		const spreadRef = spread?.references.find((r) => r.area_key === areaKey);
		const yardAgainst = yardstickByKey.get(optionLookupKey(opt))?.against?.find((a) => a.area_key === areaKey);
		const directRef = opt.party_key ? refOptByPartyKey.get(opt.party_key) : undefined;
		const rawShare = spreadRef?.share_percent ?? yardAgainst?.share_percent ?? directRef?.share_percent ?? null;
		const rawVotes = spreadRef?.votes ?? directRef?.votes ?? null;
		const refName = spreadRef?.name ?? yardAgainst?.name ?? directRef?.printed_short ?? null;
		return {
			shareText: formatSharePercent(rawShare, rawVotes, locale),
			votesText: formatCount(rawVotes, locale),
			subLabel: refName && refName !== shortName ? refName : undefined,
			rawShare,
			rawVotes,
		};
	});
}

function buildReferenceRow(params: {
	readonly ref: ElectionDetail["references"][number];
	readonly activeContest: ContestResult;
	readonly visibleOptions: readonly OptionResult[];
	readonly yardstickContest: ContestResult | null;
	readonly yardstickBasis: "all" | "ballot_box";
	readonly spreads: readonly PlacesPartySpread[];
	readonly locale: Locale;
}): { row: PlaceTableRow; csvCells: PlaceCell[] } | null {
	const { ref, activeContest, visibleOptions, yardstickContest, yardstickBasis, spreads, locale } = params;
	const refContest = (yardstickBasis === "ballot_box" ? ref.ballot_box_result : ref.result).find(
		(c) => c.kind === activeContest.kind,
	);
	if (!refContest) return null;
	const fr = copy[locale].findings.rows;
	const rowId = `reference-${ref.area.key}`;
	const label = fill(yardstickBasis === "ballot_box" ? fr.refRowLabelBallotBox : fr.refRowLabelTotal, {
		area: ref.area.name[locale],
	});
	const makeCells = (opts: readonly OptionResult[]) =>
		buildReferenceCells({ options: opts, areaKey: ref.area.key, refContest, yardstickContest, spreads, locale });
	const to = refContest.turnout;
	const primaryPct = yardstickBasis === "ballot_box" ? (to.ballot_box_percent ?? null) : (to.turnout_percent ?? null);
	const row: PlaceTableRow = {
		id: rowId,
		label,
		kind: "reference",
		basis: yardstickBasis,
		cells: makeCells(visibleOptions),
		secondaryInlineText: formatSecondaryInline(to.with_card_percent, to.with_card, locale),
		primaryTurnoutText: formatPercent(primaryPct, locale),
		primaryVotersText: formatCount(to.voters, locale),
		secondaryTurnoutText: formatPercent(to.with_card_percent, locale),
		secondaryCountText: formatCount(to.with_card, locale),
		rawPrimaryTurnout: primaryPct,
		rawVoters: to.voters,
		rawSecondaryTurnout: to.with_card_percent,
		rawSecondaryCount: to.with_card,
	};
	return { row, csvCells: makeCells(activeContest.options) };
}

/** Build the places table model (yardstick, references, places, child districts, postal units, and CSV). */
export function buildPlacesTable(
	detail: ElectionDetail,
	activeContest: ContestResult,
	parties: readonly Party[],
	locale: Locale,
	activeContestIndex?: number,
	linkedPlaceSlugs?: ReadonlySet<string>,
): PlacesTableModel | null {
	if (detail.places.length === 0) return null;

	const t = copy[locale];
	const resolvedIdx = activeContestIndex ?? detail.result.indexOf(activeContest);
	const { ordinal, totalOfKind } =
		resolvedIdx >= 0 ? contestOrdinalInKind(detail.result, resolvedIdx) : { ordinal: 1, totalOfKind: 1 };
	const csvContestSuffix = totalOfKind > 1 ? `${activeContest.kind}-${ordinal}` : activeContest.kind;
	const partyMap = indexParties(parties);
	const uniquePlaceBases = new Set(detail.places.map((p) => p.basis));
	const hasMixedBases = uniquePlaceBases.size > 1;
	const hasBallotBoxPlaces = uniquePlaceBases.has("ballot_box");
	const yardstickBasis: Basis = hasBallotBoxPlaces ? "ballot_box" : detail.places[0].basis;
	const useBallotBoxHeader = yardstickBasis === "ballot_box";

	// Screen columns: every non-folded option (no artificial cap); CSV carries every option, folded too (L5).
	const visibleOptions = activeContest.options.filter((opt) => !opt.folded);
	const csvIncludesFolded = activeContest.options.some((opt) => opt.folded);
	const toPartyCol = (opt: OptionResult): PlacePartyColumn => ({
		key: optionLookupKey(opt),
		shortName: opt.printed_short ?? opt.printed_name,
		fullName: opt.printed_name,
		colourClass: resolvePartyColourClass(opt.party_key, partyMap),
	});
	const partyCols: PlacePartyColumn[] = visibleOptions.map(toPartyCol);
	const allCsvPartyCols: PlacePartyColumn[] = activeContest.options.map(toPartyCol);

	// M4: never substitute the municipality total for a missing ballot-box result.
	const yardstickContest = useBallotBoxHeader
		? (findMatchingContest(detail.ballot_box_result, activeContest, ordinal) ?? null)
		: activeContest;
	const missingYardstickNote = useBallotBoxHeader && !yardstickContest ? t.election.missingYardstickNote : null;
	const yardstickLabel = fill(useBallotBoxHeader ? t.election.yardstickBallotBox : t.election.yardstickTotal, {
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

	const rows: PlaceTableRow[] = [];
	const csvRowCells = new Map<string, PlaceCell[]>();
	// The page shortens a district's number, the download keeps it as printed.
	const csvUnitNumbers = new Map<string, string>();

	if (yardstickContest) {
		rows.push({
			id: "yardstick",
			label: yardstickLabel,
			kind: "yardstick",
			basis: yardstickBasis,
			cells: buildPlaceCells(partyCols, yardstickContest, locale),
			...buildTurnoutCells(yardstickContest, yardstickBasis, locale),
		});
		csvRowCells.set("yardstick", buildPlaceCells(allCsvPartyCols, yardstickContest, locale));
	}

	if (!hasMixedBases && (yardstickBasis === "ballot_box" || yardstickBasis === "all")) {
		const sameKindPf = (detail.places_findings ?? []).filter((item) => item.contest === activeContest.kind);
		const spreads = (sameKindPf.at(ordinal === 1 ? 0 : -1) ?? sameKindPf[0])?.parties ?? [];
		for (const ref of detail.references) {
			const built = buildReferenceRow({
				ref,
				activeContest,
				visibleOptions,
				yardstickContest,
				yardstickBasis,
				spreads,
				locale,
			});
			if (!built) continue;
			rows.push(built.row);
			csvRowCells.set(built.row.id, built.csvCells);
		}
	}

	for (const [placeIdx, place] of (detail.places as readonly PlaceResult[]).entries()) {
		const placeContest = findMatchingContest(place.contests, activeContest, ordinal);
		const childUnits =
			place.unit_numbers.length > 1
				? place.unit_numbers.map((num) => unitsByNumber.get(num)).filter((u): u is UnitResult => u !== undefined)
				: [];

		const toggleIdx = childUnits.length > 0 ? placeIdx : undefined;
		const rowBasisBadge = hasMixedBases && place.basis !== yardstickBasis ? t.basisShort[place.basis] : undefined;
		const placeRowId = `place-${place.slug}`;

		rows.push({
			id: placeRowId,
			label: place.name,
			href: !linkedPlaceSlugs || linkedPlaceSlugs.has(place.slug) ? placePath(locale, place.slug) : undefined,
			kind: "place",
			basis: place.basis,
			basisBadge: rowBasisBadge,
			toggleIndex: toggleIdx,
			districtCount: childUnits.length > 0 ? childUnits.length : undefined,
			cells: buildPlaceCells(partyCols, placeContest, locale),
			...buildTurnoutCells(placeContest, place.basis, locale),
		});
		csvRowCells.set(placeRowId, buildPlaceCells(allCsvPartyCols, placeContest, locale));

		for (const unit of childUnits) {
			const unitContest = findMatchingContest(unit.contests, activeContest, ordinal);
			const unitTitle = unit.printed_name
				? `${readableUnitNumber(unit.number)} · ${unit.printed_name}`
				: fill(t.election.districtUnitFallback, { number: readableUnitNumber(unit.number) });
			const unitRowId = `unit-${place.slug}-${unit.number}`;
			rows.push({
				id: unitRowId,
				label: unitTitle,
				kind: "district",
				basis: unit.basis,
				basisBadge: unit.basis !== place.basis ? t.basisShort[unit.basis] : undefined,
				parentToggleIndex: toggleIdx,
				cells: buildPlaceCells(partyCols, unitContest, locale),
				...buildTurnoutCells(unitContest, unit.basis, locale),
			});
			csvRowCells.set(unitRowId, buildPlaceCells(allCsvPartyCols, unitContest, locale));
			csvUnitNumbers.set(unitRowId, unit.number);
		}
	}

	for (const postal of postalUnits) {
		const postalContest = findMatchingContest(postal.contests, activeContest, ordinal);
		const postalNumber = readableUnitNumber(postal.number);
		let postalLabel: string = t.election.postalSectionLabel;
		if (postal.printed_name) postalLabel = `${postal.printed_name} (${postalNumber})`;
		else if (postalUnits.length > 1) postalLabel = fill(t.election.postalUnitFallback, { number: postalNumber });
		const postalRowId = `postal-${postal.number}`;
		rows.push({
			id: postalRowId,
			label: postalLabel,
			kind: "postal",
			basis: postal.basis,
			cells: buildPlaceCells(partyCols, postalContest, locale),
			...buildTurnoutCells(postalContest, postal.basis, locale),
		});
		csvRowCells.set(postalRowId, buildPlaceCells(allCsvPartyCols, postalContest, locale));
		csvUnitNumbers.set(postalRowId, postal.number);
	}

	const primaryTurnoutHeader = useBallotBoxHeader ? t.election.colBallotBox : t.election.colTurnoutAll;
	const secondaryTurnoutHeader = t.election.colWithCard;
	const hasSecondaryTurnout = rows.some((r) => r.rawSecondaryTurnout !== null || r.rawSecondaryCount !== null);

	const csvHeaders = [
		t.election.colPlace,
		t.election.csvColUnitNumber,
		t.election.csvColBasis,
		...allCsvPartyCols.flatMap((p) => [`${p.shortName} (%)`, `${p.shortName} (${t.election.votesUnit})`]),
		`${primaryTurnoutHeader} (%)`,
		t.election.colVoters,
		...(hasSecondaryTurnout ? [`${secondaryTurnoutHeader} (%)`, secondaryTurnoutHeader] : []),
	];
	const csvRows = rows.map((r) => {
		const fullCells = csvRowCells.get(r.id) ?? r.cells;
		return [
			r.label,
			csvUnitNumbers.get(r.id),
			t.basisShort[r.basis],
			...fullCells.flatMap((c) => [c.rawShare, c.rawVotes]),
			r.rawPrimaryTurnout,
			r.rawVoters,
			...(hasSecondaryTurnout ? [r.rawSecondaryTurnout, r.rawSecondaryCount] : []),
		];
	});

	return {
		basis: yardstickBasis,
		hasMixedBases,
		basisLabel: hasMixedBases ? t.election.mixedBasisLabel : t.basisShort[yardstickBasis],
		missingYardstickNote,
		csvIncludesFolded,
		parties: partyCols,
		rows,
		primaryTurnoutHeader,
		secondaryTurnoutHeader,
		hasSecondaryTurnout,
		csvHref: csvDataHref(serializeCsv({ headers: csvHeaders, rows: csvRows })),
		csvFileName: electionCsvFileName(locale, detail.election.slug, csvContestSuffix),
	};
}

/** The label of a gap: only a council's gap can say that its seats are known. */
export function gapMissingLabel(kind: ElectionKind, missing: string, locale: Locale): string {
	const t = copy[locale];
	const hasSeats = kind === "municipal_council" || kind === "district_council";
	if (missing === "votes" && !hasSeats) return t.missingVotesOnly;
	return t.missing[missing] ?? missing;
}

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

export function buildElectionTitleIndex(elections: readonly ElectionRef[], locale: Locale): Map<string, string> {
	return new Map(elections.map((ref) => [ref.slug, ref.title[locale]]));
}
