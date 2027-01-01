// German copy for /methode/ in the elections portal.
// Plain words for residents ("du"), short sentences, no jargon unexplained,
// no party judged. Every section links to a live portal page where the rule shows.

import { deMethodPartPhrases, germanForms, type InstanceWords } from "../lib/words.ts";

export function buildMethodDe(words: InstanceWords["de"]) {
	const muni = germanForms(words.municipality);
	const part = deMethodPartPhrases(words.part);
	return {
		heading: "Methode",
		lead: "Von der amtlichen Datei bis zur Zahl auf der Seite: welche Quellen wir nutzen, wie wir prüfen und was wir bewusst nicht vergleichen.",
		jumpNavLabel: "Abschnitte auf dieser Seite",
		exampleLinkPrefix: "Auf der Seite sehen:",
		sources: {
			id: "quellen",
			heading: "Von der amtlichen Datei zur Zahl",
			paragraphs: [
				"Dieses Portal zeigt ausschließlich amtliche Wahlergebnisse – keine Hochrechnungen, keine Umfragen und keinen politischen Kommentar. Zahlen erscheinen hier erst mit dem endgültigen Ergebnis, vorläufige frühestens am Tag nach der Wahl und deutlich gekennzeichnet.",
				"Jede eingelesene Datei wird unverändert mit ihrer SHA-256-Prüfsumme archiviert, aber nicht von uns weiterverbreitet. Unter jedem Ergebnis führt dich ein direkter Link zur Quelle – zur Originaladresse beim Herausgeber oder, wo keine aktuelle amtliche Datei online liegt, zur archivierten Kopie oder Übertragung des gedruckten Berichts.",
			],
			publishersLead: "Herausgeber in dieser Veröffentlichung:",
			linkDataLabel: "Alle Dateien und Quellen auf „Daten und Quellen“",
			linkElectionLabel: "Beispiel für Quellenangaben bei {title}",
		},
		checks: {
			id: "pruefungen",
			heading: "Wie wir Zahlen prüfen – und was diese Veröffentlichung geprüft hat",
			introParagraph: `Bevor eine Wahl veröffentlicht wird, prüft das Programm die rechnerischen Summen überall dort, wo die amtliche Datei die Vergleichszahl nennt. Fehlt in einer Datei etwa eine eigene Summenzeile ${muni.defGen} oder eine Angabe zu gültigen Stimmen, läuft diese Prüfung für die Wahl nicht und wird auch nicht als bestanden gewertet.`,
			coverageLead: "In dieser Veröffentlichung liefen diese Prüfungen:",
			checkLabels: {
				votes_equal_valid: "Stimmen aller Wahlvorschläge ergeben die gültigen Stimmen",
				ballots_equal_voters: "Gültige und ungültige Stimmen ergeben die Wählenden",
				voters_within_entitled: "Wählende liegen nicht über den Wahlberechtigten",
				units_equal_total: `Alle Wahlbezirke ergeben das gedruckte Gesamtergebnis ${muni.defGen}`,
				places_complete: `Alle Orte ${muni.defGen} sind vollständig abgedeckt`,
				options_mapped: "Alle Wahlvorschläge sind eindeutig zugeordnet",
				second_source: "Abgleich gegen eine zweite amtliche Quelle",
			} as Record<string, string>,
			checkCoverageLine: "{label}: bei {count} von {total} Wahlen",
			checkCoverageSingleTotal: "{label}: bei {count} von 1 Wahl",
			scopeMany: "bei {count} von {total} Wahlen",
			scopeSingleTotal: "bei {count} von 1 Wahl",
			secondSourceParagraph: `Wo eine zweite amtliche Stelle dieselbe Wahl veröffentlicht – in dieser Veröffentlichung {scope} –, gleichen wir beide Dateien über alle gemeinsam vorliegenden Zahlen und Ebenen ab. Deckt die Zweitquelle nur das Gesamtergebnis ${muni.defGen} oder nur einen Teil der Kennzahlen ab, steht dieser engere Umfang direkt an der Prüfung auf der Wahlseite; jede ungeklärte Abweichung stoppt die Veröffentlichung.`,
			summedValidParagraph:
				"Fehlt in einer amtlichen Datei eine eigene Spalte für gültige Stimmen – in dieser Veröffentlichung {scope} –, werden die gültigen Stimmen aus den einzelnen Wahlvorschlägen aufsummiert und direkt an der Zahl auf der Wahlseite wie in der Beteiligungstabelle als aufsummiert markiert.",
			linkUnitsTotalLabel: "Wahlbezirkssumme und Prüfungen bei {title}",
			linkSumCheckLabel: "Rechnerische Prüfungen bei {title}",
			linkSecondSourceLabel: "Zweitquellen-Abgleich und Prüfungen bei {title}",
			linkSummedValidLabel: "Beispiel für aufsummierte gültige Stimmen bei {title}",
		},
		places: {
			id: "orte",
			heading: "Wie aus Wahlbezirken ein Ort wird",
			paragraphs: [
				`Amtliche Dateien zählen nach Wahlbezirken, deren Nummern und Wahllokale sich über die Jahre ändern können. Einwohnerinnen und Einwohner denken aber ${part.inParts}.`,
				"Deshalb ordnen wir jeden Wahlbezirk seinem Ort zu und nennen in der Beleg-Tabelle am Ort die jeweiligen amtlichen Unterlagen; wo für ältere Wahlen keine urkundliche Zuordnung vorliegt, kennzeichnet die Tabelle sie offen als plausibel. Besteht ein größerer Ort aus mehreren Wahlbezirken, zeigen wir ihn zunächst als Ganzes und lassen die einzelnen Bezirke darunter aufklappen.",
				"Ändern sich Zuschnitt, Nummerierung oder Zählgrundlage, wird die Linie nicht geglättet, sondern als Bruch in der Zeitreihe mit Begründung markiert. Eine Karte der Wahlbezirke bietet das Portal bislang noch nicht; stattdessen zeigt jeder Ort seine zugeordneten Bezirke und Belege als Tabelle.",
			],
			linkPlacesLabel: "Alle Orte und ihre Wahlbezirke",
			linkPlaceMembershipLabel: "Bezirk-Zuordnung und Belege am Beispiel {place}",
		},
		postal: {
			id: "briefwahl",
			heading: "Was Briefwahl mit Orts-Zahlen macht – und warum die Beteiligung manchmal fehlt",
			pooledMixedIntro: `Bei manchen Wahlen zählen die Wahlbezirke Briefwahlstimmen direkt mit; bei anderen werden alle Briefwahlstimmen in eigenen Briefwahlbezirken ${muni.defGen} gesammelt ausgezählt.`,
			pooledOnlyIntro: `In dieser Veröffentlichung werden Briefwahlstimmen in eigenen Briefwahlbezirken ${muni.defGen} gesammelt ausgezählt.`,
			pooledTurnout: `Wer per Brief wählt, steht im Wählerverzeichnis ${part.itsPartGen} (Wahlberechtigte), wird aber im Briefwahlbezirk als wählend gezählt. ${part.forPartAcc} lässt sich deshalb keine echte Gesamt-Wahlbeteiligung berechnen – sie wäre künstlich zu niedrig. Stattdessen nennen wir den Urnenanteil und den Anteil der Wahlberechtigten mit Wahlschein.`,
			pooledYardstick: `Da Briefwählerinnen und Briefwähler oft anders abstimmen als Menschen im Wahllokal, steht das Urnenergebnis eines Ortes immer neben dem Urnenergebnis ${muni.wholeGen} als Vergleichswert – niemals neben dem Gesamtergebnis mit Briefwahl. Zählt eine Seite alle Stimmen (Wahllokal und Briefwahl zusammen), nennt sie das nicht jedes Mal extra; ein Hinweis erscheint nur bei Abweichungen. Jede Vergleichslinie auf dem Portal vergleicht Gebiete auf derselben Zählgrundlage.`,
			noPooledParagraph:
				"In dieser Veröffentlichung werden Briefwahlstimmen in den Wahlbezirken mitgezählt oder zusammen mit dem Gesamtergebnis ausgewiesen. Zählt eine Seite alle Stimmen, nennt sie das nicht jedes Mal extra; ein Hinweis erscheint nur bei Abweichungen.",
			withheldParagraph:
				"Fehlt die Briefwahl in einer Quelle oder sagt die Quelle nicht, ob Briefwahl enthalten ist, bleibt die Gesamtbeteiligung offen.",
			postalSharesHeading: `Anteil der Briefwahl ${muni.inDat} im Zeitverlauf`,
			postalSharesLead:
				"Anteil der Wahlberechtigten mit Wahlschein in ganz {municipality} – je höher dieser Anteil, desto stärker verschieben sich reine Urnenwerte gegenüber dem Gesamtergebnis:",
			linkTurnoutLabel: "Wahlbeteiligung und Wahlschein-Anteil über alle Jahre",
			linkBallotBoxLabel: "Urnenergebnis, Vergleichswert und Briefwahl bei {title}",
			linkWithheldLabel: "Wahl mit offener Gesamtbeteiligung: {title}",
		},
		comparisons: {
			id: "vergleiche",
			heading: "Was wir vergleichen – und was niemals",
			paragraphs: [
				`Veränderungen in Prozentpunkten und Stimmen zeigen wir nur zwischen zwei Wahlen derselben Wahlart, auf derselben Zählgrundlage und ohne Bruch im Gebietszuschnitt. Eine Bundestagswahl wird nie per Linie mit einer Gemeindewahl verbunden, und ein Ergebnis mit unklarer Zählgrundlage wird niemals verglichen – nicht einmal mit einem anderen unklaren. Zählt eine Wahl ${muni.inDat} ohne Briefwahl und im größeren Vergleichsgebiet mit Briefwahl, stehen die amtlichen Anteile des Vergleichsgebiets mit Hinweis daneben, aber ohne Prozentpunkt-Unterschied.`,
				"Veränderungen sind immer die exakte Differenz zweier amtlicher Ergebnisse (Gewinne und Verluste). Geschätzte Wählerwanderungen zwischen einzelnen Parteien zeigen wir nicht: Die Wahl ist geheim, und wenige Wahlbezirke tragen keine verlässliche Schätzung.",
				"Alle Wahlvorschläge stehen streng nach Stimmenzahl geordnet; Vorschläge unter 5,0 % sowie bereits in der amtlichen Datei als Sammelgruppe ausgewiesene Zeilen fassen wir nach einer einheitlichen Regel unter „Übrige“ zusammen, und du kannst sie mit einem Klick aufklappen. Der Name auf dem Stimmzettel bleibt erhalten; Linien über die Jahre folgen einer dokumentierten Parteizuordnung.",
			],
			linkHistoryLabel: "Zeitreihe und Brüche im Verlauf ({kind})",
			linkElectionComparisonLabel: "Veränderungen und Gründe am Beispiel {title}",
			linkPlaceCompareLabel: "Ortsvergleich auf gleicher Grundlage am Beispiel {place}",
		},
		rounding: {
			id: "rundung",
			heading: "Rundung, Null und fehlende Angaben",
			paragraphs: [
				"Alle Anteile und Prozentpunkt-Veränderungen werden einmalig aus exakten Ganzzahlen in der Lese-Schnittstelle berechnet und kaufmännisch auf eine Nachkommastelle gerundet – niemals im Browser. Durch Rundung kann die Summe aller Anteile leicht von 100 % abweichen.",
				"Null bedeutet null, und ein Strich (–) bedeutet: Die amtliche Datei nennt diese Zahl nicht. Erhält ein Wahlvorschlag mindestens eine Stimme, rundet sein Anteil aber auf 0,0 %, zeigt die Seite „< 0,1 %“; die CSV-Datei behält den genauen Wert aus der Antwort.",
				`Nennt die amtliche Datei Stimmenzahlen, stehen sie in Balken und Tabellen neben dem Anteil – ${part.inSmallPartDat} machen schon wenige Stimmen einen ganzen Prozentpunkt aus. Verlaufslinien zeigen nur Anteile; die Stimmenzahlen dazu findest du in der Tabelle unter dem Diagramm.`,
			],
			linkElectionLabel: "Anteile, Stimmen und Übrige am Beispiel {title}",
			linkDataLabel: "Exakte Ganzzahlen in den offenen Dateien auf „Daten und Quellen“",
		},
		missing: {
			id: "luecken",
			heading: "Was noch fehlt",
			paragraphs: [
				"Bekannte Lücken benennen wir offen statt sie still wegzulassen. Fehlende Wahlen, fehlende Stimmenzahlen (wo nur Sitze vorliegen) oder ungeklärte Wahlbezirks-Zuordnungen stehen mit Zeitraum und Stand direkt in den Übersichten.",
			],
			gapsCountLine: "Diese Veröffentlichung dokumentiert {count} bekannte Datenlücken.",
			gapsCountOne: "Diese Veröffentlichung dokumentiert 1 bekannte Datenlücke.",
			gapsCountNone: "Für den veröffentlichten Zeitraum sind derzeit keine offenen Lücken verzeichnet.",
			unresolvedLine: "Bei {count} Wahlen liegen Bezirksdaten vor, lassen sich aber keinem Ort eindeutig zuordnen.",
			unresolvedOne: "Bei 1 Wahl liegen Bezirksdaten vor, lassen sich aber keinem Ort eindeutig zuordnen.",
			linkGapsLabel: "Alle benannten Lücken unter „Wahlen“",
			linkDirectVotesLabel: "Direkte Abstimmungen und offene Ergebnisse unter „Abstimmungen“",
		},
		independent: {
			id: "unabhaengig",
			heading: `Unabhängig von ${muni.defDat}`,
			body: `Dieses Portal ist ein unabhängiges Projekt von Bürgerinnen und Bürgern und keine offizielle Seite ${muni.defGen}. Verbindlich ist immer das amtliche Ergebnis der jeweiligen Wahlleitung.`,
			linkGlossaryLabel: "Alle Begriffe im Glossar",
			linkDataLabel: "Alle offenen Dateien und Schnittstellen",
		},
	};
}

export type MethodCopy = ReturnType<typeof buildMethodDe>;
