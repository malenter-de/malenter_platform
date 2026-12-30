// Pure TypeScript types for municipal council view models (council-models.ts).

import type { Council } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import type { SentenceModel } from "./finding-sentences.ts";
import type { HemicycleLayout } from "./hemicycle-geometry.ts";

export interface CouncilSeatRow {
	readonly name: string;
	readonly seats: number;
	readonly seatsText: string;
	readonly changeText: string | null;
	readonly colourClass: string;
	readonly shape: MarkerShape;
}

export interface CouncilLostGroup {
	readonly name: string;
	readonly seatsText: string;
	readonly colourClass: string;
	readonly shape: MarkerShape;
}

export interface CouncilStripGroup {
	readonly name: string;
	readonly seats: number;
	readonly colourClass: string;
	readonly isNeutral: boolean;
	readonly shape: MarkerShape;
}

export interface CouncilLegendItem {
	readonly name: string;
	readonly colourClass: string;
	readonly shape: MarkerShape;
}

export interface CouncilStripItem {
	readonly electionHref: string | null;
	readonly year: string;
	readonly total: number;
	readonly majority: number;
	readonly widthPct: number;
	readonly majorityLeftPct: number;
	readonly groups: readonly CouncilStripGroup[];
}

export interface CouncilSourceLink {
	readonly url: string;
	readonly label: string;
	readonly aria: string | undefined;
}

export interface CouncilMemberItem {
	readonly name: string;
	readonly role: string | null;
	readonly sinceFormatted: string | null;
	readonly sinceIso: string | null;
	readonly sinceUrl: string | null;
	readonly sinceIsElectionDay: boolean;
	readonly sinceMissing: boolean;
	readonly isReplacement: boolean;
	readonly replacementNote: string | null;
	readonly profileUrl: string | null;
}

export interface CouncilChangeRow {
	readonly dateFormatted: string | null;
	readonly dateIso: string | null;
	readonly group: string;
	readonly sourceUrl: string | null;
	readonly noticeLabel: string | null;
	readonly noticeAria: string | null;
	readonly note: string | null;
}

export interface CouncilMemberGroup {
	readonly name: string;
	readonly seatsLabel: string | null;
	readonly colourClass: string;
	readonly shape: MarkerShape | null;
	readonly members: readonly CouncilMemberItem[];
	readonly otherChanges: readonly CouncilChangeRow[];
}

export interface ElsewhereCard {
	readonly level: Council["elsewhere"][number]["level"];
	readonly levelLabel: string;
	readonly title: string;
	readonly url: string;
	readonly openLabel: string;
	readonly openAria: string;
}

export interface CouncilViewModel {
	readonly municipality: string;
	readonly sentence: SentenceModel | null;
	readonly electionDateFormatted: string | null;
	readonly asOfFormatted: string;
	readonly previousYear: string | null;
	readonly sourceUrl: string;
	readonly sourceHost: string;
	readonly sourceOpenLabel: string;
	readonly sourcePublishers: readonly string[];
	readonly earlierSources: readonly CouncilSourceLink[];
	readonly electionTitle: string | null;
	readonly electionHref: string | null;
	readonly hemicycle: HemicycleLayout;
	readonly seatsTotal: number;
	readonly seatsMajority: number;
	readonly seatRows: readonly CouncilSeatRow[];
	readonly lostAllSeats: readonly CouncilLostGroup[];
	readonly seatsCsvHref: string;
	readonly seatsCsvFileName: string;
	readonly earlierStrips: readonly CouncilStripItem[];
	readonly visibleStrips: readonly CouncilStripItem[];
	readonly foldedStrips: readonly CouncilStripItem[];
	readonly earlierLegend: readonly CouncilLegendItem[];
	readonly earliestCouncilYear: string | null;
	readonly memberGroups: readonly CouncilMemberGroup[];
	readonly unmatchedChanges: readonly CouncilChangeRow[];
	readonly memberProfileHost: string | null;
	readonly elsewhere: readonly ElsewhereCard[];
}
