// German copy for /daten/ and /llms.txt in the elections portal.
// Resident-friendly, short sentences, "du" tone, no municipality hardcoded.

export const dataDe = {
	heading: "Quellen und Daten",
	lead: "Hier findest du alle offenen Dateien dieser Veröffentlichung, die Adressen der Lese-Schnittstelle (API), Stand und Zitierhinweis.",
	jumpNavLabel: "Abschnitte auf dieser Seite",
	downloadsHeading: "Datensatz-Dateien",
	downloadsIntro:
		"Du kannst den gesamten Datensatz frei weiterverwenden (Lizenz: {licence}). Die drei meistgenutzten Tabellen stehen oben, alle weiteren Dateien lassen sich aufklappen.",
	moreFilesToggle:
		"Weitere {count} Dateien dieser Veröffentlichung anzeigen (Parquet, Bezirke, Sitze, Quellen, Prüfungen)",
	moreFilesToggleSingular: "1 weitere Datei dieser Veröffentlichung anzeigen",
	downloadsEmptyNotice:
		"Diese Veröffentlichung enthält bisher nur die eingefrorenen JSON-Antworten der Lese-Schnittstelle (und CSV-Tabellen direkt auf den einzelnen Wahl-, Orts- und Verlaufsseiten). Die vollständigen CSV- und Parquet-Dateien liegen in diesem Archiv noch nicht vor.",
	downloadsEmptyReleaseLink: "Veröffentlichung {tag} auf {host} ansehen",
	downloadsEmptyLeaving: "Verlässt dieses Portal.",
	fileFormatLabel: "Format",
	fileSizeLabel: "Größe",
	fileLicenceLabel: "Lizenz",
	formats: {
		csv: "CSV",
		parquet: "Parquet",
		json: "JSON",
		txt: "Text",
		other: "Datei",
	} as Record<string, string>,
	fileDescriptions: {
		"votes.csv":
			"Alle amtlichen Stimmenzahlen je Wahl, Wahlbezirk, Stimmart und Wahlvorschlag als direkt lesbare Tabelle.",
		"turnout.csv":
			"Wahlberechtigte, Wählende, Wahlscheine sowie gültige und ungültige Stimmen je Wahl, Bezirk und Stimmart.",
		"elections.csv":
			"Alle veröffentlichten Wahlen mit Datum, Wahlart, Granularität, Ergebnisstand und redaktionellen Hinweisen.",
		"votes.parquet":
			"Alle Stimmenzahlen aus votes.csv im spaltenorientierten Parquet-Format für schnelle Auswertungen.",
		"turnout.parquet": "Alle Wahlbeteiligungszahlen aus turnout.csv im spaltenorientierten Parquet-Format.",
		"options.csv": "Alle angetretenen Wahlvorschläge, Listen, Kandidaturen und Parteizuordnungen je Wahl.",
		"units.csv":
			"Alle ausgezählten Wahlbezirke, Briefwahlbezirke und Summenzeilen mit Ortszuordnung, Zählgrundlage und Belegen.",
		"places.csv": "Die Ortsteile der Gemeinde mit stabilem Schlüssel, Namen und Reihenfolge.",
		"seats.csv": "Amtliche Sitzverteilungen und Direktmandate je Partei oder Wählergruppe.",
		"council.csv": "Aktuelle Zusammensetzung der Gemeindevertretung aus den öffentlichen Bekanntmachungen.",
		"dates.csv": "Bekannte kommende Wahltermine mit Verbindlichkeit, Quelle und Prüfdatum.",
		"gaps.csv": "Alle dokumentierten Datenlücken mit Zeitraum, fehlender Ebene und aktuellem Stand.",
		"sources.csv":
			"Jede eingelesene amtliche Originaldatei mit Herausgeber, Adresse, SHA-256-Prüfsumme, Abrufdatum und Lizenz.",
		"checks.csv": "Alle rechnerischen Prüfungen und Zweitquellen-Abgleiche je Wahl und Quelldatei.",
		"datapackage.json":
			"Maschinenlesbare Beschreibung aller zwölf CSV-Tabellen mit Spalten, Einheiten und Codes (Frictionless).",
		"manifest.json":
			"Verzeichnis dieser Veröffentlichung mit Version, Quellenübersicht sowie Größe und SHA-256 jeder Datei.",
		"LICENSE.txt": "Vollständiger Lizenztext ({licence}) samt Quellen- und Nutzungsbedingungen aller Herausgeber.",
	} as Record<string, string>,
	fileDescriptionFallback: "Offene Datei dieser Veröffentlichung ({licence}).",
	apiHeading: "Lese-Schnittstelle (API) und maschinenlesbare Dateien",
	apiIntro:
		"Jede Antwort der Lese-Schnittstelle liegt als feste JSON-Datei unter dieser Veröffentlichung. Hänge einfach „.json“ an einen als eingefroren markierten Pfad aus der OpenAPI-Beschreibung an.",
	apiPrefixLabel: "Präfix dieser Veröffentlichung:",
	apiOpenApiDesc:
		"OpenAPI-3.1-Beschreibung aller Endpunkte und Felder, gebunden an das feste Präfix dieser Veröffentlichung.",
	apiLlmsDeDesc: "Kompakter Einstieg auf Deutsch für KI-Assistenten und Skripte mit allen Adressen und Regeln.",
	apiLlmsEnDesc: "Kompakter Einstieg auf Englisch für KI-Assistenten und Skripte aus denselben Daten.",
	apiRunningOnlyNote:
		"Der Endpunkt /v1/elections/{ars}/results liefert Rohzeilen nur über einen laufenden API-Server; für alle Rohdaten nutze direkt votes.csv oder votes.parquet.",
	workedHeading: "Ein konkretes Beispiel",
	workedLead:
		"So holst du dir in zwei Schritten erst die Liste aller Wahlen und danach ein vollständiges Wahlergebnis:",
	workedStep1: "1. Alle Wahlen und Lücken der Gemeinde abrufen:",
	workedStep2: "2. Danach mit dem Schlüssel (slug) das vollständige Ergebnis einer Wahl laden – hier {title}:",
	workedFieldsNote:
		"Die Antwort liefert unter anderem election (Metadaten), result (Gesamtergebnis), places (Ortsteile), units (Wahl- und Briefwahlbezirke), checks (Prüfungen), notes (Hinweise) und sources (amtliche Quellen).",
	apiEndpointsHeading: "Alle eingefrorenen JSON-Adressen dieser Veröffentlichung",
	apiEndpoints: {
		areas: "Alle Gemeinden, für die diese Veröffentlichung Ergebnisse enthält.",
		catalogue: "Alle Wahlen dieser Gemeinde (neueste zuerst), Parteien und bekannte Lücken.",
		election: "Vollständiges Ergebnis einer Wahl – Beispiel: {title}.",
		places: "Alle Ortsteile der Gemeinde und welche Wahlbezirke wann zu ihnen gehörten.",
		place: "Verlauf eines einzelnen Ortsteils über alle Wahlen – Beispiel: {place}.",
		history: "Verlauf einer Wahlart über alle Jahre in der ganzen Gemeinde – Beispiel: {kind}.",
		turnout: "Wahlbeteiligung und Anteil mit Wahlschein über alle Wahlarten hinweg.",
		council: "Aktuelle Gemeindevertretung, Sitzwechsel seit der Wahl und frühere Gemeindevertretungen.",
		coming: "Kommende Wahltermine mit Angabe zur Verbindlichkeit.",
		directVotes: "Bürgerentscheide, Volksentscheide, nicht zugelassene Bürgerbegehren und Verfahrensregeln.",
	},
	releaseHeading: "Version und Stand",
	releaseLabel: "Version (Release)",
	releaseDate: "Veröffentlicht am",
	releaseLicence: "Datenlizenz",
	releaseLicenceFile: "Vollständiger Lizenz- und Quellenhinweis (LICENSE.txt)",
	releaseCodeLicence: "Code-Lizenz",
	releaseCodeLicenceValue: "MIT",
	releaseArs: "Amtlicher Regionalschlüssel (ARS)",
	releaseCoverage: "Umfang",
	releaseCoverageValue: "{elections} Wahlen ({fromYear}–{toYear})",
	releaseCoverageSingleYear: "{elections} Wahlen ({year})",
	releaseCoverageOne: "1 Wahl ({year})",
	releaseCoverageNone: "Keine Wahlen in dieser Veröffentlichung",
	releasePlacesValue: "{count} Orte",
	citeHeading: "So zitierst du diese Daten",
	citeLead:
		"Jede Veröffentlichung behält dauerhaft ihre eigene Adresse mit Versionsnummer. Nutze diese feste Adresse, damit jede Zahl später exakt nachvollziehbar bleibt.",
	citeExampleLabel: "Vorschlag für die Quellenangabe:",
	citeTemplate:
		"{project}: Wahlen {municipality}, Veröffentlichung {label} (Stand {date}), {url}, Lizenz: {licence} – auf Grundlage der amtlichen Wahldaten der jeweils genannten Wahlleitungen.",
	citePublisherNote:
		"Nenne bei konkreten Ergebnissen bitte zusätzlich die jeweilige amtliche Wahlleitung oder Statistikstelle aus der Quelle am Ergebnis (und aus LICENSE.txt / sources.csv). Originale Dateien werden hier nicht weiterverbreitet; verbindlich bleibt das Original beim Herausgeber.",
	methodLinkText: "Wie die Zahlen geprüft und zusammengeführt werden, erklärt die Methode",
	llms: {
		title: "Wahlen {municipality}",
		summary:
			"Amtliche Wahlergebnisse für {municipality} (ARS {ars}) – keine Prognosen, kein Kommentar, jede Zahl mit Zählgrundlage und amtlicher Quelle.",
		independence: "Unabhängiges Projekt – dies ist keine offizielle Seite von {municipality}.",
		releaseHeading: "Veröffentlichung",
		municipalityLabel: "Gemeinde",
		arsLabel: "Amtlicher Regionalschlüssel (ARS)",
		releaseLabel: "Version (Release)",
		releasedAtLabel: "Veröffentlicht am",
		dataLicenceLabel: "Datenlizenz",
		codeLicenceLabel: "Code-Lizenz",
		electionsLabel: "Enthaltene Wahlen",
		placesLabel: "Ortsteile",
		portalHeading: "Seiten im Wahlportal",
		homeLabel: "Startseite",
		electionsPageLabel: "Alle Wahlen und Lücken",
		placesPageLabel: "Orte und Wahlbezirke",
		turnoutPageLabel: "Wahlbeteiligung und Briefwahl",
		historyPageLabel: "Verlauf: {kind}",
		councilPageLabel: "Gemeindevertretung",
		datesPageLabel: "Kommende Wahltermine",
		icsLabel: "Wahltermine als Kalender (ICS)",
		directVotesPageLabel: "Abstimmungen (Bürger- und Volksentscheide)",
		dataPageLabel: "Quellen und Daten",
		methodPageLabel: "Methode",
		glossaryPageLabel: "Glossar",
		counterpartLlmsLabel: "Englische Übersicht (llms.txt)",
		apiHeading: "Eingefrorene Lese-Schnittstelle (API)",
		apiNote:
			"Jeder mit x-frozen: true markierte Pfad in der OpenAPI-Datei liegt als statische JSON-Datei unter dem Präfix dieser Veröffentlichung (Pfad + .json).",
		apiPrefixLabel: "Präfix",
		openApiLabel: "OpenAPI 3.1 (YAML)",
		workedHeading: "Beispielabruf",
		workedIntro: "1) Katalog aller Wahlen abrufen, 2) gewünschte Wahl über ihren slug laden:",
		filesHeading: "Offene Datensatz-Dateien",
		filesEmptyNote:
			"Diese Veröffentlichung enthält keine gesonderten CSV-/Parquet-Dateien im Archiv; nutze die eingefrorenen JSON-Antworten oder die CSV-Downloads auf den Einzelseiten. Release: {releaseUrl}",
		rulesHeading: "Wichtige Regeln für die Auswertung",
		rules: [
			"Jede Zahl trägt eine Zählgrundlage (basis): all (Urne und Brief), ballot_box (nur Urne, Briefwahl gesondert), postal (nur Brief), without_postal (ohne Briefwahl) oder unknown (Quelle macht keine Angabe).",
			"Niemals Urnenergebnisse eines Ortes mit dem Gesamtergebnis der Gemeinde inklusive Briefwahl vergleichen; Vergleiche folgen ausschließlich dem comparison-Objekt der API.",
			"Leere Felder (null) bedeuten keine Angabe in der amtlichen Datei – niemals null Prozent oder null Stimmen.",
			"Alle Anteile und Prozentpunkt-Veränderungen werden einmalig aus exakten Ganzzahlen kaufmännisch auf eine Nachkommastelle gerundet; Anteile unter 0,1 % mit Stimmen > 0 erscheinen als „< 0,1 %“.",
			"Veränderungen sind Differenzen zweier amtlicher Ergebnisse (Gewinne und Verluste), niemals geschätzte Wählerwanderungen.",
		],
		citeHeading: "Zitierhinweis",
	},
};

export type DataCopy = typeof dataDe;
