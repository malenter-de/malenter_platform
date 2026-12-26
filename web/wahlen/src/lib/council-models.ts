// Pure view models for the municipal council page (/gemeindevertretung/,
// /en/municipal-council/). Performs zero arithmetic: every seat count,
// majority threshold, date and link comes straight from the read API.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, Council, Party } from "./api/client.ts";
import { csvDataHref, serializeCsv } from "./csv.ts";
import { formatIsoDate, isoYear } from "./format.ts";
import { computeHemicycleLayout, type GroupShape, groupShapeAt, type HemicycleLayout } from "./hemicycle-geometry.ts";
import { electionPath } from "./pages.ts";
import { indexParties, resolvePartyColourClass } from "./party-colours.ts";
import { urlHost } from "./portal-config.ts";
import { formatSourceLinkLabel, isArchiveHost } from "./source-links.ts";

export interface CouncilGroupStyle {
	readonly colourClass: string;
	readonly shape: GroupShape;
}

export interface CouncilSeatRow {
	readonly name: string;
	readonly partyKey: string | null;
	readonly seats: number;
	readonly directSeats: number | null;
	readonly colourClass: string;
	readonly shape: GroupShape;
}

export interface CouncilMemberRow {
	readonly name: string;
	readonly group: string;
	readonly colourClass: string;
	readonly shape: GroupShape | null;
	readonly role: string | null;
	readonly sinceFormatted: string | null;
	readonly sinceIso: string | null;
	readonly sinceUrl: string | null;
	readonly sinceHost: string | null;
	readonly profileUrl: string | null;
}

export interface CouncilChangeRow {
	readonly dateFormatted: string | null;
	readonly dateIso: string | null;
	readonly group: string;
	readonly colourClass: string;
	readonly shape: GroupShape | null;
	readonly sourceUrl: string | null;
	readonly sourceHost: string | null;
	readonly noticeLabel: string | null;
	readonly noticeAria: string | null;
	readonly note: string | null;
}

export interface EarlierCouncilRow {
	readonly electionSlug: string;
	readonly electionHref: string | null;
	readonly year: string;
	readonly dateFormatted: string;
	readonly total: number;
	readonly majority: number;
	readonly sourceUrl: string;
	readonly sourceHost: string;
	readonly sourceLabel: string;
	readonly sourceAria: string | undefined;
	readonly groups: readonly {
		readonly name: string;
		readonly seats: number;
		readonly colourClass: string;
	}[];
}

export interface ElsewhereCard {
	readonly level: Council["elsewhere"][number]["level"];
	readonly levelLabel: string;
	readonly title: string;
	readonly url: string;
	readonly host: string;
	readonly openLabel: string;
	readonly openAria: string;
}

export interface CouncilViewModel {
	readonly municipality: string;
	readonly asOfFormatted: string;
	readonly asOfIso: string;
	readonly sourceUrl: string;
	readonly sourceHost: string;
	readonly sourceOpenLabel: string;
	readonly electionTitle: string | null;
	readonly electionHref: string | null;
	readonly hemicycle: HemicycleLayout;
	readonly seatsTotal: number;
	readonly seatsMajority: number;
	readonly hasDirectSeats: boolean;
	readonly seatRows: readonly CouncilSeatRow[];
	readonly seatsCsvHref: string;
	readonly seatsCsvFileName: string;
	readonly members: readonly CouncilMemberRow[];
	readonly memberProfileHost: string | null;
	readonly changes: readonly CouncilChangeRow[];
	readonly earlier: readonly EarlierCouncilRow[];
	readonly elsewhere: readonly ElsewhereCard[];
}

function buildGroupStyleMap(
	council: Council,
	partyMap: ReadonlyMap<string, Party>,
): ReadonlyMap<string, CouncilGroupStyle> {
	const styles = new Map<string, CouncilGroupStyle>();
	for (const [idx, group] of council.seats.groups.entries()) {
		styles.set(group.name, {
			colourClass: resolvePartyColourClass(group.party_key, partyMap),
			shape: groupShapeAt(idx),
		});
	}
	return styles;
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

/** Build the complete view model for the council page from frozen answers. */
export function buildCouncilViewModel(council: Council, catalogue: Catalogue, locale: Locale): CouncilViewModel {
	const t = copy[locale].council;
	const partyMap = indexParties(catalogue.parties);
	const groupStyles = buildGroupStyleMap(council, partyMap);
	const electionsBySlug = new Map(catalogue.elections.map((ref) => [ref.slug, ref]));
	const baseElection = electionsBySlug.get(council.election) ?? null;

	const hemicycle = computeHemicycleLayout(council.seats);
	const seatRows: CouncilSeatRow[] = council.seats.groups.map((group, idx) => ({
		name: group.name,
		partyKey: group.party_key,
		seats: group.seats,
		directSeats: group.direct_seats,
		colourClass: resolvePartyColourClass(group.party_key, partyMap),
		shape: groupShapeAt(idx),
	}));
	const seatsCsv = buildCouncilSeatsCsv(council, locale);

	const members: CouncilMemberRow[] = council.members.map((member) => {
		const style = groupStyles.get(member.group);
		return {
			name: member.name,
			group: member.group,
			colourClass: style?.colourClass ?? "party-neutral",
			shape: style?.shape ?? null,
			role: member.role ? member.role[locale] : null,
			sinceFormatted: member.since ? formatIsoDate(member.since, locale) : null,
			sinceIso: member.since,
			sinceUrl: member.since_url,
			sinceHost: member.since_url ? urlHost(member.since_url) : null,
			profileUrl: member.profile_url,
		};
	});

	const firstProfile = council.members.find((m) => m.profile_url !== null)?.profile_url ?? null;
	const memberProfileHost = firstProfile ? urlHost(firstProfile) : urlHost(council.source_url);

	const changes: CouncilChangeRow[] = council.changes.map((change) => {
		const style = groupStyles.get(change.group);
		const dateFormatted = change.date ? formatIsoDate(change.date, locale) : null;
		const sourceHost = change.source_url ? urlHost(change.source_url) : null;
		const noticeLabel =
			change.source_url && sourceHost
				? formatSourceLinkLabel(change.source_url, locale, fill(t.changeNoticeLink, { host: sourceHost }))
				: null;
		const noticeAria = noticeLabel
			? fill(t.changeNoticeAria, {
					label: noticeLabel,
					date: dateFormatted ?? t.changeUndated,
					group: change.group,
				})
			: null;
		return {
			dateFormatted,
			dateIso: change.date,
			group: change.group,
			colourClass: style?.colourClass ?? "party-neutral",
			shape: style?.shape ?? null,
			sourceUrl: change.source_url,
			sourceHost,
			noticeLabel,
			noticeAria,
			note: change.note ? change.note[locale] : null,
		};
	});

	const earlier: EarlierCouncilRow[] = council.earlier.map((entry) => {
		const ref = electionsBySlug.get(entry.election);
		const year = isoYear(entry.date);
		const sourceHost = urlHost(entry.source_url);
		const sourceLabel = formatSourceLinkLabel(
			entry.source_url,
			locale,
			fill(t.earlierSourceLink, { year, host: sourceHost }),
		);
		return {
			electionSlug: entry.election,
			electionHref: ref ? electionPath(locale, ref.slug) : null,
			year,
			dateFormatted: formatIsoDate(entry.date, locale),
			total: entry.seats.total,
			majority: entry.seats.majority,
			sourceUrl: entry.source_url,
			sourceHost,
			sourceLabel,
			sourceAria: isArchiveHost(sourceHost) ? `${sourceLabel}: ${year}` : undefined,
			groups: entry.seats.groups.map((g) => ({
				name: g.name,
				seats: g.seats,
				colourClass: resolvePartyColourClass(g.party_key, partyMap),
			})),
		};
	});

	const elsewhere: ElsewhereCard[] = council.elsewhere.map((item) => {
		const host = urlHost(item.url);
		const title = item.title[locale];
		const openLabel = formatSourceLinkLabel(item.url, locale, fill(t.elsewhereOpenLink, { host }));
		return {
			level: item.level,
			levelLabel: t.levels[item.level],
			title,
			url: item.url,
			host,
			openLabel,
			openAria: fill(t.elsewhereOpenAria, { label: openLabel, title }),
		};
	});

	const sourceHost = urlHost(council.source_url);

	return {
		municipality: council.area.name,
		asOfFormatted: formatIsoDate(council.as_of, locale),
		asOfIso: council.as_of,
		sourceUrl: council.source_url,
		sourceHost,
		sourceOpenLabel: formatSourceLinkLabel(council.source_url, locale, fill(t.sourceOpenLink, { host: sourceHost })),
		electionTitle: baseElection ? baseElection.title[locale] : null,
		electionHref: baseElection ? electionPath(locale, baseElection.slug) : null,
		hemicycle,
		seatsTotal: council.seats.total,
		seatsMajority: council.seats.majority,
		hasDirectSeats: council.seats.groups.some((g) => g.direct_seats !== null),
		seatRows,
		seatsCsvHref: seatsCsv.href,
		seatsCsvFileName: seatsCsv.fileName,
		members,
		memberProfileHost,
		changes,
		earlier,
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
