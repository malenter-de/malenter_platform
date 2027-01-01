// Pure view models for the municipal council page (/gemeindevertretung/,
// /en/municipal-council/) and election seat summaries. Performs zero arithmetic
// and zero name-joining: every seat count, seat change, majority threshold,
// date and link comes straight from the read API, and every party keeps its
// deterministic MarkerShape from trend-marker-shapes.ts.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { Catalogue, Council, History, Party, Seats } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import type {
	CouncilChangeRow,
	CouncilLegendItem,
	CouncilLostGroup,
	CouncilMemberGroup,
	CouncilMemberItem,
	CouncilSeatRow,
	CouncilSourceLink,
	CouncilStripItem,
	CouncilViewModel,
	ElsewhereCard,
} from "./council-types.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { buildCouncilSentence } from "./finding-sentences.ts";
import { formatCount, formatIsoDate, isoYear } from "./format.ts";
import { computeHemicycleLayout, computeSeatStripLayouts, type SeatStripLayout } from "./hemicycle-geometry.ts";
import { electionPath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { loadWahlenWordsSync, urlHost } from "./portal-config.ts";
import { formatSourceLinkLabel, isArchiveHost } from "./source-links.ts";
import { type ReleasePublisherIndex, resolveSourcePublisher } from "./source-publishers.ts";
import type { PageTermTracker } from "./terms.ts";
import { assignStablePartyMarkers } from "./trend-marker-shapes.ts";

export type * from "./council-types.ts";

// Residual/combined sum labels printed when a source does not split local
// groups or independent candidates — never a single group that "lost all seats".
const COMBINED_SEAT_GROUP_LABELS = new Set([
	"wählergruppen",
	"waehlergruppen",
	"waehlergrupp.",
	"waelergruppen",
	"waehler-gruppen",
	"voter groups",
	"sonstige",
	"son",
	"übrige",
	"uebrige",
	"andere",
	"other",
	"others",
	"einzelbewerber",
	"einzelbewerb.",
	"einzelbewerber/-in",
	"einzelbewerber/-innen",
	"einzelbewerber/in",
	"einzelbewerber:in",
	"einzelbewerber:innen",
	"einzelbewerber/einzelbewerberinnen",
	"ezb",
	"independent candidates",
	"independents",
	"fraktionslose",
	"parteilos",
	"parteilose",
]);

function isCombinedSeatGroupLabel(name: string): boolean {
	return COMBINED_SEAT_GROUP_LABELS.has(name.trim().toLowerCase());
}

function stableGroupKey(group: { readonly party_key: string | null; readonly name: string }): string {
	return group.party_key ?? `unmapped:${group.name}`;
}

function extractCanonicalHistoryKeys(history?: History): {
	readonly activeKeys: string[];
	readonly endedKeys: string[];
} {
	if (!history || history.series.length === 0) return { activeKeys: [], endedKeys: [] };
	const leadingContest = history.series[0].contest;
	const latestSlug = history.turnout.points.at(-1)?.election ?? "";
	const unfolded = history.series.filter((s) => s.contest === leadingContest && !s.folded);
	const hasLatest = (pts: (typeof unfolded)[number]["points"]): boolean => {
		if (!latestSlug) return true;
		const pt = pts.find((p) => p.election === latestSlug);
		return Boolean(pt && (pt.share_percent !== null || pt.votes !== null));
	};
	return {
		activeKeys: unfolded.filter((s) => hasLatest(s.points)).map((s) => s.party.key),
		endedKeys: unfolded.filter((s) => !hasLatest(s.points)).map((s) => s.party.key),
	};
}

/**
 * Assign deterministic MarkerShapes to a seat distribution using the same rule
 * as `trend-marker-shapes.ts` so every party carries one mark across YearsPicture,
 * CouncilHemicycle, seat strips, and ElectionView's seat bar.
 */
export function resolveSeatGroupMarkers(params: {
	readonly groups: readonly { readonly party_key: string | null; readonly name: string }[];
	readonly partyMap: ReadonlyMap<string, Party>;
	readonly municipalHistory?: History;
	readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
	readonly kindExtraKeys?: readonly string[];
	readonly extraCanonicalActive?: readonly string[];
	readonly extraCanonicalEnded?: readonly string[];
}): readonly MarkerShape[] {
	const {
		groups,
		partyMap,
		municipalHistory,
		releasePartyMarkers,
		kindExtraKeys = [],
		extraCanonicalActive = [],
		extraCanonicalEnded = [],
	} = params;
	const hist = extractCanonicalHistoryKeys(municipalHistory);
	const panelKeys = groups.map(stableGroupKey);
	const hasHistory = hist.activeKeys.length > 0 || hist.endedKeys.length > 0;
	const canonicalActiveKeys = hasHistory ? hist.activeKeys : extraCanonicalActive;
	const canonicalEndedKeys = hasHistory ? hist.endedKeys : extraCanonicalEnded;
	const neutralKeys = new Set<string>();
	for (const key of [...canonicalActiveKeys, ...canonicalEndedKeys, ...kindExtraKeys, ...panelKeys]) {
		if (key.startsWith("unmapped:") || resolvePartyColourClass(key, partyMap) === "party-neutral") {
			neutralKeys.add(key);
		}
	}
	const fallback = assignStablePartyMarkers({
		panelKeys,
		canonicalActiveKeys,
		canonicalEndedKeys,
		kindExtraKeys,
		neutralKeys,
	});
	return panelKeys.map((key, idx) => releasePartyMarkers?.get(key) ?? fallback[idx]?.markerShape ?? "circle");
}

/** Format one seat group in plain words (e.g. "CDU 11 Sitze, alle direkt gewählt"). */
export function formatSeatGroupWords(group: Seats["groups"][number], locale: Locale): string {
	const te = copy[locale].election;
	const seatsWord =
		group.seats === 1 ? te.seatSingular : fill(te.seatPlural, { count: formatCount(group.seats, locale) });
	if (group.direct_seats !== null) {
		if (group.direct_seats === group.seats && group.seats > 1) {
			return fill(te.seatAllDirect, { name: group.name, seats: seatsWord });
		}
		if (group.direct_seats === group.seats && group.seats === 1) {
			return fill(te.seatSingleDirect, { name: group.name, seats: seatsWord });
		}
		if (group.direct_seats > 0) {
			return fill(te.seatSomeDirect, {
				name: group.name,
				seats: seatsWord,
				direct: formatCount(group.direct_seats, locale),
			});
		}
	}
	return fill(te.seatPlain, { name: group.name, seats: seatsWord });
}

function formatSeatChangeText(
	seatChange: number | null | undefined,
	previousYear: string | null,
	locale: Locale,
): string | null {
	if (seatChange === null || seatChange === undefined) return null;
	const c = copy[locale].council;
	if (seatChange === 0) {
		return previousYear ? fill(c.seatChangeSame, { year: previousYear }) : c.seatChangeSamePlain;
	}
	if (seatChange > 0) {
		const count = formatCount(seatChange, locale);
		return previousYear
			? fill(c.seatChangeMore, { count, year: previousYear })
			: fill(c.seatChangeMorePlain, { count });
	}
	// Avoid unary minus / Math.abs (zero-arithmetic invariant): strip leading "-".
	const absDigits = String(seatChange).slice(1);
	const count = formatCount(Number(absDigits), locale);
	return previousYear
		? fill(c.seatChangeFewer, { count, year: previousYear })
		: fill(c.seatChangeFewerPlain, { count });
}

function buildCouncilSeatsCsv(council: Council, locale: Locale): { href: string; fileName: string } {
	const t = copy[locale].election;
	const hasDirect = council.seats.groups.some((g) => g.direct_seats !== null);
	const headers = hasDirect ? [t.colGroup, t.colSeats, t.colDirectSeats] : [t.colGroup, t.colSeats];
	const rows = council.seats.groups.map((g) => (hasDirect ? [g.name, g.seats, g.direct_seats] : [g.name, g.seats]));
	const csv = serializeCsv({ headers, rows });
	const words = loadWahlenWordsSync();
	const fileName = locale === "de" ? `${words.de.council.slug}-sitze.csv` : `${words.en.council.slug}-seats.csv`;
	return { href: csvDataHref(csv), fileName };
}

/** Build the complete view model for the council page from frozen answers. */
export function buildCouncilViewModel(
	council: Council,
	catalogue: Catalogue,
	locale: Locale,
	options?: {
		readonly municipalHistory?: History;
		readonly releasePartyMarkers?: ReadonlyMap<string, MarkerShape>;
		readonly termTracker?: PageTermTracker;
		readonly publisherIndex?: ReleasePublisherIndex;
	},
): CouncilViewModel {
	const t = copy[locale];
	const c = t.council;
	const partyMap = indexParties(catalogue.parties);
	const electionsBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const baseElection = electionsBySlug.get(council.election) ?? null;
	const electionDateIso = baseElection?.date ?? null;
	const electionDateFormatted = electionDateIso ? formatIsoDate(electionDateIso, locale) : null;
	const previous = council.earlier[0] ?? null;
	const previousYear = previous ? isoYear(previous.date) : null;

	// Collect all groups across current + earlier councils so every group keeps one stable mark.
	const allCouncilGroups = [...council.seats.groups, ...council.earlier.flatMap((entry) => entry.seats.groups)];
	const canonicalActiveFallback = council.seats.groups.map(stableGroupKey);
	const canonicalEndedFallback = council.earlier.flatMap((entry) => entry.seats.groups.map(stableGroupKey));
	const allShapes = resolveSeatGroupMarkers({
		groups: allCouncilGroups,
		partyMap,
		municipalHistory: options?.municipalHistory,
		releasePartyMarkers: options?.releasePartyMarkers,
		kindExtraKeys: canonicalActiveFallback,
		extraCanonicalActive: canonicalActiveFallback,
		extraCanonicalEnded: canonicalEndedFallback,
	});
	const shapeByKey = new Map<string, MarkerShape>();
	for (const [idx, grp] of allCouncilGroups.entries()) {
		const k = stableGroupKey(grp);
		if (!shapeByKey.has(k)) shapeByKey.set(k, allShapes[idx] ?? "circle");
	}

	const currentShapes = council.seats.groups.map((g) => shapeByKey.get(stableGroupKey(g)) ?? "circle");
	const hemicycle = computeHemicycleLayout(council.seats, currentShapes);

	const seatRows: CouncilSeatRow[] = council.seats.groups.map((group, idx) => {
		const colourClass = resolvePartyColourClass(group.party_key, partyMap);
		const shape = currentShapes[idx] ?? "circle";
		return {
			name: group.name,
			seats: group.seats,
			seatsText: formatCount(group.seats, locale),
			changeText: formatSeatChangeText(group.seat_change, previousYear, locale),
			colourClass,
			shape,
		};
	});

	// Groups present in the previous council that hold no seat in the current one.
	// Matches by party_key OR trimmed lowercased name (so a group re-keyed between
	// councils is not falsely listed as lost), and skips combined residual rows
	// (such as "Wählergruppen") that represent an unsplit bucket, not one group.
	const currentPartyKeys = new Set(council.seats.groups.map((g) => g.party_key).filter((k): k is string => k !== null));
	const currentGroupNames = new Set(council.seats.groups.map((g) => g.name.trim().toLowerCase()));
	const lostAllSeats: CouncilLostGroup[] = [];
	if (previous) {
		for (const prevGroup of previous.seats.groups) {
			const normName = prevGroup.name.trim().toLowerCase();
			const stillPresent =
				(prevGroup.party_key !== null && currentPartyKeys.has(prevGroup.party_key)) || currentGroupNames.has(normName);
			if (stillPresent) continue;
			if (prevGroup.party_key === null && isCombinedSeatGroupLabel(prevGroup.name)) continue;
			const key = stableGroupKey(prevGroup);
			const seatsWord =
				prevGroup.seats === 1
					? t.election.seatSingular
					: fill(t.election.seatPlural, { count: formatCount(prevGroup.seats, locale) });
			lostAllSeats.push({
				name: prevGroup.name,
				seatsText: seatsWord,
				colourClass: resolvePartyColourClass(prevGroup.party_key, partyMap),
				shape: shapeByKey.get(key) ?? "circle",
			});
		}
	}

	const seatsCsv = buildCouncilSeatsCsv(council, locale);

	// Earlier councils ONLY (never repeat the current council in the strips).
	const rawEarlier = council.earlier.map((entry) => {
		const ref = electionsBySlug.get(entry.election);
		return {
			id: `earlier:${entry.election}`,
			electionHref: ref ? electionPath(locale, ref.slug) : null,
			year: isoYear(entry.date),
			seats: entry.seats,
			sourceUrl: entry.source_url,
		};
	});

	const stripLayouts: readonly SeatStripLayout[] = computeSeatStripLayouts(
		rawEarlier.map((rc) => ({
			id: rc.id,
			total: rc.seats.total,
			majority: rc.seats.majority,
			segments: rc.seats.groups.map((g) => ({
				key: stableGroupKey(g),
				seats: g.seats,
			})),
		})),
	);
	const stripLayoutById = new Map(stripLayouts.map((l) => [l.id, l]));

	const earlierSources: CouncilSourceLink[] = [];
	const earlierLegend: CouncilLegendItem[] = [];
	const seenLegendKeys = new Set<string>();

	const earlierStrips: CouncilStripItem[] = rawEarlier.map((rc) => {
		const lay = stripLayoutById.get(rc.id);
		if (rc.sourceUrl) {
			const sourceHost = urlHost(rc.sourceUrl);
			const label = formatSourceLinkLabel(
				rc.sourceUrl,
				locale,
				fill(c.earlierSourceLink, { year: rc.year, host: sourceHost }),
			);
			earlierSources.push({
				url: rc.sourceUrl,
				label,
				aria: isArchiveHost(sourceHost) ? `${label}: ${rc.year}` : undefined,
			});
		}
		const groups = rc.seats.groups.map((g) => {
			const key = stableGroupKey(g);
			const colourClass = resolvePartyColourClass(g.party_key, partyMap);
			const shape = shapeByKey.get(key) ?? "circle";
			if (!seenLegendKeys.has(key)) {
				seenLegendKeys.add(key);
				earlierLegend.push({ name: g.name, colourClass, shape });
			}
			return {
				name: g.name,
				seats: g.seats,
				colourClass,
				isNeutral: colourClass === "party-neutral",
				shape,
			};
		});
		return {
			electionHref: rc.electionHref,
			year: rc.year,
			total: rc.seats.total,
			majority: rc.seats.majority,
			widthPct: lay?.widthPct ?? 100,
			majorityLeftPct: lay?.majorityLeftPct ?? 50,
			groups,
		};
	});

	// From nine earlier councils on, older ones fold.
	const visibleStrips = earlierStrips.slice(0, 8);
	const foldedStrips = earlierStrips.slice(8);
	const earliestCouncilYear = earlierStrips.at(-1)?.year ?? null;

	// Build change rows and match dated changes into the current members list.
	const matchedChangeIndices = new Set<number>();
	const membersByGroupName = new Map<string, CouncilMemberItem[]>();
	for (const member of council.members) {
		let matchedChangeIdx = -1;
		for (const [idx, ch] of council.changes.entries()) {
			if (matchedChangeIndices.has(idx) || ch.group !== member.group) continue;
			const sameDate = ch.date !== null && member.since !== null && ch.date === member.since;
			const sameNotice = ch.source_url !== null && member.since_url !== null && ch.source_url === member.since_url;
			if (sameDate || sameNotice) {
				matchedChangeIdx = idx;
				break;
			}
		}
		const matchedChange = matchedChangeIdx >= 0 ? council.changes[matchedChangeIdx] : null;
		if (matchedChangeIdx >= 0) matchedChangeIndices.add(matchedChangeIdx);

		const sinceIso = member.since ?? matchedChange?.date ?? null;
		const sinceFormatted = sinceIso ? formatIsoDate(sinceIso, locale) : null;
		const item: CouncilMemberItem = {
			name: member.name,
			role: member.role ? member.role[locale] : null,
			sinceFormatted,
			sinceIso,
			sinceUrl: member.since_url ?? matchedChange?.source_url ?? null,
			sinceIsElectionDay: Boolean(electionDateIso && sinceIso === electionDateIso),
			sinceMissing: sinceIso === null,
			isReplacement: matchedChange !== null || Boolean(sinceIso && electionDateIso && sinceIso !== electionDateIso),
			replacementNote: matchedChange?.note ? matchedChange.note[locale] : null,
			profileUrl: member.profile_url,
		};
		const list = membersByGroupName.get(member.group) ?? [];
		list.push(item);
		membersByGroupName.set(member.group, list);
	}

	const remainingChangesByGroup = new Map<string, CouncilChangeRow[]>();
	for (const [idx, change] of council.changes.entries()) {
		if (matchedChangeIndices.has(idx)) continue;
		const dateFormatted = change.date ? formatIsoDate(change.date, locale) : null;
		const changeHost = change.source_url ? urlHost(change.source_url) : null;
		const noticeLabel =
			change.source_url && changeHost ? formatSourceLinkLabel(change.source_url, locale, c.changeNoticeWord) : null;
		const noticeAria = noticeLabel
			? fill(c.changeNoticeAria, {
					label: noticeLabel,
					date: dateFormatted ?? c.changeUndated,
					group: change.group,
				})
			: null;
		const row: CouncilChangeRow = {
			dateFormatted,
			dateIso: change.date,
			group: change.group,
			sourceUrl: change.source_url,
			noticeLabel,
			noticeAria,
			note: change.note ? change.note[locale] : null,
		};
		const list = remainingChangesByGroup.get(change.group) ?? [];
		list.push(row);
		remainingChangesByGroup.set(change.group, list);
	}

	const memberGroups: CouncilMemberGroup[] = [];
	const placedGroups = new Set<string>();
	for (const row of seatRows) {
		const groupMembers = membersByGroupName.get(row.name) ?? [];
		const groupOtherChanges = remainingChangesByGroup.get(row.name) ?? [];
		placedGroups.add(row.name);
		if (groupMembers.length === 0 && groupOtherChanges.length === 0) continue;
		const seatsLabel =
			row.seats === 1 ? c.groupSeatsSingular : fill(c.groupSeatsPlural, { count: formatCount(row.seats, locale) });
		memberGroups.push({
			name: row.name,
			seatsLabel,
			colourClass: row.colourClass,
			shape: row.shape,
			members: groupMembers,
			otherChanges: groupOtherChanges,
		});
	}
	for (const [groupName, groupMembers] of membersByGroupName.entries()) {
		if (placedGroups.has(groupName)) continue;
		placedGroups.add(groupName);
		memberGroups.push({
			name: groupName,
			seatsLabel: null,
			colourClass: "party-neutral",
			shape: null,
			members: groupMembers,
			otherChanges: remainingChangesByGroup.get(groupName) ?? [],
		});
	}
	const unmatchedChanges: CouncilChangeRow[] = [];
	for (const [groupName, list] of remainingChangesByGroup.entries()) {
		if (placedGroups.has(groupName)) continue;
		unmatchedChanges.push(...list);
	}

	const firstProfile = council.members.find((m) => m.profile_url !== null)?.profile_url ?? null;
	const memberProfileHost = firstProfile ? urlHost(firstProfile) : urlHost(council.source_url);

	const elsewhere: ElsewhereCard[] = council.elsewhere.map((item) => {
		const host = urlHost(item.url);
		const title = item.title[locale];
		const openLabel = formatSourceLinkLabel(item.url, locale, fill(c.elsewhereOpenLink, { host }));
		return {
			level: item.level,
			levelLabel: c.levels[item.level],
			title,
			url: item.url,
			openLabel,
			openAria: fill(c.elsewhereOpenAria, { label: openLabel, title }),
		};
	});

	const sourceHost = urlHost(council.source_url);
	const sourcePublishers = [
		...new Set([
			resolveSourcePublisher({
				url: council.source_url,
				municipality: council.area.name,
				locale,
				publisherIndex: options?.publisherIndex,
				municipalityHost: sourceHost,
				defaultToMunicipality: true,
			}),
			...earlierSources.map((s) =>
				resolveSourcePublisher({
					url: s.url,
					municipality: council.area.name,
					locale,
					publisherIndex: options?.publisherIndex,
					municipalityHost: sourceHost,
				}),
			),
		]),
	];
	const sentence = buildCouncilSentence({
		seats: council.seats,
		locale,
		termTracker: options?.termTracker,
		areaKey: council.area.ars,
		electionSlug: council.election,
	});

	return {
		municipality: council.area.name,
		sentence,
		electionDateFormatted,
		asOfFormatted: formatIsoDate(council.as_of, locale),
		previousYear,
		sourceUrl: council.source_url,
		sourceHost,
		sourceOpenLabel: formatSourceLinkLabel(council.source_url, locale, fill(c.sourceOpenLink, { host: sourceHost })),
		sourcePublishers,
		earlierSources,
		electionTitle: baseElection ? baseElection.title[locale] : null,
		electionHref: baseElection ? electionPath(locale, baseElection.slug) : null,
		hemicycle,
		seatsTotal: council.seats.total,
		seatsMajority: council.seats.majority,
		seatRows,
		lostAllSeats,
		seatsCsvHref: seatsCsv.href,
		seatsCsvFileName: seatsCsv.fileName,
		earlierStrips,
		visibleStrips,
		foldedStrips,
		earlierLegend,
		earliestCouncilYear,
		memberGroups,
		unmatchedChanges,
		memberProfileHost,
		elsewhere,
	};
}

/** Accessible notice label for a member's `since_url` link (unique per member). */
export function memberSinceLinkLabel(
	memberName: string,
	sinceFormatted: string,
	sinceUrlOrHost: string,
	locale: Locale,
): string {
	const host = sinceUrlOrHost.includes("://") ? urlHost(sinceUrlOrHost) : sinceUrlOrHost;
	if (isArchiveHost(host)) {
		const archived = fill(copy[locale].sources.archivedPageLink, { host });
		return `${sinceFormatted} – ${archived} (${memberName})`;
	}
	return fill(copy[locale].council.memberSinceAria, {
		date: sinceFormatted,
		name: memberName,
		host,
	});
}
