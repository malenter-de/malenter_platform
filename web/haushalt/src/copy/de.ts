// German interface text of the budget portal. Defines the shape every other
// language catalogue must fill (en.ts): a missing key fails the type check.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

import type { DatasetFileName, GlossaryTermId } from "../i18n/routes.ts";
import type { Check, LensId, NodeKind, Role, Statement } from "../lib/api/index.ts";
import { explainDe, explainMethodDe, type FigureMode } from "./explain-de.ts";

export interface GlossaryEntry {
	id: GlossaryTermId;
	term: string;
	/** Official German term in brackets on non-German pages; null on German pages. */
	germanTerm: string | null;
	definition: string;
}

export const de = {
	portalName: "Offener Haushalt",
	ui: {
		skip: "Zum Inhalt springen",
		skipFooter: "Zur Übersicht aller Seiten am Seitenende springen",
		mainNav: "Hauptmenü",
		footerNav: "Fußzeile",
		languageNav: "Sprache",
		breadcrumb: "Pfad im Haushalt",
		planYears: "Haushaltsjahr",
		allYearsHeading: "Alle Jahre",
		yearDecadeHeading: "{decade}er",
		yearStatusActual: "tatsächlich",
		yearStatusPlanned: "geplant",
		yearFallbackLabel: "dort nur die übergeordnete Ebene",
		yearFallbackAria: "{year}, {fallback}",
		yearFallbackWithStatusAria: "{year} ({status}), {fallback}",
		basisSwitchLabel: "Datengrundlage",
		basisSwitchPrefix: "Zahlen:",
		viewActual: "Tatsächlich",
		viewPlanned: "Geplant",
		basisNotePlanOnly: "Geplant. Für {year} enthält diese Veröffentlichung noch kein Ergebnis.",
		basisNoteActualOnly: "Tatsächlich. Den Plan für {year} enthält diese Veröffentlichung nicht.",
		basisNoteUnitMissingInPlan:
			"Tatsächlich. Im Plan {year} steht diese Einheit unter einem anderen Schlüssel; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteUnitMissingInActual:
			"Geplant. Im Ergebnis {year} steht diese Einheit unter einem anderen Schlüssel; die tatsächlichen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInPlan:
			"Tatsächlich. Für diese Ebene enthält der Plan {year} keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInActual:
			"Geplant. Für diese Ebene enthält das Ergebnis {year} keine eigenen Zahlen; die tatsächlichen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteFallbackSuffix: ", {status}",
		breadcrumbTask: "Pfad nach Aufgabe",
		breadcrumbDepartment: "Pfad nach Amt",
		themeToggle: "Zwischen heller und dunkler Ansicht wechseln",
		themeToggleToDark: "Zur dunklen Ansicht wechseln",
		themeToggleToLight: "Zur hellen Ansicht wechseln",
		glossaryLink: "Im Glossar nachlesen",
		termsHeading: "Begriffe im Glossar",
		columnTermsHeading: "Was die Spalten bedeuten (Glossar)",
	},
	nav: {
		home: "Start",
		data: "Daten",
		method: "Methode",
	},
	format: {
		billion: "Mrd.",
		million: "Mio.",
		thousand: "Tsd.",
	},
	meta: {
		homeTitle: "{portalName} – {municipality}",
		yearHomeTitle: {
			actual: "Haushalt {year} (tatsächlich)",
			planned: "Haushalt {year} (geplant)",
		} satisfies Record<FigureMode, string>,
		pageTitle: "{title} – {portalName} {municipality}",
		homeDescription: {
			actual:
				"{portalName} {municipality}: tatsächliche Erträge, tatsächliche Aufwendungen ({totalExpenses}) und Aufgabenbereiche für {year}.",
			planned:
				"{portalName} {municipality}: geplante Erträge, geplante Aufwendungen ({totalExpenses}) und Aufgabenbereiche für {year}.",
		} satisfies Record<FigureMode, string>,
		lensDescription: {
			actual: "{nodeName} im Haushalt {year} von {municipality} ({lensName}): tatsächliche Aufwendungen {amount}.",
			planned: "{nodeName} im Haushalt {year} von {municipality} ({lensName}): geplante Aufwendungen {amount}.",
		} satisfies Record<FigureMode, string>,
		unitDescription:
			"{unitName} im Haushalt {year} von {municipality}: Teilpläne, Zahlen nach Spalten und Quelle im Originaldokument.",
		dataDescription: "Veröffentlichte Haushaltsdaten, Originaldokumente und API-Adressen für {municipality}.",
		methodDescription: "Wie die Haushaltszahlen von {municipality} gelesen, geprüft und eingeordnet werden.",
		glossaryDescription: "Begriffe aus dem Haushaltsplan in je einem Satz erklärt.",
	},
	footer: {
		independence: "Unabhängiges Projekt – dies ist keine offizielle Seite von {municipality}.",
		germanDataNote: null as string | null,
		meta: "Stand: {releaseDate} (Release {releaseLabel})",
		groups: {
			understand: "Haushalt verstehen",
			data: "Daten nutzen",
			project: "Projekt und Rechtliches",
		},
		links: {
			glossary: "Glossar: Begriffe in einem Satz",
			method: "Methode: wie die Zahlen gelesen und geprüft werden",
			data: "Daten und Downloads",
			documents: "Originaldokumente (Quellen)",
			licence: "Datenlizenz: {licence}",
			sourceCode: "Quellcode ({host})",
			project: "Malenter, das Projekt hinter dem Portal ({host})",
			imprint: "Impressum und Kontakt ({host})",
			privacy: "Datenschutz ({host})",
		},
	},
	roles: {
		actual: "Ist-Ergebnis (tatsächlich)",
		previous_plan: "Vorjahresansatz (geplant)",
		plan: "Ansatz (geplant)",
		planning: "Finanzplanung",
		commitment: "Verpflichtungsermächtigung",
	} satisfies Record<Role, string>,
	// Column heads of a table: the same words with soft hyphens, so a narrow
	// column breaks a long word at its joint and not where the room ends.
	rolesHead: {
		actual: "Ist-Ergebnis (tatsächlich)",
		previous_plan: "Vorjahres\u00ADansatz (geplant)",
		plan: "Ansatz (geplant)",
		planning: "Finanz\u00ADplanung",
		commitment: "Verpflichtungs\u00ADermächtigung",
	} satisfies Record<Role, string>,
	rolesShort: {
		actual: "Ist-Ergebnis",
		previous_plan: "Vorjahresansatz",
		plan: "Ansatz",
		planning: "Finanzplanung",
		commitment: "Verpflichtungserm.",
	} satisfies Record<Role, string>,
	columnRolePrefix: {
		actual: "Ist",
		previous_plan: "Plan",
		plan: "Plan",
		planning: "Planung",
		commitment: "VE",
	} satisfies Record<Role, string>,
	statements: {
		result: "Teilergebnisplan",
		financial: "Teilfinanzplan",
	} satisfies Record<Statement, string>,
	statementExplainers: {
		result: "Ergebnisplan: Was der laufende Betrieb in einem Jahr kostet und einbringt, einschließlich Abschreibungen.",
		financial:
			"Finanzplan: Welche Zahlungen in einem Jahr tatsächlich ein- und ausgehen, einschließlich Investitionen und Krediten.",
	} satisfies Record<Statement, string>,
	nodeKinds: {
		root: "Gesamthaushalt",
		area: "Produktbereich",
		group: "Produktgruppe",
		unit: "Einheit",
		unassigned: "Ohne Zuordnung",
	} satisfies Record<NodeKind, string>,
	lenses: {
		task: {
			name: "Nach Aufgabe",
			rootTrail: "Nach Aufgabe ({year})",
			switchLabel: "Nach Aufgabe",
			explainer:
				"Geordnet nach dem Produktrahmen des Landes (Produktbereich, Produktgruppe, Produkt) – vergleichbar über Jahre und Gemeinden.",
			rootHeading: {
				actual: "Welche Aufgaben kosteten {municipality} {year} wie viel?",
				planned: "Welche Aufgaben kosten {municipality} {year} wie viel?",
			} satisfies Record<FigureMode, string>,
		},
		department: {
			name: "Nach Amt",
			rootTrail: "Nach Amt ({year})",
			switchLabel: "Nach Amt",
			explainer: "Geordnet nach den eigenen Budgets und Zuständigkeiten, wie der Haushaltsplan sie abdruckt.",
			rootHeading: {
				actual: "Welche Bereiche verantworteten {year} wie viel Geld?",
				planned: "Welche Bereiche verantworten {year} wie viel Geld?",
			} satisfies Record<FigureMode, string>,
		},
	} satisfies Record<
		LensId,
		{
			name: string;
			rootTrail: string;
			switchLabel: string;
			explainer: string;
			rootHeading: Record<FigureMode, string>;
		}
	>,
	explorer: {
		switchLegend: "Darstellung wählen",
		ring: "Ring",
		years: "Veränderung",
		otherSegment: "Übrige",
		otherSegmentWithCount: "{label} ({count})",
		otherRingNote: "„{label}“ fasst die {count} kleinsten Einträge zusammen ({share}).",
		otherRowTag: "in der Grafik unter „Übrige“",
		ringRootLabel: {
			actual: "Tatsächliche Aufwendungen {year}",
			planned: "Geplante Aufwendungen {year}",
		} satisfies Record<FigureMode, string>,
		outerRingNote: ": {share} des gesamten Haushalts (äußerer Ring, hervorgehoben).",
		periodLegend: "Zeitraum wählen",
		periodFrom: "Von",
		periodTo: "Bis",
		changeCaption:
			"Veränderung der Aufwendungen von {from} bis {to}. Ein Balken nach rechts bedeutet mehr, nach links weniger. Die Linie dazwischen zeigt jedes Jahr des Zeitraums: gefüllte Punkte sind Ist-Ergebnisse, offene Punkte sind geplante Werte oder Finanzplanung.",
		changeHeadName: "Bereich",
		changeHeadCourse: "Verlauf",
		changeHeadDelta: "Veränderung",
		changeNone: "kein Wert für diesen Zeitraum",
		sparkRowAlt: "Verlauf: {points}.",
		sparkPoint: "{col} {amount}",
		sparkMissing: "{col} {notReported}",
		sumPrefix: "Zusammen:",
		sumDetail: "(genau {exactAmount}; die Zeilen ergeben zusammen diesen Betrag, Anteile sind gerundet).",
		sumDetailUndistributed:
			"(genau {rowsExact} in den aufgeführten Zeilen; die übergeordnete Ebene weist {nodeExact} aus, davon {diffExact} nicht auf Untereinheiten verteilt).",
		sumDetailMismatch:
			"(genau {rowsExact} in den aufgeführten Zeilen; die übergeordnete Ebene weist {nodeExact} aus, Differenz {diffExact}).",
		shareOfWholeSub: "{share} des gesamten Haushalts",
	},
	source: {
		heading: "Quelle",
		docNoticeLabel: "Quelle: {title}",
		pagesSingle: "Seite {page}",
		pagesRange: "Seiten {from}–{to}",
		pagesList: "Seiten {pages}",
		pagesTotal: "{pages} Seiten",
		sourceColumn: {
			actual: "Haushaltsplan {sourcePlanYear}, Spalte Ergebnis {year}",
			previous_plan: "Haushaltsplan {sourcePlanYear}, Spalte Vorjahresansatz {year}",
			plan: "Haushaltsplan {sourcePlanYear}, Spalte Ansatz {year}",
			planning: "Haushaltsplan {sourcePlanYear}, Spalte Finanzplanung {year}",
			commitment: "Haushaltsplan {sourcePlanYear}, Spalte Verpflichtungsermächtigung",
		} satisfies Record<Role, string>,
		noAuditedAccount: "kein geprüfter Jahresabschluss",
		actualCaveat:
			"Dies ist das Ist-Ergebnis, wie es ein späterer Haushaltsplan abdruckt – kein geprüfter Jahresabschluss.",
		tableActualColumnCaveat:
			"Die Ergebnis-Spalte der Tabelle stammt aus diesem Haushaltsplan – kein geprüfter Jahresabschluss.",
		linkLabel: "Originaldokument beim Herausgeber öffnen ({host})",
		leavingNotice: "Sie verlassen damit dieses Portal und öffnen die Datei direkt beim Herausgeber.",
		methodLinkLabel: "So werden diese Zahlen gelesen und geprüft",
		partialPlansNote:
			"Hinweis: Die gezeigten Gesamtsummen sind die Summe der freigegebenen Teilpläne, nicht der abgedruckte Gesamthaushalt.",
		apiLabel: "Antwort der Schnittstelle:",
	},
	home: {
		areasExplainer:
			"Produktbereiche und Produktgruppen ordnen die Aufgaben nach der Vorgabe des Landes. Wählen Sie einen Eintrag, um tiefer in den Haushalt zu gehen.",
		planComparisonLine: "Geplant waren {planned} im Haushaltsplan {plannedPlanYear} ({diff}).",
		planComparisonLink: "Zur geplanten Ansicht für {year} wechseln",
		onwardHeading: "Wie geht es weiter?",
		onwardTaskTitle: "Nach Aufgabe erkunden",
		onwardTaskDesc: "Vom Produktbereich über die Produktgruppe bis zur einzelnen Zeile im Teilplan.",
		onwardDeptTitle: "Nach Amt erkunden",
		onwardDeptDesc: "Die eigenen Budgets der Gemeinde, so wie der Haushaltsplan sie gliedert.",
		onwardDataTitle: "Daten und Downloads",
		onwardDataDesc: "Veröffentlichungsstand, Originaldokumente, Lizenz und alle API-Adressen.",
		onwardMethodTitle: "Methode und Prüfung",
		onwardMethodDesc: "Wie die Zahlen aus dem PDF gelesen, nachgerechnet und freigegeben werden.",
		onwardGlossaryTitle: "Glossar",
		onwardGlossaryDesc: "Alle Haushaltsbegriffe in je einem verständlichen Satz.",
		modes: {
			planned: {
				eyebrow: "Jahr {year} · Ergebnisplan · geplant",
				heading: "Wofür gibt {municipality} {year} Geld aus?",
				lead: "Im Haushaltsjahr {year} plant {municipality} laufende Ausgaben (geplante Aufwendungen) von {amount}.",
				heroTermId: "haushaltsplan" as GlossaryTermId,
				heroTermExplainer:
					"Haushaltsplan: Der Plan der Gemeinde für ein Jahr: was sie einnehmen und wofür sie Geld ausgeben will.",
				areasHeading: "Geplante Aufwendungen nach Aufgabenbereich ({year})",
				overviewHeading: "Reichen die geplanten Erträge für die geplanten Aufwendungen?",
				overviewExplainer:
					"Im Ergebnisplan stehen die geplanten Erträge (was der Gemeinde zusteht) den geplanten Aufwendungen (was der laufende Betrieb verbraucht) gegenüber.",
				incomeLabel: "Erträge {year}, geplant",
				expensesLabel: "Aufwendungen {year}, geplant",
				resultLabel: "Ergebnis {year}, geplant",
				resultSurplus: "geplanter Überschuss, Zinsen und interne Verrechnungen eingerechnet.",
				resultDeficit: "geplanter Fehlbetrag, Zinsen und interne Verrechnungen eingerechnet.",
				resultBalanced: "geplant ausgeglichen: Erträge und Aufwendungen sind gleich hoch.",
			},
			actual: {
				eyebrow: "Jahr {year} · Ergebnisplan · tatsächlich",
				heading: "Wofür hat {municipality} {year} Geld ausgegeben?",
				lead: "Im Haushaltsjahr {year} hatte {municipality} laufende Ausgaben (tatsächliche Aufwendungen) von {amount}.",
				heroTermId: "ist-ergebnis" as GlossaryTermId,
				heroTermExplainer: "Ist-Ergebnis: Der Betrag, der in einem abgeschlossenen Jahr tatsächlich angefallen ist.",
				areasHeading: "Tatsächliche Aufwendungen nach Aufgabenbereich ({year})",
				overviewHeading: "Reichten die tatsächlichen Erträge für die tatsächlichen Aufwendungen?",
				overviewExplainer:
					"Im Ergebnisplan stehen die tatsächlichen Erträge (was der Gemeinde zustand) den tatsächlichen Aufwendungen (was der laufende Betrieb verbrauchte) gegenüber.",
				incomeLabel: "Erträge {year}, tatsächlich",
				expensesLabel: "Aufwendungen {year}, tatsächlich",
				resultLabel: "Ergebnis {year}, tatsächlich",
				resultSurplus: "tatsächlicher Überschuss, Zinsen und interne Verrechnungen eingerechnet.",
				resultDeficit: "tatsächlicher Fehlbetrag, Zinsen und interne Verrechnungen eingerechnet.",
				resultBalanced: "tatsächlich ausgeglichen: Erträge und Aufwendungen waren gleich hoch.",
			},
		} satisfies Record<
			FigureMode,
			{
				eyebrow: string;
				heading: string;
				lead: string;
				heroTermId: GlossaryTermId;
				heroTermExplainer: string;
				areasHeading: string;
				overviewHeading: string;
				overviewExplainer: string;
				incomeLabel: string;
				expensesLabel: string;
				resultLabel: string;
				resultSurplus: string;
				resultDeficit: string;
				resultBalanced: string;
			}
		>,
	},
	lensView: {
		lensControlLabel: "Sicht wechseln",
		eyebrowWithCode: "{kind} {code}",
		eyebrowPlain: "{kind}",
		notReported: "nicht ausgewiesen",
		unitDetailLink: "Zum Teilplan dieser Einheit ({unitName})",
		modes: {
			planned: {
				nodeHeading: "Wohin fließt {year} das Geld für „{nodeName}“?",
				incomeLabel: "Erträge {year}, geplant",
				expensesLabel: "Aufwendungen {year}, geplant",
				resultLabel: "Ergebnis {year}, geplant",
				shareRootSentence:
					"Diese Ebene zeigt den gesamten freigegebenen Ergebnisplan {year} (100,0 % der geplanten Aufwendungen).",
				shareTopSentence: "{nodeName} macht {shareOfWhole} der geplanten Aufwendungen im Haushalt {year} aus.",
				shareNestedSentence:
					"{nodeName} macht {shareOfParent} der geplanten Aufwendungen von {parentName} und {shareOfWhole} des gesamten Haushalts {year} aus.",
				childrenHeading: "Aufschlüsselung dieser Ebene ({year}, geplant)",
			},
			actual: {
				nodeHeading: "Wohin floss {year} das Geld für „{nodeName}“?",
				incomeLabel: "Erträge {year}, tatsächlich",
				expensesLabel: "Aufwendungen {year}, tatsächlich",
				resultLabel: "Ergebnis {year}, tatsächlich",
				shareRootSentence:
					"Diese Ebene zeigt das gesamte freigegebene Ist-Ergebnis {year} (100,0 % der tatsächlichen Aufwendungen).",
				shareTopSentence: "{nodeName} machte {shareOfWhole} der tatsächlichen Aufwendungen im Haushalt {year} aus.",
				shareNestedSentence:
					"{nodeName} machte {shareOfParent} der tatsächlichen Aufwendungen von {parentName} und {shareOfWhole} des gesamten Haushalts {year} aus.",
				childrenHeading: "Aufschlüsselung dieser Ebene ({year}, tatsächlich)",
			},
		} satisfies Record<
			FigureMode,
			{
				nodeHeading: string;
				incomeLabel: string;
				expensesLabel: string;
				resultLabel: string;
				shareRootSentence: string;
				shareTopSentence: string;
				shareNestedSentence: string;
				childrenHeading: string;
			}
		>,
	},
	unitView: {
		eyebrowKey: "Schlüssel {key}",
		eyebrowCode: "Produktrahmen {code}",
		trailsHeading: "Einordnung im Haushalt",
		trailTaskPrefix: "Nach Aufgabe:",
		trailDepartmentPrefix: "Nach Amt:",
		noResultPlanNote: "Für diese Einheit liegt im freigegebenen Datensatz kein Teilergebnisplan vor.",
		chartSectionHeading: "Erträge und Aufwendungen im Zeitverlauf der Spalten",
		chartCaptionHeading: "Erträge und Aufwendungen nach Spalte",
		chartCaptionLegend:
			"Je Spalte stehen Erträge links und Aufwendungen rechts. Tatsächliche Ergebnisse sind voll gefüllt, geplante Ansätze umrandet oder schraffiert, Finanzplanungsjahre gestrichelt.",
		chartIncomeLegend: "Erträge",
		chartExpensesLegend: "Aufwendungen",
		chartActualLegend: "Ist-Ergebnis (volle Säule)",
		chartPlannedLegend: "Ansatz, geplant (umrandet/schraffiert)",
		chartPlanningLegend: "Finanzplanung (gestrichelt)",
		childrenHeading: "Untergeordnete Einheiten",
		childrenIntro: "Der Haushaltsplan weist unterhalb dieser Einheit die folgenden Teilpläne aus:",
		tablesHeading: "Tabellen aus dem Haushaltsplan",
		tableAmountsUnit: "Beträge in Euro",
		tableCaptionPart: "Teil {part}",
		tableCaptionDetailed: "Teil {part}, aufgeschlüsselt",
		tableRowHeader: "Zeile",
		tableItemHeader: "Konto/Position",
		tableGroupsHeader: "Kontengruppe",
		tableLabelHeader: "Bezeichnung",
		tablePageHeader: "Seite",
		tableTotalSrPrefix: "Summe",
		csvLabel: "Diese Tabelle als CSV herunterladen",
		csvMeta: "(UTF-8, ganze Euro, eine Zeile je Tabellenzeile)",
		checks: {
			exact: "Geprüft: Alle gedruckten Summen dieser Tabelle wurden nachgerechnet und stimmen exakt.",
			rounding:
				"Geprüft: Alle gedruckten Summen dieser Tabelle wurden nachgerechnet; geringfügige Abweichungen liegen im Rahmen der Rundung von Cent auf ganze Euro.",
		} satisfies Record<Check, string>,
		modes: {
			planned: {
				heading: "Wie viel plant {municipality} {year} für „{unitName}“?",
				incomeLabel: "Erträge {year}, geplant",
				expensesLabel: "Aufwendungen {year}, geplant",
				resultLabel: "Ergebnis {year}, geplant",
				shareNestedSentence:
					"{unitName} macht {shareOfParent} von {parentName} und {shareOfWhole} der geplanten Aufwendungen des gesamten Haushalts {year} aus.",
				shareTopSentence:
					"{unitName} macht {shareOfWhole} der geplanten Aufwendungen des gesamten Haushalts {year} aus.",
				chartAltSentence:
					"Säulendiagramm der Erträge und Aufwendungen von {unitName} über die Spalten {years}; für {year} sind {income} Erträge und {expenses} Aufwendungen geplant.",
			},
			actual: {
				heading: "Wie viel hat {municipality} {year} für „{unitName}“ ausgegeben?",
				incomeLabel: "Erträge {year}, tatsächlich",
				expensesLabel: "Aufwendungen {year}, tatsächlich",
				resultLabel: "Ergebnis {year}, tatsächlich",
				shareNestedSentence:
					"{unitName} machte {shareOfParent} von {parentName} und {shareOfWhole} der tatsächlichen Aufwendungen des gesamten Haushalts {year} aus.",
				shareTopSentence:
					"{unitName} machte {shareOfWhole} der tatsächlichen Aufwendungen des gesamten Haushalts {year} aus.",
				chartAltSentence:
					"Säulendiagramm der Erträge und Aufwendungen von {unitName} über die Spalten {years}; für {year} fielen {income} Erträge und {expenses} Aufwendungen an.",
			},
		} satisfies Record<
			FigureMode,
			{
				heading: string;
				incomeLabel: string;
				expensesLabel: string;
				resultLabel: string;
				shareNestedSentence: string;
				shareTopSentence: string;
				chartAltSentence: string;
			}
		>,
	},
	pages: {
		data: {
			heading: "Daten",
			lead: "Hier stehen der Veröffentlichungsstand, die eingelesenen Originaldokumente und alle Adressen der Lese-Schnittstelle (API).",
			releaseHeading: "Aktuelle Veröffentlichung",
			releaseLabel: "Release",
			releaseDate: "Veröffentlicht am",
			releaseLicence: "Datenlizenz",
			yearsHeading: "Haushaltsjahre im Überblick",
			yearsCaption:
				"Für jedes Haushaltsjahr nennt diese Tabelle den besten verfügbaren Wert und den Haushaltsplan, aus dem er gelesen wird.",
			yearsRegionLabel: "Tabelle der Haushaltsjahre",
			yearsColYear: "Haushaltsjahr",
			yearsColBest: "Bester Wert",
			yearsColPlan: "Gelesen aus",
			yearsSourcePlan: "Haushaltsplan {planYear}",
			yearsSourcePlanActual: "Haushaltsplan {planYear}, kein geprüfter Jahresabschluss",
			documentsHeading: "Eingelesene Originaldokumente",
			docPlanYear: "Haushaltsjahr",
			docPages: "Umfang",
			docFetched: "Abgerufen am",
			docTablesReleased: "Freigegebene Tabellen",
			docTablesHeldBack: "Zurückgehaltene Tabellen",
			docSha256: "SHA-256 der gelesenen Datei",
			downloadsHeading: "Datensatz-Dateien",
			downloadsIntro:
				"Die vollständigen Dateien dieser Veröffentlichung stehen zum Herunterladen bereit (Lizenz: {licence}); einzelne Tabellen lassen sich zusätzlich auf jeder Einheitsseite als CSV speichern.",
			datasetFiles: {
				"amounts.csv":
					"Alle freigegebenen Beträge als flache Tabelle mit einer Zeile je abgedrucktem Betrag in ganzen Euro (Lizenz: {licence}).",
				"units.csv":
					"Alle Einheiten dieser Veröffentlichung mit Schlüssel, Rahmen-Code, Bezeichnung und Zuordnung (Lizenz: {licence}).",
				"documents.csv":
					"Alle eingelesenen Originaldokumente mit offizieller Adresse, SHA-256-Prüfsumme, Umfang und Tabellenzahlen (Lizenz: {licence}).",
				"manifest.json":
					"Maschinenlesbare Beschreibung der Veröffentlichung mit Stand, Lizenz, Dateiliste und Prüfsummen (Lizenz: {licence}).",
				"LICENSE.txt":
					"Vollständiger Lizenztext ({licence}) für die Nutzung und Weitergabe der veröffentlichten Daten.",
			} satisfies Record<DatasetFileName, string>,
			apiHeading: "Adressen der Lese-Schnittstelle (eingefrorene Antworten)",
			apiIntro:
				"Jede eingefrorene Antwort der Schnittstelle ist ohne Abfrageparameter abrufbar und liefert unter diesem Pfad (als JSON-Datei mit angehängtem .json) dieselben Daten wie ein laufender Server:",
			apiEndpoints: [
				{
					path: "/v1/budget",
					description: "Listet alle Gemeinden dieser Veröffentlichung mit ihren freigegebenen Haushaltsjahren auf.",
				},
				{
					path: "/v1/budget/{ars}",
					description:
						"Liefert alle freigegebenen Haushaltspläne einer Gemeinde samt Dokumenten, Gesamtsummen und Zuordnung der Haushaltsjahre.",
				},
				{
					path: "/v1/budget/{ars}/documents",
					description:
						"Nennt alle eingelesenen Originaldokumente mit offizieller Adresse, Prüfsumme und Tabellenzahlen.",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}",
					description:
						"Enthält einen einzelnen Haushaltsplan mit seinen Spalten, Gesamtsummen und verfügbaren Sichten.",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
					description: "Liefert den vollständigen Baum eines Haushaltsplans unter einer Sicht (task oder department).",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}/units/{slug}",
					description:
						"Gibt eine einzelne Haushaltseinheit mit beiden Pfaden, Unter-Einheiten und allen Tabellenzeilen zurück.",
				},
			],
		},
		method: {
			heading: "Methode",
			lead: "Wie aus einem veröffentlichten Haushaltsplan-PDF geprüfte, nachvollziehbare Zahlen auf diesem Portal entstehen.",
			sections: [
				{
					heading: "Welchen Wert ein Jahr zeigt – Ist-Ergebnis vor Plan",
					body: "Das Jahr in der Kopfzeile ist das Haushaltsjahr, nicht das Jahr eines einzelnen Dokuments. Jede Seite zeigt für ein Jahr den besten verfügbaren Wert: das tatsächliche Ist-Ergebnis, sobald ein späterer Haushaltsplan es abdruckt, sonst den beschlossenen Ansatz. Bürgerinnen und Bürger fragen zuerst, was tatsächlich ausgegeben wurde; was ursprünglich geplant war, bleibt bei Jahren mit Ist-Ergebnis auf der Seite unter der Überschrift erreichbar. Ein Ist-Ergebnis stammt dabei aus der Ergebnisspalte eines späteren Haushaltsplans und folgt dessen Gliederung; es ist kein geprüfter Jahresabschluss. Jahre der reinen Finanzplanung sind kein beschlossener Haushalt und erhalten keine eigene Seite. Die Startseite zeigt stets das neueste Jahr mit beschlossenem Plan oder Ist-Ergebnis.",
				},
				{
					heading: "Automatisch aus dem offiziellen PDF gelesen",
					body: "Ein Programm liest die Tabellenzeilen und Beträge direkt aus dem offiziellen PDF des Haushaltsplans. Jede Zeile behält dabei ihre Seitenzahl aus dem Dokument, damit Leserinnen und Leser jeden Wert im Original überprüfen können.",
				},
				{
					heading: "Jede Summe wird nachgerechnet",
					body: "Für jede einzelne Tabelle wird jede abgedruckte Summe rechnerisch überprüft. Eine Tabelle wird nur dann veröffentlicht, wenn alle Summen exakt aufgehen oder sich Abweichungen vollständig durch die Rundung von Cent auf ganze Euro erklären lassen. Tabellen, deren Summen nicht bestätigt werden können, werden zurückgehalten.",
				},
				{
					heading: "Summe der Teilpläne statt gedrucktem Gesamthaushalt",
					body: "Die auf diesem Portal angezeigten Gesamtsummen für den ganzen Haushalt sind die Summe der freigegebenen Teilpläne, nicht der separat abgedruckte Gesamtergebnisplan. In der Spalte des Planjahres ergeben die Einheiten zusammen genau diese Summe; in den Spalten früherer Jahre kann eine obere Ebene abweichen, weil die Gemeinde Einheiten zwischen Bereichen verschoben hat.",
				},
				{
					heading: "Namen und Bezeichnungen wie abgedruckt",
					body: "Namen von Gemeinden, Produkten, Budgets, Kontengruppen und Tabellenzeilen werden genau so angezeigt, wie sie im Originaldokument stehen. Das Portal ändert keine Beträge und erfindet keine eigenen Kategorien.",
				},
				explainMethodDe,
				{
					heading: "Was noch nicht enthalten ist",
					body: "Dieses Portal zeigt noch keine Zeitreihen über mehrere frühere Haushaltspläne hinweg, keine Beträge je Einwohnerin und Einwohner, keinen abgedruckten Gesamthaushalt und noch keine geprüften Jahresabschlüsse. Nachtragshaushalte sind noch nicht eingelesen: Ändert die Gemeinde einen Plan im laufenden Jahr, zeigt das Portal weiter den ursprünglichen Plan. Die Aufwendungen einer Aufgabe enthalten nicht, was andere Bereiche der Verwaltung ihr intern in Rechnung stellen (interne Leistungsbeziehungen). Diese Beträge stehen in den Tabellen der einzelnen Einheit; eine Übersicht im Haushaltsplan, die sie mitzählt, nennt deshalb höhere Aufwendungen.",
				},
				{
					heading: "Kein Organ der Gemeinde",
					body: "Dieses Portal ist ein unabhängiges zivilgesellschaftliches Projekt und keine Einrichtung oder offizielle Seite der Gemeinde. Verbindlich ist stets das Originaldokument beim Herausgeber.",
				},
			],
		},
		glossary: {
			heading: "Glossar",
			lead: "Die wichtigsten Begriffe aus dem kommunalen Haushaltsplan, jeweils in einem kurzen Abschnitt erklärt.",
			terms: [
				{
					id: "haushaltsplan",
					term: "Haushaltsplan",
					germanTerm: null,
					definition:
						"Der Plan der Gemeinde für ein Jahr: was sie einnehmen und wofür sie Geld ausgeben will. Die Gemeindevertretung beschließt ihn.",
				},
				{
					id: "ergebnisplan",
					term: "Ergebnisplan",
					germanTerm: null,
					definition:
						"Was der laufende Betrieb in einem Jahr kostet und einbringt, einschließlich Abschreibungen. Er zeigt, ob die Gemeinde von ihrer Substanz lebt.",
				},
				{
					id: "finanzplan",
					term: "Finanzplan",
					germanTerm: null,
					definition:
						"Welche Zahlungen in einem Jahr tatsächlich ein- und ausgehen, einschließlich Investitionen und Krediten.",
				},
				{
					id: "ertraege",
					term: "Erträge",
					germanTerm: null,
					definition: "Was der Gemeinde in einem Jahr zusteht, zum Beispiel Steuern, Zuweisungen und Gebühren.",
				},
				{
					id: "aufwendungen",
					term: "Aufwendungen",
					germanTerm: null,
					definition:
						"Was die Gemeinde in einem Jahr verbraucht, zum Beispiel für Personal, Sachleistungen und Abschreibungen.",
				},
				{
					id: "ergebnis",
					term: "Ergebnis",
					germanTerm: null,
					definition:
						"Was am Ende des Jahres bleibt: Erträge minus Aufwendungen, dazu Zinsen und Verrechnungen innerhalb der Verwaltung. Deshalb ist es nicht einfach die Differenz der beiden Zahlen darüber. Positiv ist ein Überschuss, negativ ein Fehlbetrag.",
				},
				{
					id: "ansatz",
					term: "Ansatz",
					germanTerm: null,
					definition: "Der für ein Jahr geplante Betrag.",
				},
				{
					id: "ist-ergebnis",
					term: "Ist-Ergebnis",
					germanTerm: null,
					definition: "Der Betrag, der in einem abgeschlossenen Jahr tatsächlich angefallen ist.",
				},
				{
					id: "finanzplanung",
					term: "Finanzplanung",
					germanTerm: null,
					definition:
						"Die Vorschau auf die drei Jahre nach dem Haushaltsjahr. Sie ist eine Planung, kein Beschluss über Ausgaben.",
				},
				{
					id: "teilplan",
					term: "Teilplan",
					germanTerm: null,
					definition: "Der Plan für einen Teil des Haushalts, zum Beispiel ein Produkt oder einen Sachbereich.",
				},
				{
					id: "produkt",
					term: "Produkt",
					germanTerm: null,
					definition:
						"Eine Leistung der Gemeinde, für die der Haushalt Erträge und Aufwendungen ausweist, zum Beispiel eine Schule oder die Feuerwehr.",
				},
				{
					id: "produktbereich-produktgruppe",
					term: "Produktbereich und Produktgruppe",
					germanTerm: null,
					definition:
						"Die Ordnung der Produkte, die das Land für alle Gemeinden vorgibt. Damit lassen sich Aufgaben über Jahre und zwischen Gemeinden vergleichen.",
				},
				{
					id: "verpflichtungsermaechtigung",
					term: "Verpflichtungsermächtigung",
					germanTerm: null,
					definition: "Die Erlaubnis, schon jetzt Verträge zu schließen, die erst in späteren Jahren Geld kosten.",
				},
			] as GlossaryEntry[],
		},
	},
	explain: explainDe,
};

export type Copy = typeof de;
