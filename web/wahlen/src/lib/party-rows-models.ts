// Pure zero-arithmetic view-model builder for PartyRows.svelte (Concept 3.1, 3.8, 3.9).
// Combines each party's share, votes, change against the previous election,
// municipality mark (on place pages), larger reference area mark(s), folded rest,
// vanished parties, counting basis, and optional desktop history sparkline.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	ContestResult,
	ElectionDetail,
	ElectionRef,
	ElectionReference,
	History,
	OptionResult,
	Party,
	Text,
} from "./api/client.ts";
import { buildCountingBasisModel, type CountingBasisModel, extractBallotBoxExamplePair } from "./counting-basis.ts";
import { buildVanishedSentence, resolveComparisonRefLabel, type SentenceModel } from "./finding-sentences.ts";
import { formatCount, formatSharePercent, formatSignedCount, formatSignedDecimal, isoYear } from "./format.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import type { PartyRowGeometryInput, ReferenceMarkShape } from "./party-rows-layout.ts";
import { isNewPartyReason, isPlainNewPartyReason } from "./series-tables.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface PartyRowReferenceDisplay {
	readonly areaKey: string;
	readonly areaName: string;
	readonly shape: ReferenceMarkShape;
	readonly label: string;
	readonly value: number;
}

export interface PartyRowReasonItem {
	readonly key: string;
	readonly partyLabels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export type PartyRowChangeStatus = "value" | "new" | "not_stated" | "votes_only" | "none";

export interface PartyRowItem {
	readonly id: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly folded: boolean;
	readonly sharePercent: number | null;
	readonly shareText: string;
	readonly votesLine: string;
	readonly municipalityText: string | null;
	readonly municipalityValue: number | null;
	readonly referenceItems: readonly PartyRowReferenceDisplay[];
	readonly changeStatus: PartyRowChangeStatus;
	readonly changePrimary: string;
	readonly changeSecondary: string;
	readonly changeSrUnit: string;
	readonly changeValue: number | null;
	readonly geometry: PartyRowGeometryInput;
}

export interface PartyRowsLegendArea {
	readonly areaKey: string;
	readonly name: string;
	readonly shape: ReferenceMarkShape;
}

export interface PartyRowsSparklineRefArea {
	readonly areaKey: string;
	readonly name: string;
	readonly style: "dotted" | "dashed";
	readonly legendText: string;
}

export interface PartyRowsModel {
	readonly heading: string;
	readonly countingBasis: CountingBasisModel;
	readonly hasComparison: boolean;
	readonly changeMode: "points" | "count";
	readonly colShareLabel: string;
	readonly colShareSegments?: readonly TermTextSegment[];
	readonly colChangeLabel: string;
	readonly colSparklineLabel: string | null;
	readonly hasSparklines: boolean;
	readonly timelineDates: readonly string[];
	readonly hasMunicipalityMark: boolean;
	readonly municipalityLegendLabel: string | null;
	readonly referenceAreas: readonly PartyRowsLegendArea[];
	readonly sparklineReferenceAreas: readonly PartyRowsSparklineRefArea[];
	readonly visibleRows: readonly PartyRowItem[];
	readonly foldedRows: readonly PartyRowItem[];
	readonly foldedSummary: string;
	readonly foldedAriaLabel: string;
	readonly vanishedSentence: SentenceModel | null;
	readonly noComparisonReason: string | null;
	readonly noComparisonReasonSegments?: readonly TermTextSegment[];
	readonly uncomparedReasons: readonly PartyRowReasonItem[];
	readonly foldedUncomparedReasons: readonly PartyRowReasonItem[];
	readonly referencesReason: string | null;
	readonly referencesReasonSegments?: readonly TermTextSegment[];
	readonly showPpFold: boolean;
	readonly ppFoldSegments?: readonly TermTextSegment[];
	readonly votesPerVoterNote: string | null;
	readonly votesPerVoterSegments?: readonly TermTextSegment[];
}

function pickNoComparisonReason(options: readonly OptionResult[], locale: Locale): string {
	let firstFallback: string | null = null;
	for (const opt of options) {
		if (!opt.comparison.reason) continue;
		const text = opt.comparison.reason[locale];
		if (!isNewPartyReason(opt.comparison.reason)) return text;
		firstFallback ??= text;
	}
	return firstFallback ?? copy[locale].findings.rows.noComparisonFallback;
}

function resolveComparedSlug(contest: ContestResult): string | null {
	if (contest.findings?.compared_with) return contest.findings.compared_with;
	const slugs = new Set<string>();
	for (const opt of contest.options) {
		if (opt.comparison.points !== null || opt.comparison.votes !== null) {
			if (opt.comparison.with) slugs.add(opt.comparison.with);
		}
	}
	if (slugs.size === 1) return [...slugs][0];
	return null;
}

function formatVotesText(votes: number | null, locale: Locale): string {
	const te = copy[locale].election;
	if (votes === null) return te.notReported;
	const unit = votes === 1 ? te.voteSingular : te.votesUnit;
	return `${formatCount(votes, locale)}\u00A0${unit}`;
}

function formatSignedVotesText(votes: number, locale: Locale): string {
	const te = copy[locale].election;
	const unit = votes === 1 || votes === -1 ? te.voteSingular : te.votesUnit;
	return `${formatSignedCount(votes, locale)}\u00A0${unit}`;
}

/** Build the unified PartyRowsModel for Start, Election, and Place result views. */
export function buildPartyRowsModel(params: {
	readonly contest: ContestResult;
	readonly areaName: string;
	readonly areaArs: string;
	readonly references: readonly ElectionReference[];
	readonly referencesReason?: Text | null;
	readonly parties: readonly Party[];
	readonly elections: readonly ElectionRef[];
	readonly currentDate: string;
	readonly locale: Locale;
	readonly isPlaceResult?: boolean;
	readonly detail?: ElectionDetail;
	readonly history?: History;
	readonly showPpFold?: boolean;
	readonly showReferencesReason?: boolean;
	readonly termTracker?: PageTermTracker;
	readonly skipBasisBoxTerms?: boolean;
}): PartyRowsModel {
	const {
		contest,
		areaName,
		areaArs,
		references,
		referencesReason = null,
		parties,
		elections,
		currentDate,
		locale,
		isPlaceResult = false,
		detail,
		history,
		showPpFold = false,
		showReferencesReason = true,
		termTracker,
		skipBasisBoxTerms = false,
	} = params;

	const t = copy[locale];
	const fr = t.findings.rows;
	const partyMap = indexParties(parties);

	const hasComparison = contest.options.some((o) => o.comparison.points !== null || o.comparison.votes !== null);
	const hasPoints = contest.options.some((o) => o.comparison.points !== null);
	const changeMode: "points" | "count" = hasPoints ? "points" : "count";
	const comparedSlug = resolveComparedSlug(contest);
	const comparedRefLabel = resolveComparisonRefLabel(comparedSlug, currentDate, elections, locale);

	const heading =
		hasComparison && comparedRefLabel ? fill(fr.headingWithChange, { ref: comparedRefLabel }) : fr.headingPlain;
	const colChangeLabel =
		changeMode === "points"
			? comparedRefLabel
				? fill(fr.colChangeSince, { ref: comparedRefLabel })
				: fr.colChangePlain
			: comparedRefLabel
				? fill(fr.colChangeVotesSince, { ref: comparedRefLabel })
				: fr.colChangeVotesPlain;
	const srPointsUnit = comparedRefLabel ? fill(fr.srPointsSince, { ref: comparedRefLabel }) : fr.srPointsPlain;

	// Discover larger reference areas that actually carry values on this contest,
	// preserving the order declared by the answer's `references[]`.
	const refByKey = new Map(references.map((r) => [r.area.key, r]));
	const seenRefKeys = new Set<string>();
	for (const opt of contest.options) {
		for (const ag of opt.against ?? []) {
			if (ag.area_key === areaArs || ag.share_percent === null) continue;
			if (refByKey.has(ag.area_key)) seenRefKeys.add(ag.area_key);
		}
	}
	const referenceAreas: PartyRowsLegendArea[] = [];
	for (const ref of references) {
		if (!seenRefKeys.has(ref.area.key)) continue;
		referenceAreas.push({
			areaKey: ref.area.key,
			name: ref.area.name[locale],
			shape: referenceAreas.length === 0 ? "triangle" : "diamond",
		});
	}
	const legendAreaByKey = new Map(referenceAreas.map((a) => [a.areaKey, a]));

	// Collect alliance explanations (such as CDU/CSU) from the answer wherever an
	// option's comparison uses a combined alliance name differing from its ballot name.
	const allianceNotes: string[] = [];
	for (const opt of contest.options) {
		const shortName = opt.printed_short ?? opt.printed_name;
		for (const ag of opt.against ?? []) {
			if (ag.area_key === areaArs || ag.share_percent === null) continue;
			if (ag.name && ag.name !== shortName) {
				if (ag.reason) {
					allianceNotes.push(ag.reason[locale]);
				} else {
					const ref = refByKey.get(ag.area_key);
					if (ref?.reason) allianceNotes.push(ref.reason[locale]);
				}
			}
		}
	}

	const examplePair = extractBallotBoxExamplePair(detail, contest, locale);
	const countingBasis = buildCountingBasisModel({
		basis: contest.turnout.basis,
		municipalityName: areaName,
		referenceAreaNames: referenceAreas.map((a) => a.name),
		examplePair,
		allianceNotes,
		locale,
		termTracker: skipBasisBoxTerms ? undefined : termTracker,
	});

	// Optional desktop sparklines (Election page only, when history holds >= 3 elections for this contest).
	const sparkSeriesByParty = new Map<
		string,
		{
			points: readonly { date: string; value: number | null; joined: boolean }[];
			refLines: readonly {
				areaKey: string;
				points: readonly { date: string; value: number | null; joined: boolean }[];
			}[];
		}
	>();
	const sparkRefAliasesByParty = new Map<string, Map<string, Set<string>>>();
	let timelineDates: string[] = [];
	let colSparklineLabel: string | null = null;
	if (history && (contest.kind === "first_vote" || contest.kind === "second_vote" || contest.kind === "single")) {
		const matchingSeries = history.series.filter((s) => s.contest === contest.kind);
		const dateSet = new Set<string>();
		for (const s of matchingSeries) {
			for (const pt of s.points) {
				if (pt.share_percent !== null) dateSet.add(pt.date);
			}
		}
		if (dateSet.size >= 3) {
			timelineDates = history.turnout.points.map((p) => p.date).filter((d) => dateSet.has(d));
			if (timelineDates.length >= 3) {
				const firstYear = isoYear(timelineDates[0]);
				const lastYear = isoYear(timelineDates.at(-1) ?? timelineDates[0]);
				colSparklineLabel = fill(fr.colSparkline, { from: firstYear, to: lastYear });
				for (const s of matchingSeries) {
					const aliasMap = new Map<string, Set<string>>();
					const refLines = history.reference_series
						.map((rs) => {
							const matchRef = rs.series.find(
								(item) => item.contest === contest.kind && item.party.key === s.party.key,
							);
							if (!matchRef) return null;
							const aliases = new Set<string>();
							for (const p of matchRef.points) {
								if (p.share_percent !== null && p.printed_name && p.printed_name !== s.party.short_name) {
									aliases.add(p.printed_name);
								}
							}
							if (aliases.size > 0) aliasMap.set(rs.area.key, aliases);
							return {
								areaKey: rs.area.key,
								points: matchRef.points.map((p) => ({
									date: p.date,
									value: p.share_percent,
									joined: p.joined,
								})),
							};
						})
						.filter((item): item is NonNullable<typeof item> => item !== null);
					if (aliasMap.size > 0) sparkRefAliasesByParty.set(s.party.key, aliasMap);
					sparkSeriesByParty.set(s.party.key, {
						points: s.points.map((p) => ({ date: p.date, value: p.share_percent, joined: p.joined })),
						refLines,
					});
				}
			}
		}
	}

	const reasonAcc = new Map<string, { reason: string; partyLabels: string[] }>();
	const foldedReasonAcc = new Map<string, { reason: string; partyLabels: string[] }>();
	const recordReason = (partyLabel: string, reasonText: string, folded: boolean) => {
		const target = folded ? foldedReasonAcc : reasonAcc;
		const existing = target.get(reasonText);
		if (existing) {
			if (!existing.partyLabels.includes(partyLabel)) existing.partyLabels.push(partyLabel);
		} else {
			target.set(reasonText, { reason: reasonText, partyLabels: [partyLabel] });
		}
	};

	let hasMunicipalityMark = false;
	const allItems: PartyRowItem[] = contest.options.map((opt, idx) => {
		const shortName = opt.printed_short ?? opt.printed_name;
		const colourClass = resolvePartyColourClass(opt.party_key, partyMap);
		const shareText = formatSharePercent(opt.share_percent, opt.votes, locale);
		const votesLine = formatVotesText(opt.votes, locale);

		let municipalityValue: number | null = null;
		let municipalityText: string | null = null;
		const referenceItems: PartyRowReferenceDisplay[] = [];

		for (const ag of opt.against ?? []) {
			if (ag.share_percent === null) continue;
			if (isPlaceResult && ag.area_key === areaArs) {
				hasMunicipalityMark = true;
				municipalityValue = ag.share_percent;
				municipalityText = `${areaName} ${formatSharePercent(ag.share_percent, null, locale)}`;
				continue;
			}
			const area = legendAreaByKey.get(ag.area_key);
			if (!area) continue;
			const refPartyLabel = ag.name && ag.name !== shortName ? ` ${ag.name}` : "";
			const refShare = formatSharePercent(ag.share_percent, null, locale);
			referenceItems.push({
				areaKey: area.areaKey,
				areaName: area.name,
				shape: area.shape,
				label: `${area.name}${refPartyLabel} ${refShare}`,
				value: ag.share_percent,
			});
		}

		// Preserve declared `references` order for the reference items on each row.
		const orderedRefs: PartyRowReferenceDisplay[] = [];
		for (const area of referenceAreas) {
			const match = referenceItems.find((item) => item.areaKey === area.areaKey);
			if (match) orderedRefs.push(match);
		}

		let changeStatus: PartyRowChangeStatus = "none";
		let changePrimary = "";
		let changeSecondary = "";
		let changeSrUnit = "";
		let changeValue: number | null = null;

		if (hasComparison) {
			const pts = opt.comparison.points;
			const vts = opt.comparison.votes;
			if (changeMode === "points" && pts !== null) {
				changeStatus = "value";
				changePrimary = formatSignedDecimal(pts, locale);
				changeSecondary = vts !== null ? formatSignedVotesText(vts, locale) : "";
				changeSrUnit = srPointsUnit;
				changeValue = pts;
			} else if (changeMode === "count" && vts !== null) {
				changeStatus = "value";
				changePrimary = formatSignedCount(vts, locale);
				changeSecondary = vts === 1 || vts === -1 ? t.election.voteSingular : t.election.votesUnit;
				changeSrUnit = changeSecondary;
				changeValue = vts;
			} else if (changeMode === "points" && vts !== null) {
				changeStatus = "votes_only";
				changePrimary = formatSignedVotesText(vts, locale);
				changeSecondary = "";
				changeValue = null;
				if (opt.comparison.reason) recordReason(shortName, opt.comparison.reason[locale], opt.folded);
			} else if (isNewPartyReason(opt.comparison.reason)) {
				changeStatus = "new";
				changePrimary = fr.newWord;
				changeSecondary = comparedRefLabel ? fill(fr.newSubSince, { ref: comparedRefLabel }) : fr.newSubPlain;
				changeValue = null;
				if (opt.comparison.reason && !isPlainNewPartyReason(opt.comparison.reason)) {
					recordReason(shortName, opt.comparison.reason[locale], opt.folded);
				}
			} else {
				changeStatus = "not_stated";
				changePrimary = fr.noComparisonWord;
				changeSecondary = "";
				changeValue = null;
				if (opt.comparison.reason) recordReason(shortName, opt.comparison.reason[locale], opt.folded);
			}
		}

		const id = `pr-${idx}`;
		const sparkline = !opt.folded && opt.party_key ? sparkSeriesByParty.get(opt.party_key) : undefined;
		const geometry: PartyRowGeometryInput = {
			id,
			value: opt.share_percent,
			municipalityValue,
			referenceMarks: orderedRefs.map((r) => ({ areaKey: r.areaKey, shape: r.shape, value: r.value })),
			changeValue,
			sparkline,
		};

		return {
			id,
			shortName,
			fullName: opt.printed_name,
			colourClass,
			folded: opt.folded,
			sharePercent: opt.share_percent,
			shareText,
			votesLine,
			municipalityText,
			municipalityValue,
			referenceItems: orderedRefs,
			changeStatus,
			changePrimary,
			changeSecondary,
			changeSrUnit,
			changeValue,
			geometry,
		};
	});

	const colShareSegments = termTracker ? annotateTextWithTerms(fr.colShare, termTracker) : undefined;

	const votesPerVoterNote =
		contest.votes_per_voter !== null && contest.votes_per_voter > 1
			? fill(t.election.votesPerVoterNote, { count: contest.votes_per_voter })
			: null;
	const votesPerVoterSegments =
		votesPerVoterNote && termTracker ? annotateTextWithTerms(votesPerVoterNote, termTracker) : undefined;

	const visibleRows = allItems.filter((item) => !item.folded);
	const foldedRows = allItems.filter((item) => item.folded);

	const foldedRest = contest.folded_rest ?? null;
	const foldedCount = foldedRest ? foldedRest.count : foldedRows.length;
	const foldedShareText =
		foldedRest && foldedRest.share_percent !== null
			? formatSharePercent(foldedRest.share_percent, foldedRest.votes, locale)
			: null;
	let foldedSummary = "";
	if (foldedCount > 0) {
		if (foldedShareText) {
			foldedSummary = fill(foldedCount === 1 ? fr.foldedSummarySingularWithShare : fr.foldedSummaryWithShare, {
				count: formatCount(foldedCount, locale),
				share: foldedShareText,
			});
		} else {
			foldedSummary = fill(foldedCount === 1 ? fr.foldedSummarySingularCountOnly : fr.foldedSummaryCountOnly, {
				count: formatCount(foldedCount, locale),
			});
		}
	}

	const vanishedSentence = buildVanishedSentence({
		gone: contest.findings?.gone ?? [],
		refLabel: comparedRefLabel,
		locale,
		termTracker,
	});

	const rawNoComparisonReason = !hasComparison ? pickNoComparisonReason(contest.options, locale) : null;
	// Suppress a comparison reason that only restates the without_postal counting
	// basis already explained by the hoisted CountingBasis box above the card.
	const isRedundantWithoutPostalReason =
		Boolean(skipBasisBoxTerms) &&
		contest.turnout.basis === "without_postal" &&
		rawNoComparisonReason !== null &&
		/ohne Briefwahl|keine Briefwahlstimmen|without postal|omits postal/i.test(rawNoComparisonReason);
	const noComparisonReason = isRedundantWithoutPostalReason ? null : rawNoComparisonReason;
	const noComparisonReasonSegments =
		noComparisonReason && termTracker
			? annotateTextWithTerms(`${fr.noComparisonPrefix} ${noComparisonReason}`, termTracker)
			: undefined;

	const uncomparedVisibleCount = visibleRows.filter(
		(r) => r.changeStatus === "new" || r.changeStatus === "not_stated" || r.changeStatus === "votes_only",
	).length;
	const uncomparedReasons: PartyRowReasonItem[] = [...reasonAcc.values()].map((item) => ({
		key: item.reason,
		partyLabels: item.partyLabels,
		isShared: uncomparedVisibleCount > 1 && item.partyLabels.length >= uncomparedVisibleCount,
		reason: item.reason,
		reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
	}));

	const referencesReasonText =
		showReferencesReason && referenceAreas.length === 0 && referencesReason ? referencesReason[locale] : null;
	const referencesReasonSegments =
		referencesReasonText && termTracker ? annotateTextWithTerms(referencesReasonText, termTracker) : undefined;

	const uncomparedFoldedCount = foldedRows.filter(
		(r) => r.changeStatus === "new" || r.changeStatus === "not_stated" || r.changeStatus === "votes_only",
	).length;
	const foldedUncomparedReasons: PartyRowReasonItem[] = [...foldedReasonAcc.values()].map((item) => ({
		key: item.reason,
		partyLabels: item.partyLabels,
		isShared: uncomparedFoldedCount > 1 && item.partyLabels.length >= uncomparedFoldedCount,
		reason: item.reason,
		reasonSegments: termTracker ? annotateTextWithTerms(item.reason, termTracker) : undefined,
	}));

	const ppFoldSegments =
		showPpFold && hasComparison && termTracker ? annotateTextWithTerms(fr.ppFoldText, termTracker) : undefined;

	const hasSparklines = colSparklineLabel !== null && visibleRows.some((r) => r.geometry.sparkline !== undefined);
	const sparklineReferenceAreas: PartyRowsSparklineRefArea[] = [];
	if (hasSparklines && history) {
		const visiblePartyKeys = new Map<string, string>();
		for (const opt of contest.options) {
			if (!opt.folded && opt.party_key) {
				visiblePartyKeys.set(opt.party_key, opt.printed_short ?? opt.printed_name);
			}
		}
		const usedAreaKeys = new Set<string>();
		for (const row of visibleRows) {
			for (const rl of row.geometry.sparkline?.refLines ?? []) {
				if (rl.points.some((p) => p.value !== null)) usedAreaKeys.add(rl.areaKey);
			}
		}
		for (const rs of history.reference_series) {
			if (!usedAreaKeys.has(rs.area.key)) continue;
			const name = rs.area.name[locale];
			const aliasParts: string[] = [];
			for (const [partyKey, ownLabel] of visiblePartyKeys) {
				const aliases = sparkRefAliasesByParty.get(partyKey)?.get(rs.area.key);
				if (!aliases) continue;
				for (const refAlias of aliases) {
					if (refAlias === ownLabel) continue;
					const part = fill(fr.legendSparklineAliasItem, { own: ownLabel, ref: refAlias });
					if (!aliasParts.includes(part)) aliasParts.push(part);
				}
			}
			sparklineReferenceAreas.push({
				areaKey: rs.area.key,
				name,
				style: sparklineReferenceAreas.length === 0 ? "dotted" : "dashed",
				legendText:
					aliasParts.length > 0
						? fill(fr.legendSparklineRefWithAlias, { area: name, aliases: aliasParts.join(", ") })
						: fill(fr.legendSparklineRef, { area: name }),
			});
		}
	}

	return {
		heading,
		countingBasis,
		hasComparison,
		changeMode,
		colShareLabel: fr.colShare,
		colShareSegments,
		colChangeLabel,
		colSparklineLabel,
		hasSparklines,
		timelineDates,
		hasMunicipalityMark,
		municipalityLegendLabel: hasMunicipalityMark ? fill(fr.legendMunicipality, { municipality: areaName }) : null,
		referenceAreas,
		sparklineReferenceAreas,
		visibleRows,
		foldedRows,
		foldedSummary,
		foldedAriaLabel: fr.foldedAriaLabel,
		vanishedSentence,
		noComparisonReason,
		noComparisonReasonSegments,
		uncomparedReasons,
		foldedUncomparedReasons,
		referencesReason: referencesReasonText,
		referencesReasonSegments,
		showPpFold: showPpFold && hasComparison,
		ppFoldSegments,
		votesPerVoterNote,
		votesPerVoterSegments,
	};
}
