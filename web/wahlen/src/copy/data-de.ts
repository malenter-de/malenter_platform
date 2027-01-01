// German copy for /daten/ and /llms.txt in the elections portal.
// Resident-friendly, short sentences, "du" tone, no municipality hardcoded.

import { germanForms, type InstanceWords } from "../lib/words.ts";

export function buildDataDe(words: InstanceWords["de"]) {
	const muni = germanForms(words.municipality);
	const council = germanForms(words.council);
	const member = words.member;
	const part = germanForms(words.part);
	return {
		heading: "Daten und Quellen",
		lead: "Hier findest du alle offenen Dateien dieser Veröffentlichung, die Adressen der Lese-Schnittstelle (API), Stand und Zitierhinweis.",
		jumpNavLabel: "Abschnitte auf dieser Seite",
		downloadsHeading: "Datensatz-Dateien",
		downloadsIntro:
			"Du kannst den gesamten Datensatz frei weiterverwenden (Lizenz: {licence}). Die drei Tabellen für den schnellen Einstieg stehen oben, alle weiteren Dateien lassen sich aufklappen.",
		moreFilesToggle:
			"Weitere {count} Dateien dieser Veröffentlichung anzeigen (Parquet, Bezirke, Sitze, Quellen, Prüfungen)",
		moreFilesToggleSingular: "1 weitere Datei dieser Veröffentlichung anzeigen",
		downloadsEmptyNotice:
			"Diese Veröffentlichung enthält bisher nur die eingefrorenen JSON-Antworten der Lese-Schnittstelle (und CSV-Tabellen direkt auf den einzelnen Wahl-, Orts- und Verlaufsseiten). Die vollständigen CSV- und Parquet-Dateien liegen in diesem Archiv noch nicht vor.",
		downloadsEmptyReleaseLink: "Veröffentlichung {tag} auf {host} ansehen",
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
			"places.csv": `Die ${part.plural} ${muni.defGen} mit stabilem Schlüssel, Namen und Reihenfolge.`,
			"seats.csv": "Amtliche Sitzverteilungen und Direktmandate je Partei oder Wählergruppe.",
			"council.csv": `Aktuelle Zusammensetzung ${council.defGen} aus den öffentlichen Bekanntmachungen.`,
			"dates.csv": "Bekannte kommende Wahltermine mit Verbindlichkeit, Quelle und Prüfdatum.",
			"gaps.csv": "Alle dokumentierten Datenlücken mit Zeitraum, fehlender Ebene und aktuellem Stand.",
			"sources.csv":
				"Jede eingelesene amtliche Originaldatei mit Herausgeber, Adresse, SHA-256-Prüfsumme, Abrufdatum und Lizenz.",
			"checks.csv": "Alle rechnerischen Prüfungen und Zweitquellen-Abgleiche je Wahl und Quelldatei.",
			"reference_turnout.csv":
				"Wahlbeteiligung und Stimmzahlen der übergeordneten Vergleichsgebiete (Bund und Land) je Wahl und Zählgrundlage.",
			"references.csv":
				"Amtliche Stimmenzahlen je Partei oder Bündnis in den übergeordneten Vergleichsgebieten (Bund und Land).",
			"direct_votes.csv":
				"Alle dokumentierten Bürger- und Volksentscheide sowie nicht zugelassene Bürgerbegehren mit Datum, Status und Quelle.",
			"direct_vote_options.csv":
				"Die Abstimmungsmöglichkeiten und Fragen der dokumentierten Bürger- und Volksentscheide.",
			"direct_vote_results.csv":
				"Amtliche Wahlbeteiligung und Quellenangaben der Bürger- und Volksentscheide je ausgezähltem Gebiet.",
			"direct_vote_counts.csv":
				"Stimmenzahlen je Abstimmungsmöglichkeit und Gebiet für die dokumentierten Bürger- und Volksentscheide.",
			"direct_vote_rules.csv":
				"Verfahrensschritte und Rechtsgrundlagen für Bürger- und Volksentscheide mit amtlichen Quellen.",
			"council_earlier.csv": `Sitzverteilungen früherer ${council.plural} aus früheren Wahlen und geprüften Bekanntmachungen.`,
			"council_changes.csv": `Sitzwechsel ${council.inCurrentDat} seit dem Wahltag ohne Namen früherer ${member.plural}.`,
			"council_elsewhere.csv": "Amtliche Links zu den Sitzverteilungen auf Kreis-, Landes-, Bundes- und Europaebene.",
			"election_notes.csv": "Redaktionelle und methodische Hinweise zu einzelnen Wahlen auf Deutsch und Englisch.",
			"datapackage.json":
				"Maschinenlesbare Beschreibung aller CSV-Tabellen dieser Veröffentlichung mit Spalten, Einheiten und Codes (Frictionless).",
			"manifest.json":
				"Verzeichnis dieser Veröffentlichung mit Version, Quellenübersicht sowie Größe und SHA-256 jeder Datei.",
			"LICENSE.txt":
				"Lizenz- und Quellenhinweis ({licence}) mit Link zur Lizenz sowie Angaben und Nutzungsbedingungen aller Herausgeber.",
		} as Record<string, string>,
		fileDescriptionFallback: "Offene Datei dieser Veröffentlichung ({licence}).",
		apiHeading: "Lese-Schnittstelle (API) und maschinenlesbare Dateien",
		apiIntro:
			"Jede eingefrorene Antwort der Lese-Schnittstelle liegt als feste JSON-Datei unter dieser Veröffentlichung. Hänge einfach „.json“ an einen Pfad aus der Liste unten oder aus der OpenAPI-Beschreibung an (dort als statische Datei markiert).",
		apiPrefixLabel: "Pfad-Präfix dieser Veröffentlichung:",
		apiOpenApiDesc:
			"Maschinenlesbare Beschreibung aller Abrufadressen und Felder (OpenAPI 3.1), gebunden an diese Veröffentlichung.",
		apiAktuellDesc:
			"Feste Adresse ohne Datum: nennt die aktuelle Veröffentlichung, ihr Pfad-Präfix, alle Wahlen, die OpenAPI-Beschreibung und die kurzen Textdateien.",
		apiBriefsDesc:
			"Kurze Textdatei mit den letzten Wahlen, Terminen, Lücken und Links zu allen weiteren Textdateien (je höchstens 9.000 Zeichen).",
		apiAskAiLabel: "Mit ChatGPT, Gemini oder Claude fragen",
		apiAskAiBadge: "Anleitung",
		apiAskAiDesc:
			"Kurze Anleitung zum Kopieren der Textdatei-Adressen mit drei Beispielfragen für gängige KI-Assistenten.",
		apiLlmsDeDesc: "Kompakter Einstieg auf Deutsch für KI-Assistenten und Skripte mit allen Adressen und Regeln.",
		apiLlmsEnDesc: "Kompakter Einstieg auf Englisch für KI-Assistenten und Skripte aus denselben Daten.",
		apiRunningOnlyNote:
			"Für vollständige Rohzeilen nutze direkt votes.csv oder votes.parquet oben auf dieser Seite; jede JSON-Adresse unten liegt statisch in dieser Veröffentlichung.",
		apiRunningOnlyEmptyNote:
			"In dieser Veröffentlichung nutzt du die festen JSON-Adressen unten oder die CSV-Tabellen direkt auf den Wahl-, Orts- und Verlaufsseiten.",
		workedHeading: "Ein konkretes Beispiel",
		workedLead:
			"So holst du dir in zwei Schritten erst die Liste aller Wahlen und danach ein vollständiges Wahlergebnis:",
		workedStep1: `1. Alle Wahlen und Lücken ${muni.defGen} abrufen:`,
		workedStep2: "2. Danach mit dem Wahl-Kürzel aus dieser Liste das vollständige Ergebnis laden – hier {title}:",
		workedFieldsNote: `Die JSON-Antwort enthält die Eckdaten der Wahl (Feld „election“), das Gesamtergebnis („result“), die ${part.plural} („places“), die einzelnen Wahl- und Briefwahlbezirke („units“), die automatischen Prüfungen („checks“), redaktionelle Hinweise („notes“) und die amtlichen Quellen („sources“).`,
		apiEndpointsHeading: "Diese JSON-Adressen gibt es – je Art ein Beispiel",
		apiEndpoints: {
			areas: `Alle ${muni.plural}, für die diese Veröffentlichung Ergebnisse enthält.`,
			catalogue: `Alle Wahlen ${muni.thisGen} (neueste zuerst), Parteien und bekannte Lücken.`,
			election: "Vollständiges Ergebnis einer Wahl – Beispiel: {title}.",
			places: `Alle ${part.plural} ${muni.defGen} und welche Wahlbezirke wann zu ihnen gehörten.`,
			place: `Verlauf ${part.oneSingleGen} über alle Wahlen – Beispiel: {place}.`,
			history: `Verlauf einer Wahlart über alle Jahre ${muni.inWholeDat} – Beispiel: {kind}.`,
			turnout: "Wahlbeteiligung und Anteil mit Wahlschein über alle Wahlarten hinweg.",
			council: `${council.currentNomCap}, Sitzwechsel seit der Wahl und frühere ${council.plural}.`,
			coming: "Kommende Wahltermine mit Angabe zur Verbindlichkeit.",
			directVotes: "Bürgerentscheide, Volksentscheide, nicht zugelassene Bürgerbegehren und Verfahrensregeln.",
		},
		releaseHeading: "Version und Stand",
		releaseLabel: "Version (Release)",
		releaseDate: "Veröffentlicht am",
		releaseLicence: "Datenlizenz",
		releaseLicenceFile: "Lizenz- und Quellenhinweis (LICENSE.txt)",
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
		citePublisherEmptyNote:
			"Nenne bei konkreten Ergebnissen bitte zusätzlich die jeweilige amtliche Wahlleitung oder Statistikstelle aus der Quelle am Ergebnis. Originale Dateien werden hier nicht weiterverbreitet; verbindlich bleibt das Original beim Herausgeber.",
		methodLinkText: "Wie die Zahlen geprüft und zusammengeführt werden, erklärt die Methode",
		llms: {
			title: "Wahlen {municipality}",
			summary:
				"Amtliche Wahlergebnisse für {municipality} (ARS {ars}) – keine Prognosen, kein Kommentar, jede Zahl mit Zählgrundlage und amtlicher Quelle.",
			independence: "Unabhängiges Projekt – dies ist keine offizielle Seite von {municipality}.",
			compactHeading: "Kompakte Textdateien für KI-Assistenten",
			compactSummary:
				"Jede Datei ist eigenständig, höchstens 9.000 Zeichen lang und nennt Regeln, Zählgrundlage und Seitenadressen. Öffne nur die ein oder zwei Dateien, die zur Frage passen.",
			aktuellLabel: "Feste Einstiegsadresse der aktuellen Veröffentlichung (JSON)",
			askAiPageLabel: "Anleitung „Mit ChatGPT, Gemini oder Claude fragen“",
			releaseHeading: "Veröffentlichung",
			municipalityLabel: muni.singular,
			arsLabel: "Amtlicher Regionalschlüssel (ARS)",
			releaseLabel: "Version (Release)",
			releasedAtLabel: "Veröffentlicht am",
			dataLicenceLabel: "Datenlizenz",
			codeLicenceLabel: "Code-Lizenz",
			electionsLabel: "Enthaltene Wahlen",
			placesLabel: part.plural,
			portalHeading: "Seiten im Wahlportal",
			homeLabel: "Startseite",
			electionsPageLabel: "Alle Wahlen und Lücken",
			placesPageLabel: "Orte und Wahlbezirke",
			turnoutPageLabel: "Wahlbeteiligung und Briefwahl",
			historyPageLabel: "Verlauf: {kind}",
			councilPageLabel: council.singular,
			datesPageLabel: "Kommende Wahltermine",
			icsLabel: "Wahltermine als Kalender (ICS)",
			directVotesPageLabel: "Abstimmungen (Bürger- und Volksentscheide)",
			dataPageLabel: "Daten und Quellen",
			methodPageLabel: "Methode",
			glossaryPageLabel: "Glossar",
			counterpartLlmsLabel: "Englische Übersicht (llms.txt)",
			apiHeading: "Eingefrorene Lese-Schnittstelle (API)",
			apiNote:
				"Jeder Pfad in /openapi.yaml liegt als statische JSON-Datei vor (Pfad + .json). Zum Lesen der jeweils aktuellen Veröffentlichung den festen Präfix `/daten/wahlen/aktuell/api` nutzen, zum dauerhaften Zitieren den datierten Präfix dieser Version.",
			apiPrefixLabel: "Datierter Präfix zum Zitieren (unveränderlich)",
			latestApiPrefixLabel: "Fester Präfix zum Lesen (neueste Version)",
			apiEntryLabel: "Einstieg",
			openApiLabel: "OpenAPI 3.1 (YAML)",
			workedHeading: "Beispielabruf",
			workedIntro: "1) Liste aller Wahlen abrufen, 2) gewünschte Wahl über ihr Kürzel (slug) laden:",
			filesHeading: "Offene Datensatz-Dateien",
			filesEmptyNote:
				"Diese Veröffentlichung enthält keine gesonderten CSV-/Parquet-Dateien im Archiv; nutze die eingefrorenen JSON-Antworten oder die CSV-Downloads auf den Einzelseiten. Release: {releaseUrl}",
			rulesHeading: "Wichtige Regeln für die Auswertung",
			rules: [
				"Jede Zahl trägt eine Zählgrundlage (basis): all (Urne und Brief), ballot_box (nur Urne, Briefwahl gesondert), postal (nur Brief), without_postal (ohne Briefwahl) oder unknown (Quelle macht keine Angabe).",
				`Niemals Urnenergebnisse eines Ortes mit dem Gesamtergebnis ${muni.defGen} inklusive Briefwahl vergleichen; Vergleiche folgen ausschließlich den Feldern comparison und against der API (bei abweichender Zählgrundlage kann against[] den amtlichen Anteil mit points: null und Begründung tragen, niemals einen Unterschied).`,
				"Leere Felder (null) bedeuten keine Angabe in der amtlichen Datei – niemals null Prozent oder null Stimmen.",
				"Alle Anteile und Prozentpunkt-Veränderungen werden einmalig aus exakten Ganzzahlen kaufmännisch auf eine Nachkommastelle gerundet; Anteile, die trotz Stimmen auf 0,0 % runden, erscheinen als „< 0,1 %“.",
				"Veränderungen sind Differenzen zweier amtlicher Ergebnisse (Gewinne und Verluste), niemals geschätzte Wählerwanderungen.",
			],
			citeHeading: "Zitierhinweis",
		},
	};
}

export type DataCopy = ReturnType<typeof buildDataDe>;
