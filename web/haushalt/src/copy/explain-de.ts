// German copy for the "Was steckt dahinter?" explanation block and its method paragraph.
// Defines the ExplainCopy shape that explain-en.ts must fill completely.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

import type { BridgeRowKind } from "../lib/explain.ts";

export const explainMethodDe = {
	heading: "Was steckt dahinter? – automatisch berechnet",
	body: "Die Erklärungen auf der Startseite sowie unter jedem Bereich und jeder Einheit werden rein rechnerisch erzeugt. Grundlage sind die Zeilen des Plans für den laufenden Betrieb (Ergebnisplan). Sie listen alle Aufwendungen mit Betrag auf und zeigen die Deckung durch eigene Erträge. Außerdem nennen sie die Veränderung zum Vorjahr. Eine kleine Tabelle führt danach von den Erträgen bis zum Überschuss oder Fehlbetrag. Es kommt kein Sprachmodell zum Einsatz, und die Aussagen bewerten nichts.",
};

export const explainDe = {
	heading: "Was steckt dahinter?",
	footnoteText:
		"Diese Aussagen werden aus den Zeilen des Plans für den laufenden Betrieb (Ergebnisplan) berechnet. Sie beschreiben die Zahlen, ohne sie zu bewerten.",
	footnoteLink: "Zur Methode",
	percentBelowMin: "unter 0,1 %",
	kinds: {
		"1": "Steuern",
		"2": "Zuweisungen und Umlagen (Geld von Land, Bund und Kreis)",
		"3": "sonstige Übertragungen",
		"4": "Gebühren und Beiträge",
		"5": "Entgelte (zum Beispiel Mieten und Eintritte)",
		"6": "Kostenerstattungen",
		"7": "sonstige Erträge",
		"8": "selbst erstellte Anlagen",
		"9": "Bestandsveränderungen",
		"11": "Personal",
		"12": "Versorgung (Pensionen)",
		"13": "Sach- und Dienstleistungen",
		"14": "Abschreibungen (Wertverlust von Gebäuden und Anlagen)",
		"15": "Zahlungen an andere (Zuschüsse, Umlagen, Sozialleistungen)",
		"16": "Sonstiges",
		"20": "Zinserträge",
		"21": "Zinsen",
		"24": "Verrechnungen innerhalb der Verwaltung (erhalten)",
		"25": "Verrechnungen innerhalb der Verwaltung (gezahlt)",
	} as Record<string, string>,
	composition: {
		heading: "Woraus bestehen die geplanten Ausgaben {planYear}?",
		intro: "Die geplanten Ausgaben (ordentliche Aufwendungen) von {total} verteilen sich auf diese Arten:",
		empty: "Für {planYear} sind hier keine laufenden Ausgaben (ordentliche Aufwendungen) eingeplant.",
		zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOnlyOne: "1 Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOnlyMany: "{count} Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
	},
	coverage: {
		heading: "Wovon wird das bezahlt?",
		rootOrdinarySurplus:
			"Im Haushalt {planYear} übersteigen die geplanten Einnahmen (Erträge: {income}) die Ausgaben (Aufwendungen: {expenses}).",
		rootOrdinaryDeficit:
			"Im Haushalt {planYear} bleiben die geplanten Einnahmen (Erträge: {income}) unter den Ausgaben (Aufwendungen: {expenses}).",
		rootOrdinaryBalanced:
			"Im Haushalt {planYear} sind geplante Einnahmen (Erträge: {income}) und Ausgaben (Aufwendungen: {expenses}) gleich hoch.",
		rootResultSurplus: "Es bleibt ein geplanter Überschuss von {surplus}.",
		rootResultDeficit: "Es entsteht ein geplanter Fehlbetrag von {deficit}.",
		rootResultBalanced: "Der Gesamthaushalt ist damit ausgeglichen.",
		rootResultSurplusAdjusted:
			"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) bleibt ein Überschuss von {surplus}.",
		rootResultDeficitAdjusted:
			"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) entsteht ein Fehlbetrag von {deficit}.",
		rootResultBalancedAdjusted: "Nach Zinsen und internen Verrechnungen ({nonOrdinary}) ist der Haushalt ausgeglichen.",
		unitEmpty: "Für {planYear} sind hier weder eigene Einnahmen (Erträge) noch Ausgaben (Aufwendungen) eingeplant.",
		unitOrdinarySurplus:
			"Die eigenen Einnahmen (Erträge: {income}) sind höher als die laufenden Ausgaben ({expenses}).",
		unitOrdinaryBalanced:
			"Die eigenen Einnahmen (Erträge: {income}) decken die laufenden Ausgaben ({expenses}) vollständig.",
		unitOrdinaryDeficit: "Eigene Einnahmen (Erträge: {income}) decken {share} der laufenden Ausgaben ({expenses}).",
		unitOrdinaryNoIncome: "Dieser Bereich hat keine eigenen Einnahmen (Erträge) für die Ausgaben ({expenses}).",
		unitOrdinaryNegativeIncome: "Die eigenen Einnahmen (Erträge: {income}) sind negativ bei Ausgaben von {expenses}.",
		unitResultSurplus: "Dieser Bereich bringt mehr ein, als er kostet, und steuert {surplus} zum Haushalt bei.",
		unitResultDeficit: "Aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen) kommen {generalFunds}.",
		unitResultBalanced: "Allgemeine Mittel der Gemeinde werden nicht benötigt.",
		unitResultSurplusAdjusted:
			"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) bringt der Bereich mehr ein, als er kostet, und steuert {surplus} bei.",
		unitResultDeficitAdjusted:
			"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) kommen {generalFunds} aus allgemeinen Mitteln.",
		unitResultBalancedAdjusted: "Mit Zinsen und internen Verrechnungen ({nonOrdinary}) ist der Bereich ausgeglichen.",
		financialLabel: "Zinsen (Finanzergebnis)",
		internalLabel: "Interne Verrechnungen (Saldo)",
		generalFundsLabel: "Allgemeine Mittel der Gemeinde (Steuern und allgemeine Zuweisungen)",
	},
	change: {
		heading: "Was hat sich gegenüber dem Vorjahr geändert?",
		unavailable:
			"Der Haushaltsplan nennt hier keinen Wert für das Vorjahr. Eine Veränderung lässt sich deshalb nicht berechnen.",
		upWithPercent: "Gegenüber {prevYear} steigen die geplanten Ausgaben {planYear} um {absAmount} ({signedPercent}).",
		upWithoutPercent: "Gegenüber {prevYear} steigen die geplanten Ausgaben {planYear} um {absAmount}.",
		downWithPercent: "Gegenüber {prevYear} sinken die geplanten Ausgaben {planYear} um {absAmount} ({signedPercent}).",
		downWithoutPercent: "Gegenüber {prevYear} sinken die geplanten Ausgaben {planYear} um {absAmount}.",
		flatWithPercent:
			"Gegenüber {prevYear} bleiben die geplanten Ausgaben {planYear} nahezu gleich ({signedAmount}, {signedPercent}).",
		flatWithoutPercent:
			"Gegenüber {prevYear} bleiben die geplanten Ausgaben {planYear} nahezu gleich ({signedAmount}).",
		kindsLead: "Welche Arten bewegen die Veränderung?",
		otherKindsLabel: "übrige Arten zusammen",
		childrenLead: "Bereiche mit der größten Veränderung:",
		shiftsLead:
			"Neu eingeplant oder nicht mehr eingeplant (Verschiebungen zwischen Bereichen sind kein echter Anstieg):",
		childNewDetail: "neu eingeplant: {planAmount} (im Vorjahr nichts eingeplant)",
		childEndedDetail: "nicht mehr eingeplant (im Vorjahr {prevAmount}, jetzt {planAmount})",
	},
	bridge: {
		heading: "Von den Einnahmen zum Ergebnis ({planYear})",
		regionLabel: "Überleitung von den Einnahmen zum Ergebnis {planYear}",
		caption: "So entsteht das geplante Ergebnis {planYear} aus den Blöcken des laufenden Betriebs (Ergebnisplan).",
		colStep: "Block im Plan (Ergebnisplan)",
		colAmount: "Betrag {planYear} (geplant)",
		totalSrPrefix: "Ergebnis",
		rows: {
			ordinary_income: {
				label: "Laufende Einnahmen (ordentliche Erträge)",
				note: "Was der laufende Betrieb im Planjahr voraussichtlich einbringt.",
			},
			ordinary_expenses: {
				label: "Laufende Ausgaben (ordentliche Aufwendungen)",
				note: "Was der laufende Betrieb kostet. Dieser Betrag wird abgezogen.",
			},
			ordinary_balance: {
				label: "Zwischensumme laufender Betrieb (ordentliches Ergebnis)",
				note: "Laufende Einnahmen minus laufende Ausgaben, noch ohne Zinsen und interne Verrechnungen.",
			},
			financial_result: {
				label: "Zinsen (Finanzergebnis)",
				noteZero: "Zinserträge minus gezahlte Zinsen. Hier sind keine Zinsen eingeplant.",
				noteDetail: "Zinserträge ({received}) minus gezahlte Zinsen ({paid}).",
			},
			internal_charges: {
				label: "Interne Verrechnungen (interne Leistungsbeziehungen)",
				noteZero: "Leistungen zwischen Bereichen der Verwaltung (erhalten minus gezahlt). Hier sind es 0 €.",
				noteDetail: "Verrechnungen zwischen Bereichen der Verwaltung: {received} erhalten minus {charged} gezahlt.",
			},
			result: {
				label: "Geplantes Ergebnis",
				note: "Zwischensumme laufender Betrieb plus Zinsen und interne Verrechnungen.",
			},
		} satisfies Record<BridgeRowKind, { label: string; note?: string; noteZero?: string; noteDetail?: string }>,
	},
};

export type ExplainCopy = typeof explainDe;
