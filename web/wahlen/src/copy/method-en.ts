// British English copy for /en/method/ in the elections portal.
// Matches method-de.ts section for section.

import { enMethodPartPluralPhrase, type InstanceWords } from "../lib/words.ts";
import type { MethodCopy } from "./method-de.ts";

export function buildMethodEn(words: InstanceWords["en"]): MethodCopy {
	const muni = words.municipality;
	const part = words.part;
	return {
		heading: "Method",
		lead: "From the official file to the figure on the page: which sources we use, how figures are checked, and what is never compared.",
		jumpNavLabel: "Sections on this page",
		exampleLinkPrefix: "See it on the portal:",
		sources: {
			id: "sources",
			heading: "From the official file to the figure",
			paragraphs: [
				"This portal shows official election results only – no forecasts, no exit polls, and no political commentary. Figures appear here with the final result; preliminary ones, clearly marked, on the day after the election at the earliest.",
				"Every file read is archived unchanged with its SHA-256 checksum, never redistributed here. Below every result a direct link leads to the source – to the publisher's own address or, where no current official file is online, to the archived copy or transcription of the printed report.",
			],
			publishersLead: "Publishers in this release:",
			linkDataLabel: "All files and sources on “Data and sources”",
			linkElectionLabel: "Example source citations on {title}",
		},
		checks: {
			id: "checks",
			heading: "How figures are checked – and what this release checked",
			introParagraph: `Before an election is published, automated checks verify the arithmetic sums wherever the official file states the figure to compare with. Where a file omits a separate ${muni.singular} total or a valid-votes count, that check does not run for that election and is never marked as passed.`,
			coverageLead: "Checks run in this release:",
			checkLabels: {
				votes_equal_valid: "Ballot options add up to valid votes",
				ballots_equal_voters: "Valid and invalid votes add up to voters",
				voters_within_entitled: "Voters stay within entitled voters",
				units_equal_total: `All polling districts add up to the printed ${muni.singular} total`,
				places_complete: `All places of the ${muni.singular} are covered`,
				options_mapped: "All ballot options are mapped",
				second_source: "Cross-check against a second official source",
			},
			checkCoverageLine: "{label}: in {count} of {total} elections",
			checkCoverageSingleTotal: "{label}: in {count} of 1 election",
			scopeMany: "in {count} of {total} elections",
			scopeSingleTotal: "in {count} of 1 election",
			secondSourceParagraph: `Wherever a second official publisher releases the same election – in this release {scope} – both files are cross-checked on every overlapping figure and level. Where a second source covers only the ${muni.singular} total or only a subset of figures, that narrower scope is stated directly at the check on the election page; any unexplained mismatch stops publication.`,
			summedValidParagraph:
				"Where an official file omits a separate valid-votes column – in this release {scope} – valid votes are summed from the reported options and marked directly at the figure on both the election page and the turnout table as summed up.",
			linkUnitsTotalLabel: "Polling-district sum check and checks on {title}",
			linkSumCheckLabel: "Arithmetic checks on {title}",
			linkSecondSourceLabel: "Second-source cross-check and checks on {title}",
			linkSummedValidLabel: "Example of summed valid votes on {title}",
		},
		places: {
			id: "places",
			heading: "How polling districts form a place",
			paragraphs: [
				`Official files count by polling districts whose numbers and polling stations can change over the years. Residents, however, think in ${enMethodPartPluralPhrase(part)}.`,
				"We therefore group each polling district into its place and cite the underlying official records in the place's district-history table; for older elections without documentary proof, the table marks the assignment openly as plausible. Where a larger town centre spans several polling districts, we show it as one place first and let you unfold the single districts beneath it.",
				"Whenever boundaries, numbering, or the counting basis change, the line is not smoothed over but drawn as a break in the series with its reason. The portal does not yet include a polling-district map; instead, each place page lists its assigned districts and evidence as a table.",
			],
			linkPlacesLabel: "All places and their polling districts",
			linkPlaceMembershipLabel: "District assignment and evidence for {place}",
		},
		postal: {
			id: "postal-votes",
			heading: "What postal votes do to a place's figures – and why turnout is sometimes missing",
			pooledMixedIntro: `In some elections polling districts count postal ballots alongside ballot-box votes; in others all postal ballots are pooled and counted in separate postal districts for the whole ${muni.singular}.`,
			pooledOnlyIntro: `In this release postal ballots are pooled and counted in separate postal districts for the whole ${muni.singular}.`,
			pooledTurnout: `Postal voters remain on their ${part.singular}'s electoral roll (entitled voters) while their ballots are counted in a postal district. Computing an overall turnout for that ${part.singular} would therefore be artificially too low. Instead, we show the ballot-box share and the share of entitled voters issued a polling card.`,
			pooledYardstick: `Because postal voters often vote differently from ballot-box voters, a place's ballot-box result is only ever shown beside the ${muni.singular}'s ballot-box yardstick – never beside the ${muni.singular} total including post. Where a page counts all votes (polling station and post together), it stays silent instead of repeating a notice; a notice appears only where postal votes are missing or counted separately. Every comparison line on the portal compares areas on the same counting basis.`,
			noPooledParagraph:
				"In this release postal ballots are counted inside the polling districts or reported in the overall total. Where a page counts all votes, it does not say so each time; a notice appears only where something else is counted.",
			withheldParagraph:
				"When a source omits postal votes or does not state whether they are included, overall turnout is withheld.",
			postalSharesHeading: `Postal-vote share across the ${muni.singular} over time`,
			postalSharesLead:
				"Share of entitled voters with a polling card across {municipality} – the higher this share, the further polling-station figures diverge from the overall total:",
			linkTurnoutLabel: "Turnout and polling-card share over the years",
			linkBallotBoxLabel: "Ballot-box result, yardstick, and postal votes on {title}",
			linkWithheldLabel: "Election with withheld overall turnout: {title}",
		},
		comparisons: {
			id: "comparisons",
			heading: "What is compared – and what never",
			paragraphs: [
				`Changes in percentage points and votes are shown only between two elections of the same kind, on the same counting basis, and across comparable place boundaries. A federal election is never joined by a line to a ${muni.adjective} one, and a figure whose postal basis is unknown is never compared – not even with another unknown. Where the ${muni.singular} is counted without postal votes while a larger reference area includes them, the reference area's official shares stand beside the result with a notice, never as a percentage-point difference.`,
				"Changes are always the exact difference between two official results (gains and losses). We do not publish estimated voter transitions between individual parties: the ballot is secret, and a small number of polling districts cannot support a reliable estimate.",
				"All options are ordered strictly by votes in that election; options below 5.0%, as well as residual summary groups already grouped in the official file, fold under “Other” by one uniform rule and open with a single click. The name printed on the ballot stays as published; lines over the years follow a documented party identity.",
			],
			linkHistoryLabel: "Time series and breaks over the years ({kind})",
			linkElectionComparisonLabel: "Changes and refusal reasons on {title}",
			linkPlaceCompareLabel: "Place comparison on the same basis for {place}",
		},
		rounding: {
			id: "rounding",
			heading: "Rounding, zero, and missing values",
			paragraphs: [
				"Every share and percentage-point change is computed once from exact integer counts in the read API and rounded half up to one decimal place – never in the browser. Because of rounding, the sum of all shares can differ slightly from 100%.",
				"Zero means zero, while a dash (–) means the official file does not state the value. Where an option won at least one vote but its share rounds to 0.0%, the page shows “< 0.1 %”; the CSV file keeps the exact figure from the answer.",
				`Where the official file states vote counts, bars and tables show them beside the share – in a small ${part.singular} a handful of votes moves a whole percentage point. Lines over time show shares only; the counts are in the table below the chart.`,
			],
			linkElectionLabel: "Shares, vote counts, and Other on {title}",
			linkDataLabel: "Exact integer counts in the open files on “Data and sources”",
		},
		missing: {
			id: "missing",
			heading: "What is missing",
			paragraphs: [
				"Known gaps are named explicitly instead of left out silently. Missing elections, seats-only records without vote counts, or unresolved polling-district assignments appear with their period and status directly in the overviews.",
			],
			gapsCountLine: "This release documents {count} known data gaps.",
			gapsCountOne: "This release documents 1 known data gap.",
			gapsCountNone: "No open data gaps are currently recorded for the published period.",
			unresolvedLine: "For {count} elections, district figures exist but cannot be assigned unambiguously to places.",
			unresolvedOne: "For 1 election, district figures exist but cannot be assigned unambiguously to places.",
			linkGapsLabel: "All named gaps under “Elections”",
			linkDirectVotesLabel: "Direct votes and unknown outcomes under “Direct votes”",
		},
		independent: {
			id: "independent",
			heading: `Independent of the ${muni.singular}`,
			body: `This portal is an independent civic project and not an official website of the ${muni.singular}. The official result published by the respective returning officer is always binding.`,
			linkGlossaryLabel: "All terms in the glossary",
			linkDataLabel: "All open files and API addresses",
		},
	};
}
