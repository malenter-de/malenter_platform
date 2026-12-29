// British English interface text for interactive line charts (Turnout), folded
// history changes table, and the places strip chart.
// Must satisfy the exact shape of charts-de.ts.

import type { ChartsCopy } from "./charts-de.ts";

export const chartsEn: ChartsCopy = {
	hintLines: "Tap a year or a party.",
	hintKinds: "Tap a year or an election kind.",
	hintYearsOnly: "Tap a year.",
	unitGroupLabel: "Choose display unit",
	unitShare: "Share",
	unitVotes: "Votes",
	kindFilterLabel: "Highlight an election kind",
	selectYearAria: "Select {title}",
	prevElection: "Previous election",
	nextElection: "Next election",
	readoutFullResult: "Full result",
	readoutOmitted: "Further parties are not listed here.",
	readoutVotersOf: "{voters} of {entitled}",
	readoutNoChange: "–",
	announceYear: "{title}: {summary}",
	announcePartySelected: "{party} highlighted",
	announceAllParties: "All parties shown",
	announceUnit: "Showing: {unit}",
	glSlotNew: "new",
	glSlotReturned: "back",
	glSlotNotStated: "not stated",
	glReasonsHeading: "Why some elections have no comparison",
	changesTableToggle: "Expand election-to-election changes table",
	changesTableHeading: "Changes from election to election",
	changesTableLead: "Change in percentage points and votes compared with the previous election.",
	changesTableComparedSub: "vs. {year}",
	changesCsvDownload: "Download changes table as CSV",
	changesCsvPointsUnit: "pp",
	changesCsvVotesUnit: "votes",
	stripHeading: "How differently the places voted",
	stripDotAria: "Highlight {place}: {party} {share}",
	stripLegendDot: "one place",
	stripAnnouncePlace: "{place} highlighted: {summary}",
	stripAnnounceClear: "No single place highlighted",
	stripFoldedOmitted: "Further options under Other are included in the CSV download.",
};
