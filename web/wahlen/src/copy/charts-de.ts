// German interface text for PlacesByParty ("So haben die Orte gewählt").
// Written in short, neutral "du" form matching the rest of the portal.

export const chartsDe = {
	placesHeading: "So haben die Orte gewählt",
	placesPartyLegend: "Partei",
	placesCandidateLegend: "Kandidatin oder Kandidat",
	placesOptionLegend: "Wahlvorschlag",
	placesAllMunicipality: "Ganz {municipality}",
	placesTickCaption: "Ganz {municipality}.",
	placesRankingBasisBallotBox:
		"Die Balken und {municipality} zeigen nur Stimmen aus dem Wahllokal; anders gezählte Orte stehen darunter.",
	placesRankingBasisAll:
		"Die Balken und {municipality} zählen Wahllokal und Briefwahl zusammen; anders gezählte Orte stehen darunter.",
	placesRankingBasisWithoutPostal:
		"Die Balken und {municipality} sind ohne Briefwahl gezählt; anders gezählte Orte stehen darunter.",
	placesRankingBasisPostal:
		"Die Balken und {municipality} zeigen nur Briefwahlstimmen; anders gezählte Orte stehen darunter.",
	placesMissingHeading: "Ohne Zahlen in diesem Vergleich:",
	placesAnnounceParty: "{party}: Orte nach Anteil geordnet",
	placesFoldedOmitted: "Weitere Wahlvorschläge stehen in der Tabelle und CSV-Datei.",
};

export type ChartsCopy = typeof chartsDe;
