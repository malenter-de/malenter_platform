// German copy for the "Was steckt dahinter?" explanation block and its method paragraph.
// Defines the ExplainCopy shape that explain-en.ts must fill completely.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

import type { BridgeRowKind } from "../lib/explain.ts";

export const explainMethodDe = {
	heading: "Was steckt dahinter? – automatisch berechnet",
	body: "Die Erklärungen unter jedem Bereich und jeder Einheit entstehen rein rechnerisch aus den Zeilen des Ergebnisplans. Sie zeigen die größten Kostenarten, die Deckung durch eigene Erträge und die Veränderung zum Vorjahr. Eine kleine Tabelle führt danach von den Erträgen bis zum Überschuss oder Fehlbetrag. Es kommt kein Sprachmodell zum Einsatz, und die Aussagen bewerten nichts.",
};

export const explainDe = {
	heading: "Was steckt dahinter?",
	footnoteText:
		"Diese Aussagen werden aus den Zeilen des Ergebnisplans berechnet; sie beschreiben die Zahlen, ohne sie zu bewerten.",
	footnoteLink: "Zur Methode",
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
		empty: "Für {planYear} sind hier keine ordentlichen Aufwendungen eingeplant.",
		zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
	},
	coverage: {
		heading: "Wovon wird das bezahlt?",
		rootSurplus:
			"Im gesamten Haushalt {planYear} decken die geplanten Erträge ({income}) die Aufwendungen ({expenses}) vollständig; es bleibt ein Überschuss von {surplus}.",
		rootDeficit:
			"Im gesamten Haushalt {planYear} reichen die geplanten Erträge ({income}) für die Aufwendungen ({expenses}) nicht aus; der Fehlbetrag liegt bei {deficit}.",
		rootBalanced:
			"Im gesamten Haushalt {planYear} sind geplante Erträge ({income}) und geplante Aufwendungen ({expenses}) genau ausgeglichen.",
		deficit:
			"Eigene Erträge von {income} decken {share} der Aufwendungen; {generalFunds} kommen aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen).",
		deficitNoIncome:
			"Dieser Bereich hat keine eigenen Erträge; {generalFunds} kommen vollständig aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen).",
		surplus:
			"Dieser Bereich bringt mit {income} Erträgen mehr ein, als er kostet ({expenses}); es bleiben {surplus} für den übrigen Haushalt.",
		balanced:
			"Eigene Erträge von {income} decken die geplanten Aufwendungen ({expenses}) vollständig; es werden keine allgemeinen Mittel benötigt.",
		empty: "Für {planYear} sind hier weder eigene Erträge noch Aufwendungen eingeplant.",
		generalFundsLabel: "Allgemeine Mittel der Gemeinde (Steuern und allgemeine Zuweisungen)",
	},
	change: {
		heading: "Was hat sich gegenüber dem Vorjahr geändert?",
		unavailable:
			"Der Haushaltsplan nennt hier keinen Wert für das Vorjahr; eine Veränderung lässt sich deshalb nicht berechnen.",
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
		heading: "Von den Erträgen zum Ergebnis ({planYear})",
		regionLabel: "Überleitung von den Erträgen zum Ergebnis {planYear}",
		caption: "So entsteht das geplante Ergebnis {planYear} aus den einzelnen Blöcken des Ergebnisplans.",
		colStep: "Block im Ergebnisplan",
		colAmount: "Betrag {planYear} (geplant)",
		totalSrPrefix: "Ergebnis",
		rows: {
			ordinary_income: {
				label: "Laufende Einnahmen (ordentliche Erträge)",
				note: "Was der laufende Betrieb im Planjahr voraussichtlich einbringt.",
			},
			ordinary_expenses: {
				label: "Laufende Ausgaben (ordentliche Aufwendungen)",
				note: "Was der laufende Betrieb kostet; dieser Betrag wird abgezogen.",
			},
			ordinary_balance: {
				label: "Zwischensumme laufender Betrieb (ordentliches Ergebnis)",
				note: "Laufende Einnahmen minus laufende Ausgaben, noch ohne Zinsen und interne Verrechnungen.",
			},
			financial_result: {
				label: "Zinsen (Finanzergebnis)",
				noteZero: "Zinserträge minus gezahlte Zinsen; hier sind keine Zinsen eingeplant.",
				noteDetail: "Zinserträge ({received}) minus gezahlte Zinsen ({paid}).",
			},
			internal_charges: {
				label: "Interne Verrechnungen (interne Leistungsbeziehungen)",
				noteZero: "Leistungen zwischen Bereichen der Verwaltung (erhalten minus gezahlt); hier 0 €.",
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
