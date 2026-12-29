// Pure view models for the municipal council page (/gemeindevertretung/,
// /en/municipal-council/) and election seat summaries. Performs zero arithmetic
// and zero name-joining: every seat count, majority threshold, date and link
// comes straight from the read API, and every party keeps its deterministic
// MarkerShape from trend-marker-shapes.ts.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, Council, History, Party, Seats } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import type {
	CouncilChangeRow,
	CouncilCompareRow,
	CouncilCompareTable,
	CouncilMemberGroup,
	CouncilMemberItem,
	CouncilSeatRow,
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
import { urlHost } from "./portal-config.ts";
import { formatSourceLinkLabel, isArchiveHost } from "./source-links.ts";
import type { PageTermTracker } from "./terms.ts";
import { assignStablePartyMarkers } from "./trend-marker-shapes.ts";

export type * from "./council-types.ts";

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
 * as `trend-marker-shapes.ts` so every party carries one mark across TrendPanels,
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

function buildCouncilSeatsCsv(council: Council, locale: Locale): { href: string; fileName: string } {
	const t = copy[locale].election;
	const hasDirect = council.seats.groups.some((g) => g.direct_seats !== null);
	const headers = hasDirect ? [t.colGroup, t.colSeats, t.colDirectSeats] : [t.colGroup, t.colSeats];
	const rows = council.seats.groups.map((g) => (hasDirect ? [g.name, g.seats, g.direct_seats] : [g.name, g.seats]));
	const csv = serializeCsv({ headers, rows });
	const fileName = locale === "de" ? "gemeindevertretung-sitze.csv" : "municipal-council-seats.csv";
	return { href: csvDataHref(csv), fileName };
}

function buildCompareTable(params: {
	readonly council: Council;
	readonly currentYear: string;
	readonly partyMap: ReadonlyMap<string, Party>;
	readonly shapeByKey: ReadonlyMap<string, MarkerShape>;
	readonly locale: Locale;
}): CouncilCompareTable {
	const { council, currentYear, partyMap, shapeByKey, locale } = params;
	const c = copy[locale].council;
	const previous = council.earlier[0] ?? null;
	const previousYear = previous ? isoYear(previous.date) : null;
	const prevHasUnseparated = previous ? previous.seats.groups.some((g) => g.party_key === null) : false;

	const prevByPartyKey = new Map<string, Seats["groups"][number]>();
	const prevByUnmappedName = new Map<string, Seats["groups"][number]>();
	if (previous) {
		for (const g of previous.seats.groups) {
			if (g.party_key !== null) {
				if (!prevByPartyKey.has(g.party_key)) prevByPartyKey.set(g.party_key, g);
			} else if (!prevByUnmappedName.has(g.name)) {
				prevByUnmappedName.set(g.name, g);
			}
		}
	}

	const matchedPrevKeys = new Set<string>();
	const matchedPrevUnmappedNames = new Set<string>();
	const rows: CouncilCompareRow[] = council.seats.groups.map((group) => {
		const key = stableGroupKey(group);
		const prevMatch =
			group.party_key !== null
				? (prevByPartyKey.get(group.party_key) ?? null)
				: (prevByUnmappedName.get(group.name) ?? null);
		if (prevMatch) {
			if (group.party_key !== null) matchedPrevKeys.add(group.party_key);
			else matchedPrevUnmappedNames.add(group.name);
		}

		const previousSeats = prevMatch ? prevMatch.seats : null;
		const previousIsNotStated =
			previous !== null && prevMatch === null && (group.party_key === null || prevHasUnseparated);
		const previousLabel = !previous
			? ""
			: prevMatch
				? formatCount(prevMatch.seats, locale)
				: previousIsNotStated
					? "–"
					: c.noSeat;

		return {
			key,
			name: group.name,
			colourClass: resolvePartyColourClass(group.party_key, partyMap),
			shape: shapeByKey.get(key) ?? null,
			currentSeats: group.seats,
			currentLabel: formatCount(group.seats, locale),
			currentIsNotStated: false,
			previousSeats,
			previousLabel,
			previousIsNotStated,
		};
	});

	if (previous) {
		for (const prevGroup of previous.seats.groups) {
			if (prevGroup.party_key !== null && matchedPrevKeys.has(prevGroup.party_key)) continue;
			if (prevGroup.party_key === null && matchedPrevUnmappedNames.has(prevGroup.name)) continue;
			const key = stableGroupKey(prevGroup);
			const currentIsNotStated = prevGroup.party_key === null;
			rows.push({
				key: `gone:${key}`,
				name: prevGroup.name,
				colourClass: resolvePartyColourClass(prevGroup.party_key, partyMap),
				shape: shapeByKey.get(key) ?? null,
				currentSeats: currentIsNotStated ? null : 0,
				currentLabel: currentIsNotStated ? "–" : c.noSeat,
				currentIsNotStated,
				previousSeats: prevGroup.seats,
				previousLabel: formatCount(prevGroup.seats, locale),
				previousIsNotStated: false,
			});
		}
	}

	return {
		currentYear,
		previousYear,
		currentTotal: council.seats.total,
		previousTotal: previous ? previous.seats.total : null,
		rows,
	};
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
	},
): CouncilViewModel {
	const t = copy[locale];
	const c = t.council;
	const partyMap = indexParties(catalogue.parties);
	const electionsBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const baseElection = electionsBySlug.get(council.election) ?? null;
	const electionDateIso = baseElection?.date ?? null;
	const electionDateFormatted = electionDateIso ? formatIsoDate(electionDateIso, locale) : null;
	const electionYear = electionDateIso
		? isoYear(electionDateIso)
		: (council.election.match(/\d{4}/)?.[0] ?? isoYear(council.as_of));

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
			partyKey: group.party_key,
			seats: group.seats,
			directSeats: group.direct_seats,
			colourClass,
			shape,
		};
	});

	const compareTable = buildCompareTable({ council, currentYear: electionYear, partyMap, shapeByKey, locale });
	const seatsCsv = buildCouncilSeatsCsv(council, locale);

	// All councils (current + earlier) as proportional seat strips.
	const rawCouncils = [
		{
			id: `current:${council.election}`,
			isCurrent: true,
			electionSlug: council.election,
			electionHref: baseElection ? electionPath(locale, baseElection.slug) : null,
			year: electionYear,
			seats: council.seats,
			sourceUrl: null as string | null,
		},
		...council.earlier.map((entry) => {
			const ref = electionsBySlug.get(entry.election);
			return {
				id: `earlier:${entry.election}`,
				isCurrent: false,
				electionSlug: entry.election,
				electionHref: ref ? electionPath(locale, ref.slug) : null,
				year: isoYear(entry.date),
				seats: entry.seats,
				sourceUrl: entry.source_url,
			};
		}),
	];

	const stripLayouts: readonly SeatStripLayout[] = computeSeatStripLayouts(
		rawCouncils.map((rc) => ({
			id: rc.id,
			total: rc.seats.total,
			majority: rc.seats.majority,
			segments: rc.seats.groups.map((g) => ({
				key: stableGroupKey(g),
				seats: g.seats,
				isNeutral: resolvePartyColourClass(g.party_key, partyMap) === "party-neutral",
			})),
		})),
	);
	const stripLayoutById = new Map(stripLayouts.map((l) => [l.id, l]));

	const strips: CouncilStripItem[] = rawCouncils.map((rc) => {
		const lay = stripLayoutById.get(rc.id);
		const sourceHost = rc.sourceUrl ? urlHost(rc.sourceUrl) : null;
		const sourceLabel =
			rc.sourceUrl && sourceHost
				? formatSourceLinkLabel(rc.sourceUrl, locale, fill(c.earlierSourceLink, { year: rc.year, host: sourceHost }))
				: null;
		return {
			id: rc.id,
			isCurrent: rc.isCurrent,
			electionSlug: rc.electionSlug,
			electionHref: rc.electionHref,
			year: rc.year,
			total: rc.seats.total,
			majority: rc.seats.majority,
			widthPct: lay?.widthPct ?? 100,
			majorityLeftPct: lay?.majorityLeftPct ?? 50,
			sourceUrl: rc.sourceUrl,
			sourceLabel,
			sourceAria: sourceLabel && sourceHost && isArchiveHost(sourceHost) ? `${sourceLabel}: ${rc.year}` : undefined,
			groups: rc.seats.groups.map((g, gIdx) => {
				const key = stableGroupKey(g);
				const colourClass = resolvePartyColourClass(g.party_key, partyMap);
				const seg = lay?.segments[gIdx];
				return {
					key,
					name: g.name,
					seats: g.seats,
					colourClass,
					isNeutral: colourClass === "party-neutral",
					shape: shapeByKey.get(key) ?? "circle",
					widthPct: seg?.widthPct ?? 0,
					showIcon: seg?.showIcon ?? false,
					showCount: seg?.showCount ?? true,
				};
			}),
		};
	});

	// Concept 3.7: from nine councils on, older ones fold.
	const visibleStrips = strips.slice(0, 8);
	const foldedStrips = strips.slice(8);
	const earliestCouncilYear = strips.at(-1)?.year ?? electionYear;

	// Members grouped strictly by council.seats.groups order (never joining by arbitrary names).
	const membersByGroupName = new Map<string, CouncilMemberItem[]>();
	for (const member of council.members) {
		const item: CouncilMemberItem = {
			name: member.name,
			group: member.group,
			role: member.role ? member.role[locale] : null,
			sinceFormatted: member.since ? formatIsoDate(member.since, locale) : null,
			sinceIso: member.since,
			sinceUrl: member.since_url,
			sinceIsElectionDay: Boolean(electionDateIso && member.since === electionDateIso),
			sinceMissing: member.since === null,
			profileUrl: member.profile_url,
		};
		const list = membersByGroupName.get(member.group) ?? [];
		list.push(item);
		membersByGroupName.set(member.group, list);
	}

	const memberGroups: CouncilMemberGroup[] = [];
	const placedGroups = new Set<string>();
	for (const row of seatRows) {
		const groupMembers = membersByGroupName.get(row.name) ?? [];
		placedGroups.add(row.name);
		if (groupMembers.length === 0) continue;
		const seatsLabel =
			row.seats === 1 ? c.groupSeatsSingular : fill(c.groupSeatsPlural, { count: formatCount(row.seats, locale) });
		memberGroups.push({
			name: row.name,
			seats: row.seats,
			seatsLabel,
			colourClass: row.colourClass,
			shape: row.shape,
			members: groupMembers,
		});
	}
	for (const [groupName, groupMembers] of membersByGroupName.entries()) {
		if (placedGroups.has(groupName)) continue;
		memberGroups.push({
			name: groupName,
			seats: null,
			seatsLabel: null,
			colourClass: "party-neutral",
			shape: null,
			members: groupMembers,
		});
	}

	const firstProfile = council.members.find((m) => m.profile_url !== null)?.profile_url ?? null;
	const memberProfileHost = firstProfile ? urlHost(firstProfile) : urlHost(council.source_url);

	const changes: CouncilChangeRow[] = council.changes.map((change) => {
		const dateFormatted = change.date ? formatIsoDate(change.date, locale) : null;
		const sourceHost = change.source_url ? urlHost(change.source_url) : null;
		const noticeLabel =
			change.source_url && sourceHost ? formatSourceLinkLabel(change.source_url, locale, c.changeNoticeWord) : null;
		const noticeAria = noticeLabel
			? fill(c.changeNoticeAria, {
					label: noticeLabel,
					date: dateFormatted ?? c.changeUndated,
					group: change.group,
				})
			: null;
		return {
			dateFormatted,
			dateIso: change.date,
			group: change.group,
			sourceUrl: change.source_url,
			noticeLabel,
			noticeAria,
			note: change.note ? change.note[locale] : null,
		};
	});

	const elsewhere: ElsewhereCard[] = council.elsewhere.map((item) => {
		const host = urlHost(item.url);
		const title = item.title[locale];
		const openLabel = formatSourceLinkLabel(item.url, locale, fill(c.elsewhereOpenLink, { host }));
		return {
			level: item.level,
			levelLabel: c.levels[item.level],
			title,
			url: item.url,
			host,
			openLabel,
			openAria: fill(c.elsewhereOpenAria, { label: openLabel, title }),
		};
	});

	const sourceHost = urlHost(council.source_url);
	const sentence = buildCouncilSentence({ seats: council.seats, locale, termTracker: options?.termTracker });

	return {
		municipality: council.area.name,
		sentence,
		electionDateIso,
		electionDateFormatted,
		electionYear,
		asOfFormatted: formatIsoDate(council.as_of, locale),
		asOfIso: council.as_of,
		sourceUrl: council.source_url,
		sourceHost,
		sourceOpenLabel: formatSourceLinkLabel(council.source_url, locale, fill(c.sourceOpenLink, { host: sourceHost })),
		electionTitle: baseElection ? baseElection.title[locale] : null,
		electionHref: baseElection ? electionPath(locale, baseElection.slug) : null,
		hemicycle,
		seatsTotal: council.seats.total,
		seatsMajority: council.seats.majority,
		seatRows,
		compareTable,
		seatsCsvHref: seatsCsv.href,
		seatsCsvFileName: seatsCsv.fileName,
		strips,
		visibleStrips,
		foldedStrips,
		earliestCouncilYear,
		memberGroups,
		memberProfileHost,
		changes,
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
