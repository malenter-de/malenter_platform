// Pure TypeScript types for municipal council view models (council-models.ts).

import type { Council } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import type { SentenceModel } from "./finding-sentences.ts";
import type { HemicycleLayout } from "./hemicycle-geometry.ts";

export interface CouncilSeatRow {
	readonly name: string;
	readonly partyKey: string | null;
	readonly seats: number;
	readonly directSeats: number | null;
	readonly colourClass: string;
	readonly shape: MarkerShape;
}

export interface CouncilCompareRow {
	readonly key: string;
	readonly name: string;
	readonly colourClass: string;
	readonly shape: MarkerShape | null;
	readonly currentSeats: number | null;
	readonly currentLabel: string;
	readonly currentIsNotStated: boolean;
	readonly previousSeats: number | null;
	readonly previousLabel: string;
	readonly previousIsNotStated: boolean;
}

export interface CouncilCompareTable {
	readonly currentYear: string;
	readonly previousYear: string | null;
	readonly currentTotal: number;
	readonly previousTotal: number | null;
	readonly rows: readonly CouncilCompareRow[];
}

export interface CouncilStripGroup {
	readonly key: string;
	readonly name: string;
	readonly seats: number;
	readonly colourClass: string;
	readonly isNeutral: boolean;
	readonly shape: MarkerShape;
	readonly widthPct: number;
	readonly showIcon: boolean;
	readonly showCount: boolean;
}

export interface CouncilStripItem {
	readonly id: string;
	readonly isCurrent: boolean;
	readonly electionSlug: string;
	readonly electionHref: string | null;
	readonly year: string;
	readonly total: number;
	readonly majority: number;
	readonly widthPct: number;
	readonly majorityLeftPct: number;
	readonly sourceUrl: string | null;
	readonly sourceLabel: string | null;
	readonly sourceAria: string | undefined;
	readonly groups: readonly CouncilStripGroup[];
}

export interface CouncilMemberItem {
	readonly name: string;
	readonly group: string;
	readonly role: string | null;
	readonly sinceFormatted: string | null;
	readonly sinceIso: string | null;
	readonly sinceUrl: string | null;
	readonly sinceIsElectionDay: boolean;
	readonly sinceMissing: boolean;
	readonly profileUrl: string | null;
}

export interface CouncilMemberGroup {
	readonly name: string;
	readonly seats: number | null;
	readonly seatsLabel: string | null;
	readonly colourClass: string;
	readonly shape: MarkerShape | null;
	readonly members: readonly CouncilMemberItem[];
}

export interface CouncilChangeRow {
	readonly dateFormatted: string | null;
	readonly dateIso: string | null;
	readonly group: string;
	readonly colourClass: string;
	readonly shape: MarkerShape | null;
	readonly sourceUrl: string | null;
	readonly noticeLabel: string | null;
	readonly noticeAria: string | null;
	readonly note: string | null;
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
	readonly sentence: SentenceModel | null;
	readonly electionDateIso: string | null;
	readonly electionDateFormatted: string | null;
	readonly electionYear: string;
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
	readonly seatRows: readonly CouncilSeatRow[];
	readonly compareTable: CouncilCompareTable;
	readonly seatsCsvHref: string;
	readonly seatsCsvFileName: string;
	readonly strips: readonly CouncilStripItem[];
	readonly visibleStrips: readonly CouncilStripItem[];
	readonly foldedStrips: readonly CouncilStripItem[];
	readonly earliestCouncilYear: string;
	readonly memberGroups: readonly CouncilMemberGroup[];
	readonly memberProfileHost: string | null;
	readonly changes: readonly CouncilChangeRow[];
	readonly elsewhere: readonly ElsewhereCard[];
}
