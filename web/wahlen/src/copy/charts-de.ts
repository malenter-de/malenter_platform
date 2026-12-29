// German interface text for interactive line charts (Turnout), folded history
// changes table, and the places strip chart.
// Written in short, neutral "du" form matching the rest of the portal.

export const chartsDe = {
	hintKinds: "Tippe auf ein Jahr oder eine Wahlart.",
	hintYearsOnly: "Tippe auf ein Jahr.",
	kindFilterLabel: "Wahlart hervorheben",
	selectYearAria: "{title} auswählen",
	prevElection: "Vorherige Wahl",
	nextElection: "Nächste Wahl",
	readoutFullResult: "Ganzes Ergebnis",
	readoutVotersOf: "{voters} von {entitled}",
	readoutNoChange: "–",
	announceYear: "{title}: {summary}",
	announcePartySelected: "{party} hervorgehoben",
	announceAllParties: "Alle Parteien sichtbar",
	glSlotNew: "neu",
	glSlotReturned: "wieder dabei",
	glSlotNotStated: "keine Angabe",
	glReasonsHeading: "Warum einzelne Wahlen keinen Vergleich haben",
	changesTableToggle: "Veränderungen von Wahl zu Wahl als Tabelle aufklappen",
	changesTableHeading: "Veränderungen von Wahl zu Wahl",
	changesTableLead: "Veränderung in Prozentpunkten und Stimmen gegenüber der jeweils vorherigen Wahl.",
	changesTableComparedSub: "ggü. {year}",
	changesCsvDownload: "Veränderungen als CSV herunterladen",
	changesCsvPointsUnit: "Pp.",
	changesCsvVotesUnit: "Stimmen",
	stripHeading: "So verschieden haben die Orte gewählt",
	stripDotAria: "{place} hervorheben: {party} {share}",
	stripLegendDot: "ein Ort",
	stripAnnouncePlace: "{place} hervorgehoben: {summary}",
	stripAnnounceClear: "Kein einzelner Ort hervorgehoben",
	stripFoldedOmitted: "Weitere Wahlvorschläge unter Übrige stehen in der CSV-Datei.",
};

export type ChartsCopy = typeof chartsDe;
