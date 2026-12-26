// German copy for the "Was steckt dahinter?" explanation block and its method paragraph.
// Defines the ExplainCopy shape that explain-en.ts must fill completely.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

import type { BridgeRowKind } from "../lib/explain.ts";

export type FigureMode = "actual" | "planned";
export type ExplainFigureMode = "actual" | "provisional" | "planned";

export const explainMethodDe = {
	id: "explain" as const,
	heading: "Was steckt dahinter? – automatisch berechnet",
	body: "Die Abschnitte „Was steckt dahinter?“ schreibt niemand von Hand. Ein Programm erzeugt sie aus den Zahlen des Plans, für den ganzen Haushalt eines abgeschlossenen Jahres aus dem Jahresabschluss: Es zählt jede Ausgabenart auf, die nicht bei 0 € liegt, zeigt, wie viel davon eigene Einnahmen decken, und nennt, was sich gegenüber dem Vorjahr geändert hat. Es nutzt keine künstliche Intelligenz und bewertet nichts.",
};

export const explainDe = {
	/** Short explanations beside the plain names the API delivers, by the kind's English address part. */
	kindHints: {
		transfers: "Geld von Land, Bund und Kreis",
		"rents-and-sales": "auch Eintritte",
		pensions: "Pensionen",
		depreciation: "Wertverlust von Gebäuden und Anlagen",
		"grants-and-levies": "auch Sozialleistungen",
	} as Record<string, string>,
	heading: "Was steckt dahinter?",
	footnoteText:
		"Diese Aussagen werden aus den Zeilen des Plans für den laufenden Betrieb (Ergebnisplan) berechnet. Sie beschreiben die Zahlen, ohne sie zu bewerten.",
	accountsFootnoteText:
		"Diese Aussagen werden aus den Zeilen der Ergebnisrechnung des Jahresabschlusses berechnet. Sie beschreiben die Zahlen, ohne sie zu bewerten.",
	footnoteLink: "Zur Methode",
	percentBelowMin: "unter 0,1 %",
	composition: {
		zeroOmittedSummaryOne: "1 Art mit 0 €",
		zeroOmittedSummaryMany: "{count} Arten mit 0 €",
		zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOnlyOne: "1 Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
		zeroOnlyMany: "{count} Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
		roundingDiffSummary: "Rundungsdifferenz",
		roundingDiffNote:
			"Rundungsdifferenz: Die gerundeten Ausgabenarten ergeben zusammen {kindsTotal}; die ausgewiesene Gesamtsumme oben beträgt {nodeTotal} (Rundungsdifferenz: {diff}).",
		modes: {
			planned: {
				heading: "Woraus bestehen die geplanten Ausgaben {year}?",
				intro: "Die geplanten Ausgaben von {total} verteilen sich auf diese Arten:",
				empty: "Für {year} sind hier keine laufenden Ausgaben eingeplant.",
				zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyOne: "1 Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyMany: "{count} Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
			},
			actual: {
				heading: "Woraus bestanden die tatsächlichen Ausgaben {year}?",
				intro: "Die tatsächlichen Ausgaben von {total} verteilten sich auf diese Arten:",
				empty: "Für {year} fielen hier keine laufenden Ausgaben an.",
				zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyOne: "1 Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyMany: "{count} Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
			},
			provisional: {
				heading: "Woraus bestanden die vorläufigen Ausgaben {year}?",
				intro: "Die vorläufigen Ausgaben von {total} verteilten sich auf diese Arten:",
				empty: "Für {year} fielen hier laut vorläufigem Ergebnis keine laufenden Ausgaben an.",
				zeroOmittedOne: "1 weitere Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOmittedMany: "{count} weitere Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyOne: "1 Art ist mit 0 € ausgewiesen und hier nicht aufgeführt.",
				zeroOnlyMany: "{count} Arten sind mit 0 € ausgewiesen und hier nicht aufgeführt.",
			},
		} satisfies Record<
			ExplainFigureMode,
			{
				heading: string;
				intro: string;
				empty: string;
				zeroOmittedOne: string;
				zeroOmittedMany: string;
				zeroOnlyOne: string;
				zeroOnlyMany: string;
			}
		>,
	},
	coverage: {
		financialLabel: "Zinsen",
		internalLabel: "Interne Verrechnungen (Differenz)",
		generalFundsLabel: "Allgemeine Mittel der Gemeinde (Steuern und allgemeine Zuweisungen)",
		nonOrdinaryPlus: "plus {amount}",
		nonOrdinaryMinus: "minus {amount}",
		modes: {
			planned: {
				heading: "Wovon wird das bezahlt? (geplant)",
				rootOrdinarySurplus:
					"Im Haushalt {year} übersteigen die geplanten Einnahmen ({income}) die Ausgaben ({expenses}).",
				rootOrdinaryDeficit:
					"Im Haushalt {year} bleiben die geplanten Einnahmen ({income}) unter den Ausgaben ({expenses}).",
				rootOrdinaryBalanced:
					"Im Haushalt {year} sind geplante Einnahmen ({income}) und Ausgaben ({expenses}) gleich hoch.",
				rootResultSurplus: "Es bleibt ein geplanter Überschuss von {surplus}.",
				rootResultDeficit: "Es entsteht ein geplanter Fehlbetrag von {deficit}.",
				rootResultBalanced: "Der Gesamthaushalt ist damit ausgeglichen.",
				rootResultSurplusAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) bleibt ein Überschuss von {surplus}.",
				rootResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) entsteht ein Fehlbetrag von {deficit}.",
				rootResultBalancedAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) ist der Haushalt ausgeglichen.",
				unitEmpty: "Für {year} sind hier weder eigene Einnahmen noch Ausgaben eingeplant.",
				unitOrdinarySurplus: "Die eigenen Einnahmen ({income}) sind höher als die laufenden Ausgaben ({expenses}).",
				unitOrdinaryBalanced:
					"Die eigenen Einnahmen ({income}) decken die laufenden Ausgaben ({expenses}) vollständig.",
				unitOrdinaryDeficit: "Eigene Einnahmen ({income}) decken {share} der laufenden Ausgaben ({expenses}).",
				unitOrdinaryNoIncome: "Dieser Bereich hat keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNoIncomeUnit: "Diese Einheit hat keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNegativeIncome: "Die eigenen Einnahmen ({income}) sind negativ bei Ausgaben von {expenses}.",
				unitResultSurplus: "Dieser Bereich bringt mehr ein, als er kostet, und steuert {surplus} zum Haushalt bei.",
				unitResultSurplusUnit: "Diese Einheit bringt mehr ein, als sie kostet, und steuert {surplus} zum Haushalt bei.",
				unitResultDeficit: "Aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen) kommen {generalFunds}.",
				unitResultBalanced: "Allgemeine Mittel der Gemeinde werden nicht benötigt.",
				unitResultSurplusAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) bringt der Bereich mehr ein, als er kostet, und steuert {surplus} bei.",
				unitResultSurplusAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) bringt diese Einheit mehr ein, als sie kostet, und steuert {surplus} bei.",
				unitResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) kommen {generalFunds} aus allgemeinen Mitteln.",
				unitResultBalancedAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) ist der Bereich ausgeglichen.",
				unitResultBalancedAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) ist diese Einheit ausgeglichen.",
			},
			actual: {
				heading: "Wovon wurde das bezahlt? (tatsächlich)",
				rootOrdinarySurplus:
					"Im Haushalt {year} überstiegen die tatsächlichen Einnahmen ({income}) die Ausgaben ({expenses}).",
				rootOrdinaryDeficit:
					"Im Haushalt {year} blieben die tatsächlichen Einnahmen ({income}) unter den Ausgaben ({expenses}).",
				rootOrdinaryBalanced:
					"Im Haushalt {year} waren tatsächliche Einnahmen ({income}) und Ausgaben ({expenses}) gleich hoch.",
				rootResultSurplus: "Es blieb ein tatsächlicher Überschuss von {surplus}.",
				rootResultDeficit: "Es entstand ein tatsächlicher Fehlbetrag von {deficit}.",
				rootResultBalanced: "Der Gesamthaushalt war damit ausgeglichen.",
				rootResultSurplusAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) blieb ein Überschuss von {surplus}.",
				rootResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) entstand ein Fehlbetrag von {deficit}.",
				rootResultBalancedAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) war der Haushalt ausgeglichen.",
				unitEmpty: "Für {year} fielen hier weder eigene Einnahmen noch Ausgaben an.",
				unitOrdinarySurplus: "Die eigenen Einnahmen ({income}) waren höher als die laufenden Ausgaben ({expenses}).",
				unitOrdinaryBalanced:
					"Die eigenen Einnahmen ({income}) deckten die laufenden Ausgaben ({expenses}) vollständig.",
				unitOrdinaryDeficit: "Eigene Einnahmen ({income}) deckten {share} der laufenden Ausgaben ({expenses}).",
				unitOrdinaryNoIncome: "Dieser Bereich hatte keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNoIncomeUnit: "Diese Einheit hatte keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNegativeIncome: "Die eigenen Einnahmen ({income}) waren negativ bei Ausgaben von {expenses}.",
				unitResultSurplus: "Dieser Bereich brachte mehr ein, als er kostete, und steuerte {surplus} zum Haushalt bei.",
				unitResultSurplusUnit:
					"Diese Einheit brachte mehr ein, als sie kostete, und steuerte {surplus} zum Haushalt bei.",
				unitResultDeficit: "Aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen) kamen {generalFunds}.",
				unitResultBalanced: "Allgemeine Mittel der Gemeinde wurden nicht benötigt.",
				unitResultSurplusAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) brachte der Bereich mehr ein, als er kostete, und steuerte {surplus} bei.",
				unitResultSurplusAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) brachte diese Einheit mehr ein, als sie kostete, und steuerte {surplus} bei.",
				unitResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) kamen {generalFunds} aus allgemeinen Mitteln.",
				unitResultBalancedAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) war der Bereich ausgeglichen.",
				unitResultBalancedAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) war diese Einheit ausgeglichen.",
			},
			provisional: {
				heading: "Wovon wurde das bezahlt? (vorläufiges Ergebnis)",
				rootOrdinarySurplus:
					"Im Haushalt {year} überstiegen die vorläufigen Einnahmen ({income}) die Ausgaben ({expenses}).",
				rootOrdinaryDeficit:
					"Im Haushalt {year} blieben die vorläufigen Einnahmen ({income}) unter den Ausgaben ({expenses}).",
				rootOrdinaryBalanced:
					"Im Haushalt {year} waren vorläufige Einnahmen ({income}) und Ausgaben ({expenses}) gleich hoch.",
				rootResultSurplus: "Es blieb ein vorläufiger Überschuss von {surplus}.",
				rootResultDeficit: "Es entstand ein vorläufiger Fehlbetrag von {deficit}.",
				rootResultBalanced: "Der Gesamthaushalt war damit ausgeglichen.",
				rootResultSurplusAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) blieb ein Überschuss von {surplus}.",
				rootResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) entstand ein Fehlbetrag von {deficit}.",
				rootResultBalancedAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) war der Haushalt ausgeglichen.",
				unitEmpty: "Für {year} fielen hier weder eigene Einnahmen noch Ausgaben an.",
				unitOrdinarySurplus: "Die eigenen Einnahmen ({income}) waren höher als die laufenden Ausgaben ({expenses}).",
				unitOrdinaryBalanced:
					"Die eigenen Einnahmen ({income}) deckten die laufenden Ausgaben ({expenses}) vollständig.",
				unitOrdinaryDeficit: "Eigene Einnahmen ({income}) deckten {share} der laufenden Ausgaben ({expenses}).",
				unitOrdinaryNoIncome: "Dieser Bereich hatte keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNoIncomeUnit: "Diese Einheit hatte keine eigenen Einnahmen für die Ausgaben ({expenses}).",
				unitOrdinaryNegativeIncome: "Die eigenen Einnahmen ({income}) waren negativ bei Ausgaben von {expenses}.",
				unitResultSurplus: "Dieser Bereich brachte mehr ein, als er kostete, und steuerte {surplus} zum Haushalt bei.",
				unitResultSurplusUnit:
					"Diese Einheit brachte mehr ein, als sie kostete, und steuerte {surplus} zum Haushalt bei.",
				unitResultDeficit: "Aus allgemeinen Mitteln (Steuern und allgemeine Zuweisungen) kamen {generalFunds}.",
				unitResultBalanced: "Allgemeine Mittel der Gemeinde wurden nicht benötigt.",
				unitResultSurplusAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) brachte der Bereich mehr ein, als er kostete, und steuerte {surplus} bei.",
				unitResultSurplusAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) brachte diese Einheit mehr ein, als sie kostete, und steuerte {surplus} bei.",
				unitResultDeficitAdjusted:
					"Nach Zinsen und internen Verrechnungen ({nonOrdinary}) kamen {generalFunds} aus allgemeinen Mitteln.",
				unitResultBalancedAdjusted:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) war der Bereich ausgeglichen.",
				unitResultBalancedAdjustedUnit:
					"Mit Zinsen und internen Verrechnungen ({nonOrdinary}) war diese Einheit ausgeglichen.",
			},
		} satisfies Record<
			ExplainFigureMode,
			{
				heading: string;
				rootOrdinarySurplus: string;
				rootOrdinaryDeficit: string;
				rootOrdinaryBalanced: string;
				rootResultSurplus: string;
				rootResultDeficit: string;
				rootResultBalanced: string;
				rootResultSurplusAdjusted: string;
				rootResultDeficitAdjusted: string;
				rootResultBalancedAdjusted: string;
				unitEmpty: string;
				unitOrdinarySurplus: string;
				unitOrdinaryBalanced: string;
				unitOrdinaryDeficit: string;
				unitOrdinaryNoIncome: string;
				unitOrdinaryNoIncomeUnit: string;
				unitOrdinaryNegativeIncome: string;
				unitResultSurplus: string;
				unitResultSurplusUnit: string;
				unitResultDeficit: string;
				unitResultBalanced: string;
				unitResultSurplusAdjusted: string;
				unitResultSurplusAdjustedUnit: string;
				unitResultDeficitAdjusted: string;
				unitResultBalancedAdjusted: string;
				unitResultBalancedAdjustedUnit: string;
			}
		>,
	},
	change: {
		heading: "Was hat sich gegenüber dem Vorjahr geändert?",
		unavailable:
			"Der Haushaltsplan nennt hier keinen Wert für das Vorjahr ({prevYear}). Eine Veränderung lässt sich deshalb nicht berechnen.",
		unavailableTarget:
			"Für {year} weist der Haushaltsplan hier keine Ausgaben aus. Eine Veränderung lässt sich deshalb nicht berechnen.",
		kindsLead: "Welche Arten bewegen die Veränderung?",
		otherKindsLabel: "übrige Arten zusammen",
		childrenLead: "Bereiche mit der größten Veränderung:",
		childrenLeadUnit: "Untereinheiten mit der größten Veränderung:",
		modes: {
			planned: {
				heading: "Was hat sich gegenüber dem Vorjahresplan geändert? (geplant)",
				upWithPercent:
					"Gegenüber dem Plan {prevYear} steigen die geplanten Ausgaben {year} um {absAmount} ({signedPercent}).",
				upWithoutPercent: "Gegenüber dem Plan {prevYear} steigen die geplanten Ausgaben {year} um {absAmount}.",
				downWithPercent:
					"Gegenüber dem Plan {prevYear} sinken die geplanten Ausgaben {year} um {absAmount} ({signedPercent}).",
				downWithoutPercent: "Gegenüber dem Plan {prevYear} sinken die geplanten Ausgaben {year} um {absAmount}.",
				flatWithPercent:
					"Gegenüber dem Plan {prevYear} bleiben die geplanten Ausgaben {year} nahezu gleich ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Gegenüber dem Plan {prevYear} bleiben die geplanten Ausgaben {year} nahezu gleich ({signedAmount}).",
				unchanged: "Gegenüber dem Plan {prevYear} bleiben die geplanten Ausgaben {year} unverändert.",
				shiftsLead:
					"Neu eingeplant oder nicht mehr eingeplant (Verschiebungen zwischen Bereichen sind kein echter Anstieg):",
				childNewDetail: "neu eingeplant: {planAmount} (im Vorjahr nichts eingeplant)",
				childEndedDetail: "nicht mehr eingeplant (im Vorjahr {prevAmount}, jetzt {planAmount})",
			},
			actual: {
				heading: "Was hat sich gegenüber dem Vorjahr geändert? (tatsächlich)",
				upWithPercent:
					"Gegenüber {prevYear} stiegen die tatsächlichen Ausgaben {year} um {absAmount} ({signedPercent}).",
				upWithoutPercent: "Gegenüber {prevYear} stiegen die tatsächlichen Ausgaben {year} um {absAmount}.",
				downWithPercent:
					"Gegenüber {prevYear} sanken die tatsächlichen Ausgaben {year} um {absAmount} ({signedPercent}).",
				downWithoutPercent: "Gegenüber {prevYear} sanken die tatsächlichen Ausgaben {year} um {absAmount}.",
				flatWithPercent:
					"Gegenüber {prevYear} blieben die tatsächlichen Ausgaben {year} nahezu gleich ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Gegenüber {prevYear} blieben die tatsächlichen Ausgaben {year} nahezu gleich ({signedAmount}).",
				unchanged: "Gegenüber {prevYear} blieben die tatsächlichen Ausgaben {year} unverändert.",
				shiftsLead:
					"Neu hinzugekommen oder nicht mehr angefallen (Verschiebungen zwischen Bereichen sind kein echter Anstieg):",
				childNewDetail: "neu angefallen: {planAmount} (im Vorjahr nichts angefallen)",
				childEndedDetail: "nicht mehr angefallen (im Vorjahr {prevAmount}, dann {planAmount})",
			},
			provisional: {
				heading: "Was hat sich gegenüber dem Vorjahr geändert? (vorläufiges Ergebnis)",
				upWithPercent: "Gegenüber {prevYear} stiegen die vorläufigen Ausgaben {year} um {absAmount} ({signedPercent}).",
				upWithoutPercent: "Gegenüber {prevYear} stiegen die vorläufigen Ausgaben {year} um {absAmount}.",
				downWithPercent:
					"Gegenüber {prevYear} sanken die vorläufigen Ausgaben {year} um {absAmount} ({signedPercent}).",
				downWithoutPercent: "Gegenüber {prevYear} sanken die vorläufigen Ausgaben {year} um {absAmount}.",
				flatWithPercent:
					"Gegenüber {prevYear} blieben die vorläufigen Ausgaben {year} nahezu gleich ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Gegenüber {prevYear} blieben die vorläufigen Ausgaben {year} nahezu gleich ({signedAmount}).",
				unchanged: "Gegenüber {prevYear} blieben die vorläufigen Ausgaben {year} unverändert.",
				shiftsLead:
					"Neu hinzugekommen oder nicht mehr angefallen (Verschiebungen zwischen Bereichen sind kein echter Anstieg):",
				childNewDetail: "neu angefallen: {planAmount} (im Vorjahr nichts angefallen)",
				childEndedDetail: "nicht mehr angefallen (im Vorjahr {prevAmount}, dann {planAmount})",
			},
		} satisfies Record<
			ExplainFigureMode,
			{
				heading: string;
				upWithPercent: string;
				upWithoutPercent: string;
				downWithPercent: string;
				downWithoutPercent: string;
				flatWithPercent: string;
				flatWithoutPercent: string;
				unchanged: string;
				shiftsLead: string;
				childNewDetail: string;
				childEndedDetail: string;
			}
		>,
	},
	bridge: {
		sectionId: "ueberleitung",
		heading: "Von den Einnahmen zum Ergebnis ({year})",
		regionLabel: "Überleitung von den Einnahmen zum Ergebnis {year}",
		tableSummary: "Als Tabelle anzeigen: genaue Überleitung",
		chartCaption: "Schritte von den Einnahmen zum Ergebnis ({year})",
		chartLegendPositive: "Einnahmen / Plus",
		chartLegendNegative: "Ausgaben / Minus",
		chartAltPrefix: "Treppenbild von den Einnahmen zum Ergebnis {year}:",
		chartStepLabels: {
			ordinary_income: "Einnahmen",
			ordinary_expenses: "Ausgaben",
			financial_result: "Zinsen (netto)",
			internal_charges: "Verrechnungen",
			result: "Ergebnis",
		},
		interestReceivedRowLabel: "davon Zinserträge",
		interestPaidRowLabel: "davon gezahlte Zinsen",
		roundingDiffNote:
			"Rundungsdifferenz: Durch das Runden von Cent-Beträgen auf ganze Euro weicht die Summe der Zeilen um {diff} vom ausgewiesenen Ergebnis ab.",
		colStep: "Block im Plan",
		accountsColStep: "Block im Jahresabschluss",
		accountsCaption: "So entstand das Jahresergebnis {year} aus den Blöcken der Ergebnisrechnung.",
		totalSrPrefix: "Ergebnis",
		internalNote: "Interne Verrechnungen sind Teil des Ergebnisses und nicht der laufenden Ausgaben.",
		internalGlossaryLink: "Interne Leistungsbeziehungen im Glossar",
		modes: {
			planned: {
				heading: "Von den Einnahmen zum Ergebnis ({year}, geplant)",
				caption: "So entsteht das geplante Ergebnis {year} aus den Blöcken des laufenden Betriebs.",
				colAmount: "Betrag {year} (geplant)",
				rows: {
					ordinary_income: {
						label: "Laufende Einnahmen",
						note: "Was der laufende Betrieb im Planjahr voraussichtlich einbringt.",
					},
					ordinary_expenses: {
						label: "Laufende Ausgaben",
						note: "Was der laufende Betrieb kostet. Dieser Betrag wird abgezogen.",
					},
					ordinary_balance: {
						label: "Zwischensumme laufender Betrieb (ordentliches Ergebnis)",
						note: "Laufende Einnahmen minus laufende Ausgaben, noch ohne Zinsen und interne Verrechnungen.",
					},
					financial_result: {
						label: "Zinsen (netto)",
						noteZero: "Zinserträge minus gezahlte Zinsen. Hier sind keine Zinsen eingeplant.",
						noteDetail: "Zinserträge samt Gewinnanteilen ({received}) minus gezahlte Zinsen ({paid}).",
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
			actual: {
				heading: "Von den Einnahmen zum Ergebnis ({year}, tatsächlich)",
				caption: "So entstand das tatsächliche Ergebnis {year} aus den Blöcken des laufenden Betriebs.",
				colAmount: "Betrag {year} (tatsächlich)",
				rows: {
					ordinary_income: {
						label: "Laufende Einnahmen",
						note: "Was der laufende Betrieb im Jahr {year} eingebracht hat.",
					},
					ordinary_expenses: {
						label: "Laufende Ausgaben",
						note: "Was der laufende Betrieb gekostet hat. Dieser Betrag wird abgezogen.",
					},
					ordinary_balance: {
						label: "Zwischensumme laufender Betrieb (ordentliches Ergebnis)",
						note: "Laufende Einnahmen minus laufende Ausgaben, noch ohne Zinsen und interne Verrechnungen.",
					},
					financial_result: {
						label: "Zinsen (netto)",
						noteZero: "Zinserträge minus gezahlte Zinsen. Hier fielen keine Zinsen an.",
						noteDetail: "Zinserträge samt Gewinnanteilen ({received}) minus gezahlte Zinsen ({paid}).",
					},
					internal_charges: {
						label: "Interne Verrechnungen (interne Leistungsbeziehungen)",
						noteZero: "Leistungen zwischen Bereichen der Verwaltung (erhalten minus gezahlt). Hier waren es 0 €.",
						noteDetail: "Verrechnungen zwischen Bereichen der Verwaltung: {received} erhalten minus {charged} gezahlt.",
					},
					result: {
						label: "Tatsächliches Ergebnis",
						note: "Zwischensumme laufender Betrieb plus Zinsen und interne Verrechnungen.",
					},
				} satisfies Record<BridgeRowKind, { label: string; note?: string; noteZero?: string; noteDetail?: string }>,
			},
			provisional: {
				heading: "Von den Einnahmen zum Ergebnis ({year}, vorläufiges Ergebnis)",
				caption: "So entstand das vorläufige Ergebnis {year} aus den Blöcken des laufenden Betriebs.",
				colAmount: "Betrag {year} (vorläufig)",
				rows: {
					ordinary_income: {
						label: "Laufende Einnahmen",
						note: "Was der laufende Betrieb im Jahr {year} eingebracht hat.",
					},
					ordinary_expenses: {
						label: "Laufende Ausgaben",
						note: "Was der laufende Betrieb gekostet hat. Dieser Betrag wird abgezogen.",
					},
					ordinary_balance: {
						label: "Zwischensumme laufender Betrieb (ordentliches Ergebnis)",
						note: "Laufende Einnahmen minus laufende Ausgaben, noch ohne Zinsen und interne Verrechnungen.",
					},
					financial_result: {
						label: "Zinsen (netto)",
						noteZero: "Zinserträge minus gezahlte Zinsen. Hier fielen keine Zinsen an.",
						noteDetail: "Zinserträge samt Gewinnanteilen ({received}) minus gezahlte Zinsen ({paid}).",
					},
					internal_charges: {
						label: "Interne Verrechnungen (interne Leistungsbeziehungen)",
						noteZero: "Leistungen zwischen Bereichen der Verwaltung (erhalten minus gezahlt). Hier waren es 0 €.",
						noteDetail: "Verrechnungen zwischen Bereichen der Verwaltung: {received} erhalten minus {charged} gezahlt.",
					},
					result: {
						label: "Vorläufiges Ergebnis",
						note: "Zwischensumme laufender Betrieb plus Zinsen und interne Verrechnungen.",
					},
				} satisfies Record<BridgeRowKind, { label: string; note?: string; noteZero?: string; noteDetail?: string }>,
			},
		},
	},
};

export type ExplainCopy = typeof explainDe;
