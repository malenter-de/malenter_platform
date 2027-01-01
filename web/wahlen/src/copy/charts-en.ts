// British English interface text for PlacesByParty ("How the <parts> voted").
// Must satisfy the exact shape of charts-de.ts.

import type { InstanceWords } from "../lib/words.ts";
import type { ChartsCopy } from "./charts-de.ts";

export function buildChartsEn(words: InstanceWords["en"]): ChartsCopy {
	return {
		placesHeading: `How the ${words.part.plural} voted`,
		placesPartyLegend: "Party",
		placesCandidateLegend: "Candidate",
		placesOptionLegend: "Option",
		placesAllMunicipality: "All of {municipality}",
		placesTickCaption: "All of {municipality}.",
		placesRankingBasisBallotBox:
			"The bars and {municipality} show polling-station votes only; places counted differently are listed below.",
		placesRankingBasisAll:
			"The bars and {municipality} count polling-station and postal votes together; places counted differently are listed below.",
		placesRankingBasisWithoutPostal:
			"The bars and {municipality} are counted without postal votes; places counted differently are listed below.",
		placesRankingBasisPostal:
			"The bars and {municipality} show postal votes only; places counted differently are listed below.",
		placesMissingHeading: "Without figures in this comparison:",
		placesAnnounceParty: "{party}: places ordered by share",
		placesFoldedOmitted: "Further options are included in the table and CSV download.",
	};
}
