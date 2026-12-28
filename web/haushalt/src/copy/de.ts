// German interface text of the budget portal. Defines the shape every other
// language catalogue must fill (en.ts): a missing key fails the type check.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

import type { GlossaryTermId } from "../i18n/routes.ts";
import type { Check, LensId, NodeKind, Role, Statement } from "../lib/api/index.ts";
import { explainDe, explainMethodDe, type FigureMode } from "./explain-de.ts";

export type MethodSectionId =
	| "actual-before-plan"
	| "original-documents"
	| "recomputed-totals"
	| "corrections"
	| "overall-totals"
	| "rounding"
	| "original-names"
	| "truncated-labels"
	| "explain"
	| "internal-charges"
	| "income-accounts"
	| "investments-loans"
	| "units-across-years"
	| "per-capita"
	| "finance-stats"
	| "missing"
	| "independent";

export interface MethodSection {
	id: MethodSectionId;
	heading: string;
	body: string;
}

export interface GlossaryEntry {
	id: GlossaryTermId;
	term: string;
	/** Official German term in brackets on non-German pages; null on German pages. */
	germanTerm: string | null;
	/** Strictly one-sentence plain-language explanation for inline Term popovers. */
	short: string;
	definition: string;
}

import type { BriefTopicId } from "../i18n/routes.ts";

export interface AskAiQuestionGroup {
	id: string;
	heading: string;
	questions: readonly {
		text: string;
		files: readonly BriefTopicId[];
		/** Standard municipal product-area codes used to pick the matching chunk if a topic list splits. */
		areaCodes?: readonly string[];
		/** Semantic chunk tags (e.g. rates, levies, years, debt) used to pick matching chunks if a brief splits. */
		contentTags?: readonly string[];
	}[];
}

export const de = {
	portalName: "Offener Haushalt",
	ui: {
		listConjunction: " und ",
		skip: "Zum Inhalt springen",
		skipFooter: "Zur Übersicht aller Seiten am Seitenende springen",
		mainNav: "Hauptmenü",
		phoneMenu: "Menü",
		phoneMenuNav: "Seitenmenü",
		morePages: "Weitere Seiten",
		morePagesAria: "Weitere Seiten in der Fußzeile",
		footerNav: "Fußzeile",
		languageNav: "Sprache",
		breadcrumb: "Pfad im Haushalt",
		planYears: "Haushaltsjahr",
		chooseYear: "Jahr wählen",
		allYearsHeading: "Alle Jahre",
		yearDecadeHeading: "{decade}er",
		yearStatusActual: "Ergebnis",
		yearStatusActualProvisional: "Ergebnis (vorläufig)",
		yearStatusActualPlanSplit: "Ergebnis; Aufteilung laut Plan",
		yearStatusPlanned: "Plan",
		yearStatusPlanning: "Finanzplanung",
		planningMenuSeparator: "Finanzplanung, nicht beschlossen",
		yearNeighborAria: "{year}, {status}",
		yearFallbackNamed: "nur {target} gesamt",
		yearFallbackRoot: "nur Gesamthaushalt",
		yearFallbackLabel: "dort nur die übergeordnete Ebene",
		yearFallbackAria: "{year}, {status}, {fallback}",
		yearFallbackWithStatusAria: "{year}, {status}, {fallback}",
		controlBarLabel: "Ansicht und Datengrundlage",
		controlGroupBasis: "Zahlen",
		controlGroupLens: "Gliederung",
		controlGroupShow: "Zeige",
		controlGroupForm: "Form",
		showExpenses: "Ausgaben",
		showIncome: "Einnahmen",
		showInvestments: "Investitionen",
		basisSwitchLabel: "Datengrundlage",
		basisSwitchPrefix: "Zahlen:",
		viewActual: "Ergebnis",
		viewPlanned: "Plan",
		basisNotePlanOnly: "Geplant. Für {year} enthält diese Veröffentlichung noch kein Ergebnis.",
		basisNoteActualOnly: "Tatsächlich. Den Plan für {year} enthält diese Veröffentlichung nicht.",
		basisNoteProvisionalOnly: "Vorläufiges Ergebnis. Den Plan für {year} enthält diese Veröffentlichung nicht.",
		basisNoteUnitMissingInPlan:
			"Tatsächlich. Im Plan {year} steht diese Einheit unter einem anderen Schlüssel; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteUnitMissingInPlanProvisional:
			"Vorläufiges Ergebnis. Im Plan {year} steht diese Einheit unter einem anderen Schlüssel; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteUnitMissingInActual:
			"Geplant. Im Ergebnis {year} steht diese Einheit unter einem anderen Schlüssel; die tatsächlichen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteUnitMissingInActualProvisional:
			"Geplant. Im vorläufigen Ergebnis {year} steht diese Einheit unter einem anderen Schlüssel; die vorläufigen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInPlan:
			"Tatsächlich. Für diese Ebene enthält der Plan {year} keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInPlanProvisional:
			"Vorläufiges Ergebnis. Für diese Ebene enthält der Plan {year} keine eigenen Zahlen; die Planzahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInActual:
			"Geplant. Für diese Ebene enthält das Ergebnis {year} keine eigenen Zahlen; die tatsächlichen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteLevelMissingInActualProvisional:
			"Geplant. Für diese Ebene enthält das vorläufige Ergebnis {year} keine eigenen Zahlen; die vorläufigen Zahlen der übergeordneten Ebene: {link}.",
		basisNoteTopicHasPlan:
			"Tatsächlich. Im Plan {year} waren {amount} {measure} vorgesehen; der gesamte Plan {year}: {link}.",
		basisNoteTopicHasPlanProvisional:
			"Vorläufiges Ergebnis. Im Plan {year} waren {amount} {measure} vorgesehen; der gesamte Plan {year}: {link}.",
		basisNoteTopicHasActual:
			"Geplant. Tatsächlich lagen die {measure} {year} bei {amount}; das gesamte Ergebnis {year}: {link}.",
		basisNoteTopicHasActualProvisional:
			"Geplant. Im vorläufigen Ergebnis lagen die {measure} {year} bei {amount}; das gesamte vorläufige Ergebnis {year}: {link}.",
		basisNoteTopicMeasure: {
			expenses: "Ausgaben",
			income: "Einnahmen",
			interest: "Zinsen",
		},
		basisNoteAccountsRootOnly:
			"Geplant. Der veröffentlichte Jahresabschluss {year} schlüsselt den Haushalt nur nach Arten auf, nicht nach Aufgabe oder Zuständigkeit; das tatsächliche Ergebnis für den gesamten Haushalt: {link}.",
		basisNoteSupplementPlan:
			"Geplant. Diese Seite vergleicht zwei Stände des Plans {year}; das tatsächliche Ergebnis: {link}.",
		basisNoteSupplementPlanProvisional:
			"Geplant. Diese Seite vergleicht zwei Stände des Plans {year}; das vorläufige Ergebnis: {link}.",
		basisNoteFallbackSuffix: ", {status}",
		breadcrumbTask: "Pfad nach Aufgabe",
		breadcrumbDepartment: "Pfad nach Zuständigkeit",
		trailSummary: "Pfad",
		trailsSummary: "Pfade",
		parentLinkAria: "Zur übergeordneten Ebene: {label}",
		redirectTitle: "Weiterleitung zu {target}",
		redirectMessage: "Diese Adresse wurde verschoben. Weiter zu:",
		redirectLinkLabel: "Haushalt {year}",
		redirectLinkLabelPlanned: "Haushalt {year} (geplant)",
		redirectInvestmentsLabel: "Investitionen und Kredite {year}",
		redirectTrendLabel: "Über die Jahre",
		themeToggle: "Zwischen heller und dunkler Ansicht wechseln",
		themeToggleToDark: "Zur dunklen Ansicht wechseln",
		themeToggleToLight: "Zur hellen Ansicht wechseln",
		glossaryLink: "Im Glossar nachlesen",
		glossaryTermLink: "{term} im Glossar nachlesen",
		termPopoverGlossaryLink: "im Glossar",
		termPopoverGlossaryAria: "im Glossar: {term}",
		termsHeading: "Begriffe im Glossar",
		columnTermsHeading: "Was die Spalten bedeuten (Glossar)",
	},
	nav: {
		home: "Start",
		directory: "Aufgaben A–Z",
		trend: "Über die Jahre",
		questions: "Häufige Fragen",
		glossary: "Glossar",
		statistics: "Amtliche Statistik",
		data: "Quellen und Daten",
		askAi: "KI fragen",
		method: "Methode",
	},
	prototype: {
		label: "Prototyp",
		text: "Zahlen automatisch aus den Dokumenten gelesen; verbindlich sind die Originale.",
		feedback: "Fehler melden auf {host}",
		issue: "Fehler melden auf {host}",
	},
	format: {
		billion: "Mrd.",
		million: "Mio.",
		thousand: "Tsd.",
	},
	perCapita: {
		amountLine: "{amount} je Einwohnerin und Einwohner",
		belowRingSentence: "Das sind {amountLine}.",
		belowRingSentenceWithBasis: "Das sind {amountLine} ({basis}).",
		tableColPerCapita: "je Einwohnerin und Einwohner",
		dataTableColExpensesPerCapita: "Ausgaben je Einwohnerin und Einwohner",
		tableColResidents: "Einwohnerinnen und Einwohner (Stichtag)",
		sourceSentenceExact:
			"Beträge je Einwohnerin und Einwohner bezogen auf {residents} amtlich gemeldete Einwohnerinnen und Einwohner am {date} (Quelle: {publisher}, Lizenz: {licence}).",
		sourceSentenceFallback:
			"Beträge je Einwohnerin und Einwohner bezogen auf die neueste frühere amtliche Zahl vom {date} mit {residents} Einwohnerinnen und Einwohnern (Quelle: {publisher}, Lizenz: {licence}).",
		sourceSentenceMultiYear:
			"Jedes Jahr wird durch die amtliche Einwohnerzahl vom 31. Dezember des Vorjahres geteilt, zuletzt {residents} Einwohnerinnen und Einwohner am {date} (Quelle: {publisher}, Lizenz: {licence}).",
		sourceSentenceMultiYearFallback:
			"Jedes Jahr wird durch die amtliche Einwohnerzahl vom 31. Dezember des Vorjahres geteilt – fehlt dieser Tag, durch die neueste frühere Zahl; zuletzt {residents} Einwohnerinnen und Einwohner am {date} (Quelle: {publisher}, Lizenz: {licence}).",
		censusBreakSummary: "Zensus-Bruch in den Einwohnerzahlen",
		censusBreakNote:
			"Hinweis: Die Einwohnerzahlen wechseln die Zensus-Grundlage ({bases}) und bilden über diesen Bruch hinweg keine durchgängige Reihe.",
		fallbackDateTag: "Stand {date}",
		fallbackDateLine: "Je Einwohnerin und Einwohner, gezählt am {date}.",
		noPopulationForYear: "für dieses Jahr liegt keine amtliche Einwohnerzahl vor Jahresbeginn vor",
		belowThreshold: "unter {limit} je Einwohnerin und Einwohner, weggelassen",
		planningMarkAlt: "Vorausgeplantes Jahr: beruht auf der neuesten amtlichen Einwohnerzahl vom {date}",
		planningMarkLegend:
			"* Vorausgeplante Jahre (Finanzplanung) beruhen auf der neuesten amtlichen Einwohnerzahl vom {date} ({residents} Einwohnerinnen und Einwohner).",
		residentsWithDate: "{residents} ({date})",
		trendCellTitle: "{exact} ({basis}, Stand {date})",
		trendCellPlannedTag: "geplant",
		csvColActualPerCapita: "Tatsächlich je Einwohnerin und Einwohner (EUR)",
		csvColProvisionalPerCapita: "Vorläufiges Ergebnis je Einwohnerin und Einwohner (EUR)",
		csvColActualMixedPerCapita: "Ergebnis je Einwohnerin und Einwohner (EUR)",
		csvColPlannedPerCapita: "Geplant je Einwohnerin und Einwohner (EUR)",
		csvColBestPerCapita: "Je Einwohnerin und Einwohner (EUR)",
		csvColResidents: "Einwohnerinnen und Einwohner",
		csvColReferenceDate: "Stichtag Einwohnerzahl",
	},
	meta: {
		homeTitle: "{portalName} – {municipality}",
		yearHomeTitle: {
			actual: "Haushalt {year} – Ergebnis",
			planned: "Haushalt {year} – Plan",
		} satisfies Record<FigureMode, string>,
		departmentRootTitle: "Haushalt {year}, nach Ämtern – {basis}",
		pageTitle: "{title} – {portalName} {municipality}",
		dynamicPageTitle: "{title} – {municipality}",
		basisActual: "Ergebnis",
		basisPlanned: "Plan",
		unassignedTag: "ohne Zuordnung",
		underParent: "unter {parent}",
		repeatedEntry: "{entry}. Eintrag",
		lensView: {
			task: "nach Aufgaben",
			department: "nach Ämtern",
		} satisfies Record<LensId, string>,
		homeDescription:
			"{portalName} {municipality}: alle Haushaltsjahre im Überblick, der neueste Haushaltsplan und das neueste Ist-Ergebnis.",
		homeDescriptionProvisional:
			"{portalName} {municipality}: alle Haushaltsjahre im Überblick, der neueste Haushaltsplan und das neueste vorläufige Ergebnis.",
		lensDescription: {
			actual: "{nodeName} ({nodeMeta}) im Haushalt {year} von {municipality}: tatsächliche Ausgaben {amount}.",
			planned: "{nodeName} ({nodeMeta}) im Haushalt {year} von {municipality}: geplante Ausgaben {amount}.",
		} satisfies Record<FigureMode, string>,
		lensDescriptionProvisional:
			"{nodeName} ({nodeMeta}) im Haushalt {year} von {municipality}: vorläufige Ausgaben {amount}.",
		unitDescription:
			"{unitName} ({unitId}, {basis} {year}) im Haushalt von {municipality}: Teilpläne, Zahlen nach Spalten und Quelle im Originaldokument.",
		dataDescription: "Veröffentlichte Haushaltsdaten, Originaldokumente und API-Adressen für {municipality}.",
		methodDescription: "Wie die Haushaltszahlen von {municipality} gelesen, geprüft und eingeordnet werden.",
		glossaryDescription: "Begriffe aus dem Haushaltsplan in je einem Satz erklärt.",
		statisticsDescription:
			"Amtliche Finanzkennzahlen für {municipality} ab {firstYear}: Verschuldung im Kernhaushalt, Einnahmen, Ausgaben und Hebesätze laut amtlicher Statistik.",
		askAiDescription:
			"Den Haushalt von {municipality} mit ChatGPT, Gemini oder Claude fragen: Text kopieren, in die eigene KI-App einfügen und Fragen in eigenen Worten stellen.",
		questionsDescription:
			"Häufige Fragen zum Haushalt von {municipality}: kurze Antworten mit aktuellen Zahlen, direktem Link und klaren Grenzen des Portals.",
		compactBriefTitle: "Haushalt {municipality}: {title} (Textdatei)",
		notFoundTitle: "Seite nicht gefunden",
		notFoundDescription: "Die angeforderte Seite gibt es im Haushaltsportal nicht.",
		previewImageAlt: "{portalName} {municipality}: Einnahmen, Ausgaben und Aufgaben im Überblick.",
	},
	footer: {
		independence: "Unabhängiges Projekt – dies ist keine offizielle Seite von {municipality}.",
		germanDataNote: null as string | null,
		populationAttributionPrefix: "Einwohnerzahlen:",
		populationAttributionChangeNote: "Beträge je Einwohnerin und Einwohner von uns berechnet.",
		printMeta: "Adresse: {url}",
		groups: {
			understand: "Haushalt verstehen",
			data: "Daten nutzen",
			project: "Projekt und Rechtliches",
		},
		links: {
			directory: "Aufgaben A–Z",
			questions: "Häufige Fragen",
			statistics: "Amtliche Statistik",
			askAi: "KI fragen",
			glossary: "Glossar",
			method: "Methode",
			data: "Quellen und Daten",
			licence: "Datenlizenz: {licence} ({host})",
			licenceFile: "Lizenzhinweis (LICENSE.txt)",
			sourceCode: "Quellcode ({host})",
			project: "{project}, das Projekt hinter dem Portal ({host})",
			imprint: "Impressum ({host})",
			privacy: "Datenschutz ({host})",
			accessibility: "Barrierefreiheit ({host})",
			feedback: "Fehler oder Hürde melden ({host})",
		},
	},
	accountsActualRole: "Ist-Ergebnis (tatsächlich)",
	roles: {
		actual: "Vorläufiges Ergebnis",
		previous_plan: "Vorjahresansatz (geplant)",
		plan: "Ansatz (geplant)",
		planning: "Finanzplanung",
		commitment: "Verpflichtungsermächtigung",
		updated_plan: "Fortgeschriebener Ansatz",
		carryover: "Übertragene Ermächtigungen",
	} satisfies Record<Role, string>,
	// Column heads of a table: the same words with soft hyphens, so a narrow
	// column breaks a long word at its joint and not where the room ends.
	rolesHead: {
		actual: "Vorläufiges Ergebnis",
		previous_plan: "Vorjahres\u00ADansatz (geplant)",
		plan: "Ansatz (geplant)",
		planning: "Finanz\u00ADplanung (geplant)",
		commitment: "Verpflichtungs\u00ADermächtigung",
		updated_plan: "Fortge\u00ADschriebener Ansatz",
		carryover: "Übertragene Er\u00ADmächtigungen",
	} satisfies Record<Role, string>,
	rolesShort: {
		actual: "vorläufiges Ergebnis",
		previous_plan: "Vorjahresansatz",
		plan: "Ansatz",
		planning: "Finanzplanung",
		commitment: "Verpflichtungserm.",
		updated_plan: "Fortg. Ansatz",
		carryover: "Übertragungen",
	} satisfies Record<Role, string>,
	columnRolePrefix: {
		actual: "Ist",
		previous_plan: "Plan",
		plan: "Plan",
		planning: "Planung",
		commitment: "VE",
		updated_plan: "Fortg. Plan",
		carryover: "Übertr.",
	} satisfies Record<Role, string>,
	documentKinds: {
		budget_plan: "Haushaltsplan",
		supplementary_budget: "Nachtragshaushalt",
		supplement: "Nachtragshaushalt",
		annual_accounts: "Jahresabschluss",
		budget_data: "Daten des Haushaltsportals",
	} as Record<string, string>,
	statements: {
		result: "Teilergebnisplan",
		financial: "Teilfinanzplan",
	} satisfies Record<Statement, string>,
	overallStatements: {
		result: "Gesamtergebnisplan",
		financial: "Gesamtfinanzplan",
	} satisfies Record<Statement, string>,
	overallAccountsStatements: {
		result: "Gesamtergebnisrechnung",
		financial: "Gesamtfinanzrechnung",
	} satisfies Record<Statement, string>,
	statementExplainers: {
		result: "Ergebnisplan: Was der laufende Betrieb in einem Jahr kostet und einbringt, einschließlich Abschreibungen.",
		financial:
			"Finanzplan: Der Plan für das Geld, das in einem Jahr ein- und ausgeht, einschließlich Investitionen und Krediten.",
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
			rootParentLabel: "Alle Aufgaben",
			switchLabel: "Nach Aufgabe",
			explainer:
				"Geordnet nach dem Produktrahmen des Landes (Produktbereich, Produktgruppe, Produkt) – vergleichbar über Jahre und Gemeinden.",
			rootRingHeading: "Wofür? Die Aufgaben {year}",
			rootHeading: {
				actual: "Welche Aufgaben kosteten {municipality} {year} wie viel?",
				planned: "Welche Aufgaben kosten {municipality} {year} wie viel?",
			} satisfies Record<FigureMode, string>,
		},
		department: {
			name: "Nach Zuständigkeit",
			rootTrail: "Nach Zuständigkeit ({year})",
			rootParentLabel: "Alle Ämter",
			switchLabel: "Nach Zuständigkeit",
			explainer: "Geordnet nach den eigenen Budgets und Zuständigkeiten, wie der Haushaltsplan sie abdruckt.",
			rootRingHeading: "Die Zuständigkeiten {year}",
		},
	} satisfies {
		task: {
			name: string;
			rootTrail: string;
			rootParentLabel: string;
			switchLabel: string;
			explainer: string;
			rootRingHeading: string;
			rootHeading: Record<FigureMode, string>;
		};
		department: {
			name: string;
			rootTrail: string;
			rootParentLabel: string;
			switchLabel: string;
			explainer: string;
			rootRingHeading: string;
		};
	},
	explorer: {
		pictureSwitchLegend: "Form",
		pictureSwitchAria: "Darstellung wählen",
		pictureRing: "Kreis",
		pictureBars: "Balken",
		answer: {
			basisActual: "tatsächlich",
			basisProvisional: "vorläufiges Ergebnis",
			basisPlanned: "geplant",
			basisAdjActual: "tatsächlichen",
			basisAdjProvisional: "vorläufigen",
			basisAdjPlanned: "geplanten",
			noFigure: "Für {year} sind hier keine {basisAdj} Beträge ausgewiesen.",
			negativeSingle: "Die Summe liegt {year} ({basis}) bei {total} – einziger Posten: {part}.",
			negativeMany: "Die Summe liegt {year} ({basis}) bei {total} (über {count} ausgewiesene Posten).",
			negativePlain: "Die Summe liegt {year} ({basis}) bei {total}.",
			zero: {
				expenses: "Die {basisAdj} Ausgaben {year} betragen {total}.",
				income: "Die {basisAdj} Einnahmen {year} betragen {total}.",
				interest: "Die {basisAdj} Zinsen {year} betragen {total}.",
			},
			single: {
				expenses: {
					actual: "Tatsächlich waren es {year} insgesamt {total} – einziger Posten: {part} ({share}).",
					provisional: "{year}, vorläufiges Ergebnis: insgesamt {total} – einziger Posten: {part} ({share}).",
					planned: "Geplant sind {year} insgesamt {total} – einziger Posten: {part} ({share}).",
				},
				income: {
					actual: "Tatsächlich waren es {year} insgesamt {total} Einnahmen – einziger Posten: {part} ({share}).",
					provisional: "{year}, vorläufiges Ergebnis: insgesamt {total} Einnahmen – einziger Posten: {part} ({share}).",
					planned: "Geplant sind {year} insgesamt {total} Einnahmen – einziger Posten: {part} ({share}).",
				},
				interest: {
					actual: "Tatsächlich waren es {year} insgesamt {total} Zinsen – einziger Posten: {part} ({share}).",
					provisional: "{year}, vorläufiges Ergebnis: insgesamt {total} Zinsen – einziger Posten: {part} ({share}).",
					planned: "Geplant sind {year} insgesamt {total} Zinsen – einziger Posten: {part} ({share}).",
				},
			},
			largest: {
				expenses: {
					actual: "Größter Posten: {part} ({share} von {total} tatsächlich, {year}).",
					provisional: "Größter Posten: {part} ({share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größter Posten: {part} ({share} von {total} geplant, {year}).",
				},
				income: {
					actual: "Größte Einnahme: {part} ({share} von {total} tatsächlich, {year}).",
					provisional: "Größte Einnahme: {part} ({share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größte Einnahme: {part} ({share} von {total} geplant, {year}).",
				},
				interest: {
					actual: "Größter Zinsposten: {part} ({share} von {total} tatsächlich, {year}).",
					provisional: "Größter Zinsposten: {part} ({share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größter Zinsposten: {part} ({share} von {total} geplant, {year}).",
				},
			},
			tied: {
				expenses: {
					actual: "Größte Posten: {partA} und {partB} (je {share} von {total} tatsächlich, {year}).",
					provisional: "Größte Posten: {partA} und {partB} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größte Posten: {partA} und {partB} (je {share} von {total} geplant, {year}).",
				},
				income: {
					actual: "Größte Einnahmen: {partA} und {partB} (je {share} von {total} tatsächlich, {year}).",
					provisional: "Größte Einnahmen: {partA} und {partB} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größte Einnahmen: {partA} und {partB} (je {share} von {total} geplant, {year}).",
				},
				interest: {
					actual: "Größte Zinsposten: {partA} und {partB} (je {share} von {total} tatsächlich, {year}).",
					provisional: "Größte Zinsposten: {partA} und {partB} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned: "Größte Zinsposten: {partA} und {partB} (je {share} von {total} geplant, {year}).",
				},
			},
			tiedMany: {
				expenses: {
					actual:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {share} von {total} tatsächlich, {year}).",
					provisional:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {share} von {total} geplant, {year}).",
				},
				income: {
					actual:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {share} von {total} tatsächlich, {year}).",
					provisional:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {share} von {total} geplant, {year}).",
				},
				interest: {
					actual:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {share} von {total} tatsächlich, {year}).",
					provisional:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {share} von {total}, {year}, vorläufiges Ergebnis).",
					planned:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {share} von {total} geplant, {year}).",
				},
			},
			largestWithNegative: {
				expenses: {
					actual: "Größter Posten: {part} ({amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größter Posten: {part} ({amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned: "Größter Posten: {part} ({amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				income: {
					actual: "Größte Einnahme: {part} ({amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Einnahme: {part} ({amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned: "Größte Einnahme: {part} ({amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				interest: {
					actual: "Größter Zinsposten: {part} ({amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größter Zinsposten: {part} ({amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned: "Größter Zinsposten: {part} ({amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
			},
			tiedWithNegative: {
				expenses: {
					actual:
						"Größte Posten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Posten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Posten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				income: {
					actual:
						"Größte Einnahmen: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Einnahmen: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Einnahmen: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				interest: {
					actual:
						"Größte Zinsposten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Zinsposten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Zinsposten: {partA} und {partB} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
			},
			tiedManyWithNegative: {
				expenses: {
					actual:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Posten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				income: {
					actual:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Einnahmen: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
				interest: {
					actual:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (tatsächlich, {year}).",
					provisional:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} ({year}, vorläufiges Ergebnis).",
					planned:
						"Größte Zinsposten: {count} gleich große Posten, u. a. {partA} (je {amount}); zusammen mit negativen Posten {total} (geplant, {year}).",
				},
			},
			totalOnly: {
				expenses: {
					actual: "Die tatsächlichen Ausgaben {year} lagen bei {total}.",
					provisional: "Ausgaben {year}, vorläufiges Ergebnis: {total}.",
					planned: "Die geplanten Ausgaben {year} liegen bei {total}.",
				},
				income: {
					actual: "Die tatsächlichen Einnahmen {year} lagen bei {total}.",
					provisional: "Einnahmen {year}, vorläufiges Ergebnis: {total}.",
					planned: "Die geplanten Einnahmen {year} liegen bei {total}.",
				},
				interest: {
					actual: "Die tatsächlichen Zinsen {year} lagen bei {total}.",
					provisional: "Zinsen {year}, vorläufiges Ergebnis: {total}.",
					planned: "Die geplanten Zinsen {year} liegen bei {total}.",
				},
			},
		},
		otherSegment: "Übrige",
		otherSegmentWithCount: "{label} ({count})",
		otherRingNote: "„{label}“ fasst die {count} kleinsten Einträge zusammen ({share}).",
		negativeKindRingNote:
			"Der Ring zeigt die positiven Ausgabenarten; negative Beträge (zum Beispiel Erstattungen) stehen in der Liste und sind in der Summe und den Prozentanteilen enthalten.",
		otherRowTag: "in der Grafik unter „Übrige“",
		ringRootLabel: {
			actual: "Tatsächliche Ausgaben {year}",
			planned: "Geplante Ausgaben {year}",
		} satisfies Record<FigureMode, string>,
		ringRootLabelProvisional: "Vorläufiges Ergebnis {year}",
		ringCentreProvisional: "vorläufiges Ergebnis",
		ringSplitPrimaryLabel: "geplant",
		ringSplitSecondaryLabel: "tatsächlich",
		ringBasisSummary: "Was zählt hier mit?",
		subComparePlanned: "geplant {amount}",
		subCompareActual: "tatsächlich {amount}",
		subCompareProvisional: "vorläufiges Ergebnis {amount}",
		subCompareYear: "{year}:\u00A0{amount}",
		subCompareYearWithBasis: "{year}\u00A0({basis}):\u00A0{amount}",
		subCompareBasisProvisional: "vorläufig",
		outerRingNote: ": {share} des gesamten Haushalts (äußerer Ring, hervorgehoben).",
		sumPrefix: "Zusammen:",
		exactSumToggleLabel: "Genauer Betrag",
		sumDetail: "Genau {exactAmount}; die Zeilen ergeben zusammen diesen Betrag.",
		sumDetailRounding: "Genau {exactAmount}; die gerundeten Zeilen weichen davon um {diff} ab.",
		sumDetailRowsDiffer: "Genau {exactAmount}; die aufgeführten Zeilen ergeben zusammen {rowsExact}.",
		sumDetailRounded: "{exactAmount}, auf 1.000 € gerundet.",
		sumDetailPrintedWithRoundedParts:
			"Genau {exactAmount} laut Teilplan; einzelne Posten laut Vorbericht auf 1.000 € gerundet, Summe der Zeilen {partsExact}.",
		sumDetailPrintedWithRoundedPartsAndRemainder:
			"Genau {exactAmount} laut Teilplan; ausgewiesene Einzelposten auf 1.000 € gerundet, Rest rechnerisch ermittelt.",
		sumDetailPrintedWithRoundedPartsEqual:
			"Genau {exactAmount} laut Teilplan; einzelne Posten laut Vorbericht auf 1.000 € gerundet.",
		sumDetailUndistributed:
			"Genau {rowsExact} in den aufgeführten Zeilen; die übergeordnete Ebene weist {nodeExact} aus, davon {diffExact} nicht auf Untereinheiten verteilt.",
		sumDetailMismatch:
			"Genau {rowsExact} in den aufgeführten Zeilen; die übergeordnete Ebene weist {nodeExact} aus, Differenz {diffExact}.",
		shareOfWholeSub: "{share} des gesamten Haushalts",
	},
	compare: {
		sectionId: "vergleich",
		sectionHeading: "Die Teile im Vergleich",
		jumpLink: "Zu den Teilen im Vergleich",
		viewSwitchLabel: "Ansicht wählen",
		viewDistribution: "Verteilung {year}",
		viewOverYears: "Über die Jahre",
		viewOverYearsForNode: "Über die Jahre: {nodeName}",
		viewOverYearsForYear: "Über die Jahre ({year})",
		leadOtherBasisPlanned: "Geplant waren ({year})",
		leadOtherBasisActual: "Tatsächlich ({year})",
		leadOtherBasisProvisional: "Vorläufiges Ergebnis ({year})",
		leadPrevYearActual: "Im Jahr davor, {year}, tatsächlich",
		leadPrevYearProvisional: "Im Jahr davor, {year}, vorläufiges Ergebnis",
		leadPrevYearPlanned: "Im Jahr davor, {year}, geplant",
		leadNoDiffOtherBasis: "andere Grundlage, keine Differenz",
		diffMore: "{amount} mehr",
		diffLess: "{amount} weniger",
		diffSame: "unverändert",
		tableColPart: "Teil",
		tableColActual: "{year} tatsächlich",
		tableColProvisional: "{year} vorläufiges Ergebnis",
		tableColPlanned: "{year} geplant",
		tableCaption: "Vergleich der Teile nach Ausgaben (Beträge in Euro, nicht preisbereinigt).",
		tableRegionLabel: "Vergleichstabelle der Teile",
		csvLabel: "Diese Vergleichstabelle als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, genaue Beträge in ganzen Euro)",
		csvColAmountEur: "{col} (EUR)",
		csvColDiffEur: "Abweichung {col} (EUR)",
		csvColDiffPct: "Abweichung {col} (%)",
		csvColNote: "Hinweis",
		csvHeldBackNote: "unvollständig ({cols})",
		notComparable: "nicht vergleichbar",
		reasons: {
			no_year_in_release: "Jahr nicht in dieser Veröffentlichung",
			no_basis_in_release: "Grundlage nicht in dieser Veröffentlichung",
			not_linked: "Einheiten sind über Pläne noch nicht verknüpft",
			unassigned: "ohne Zuordnung im Produktrahmen",
			missing_in_plan: "in diesem Plan nicht vorhanden",
			not_reported: "nicht ausgewiesen",
		},
		unavailableUnits:
			"Die einzelnen Einheiten lassen sich mit Plan und Vorjahr noch nicht vergleichen, weil die Pläne sie unterschiedlich benennen.",
		unavailableNoData:
			"Für diese Teile liegen in dieser Veröffentlichung weder ein Plan desselben Jahres noch Zahlen des Vorjahres zum Vergleich vor.",
		unavailableNotMatched:
			"Diese Teile stimmen nach ihrer Kennung im Vergleichsplan nicht überein und lassen sich daher nicht vergleichen.",
		unavailableNotReported:
			"Für diese Teile sind im Vergleich keine Zahlen ausgewiesen — deshalb ist hier kein Vergleich möglich.",
		unavailableUnassigned:
			"Einheiten ohne Zuordnung im Produktrahmen lassen sich zwischen Plänen nicht nach Kennung zuordnen — deshalb ist hier kein Vergleich möglich.",
		departmentUnlinkedNote:
			"Ämter sind über die Jahre noch nicht verknüpft – den Vergleich über die Jahre finden Sie nach Aufgabe:",
		unitUnlinkedNote:
			"Für einzelne Einheiten sind frühere Haushaltspläne noch nicht verknüpft, weil die Pläne Einheiten unterschiedlich schlüsseln und benennen. Dasselbe Jahr nach Aufgabe:",
		sameYearByTaskLink: "Jahr {year} nach Aufgabe ansehen",
		sameYearByTaskLinkPlanned: "Jahr {year} (geplant) nach Aufgabe ansehen",
	},
	flow: {
		sectionId: "geldfluss",
		heading: "Woher kommt das Geld, wohin geht es?",
		tableSummary: "Als Tabelle anzeigen",
		middleLabel: "Laufende Ausgaben {year}",
		sideFrom: "Woher",
		sideTo: "Wohin",
		shortfallLabel: "Nicht gedeckt vor Zinsen",
		surplusLabel: "Überschuss",
		legendIncome: "Laufende Einnahmen",
		legendExpenses: "Laufende Ausgaben",
		legendExpensesTasks: "Ausgaben in den Farben der Aufgaben",
		legendShortfall: "Nicht gedeckt vor Zinsen (schraffiert)",
		legendSurplus: "Überschuss (schraffiert)",
		svgTitle: "Geldfluss im Haushalt {year}: laufende Einnahmen und Ausgaben",
		svgDesc:
			"Flussbild des Haushalts {year}: links die laufenden Einnahmen nach Art ({income}), in der Mitte die laufenden Ausgaben ({expenses}) und rechts die Aufgabenbereiche.",
		svgDescAccounts:
			"Flussbild des Jahresabschlusses {year}: links die laufenden Einnahmen nach Art ({income}), in der Mitte die laufenden Ausgaben ({expenses}) und rechts die laufenden Ausgaben nach Art.",
		accountsRightNote:
			"Der veröffentlichte Jahresabschluss {year} schlüsselt die Ausgaben nur nach Arten auf, nicht nach Aufgabenbereichen — rechts stehen deshalb die Ausgabenarten.",
		roundingNote:
			"Rundungsdifferenz: Die Einzelzeilen sind auf ganze Euro gerundet; ihre Summe weicht um {diff} von der abgedruckten Gesamtsumme ({printed}) ab.",
		footnoteSurplus: "Mit Zinsen und internen Verrechnungen: Überschuss {result}.",
		footnoteDeficit: "Mit Zinsen und internen Verrechnungen: Fehlbetrag {result}.",
		footnoteBalanced: "Mit Zinsen und internen Verrechnungen: ausgeglichen ({result}).",
		footnoteWithoutResult:
			"Das Bild zeigt die laufenden Einnahmen und Ausgaben; das Ergebnis des Jahres umfasst zusätzlich Zinsen und interne Verrechnungen (Ergebnis nicht ausgewiesen).",
		footnoteAccountsSurplus: "Mit Zinsen: Überschuss {result}.",
		footnoteAccountsDeficit: "Mit Zinsen: Fehlbetrag {result}.",
		footnoteAccountsBalanced: "Mit Zinsen: ausgeglichen ({result}).",
		footnoteAccountsWithoutResult:
			"Das Bild zeigt die laufenden Einnahmen und Ausgaben laut Jahresabschluss; das Jahresergebnis umfasst zusätzlich Zinsen (Ergebnis nicht ausgewiesen).",
		bridgeLinkLabel: "Von den Einnahmen zum Ergebnis",
		tableFromCaption:
			"Woher: laufende Einnahmen {year} nach Art, dazu der Fehlbetrag, falls es einen gibt (Beträge in Euro).",
		tableToCaption:
			"Wohin: laufende Ausgaben {year} nach Aufgabenbereich, dazu der Überschuss, falls es einen gibt (Beträge in Euro).",
		tableToCaptionAccounts:
			"Wohin: laufende Ausgaben {year} nach Art laut Jahresabschluss, dazu der Überschuss, falls es einen gibt (Beträge in Euro).",
		tableColItem: "Einnahmenart",
		tableColArea: "Aufgabenbereich",
		tableColExpenseKind: "Ausgabenart",
		tableColAmount: "Betrag",
		tableColShare: "Anteil",
		tableTotalLabel: "Zusammen",
		zeroRowNote: "0 €, nicht im Bild",
		detailIncome: "{label}: {amountShort} ({share}, genau {amountExact}).",
		detailExpenseKind: "{label}: {amountShort} ({share}, genau {amountExact}).",
		detailShortfall:
			"{label}: {amountShort} ({share}, genau {amountExact}) – laufende Ausgaben übersteigen die laufenden Einnahmen.",
		detailSurplus:
			"{label}: {amountShort} ({share}, genau {amountExact}) – laufende Einnahmen übersteigen die laufenden Ausgaben.",
		detailMiddle: "{label}: {amountShort} (genau {amountExact}).",
		detailAreaPartial:
			"{label}: {expensesShort} Ausgaben ({share}), davon {ownIncomeShort} durch eigene Einnahmen gedeckt, {generalFundsShort} aus allgemeinen Mitteln.",
		detailAreaCovered:
			"{label}: {expensesShort} Ausgaben ({share}), vollständig durch eigene Einnahmen ({ownIncomeShort}) gedeckt, {generalFundsShort} aus allgemeinen Mitteln.",
		detailAreaNone:
			"{label}: {expensesShort} Ausgaben ({share}), keine eigenen Einnahmen ({ownIncomeShort}), {generalFundsShort} aus allgemeinen Mitteln.",
		detailAreaUnreportedIncome: "{label}: {expensesShort} Ausgaben ({share}); eigene Einnahmen nicht ausgewiesen.",
		fundingPartial: "davon {ownIncomeShort} eigene Einnahmen, {generalFundsShort} aus allgemeinen Mitteln",
		fundingCovered:
			"vollständig durch eigene Einnahmen ({ownIncomeShort}) gedeckt, {generalFundsShort} aus allgemeinen Mitteln",
		fundingNone: "keine eigenen Einnahmen ({ownIncomeShort}), {generalFundsShort} aus allgemeinen Mitteln",
		fundingUnreported: "eigene Einnahmen nicht ausgewiesen",
		unavailableNoKinds:
			"Für dieses Jahr enthält diese Veröffentlichung keine Aufschlüsselung der Einnahmen nach Arten — daher wird hier kein Flussbild gezeigt.",
		unavailableNoFigures:
			"Für dieses Jahr sind in dieser Veröffentlichung keine vollständigen Summen der laufenden Einnahmen und Ausgaben ausgewiesen — daher wird hier kein Flussbild gezeigt.",
		unavailableMismatch:
			"Die einzelnen Einnahmenarten oder Aufgabenbereiche ergeben in dieser Veröffentlichung nicht genau die Gesamtsummen des Jahres — daher wird hier kein Flussbild gezeigt.",
	},
	income: {
		breadcrumb: "Einnahmen",
		eyebrowRoot: "Einnahmen",
		eyebrowKind: "Einnahmenart · Einzelposten",
		kindFallbackLabel: "Einnahmenart {row}",
		metaTitleRoot: {
			actual: "Einnahmen – Ergebnis {year}",
			planned: "Einnahmen – Plan {year}",
		} satisfies Record<FigureMode, string>,
		metaTitleKindQualifier: ", Einnahmen – {basis} {year}",
		metaDescriptionRoot: {
			actual: "Laufende Einnahmen {year} von {municipality} nach Art: tatsächlich {amount}.",
			planned: "Laufende Einnahmen {year} von {municipality} nach Art: geplant {amount}.",
		} satisfies Record<FigureMode, string>,
		metaDescriptionRootProvisional:
			"Laufende Einnahmen {year} von {municipality} nach Art: vorläufiges Ergebnis {amount}.",
		metaDescriptionKind: {
			actual: "{kindName} im Haushalt {year} von {municipality}: Einnahmen im Einzelnen ({amount}, tatsächlich).",
			planned: "{kindName} im Haushalt {year} von {municipality}: Einnahmen im Einzelnen ({amount}, geplant).",
		} satisfies Record<FigureMode, string>,
		metaDescriptionKindProvisional:
			"{kindName} im Haushalt {year} von {municipality}: Einnahmen im Einzelnen ({amount}, vorläufiges Ergebnis).",
		rootHeading: {
			actual: "Woher nahm {municipality} {year} das Geld?",
			planned: "Woher nimmt {municipality} {year} das Geld?",
		} satisfies Record<FigureMode, string>,
		kindHeading: {
			actual: "Woraus bestanden {year} „{kindName}“?",
			planned: "Woraus bestehen {year} „{kindName}“?",
		} satisfies Record<FigureMode, string>,
		rootRingHeading: "Woher? Die Einnahmen {year}",
		kindRingHeading: "Einnahmen im Einzelnen: {kindName}",
		officialNameLine: "Amtliche Bezeichnung im Haushalt: {official}",
		ringRootLabel: {
			actual: "Einnahmen {year}",
			planned: "Einnahmen {year}",
		} satisfies Record<FigureMode, string>,
		ringRootLabelProvisional: "Einnahmen {year} (vorläufiges Ergebnis)",
		ringParentLabel: "Einnahmen {year}",
		ringParentShortLabel: "Einnahmen",
		outerRingNote: ": {share} der laufenden Einnahmen (äußerer Ring, hervorgehoben).",
		accountSubLabel: "Konto {item}",
		accountWithUnitSubLabel: "Konto {item} · aus: {unitName} ({code})",
		accountWithUnitNameOnlySubLabel: "Konto {item} · aus: {unitName}",
		unitContributionSubLabel: "Bereich {code} · zum Teilplan",
		unitContributionNameOnlySubLabel: "Zum Teilplan",
		unallocatedUnitsLabel: "Übrige Bereiche (ohne Einzelaufteilung)",
		rowFallbackSubLabel: "Summe laut Nachtrag",
		rowFallbackWithUnitSubLabel: "Summe laut Nachtrag · aus: {unitName} ({code})",
		rowFallbackWithUnitNameOnlySubLabel: "Summe laut Nachtrag · aus: {unitName}",
		partialRemainderLabel: "Übrige Posten dieser Zeile (im Nachtrag nicht einzeln)",
		partialRemainderSubLabel: "rechnerischer Rest (Zeilensumme minus gerundete Posten aus dem Vorbericht)",
		partialRemainderWithUnitSubLabel:
			"rechnerischer Rest (Zeilensumme minus gerundete Posten aus dem Vorbericht) · aus: {unitName} ({code})",
		partialRemainderWithUnitNameOnlySubLabel:
			"rechnerischer Rest (Zeilensumme minus gerundete Posten aus dem Vorbericht) · aus: {unitName}",
		droppedOriginalRegionLabel: "Ursprüngliche Einzelposten für {kindName} ({year})",
		droppedOriginalCsvLabel: "Ursprüngliche Einzelposten als CSV herunterladen",
		provenanceSingle: "Aus: {unit} ({pages}).",
		provenanceMultiple: "Aus: {units} ({pages}).",
		unitDetailLink: "Zum Teilplan ({unit})",
		otherUnitsMoreNote:
			"Der gesamte Haushalt weist hier {wholeExact} aus – {diffExact} mehr als die aufgeführten Posten, weil weitere Bereiche diese Einnahmenart verbuchen.",
		otherUnitsDiffNote:
			"Der gesamte Haushalt weist hier {wholeExact} aus (Abweichung zu den aufgeführten Posten: {diffExact}).",
		otherUnitsGeneralNote:
			"Hinweis: Die Gesamtsumme dieser Einnahmenart kann größer sein als die aufgeführten Posten, wenn weitere Bereiche dieselbe Art verbuchen.",
		unitGapNote:
			"Hinweis zur Genauigkeit: Die aufgeführten Posten ergeben {accountsExact}; die gedruckte Summe in den genannten Bereichen beträgt {unitRowExact} (Abweichung: {gapExact}).",
		unreportedAccountsOne: "1 weiterer Posten ist in dieser Spalte nicht ausgewiesen.",
		unreportedAccountsMany: "{count} weitere Posten sind in dieser Spalte nicht ausgewiesen.",
		accountsOnlyNote:
			"Der veröffentlichte Jahresabschluss {year} nennt nur die Summen je Einnahmenart, keine einzelnen Posten. Die geplanten Posten stehen im Haushaltsplan:",
		accountsOnlyPlanLink: "Geplante Einnahmen {year} ansehen",
		accountsPlanDiffNote:
			"Die einzelnen Posten beruhen auf dem vorläufigen Ergebnis laut Haushaltsplan {sourcePlanYear} ({planExact}); der Jahresabschluss {year} weist für diese Einnahmenart {accountsExact} aus (Differenz: {diffExact}).",
		taxOverviewSourceNote:
			"Einzelne Posten für {year} laut Vorbericht des {ordinal} Nachtrags {sourcePlanYear} (Seite {page}), auf 1.000 € gerundet.",
		basisNoteAccountsOnly:
			"Die einzelnen Posten stammen aus dem Haushaltsplan; der veröffentlichte Jahresabschluss {year} schlüsselt nur nach Einnahmenarten auf.",
		basisNoteAccountsKindNoPlanSubpage:
			"Tatsächlich. Der Plan {year} hat für diese Art keine eigene Einzelkonten-Seite; den fortgeschriebenen Plan zeigt die Tabelle unten, die Plan-Übersicht aller Arten:",
		negativeAccountRingNote:
			"Der Ring zeigt die positiven Posten; negative Beträge (zum Beispiel Erstattungen) stehen in der Liste und sind in der Summe enthalten.",
		ringOrdinaryIncomeNote:
			"Darstellung und Anteile zeigen die laufenden Einnahmen (ordentliche Erträge) ohne Zinserträge und interne Verrechnungen.",
		itemsCourseHeading: "Entwicklung über die Jahre",
		itemsCourseLead:
			"Einzelne Posten über alle veröffentlichten Jahre hinweg (nicht preisbereinigt). Planjahre und Finanzplanungsjahre sind gekennzeichnet.",
		itemsCourseTableSummary: "Alle Jahre und Einzelposten als Tabelle anzeigen",
		itemsCourseTableCaption:
			"Einzelposten für „{kindName}“ nach Haushaltsjahr (genaue Beträge in Euro, nicht preisbereinigt).",
		itemsCourseTableRegionLabel: "Mehrjahrestabelle für {kindName}",
		itemsCourseCsvLabel: "Mehrjahresverlauf der Einzelposten als CSV herunterladen",
		levies: {
			sectionId: "kreis-und-land",
			interestSectionId: "zinsen",
			defaultMunicipality: "die Gemeinde",
			heading: "Was {municipality} an Kreis und Land abgibt",
			intro:
				"Aus den laufenden Einnahmen zahlt die Gemeinde Umlagen und Abgaben sowie Zinsen für Kredite. Der Anteil bezieht sich auf die Steuereinnahmen des Jahres ({taxesShort}).",
			introNoTaxes: "Aus den laufenden Einnahmen zahlt die Gemeinde Umlagen und Abgaben sowie Zinsen für Kredite.",
			transfersHeading: "Umlagen und Abgaben",
			interestHeading: "Zinsen für Kredite",
			tableRegionLabel: "Umlagen, Abgaben und Zinsen {year}",
			colPosition: "Position",
			colAmount: "Betrag",
			colTaxShare: "Anteil an Steuern",
			totalTransfers: "Summe Umlagen und Abgaben",
			totalInterest: "Summe Zinsen (gesamter Haushalt)",
			totalInterestFinanceOnly: "Summe Zinsen (allgemeine Finanzwirtschaft)",
			interestOtherUnitOne: "Übrige Zinsausgaben ({unitName})",
			interestOtherUnitsMany: "Übrige Zinsausgaben ({count} weitere Einheiten)",
			interestOtherUnitsGeneric: "Übrige Zinsausgaben (weitere Bereiche des Haushalts)",
			interestWholeNote:
				"Enthält die gesamten Zinsausgaben aller Einheiten im Haushalt ({wholeExact}), nicht nur der allgemeinen Finanzwirtschaft.",
			interestPartialOnlyNote:
				"Hinweis: Zeigt nur die Zinsausgaben der allgemeinen Finanzwirtschaft ({shownExact}); der gesamte Haushalt weist hier keinen abweichenden Gesamtwert aus.",
			districtLevyKeyFigure: "Kreisumlage {amount}",
			districtLevyKeyFigureLinkAria: "Kreisumlage {amount} – auf der Einnahmenseite ansehen",
			interestKeyFigure: "Zinsen {amount}",
			interestKeyFigureLinkAria: "Zinsen {amount} – auf der Einnahmenseite ansehen",
			sourcePrefix: "Quelle:",
			sourcePlanPrefix: "Quelle (Haushaltsplan {sourcePlanYear}, vorläufig):",
			provisionalPlanNote:
				"Diese Beträge stammen aus der vorläufigen Ergebnis-Spalte im Haushaltsplan {sourcePlanYear}, weil der veröffentlichte Jahresabschluss {year} keine einzelnen Posten nennt.",
			taxOverviewSourceNote:
				"Einzelne Abgaben für {year} laut Vorbericht des {ordinal} Nachtrags {sourcePlanYear} (Seite {page}), auf 1.000 € gerundet.",
			rowOnlyTransferLabel: "Umlagen (im Plan nur als Summe gedruckt)",
		},
	},
	accountsItems: {
		tableHeading: "Alle Posten im Jahresabschluss {year}",
		tableCaption: "Einzelne Posten für „{kindName}“ im Jahresabschluss {year} (ganze Euro).",
		tableRegionLabel: "Einzelne Posten für {kindName} im Jahresabschluss {year}",
		colAccount: "Konto",
		colLabel: "Bezeichnung",
		colActual: "Ergebnis {year}",
		colUpdatedPlan: "Fortgeschr. Plan {year}",
		colDiff: "Abweichung",
		colPage: "Seite",
		pagePrefix: "S. {page}",
		totalLabel: "Summe laut Jahresabschluss",
		explorerSumExactNoRounding: "Genau {exactAmount}; die Zeilen ergeben zusammen diesen Betrag.",
		explorerSumExactOnly: "Genau {exactAmount}.",
		roundingDiffSummary: "Rundungsdifferenz",
		truncatedInPlanRowNote: "im Plan an dieser Stelle abgeschnitten",
		truncatedInPlanNote: "Bezeichnungen mit „…“ sind im Plan an dieser Stelle abgeschnitten und werden nicht ergänzt.",
		roundingNoteActual:
			"Rundungsdifferenz in „{col}“: Durch Cent-Rundung weichen die Einzelposten um {diff} von der gedruckten Summe ab (Anteile sind gerundet).",
		roundingNotePlan:
			"Rundungsdifferenz in „{col}“: Durch Cent-Rundung weichen die Einzelposten um {diff} von der gedruckten Summe ab; „{actualCol}“ geht genau auf (Anteile sind gerundet).",
		roundingNoteBoth:
			"Rundungsdifferenz durch Cent-Rundung: „{actualCol}“ weicht um {actualDiff} ab, „{planCol}“ um {planDiff} (Anteile sind gerundet).",
		csvLabel: "Alle Posten als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
		csvColAccount: "Konto",
		csvColLabel: "Bezeichnung",
		csvColNote: "Hinweis",
		csvColActual: "Ergebnis {year} (EUR)",
		csvColUpdatedPlan: "Fortgeschrittener Plan {year} (EUR)",
		csvColDiff: "Abweichung (EUR)",
		csvColPage: "PDF-Seite",
	},
	accountsChart: {
		unnamedWithCode: "Konto {code} (im Plan ohne Namen)",
		unnamedPlain: "Konto (im Plan ohne Namen)",
		notes: {
			releaseSpecialGrants: "kein Geldfluss (Auflösung von Sonderposten aus Zuwendungen)",
			releaseSpecialContributions: "kein Geldfluss (Auflösung von Sonderposten aus Beiträgen)",
			internalRentIncome: "interne Verrechnung (Miete der Verwaltung an sich selbst, kein Geld von außen)",
			releaseSpecialOther: "kein Geldfluss (Auflösung von sonstigen Sonderposten)",
			writeUpAssets: "kein Geldfluss (Zuschreibung von Buchwerten)",
			releaseProvisions: "kein Geldfluss (Auflösung von Rückstellungen)",
			releaseAllowances: "kein Geldfluss (Auflösung von Wertberichtigungen)",
			capitalisedOwnWork: "kein Geldfluss (aktivierte Eigenleistungen)",
			inventoryChange: "kein Geldfluss (Bestandsveränderung)",
			internalGeneral: "interne Verrechnung innerhalb der Verwaltung",
			allocPensionProvisions: "kein Geldabfluss (Zuführung zu Pensionsrückstellungen)",
			allocMedicalProvisions: "kein Geldabfluss (Zuführung zu Beihilferückstellungen)",
			allocRetirementProvisions: "kein Geldabfluss (Zuführung zu Altersteilzeitrückstellungen)",
			internalRentExpense: "interne Verrechnung (Miete der Verwaltung an sich selbst, kein Geldabfluss nach außen)",
			assetValueAdjustment: "kein Geldabfluss (Wertveränderung von Vermögensgegenständen)",
			allocProvisions: "kein Geldabfluss (Zuführung zu Rückstellungen)",
			allocSpecialItems: "kein Geldabfluss (Zuführung zu Sonderposten)",
			depreciation: "kein Geldabfluss (bilanzielle Abschreibung)",
		},
		reasonLabels: {
			releaseSpecialGrants: "Auflösung von Sonderposten",
			releaseSpecialContributions: "Auflösung von Sonderposten",
			internalRentIncome: "interne Miete",
			releaseSpecialOther: "Auflösung von Sonderposten",
			writeUpAssets: "Zuschreibungen",
			releaseProvisions: "Auflösung von Rückstellungen",
			releaseAllowances: "Auflösung von Wertberichtigungen",
			capitalisedOwnWork: "aktivierte Eigenleistungen",
			inventoryChange: "Bestandsveränderungen",
			internalGeneral: "interne Verrechnung",
			allocPensionProvisions: "Zuführung zu Rückstellungen",
			allocMedicalProvisions: "Zuführung zu Rückstellungen",
			allocRetirementProvisions: "Zuführung zu Rückstellungen",
			internalRentExpense: "interne Miete",
			assetValueAdjustment: "Wertveränderungen",
			allocProvisions: "Zuführung zu Rückstellungen",
			allocSpecialItems: "Zuführung zu Sonderposten",
			depreciation: "Abschreibungen",
		},
		dominance: {
			internalIncome: "Davon {amount} interne Verrechnung (Miete der Verwaltung an sich selbst – kein Geld von außen).",
			internalExpenses:
				"Davon {amount} interne Verrechnung (Miete der Verwaltung an sich selbst – kein Geldabfluss nach außen).",
			nonCashIncomeAll: "Kein Geldfluss: reine Buchungsposten ({reasons}).",
			nonCashIncomePart: "Davon {amount} ohne Geldfluss ({reasons}).",
			nonCashExpensesAll: "Kein Geldabfluss: reine Buchungsposten ({reasons}).",
			nonCashExpensesPart: "Davon {amount} ohne Geldabfluss ({reasons}).",
			mixedIncome: "Davon {amount} interne Verrechnungen und Buchungsposten ohne Geldfluss.",
			mixedExpenses: "Davon {amount} interne Verrechnungen und Buchungsposten ohne Geldabfluss.",
			reasonAnd: " und ",
		},
	},
	expenseKind: {
		breadcrumb: "Ausgaben",
		eyebrow: "Ausgabenart · Jahresabschluss",
		kindFallbackLabel: "Ausgabenart {row}",
		metaTitleQualifier: ", Ausgaben – Ergebnis {year}",
		metaDescription: "{kindName} im Jahresabschluss {year} von {municipality}: Ausgaben im Einzelnen ({amount}).",
		heading: "Woraus bestanden {year} die Ausgaben für „{kindName}“?",
		ringHeading: "Ausgaben im Einzelnen: {kindName}",
		ringParentLabel: "Ausgaben {year}",
		ringParentShortLabel: "Ausgaben",
		outerRingNote: ": {share} der laufenden Ausgaben (äußerer Ring, hervorgehoben).",
		negativeAccountRingNote:
			"Der Ring zeigt die positiven Posten; negative Beträge (zum Beispiel Erstattungen oder Korrekturen) stehen in der Tabelle und sind in der Summe enthalten.",
		itemsCourseHeading: "Entwicklung über die Jahre",
		itemsCourseLead: "Einzelne Posten aus den veröffentlichten Jahresabschlüssen (nicht preisbereinigt).",
		itemsCourseTableSummary: "Alle Jahre und Posten als Tabelle anzeigen",
		itemsCourseTableCaption:
			"Einzelne Posten für „{kindName}“ nach Haushaltsjahr (genaue Beträge in Euro, nicht preisbereinigt).",
		itemsCourseTableRegionLabel: "Mehrjahrestabelle für {kindName}",
		itemsCourseCsvLabel: "Mehrjahresverlauf der Posten als CSV herunterladen",
	},
	accountsKinds: {
		sectionId: "jahresabschluss-arten",
		heading: "Einnahmen und Ausgaben nach Art (Jahresabschluss {year})",
		intro:
			"Der Jahresabschluss {year} weist die laufenden Einnahmen, die laufenden Ausgaben und das Finanzergebnis des gesamten Haushalts nach Arten aus.",
		planIntro:
			"Der Haushaltsplan {year} weist die laufenden Einnahmen, die laufenden Ausgaben und das Finanzergebnis des gesamten Haushalts nach Arten aus; interne Verrechnungen stehen in der Überleitung unten.",
		sourcePrefix: "Quelle:",
		regionLabel: "Tabelle der Einnahmen und Ausgaben nach Art aus dem Jahresabschluss {year}",
		planRegionLabel: "Tabelle der Einnahmen und Ausgaben nach Art aus dem Haushaltsplan {year}",
		caption: "Ergebnisrechnung {year} nach Art (Beträge in Euro, auf ganze Euro gerundet).",
		planCaption: "Ergebnisplan {year} nach Art (Beträge in Euro, ganze Euro).",
		colRow: "Zeile",
		colLabel: "Bezeichnung",
		colAmount: "Ergebnis {year}",
		planColAmount: "Betrag {year}",
		groupIncome: "Laufende Einnahmen",
		groupExpenses: "Laufende Ausgaben",
		groupFinancial: "Finanzergebnis (Zinsen)",
		totalIncome: "Summe laufende Einnahmen",
		totalExpenses: "Summe laufende Ausgaben",
		totalResult: "Jahresergebnis",
		planTotalResult: "Gesamtergebnis",
		planTotalBeforeInternal: "Ergebnis vor internen Verrechnungen",
		roundingNote:
			"Rundungsdifferenz: Die auf ganze Euro gerundeten Einzelzeilen weichen um {diff} von den abgedruckten Gesamtsummen ab.",
		csvLabel: "Diese Tabelle als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
		csvColGroup: "Block",
		csvColRow: "Zeile",
		csvColLabel: "Bezeichnung",
		csvColAmount: "Betrag (EUR)",
	},
	trend: {
		metaTitleRoot: "Haushalt über die Jahre",
		metaTitleNodeQualifier: ", {nodeId} – über die Jahre",
		metaDescription:
			"Ausgaben für {nodeName} von {municipality} über alle veröffentlichten Haushaltsjahre: tatsächliche Ergebnisse und geplante Ansätze.",
		metaDescriptionProvisional:
			"Ausgaben für {nodeName} von {municipality} über alle veröffentlichten Haushaltsjahre: vorläufige Ergebnisse und geplante Ansätze.",
		metaDescriptionMixed:
			"Ausgaben für {nodeName} von {municipality} über alle veröffentlichten Haushaltsjahre: Ergebnisse und geplante Ansätze.",
		metaDescriptionNode:
			"Ausgaben für {nodeName} ({nodeId}) von {municipality} über alle veröffentlichten Haushaltsjahre: tatsächliche Ergebnisse und geplante Ansätze.",
		metaDescriptionNodeProvisional:
			"Ausgaben für {nodeName} ({nodeId}) von {municipality} über alle veröffentlichten Haushaltsjahre: vorläufige Ergebnisse und geplante Ansätze.",
		metaDescriptionNodeMixed:
			"Ausgaben für {nodeName} ({nodeId}) von {municipality} über alle veröffentlichten Haushaltsjahre: Ergebnisse und geplante Ansätze.",
		breadcrumbRoot: "Über die Jahre",
		headingRoot: "Über die Jahre: Wie entwickelt sich der Haushalt von {municipality}?",
		headingNode: "Wie haben sich die Ausgaben für „{nodeName}“ entwickelt?",
		unifiedLeadTemplate: "{items} über die Jahre auf einer Seite.",
		unifiedLeadJoinLast: " sowie ",
		unifiedLeadJoinPair: " und ",
		unifiedLeadResult: "Ergebnis",
		unifiedLeadDebt: "Schulden",
		unifiedLeadCash: "Kassenbestand",
		unifiedLeadReserves: "Rücklagen",
		unifiedLeadTaxesBoth: "Steuern und Steuersätze",
		unifiedLeadTaxesOnly: "Steuern",
		unifiedLeadTaxRatesOnly: "Steuersätze",
		unifiedLeadDistrictState: "Kreis und Land",
		unifiedLeadTasks: "die einzelnen Aufgaben",
		unifiedLeadBudgetOnly:
			"Einnahmen, Ausgaben, Ergebnis und die einzelnen Aufgaben über alle veröffentlichten Haushaltsjahre.",
		unifiedLeadBudgetOnlyWithCash:
			"Einnahmen, Ausgaben, Ergebnis, Kassenbestand und die einzelnen Aufgaben über alle veröffentlichten Haushaltsjahre.",
		unifiedLeadBudgetOnlyWithCashAndReserves:
			"Einnahmen, Ausgaben, Ergebnis, Kassenbestand, Rücklagen und die einzelnen Aufgaben über alle veröffentlichten Haushaltsjahre.",
		jumpResult: "Haushaltsergebnis",
		jumpCash: "Kasse",
		jumpReserves: "Rücklagen",
		jumpTaxesCombined: "Steuern & Steuersätze",
		jumpTasks: "Aufgaben",
		taxesJumpLinkLabel: "Steuern über die Jahre",
		districtJumpLinkLabel: "Kreis und Land über die Jahre",
		resultHeading: "Wurde mehr ausgegeben als eingenommen?",
		resultActualSurplus: "Nein: {year} nahm die Gemeinde {amount} mehr ein, als sie ausgab.",
		resultActualSurplusProvisional:
			"Nein: {year} nahm die Gemeinde laut vorläufigem Ergebnis {amount} mehr ein, als sie ausgab.",
		resultActualDeficit: "Ja: {year} gab die Gemeinde {amount} mehr aus, als sie einnahm.",
		resultActualDeficitProvisional:
			"Ja: {year} gab die Gemeinde laut vorläufigem Ergebnis {amount} mehr aus, als sie einnahm.",
		resultActualZero: "Nein: {year} hielten sich Einnahmen und Ausgaben die Waage ({amount}).",
		resultActualZeroProvisional:
			"Nein: {year} hielten sich Einnahmen und Ausgaben laut vorläufigem Ergebnis die Waage ({amount}).",
		resultPlanFollowSurplus: "Für {year} plant sie mit {amount} mehr Einnahmen als Ausgaben.",
		resultPlanFollowDeficit: "Für {year} plant sie mit {amount} mehr Ausgaben als Einnahmen.",
		resultPlanFollowZero: "Für {year} plant sie einen ausgeglichenen Haushalt ({amount}).",
		resultPlanOnlySurplus: "Nein: Für {year} plant die Gemeinde mit {amount} mehr Einnahmen als Ausgaben.",
		resultPlanOnlyDeficit: "Ja: Für {year} plant die Gemeinde mit {amount} mehr Ausgaben als Einnahmen.",
		resultPlanOnlyZero: "Nein: Für {year} plant die Gemeinde einen ausgeglichenen Haushalt ({amount}).",
		resultTableSummary: "Als Tabelle anzeigen: Einnahmen, Ausgaben und Ergebnis nach Jahren",
		taxesCombinedHeading: "Wie viel bringen die Steuern ein – und wie hoch sind die Steuersätze?",
		tasksHeading: "Wie haben sich die einzelnen Aufgaben entwickelt?",
		tasksSentenceBoth:
			"Der größte Posten im Plan {planYear} ist {topName}: {planAmount}. {actualYear} waren es {actualAmount} ({actualStatus}).",
		tasksSentencePlanOnly: "Der größte Posten im Plan {planYear} ist {topName}: {planAmount}.",
		tasksSentenceActualOnly: "Für {topName} gab die Gemeinde {actualYear} {actualAmount} aus ({actualStatus}).",
		tasksSentenceFallback: "Jeder Aufgabenbereich öffnet seinen eigenen Verlauf über die Jahre.",
		tasksTableSummary: "Als Tabelle anzeigen: Aufgabenbereiche über die Jahre",
		tasksTableCaption:
			"Ausgaben der Aufgabenbereiche im neuesten Ergebnis und im neuesten Plan mit Jahr und Link zum eigenen Verlauf (nicht preisbereinigt).",
		tasksTableRegionLabel: "Tabelle der Aufgabenbereiche über die Jahre",
		tasksColArea: "Aufgabenbereich",
		tasksCsvLabel: "Aufgabenbereiche als CSV herunterladen",
		tasksCsvColActualYear: "Ergebnisjahr",
		tasksCsvColActualEur: "Ausgaben im Ergebnisjahr (EUR)",
		tasksCsvColActualStatus: "Stand des Ergebnisses",
		tasksCsvColActualHeldBack: "Ergebnis zurückgehalten",
		tasksCsvColPlannedYear: "Planjahr",
		tasksCsvColPlannedEur: "Geplante Ausgaben (EUR)",
		tasksCsvColPlannedHeldBack: "Geplant zurückgehalten",
		tasksCsvYes: "ja",
		tasksCsvNo: "nein",
		investmentsHeadingQuestion: "Wie viel wurde investiert – und welche Kredite aufgenommen?",
		investmentsSentenceBoth:
			"Für {year} ({status}) sind {outAmount} für Investitionen und {borrowAmount} neue Kredite ausgewiesen.",
		investmentsSentenceOutOnly: "Für {year} ({status}) sind {outAmount} für Investitionen ausgewiesen.",
		sectionSourcePrefix: "Quelle:",
		sectionSourceStatsAppendix: "Alle Reihen, Dateien und Lizenzen:",
		sourcePlansRun: "Haushaltspläne {firstYear} bis {lastYear}",
		sourcePlanSingle: "Haushaltsplan {year}",
		sourceAccountsRun: "Jahresabschlüsse {firstYear} bis {lastYear}",
		sourceAccountsSingle: "Jahresabschluss {year}",
		sourceSupplementSingle: "mit {supplement}",
		sourceSupplementYear: "{year} mit {supplement}",
		leadBoth:
			"Ausgegeben hat die Gemeinde {actualYear} tatsächlich {actualAmount}; für {planYear} sind {planAmount} Ausgaben geplant.",
		leadBothProvisional:
			"Ausgegeben hat die Gemeinde {actualYear} {actualAmount} (vorläufiges Ergebnis); für {planYear} sind {planAmount} Ausgaben geplant.",
		statsLinkIntro: "Schulden und Steuersätze über längere Zeiträume:",
		leadActualOnly:
			"Ausgegeben hat die Gemeinde {actualYear} tatsächlich {actualAmount}. Für diese Ebene liegt in dieser Veröffentlichung kein Plan vor.",
		leadActualOnlyProvisional:
			"Ausgegeben hat die Gemeinde {actualYear} {actualAmount} (vorläufiges Ergebnis). Für diese Ebene liegt in dieser Veröffentlichung kein Plan vor.",
		leadPlanOnly:
			"Für {planYear} sind {planAmount} Ausgaben geplant. Für diese Ebene liegt in dieser Veröffentlichung noch kein Ergebnis vor.",
		leadPerCapitaBoth: "Das sind {actualPerCapita} für {actualYear} und {planPerCapita} für {planYear}.",
		leadPerCapitaOne: "Das sind {perCapita} für {year}.",
		chartCaptionTitle: "Ausgaben über alle Jahre (nicht preisbereinigt)",
		chartCaptionWithResult: "Einnahmen, Ausgaben und Ergebnis über alle Jahre (nicht preisbereinigt)",
		chartPanelIncomeExpenses: "Einnahmen und Ausgaben",
		chartPanelResult: "Ergebnis (Überschuss / Fehlbetrag)",
		chartLegendIncome: "Einnahmen",
		chartLegendExpenses: "Ausgaben",
		chartLegendSurplus: "Überschuss",
		chartLegendDeficit: "Fehlbetrag",
		chartPointIncome: "Einnahmen {amount}",
		chartPointResult: "Ergebnis {amount}",
		tableCaption:
			"Ausgaben von {nodeName} je Haushaltsjahr: tatsächliche Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Haushaltspläne (nicht preisbereinigt).",
		tableCaptionProvisional:
			"Ausgaben von {nodeName} je Haushaltsjahr: vorläufige Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Haushaltspläne (nicht preisbereinigt).",
		tableCaptionMixed:
			"Ausgaben von {nodeName} je Haushaltsjahr: Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Dokumente (nicht preisbereinigt).",
		tableCaptionRootWithResult:
			"Einnahmen, Ausgaben und Ergebnis von {nodeName} je Haushaltsjahr: tatsächliche Ergebnisse, geplante Ansätze, Finanzplanung und gelesene Dokumente (nicht preisbereinigt).",
		tableCaptionRootWithResultProvisional:
			"Einnahmen, Ausgaben und Ergebnis von {nodeName} je Haushaltsjahr: vorläufige Ergebnisse, geplante Ansätze, Finanzplanung und gelesene Dokumente (nicht preisbereinigt).",
		tableCaptionRootWithResultMixed:
			"Einnahmen, Ausgaben und Ergebnis von {nodeName} je Haushaltsjahr: Ergebnisse, geplante Ansätze, Finanzplanung und gelesene Dokumente (nicht preisbereinigt).",
		tableRegionLabel: "Tabelle der Haushaltsjahre für {nodeName}",
		tableColIncome: "Einnahmen",
		tableColResult: "Ergebnis",
		csvColIncome: "Einnahmen (EUR)",
		csvColResult: "Ergebnis (EUR)",
		deficitGrowing:
			"Das geplante Defizit wächst von {firstYear} bis {lastYear}: {sequence} (Finanzplanung – noch nicht beschlossen).",
		deficitTurningNegative:
			"Das geplante Ergebnis kippt von {firstYear} bis {lastYear} ins Minus: {sequence} (Finanzplanung – noch nicht beschlossen).",
		deficitShrinking:
			"Das geplante Defizit schrumpft von {firstYear} bis {lastYear}: {sequence} (Finanzplanung – noch nicht beschlossen).",
		deficitUnchanged:
			"Das geplante Defizit bleibt von {firstYear} bis {lastYear} unverändert: {sequence} (Finanzplanung – noch nicht beschlossen).",
		surplusGrowing:
			"Der geplante Überschuss wächst von {firstYear} bis {lastYear}: {sequence} (Finanzplanung – noch nicht beschlossen).",
		surplusShrinking:
			"Der geplante Überschuss sinkt von {firstYear} bis {lastYear}: {sequence} (Finanzplanung – noch nicht beschlossen).",
		surplusUnchanged:
			"Der geplante Überschuss bleibt von {firstYear} bis {lastYear} unverändert: {sequence} (Finanzplanung – noch nicht beschlossen).",
		resultBalanced:
			"Das geplante Ergebnis bleibt von {firstYear} bis {lastYear} ausgeglichen: {sequence} (Finanzplanung – noch nicht beschlossen).",
		resultTrajectory:
			"Geplantes Ergebnis von {firstYear} bis {lastYear}: {sequence} (Finanzplanung – noch nicht beschlossen).",
		partsHeading: "Die Teile über die Jahre",
		partsUnitsNote:
			"Die einzelnen Einheiten dieser Produktgruppe sind über Haushaltspläne hinweg noch nicht verknüpft und haben daher keine eigenen Verlaufsseiten.",
		partActualLabel: "{year} tatsächlich",
		partProvisionalLabel: "{year} vorläufiges Ergebnis",
		partPlannedLabel: "{year} geplant",
		partLinkLabel: "Verlauf ansehen",
		sparkPointActual: "{year} tatsächlich {amount}",
		sparkPointProvisional: "{year} vorläufiges Ergebnis {amount}",
		sparkPointPlanned: "{year} geplant {amount}",
		sparkMissing: "{year} {notReported}",
		sparkAlt: "Verlauf der letzten Jahre (nicht preisbereinigt): {points}.",
		planningRowTag: "Finanzplanung – noch nicht beschlossen",
		tableColPlanning: "Finanzplanung",
		csvColPlanning: "Finanzplanung (EUR)",
		newestYearZeroHeldBackOne:
			"Für {year} stehen hier 0 €, weil aus dem Haushaltsplan {planYear} 1 zugehörige Tabelle zurückgehalten wurde.",
		newestYearZeroHeldBackMany:
			"Für {year} stehen hier 0 €, weil aus dem Haushaltsplan {planYear} {count} zugehörige Tabellen zurückgehalten wurden.",
		newestYearZeroRefile:
			"Für {year} weist der Haushaltsplan {planYear} hier 0 € aus; eine zugehörige Tabelle stand unter falscher Überschrift und wird unter „{target}“ gezeigt.",
		newestYearZeroPrinted: "Für {year} ergibt der Haushaltsplan {planYear} hier 0 €.",
		newestYearMissingHeldBack:
			"Für {year} ist dieser Eintrag nicht ausgewiesen, weil die zugehörige Tabelle aus dem Haushaltsplan {planYear} zurückgehalten wurde.",
		newestYearMissingUnreported: "Für {year} weist der Haushaltsplan {planYear} hier keinen Betrag aus.",
		newestYearMissingFrom:
			"Für die Jahre ab {fromYear} liegen hier keine Angaben vor (zuletzt ausgewiesen: {lastYear}).",
		newestYearMissingInPlan:
			"Im Haushaltsplan {planYear} kommt diese Einordnung nicht vor, daher ist {year} nicht ausgewiesen.",
	},
	directory: {
		prompt: "Etwas Bestimmtes suchen?",
		linkLabel: "Aufgaben A–Z",
		breadcrumb: "Aufgaben A–Z",
		eyebrow: "Namensverzeichnis {year}",
		metaTitle: "Aufgaben A–Z – {basis} {year}",
		metaDescription:
			"Alle Aufgabenbereiche, Produktgruppen, Zuständigkeiten und Einheiten im Haushalt {year} von {municipality} von A bis Z.",
		heading: "Aufgaben A–Z",
		subtitle: "Haushalt {year}",
		skipAlpha: "Buchstaben überspringen",
		lead: "{count} Einträge im Haushalt {year} ({status}), alphabetisch nach Name geordnet.",
		searchLandmarkLabel: "Suche im Verzeichnis",
		searchLabel: "Suchen im Verzeichnis",
		searchPlaceholder: "z. B. Feuerwehr, Kita, Schwimmbad",
		searchHint: "Filtert nach Name, Produktschlüssel und Alltagswörtern.",
		searchClear: "Suche leeren",
		askAiBesidePrompt: "Lieber fragen?",
		searchEmptyAskPrefix: "Nichts gefunden? Weiter zu:",
		questionsHeading: "Häufige Fragen",
		questionsKind: "Häufige Frage",
		hintsHeading: "Antworten und Hinweise",
		hintsKind: "Hinweis",
		pageKind: "Seite im Haushalt",
		shortcuts: {
			taxesTitle: "Steuern {year}",
			taxesTerms: [
				"Steuern",
				"Steuer",
				"Grundsteuer",
				"Gewerbesteuer",
				"Hundesteuer",
				"Vergnügungssteuer",
				"Spielgerätesteuer",
				"Zweitwohnungssteuer",
			],
			taxesDesc: "Alle Steuereinnahmen {year} ({basis}) auf der Einnahmenseite.",
			investmentsTitle: "Investitionen und Kredite {year}",
			investmentsTerms: [
				"Investitionen",
				"Investition",
				"Bauen",
				"Bauprojekte",
				"Baumaßnahmen",
				"Neubau",
				"Kreditaufnahme",
			],
			investmentsDesc: "Investitionen, Fördermittel und Kredite im Finanzplan {year} ({basis}).",
			supplementTitle: "Nachtragshaushalt {year}",
			supplementTerms: ["Nachtrag", "Nachtragshaushalt", "Nachtragsplan", "Änderungshaushalt"],
			supplementDescActive: "Änderungen gegenüber dem ursprünglichen Haushaltsplan {year}.",
			supplementDescNone: "Für {year} enthält diese Veröffentlichung keinen Nachtragshaushalt.",
			resultTitle: "Einnahmen, Ausgaben und Ergebnis {year} (Überschuss / Fehlbetrag)",
			resultTerms: ["Überschuss", "Fehlbetrag", "Defizit", "Ergebnis", "Jahresergebnis", "Saldo"],
			resultDesc: "Gesamteinnahmen, Gesamtausgaben und Jahresergebnis {year} ({basis}) auf der Jahresseite.",
			deviationTitle: "Plan gegen Ergebnis (Abweichung über die Jahre)",
			deviationTerms: [
				"Abweichung",
				"Abweichungen",
				"Planabweichung",
				"Plan gegen Ergebnis",
				"Planvergleich",
				"Soll-Ist",
				"Mehr ausgegeben",
				"Weniger ausgegeben",
			],
			deviationDesc: "Vergleich von geplanten Ansätzen und tatsächlichen Ergebnissen über alle Jahre.",
			deviationDescProvisional: "Vergleich von geplanten Ansätzen und vorläufigen Ergebnissen über alle Jahre.",
			deviationDescMixed: "Vergleich von geplanten Ansätzen und Ergebnissen über alle Jahre.",
		},
		searchStatusAll: "Alle {count} Einträge angezeigt.",
		searchStatusNone: "Keine Treffer für „{query}“.",
		searchStatusOne: "1 Treffer für „{query}“.",
		searchStatusMany: "{count} Treffer für „{query}“.",
		searchStatusWithTopicsOne: "{count} Treffer für „{query}“ (davon 1 Thema).",
		searchStatusWithTopicsMany: "{count} Treffer für „{query}“ (davon {topics} Themen).",
		topicsHeading: "Themen (gebündelte Aufgaben)",
		topicsKind: "Thema",
		topicsPartsOne: "1 Bereich im Plan",
		topicsPartsMany: "{count} Bereiche im Plan",
		buildingTag: "Gebäude",
		movedBadge: "umgezogen",
		movedToNamed: "umgezogen → {target} ({key})",
		movedToKey: "umgezogen → {key}",
		alphaNavLabel: "Sprungmarken von A bis Z",
		alphaJumpTo: "Zu Buchstabe {letter} springen",
		alphaGroupOther: "0–9",
		areaLegendLabel: "Farben der Aufgabenbereiche",
		areaLegendDepartment: "Nach Zuständigkeit",
		areaLegendUnassigned: "Im Plan ohne Zuordnung",
		listCountOne: "1 Eintrag",
		listCountMany: "{count} Einträge",
		backToTop: "Nach oben",
	},
	topics: {
		eyebrow: "Thema · {year}",
		metaTitleQualifier: ", Thema – {basis} {year}",
		metaDescription:
			"Thema {topicName} ({basis} {year}) im Haushalt von {municipality}: Summe der zugehörigen Aufgaben, Anteile und Verlauf über die Jahre.",
		headingPlanned: "Was plant {municipality} {year} für „{topicName}“?",
		headingActual: "Wie viel gab {municipality} {year} für „{topicName}“ aus?",
		headingIncomePlanned: "Wie viel erwartet {municipality} {year} durch „{topicName}“?",
		headingIncomeActual: "Wie viel nahm {municipality} {year} durch „{topicName}“ ein?",
		headingInterestPlanned: "Wie viel Zinsen plant {municipality} {year} für Kredite ein?",
		headingInterestActual: "Wie viel Zinsen zahlte {municipality} {year} für Kredite?",
		partsHeading: "Woraus besteht das Thema „{topicName}“?",
		itemsPartsHeading: "Die einzelnen Posten in „{topicName}“",
		interestUnitsHeading: "Welche Bereiche zahlen {year} Zinsen?",
		ringCentreLabel: {
			actual: "Thema {year} (tatsächlich)",
			planned: "Thema {year} (geplant)",
		} satisfies Record<FigureMode, string>,
		ringCentreLabelProvisional: "Thema {year} (vorläufiges Ergebnis)",
		ringCentreIncomeLabel: {
			actual: "Einnahmen {year} (tatsächlich)",
			planned: "Einnahmen {year} (geplant)",
		} satisfies Record<FigureMode, string>,
		ringCentreIncomeLabelProvisional: "Einnahmen {year} (vorläufiges Ergebnis)",
		ringCentreInterestLabel: {
			actual: "Zinsausgaben {year} (tatsächlich)",
			planned: "Zinsausgaben {year} (geplant)",
		} satisfies Record<FigureMode, string>,
		ringCentreInterestLabelProvisional: "Zinsausgaben {year} (vorläufiges Ergebnis)",
		explainer:
			"Dieses Thema bündelt zusammengehörige Aufgaben und Gebäude aus dem Haushaltsplan zu einer Alltagssumme (laufende Ausgaben ohne interne Verrechnungen). Jeder Eintrag führt direkt zum Teilplan.",
		explainerIncome:
			"Dieses Thema bündelt zusammengehörige Einnahmequellen aus dem Haushaltsplan zu einer Alltagssumme (laufende Einnahmen ohne interne Verrechnungen). Jeder Eintrag führt direkt zum Teilplan.",
		explainerItemsExpenses:
			"Dieses Thema listet die einzelnen Umlage-Posten aus den laufenden Ausgaben des Haushaltsplans einzeln mit Betrag und Anteil.",
		explainerItemsIncome:
			"Dieses Thema zeigt die wichtigsten einzelnen Steuern und Zuweisungen mit Betrag und Anteil; die übrigen Einnahmeposten dieses Bereichs sind unter „Sonstige“ zusammengefasst.",
		explainerRowFallbackExpenses:
			"Der Nachtragshaushalt nennt für diesen Bereich nur noch die Summe der Zeile, keine einzelnen Posten. Ring und Liste zeigen diese gültige Summe; die ursprünglichen Einzelposten stehen in der Tabelle darunter.",
		explainerRowFallbackIncome:
			"Der Nachtragshaushalt nennt für diesen Bereich nur noch die Summen je Zeile, keine einzelnen Posten. Ring und Liste zeigen diese gültigen Summen; die ursprünglichen Einzelposten stehen in der Tabelle darunter.",
		rowFallbackSubLabel: "Summe laut Nachtrag",
		droppedOriginalHeading: "Ursprünglicher Plan, einzeln; der Nachtrag nennt nur noch die Summen",
		droppedOriginalPartialHeading: "Ursprünglicher Plan, einzeln (im Nachtrag nicht mehr einzeln ausgewiesen)",
		droppedOriginalRegionLabel: "Ursprüngliche Einzelposten für {topicName} ({year})",
		droppedOriginalColItem: "Posten",
		droppedOriginalColNumber: "Nr.",
		droppedOriginalColAmount: "Ursprünglicher Plan {year}",
		droppedOriginalTotalLabel: "Summe (ursprünglicher Plan)",
		droppedOriginalCsvLabel: "Ursprüngliche Einzelposten als CSV herunterladen",
		droppedOriginalCsvColAmount: "Ursprünglicher Plan {year} (EUR)",
		partialDroppedLead:
			"Der {ordinal} Nachtragshaushalt {year} weist die Posten von „{topicName}“ nicht mehr einzeln aus, sondern nur als Teil einer größeren Summe. Für {year} lässt sich daher kein aktueller Betrag angeben; unten stehen die ursprünglichen Einzelbeträge aus dem Haushaltsplan {year}.",
		partialDroppedNoFigure: "Im Nachtrag nicht mehr einzeln ausgewiesen",
		missingYearSupplementDropped:
			"Im {ordinal} Nachtragshaushalt {planYear} nicht mehr einzeln ausgewiesen (nur Teil einer Gesamtsumme).",
		missingYearItemsUnreported: "Die einzelnen Posten sind für {year} im Plan nicht ausgewiesen.",
		itemsUnreportedNote: "Für {year} weist der Plan die einzelnen Posten dieses Themas nicht aus.",
		dirRowsOne: "1 Summe im Plan",
		dirRowsMany: "{count} Summen im Plan",
		dirPartialDropped: "im Nachtrag nicht einzeln",
		dirUnreported: "Einzelposten nicht ausgewiesen",
		explainerInterest:
			"Gezeigt werden die Zinsausgaben aller Bereiche, vor allem für Kredite (im Plan „Zinsen und sonstige Finanzaufwendungen“). Daneben stehen die Zinserträge; dazu zählen auch Gewinnanteile (im Plan „Finanzerträge“).",
		interestPaidLabel: "Zinsausgaben (brutto) · {year}, {basis}",
		interestIncomeLabel: "Zinserträge (Einnahmen) · {year}, {basis}",
		interestNetLabel: "Zinsen netto (Finanzergebnis) · {year}, {basis}",
		interestNetSentence:
			"Die Startseite zeigt den Nettobetrag {netShort} (genau {netExact}): {receivedExact} Zinserträge abzüglich {paidExact} Zinsausgaben.",
		leviesLinkLabel: "Alle Umlagen, Abgaben und Zinsen {year} im Überblick (Kreis und Land)",
		taxesDetailLinkLabel: "Alle einzelnen Steuerposten {year} auf der Einnahmenseite ansehen",
		ownIncomeLabel: "Eigene Einnahmen · {year}, {basis}",
		subsidyLabel: "Zuschuss der Gemeinde · {year}, {basis}",
		subsidyWordFunds: "aus allgemeinen Mitteln",
		subsidyWordBalanced: "ausgeglichen",
		subsidyWordSurplus: "Überschuss",
		subsidySentenceCovered:
			"Eigene Einnahmen, etwa Gebühren oder Zuweisungen von Land und Kreis, decken {share} der laufenden Ausgaben. Den Rest, {subsidyShort}, trägt die Gemeinde aus allgemeinen Mitteln: Das ist der Zuschuss (ohne interne Verrechnungen).",
		subsidySentenceNone:
			"Dieses Thema hat {year} keine eigenen Einnahmen; die laufenden Ausgaben von {expensesShort} trägt die Gemeinde vollständig aus allgemeinen Mitteln (ohne interne Verrechnungen).",
		subsidySentenceSurplus:
			"Die eigenen Einnahmen ({incomeShort}) übersteigen die laufenden Ausgaben ({expensesShort}) um {surplusShort} (ohne interne Verrechnungen).",
		subsidySentenceBalanced:
			"Eigene Einnahmen und laufende Ausgaben gleichen sich {year} genau aus (Zuschuss: 0 €, ohne interne Verrechnungen).",
		otherItemsLabel: "Sonstige",
		taxOverviewSourceNote:
			"Einzelne Steuern und Abgaben für {year} laut Vorbericht des {ordinal} Nachtrags {sourcePlanYear} (Seite {page}), auf 1.000 € gerundet.",
		otherItemsSubLabelOne: "1 weiterer Posten",
		otherItemsSubLabelMany: "{count} weitere Posten",
		otherItemsSubLabelOneWithRemainder: "rechnerischer Rest (im Nachtrag nicht einzeln)",
		otherItemsSubLabelManyWithRemainder: "{count} weitere Posten (inkl. rechnerischem Rest)",
		partCodePrefix: "Schlüssel {code}",
		dirItemsOne: "1 Posten im Plan",
		dirItemsMany: "{count} Posten im Plan",
		itemsCourseHeading: "Verlauf der einzelnen Posten über die Jahre",
		itemsCourseLead:
			"Jeder Posten über alle veröffentlichten Jahre (nicht preisbereinigt). Tatsächliche Ergebnisse, geplante Ansätze und Finanzplanung sind jeweils getrennt gekennzeichnet.",
		itemsCourseTableSummary: "Als Tabelle anzeigen: einzelne Posten je Jahr",
		itemsCourseTableCaption:
			"Einzelne Posten für „{topicName}“ nach Haushaltsjahr (genaue Beträge in Euro, nicht preisbereinigt).",
		itemsCourseRoundedCaptionSuffix: " Ausnahme: {years} aus dem Vorbericht auf {precision} gerundet.",
		itemsCourseRoundedShort: "gerundet",
		itemsCourseTableRegionLabel: "Mehrjahrestabelle der einzelnen Posten für {topicName}",
		itemsCourseCsvLabel: "Einzelposten über die Jahre als CSV herunterladen",
		itemsColPosition: "Posten",
		itemsColAccount: "Konto",
		itemsBasisActualShort: "Ist",
		itemsBasisProvisionalShort: "vorl.",
		itemsBasisPlanShort: "Plan",
		itemsBasisPlanningShort: "Planung",
		itemsBasisOriginalShort: "urspr. Plan",
		itemsBasisActual: "tatsächlich",
		itemsBasisProvisional: "vorl. Ergebnis",
		itemsBasisPlan: "geplant",
		itemsBasisPlanning: "Finanzplanung",
		itemsBasisOriginal: "ursprünglicher Plan",
		itemsSparkAlt: "Verlauf von {label} (nicht preisbereinigt): {points}.",
		itemsSparkAltOriginalSuffix: "Nicht im gültigen Verlauf: {points}.",
		itemsPointActual: "{year} (tatsächlich) {amount}",
		itemsPointPlan: "{year} (geplant) {amount}",
		itemsPointPlanning: "{year} (Finanzplanung) {amount}",
		itemsPointOriginal: "{year} (ursprünglicher Plan, nicht im Nachtrag) {amount}",
		itemsPointMissing: "{year} nicht ausgewiesen",
		itemsDroppedYearNote:
			"{year}: Der {ordinal} Nachtragshaushalt weist die einzelnen Posten nicht mehr einzeln aus; genannt sind nur die ursprünglichen Planbeträge (nicht als Punkt des gültigen Verlaufs).",
		itemsPartialDroppedYearNote:
			"{year}: Der {ordinal} Nachtragshaushalt nennt im Vorbericht nur einzelne Posten (auf 1.000 € gerundet); die übrigen Posten dieser Zeile stehen nur im ursprünglichen Plan (nicht als Punkt des gültigen Verlaufs).",
		itemsSummaryEntry: "{year} ({basis}): {amount}",
		yearsHeading: "Über die Jahre",
		yearsChartCaption: "Ausgaben für „{topicName}“ nach Haushaltsjahr (nicht preisbereinigt)",
		yearsChartCaptionIncome: "Einnahmen aus „{topicName}“ nach Haushaltsjahr (nicht preisbereinigt)",
		yearsChartCaptionInterest: "Zinsausgaben über die Jahre (gesamter Haushalt, nicht preisbereinigt)",
		yearsChartAltPrefix: "Säulendiagramm der Ausgaben für „{topicName}“ nach Haushaltsjahr, nicht preisbereinigt:",
		yearsChartAltPrefixIncome:
			"Säulendiagramm der Einnahmen aus „{topicName}“ nach Haushaltsjahr, nicht preisbereinigt:",
		yearsChartAltPrefixInterest: "Säulendiagramm der Zinsausgaben nach Haushaltsjahr, nicht preisbereinigt:",
		yearsScopeNote:
			"Hinweis: Frühere Haushaltspläne teilen Gebäude oder Einzelaufgaben teils anders auf; die Spalte „Bereiche“ zeigt, wie viele Einträge je Jahr zusammengezählt wurden.",
		compositionChangedTag: "anders zusammengesetzt",
		compositionLegend: "anders zusammengesetzt (Bereiche geändert)",
		compositionSummaryPrefix: "Anders zusammengesetzt als im Vorjahr:",
		compositionAddedPrefix: "neu:",
		compositionRemovedPrefix: "fehlt:",
		yearsColComposition: "Zusammensetzung",
		yearsCsvColComposition: "Zusammensetzung (Änderung)",
		seriesSwitchLegend: "Verlaufsreihe wählen",
		seriesAllLabel: "Alle Teile des Themas",
		seriesCoreLabelOne: "Vergleichbarer Kern (1 Bereich)",
		seriesCoreLabelMany: "Vergleichbarer Kern ({count} Bereiche)",
		coreChartCaption: "Vergleichbarer Kern für „{topicName}“ (nur Teile mit Zahlen in jedem Jahr: {parts})",
		coreChartDesc:
			"Diese Reihe zählt nur die Teile mit, die in jedem dargestellten Jahr Zahlen tragen ({parts}) – Sprünge durch Umgliederungen entfallen.",
		coreChartAltPrefix:
			"Säulendiagramm der vergleichbaren Kernreihe für „{topicName}“ ({parts}), nicht preisbereinigt:",
		coreUnavailableNote:
			"Kein einzelner Bereich ist in jedem dargestellten Jahr vertreten; eine durchgängige Kernreihe lässt sich daher nicht bilden.",
		yearsColCore: "Kernreihe",
		yearsCsvColCoreActual: "Kernreihe tatsächlich (EUR)",
		yearsCsvColCoreProvisional: "Kernreihe vorläufiges Ergebnis (EUR)",
		yearsCsvColCoreMixed: "Kernreihe Ergebnis (EUR)",
		yearsCsvColCorePlanned: "Kernreihe geplant (EUR)",
		yearsCsvColCorePlanning: "Kernreihe Finanzplanung (EUR)",
		missingYearHeldBack: "Im Haushaltsplan {planYear} zurückgehaltene Tabelle – kein Wert ausgewiesen.",
		missingYearUnreported: "Im Haushaltsplan {planYear} ist für {year} kein Betrag ausgewiesen.",
		missingYearNotInPlan: "Im Haushaltsplan {planYear} nicht als eigener Bereich ausgewiesen.",
		missingYearNoPlan: "Für {year} liegt kein Haushaltsplan im Datensatz vor.",
		restatedFromPlanNote: "Vorjahresansatz laut Haushaltsplan {planYear}",
		emptyBarChartNotePrefix: "Fehlende Jahre (leerer Balken):",
		yearsTableSummary: "Als Tabelle anzeigen: genaue Beträge je Jahr",
		yearsTableRegionLabel: "Tabelle der Ausgaben für {topicName} nach Haushaltsjahr",
		yearsTableRegionLabelIncome: "Tabelle der Einnahmen aus {topicName} nach Haushaltsjahr",
		yearsTableRegionLabelInterest: "Tabelle der Zinsen nach Haushaltsjahr",
		yearsTableCaption:
			"Laufende Ausgaben, eigene Einnahmen und Zuschuss für „{topicName}“ je Haushaltsjahr (nicht preisbereinigt).",
		yearsTableCaptionIncome:
			"Laufende Einnahmen aus „{topicName}“ je Haushaltsjahr: tatsächliche Ergebnisse, geplante Ansätze und Anzahl der zusammengezählten Bereiche (nicht preisbereinigt).",
		yearsTableCaptionIncomeProvisional:
			"Laufende Einnahmen aus „{topicName}“ je Haushaltsjahr: vorläufige Ergebnisse, geplante Ansätze und Anzahl der zusammengezählten Bereiche (nicht preisbereinigt).",
		yearsTableCaptionIncomeMixed:
			"Laufende Einnahmen aus „{topicName}“ je Haushaltsjahr: Ergebnisse, geplante Ansätze und Anzahl der zusammengezählten Bereiche (nicht preisbereinigt).",
		yearsTableCaptionInterest:
			"Zinsausgaben (brutto), Zinserträge und Zinsen netto des gesamten Haushalts je Jahr (genaue Beträge in Euro, nicht preisbereinigt).",
		yearsColBasis: "Grundlage",
		yearsTableBasisNote:
			"Die Spalten ab „Grundlage“ folgen je Zeile der dort genannten Spalte (tatsächlich vor geplant vor Finanzplanung).",
		yearsTableBasisNoteProvisional:
			"Die Spalten ab „Grundlage“ folgen je Zeile der dort genannten Spalte (vorläufiges Ergebnis vor geplant vor Finanzplanung).",
		yearsTableBasisNoteMixed:
			"Die Spalten ab „Grundlage“ folgen je Zeile der dort genannten Spalte (Ergebnis vor geplant vor Finanzplanung).",
		yearsNegativeSubsidyNote:
			"Hinweis: Ein negativer Zuschuss bedeutet einen Überschuss – die eigenen Einnahmen übersteigen die laufenden Ausgaben.",
		yearsColOwnIncome: "Eigene Einnahmen",
		yearsColSubsidy: "Zuschuss",
		yearsColInterestIncome: "Zinserträge",
		yearsColInterestNet: "Zinsen netto",
		yearsColParts: "Bereiche",
		yearsCsvLabel: "Verlauf dieses Themas als CSV herunterladen",
		yearsCsvColIncomeActual: "Einnahmen tatsächlich (EUR)",
		yearsCsvColIncomeProvisional: "Einnahmen vorläufiges Ergebnis (EUR)",
		yearsCsvColIncomeMixed: "Einnahmen Ergebnis (EUR)",
		yearsCsvColIncomePlanned: "Einnahmen geplant (EUR)",
		yearsCsvColIncomePlanning: "Einnahmen Finanzplanung (EUR)",
		yearsCsvColOwnIncomeActual: "Eigene Einnahmen tatsächlich (EUR)",
		yearsCsvColOwnIncomeProvisional: "Eigene Einnahmen vorläufiges Ergebnis (EUR)",
		yearsCsvColOwnIncomeMixed: "Eigene Einnahmen Ergebnis (EUR)",
		yearsCsvColOwnIncomePlanned: "Eigene Einnahmen geplant (EUR)",
		yearsCsvColOwnIncomePlanning: "Eigene Einnahmen Finanzplanung (EUR)",
		yearsCsvColSubsidyActual: "Zuschuss tatsächlich (EUR)",
		yearsCsvColSubsidyProvisional: "Zuschuss vorläufiges Ergebnis (EUR)",
		yearsCsvColSubsidyMixed: "Zuschuss Ergebnis (EUR)",
		yearsCsvColSubsidyPlanned: "Zuschuss geplant (EUR)",
		yearsCsvColSubsidyPlanning: "Zuschuss Finanzplanung (EUR)",
		yearsCsvColInterestPaidActual: "Zinsausgaben tatsächlich (EUR)",
		yearsCsvColInterestPaidProvisional: "Zinsausgaben vorläufiges Ergebnis (EUR)",
		yearsCsvColInterestPaidMixed: "Zinsausgaben Ergebnis (EUR)",
		yearsCsvColInterestPaidPlanned: "Zinsausgaben geplant (EUR)",
		yearsCsvColInterestPaidPlanning: "Zinsausgaben Finanzplanung (EUR)",
		yearsCsvColInterestIncomeActual: "Zinserträge tatsächlich (EUR)",
		yearsCsvColInterestIncomeProvisional: "Zinserträge vorläufiges Ergebnis (EUR)",
		yearsCsvColInterestIncomeMixed: "Zinserträge Ergebnis (EUR)",
		yearsCsvColInterestIncomePlanned: "Zinserträge geplant (EUR)",
		yearsCsvColInterestIncomePlanning: "Zinserträge Finanzplanung (EUR)",
		yearsCsvColInterestNetActual: "Zinsen netto tatsächlich (EUR)",
		yearsCsvColInterestNetProvisional: "Zinsen netto vorläufiges Ergebnis (EUR)",
		yearsCsvColInterestNetMixed: "Zinsen netto Ergebnis (EUR)",
		yearsCsvColInterestNetPlanned: "Zinsen netto geplant (EUR)",
		yearsCsvColInterestNetPlanning: "Zinsen netto Finanzplanung (EUR)",
		yearsCsvColParts: "Bereiche",
		backlinkListLabel: "Zugehörige Themen",
		backlinkPrefix: "Gehört zum Thema",
		backlinkSameAmount: "({amount})",
		backlinkTopicTotal: "(Themensumme: {amount})",
		backlinkAmountActual: "tatsächlich {amount}",
		backlinkAmountPlanned: "geplant {amount}",
		backlinkWithParts: "(mit {parts}: {amount})",
		backlinkWithBuildings: "(mit Gebäuden: {amount})",
		backlinkCovers: "(umfasst {parts}: {amount})",
		backlinkCoversBuildings: "Gebäude",
		backlinkCoversMore: "weitere Teile",
		backlinkWithPartCount: "(insgesamt {count} Teile: {amount})",
		backlinkItemsOnly: "(nur ausgewählte Konten: {amount})",
		backlinkItemsOnlyNoAmount: "(nur ausgewählte Konten)",
		backlinkInterestWholeBudget: "(Zinsausgaben im gesamten Haushalt: {amount})",
		backlinkInterestWholeBudgetNoAmount: "(Zinsausgaben im gesamten Haushalt)",
		backlinkPartName: "„{part}“",
		backlinkJoinAnd: " und ",
		planActualHeading: "Plan und Ergebnis {year} nebeneinander",
		planActualCaption:
			"Geplanter Ansatz und Ergebnis {year} für „{topicName}“ nebeneinander (genaue Beträge im Hinweis).",
		planActualRegionLabel: "Plan und Ergebnis {year} für {topicName}",
		planActualColItem: "Posten",
		planActualColPlanned: "Plan {year}",
		planActualColActual: "Ergebnis {year}",
		planActualRowExpenses: "Laufende Ausgaben",
		planActualRowIncome: "Laufende Einnahmen",
		planActualRowOwnIncome: "Eigene Einnahmen",
		planActualRowSubsidy: "Zuschuss der Gemeinde",
		planActualRowInterestPaid: "Zinsausgaben (brutto)",
		planActualRowInterestIncome: "Zinserträge",
		planActualRowInterestNet: "Zinsen netto",
		noVillageNote: "Für einzelne Dörfer oder Ortsteile nennt der Haushaltsplan diese Beträge nicht.",
	},
	investments: {
		sectionId: "investitionen",
		breadcrumb: "Investitionen und Kredite",
		eyebrow: "Finanzplan",
		metaTitle: {
			actual: "Investitionen und Kredite {year} (tatsächlich)",
			planned: "Investitionen und Kredite {year} (geplant)",
		} satisfies Record<FigureMode, string>,
		metaTitleProvisional: "Investitionen und Kredite {year} (vorläufiges Ergebnis)",
		metaDescription: {
			actual:
				"Investitionen, Kreditaufnahmen und Tilgungen {year} von {municipality} laut Finanzrechnung (tatsächlich).",
			planned: "Geplante Investitionen, Kreditaufnahmen und Tilgungen {year} von {municipality} laut Finanzplan.",
		} satisfies Record<FigureMode, string>,
		metaDescriptionProvisional:
			"Vorläufige Investitionen, Kreditaufnahmen und Tilgungen {year} von {municipality} laut Haushaltsplan.",
		pageHeading: {
			actual: "Wie viel investierte {municipality} {year} – und welche Kredite kamen dazu?",
			planned: "Was plant {municipality} {year} an Investitionen und Krediten?",
		} satisfies Record<FigureMode, string>,
		sectionHeading: "Investitionen und Kredite {year}",
		trendHeading: "Investitionen und Kredite über die Jahre",
		resultVsFinancialNote:
			"Der Ergebnisplan enthält keine Investitionen – Einzahlungen, Auszahlungen und Kredite für Investitionen stehen im Finanzplan.",
		financialPlanGlossaryTerm: "Finanzplan",
		bridgeNote: "Investitionen und Kredite stehen nicht im Ergebnisplan, sondern im Finanzplan:",
		bridgeLinkLabel: "Investitionen und Kredite {year}",
		sectionPageLink: "Alle Details zu Investitionen und Krediten {year}",
		backToYearLink: "Zurück zum Haushalt {year}",
		trendLinkLabel: "Investitionen und Kredite über die Jahre",
		lowerLevelPrefix: "Investitionen und Kredite ({year}, {basis}):",
		lowerLevelSummary:
			"Einzahlungen {investingIn}, Auszahlungen {investingOut}, Differenz {investing}, Kredite {borrowing}, Tilgung {repayment}.",
		lowerLevelAllMissing: "Für diese Ebene sind im Finanzplan keine Investitionen oder Kredite ausgewiesen.",
		lowerLevelLinkLabel: "Gesamthaushalt: Investitionen und Kredite {year}",
		accountsHeldBackNote:
			"Der Jahresabschluss {year} enthält in dieser Veröffentlichung keine freigegebene Finanzrechnung – daher sind die tatsächlichen Investitionen und Kredite hier nicht ausgewiesen.",
		accountsHeldBackPlanLink: "Geplante Investitionen und Kredite {year} ansehen",
		groupInvestments: "Investitionen",
		groupLoans: "Kredite",
		labelInvestingIn: "Einzahlungen für Investitionen",
		labelInvestingOut: "Auszahlungen für Investitionen",
		labelInvestingBalance: "Differenz aus Investitionstätigkeit",
		labelBorrowing: "Kreditaufnahme",
		labelRepayment: "Kredittilgung",
		perResidentOutflows: "Das sind {amountLine} für Investitionen (Auszahlungen).",
		shortInvestingIn: "Einzahlungen",
		shortInvestingOut: "Auszahlungen",
		shortBorrowing: "Aufnahme",
		shortRepayment: "Tilgung",
		chartCaption: "Investitionen und Kredite {year} ({basis})",
		chartLegendIn: "Einzahlungen / Kreditaufnahme",
		chartLegendOut: "Auszahlungen / Tilgung",
		chartAltPrefix: "Balkendiagramm Investitionen und Kredite {year}:",
		tableSummary: "Als Tabelle anzeigen: genaue Beträge",
		tableRegionLabel: "Tabelle Investitionen und Kredite {year}",
		tableCaption: "Investitionen und Kredite {year} laut Finanzplan oder Finanzrechnung (genaue Beträge in Euro).",
		tableColItem: "Position",
		tableColAmount: "Betrag",
		csvLabel: "Investitionen und Kredite {year} als CSV herunterladen",
		trendCsvLabel: "Investitionen und Kredite über die Jahre als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, genaue Beträge in ganzen Euro)",
		csvColItem: "Position",
		csvColAmountEur: "Betrag (EUR)",
		kindsSummary: "Einzelne Zahlungsarten aus dem Finanzplan anzeigen",
		kindsHeading: "Zahlungsarten für Investitionen und Kredite",
		kindsRegionLabel: "Tabelle der Zahlungsarten für Investitionen und Kredite {year}",
		kindsCaption: "Aufschlüsselung der Investitions- und Kreditzahlungen {year} nach Zeilen (Beträge in Euro).",
		kindsGroupInvestingIn: "Einzahlungen aus Investitionstätigkeit",
		kindsGroupInvestingOut: "Auszahlungen aus Investitionstätigkeit",
		kindsGroupLoans: "Kredite für Investitionen",
		kindsColRow: "Zeile",
		kindsColLabel: "Bezeichnung",
		kindsColAmount: "Betrag",
		trendChartCaption: "Investitionen und Kredite nach Haushaltsjahr (nicht preisbereinigt)",
		trendChartInvestmentsPanel: "Investitionen: Einzahlungen und Auszahlungen",
		trendChartLoansPanel: "Kredite: Aufnahme und Tilgung",
		trendChartAltPrefix: "Säulendiagramm Investitionen und Kredite nach Haushaltsjahr (nicht preisbereinigt):",
		trendTableSummary: "Als Tabelle anzeigen: Investitionen und Kredite je Jahr",
		trendTableRegionLabel: "Tabelle Investitionen und Kredite über die Jahre",
		trendTableCaption:
			"Investitionen (Einzahlungen, Auszahlungen, Differenz) und Kredite (Aufnahme, Tilgung) des gesamten Haushalts je Jahr (genaue Beträge in Euro, nicht preisbereinigt).",
		trendColInvestingIn: "Einzahlungen Inv.",
		trendColInvestingOut: "Auszahlungen Inv.",
		trendColInvestingBalance: "Differenz Investitionen",
		trendColBorrowing: "Kreditaufnahme",
		trendColRepayment: "Tilgung",
		trendCsvColInvestingIn: "Einzahlungen Investitionen (EUR)",
		trendCsvColInvestingOut: "Auszahlungen Investitionen (EUR)",
		trendCsvColInvestingBalance: "Differenz Investitionen (EUR)",
		trendCsvColBorrowing: "Kreditaufnahme (EUR)",
		trendCsvColRepayment: "Tilgung (EUR)",
		trendNoDataNote: "Für diese Veröffentlichung sind keine Finanzplan-Summen über die Jahre ausgewiesen.",
		accountsFinancialSourceLine: "Jahresabschluss {year}, Gesamtfinanzrechnung",
		unitsHeading: "Wofür wird investiert?",
		unitsLead: "Auszahlungen für Investitionen nach Einheit im Haushaltsplan {sourcePlanYear}, absteigend nach Betrag.",
		unitsLeadProvisional:
			"Auszahlungen für Investitionen nach Einheit laut vorläufigem Ergebnis im Haushaltsplan {sourcePlanYear}, absteigend nach Betrag.",
		unitsLeadAccountsFallback:
			"Der veröffentlichte Jahresabschluss {year} nennt nur Gesamtsummen. Die Aufteilung nach Einheit zeigt deshalb die vorläufigen Werte aus dem Haushaltsplan {sourcePlanYear}:",
		unitsAccountsDiffNote:
			"Die aufgeführten Einheiten ergeben {unitsExact}; die Gesamtfinanzrechnung {year} weist {totalExact} aus (Differenz: {diffExact}).",
		unitsPlanDiffNote:
			"Die aufgeführten Einheiten ergeben {unitsExact}; der Finanzplan weist {totalExact} aus (Differenz: {diffExact}).",
		unitsUndistributedLabel: "Nicht einzelnen Einheiten zugeordnet",
		unitsColUnit: "Vorhaben / Einheit",
		unitsColAmount: "Auszahlungen",
		unitsColShare: "Anteil",
		unitsTotalLabel: "Zusammen",
		unitsFoldOne: "1 weiteres Vorhaben",
		unitsFoldMany: "weitere {count} Vorhaben",
		unitsFoldNote: "Einheiten mit weniger als 1 % Anteil an den Investitionsauszahlungen ({amount}, {share}).",
		unitsEmptyNote: "Für {year} sind bei den einzelnen Einheiten keine Auszahlungen für Investitionen ausgewiesen.",
		unitsShareBelowMin: "unter 0,1 %",
	},
	financeStats: {
		pageHeading: "Amtliche Statistik",
		pageSubtitle: "Finanzen laut amtlicher Statistik",
		breadcrumb: "Amtliche Statistik",
		eyebrow: "Amtliche Statistik · {firstYear}–{lastYear}",
		lead: "Diese Kennzahlen leiten andere Stellen nach einheitlichen Regeln aus den kommunalen Abschlüssen ab – sie können daher von den Haushaltsplänen und Jahresabschlüssen der Gemeinde auf den anderen Seiten abweichen.",
		sourcesHeading: "Quellen und Lizenzen",
		sourceLinkLabel: "„{title}“ bei der herausgebenden Stelle öffnen ({host})",
		sourceFilesSummary: "Originaldateien bei der herausgebenden Stelle ({count})",
		sourceFileLinkLabel: "{years}: {file} ({host})",
		sourceFileLinkNoYear: "{file} ({host})",
		sourceLicenceLabel: "Lizenz: {licence}",
		sourceCc0Note: "Lizenz: {licence} (keine Namensnennung erforderlich; zur Herkunft genannt)",
		sourceChangeNote:
			"Bearbeitung: Zahlen für die Gemeinde ausgewählt, nach Kennzahlen geordnet und für Diagramme aufbereitet.",
		units: {
			EUR: "Euro",
			EUR_per_resident: "Euro je Einwohnerin und Einwohner",
			percent: "Prozent",
		},
		debtSectionHeading: "Verschuldung im Kernhaushalt ({firstYear}–{lastYear})",
		debtChartSentence: "{label} je Jahr von {firstYear} bis {lastYear} ({unit}, nicht preisbereinigt).",
		debtChartAltPrefix: "Säulendiagramm {label} ({firstYear} bis {lastYear}, nicht preisbereinigt):",
		debtTableSummary: "Als Tabelle anzeigen: Verschuldung nach Jahren",
		debtTableRegionLabel: "Tabelle der Verschuldung im Kernhaushalt laut amtlicher Statistik",
		debtTableCaption:
			"Verschuldung im Kernhaushalt je Jahr laut amtlicher Statistik (nicht preisbereinigt; fehlende Jahre bleiben leer).",
		debtPerResidentDiffNote:
			"Die beiden Reihen je Einwohnerin und Einwohner weichen leicht voneinander ab, weil beide statistischen Stellen mit einer unterschiedlichen Einwohnerbasis (Stichtag und Zensusstand) und Rundung rechnen.",
		debtTableColYear: "Jahr",
		debtCsvLabel: "Verschuldungstabelle als CSV herunterladen",
		euroDebtHeading: "Verschuldung in Euro (Statistisches Amt)",
		euroDebtLead: "Vollständige Schulden im Kernhaushalt nach der jährlichen Gemeindetabelle des Statistischen Amtes.",
		euroDebtTotalHeading: "Gesamte Verschuldung im Kernhaushalt",
		euroDebtNonPublicHeading: "{years} nur nicht-öffentlicher Bereich",
		euroDebtNonPublicNote:
			"Für {year} weist die veröffentlichte Tabelle nur Schulden beim nicht-öffentlichen Bereich aus, nicht die gesamte Verschuldung im Kernhaushalt.",
		euroDebtPerResidentTag: "{amount} je Einwohnerin und Einwohner",
		euroDebtYoyTag: "{pct} zum Vorjahr",
		notComparable: "nicht vergleichbar",
		euroDebtComparisonNote:
			"Abweichungen zwischen beiden Reihen je Einwohnerin und Einwohner entstehen durch eine unterschiedliche Einwohnerbasis (Stichtag und Zensusstand) und Rundung.",
		euroDebtSourceLine: "Quelle: {publisher} ({licence})",
		indicatorsSectionHeading: "Wichtige Kennzahlen je Einwohnerin und Einwohner ({firstYear}–{lastYear})",
		indicatorsSectionLead:
			"Einnahmen stehen in der Farbe für Einnahmen, Ausgaben in der neutralen Haushaltsfarbe. Jahre ohne veröffentlichten Wert bleiben leer.",
		indicatorChartSentence: "{label} von {firstYear} bis {lastYear} ({unit}, nicht preisbereinigt).",
		indicatorChartAltPrefix: "Säulendiagramm {label} ({firstYear} bis {lastYear}, nicht preisbereinigt):",
		indicatorLatestTag: "Zuletzt {year}: {amount}",
		zeroSeriesSentence: "{label} ({firstYear}–{lastYear}): in allen ausgewiesenen Jahren {zero} ({source}).",
		taxRatesSectionHeading: "Steuersätze (Hebesätze, {firstYear}–{lastYear})",
		taxRatesChartCaption: "Hebesätze im Zeitverlauf ({firstYear}–{lastYear})",
		taxRatesChartSentence:
			"Verlauf der kommunalen Hebesätze ({series}) von {firstYear} bis {lastYear} in Prozent; Jahre ohne Wert bleiben leer.",
		taxRatesChartAltPrefix: "Stufendiagramm der Hebesätze ({firstYear} bis {lastYear}):",
		allTableSectionHeading: "Alle Kennzahlen und Jahre",
		allTableSummary: "Alle Kennzahlen und Jahre als Tabelle anzeigen ({count})",
		allTableRegionLabel: "Vollständige Tabelle aller amtlichen Finanzkennzahlen",
		allTableCaption:
			"Alle freigegebenen Kennzahlen laut amtlicher Statistik nach Jahr (genaue Werte im Hinweis; fehlende Jahre bleiben leer, nie null).",
		allTableColIndicator: "Kennzahl",
		allTableColUnit: "Einheit",
		allTableColSource: "Quelle",
		allTableCsvLabel: "Alle Kennzahlen als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, genaue Werte wie veröffentlicht; fehlende Jahre bleiben leer)",
		csvColCode: "Schlüssel",
		csvColIndicator: "Kennzahl",
		csvColUnit: "Einheit",
		csvColSource: "Quelle",
		censusBreakLegend: "Neue Zählungsgrundlage",
		censusBreak2011: "Zensus 2011",
		censusBreak2022: "Zensus 2022",
		censusBreakYearFallback: "Zählung {year}",
		censusBreakChartNote:
			"Gestrichelte Linien markieren Jahre mit neuer Zählungsgrundlage laut Einwohnerstatistik ({breaks}); ein Sprung dort kann allein von der neuen Einwohnerzahl stammen.",
		breakShortMark: "neue Zählweise",
		breakSourceMark: "neue Quelle",
		breakLegendLabel: "Bruch in der Zeitreihe (neue Zählweise)",
		taxRatesBreakShortMark: "Beschluss",
		taxRatesBreakLegendLabel: "Beschluss (neue Hebesätze)",
		sourceChangeLegendLabel: "Quellenwechsel ({source})",
		breaksHeading: "Brüche in dieser Zeitreihe",
		breaksColHeader: "Bruch / Hinweis",
		noBreakAlt: "kein Bruch",
		taxRatesSourceColHeader: "Quelle",
		taxRatesBylawLegend: "Haushaltssatzung (ab {year})",
		taxRatesSourceNote:
			"Bis {statLastYear} laut {statSource}, ab {bylawFirstYear} laut {bylawSource}; in gemeinsamen Jahren stimmen beide Quellen überein.",
		taxRatesSourceNoteNoOverlap: "Bis {statLastYear} laut {statSource}, ab {bylawFirstYear} laut {bylawSource}.",
		developmentLinkIntro: "Ergebnis, Schulden, Steuern, Steuersätze sowie Kreis und Land auf einer Seite:",
		developmentLinkLabel: "Über die Jahre",
		slotPointAlt: "{year}: {display} (genau {exact})",
		slotMissingAlt: "{year}: kein Wert veröffentlicht",
		missingCellAlt: "kein Wert veröffentlicht",
		allTableMissingLegend: "– heißt: kein Wert veröffentlicht.",
		homeCardHeading: "Schulden laut amtlicher Statistik",
		homeCardTotalInline: "{amount} gesamt",
		homeCardDirectionUp: "gestiegen ({year}: {amount})",
		homeCardDirectionDown: "gesunken ({year}: {amount})",
		homeCardDirectionSame: "unverändert ({year}: {amount})",
		homeCardSubline: "{label} · Stand {year}",
		homeCardSourcePrefix: "Stand {year} · Quelle:",
		homeCardLink: "Schulden über die Jahre",
		yearRootLinePrefix: "Schulden laut amtlicher Statistik ({year}):",
		yearRootLineValue: "{amount} je Einwohnerin und Einwohner",
		yearRootLineLink: "Schulden über die Jahre",
	},
	development: {
		inflationNotice: "Alle Euro-Beträge sind nicht preisbereinigt (nominale Werte des jeweiligen Jahres).",
		breaksIntro:
			"An jedem Bruch in der Zeitreihe wird die Linie unterbrochen; die Erklärung aus den Daten steht jeweils unter dem Diagramm. Werte vor und nach einem Bruch werden nicht miteinander verglichen.",
		jumpNavLabel: "Sprungmarken auf dieser Seite",
		jumpDebt: "Schulden",
		jumpTaxes: "Steuern",
		jumpTaxRates: "Steuersätze",
		jumpDistrictState: "Kreis und Land",
		missingGapWord: "fehlt",
		notCollectedWord: "–",
		notCollectedAlt: "nicht erhoben",
		noBreakAlt: "kein Bruch",
		missingYearAlt: "{year}: fehlt (kein Wert veröffentlicht)",
		breakShortLabel: "neue Zählweise",
		breakLegend: "Bruch: ab hier anders gezählt",
		planLegend: "Plan (offen)",
		accountsLegend: "Jahresabschluss",
		accountsPlanLegend: "Abschluss / Plan",
		accountsShortLabel: "Abschluss",
		planShortLabel: "Plan",
		overviewResultLegend: "Haushaltsplan-Übersicht (Ergebnis, auf 1.000 € gerundet)",
		overviewPlanLegend: "Haushaltsplan-Übersicht (Ansatz, auf 1.000 € gerundet)",
		statSourceLegend: "Amtliche Statistik",
		tableSummary: "Als Tabelle anzeigen: {title}",
		csvDownloadLabel: "{title} als CSV herunterladen",
		colYear: "Jahr",
		colSource: "Quelle",
		colKind: "Art",
		colBreak: "Bruch / Hinweis",
		kindResult: "Ergebnis",
		kindPlan: "Ansatz (Plan)",
		kindStat: "Statistik",
		kindAccounts: "Jahresabschluss",
		q1Heading: "Wie haben sich die Schulden entwickelt?",
		q1ChartTitle: "Schulden ({firstYear}–{lastYear})",
		q1PanelTotal: "Gesamt",
		q1PanelPerResident: "Je Einwohnerin und Einwohner",
		q1TableTitle: "Schulden im Kernhaushalt nach Jahren",
		q1TableRegion: "Tabelle der Verschuldung im Kernhaushalt nach Jahren",
		q1TableCaption:
			"Verschuldung im Kernhaushalt je Jahr in Euro und je Einwohnerin und Einwohner (nicht preisbereinigt; fehlende Jahre sind als „fehlt“ markiert, nie als 0).",
		q1SentenceWithPerRes:
			"Ende {toYear} hatte {municipality} {toAmount} Schulden, das sind {perResAmount} je Einwohnerin und Einwohner. {fromYear} waren es {fromAmount}.",
		q1SentenceSpanOnly: "Ende {toYear} hatte {municipality} {toAmount} Schulden. {fromYear} waren es {fromAmount}.",
		q1SentenceLatestWithPerRes:
			"Ende {toYear} hatte {municipality} {toAmount} Schulden, das sind {perResAmount} je Einwohnerin und Einwohner.",
		q1SentenceLatestOnly: "Ende {toYear} hatte {municipality} {toAmount} Schulden.",
		q1SharedYearDiff:
			"Im gemeinsamen Jahr {year} weichen {seriesA} ({valA}) und {seriesB} ({valB}) um {diff} voneinander ab.",
		q1NonPublicNote:
			"Für {years} weist das Statistische Amt nur Schulden beim nicht-öffentlichen Bereich aus ({details}), nicht die gesamte Verschuldung.",
		q2Heading: "Wie viel bringen die Steuern ein?",
		q2ChartTitle: "Wichtigste Steuern in Euro ({firstYear}–{lastYear})",
		q2TableTitle: "Steuereinnahmen nach Jahren und Quellen",
		q2TableRegion: "Tabelle der Steuereinnahmen nach Jahren und Quellen",
		q2TableCaption:
			"Steuereinnahmen in Euro laut amtlicher Statistik, Jahresabschlüssen (genau) und Vorberichts-Übersicht der Haushaltspläne (auf 1.000 € gerundet; nicht preisbereinigt).",
		q2SharedTaxesLabel: "Einkommen- und Umsatzsteueranteil zusammen (bis {year})",
		q2PreSplitGapWord: "zusammen",
		q2PreSplitGapNote:
			"{fromYear}–{toYear}: Einkommen- und Umsatzsteueranteil weist die Statistik nur zusammen aus (siehe Tabelle); getrennt ab {splitYear}.",
		q2SentenceCombined:
			"{year} brachten {topLabel} ({topAmount}), {secondLabel} ({secondAmount}) und {thirdLabel} ({thirdAmount}) am meisten ein.",
		q2SentencePlanHint: " Für {planYear} stehen die geplanten Werte als offene Punkte im Diagramm.",
		q2SharedYearDiffShort:
			"Im gemeinsamen Jahr {year} weicht der Jahresabschluss von der amtlichen Statistik ab: {details}.",
		q2IncomeLinkIntro: "Einzelkonten und Verlauf seit {budgetFirstYear} stehen auf den Einnahmeseiten:",
		q2IncomeLinkTaxes: "Steuern im Haushalt {year}",
		q2IncomeLinkOverview: "Alle Einnahmen {year}",
		q3Heading: "Wie haben sich die Steuersätze geändert?",
		q3ChartTitle: "Kommunale Steuersätze (Hebesätze, {firstYear}–{lastYear})",
		q3TableTitle: "Steuersätze (Hebesätze) nach Jahren und Quelle",
		q3TableRegion: "Tabelle der Steuersätze (Hebesätze) nach Jahren",
		q3TableCaption:
			"Kommunale Hebesätze in Prozent je Jahr mit Quellenangabe je Jahr (Statistisches Amt bis {statLastYear}, danach Haushaltssatzung).",
		q3SentenceFallback: "Die Hebesätze lagen {lastYear} bei {summary}.",
		q4Heading: "Was geht an Kreis und Land – und was kommt vom Land?",
		q4ChartTitle: "Schlüsselzuweisungen und Kreisumlage ({firstYear}–{lastYear})",
		q4PanelEur: "Gesamt",
		q4PanelPerResident: "Je Einwohnerin und Einwohner",
		q4TableTitle: "Schlüsselzuweisungen und Umlagen nach Jahren",
		q4TableRegion: "Tabelle der Schlüsselzuweisungen und Umlagen nach Jahren",
		q4TableCaption:
			"Schlüsselzuweisungen vom Land und Umlagen an den Kreis je Einwohnerin und Einwohner (Wegweiser Kommune) sowie in Euro laut Übersicht der Haushaltspläne (auf 1.000 € gerundet) und Jahresabschlüssen (genau); nicht preisbereinigt.",
		q4ColKeyGrantsPerRes: "Schlüsselzuweisungen je Einw. (Wegweiser)",
		q4ColLevyPerRes: "Kreis-/Amtsumlage je Einw. (Wegweiser)",
		q4ColKeyGrantsOverview: "Schlüsselzuweisungen (Übersicht, EUR, gerundet auf 1.000)",
		q4ColDistrictLevyOverview: "Kreisumlage (Übersicht, EUR, gerundet auf 1.000)",
		q4ColTradeLevyOverview: "Gewerbesteuerumlage (Übersicht, EUR, gerundet auf 1.000)",
		q4ColKeyGrantsAccounts: "Schlüsselzuweisungen (Jahresabschluss)",
		q4ColDistrictLevyAccounts: "Kreisumlage (Jahresabschluss)",
		q4SentencePostBreak:
			"{toYear} bekam {municipality} {grantsTo} Schlüsselzuweisungen vom Land und zahlte {levyTo} Kreisumlage an den Kreis. {fromYear} lagen die Schlüsselzuweisungen bei {grantsFrom}.",
		q4SentenceLatestOnly:
			"{toYear} bekam {municipality} {grantsTo} Schlüsselzuweisungen vom Land und zahlte {levyTo} Kreisumlage an den Kreis.",
		q4SentencePerResidentBoth:
			"{year} bekam {municipality} {grantsPerRes} Schlüsselzuweisungen je Einwohnerin und Einwohner vom Land und zahlte {levyPerRes} Kreis-/Amtsumlage je Einwohnerin und Einwohner.",
		q4SentencePerResidentGrantsOnly:
			"{year} bekam {municipality} {grantsPerRes} Schlüsselzuweisungen je Einwohnerin und Einwohner vom Land.",
		q4SentencePerResidentLevyOnly:
			"{year} zahlte {municipality} {levyPerRes} Kreis-/Amtsumlage je Einwohnerin und Einwohner.",
		q4SharedYearDiff:
			"Im gemeinsamen Jahr {year} weicht der Jahresabschluss von der auf 1.000 € gerundeten Übersicht ab: {details}.",
		q4IncomeLinkIntro: "Die aktuellen Umlagen und Zuweisungen im laufenden Haushalt stehen unter:",
		q4IncomeLinkLabel: "Einnahmen und Umlagen {year}",
		whyNotHeading: "Warum gehen einzelne Aufgaben nicht weiter zurück?",
		whyNotBody:
			"Einzelne Aufgaben wie Feuerwehr oder Kitas liegen erst ab {year} vor: Zum {date} hat die Gemeinde ihre Buchführung von der Kameralistik auf die Doppik umgestellt, und ältere Haushaltspläne wurden nie online veröffentlicht.",
		whyNotBodyWithSource:
			"Einzelne Aufgaben wie Feuerwehr oder Kitas liegen erst ab {year} vor: Zum {date} hat die Gemeinde ihre Buchführung von der Kameralistik auf die Doppik umgestellt ({source}), und ältere Haushaltspläne wurden nie online veröffentlicht.",
		whyNotBodyFallback:
			"Einzelne Aufgaben wie Feuerwehr oder Kitas liegen erst ab {year} vor, weil ältere Haushaltspläne nicht nach einheitlicher Doppik-Systematik online veröffentlicht wurden.",
		whyNotTrendLink: "Über die Jahre (Aufgaben ab {year})",
		whyNotStatsLink: "Amtliche Statistik (alle Kennzahlen)",
		crossLinkFromIncome: "Langer Verlauf der Steuern, Steuersätze und Umlagen seit {firstYear}:",
		crossLinkFromTopic: "Langer Verlauf der Steuern und Steuersätze seit {firstYear}:",
		crossLinkFromLevyTopic: "Langer Verlauf der Umlagen und Zuweisungen seit {firstYear}:",
		fallbackLabels: {
			propertyTaxB: "Grundsteuer B",
			tradeTax: "Gewerbesteuer",
			incomeTax: "Einkommensteueranteil",
			turnoverTax: "Umsatzsteueranteil",
			keyGrants: "Schlüsselzuweisungen",
			districtLevy: "Kreisumlage",
			tradeLevy: "Gewerbesteuerumlage",
		},
	},
	source: {
		heading: "Quelle",
		jumpLabel: "Quelle",
		jumpAriaLabel: "Quelle am Seitenende",
		dataLinkLabel: "Quellen und Daten",
		docNoticeLabel: "Quelle: {title} ({planYear})",
		docNoticeLabelUnique: "Quelle: {title} ({planYear}, {id})",
		pagesSingle: "PDF-Seite {page}",
		pagesRange: "PDF-Seiten {from}–{to}",
		pagesList: "PDF-Seiten {pages}",
		pagesTotal: "{pages} Seiten",
		sourceColumn: {
			actual: "Haushaltsplan {sourcePlanYear}, Spalte Ergebnis {year}",
			previous_plan: "Haushaltsplan {sourcePlanYear}, Spalte Vorjahresansatz {year}",
			plan: "Haushaltsplan {sourcePlanYear}, Spalte Ansatz {year}",
			planning: "Haushaltsplan {sourcePlanYear}, Spalte Finanzplanung {year}",
			commitment: "Haushaltsplan {sourcePlanYear}, Spalte Verpflichtungsermächtigung",
			updated_plan: "Jahresabschluss {sourcePlanYear}, Spalte Fortgeschriebener Ansatz {year}",
			carryover: "Jahresabschluss {sourcePlanYear}, Spalte Übertragene Ermächtigungen {year}",
		} satisfies Record<Role, string>,
		fromAccounts: "laut Jahresabschluss {year}",
		fromPlanProvisional: "laut Haushaltsplan {planYear}, vorläufig",
		accountsSourceLine: "Jahresabschluss {year}, Gesamtergebnisrechnung",
		actualCaveat: "Dies ist das vorläufige Ist-Ergebnis laut Haushaltsplan {sourcePlanYear}.",
		tableActualColumnCaveat: "Die Ergebnis-Spalte der Tabelle zeigt vorläufige Zahlen aus diesem Haushaltsplan.",
		linkLabel: "Originaldokument bei der herausgebenden Stelle öffnen ({host})",
		docLinkLabel: "„{title}“ bei der herausgebenden Stelle öffnen ({host})",
		leavingNotice: "Sie verlassen damit dieses Portal und öffnen die Datei direkt bei der herausgebenden Stelle.",
		methodLinkLabel: "Methode: so werden diese Zahlen gelesen und geprüft",
		partialPlansNote:
			"Hinweis: Die gezeigten Gesamtsummen sind die Summe der freigegebenen Teilpläne, nicht der abgedruckte Gesamthaushalt.",
		heldBackOne: "Hinweis: Aus diesem Haushaltsplan ist 1 Tabelle zurückgehalten.",
		heldBackMany: "Hinweis: Aus diesem Haushaltsplan sind {count} Tabellen zurückgehalten.",
		heldBackDocOne: "Hinweis: Aus diesem Dokument ist {detail} zurückgehalten.",
		heldBackDocMany: "Hinweis: Aus diesem Dokument sind {detail} zurückgehalten.",
		heldBackLinkLabel: "Dokumentdetails auf der Datenseite ansehen",
		apiLabel: "Eingefrorene Antwort:",
		specialistsSummary: "Für Fachleute",
	},
	corrections: {
		amendBeforePage: "Korrigiert: Der {docLabel} druckt auf ",
		amendAfterPage: " {rowSpec}",
		amendRowPlain: "in Zeile {row}",
		amendRowItem: "in Zeile {row}, Position {item}",
		amendOpenQuote: " „",
		amendCloseQuote: "“",
		amendAfterLabel: " {colSpec} {printed}. Wir zeigen {corrected}.",
		colYear: "für {year}",
		colCommitment: "in der Spalte der Verpflichtungsermächtigungen",
		colNumber: "in Spalte {column}",
		emptyPrinted: "keinen Betrag",
		refileBeforePage: "Im {docLabel} stehen diese Zahlen auf ",
		refileAfterPageBeforeHeading: " unter der Überschrift „",
		refileAfterHeading: "“.",
		refileMovedBeforePage: "Im {docLabel} stehen unter dieser Überschrift auf ",
		refileMovedBetweenPageAndUnit: " Zahlen, die zur Einheit ",
		refileMovedAfterUnit: " gehören; sie werden dort gezeigt.",
		pageLinkText: "Seite {page} ({host})",
		pageLinkAria: "Seite {page} ({host}) – {docLabel} öffnen",
		lineLinkText: "Zeile {line} ({host})",
		lineLinkAria: "Zeile {line} ({host}) – {docLabel} öffnen",
		dataPageLink: "Vollständiger Hinweis auf der Datenseite",
		dataPageLinkAria: "Vollständiger Hinweis auf der Datenseite ({docLabel})",
		markAlt: "enthält korrigierte Zahlen",
		chartLegend: "korrigierte Zahlen",
		detailOne: "{docLabel}: 1 Korrektur",
		detailMany: "{docLabel}: {count} Korrekturen",
		docCorrectionsCount: "Korrekturen",
		docHeldBackListHeading: "Zurückgehaltene Tabellen:",
		docCorrectionsListHeading: "Korrekturen am Originaldokument:",
		printedWholeResultDiff:
			"Im {docLabel} addieren sich die Teilpläne für {year} auf {unitsTotal} {measure}; der gedruckte Gesamtergebnisplan weist {printedTotal} aus (Differenz: {diff}).",
		printedWholeMeasureIncome: "Einnahmen",
		printedWholeMeasureExpenses: "Ausgaben",
		printedWholeMeasureResult: "Ergebnis",
		printedWholeFinancialMissing:
			"Im {docLabel} stehen diese Zeilen nur im gedruckten Gesamtfinanzplan ({items}), nicht in den Teilplänen.",
		printedWholeFinancialDiff:
			"Im {docLabel} weicht die Summe der Teilpläne für {year} vom gedruckten Gesamtfinanzplan ab ({items}).",
		printedWholeFinancialItem: "{label}: {printed}",
		printedWholeFinancialDiffItem: "{label}: gedruckt {printed}, Summe der Teilpläne {units} (Differenz: {diff})",
		docShortPlan: "Plan",
		docShortAccounts: "Jahresabschluss",
		docShortSupplement: "Nachtrag",
		foldAmendOneWithDelta: "Eine Angabe im {docShort} ist berichtigt ({delta})",
		foldAmendOne: "Eine Angabe im {docShort} ist berichtigt",
		foldRefileOne: "Eine Zuordnung im {docShort} ist berichtigt",
		foldRefileMany: "Zuordnungen im {docShort} sind berichtigt",
		foldZeroTableOne: "Eine Tabelle im {docShort} ist berichtigt: als 0 € gezeigt",
		foldZeroTableMany: "{count} Tabellen im {docShort} sind berichtigt: als 0 € gezeigt",
		zeroTableBeforePage: "Im {docLabel} (",
		zeroTableAfterPage: ") steht der gesamte Haushalt statt 0 €.",
		zeroTableTableRow: "{statement} (ganze Tabelle)",
		zeroTablePrintedWhole: "Gesamthaushalt",
		zeroTablePrintedSummary: "Gesamthaushalt ({summary})",
		foldMany: "{count} Angaben im {docShort} sind berichtigt",
		foldManyWithDelta: "{count} Angaben im {docShort} sind berichtigt ({delta})",
		foldYearsSummary: "Berichtigte Angaben: {years}",
		foldGeneric: "Zahlen sind berichtigt",
		foldWholeDiffSummary: "Abweichung zur gedruckten Gesamtsumme",
		foldShortFormUnchanged: "Die gerundete Hauptzahl ändert sich nicht.",
		foldHeadlineChanged: "Dadurch ändert sich die angezeigte Hauptzahl.",
		sourceCorrectedSuffix: "{source}, berichtigt",
		tableColRow: "Zeile",
		tableColPrinted: "Gedruckt",
		tableColShown: "Gezeigt",
		tableColPage: "PDF-Seite",
		tableAriaLabel: "Berichtigte Zeilen aus dem Originaldokument",
		refileTableRow: "{statement} · {unitName}",
		amendTableRowWithLabel: "Zeile {row}: {label}",
		amendTableRowPlain: "Zeile {row}",
		amendTableRowItem: "Zeile {row} ({item}): {label}",
		amendTableRowItemPlain: "Zeile {row} ({item})",
		affectedUnitsPrefix: "Betroffene Einheiten:",
	},
	chartTextures: {
		actual: "tatsächlich (gefüllt)",
		provisional: "vorläufiges Ergebnis (gefüllt)",
		actualMixed: "tatsächlich / vorläufiges Ergebnis (gefüllt)",
		plan: "geplant (Umriss)",
		planning: "Finanzplanung (gestrichelt)",
	},
	overview: {
		heading: "Wie viel Geld gibt {municipality} aus – und wofür?",
		searchLandmarkLabel: "Suche im Haushalt",
		searchLabel: "Im Haushalt suchen",
		searchPlaceholder: "Aufgabe, Steuer oder Begriff suchen …",
		searchSubmit: "Suchen",
		showBarLabel: "Bereiche im Haushalt {year}",
		cardIncomeLabel: "Einnahmen",
		cardExpensesLabel: "Ausgaben",
		cardResultLabel: "Ergebnis",
		planCardHeading: "Der Haushalt {year} · geplant",
		planCardExpensesLabel: "Ausgaben, geplant",
		planCardIncomeLabel: "Einnahmen, geplant",
		planCardResultLabel: "Ergebnis, geplant",
		planCardSurplus: "geplanter Überschuss (mit Zinsen und internen Verrechnungen)",
		planCardDeficit: "geplanter Fehlbetrag (mit Zinsen und internen Verrechnungen)",
		planCardBalanced: "geplant ausgeglichen",
		planCardPlanningDeficit: "Planung bis {lastYear}: Fehlbetrag {amount}",
		planCardPlanningSurplus: "Planung bis {lastYear}: Überschuss {amount}",
		planCardPlanningBalanced: "Planung bis {lastYear}: ausgeglichen ({amount})",
		cardRemainderInterest: "dazu Zinsen: {amount}",
		cardRemainderInternal: "dazu interne Verrechnungen: {amount}",
		cardRemainderBoth: "dazu Zinsen und Verrechnungen: {amount}",
		cardRemainderOther: "dazu Zinsen und weitere Posten: {amount}",
		actualCardHeading: "Das neueste Ergebnis: {year} · tatsächlich",
		actualCardHeadingProvisional: "Das neueste Ergebnis: {year}, vorläufiges Ergebnis",
		actualCardExpensesLabel: "Ausgaben, tatsächlich",
		actualCardExpensesLabelProvisional: "Ausgaben, vorläufiges Ergebnis",
		actualCardExpensesLabelWithTechnical: "Ausgaben, tatsächlich",
		actualCardExpensesLabelWithTechnicalProvisional: "Ausgaben, vorläufiges Ergebnis",
		actualCardPlannedLabel: "Geplant waren ({year})",
		actualCardPlannedPrefix: "Ausgaben geplant:",
		actualCardDiffLabel: "Abweichung vom Plan",
		actualCardDiffLess: "{amount} weniger",
		actualCardDiffMore: "{amount} mehr",
		actualCardDiffSame: "wie geplant",
		actualCardResultPlannedDeficit: "Geplant war ein Fehlbetrag von {planned}",
		actualCardResultPlannedSurplus: "Geplant war ein Überschuss von {planned}",
		actualCardResultPlannedBalanced: "Geplant war ein ausgeglichenes Ergebnis",
		actualCardResultDiffBetter: "{prefix} – das Ergebnis ist {diff} besser.",
		actualCardResultDiffWorse: "{prefix} – das Ergebnis ist {diff} schlechter.",
		actualCardResultDiffSame: "{prefix} – genau wie geplant.",
		actualCardSourceCaveat: "laut Haushaltsplan {planYear}, vorläufig",
		actualCardSourceAccounts: "laut Jahresabschluss {year}",
		cardYearLink: "Zum Jahr {year}",
		yearsHeading: "Die Jahre im Überblick",
		yearsTableSummary: "Alle Jahre als Tabelle",
		chartCaptionTitle: "Ausgaben nach Haushaltsjahr (nicht preisbereinigt)",
		chartLegendHeldBack: "unvollständig (Tabellen zurückgehalten)",
		chartAltPrefix: "Säulendiagramm der Ausgaben nach Haushaltsjahr, nicht preisbereinigt:",
		chartPointActual: "tatsächlich {amount}",
		chartPointProvisional: "vorläufiges Ergebnis {amount}",
		chartPointPlanned: "geplant {amount}",
		chartPointPlanning: "Finanzplanung – noch nicht beschlossen {amount}",
		planningNote:
			"Die gestrichelten Jahre zeigen die Finanzplanung – noch nicht beschlossen: eine unverbindliche Vorschau auf die kommenden Jahre.",
		planningGlossaryTerm: "Finanzplanung",
		accountingSwitchNote:
			"Jahre vor {year} sind nicht vergleichbar: Zum {date} hat die Gemeinde von der Kameralistik auf die Doppik umgestellt ({source}).",
		sourcePlanPlanning: "Haushaltsplan {planYear} (Finanzplanung – noch nicht beschlossen)",
		tableRegionLabel: "Tabelle der Haushaltsjahre",
		tableCaption:
			"Ausgaben je Haushaltsjahr: tatsächliche Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Haushaltspläne (nicht preisbereinigt).",
		tableCaptionProvisional:
			"Ausgaben je Haushaltsjahr: vorläufige Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Haushaltspläne (nicht preisbereinigt).",
		tableCaptionMixed:
			"Ausgaben je Haushaltsjahr: Ergebnisse, geplante Ansätze, Abweichung innerhalb desselben Jahres und gelesene Dokumente (nicht preisbereinigt).",
		tableColYear: "Jahr",
		tableColActual: "tatsächlich",
		tableColProvisional: "vorläufiges Ergebnis",
		tableColActualMixed: "Ergebnis",
		tableCellProvisionalTag: "vorläufig",
		tableColPlanned: "geplant",
		tableColPerCapita: "je Einwohnerin und Einwohner (Ist, sonst Plan)",
		tableColPerCapitaProvisional: "je Einwohnerin und Einwohner (vorl. Ergebnis, sonst Plan)",
		tableColPerCapitaMixed: "je Einwohnerin und Einwohner (Ergebnis, sonst Plan)",
		tableColDiff: "Abweichung",
		tableColSources: "gelesen aus",
		tableDecadeSummary: "{decade}er ({count})",
		tableDecadeCaption: "Haushaltsjahre der {decade}er",
		heldBackShortAlt: "unvollständig",
		heldBackTableOne: "1 Tabelle",
		heldBackTableMany: "{count} Tabellen",
		heldBackResultOne: "1 Teilergebnisplan",
		heldBackResultMany: "{count} Teilergebnispläne",
		heldBackFinancialOne: "1 Teilfinanzplan",
		heldBackFinancialMany: "{count} Teilfinanzpläne",
		heldBackCountWithParts: "{total}: {parts}",
		heldBackDetailOne: "Haushaltsplan {planYear}: 1 Tabelle zurückgehalten",
		heldBackDetailMany: "Haushaltsplan {planYear}: {count} Tabellen zurückgehalten",
		heldBackDetailDoc: "{docLabel}: {detail} zurückgehalten",
		heldBackDiffAlt: "Abweichung beruht auf unvollständigen Daten; kein Prozentwert ausgewiesen",
		planYearNoResultYet: "Planjahr, noch kein Ergebnis",
		planYearNoDiffYet: "Planjahr, noch keine Abweichung",
		sourcePlanActual: "laut Haushaltsplan {planYear}, vorläufig",
		sourceAccounts: "laut Jahresabschluss {year}",
		sourcePlanPlanned: "Haushaltsplan {planYear}",
		csvColYear: "Jahr",
		csvColActual: "Tatsächlich (EUR)",
		csvColProvisional: "Vorläufiges Ergebnis (EUR)",
		csvColActualMixed: "Ergebnis (EUR)",
		csvColPlanned: "Geplant (EUR)",
		csvColDiffEur: "Abweichung (EUR)",
		csvColDiffPct: "Abweichung (%)",
		csvColSources: "Gelesen aus",
		areasHeadingPlanned: "Wofür {year}? (geplant)",
		areasHeadingActual: "Wofür {year}? (tatsächlich)",
		areasHeadingProvisional: "Wofür {year}? (vorläufiges Ergebnis)",
		askAiPrompt: "Lieber fragen?",
		askAiLink: "KI fragen",
		areasExplainer:
			"Produktbereiche und Produktgruppen ordnen die Aufgaben nach der Vorgabe des Landes. Wählen Sie einen Eintrag, um tiefer in den Haushalt zu gehen.",
		areasYearLink: "Das ganze Jahr {year} ansehen",
		topicsHeading: "Häufig gesucht",
		questionsPrompt: "Antworten auf die wichtigsten Fragen:",
		questionsLink: "Häufige Fragen",
		trendLinkPrefix: "Als Tabelle und nach Aufgaben:",
		trendLink: "Über die Jahre",
		sourceLinePrefix: "Quelle:",
		sourceLinePlan: "Haushaltsplan {planYear}",
		sourceLineAccounts: "Jahresabschluss {year}",
		sourceLineDataLink: "Quellen und Daten",
		sourceLineCsvLink: "Tabelle als CSV herunterladen",
	},
	totalsStrip: {
		ariaLabel: "Gesamtzahlen {year} ({basis})",
		basisPlanned: "geplant",
		basisActual: "tatsächlich",
		basisProvisional: "vorläufiges Ergebnis",
		incomeLabel: "Einnahmen · {year}, {basis}",
		expensesLabel: "Ausgaben · {year}, {basis}",
		resultLabel: "Ergebnis · {year}, {basis}",
		resultSurplus: "Überschuss",
		resultDeficit: "Fehlbetrag",
		resultBalanced: "ausgeglichen",
		bridgeInternal: "dazu interne Verrechnungen: {amount}",
		bridgeInterest: "dazu Zinsen: {amount}",
		bridgeBoth: "dazu interne Verrechnungen und Zinsen: {amount}",
		bridgeOther: "dazu weitere Posten: {amount}",
	},
	lensView: {
		lensControlLabel: "Gliederung wählen",
		eyebrowWithCode: "{kind} {code}",
		eyebrowPlain: "{kind}",
		notReported: "nicht ausgewiesen",
		unassignedSingleNote: "im Plan ohne Zuordnung",
		unitDetailLink: "Zum Teilplan dieser Einheit ({unitName})",
		ringOrdinaryExpensesNote:
			"Darstellung und Anteile zeigen die laufenden Ausgaben ohne interne Verrechnungen — nur diese addieren sich ohne Doppelzählung zur Gesamtsumme des Plans.",
		accountsPlanOnlyNote:
			"Der veröffentlichte Jahresabschluss {year} schlüsselt das Jahr nur nach Arten auf, nicht nach Aufgabe oder Zuständigkeit; die Aufteilung oben zeigt deshalb den Haushaltsplan {sourcePlanYear} (geplant).",
		accountsPlanDiffNote: {
			task: "Die Aufteilung nach Aufgaben beruht auf dem vorläufigen Ergebnis laut Haushaltsplan {sourcePlanYear} ({planExact}); der Jahresabschluss {year} weist {accountsExact} aus (Differenz: {diffExact}).",
			department:
				"Die Aufteilung nach Zuständigkeiten beruht auf dem vorläufigen Ergebnis laut Haushaltsplan {sourcePlanYear} ({planExact}); der Jahresabschluss {year} weist {accountsExact} aus (Differenz: {diffExact}).",
		} satisfies Record<LensId, string>,
		childrenHeadingNode: "Woraus besteht „{nodeName}“?",
		modes: {
			planned: {
				nodeHeading: "Wohin fließt {year} das Geld für „{nodeName}“?",
			},
			actual: {
				nodeHeading: "Wohin floss {year} das Geld für „{nodeName}“?",
			},
		} satisfies Record<
			FigureMode,
			{
				nodeHeading: string;
			}
		>,
	},
	unitView: {
		eyebrowKey: "Schlüssel {key}",
		eyebrowCode: "Produktrahmen {code}",
		eyebrowInArea: "{kind} im Bereich {area}",
		assignedCodeNote:
			"Zuordnung: Der Haushaltsplan {planYear} druckt hier keinen Produktrahmen-Schlüssel; anhand der Planangaben unter {code} eingeordnet.",
		trailTaskPrefix: "Nach Aufgabe:",
		trailDepartmentPrefix: "Nach Zuständigkeit:",
		trailAlsoPrefix: "auch erreichbar über:",
		showEmptyRows: "Auch leere Zeilen zeigen ({count})",
		noResultPlanNote: "Für diese Einheit liegt im freigegebenen Datensatz kein Teilergebnisplan vor.",
		chartSectionHeading: "Einnahmen und Ausgaben nach Jahren",
		chartCaptionHeading: "Einnahmen und Ausgaben nach Spalte",
		chartCaptionLegend:
			"Je Spalte stehen Einnahmen links und Ausgaben rechts. Vorläufige Ergebnisse sind gefüllt, geplante Ansätze umrandet und Finanzplanungsjahre gestrichelt.",
		chartIncomeLegend: "Einnahmen",
		chartExpensesLegend: "Ausgaben",
		childrenHeading: "Untergeordnete Einheiten",
		childrenIntro: "Der Haushaltsplan weist unterhalb dieser Einheit die folgenden Teilpläne aus:",
		tablesHeading: "Tabellen aus dem Haushaltsplan",
		tableJumpNav: "Zu einer Tabelle springen",
		tableAmountsUnit: "Beträge in Euro",
		tableAccountsFromPortal: "einzelne Konten aus den Daten des Haushaltsportals, nicht im PDF",
		tableCaptionPart: "Teil {part}",
		tableCaptionDetailed: "Teil {part}, aufgeschlüsselt",
		tableRowHeader: "Zeile",
		tableItemHeader: "Konto/Position",
		tableGroupsHeader: "Kontengruppe",
		tableLabelHeader: "Bezeichnung",
		tablePageHeader: "PDF-Seite",
		tableNotSummedTag: "nicht summiert",
		tableTotalSrPrefix: "Summe",
		csvLabel: "Diese Tabelle als CSV herunterladen",
		csvLabelTable: "{caption} als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro, eine Zeile je Tabellenzeile)",
		checks: {
			exact: "Geprüft: Alle gedruckten Summen dieser Tabelle wurden nachgerechnet und stimmen exakt.",
			rounding:
				"Geprüft: Alle gedruckten Summen dieser Tabelle wurden nachgerechnet; geringfügige Abweichungen liegen im Rahmen der Rundung von Cent auf ganze Euro.",
			sums_only:
				"Teilweise geprüft: Die in der Quelle angegebenen Summen wurden nachgerechnet und stimmen; eine Vorlage des Landes zum Vergleich gibt es nicht.",
			unchecked: "Ungeprüft: Die Quelle ist eine einfache Liste ohne Vorlage des Landes und ohne gedruckte Summen.",
		} satisfies Record<Check, string>,
		modes: {
			planned: {
				heading: "Wie viel plant {municipality} {year} für „{unitName}“?",
				shareNestedSentence:
					"{unitName} macht {shareOfParent} von {parentName} und {shareOfWhole} der geplanten Ausgaben des gesamten Haushalts {year} aus.",
				shareTopSentence: "{unitName} macht {shareOfWhole} der geplanten Ausgaben des gesamten Haushalts {year} aus.",
				chartAltSentence:
					"Säulendiagramm der Einnahmen und Ausgaben von {unitName} über die Spalten {years}; für {year} sind {income} Einnahmen und {expenses} Ausgaben geplant.",
			},
			actual: {
				heading: "Wie viel hat {municipality} {year} für „{unitName}“ ausgegeben?",
				shareNestedSentence:
					"{unitName} machte {shareOfParent} von {parentName} und {shareOfWhole} der vorläufigen Ausgaben des gesamten Haushalts {year} aus.",
				shareTopSentence:
					"{unitName} machte {shareOfWhole} der vorläufigen Ausgaben des gesamten Haushalts {year} aus.",
				chartAltSentence:
					"Säulendiagramm der Einnahmen und Ausgaben von {unitName} über die Spalten {years}; für {year} fielen laut vorläufigem Ergebnis {income} Einnahmen und {expenses} Ausgaben an.",
			},
		} satisfies Record<
			FigureMode,
			{
				heading: string;
				shareNestedSentence: string;
				shareTopSentence: string;
				chartAltSentence: string;
			}
		>,
	},
	pages: {
		data: {
			heading: "Quellen und Daten",
			lead: "Hier stehen der Veröffentlichungsstand, die eingelesenen Originaldokumente und alle Adressen der Lese-Schnittstelle (API).",
			jumpNavLabel: "Abschnitte auf dieser Seite",
			releaseHeading: "Aktuelle Veröffentlichung",
			releaseLabel: "Release",
			releaseDate: "Veröffentlicht am",
			releaseLicence: "Datenlizenz",
			releaseArs: "Amtlicher Regionalschlüssel (ARS)",
			yearsHeading: "Haushaltsjahre im Überblick",
			yearsCaption:
				"Für jedes Haushaltsjahr nennt diese Tabelle den besten verfügbaren Wert und den Haushaltsplan, aus dem er gelesen wird.",
			yearsCaptionWithAccounts:
				"Für jedes Haushaltsjahr nennt diese Tabelle den besten verfügbaren Wert und das Dokument, aus dem er gelesen wird.",
			yearsRegionLabel: "Tabelle der Haushaltsjahre",
			yearsColYear: "Haushaltsjahr",
			yearsColBest: "Bester Wert",
			yearsColPlan: "Gelesen aus",
			yearsSourcePlan: "Haushaltsplan {planYear}",
			yearsSourcePlanActual: "laut Haushaltsplan {planYear}, vorläufig",
			yearsSourceAccounts: "laut Jahresabschluss {year}",
			checksHeading: "Prüfungen der Jahresabschlüsse",
			checksLead:
				"Für jeden Jahresabschluss vergleichen wir die Gesamtsummen mit der vorläufigen Ergebnis-Spalte späterer Haushaltspläne und prüfen, ob der folgende Jahresabschluss dasselbe Vorjahresergebnis abdruckt.",
			checksCaption:
				"Vergleich der Jahresabschlüsse mit Haushaltsplänen (Plan minus Abschluss in ganzen Euro) und Prüfung der Vorjahreskette auf den Cent.",
			checksRegionLabel: "Tabelle der Prüfungen zu den Jahresabschlüssen",
			checksColYear: "Jahr",
			checksColPlan: "Verglichener Haushaltsplan",
			checksColIncomeDiff: "Erträge (Differenz)",
			checksColExpensesDiff: "Aufwendungen (Differenz)",
			checksColResultDiff: "Ergebnis (Differenz)",
			checksColPrevYear: "Vorjahreskette",
			checksNoPlanComparison: "kein Haushaltsplan mit Ergebnis-Spalte",
			checksPrevYearNone: "kein früherer Jahresabschluss in dieser Veröffentlichung",
			checksPrevYearMatches: "stimmt mit {priorYear} auf den Cent überein",
			checksPrevYearDiffers:
				"weicht von {priorYear} ab (Erträge {incomeDiff}, Aufwendungen {expensesDiff}, Ergebnis {resultDiff})",
			documentsHeading: "Eingelesene Originaldokumente",
			docsRegionLabel: "Tabelle der eingelesenen Originaldokumente",
			docsCaption:
				"Alle eingelesenen Haushaltspläne und Jahresabschlüsse, absteigend nach Jahr geordnet (innerhalb eines Jahres Plan vor Jahresabschluss).",
			docsColDocument: "Dokument",
			docsColYear: "Jahr",
			docsColPages: "Seiten",
			docsColTables: "Tabellen und Korrekturen",
			docsColLink: "Originaldokument",
			docsTablesReleasedShort: "{count} freigegeben",
			docsTablesHeldBackShort: "{count} zurückgehalten",
			docsTablesHeldBackDetail: "{detail} zurückgehalten",
			docsCorrectionsShortOne: "1 Korrektur",
			docsCorrectionsShortMany: "{count} Korrekturen",
			docsUnreadableTaxShortOne: "Steuerübersicht nicht lesbar",
			docsUnreadableTaxShortMany: "{count} Steuerübersichten nicht lesbar",
			docsSkippedShortOne: "1 Tabellenseite nicht eingelesen",
			docsSkippedShortMany: "{count} Tabellenseiten nicht eingelesen",
			docsShaSummary: "Prüfsummen (SHA-256) der gelesenen Dateien anzeigen ({count})",
			docsDetailsHeading: "Zurückgehaltene Tabellen und Korrekturen je Dokument",
			docsDetailsHeadingNoHeldBack: "Korrekturen und Hinweise je Dokument",
			docUnreadableTaxHeading: "Nicht maschinenlesbare Steuerübersicht (§ 6 Abs. 1 Nr. 1 GemHVO):",
			docUnreadableTaxEntry:
				"Die Steuer- und Umlagenübersicht auf {pageLink} liegt im Originaldokument nicht als lesbarer Text vor (z. B. als Bild eingebettet) und konnte daher nicht automatisch eingelesen werden.",
			docSkippedLine: "Nicht als Tabelle eingelesen: {parts}.",
			docSkippedMemoOne: "1 nachrichtliche Seite",
			docSkippedMemoMany: "{count} nachrichtliche Seiten",
			docSkippedProjectListOne: "1 Seite Teilfinanzplan B (Maßnahmenlisten)",
			docSkippedProjectListMany: "{count} Seiten Teilfinanzplan B (Maßnahmenlisten)",
			docSkippedOtherOne: "1 nicht eingelesene Tabellenseite",
			docSkippedOtherMany: "{count} nicht eingelesene Tabellenseiten",
			docKind: "Dokumentart",
			docPlanYear: "Haushaltsjahr",
			docClosingYear: "Abschlussjahr",
			docPages: "Umfang",
			docFetched: "Abgerufen am",
			docSourceDate: "Datei auf dem Server zuletzt geändert",
			docSupplementLink: "Alle Änderungen im {ordinal} Nachtrag {year} ansehen",
			docTablesReleased: "Freigegebene Tabellen",
			docTablesHeldBack: "Zurückgehaltene Tabellen",
			docSha256: "SHA-256 der gelesenen Datei",
			downloadsHeading: "Datensatz-Dateien",
			downloadsIntro:
				"Die vollständigen Dateien dieser Veröffentlichung stehen zum Herunterladen bereit (Lizenz: {licence}); einzelne Tabellen lassen sich zusätzlich auf jeder Einheitsseite als CSV speichern.",
			datasetFiles: {
				"amounts.csv":
					"Alle gültigen Beträge (inkl. angewandter Nachtragshaushalte) als flache Tabelle mit einer Zeile je Betrag in ganzen Euro; Spalten für Nachträge: supplement, replaced_amount_eur, replaced_document_sha256, replaced_page und supplement_derived.",
				"amounts.parquet":
					"Alle gültigen Beträge (inkl. angewandter Nachtragshaushalte) im spaltenorientierten Parquet-Format mit den Nachtragsspalten supplement, replaced_amount_eur, replaced_document_sha256, replaced_page und supplement_derived.",
				"units.csv": "Alle Einheiten dieser Veröffentlichung mit Schlüssel, Rahmen-Code, Bezeichnung und Zuordnung.",
				"documents.csv":
					"Alle eingelesenen Originaldokumente (Haushaltspläne, Nachtragshaushalte mit den Spalten supplement und source_date sowie Jahresabschlüsse) mit offizieller Adresse, SHA-256-Prüfsumme, Umfang und Tabellenzahlen.",
				"tax_overview.csv":
					"Mehrjährige Übersicht über Steuereinnahmen, wichtigste Finanzzuweisungen und Umlagen (§ 6 Abs. 1 Nr. 1 GemHVO) aus den Vorberichten aller freigegebenen Pläne und Nachträge, geprüft gegen die Jahresabschlüsse.",
				"schedule_tables.csv":
					"Metadaten jeder eingelesenen gesetzlichen Übersicht (Titel, Rechtsgrundlage, Einheit, Prüfstatus, Fehlanzeigen und Fußnoten) je Dokument.",
				"schedules.csv":
					"Gesetzliche Übersichten zu Schulden, Rücklagen, Rückstellungen, Verpflichtungsermächtigungen und nachrichtlichen Finanzrechnungszeilen aus Plänen, Nachträgen und Jahresabschlüssen.",
				"schedule_checks.csv":
					"Bei der Freigabe gespeicherte Summen-, Abgleichs- und Übergangsprüfungen der gesetzlichen Übersichten.",
				"datapackage.json": "Frictionless-Data-Paketbeschreibung mit Spaltentypen und Bezügen zu den CSV-Dateien.",
				"manifest.json":
					"Maschinenlesbare Beschreibung der Veröffentlichung mit Stand, Lizenz, Dateiliste und Prüfsummen.",
				"LICENSE.txt": "Lizenzhinweis ({licence}) mit Verweis auf den Lizenztext und der erbetenen Quellenangabe.",
			} as Record<string, string>,
			datasetFileFallback: "Datei dieser Veröffentlichung.",
			apiHeading: "Adressen der Lese-Schnittstelle (eingefrorene Antworten)",
			apiIntro:
				"Diese Dateien werden je Veröffentlichung eingefroren bereitgestellt; ein eigener API-Server läuft derzeit noch nicht. Jede Adresse liefert eine statische JSON-Datei derselben Struktur, wie sie eine laufende Schnittstelle ausgeben würde.",
			apiSearchNote:
				"Suche und Filterung folgen, sobald eine laufende Schnittstelle betrieben wird. Bis dahin enthält amounts.csv jeden freigegebenen Betrag dieser Veröffentlichung.",
			apiStabilityNote:
				"Neuester Stand: {latestPrefix} (API: {latestApiPrefix}); zum Zitieren die unveränderliche Release-Adresse {labelledPrefix} nutzen. Die Schnittstelle beginnt mit /v1/ – bei grundlegenden Änderungen kommt /v2/ dazu und /v1/ bleibt.",
			latestAddressNote:
				"Neuester Stand: {latestPrefix} (API: {latestApiPrefix}); zum Zitieren die unveränderliche Release-Adresse {labelledPrefix} nutzen.",
			openApiDesc: "Beschreibt die Lese-Schnittstelle und den Aufbau jeder Antwort.",
			llmsTxtDesc: "Fasst die Daten und alle wichtigen Adressen für Programme zusammen.",
			apiEndpointDescriptions: {
				budgets: "Listet alle Gemeinden dieser Veröffentlichung mit ihren freigegebenen Haushaltsjahren auf.",
				budget:
					"Liefert alle freigegebenen Haushaltspläne dieser Gemeinde samt Dokumenten, Gesamtsummen und Zuordnung der Haushaltsjahre.",
				documents: "Nennt alle eingelesenen Originaldokumente mit offizieller Adresse, Prüfsumme und Tabellenzahlen.",
				taxOverview:
					"Liefert die mehrjährige Übersicht über Steuern, wichtigste Finanzzuweisungen und Umlagen aus den Vorberichten (§ 6 Abs. 1 Nr. 1 GemHVO), geprüft gegen die Jahresabschlüsse.",
				accounts:
					"Liefert einen einzelnen Jahresabschluss mit seinen Spalten, der Ergebnis- und Finanzrechnung nach Art sowie den Prüfungen über Dokumente hinweg.",
				plan: "Enthält einen einzelnen Haushaltsplan (Stand inkl. Nachtragshaushalte) mit seinen Spalten, Gesamtsummen und verfügbaren Sichten.",
				originalPlan:
					"Enthält den ursprünglich beschlossenen Haushaltsplan vor Anwendung von Nachtragshaushalten (`x-frozen: when-supplemented`).",
				lens: "Liefert den vollständigen Baum eines Haushaltsplans (gültiger Stand) unter einer Sicht (task oder department).",
				originalLens:
					"Liefert den vollständigen Baum des ursprünglich beschlossenen Haushaltsplans unter einer Sicht (`x-frozen: when-supplemented`).",
				unit: "Gibt eine einzelne Haushaltseinheit mit beiden Pfaden, Unter-Einheiten und allen Tabellenzeilen zurück.",
			},
			population: {
				heading: "Bevölkerungsdaten (eigener Datensatz)",
				lead: "Die amtlichen Einwohnerzahlen werden als eigener Datensatz veröffentlicht und erst beim Bau der Seiten mit dem Haushalt verknüpft.",
				sourceLabel: "Amtliche Quelle",
				publisherLabel: "Herausgebende Stelle",
				coverageLabel: "Stichtage im Datensatz",
				coverageRange: "{firstDate} bis {lastDate} ({count} Stichtage)",
				sourceLinkLabel: "„{title}“ bei der herausgebenden Stelle öffnen ({host})",
				sourceFilesSummary: "Originaldateien bei der herausgebenden Stelle ({count})",
				sourceFileLinkLabel: "{date}: {file} ({host})",
				sourceChangeNote:
					"Bearbeitung: Zahlen für die Gemeinde ausgewählt und je Einwohnerin und Einwohner umgerechnet.",
				downloadsHeading: "Dateien der Bevölkerungsdaten",
				downloadsIntro:
					"Die vollständigen Dateien dieser Veröffentlichung der Bevölkerungsdaten stehen zum Herunterladen bereit (Lizenz: {licence}).",
				fileLinkAriaLabel: "{fileName} (Bevölkerungsdaten)",
				datasetFiles: {
					"population.csv": "Alle veröffentlichten amtlichen Einwohnerzahlen als flache CSV-Tabelle je Stichtag.",
					"population.parquet":
						"Alle veröffentlichten amtlichen Einwohnerzahlen im spaltenorientierten Parquet-Format.",
					"datapackage.json": "Frictionless-Data-Paketbeschreibung der Bevölkerungsdaten mit Spaltentypen.",
					"manifest.json":
						"Maschinenlesbare Beschreibung der Bevölkerungs-Veröffentlichung mit Stand, Lizenz, Dateiliste und Prüfsummen.",
					"LICENSE.txt":
						"Lizenzhinweis ({licence}) für die Bevölkerungsdaten mit der erbetenen Quellenangabe der herausgebenden Stelle.",
				} as Record<string, string>,
				apiHeading: "Eingefrorene Antworten der Bevölkerungsdaten",
				openApiDesc: "OpenAPI-Beschreibung der Bevölkerungs-API mit eingefrorenem Server-Präfix.",
				apiEndpointDescriptions: {
					areas: "Listet alle Gebiete dieser Veröffentlichung mit frühestem und neuestem Stichtag auf.",
					area: "Liefert alle veröffentlichten amtlichen Einwohnerzahlen dieser Gemeinde je Stichtag samt Zensus-Grundlage und Quellenverweis.",
				},
			},
			financeStats: {
				heading: "Amtliche Finanzstatistik (eigener Datensatz)",
				lead: "Die Kennzahlen der amtlichen Finanzstatistik stammen von externen Stellen und werden als eigener Datensatz getrennt vom Haushalt der Gemeinde veröffentlicht.",
				sourcesHeading: "Quellen dieses Datensatzes",
				publisherLabel: "Herausgebende Stelle",
				coverageLabel: "Jahre im Datensatz",
				coverageRange: "{firstYear} bis {lastYear} ({count} Kennzahlen)",
				sourceLinkLabel: "„{title}“ bei der herausgebenden Stelle öffnen ({host})",
				sourceFilesSummary: "Originaldateien bei der herausgebenden Stelle ({count})",
				sourceChangeNote:
					"Bearbeitung: Zahlen für die Gemeinde ausgewählt, nach Kennzahlen geordnet und für Diagramme aufbereitet.",
				downloadsHeading: "Dateien der amtlichen Finanzstatistik",
				breaksHeading: "Dokumentierte Brüche in den Zeitreihen",
				breaksIntro:
					"Die folgenden Brüche stehen direkt in den veröffentlichten Datensätzen. Werte vor und ab einem Bruchjahr dürfen nicht als durchgängige Reihe verglichen werden:",
				breaksSeriesLabel: "{series} ({year}): {text}",
				developmentPageLink: "Über die Jahre (Zeitreihen ab {firstYear})",
				downloadsIntro:
					"Die vollständigen Dateien dieser Veröffentlichung der amtlichen Finanzstatistik stehen zum Herunterladen bereit (Gesamtlizenz: {licence}; jede Zeile nennt zusätzlich die Lizenz ihrer eigenen Quelle).",
				fileLinkAriaLabel: "{fileName} (Amtliche Finanzstatistik)",
				datasetFiles: {
					"indicators.csv":
						"Alle veröffentlichten amtlichen Finanzkennzahlen als flache CSV-Tabelle mit Quelle, Lizenz und Prüfsumme je Zeile.",
					"indicators.parquet":
						"Alle veröffentlichten amtlichen Finanzkennzahlen im spaltenorientierten Parquet-Format.",
					"datapackage.json": "Frictionless-Data-Paketbeschreibung der amtlichen Finanzstatistik mit Spaltentypen.",
					"manifest.json":
						"Maschinenlesbare Beschreibung der Veröffentlichung mit Stand, Quellen, Lizenz, Dateiliste und Prüfsummen.",
					"LICENSE.txt":
						"Lizenzhinweis ({licence}) für die amtliche Finanzstatistik mit den Quellenangaben aller enthaltenen Stellen.",
				} as Record<string, string>,
				apiHeading: "Eingefrorene Antworten der amtlichen Finanzstatistik",
				openApiDesc: "OpenAPI-Beschreibung der Finanzstatistik-API mit eingefrorenem Server-Präfix.",
				apiEndpointDescriptions: {
					areas: "Listet alle Gebiete dieser Veröffentlichung mit Quellen und abgedeckten Jahren auf.",
					area: "Liefert alle veröffentlichten amtlichen Finanzkennzahlen dieser Gemeinde nach Kennzahl und Jahr samt Bezeichnungen, Einheiten und Quellen.",
				},
			},
		},
		method: {
			heading: "Methode",
			lead: "Woher die Zahlen auf diesen Seiten kommen und wie wir sie prüfen.",
			heldBackHeading: "Zurückgehaltene Tabellen in dieser Veröffentlichung",
			heldBackIntro:
				"Manche Tabellen zeigen wir nicht: wenn ihre Summen nicht aufgehen oder wenn das Dokument dort erkennbar Falsches enthält, das wir nicht berichtigen können. Was wir berichtigen, steht in einer öffentlichen Korrekturliste. Ihre Einträge haben KI-Modelle geschrieben und gegen die Originaldokumente gelesen; ein Mensch hat sie nicht geprüft. Fehlt ein Teilergebnisplan, fehlen seine Beträge in den Summen darüber. Ein Warnzeichen steht nur dort, wo eine zurückgehaltene Tabelle eine angezeigte Summe tatsächlich verändert. Es entfällt, wenn ein Jahresabschluss oder ein anderer vollständiger Plan die Gesamtsumme des Jahres bestätigt. In dieser Veröffentlichung:",
			correctionsLink:
				"Die öffentliche Korrekturliste auf github.com ansehen (je Gemeinde eine Datei corrections.toml)",
			heldBackPlanZero: "Haushaltsplan {planYear}: 0 Tabellen zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackPlanOne: "Haushaltsplan {planYear}: 1 Tabelle zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackPlanMany: "Haushaltsplan {planYear}: {count} Tabellen zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackDocZero: "{docLabel}: 0 Tabellen zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackDocOne: "{docLabel}: 1 Tabelle zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackDocMany: "{docLabel}: {count} Tabellen zurückgehalten ({tables} Tabellen freigegeben).",
			heldBackDocWithDetail: "{docLabel}: {detail} zurückgehalten ({tables} Tabellen freigegeben).",
			accountsSections: {
				firstWithMaxDiff:
					"Für jedes Jahr zeigen wir zuerst, was wirklich eingenommen und ausgegeben wurde: das Ist-Ergebnis. Gibt es das noch nicht, zeigen wir den Plan. Wo ein Jahresabschluss vorliegt, lesen wir das Ergebnis des gesamten Haushalts direkt aus dem Jahresabschluss. Für die einzelnen Aufgaben und Ämter bleiben die Zahlen aus den Haushaltsplänen, weil die veröffentlichten Jahresabschlüsse den Haushalt nur nach Arten aufschlüsseln. Die Ergebnis-Spalten der Haushaltspläne entstehen vor dem Abschluss und sind vorläufig. In dieser Veröffentlichung wichen sie bis zu {maxDiff} vom Jahresabschluss ab. Alle Vergleiche stehen auf der Datenseite. Jahre, die nur vorausgeplant sind (Finanzplanung), sind noch nicht beschlossen. Im Jahresdiagramm sind sie gestrichelt. Sie haben keine eigene Seite und deshalb keinen Link in der Jahresliste.",
				firstZeroDiff:
					"Für jedes Jahr zeigen wir zuerst, was wirklich eingenommen und ausgegeben wurde: das Ist-Ergebnis. Gibt es das noch nicht, zeigen wir den Plan. Wo ein Jahresabschluss vorliegt, lesen wir das Ergebnis des gesamten Haushalts direkt aus dem Jahresabschluss. Für die einzelnen Aufgaben und Ämter bleiben die Zahlen aus den Haushaltsplänen, weil die veröffentlichten Jahresabschlüsse den Haushalt nur nach Arten aufschlüsseln. Die Ergebnis-Spalten der Haushaltspläne entstehen vor dem Abschluss und sind vorläufig. In dieser Veröffentlichung stimmten sie auf den Euro mit den Jahresabschlüssen überein. Alle Vergleiche stehen auf der Datenseite. Jahre, die nur vorausgeplant sind (Finanzplanung), sind noch nicht beschlossen. Im Jahresdiagramm sind sie gestrichelt. Sie haben keine eigene Seite und deshalb keinen Link in der Jahresliste.",
				firstNoComparisons:
					"Für jedes Jahr zeigen wir zuerst, was wirklich eingenommen und ausgegeben wurde: das Ist-Ergebnis. Gibt es das noch nicht, zeigen wir den Plan. Wo ein Jahresabschluss vorliegt, lesen wir das Ergebnis des gesamten Haushalts direkt aus dem Jahresabschluss. Für die einzelnen Aufgaben und Ämter bleiben die Zahlen aus den Haushaltsplänen, weil die veröffentlichten Jahresabschlüsse den Haushalt nur nach Arten aufschlüsseln. Die Ergebnis-Spalten der Haushaltspläne entstehen vor dem Abschluss und sind vorläufig. Jahre, die nur vorausgeplant sind (Finanzplanung), sind noch nicht beschlossen. Im Jahresdiagramm sind sie gestrichelt. Sie haben keine eigene Seite und deshalb keinen Link in der Jahresliste.",
				secondWithAccounts:
					"Ein Programm liest die Beträge aus den Haushaltsplänen, Nachtragshaushalten und Jahresabschlüssen, die die Gemeinde als PDF veröffentlicht. Es übernimmt sie direkt aus dem Dokument. Es schätzt nichts und nutzt keine künstliche Intelligenz. Zu jedem Betrag nennen wir das Dokument, aus dem er stammt, bei den Haushaltsplänen und Nachtragshaushalten auch die Seite im PDF, damit Sie ihn im Original nachsehen können.",
				missingWithoutAccounts: "Noch nicht enthalten sind Beträge je Einwohnerin und Einwohner.",
				missingWithoutAccountsAndPerCapita: "Diese Angaben fehlen in dieser Veröffentlichung noch:",
			},
			missingWithoutPerCapita: "Noch nicht enthalten sind die Jahresabschlüsse.",
			supplementsSection: {
				id: "supplements",
				heading: "Nachtragshaushalte – gültige Beträge und ursprünglicher Plan",
				body: "Beschließt die Gemeinde im Laufe des Jahres einen Nachtragshaushalt, ersetzen die geänderten Beträge die ursprünglichen Ansätze des Haushaltsplans. Auf allen Seiten des Portals stehen dann die aktuell gültigen Beträge. Die ursprünglich beschlossenen Beträge bleiben erhalten: An jeder geänderten Hauptzahl steht der frühere Wert, und einmal je Seite öffnet eine Zeile die Einzelheiten mit Links auf den Nachtragshaushalt und den ursprünglichen Plan. Summen höherer Ebenen, die der Nachtrag nicht eigens abdruckt, werden aus den gültigen Produkten neu berechnet und als berechnet gekennzeichnet. Jedes geänderte Jahr hat zudem eine eigene Übersichtsseite mit allen Änderungen vorher und nachher.",
				linksLead: "Übersichtsseiten der angewandten Nachtragshaushalte in dieser Veröffentlichung:",
				linkLabel: "{ordinal} Nachtragshaushalt {year} – alle Änderungen",
			},
			perCapitaSection: {
				id: "per-capita" as MethodSectionId,
				heading: "Beträge je Einwohnerin und Einwohner",
				body: "Für die Beträge je Einwohnerin und Einwohner teilen wir durch die amtliche Einwohnerzahl mit Hauptwohnsitz. Sie stammt vom Statistischen Amt, nicht aus dem eigenen Melderegister der Gemeinde. Für jedes Haushaltsjahr nehmen wir die Zahl vom 31. Dezember des Vorjahres, also den Stand zu Beginn des Jahres. Fehlt für diesen Tag noch eine amtliche Zahl, nehmen wir die neueste frühere Zahl und nennen den Stichtag auf der Seite. Für vorausgeplante Jahre ohne Beschluss nutzen wir die neueste amtliche Zahl und kennzeichnen sie. Zahlen aus späteren Tagen nutzen wir nicht, und wir schätzen nichts. Unter {limit} je Einwohnerin und Einwohner lassen wir den Wert weg.",
				licencePrefix: "Amtliche Quelle und Lizenz der Einwohnerzahlen:",
				censusBreakClause:
					"Die Einwohnerzahlen wechseln die Grundlage ({bases}). Werte vor und ab {years} bilden deshalb keine durchgängige Reihe; ein Sprung dazwischen kann allein vom Zensus stammen.",
				spaNote:
					"In einem Kurort mit vielen Zweitwohnungen halten sich mehr Menschen auf, als dort mit Hauptwohnsitz gemeldet sind. Ein Betrag je Einwohnerin und Einwohner fällt deshalb höher aus, als es der Zahl aller Menschen im Ort entspricht.",
			},
			financeStatsSection: {
				id: "finance-stats" as MethodSectionId,
				heading: "Finanzen laut amtlicher Statistik",
				body: "Die Zahlen auf der Statistikseite stammen nicht aus den Plänen der Gemeinde. Sie kommen aus {sourceCount} externen Quellen: {sources}. Diese Stellen rechnen die Meldungen der Gemeinde nach eigenen, einheitlichen Regeln um. Darum können die Werte von den Plänen und Jahresabschlüssen hier abweichen. Manchmal zählen diese Stellen andere Posten mit, runden anders oder nehmen einen anderen Tag. Beträge je Einwohnerin und Einwohner hängen zudem von der amtlichen Einwohnerzahl ab.",
				sourcesSentenceOne: "Sie kommen aus einer externen Quelle: {sources}.",
				censusClauseOne:
					"Nach der Volkszählung {years} wurde diese Einwohnerzahl neu bestimmt. Ein Sprung in diesem Jahr kann allein von der neuen Zahl kommen.",
				censusClauseMany:
					"Nach den Volkszählungen {years} wurde diese Einwohnerzahl neu bestimmt. Ein Sprung in diesen Jahren kann allein von der neuen Zahl kommen.",
				nonPublicDebtClauseOne:
					"Für {years} nennt das Statistische Amt nur Schulden bei Banken und anderen privaten Stellen. Schulden bei anderen öffentlichen Stellen fehlen dort. Darum steht {years} getrennt als nicht-öffentlicher Bereich und nie als Gesamtschuld.",
				nonPublicDebtClauseMany:
					"Für {years} nennt das Statistische Amt nur Schulden bei Banken und anderen privaten Stellen. Schulden bei anderen öffentlichen Stellen fehlen dort. Darum stehen {years} getrennt als nicht-öffentlicher Bereich und nie als Gesamtschuld.",
			},
			sections: [
				{
					id: "actual-before-plan",
					heading: "Welchen Wert ein Jahr zeigt – Ist-Ergebnis vor Plan",
					body: "Für jedes Jahr zeigen wir zuerst, was wirklich eingenommen und ausgegeben wurde: das Ist-Ergebnis. Gibt es das noch nicht, zeigen wir den Plan. Was ursprünglich geplant war, können Sie unter der Überschrift jedes Jahres aufrufen. Das Ist-Ergebnis steht in einem späteren Haushaltsplan, noch bevor der Jahresabschluss des Jahres fertig ist. Es ist deshalb vorläufig. Die endgültigen Zahlen können davon abweichen. Jahre, die nur vorausgeplant sind (Finanzplanung), sind noch nicht beschlossen. Im Jahresdiagramm sind sie gestrichelt. Sie haben keine eigene Seite und deshalb keinen Link in der Jahresliste.",
				},
				{
					id: "original-documents",
					heading: "Die Zahlen stammen aus den Original-Dokumenten",
					body: "Ein Programm liest die Beträge aus den Haushaltsplänen, die die Gemeinde als PDF veröffentlicht. Es übernimmt sie direkt aus dem Dokument. Es schätzt nichts und nutzt keine künstliche Intelligenz. Zu jedem Betrag nennen wir die Seite im PDF, damit Sie ihn im Original nachsehen können.",
				},
				{
					id: "recomputed-totals",
					heading: "Jede Summe wird nachgerechnet",
					body: "Ein Haushaltsplan enthält viele Summen. Wir rechnen jede davon nach. Nur wenn alles aufgeht, bis auf Rundungen um wenige Cent, übernehmen wir eine Tabelle unverändert. So ist sicher, dass richtig gelesen wurde. Ob die Gemeinde richtig geplant oder gerechnet hat, kann diese Prüfung nicht sagen.",
				},
				{
					id: "corrections",
					heading: "Korrekturen",
					body: "Originaldokumente widersprechen sich manchmal – zum Beispiel durch eine falsche Zahl in einer Zeile, eine verwechselte Überschrift oder zwei Zahlenstände in einem Plan. Wir ändern eine Zahl nur dann, wenn das Dokument selbst oder ein anderes veröffentlichtes Dokument den gezeigten Wert belegt. Unter der betroffenen Grafik oder Tabelle steht eine immer sichtbare, aufklappbare Zeile mit dem Wort „berichtigt“, gedrucktem und gezeigtem Wert sowie einem Link auf die Datenseite; ändert die Korrektur die gerundete Hauptzahl, steht diese Zeile an der Hauptzahl. Zahlen, deren richtigen Wert wir nicht belegen können, bleiben draußen. Manche Dokumente drucken Ausgaben mit einem Minuszeichen; wir zeigen sie einheitlich ohne.",
				},
				{
					id: "overall-totals",
					heading: "Wie die Gesamtsummen entstehen",
					body: "Die Gesamtsummen zählen wir aus den einzelnen Teilen des Haushalts zusammen. Für das Planjahr ergibt das genau die Summe, die auch im Gesamtergebnisplan steht – es sei denn, der gedruckte Gesamtergebnisplan weicht nachweislich von seinen eigenen Teilplänen ab; das steht dann auf der Datenseite. Bei älteren Jahren kann es kleine Abweichungen geben, zum Beispiel wenn die Gemeinde Aufgaben zwischen Bereichen verschoben hat.",
				},
				{
					id: "rounding",
					heading: "Rundung und kleine Euro-Abweichungen",
					body: "Auf den Seiten runden wir große Beträge zur Übersicht auf Millionen oder Tausend Euro und zeigen den genauen Wert auf Wunsch unter der Liste und in der Tabelle. Auch Prozentanteile sind einzeln gerundet und ergeben in der Summe nicht immer genau 100 %. Jahresabschlüsse und einzelne Haushaltspläne drucken Beträge auf den Cent genau; wir runden dort jede Zeile und jede Summe einzeln auf ganze Euro. Die meisten Haushaltspläne drucken gleich ganze Euro. Deshalb kann die Summe einzeln gerundeter Zeilen – etwa nach Arten oder in der Überleitung zum Ergebnis – um einige Euro von der gedruckten Gesamtsumme abweichen. Wo eine solche Rundungsdifferenz auftritt, steht der Hinweis in der Tabelle.",
				},
				{
					id: "original-names",
					heading: "Namen wie im Original",
					body: "Bezeichnungen übernehmen wir genau so, wie sie im Haushaltsplan stehen. Wir erfinden keine eigenen Kategorien.",
				},
				{
					id: "truncated-labels",
					heading: "Abgeschnittene Bezeichnungen im Haushaltsplan",
					body: "In einzelnen Tabellen druckt der Haushaltsplan lange Bezeichnungen nach 50 Zeichen abgeschnitten ab. Solche Zeilen enden hier mit „…“ – sie werden unverändert übernommen und nicht ergänzt oder geraten.",
				},
				explainMethodDe,
				{
					id: "internal-charges",
					heading: "Interne Verrechnungen innerhalb der Verwaltung",
					body: "Verrechnungen innerhalb der Verwaltung – etwa für die Nutzung von Gebäuden oder des Bauhofs – gehören zum Ergebnis einer Aufgabe, zählen aber nicht zu den laufenden Ausgaben. Darstellungen und Anteile zeigen deshalb die laufenden Ausgaben ohne interne Verrechnungen; der Betrag der internen Verrechnungen steht bei den Zahlen. Manche Übersichten im Haushaltsplan zählen sie mit und nennen deshalb höhere Beträge.",
				},
				{
					id: "income-accounts",
					heading: "Woher die einzelnen Steuern und Abgaben kommen",
					body: "Auf der Einnahmenseite schlüsseln wir Steuern, Gelder von Land und Bund, Abgaben an Kreis und Land sowie Zinsen einzeln auf. Diese Beträge stehen im Haushaltsplan bei den allgemeinen Finanzen der Gemeinde, soweit der Plan sie dort einzeln abdruckt. Auch andere Bereiche der Gemeinde können Steuern oder Fördergelder einnehmen. Deshalb kann die Gesamtsumme im ganzen Haushalt größer sein als die einzeln aufgeführten Posten. Die veröffentlichten Jahresabschlüsse nennen nur die Summen je Einnahmenart und keine einzelnen Posten.",
				},
				{
					id: "investments-loans",
					heading: "Investitionen und Kredite",
					body: "Was der laufende Betrieb kostet, steht im Ergebnisplan. Investitionen – zum Beispiel Gebäude, Straßen oder Fahrzeuge – und Kredite stehen dort nicht, sondern im Finanzplan. Deshalb zeigen wir Investitionen, Kreditaufnahmen und Tilgungen getrennt von den laufenden Ausgaben, für jedes Jahr und über alle Jahre. Wo ein Jahresabschluss vorliegt, kommen diese Beträge aus dem Jahresabschluss, sonst aus dem Haushaltsplan.",
				},
				{
					id: "units-across-years",
					heading: "Warum einzelne Ämter und Einheiten über die Jahre nicht verknüpft sind",
					body: "Seiten über mehrere Jahre gibt es für die Aufgabenbereiche, noch nicht für einzelne Ämter und Einheiten. Der Grund: Die Haushaltspläne der Gemeinde schlüsseln und benennen einzelne Einheiten und Ämter über die Jahre unterschiedlich, sodass sie sich noch nicht zuverlässig über mehrere Pläne hinweg verknüpfen lassen.",
				},
				{
					id: "missing",
					heading: "Was noch fehlt",
					body: "Noch nicht enthalten sind die Jahresabschlüsse sowie Beträge je Einwohnerin und Einwohner.",
				},
				{
					id: "independent",
					heading: "Unabhängig von der Gemeinde",
					body: "Dieses Portal ist ein unabhängiges Projekt von Bürgerinnen und Bürgern und keine offizielle Seite der Gemeinde. Verbindlich ist immer das Original-Dokument der Gemeinde.",
				},
			] as MethodSection[],
		},
		glossary: {
			heading: "Glossar",
			lead: "Die wichtigsten Begriffe aus dem kommunalen Haushaltsplan, jeweils in einem kurzen Abschnitt erklärt.",
			terms: [
				{
					id: "haushaltsplan",
					term: "Haushaltsplan",
					germanTerm: null,
					short: "Der beschlossene Plan der Gemeinde für ein Jahr: was sie einnehmen und wofür sie Geld ausgeben will.",
					definition:
						"Der Plan der Gemeinde für ein Jahr: was sie einnehmen und wofür sie Geld ausgeben will. Die Gemeindevertretung beschließt ihn.",
				},
				{
					id: "nachtragshaushalt",
					term: "Nachtragshaushalt",
					germanTerm: null,
					short:
						"Eine Änderung des laufenden Haushaltsplans, die die Gemeindevertretung im Laufe des Jahres beschließt.",
					definition:
						"Ändern sich Einnahmen, Ausgaben oder Investitionen im laufenden Jahr deutlich, beschließt die Gemeindevertretung einen Nachtragshaushalt. Seine Beträge ersetzen die ursprünglichen Ansätze als gültigen Plan; die früheren Zahlen und beide Dokumente bleiben nachvollziehbar.",
				},
				{
					id: "ergebnisplan",
					term: "Ergebnisplan",
					germanTerm: null,
					short: "Was der laufende Betrieb in einem Jahr kostet und einbringt, einschließlich Abschreibungen.",
					definition:
						"Was der laufende Betrieb in einem Jahr kostet und einbringt, einschließlich Abschreibungen. Er zeigt, ob die Gemeinde von ihrer Substanz lebt.",
				},
				{
					id: "finanzplan",
					term: "Finanzplan",
					germanTerm: null,
					short:
						"Der Plan für das Geld, das in einem Jahr ein- und ausgeht, einschließlich Investitionen und Krediten.",
					definition:
						"Der Plan für das Geld, das in einem Jahr ein- und ausgeht, einschließlich Investitionen und Krediten.",
				},
				{
					id: "ertraege",
					term: "Erträge",
					germanTerm: null,
					short: "Was der Gemeinde in einem Jahr zusteht, zum Beispiel Steuern, Zuweisungen und Gebühren.",
					definition: "Was der Gemeinde in einem Jahr zusteht, zum Beispiel Steuern, Zuweisungen und Gebühren.",
				},
				{
					id: "aufwendungen",
					term: "Aufwendungen",
					germanTerm: null,
					short:
						"Was die Gemeinde in einem Jahr verbraucht, zum Beispiel für Personal, Sachleistungen und Abschreibungen.",
					definition:
						"Was die Gemeinde in einem Jahr verbraucht, zum Beispiel für Personal, Sachleistungen und Abschreibungen.",
				},
				{
					id: "ordentlicher-haushalt",
					term: "Ordentlicher Haushalt (ordentliche Erträge und Aufwendungen)",
					germanTerm: null,
					short:
						"Der laufende Betrieb der Gemeinde – also regelmäßige Einnahmen und Ausgaben ohne Zinsen, Verrechnungen innerhalb der Verwaltung und einmalige Investitionen.",
					definition:
						"Der laufende Betrieb der Gemeinde – also regelmäßige Einnahmen und Ausgaben ohne Zinsen, Verrechnungen innerhalb der Verwaltung und einmalige Investitionen. Im Haushalt heißen diese laufenden Einnahmen ordentliche Erträge (wie Steuern, Zuweisungen und Gebühren) und die laufenden Ausgaben ordentliche Aufwendungen (wie Personal, Sachleistungen, Umlagen und Abschreibungen).",
				},
				{
					id: "ergebnis",
					term: "Ergebnis",
					germanTerm: null,
					short:
						"Was am Ende des Jahres bleibt: Erträge minus Aufwendungen, dazu Zinsen und Verrechnungen innerhalb der Verwaltung — positiv ist ein Überschuss, negativ ein Fehlbetrag.",
					definition:
						"Was am Ende des Jahres bleibt: Erträge minus Aufwendungen, dazu Zinsen und Verrechnungen innerhalb der Verwaltung. Deshalb ist es nicht einfach die Differenz der beiden Zahlen darüber. Positiv ist ein Überschuss, negativ ein Fehlbetrag.",
				},
				{
					id: "fehlbetrag-ueberschuss",
					term: "Fehlbetrag und Überschuss",
					germanTerm: null,
					short:
						"Ein Fehlbetrag entsteht, wenn die laufenden Ausgaben samt Zinsen höher sind als die Einnahmen – ein Überschuss, wenn mehr eingenommen als ausgegeben wird.",
					definition:
						"Ein Fehlbetrag entsteht, wenn die laufenden Ausgaben samt Zinsen höher sind als die Einnahmen – ein Überschuss, wenn mehr eingenommen als ausgegeben wird. Ein Fehlbetrag (Defizit) verringert das Eigenkapital: Er wird aus Rücklagen gedeckt oder in spätere Jahre vorgetragen. Ein Überschuss erhöht das Eigenkapital.",
				},
				{
					id: "ansatz",
					term: "Ansatz",
					germanTerm: null,
					short: "Der für ein Jahr geplante Betrag.",
					definition: "Der für ein Jahr geplante Betrag.",
				},
				{
					id: "ist-ergebnis",
					term: "Ist-Ergebnis",
					germanTerm: null,
					short: "Der Betrag, der in einem abgeschlossenen Jahr tatsächlich angefallen ist.",
					definition: "Der Betrag, der in einem abgeschlossenen Jahr tatsächlich angefallen ist.",
				},
				{
					id: "vorlaeufiges-ergebnis",
					term: "Vorläufiges Ergebnis",
					germanTerm: null,
					short:
						"Ein Ergebnis, das ein späterer Haushaltsplan vor dem endgültigen Jahresabschluss druckt – die Abschlusszahlen können noch abweichen.",
					definition:
						"Ein Ergebnis, das ein späterer Haushaltsplan druckt, bevor der Jahresabschluss fertig ist. Die endgültigen Zahlen des Jahresabschlusses können davon abweichen.",
				},
				{
					id: "finanzplanung",
					term: "Finanzplanung",
					germanTerm: null,
					short:
						"Die unverbindliche Vorschau auf die drei Jahre nach dem Haushaltsjahr, noch kein Beschluss über Ausgaben.",
					definition:
						"Die Vorschau auf die drei Jahre nach dem Haushaltsjahr. Sie ist eine Planung, kein Beschluss über Ausgaben.",
				},
				{
					id: "teilplan",
					term: "Teilplan",
					germanTerm: null,
					short: "Der Plan für einen Teil des Haushalts, zum Beispiel ein Produkt oder ein Amt.",
					definition: "Der Plan für einen Teil des Haushalts, zum Beispiel ein Produkt oder ein Amt.",
				},
				{
					id: "produkt",
					term: "Produkt",
					germanTerm: null,
					short:
						"Eine Leistung der Gemeinde, für die der Haushalt Erträge und Aufwendungen ausweist, zum Beispiel eine Schule oder die Feuerwehr.",
					definition:
						"Eine Leistung der Gemeinde, für die der Haushalt Erträge und Aufwendungen ausweist, zum Beispiel eine Schule oder die Feuerwehr.",
				},
				{
					id: "produktbereich-produktgruppe",
					term: "Produktbereich und Produktgruppe",
					germanTerm: null,
					short:
						"Die landesweite Ordnung der Produkte, mit der sich Aufgaben über Jahre und zwischen Gemeinden vergleichen lassen.",
					definition:
						"Die Ordnung der Produkte, die das Land für alle Gemeinden vorgibt. Damit lassen sich Aufgaben über Jahre und zwischen Gemeinden vergleichen.",
				},
				{
					id: "interne-leistungsbeziehungen",
					term: "Interne Leistungsbeziehungen",
					germanTerm: null,
					short:
						"Verrechnungen zwischen Bereichen derselben Gemeinde, etwa für Gebäude oder zentrale Dienste, die erst im Ergebnis einfließen, damit kein Betrag doppelt gezählt wird.",
					definition:
						"Verrechnungen zwischen Bereichen derselben Gemeinde, etwa für Gebäudenutzung oder zentrale Dienste. Sie fließen in das Ergebnis ein, nicht in die ordentlichen Aufwendungen, damit im Gesamthaushalt kein Betrag doppelt gezählt wird.",
				},
				{
					id: "verpflichtungsermaechtigung",
					term: "Verpflichtungsermächtigung",
					germanTerm: null,
					short:
						"Die Erlaubnis, schon jetzt Verträge für Investitionen zu schließen, die erst in späteren Jahren bezahlt werden.",
					definition:
						"Die Erlaubnis, schon jetzt Verträge für Investitionen zu schließen, die erst in späteren Jahren bezahlt werden.",
				},
				{
					id: "einwohner-amtlich",
					term: "Einwohnerinnen und Einwohner (amtlich)",
					germanTerm: null,
					short:
						"Die amtliche Zahl der Menschen mit Hauptwohnsitz in der Gemeinde zu einem Stichtag, ohne Zweitwohnungen und Gäste.",
					definition:
						"Die amtliche Zahl der Menschen mit Hauptwohnsitz in der Gemeinde zu einem Stichtag, fortgeschrieben vom Statistischen Amt auf Grundlage des jeweils letzten Zensus. Zweitwohnungen und Gäste zählen nicht mit.",
				},
				{
					id: "kernhaushalt",
					term: "Kernhaushalt",
					germanTerm: null,
					short: "Der eigentliche Haushalt der Gemeinde ohne ausgegliederte Betriebe und Gesellschaften.",
					definition:
						"Der eigentliche Haushalt der Gemeinde ohne Eigenbetriebe, Zweckverbände und kommunale Gesellschaften. Die amtliche Schuldenstatistik betrachtet zuerst diesen Kernhaushalt.",
				},
				{
					id: "hebesatz",
					term: "Hebesatz",
					germanTerm: null,
					short:
						"Der Prozentsatz, mit dem die Gemeinde bestimmt, wie hoch Grundsteuer und Gewerbesteuer vor Ort ausfallen.",
					definition:
						"Der Prozentsatz, mit dem die Gemeinde selbst bestimmt, wie hoch Grundsteuer und Gewerbesteuer vor Ort ausfallen. Ein höherer Hebesatz bedeutet höhere Steuern für Eigentümerinnen und Eigentümer sowie Betriebe.",
				},
				{
					id: "umlage",
					term: "Umlage",
					germanTerm: null,
					short:
						"Ein verpflichtender Beitrag, den die Gemeinde an den Kreis, das Amt oder das Land abführt, meist abhängig von ihrer Steuerkraft.",
					definition:
						"Ein verpflichtender Beitrag, den eine Gemeinde aus ihren laufenden Einnahmen an den Kreis, ein Amt, einen Zweckverband oder das Land abführt, etwa die Kreisumlage oder die Gewerbesteuerumlage. Die Höhe richtet sich meist nach der Steuerkraft der Gemeinde.",
				},
				{
					id: "schulden-kredite",
					term: "Schulden und Kredite",
					germanTerm: null,
					short:
						"Geliehenes Geld für Investitionen oder kurzfristige Engpässe, das die Gemeinde später mit Zinsen zurückzahlen (tilgen) muss.",
					definition:
						"Geliehenes Geld, das eine Gemeinde vor allem für größere Investitionen aufnimmt und über Jahre hinweg zurückzahlt (Tilgung). Neue Kreditaufnahmen und Tilgungen stehen im Finanzplan, die laufenden Zinsen im Ergebnisplan und der gesamte Schuldenstand in der amtlichen Statistik.",
				},
				{
					id: "kassenbestand",
					term: "Kassenbestand",
					germanTerm: null,
					short: "Das Geld, das am Jahresende tatsächlich auf den Konten und in der Kasse der Gemeinde liegt.",
					definition:
						"Das Geld, das am Jahresende tatsächlich auf den Konten und in der Kasse der Gemeinde liegt (Endbestand an Finanzmitteln im Gesamtfinanzplan und in der Gesamtfinanzrechnung).",
				},
				{
					id: "kassenkredit",
					term: "Kassenkredit",
					germanTerm: null,
					short:
						"Ein kurzfristiger Überbrückungskredit, wenn das Geld auf den laufenden Konten vorübergehend nicht ausreicht.",
					definition:
						"Ein kurzfristiger Kredit (Liquiditätskredit, kein Kredit für Investitionen), mit dem die Gemeinde pünktlich zahlt, wenn das eigene Geld dafür vorübergehend nicht reicht.",
				},
				{
					id: "uebertragene-ermaechtigungen",
					term: "Übertragene Ermächtigungen",
					germanTerm: null,
					short: "Die Erlaubnis, nicht ausgegebenes Geld später noch für denselben Zweck auszugeben.",
					definition:
						"Die Erlaubnis, nicht ausgegebenes Geld später noch für denselben Zweck auszugeben: im laufenden Betrieb bis zum Ende des folgenden Jahres, bei Investitionen in der Regel, bis alles bezahlt ist.",
				},
				{
					id: "investition",
					term: "Investition",
					germanTerm: null,
					short:
						"Ausgaben für dauerhafte Werte wie Gebäude, Straßen oder Fahrzeuge, die über viele Jahre genutzt werden.",
					definition:
						"Ausgaben für langlebige Güter und Bauvorhaben wie Schulen, Straßen, Grundstücke oder Fahrzeuge, die nicht im laufenden Betrieb verbraucht werden. Sie erscheinen als Ein- und Auszahlungen im Finanzplan, während sich ihr Wertverlust im Ergebnisplan als Abschreibung niederschlägt.",
				},
				{
					id: "zuweisung",
					term: "Zuweisung",
					germanTerm: null,
					short:
						"Geld, das die Gemeinde vom Land, vom Bund oder vom Kreis erhält – allgemein für den Haushalt oder zweckgebunden für eine bestimmte Aufgabe.",
					definition:
						"Geld, das eine Gemeinde von einer anderen öffentlichen Stelle wie Land, Bund oder Kreis erhält. Allgemeine Schlüsselzuweisungen gleichen unterschiedliche Steuerkraft aus; zweckgebundene Zuweisungen und Fördermittel unterstützen einzelne Aufgaben oder Investitionen.",
				},
				{
					id: "doppik",
					term: "Doppik",
					germanTerm: null,
					short:
						"Buchführung, die neben Geldzu- und -abflüssen auch den Wertverlust von Vermögen sowie künftige Verpflichtungen wie Pensionen erfasst und eine Bilanz aufstellt.",
					definition:
						"Doppelte Buchführung nach kaufmännischem Vorbild. Sie hält nicht nur fest, welches Geld ein- und ausgeht, sondern auch den Wertverlust von Vermögen (Abschreibungen) und künftige Verpflichtungen wie Pensionen, und sie stellt eine Bilanz auf. Zahlen aus der Doppik lassen sich deshalb nicht unmittelbar mit früheren Jahren in der Kameralistik vergleichen.",
				},
				{
					id: "kameralistik",
					term: "Kameralistik",
					germanTerm: null,
					short: "Buchführung, die festhält, welches Geld in einem Jahr ein- und ausgeht.",
					definition:
						"Buchführung, die festhält, welches Geld in einem Jahr tatsächlich ein- und ausgeht. Sie weist keinen Wertverlust von Vermögen, keine Pensionsrückstellungen und keine Bilanz aus. Zahlen aus der Kameralistik lassen sich deshalb nicht unmittelbar mit späteren Jahren in der Doppik vergleichen.",
				},
				{
					id: "bruch-zeitreihe",
					term: "Bruch in der Zeitreihe",
					germanTerm: null,
					short:
						"Ein Zeitpunkt, ab dem sich Zählweise, Einwohnerbasis, Buchführung oder Rechtslage ändert, sodass Werte davor und danach nicht direkt vergleichbar sind.",
					definition:
						"Ein Zeitpunkt, ab dem sich Zählweise, Einwohnerbasis, Buchführung oder Rechtslage ändert, sodass Werte davor und danach nicht direkt vergleichbar sind. Beispiele sind ein erweiterter Schuldenbegriff, ein neuer Zensus als Einwohnerbasis, die Umstellung von Kameralistik auf Doppik oder die Grundsteuerreform; Werte auf beiden Seiten eines Bruchs dürfen nicht direkt verglichen oder als prozentuale Veränderung zusammengefasst werden.",
				},
			] as GlossaryEntry[],
		},
		notFound: {
			heading: "Diese Seite gibt es hier nicht",
			sentence:
				"Die aufgerufene Adresse gehört zu keinem Haushaltsjahr und keiner Ansicht dieses Portals – wählen Sie oben ein Jahr oder eine der folgenden Seiten.",
			linksHeading: "Weiter im Portal",
		},
	},
	explain: explainDe,
	supplements: {
		shortTag: "inkl. {ordinal} Nachtrag",
		docKindWithOrdinal: "{ordinal} Nachtragshaushalt {year}",
		originally: "ursprünglich {amount}",
		derivedLabel: "berechnet",
		derivedFromProducts: "berechnet aus den Produkten",
		droppedLabel: "entfallen",
		noticeLeadWithDate:
			"Stand nach dem {ordinal} Nachtragshaushalt {year} ({date}): Die Gemeinde hat ihren Plan im Lauf des Jahres geändert.",
		noticeLeadNoDate:
			"Stand nach dem {ordinal} Nachtragshaushalt {year}: Die Gemeinde hat ihren Plan im Lauf des Jahres geändert.",
		noticeMultiYearLead:
			"Stand nach den Nachtragshaushalten {years}: Die Gemeinde hat diese Pläne im Lauf des Jahres geändert.",
		noticeEntryLead:
			"Stand nach dem {ordinal} Nachtragshaushalt {year}: Die Gemeinde hat diesen Plan im Lauf des Jahres geändert.",
		noticeEntryFoldSummary: "Ursprüngliche Zahlen und Quellen",
		foldSummaryOne: "{ordinal} Nachtrag {year}: 1 Betrag auf dieser Seite ist geändert",
		foldSummaryMany: "{ordinal} Nachtrag {year}: {count} Beträge auf dieser Seite sind geändert",
		foldSummaryMultiYearOne: "Nachträge {years}: 1 Betrag auf dieser Seite ist geändert",
		foldSummaryMultiYearMany: "Nachträge {years}: {count} Beträge auf dieser Seite sind geändert",
		foldSummaryNoRows: "{ordinal} Nachtrag {year}: geltender Stand",
		foldTableAriaLabel: "Geänderte Beträge durch den {ordinal} Nachtrag {year}",
		foldTableHeaders: {
			name: "Bezeichnung",
			original: "Vorher",
			inForce: "Jetzt",
			diff: "Änderung",
		},
		foldGroupHeadings: {
			totals: "Gesamtsummen",
			tasks: "Aufgaben",
			departments: "Ämter",
			expensesKinds: "Wofür das Geld ausgegeben wird",
			incomeKinds: "Woher das Geld kommt",
			otherKinds: "Weitere Zeilen im Ergebnisplan",
			investments: "Investitionen und Kredite",
			investmentUnits: "Vorhaben und Einheiten",
			investmentKinds: "Investitionsarten",
			levies: "Steuern und Umlagen",
			years: "Über die Jahre",
			unitChart: "Ausgaben nach Jahren",
			parts: "Teile",
			items: "Einzelposten",
		},
		noticeCompactLeadWithDate: "Stand {ordinal} Nachtrag {year} ({date}):",
		noticeCompactLeadNoDate: "Stand {ordinal} Nachtrag {year}:",
		noticeMultiYearCompactLead: "Stand Nachträge {years}:",
		noticeOriginallyPrefix: "Ursprünglich geplant:",
		noticeDerivedNote: "Einzelne Werte sind berechnet (keine eigene gedruckte Seite im Nachtrag).",
		noticeDerivedSingleNote: "Berechnet aus den Produkten (keine eigene gedruckte Seite im Nachtrag).",
		noticeAllChangesSummary: "Alle Änderungen zeigen ({count})",
		noticeItemLine: "{label}: {inForce} statt {original} ({diff})",
		noticeItemDropped: "{label}: im Nachtrag nicht mehr einzeln ausgewiesen (ursprünglich {original})",
		noticeDroppedItemsOnce:
			"Die einzelnen Posten weist der Nachtrag nicht mehr einzeln aus, sondern nur noch diese Summen.",
		noticeDroppedItemsOnceSingle:
			"Die einzelnen Posten weist der Nachtrag nicht mehr einzeln aus, sondern nur noch diese Summe.",
		noticeDroppedItemsNamed: "Nur noch als Summe, ohne einzelne Posten, nennt der Nachtrag: {rows}.",
		noticeItemDerivedSuffix: "berechnet",
		noticeItemTaxOverviewSuffix: "laut Vorbericht, auf 1.000 € gerundet",
		noticePageLink: "{docLabel}, Seite {page} ({host})",
		noticePagesLink: "{docLabel}, Seiten {pages} ({host})",
		noticeDocLink: "{docLabel} ({host})",
		noticeSupplementPageLink: "Alle Änderungen im {ordinal} Nachtrag {year}",
		noticeSupplementPageLinkCompact: "Änderungen {year}",
		noticeSupplementDocLinkCompact: "Nachtrag",
		noticeOriginalDocLinkCompact: "Plan",
		noticeCompactDocPageLink: "{label}, S. {page} ({host})",
		noticeCompactDocPagesLink: "{label}, S. {pages} ({host})",
		noticeCompactMore: "(+{count} weitere)",
		noticeCompactItemShort: "{label} {inForce} statt {original}",
		noticeCompactItemExact: "{label} {inForce} statt {original} ({diff})",
		noticeDirectoryLead:
			"Alle Beträge dieses Verzeichnisses entsprechen dem Stand nach dem {ordinal} Nachtragshaushalt {year}.",
		noticeTrendYearLine: "{year} ({ordinal} Nachtrag): {inForce} statt ursprünglich {original} ({diff})",
		noticeYearPrefix: "Geänderter Plan {year}",
		compareWithSupplement: "Plan {year} (inkl. {ordinal} Nachtrag)",
		compareWithOriginalPlan: "Haushaltsplan {year} (ursprünglich beschlossen)",
		actualCardPlannedWithSupplement: "Ausgaben geplant (inkl. {ordinal} Nachtrag):",
		actualCardResultPlannedDeficitSupp: "Geplant (inkl. {ordinal} Nachtrag) war ein Fehlbetrag von {planned}",
		actualCardResultPlannedSurplusSupp: "Geplant (inkl. {ordinal} Nachtrag) war ein Überschuss von {planned}",
		actualCardResultPlannedBalancedSupp: "Geplant (inkl. {ordinal} Nachtrag) war ein ausgeglichenes Ergebnis",
		sourceIncludedNote: "Eingerechnet: {ordinal} Nachtragshaushalt {year}",
		page: {
			breadcrumb: "{ordinal} Nachtrag",
			eyebrow: "Nachtragshaushalt {year}",
			heading: "Was ändert der {ordinal} Nachtragshaushalt {year}?",
			headingMany: "Was ändern die Nachtragshaushalte {year}?",
			metaTitle: "{ordinal} Nachtragshaushalt {year} – Änderungen im Plan",
			metaDescription:
				"Vorher und nachher: Was der {ordinal} Nachtragshaushalt {year} am Haushaltsplan von {municipality} ändert – Gesamtergebnis, Investitionen und alle geänderten Einheiten.",
			introSentence1:
				"Ein Nachtragshaushalt ändert den laufenden Haushaltsplan, wenn sich Einnahmen, Ausgaben oder Investitionen im Laufe des Jahres deutlich verschieben.",
			introSentence2:
				"Auf dieser Seite stehen die ursprünglich beschlossenen Ansätze des Plans {year} den gültigen Beträgen nach dem {ordinal} Nachtragshaushalt gegenüber.",
			docSectionHeading: "Dokument und Stand",
			docLabelTitle: "Nachtragshaushalt",
			docLabelDate: "Datum laut Quelle",
			docLabelDateUnknown: "nicht angegeben",
			docLabelPages: "Umfang",
			docLabelOriginal: "Ursprünglicher Plan",
			docLabelDataLink: "Dokumente und Prüfsummen auf der Datenseite ansehen",
			resultHeading: "Ergebnisplan gesamt: vorher und nachher",
			resultRegionLabel: "Tabelle Gesamtergebnisplan vorher und nachher",
			resultCaption:
				"Laufende Einnahmen, laufende Ausgaben und Jahresergebnis {year}: ursprünglich beschlossener Plan im Vergleich zum Stand nach dem {ordinal} Nachtragshaushalt (ganze Euro).",
			resultUnchangedSummary: "Einnahmen und Ausgaben bleiben gleich; geändert sind {what}.",
			resultUnchangedNone: "Einnahmen, Ausgaben und Investitionen bleiben unverändert.",
			resultUnchangedTotalsNote:
				"Laufende Einnahmen ({income}), laufende Ausgaben ({expenses}) und Jahresergebnis ({result}) bleiben gegenüber dem ursprünglichen Plan {year} unverändert.",
			changedWhatInvestments: "Investitionen",
			changedWhatLoans: "Kredite",
			changedWhatCommitments: "Verpflichtungsermächtigungen",
			changedWhatJoinAnd: " und ",
			financialHeading: "Finanzplan gesamt: Investitionen und Kredite vorher und nachher",
			financialRegionLabel: "Tabelle Gesamtfinanzplan vorher und nachher",
			financialCaption:
				"Zahlungen für Investitionen, Kredite und laufende Verwaltung {year}: ursprünglich beschlossener Plan im Vergleich zum Stand nach dem {ordinal} Nachtragshaushalt (ganze Euro).",
			commitmentHeading: "Verpflichtungsermächtigungen (für Folgejahre)",
			commitmentExplainer:
				"Verpflichtungsermächtigungen erlauben es der Gemeinde, Aufträge für Investitionen schon {year} zu vergeben, die erst in späteren Jahren bezahlt werden. Sie sind keine Auszahlungen des Jahres {year}.",
			commitmentRegionLabel: "Tabelle Verpflichtungsermächtigungen vorher und nachher",
			commitmentCaption:
				"Verpflichtungsermächtigungen {year} (für Auszahlungen in Folgejahren): ursprünglich beschlossener Plan im Vergleich zum Stand nach dem {ordinal} Nachtragshaushalt (ganze Euro).",
			tableSourcePrefix: "Quelle:",
			unitsHeading: "Alle geänderten Einheiten",
			unitsLead:
				"Jede Haushaltseinheit, deren Ergebnis- oder Finanzplan sich durch den Nachtragshaushalt geändert hat, geordnet nach der Größe der größten Änderung.",
			unitsEmpty: "Keine einzelnen Einheiten mit Abweichungen im Datensatz ausgewiesen.",
			unitsRegionLabel: "Tabelle aller durch den Nachtragshaushalt geänderten Einheiten",
			unitsCaption:
				"Geänderte Einheiten im Haushaltsjahr {year} mit ursprünglichem Betrag, neuem gültigem Betrag und Änderung, geordnet nach Größe der Änderung.",
			checkDerivedNote:
				"Für {parts} hat diese Veröffentlichung die Werte aus den Angaben des Nachtrags berechnet und entsprechend gekennzeichnet.",
			checkDerivedFallbackNote:
				"Einen Teil der geänderten Werte hat diese Veröffentlichung aus den Angaben des Nachtrags berechnet und entsprechend gekennzeichnet.",
			checkDerivedPartResult: "den Gesamtergebnisplan",
			checkDerivedPartFinancial: "den Gesamtfinanzplan",
			checkDerivedPartCommitments: "die Verpflichtungsermächtigungen",
			checkDerivedPartUnits: "{derived} von {total} geänderten Einheiten",
			checkDerivedListAnd: "und",
			colItem: "Posten",
			colUnit: "Einheit",
			colMeasure: "Betrag",
			colOriginal: "Ursprünglich",
			colInForce: "Jetzt gültig",
			colDiff: "Änderung",
			colSource: "Beleg",
			sourceLinkForUnit: "für {unit}",
			sourceLinkForResult: "für den Gesamtergebnisplan",
			sourceLinkForFinancial: "für den Gesamtfinanzplan",
			measureIncome: "Einnahmen",
			measureExpenses: "Ausgaben",
			measureResult: "Ergebnis",
			measureOperatingIn: "Laufende Einzahlungen",
			measureOperatingOut: "Laufende Auszahlungen",
			measureOperating: "Differenz laufende Verwaltung",
			measureInvestingIn: "Einzahlungen aus Investitionen",
			measureInvestingOut: "Auszahlungen für Investitionen",
			measureInvesting: "Differenz aus Investitionen",
			measureBalance: "Finanzierungsergebnis",
			measureBorrowing: "Neue Kredite",
			measureRepayment: "Tilgung von Krediten",
			measureCommitment: "Verpflichtungsermächtigungen",
			backToYearLink: "Zurück zum Haushaltsjahr {year}",
			csvTotalsLabel: "Gesamtzahlen vorher/nachher als CSV herunterladen",
			csvUnitsLabel: "Geänderte Einheiten als CSV herunterladen",
			csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
		},
	},
	llms: {
		title: "Kommunales Haushaltsportal — {municipality}",
		summary:
			"Offene, maschinell geprüfte kommunale Haushaltsdaten für {municipality} (ARS {ars}), aus offiziellen Haushaltsplan-PDFs mit nachgerechneten Summen, Teilplänen und PDF-Seitenangaben.",
		compactHeading: "Kompaktausgaben für Alltags-KI-Apps (Klartext)",
		compactSummary:
			"Für direkte Fragen an ChatGPT, Gemini, Claude oder andere KI-Apps per Webadresse: Jede thematische Textdatei ist in sich abgeschlossen, höchstens 9.000 Zeichen lang und endet mit „Ende der Datei“.",
		compactDeHeading: "Deutsch (UTF-8 Text/Markdown)",
		compactEnHeading: "Englisch (UTF-8 Text/Markdown)",
		compactFileLine: "{label}: {url}",
		askAiDeLabel: "Anleitung „Mit ChatGPT, Gemini oder Claude fragen“ (Deutsch)",
		askAiEnLabel: "Anleitung „Ask with ChatGPT, Gemini or Claude“ (Englisch)",
		releaseHeading: "Veröffentlichungsdaten",
		municipalityLabel: "Gemeinde",
		arsLabel: "Gemeindeschlüssel (ARS)",
		releaseLabel: "Veröffentlichungs-Label",
		releasedAtLabel: "Veröffentlicht am",
		licenceLabel: "Lizenz",
		codeLicenceLabel: "Code-Lizenz",
		codeLicenceValue: "MIT",
		planYearsLabel: "Planjahre",
		fiscalYearsLabel: "Haushaltsjahre im Datensatz",
		fiscalYearItem: "{year} ({status})",
		portalHeading: "Portalseiten und maschinenlesbare Verzeichnisse",
		questionsDeLabel: "Häufige Fragen (Deutsch)",
		questionsEnLabel: "Häufige Fragen (Englisch)",
		glossaryDeLabel: "Glossar (Deutsch)",
		glossaryEnLabel: "Glossar (Englisch)",
		glossaryJsonLabel: "Maschinenlesbares Glossar (Deutsch & Englisch, JSON)",
		methodDeLabel: "Methode (Deutsch)",
		methodEnLabel: "Methode (Englisch)",
		dataDeLabel: "Quellen und Daten (Deutsch)",
		dataEnLabel: "Quellen und Daten (Englisch)",
		trendDeLabel: "Über die Jahre (Deutsch)",
		trendEnLabel: "Über die Jahre (Englisch)",
		cashDeLabel: "Kassenbestand am Jahresende über die Jahre (Deutsch)",
		cashEnLabel: "Kassenbestand am Jahresende über die Jahre (Englisch)",
		carryoverDeLabel: "Investitionen und übertragene Ermächtigungen {year} (Deutsch)",
		carryoverEnLabel: "Investitionen und übertragene Ermächtigungen {year} (Englisch)",
		wholeBudgetDeLabel: "Alle Zeilen des Gesamthaushalts {year} (Deutsch)",
		wholeBudgetEnLabel: "Alle Zeilen des Gesamthaushalts {year} (Englisch)",
		directoryDeLabel: "Verzeichnis A–Z für {year} (Deutsch)",
		directoryEnLabel: "Verzeichnis A–Z für {year} (Englisch)",
		supplementDeLabel: "{ordinal} Nachtragshaushalt {year} – Übersicht aller Änderungen (Deutsch)",
		supplementEnLabel: "{ordinal} Nachtragshaushalt {year} – Übersicht aller Änderungen (Englisch)",
		topicsJsonLabel: "Themenliste mit Produktcodes und Synonymen (JSON)",
		topicsPagesHeading: "Themen-Einstiegsseiten ({year})",
		topicPageItemWithCodes: "{name} (Codes: {codes}): {deUrl} | {enUrl}",
		topicPageItemWithoutCodes: "{name}: {deUrl} | {enUrl}",
		filesHeading: "Datensatzdateien",
		amountsRowNote:
			"Jede Zeile in amounts.csv enthält einen gültigen Ganz-Euro-Betrag (inkl. angewandter Nachtragshaushalte) zusammen mit Gemeinde, Einheit, Planart, Zeilenbezeichnung, Spaltenart/-rolle, PDF-Seitenzahl (leer bei berechneten Obersummen), SHA-256-Prüfsumme des Quelldokuments sowie den Nachtragsspalten supplement, replaced_amount_eur, replaced_document_sha256, replaced_page und supplement_derived.",
		apiHeading: "Eingefrorene Lese-API (Haushalt)",
		apiPrefixLabel: "Eingefrorener API-Präfix (Release-Adresse)",
		apiLatestPrefixLabel: "Fester API-Präfix (neuester Stand)",
		latestCitationNote:
			"Für den jeweils neuesten Stand gilt die feste Adresse `{latestPrefix}` (API: `{latestApiPrefix}`); zum Zitieren und für dauerhafte Verweise die unveränderliche Release-Adresse `{labelledPrefix}` (API: `{labelledApiPrefix}`) nutzen.",
		apiFrozenNote:
			"Diese JSON-Dateien sind je Veröffentlichung eingefroren; ein laufender Abfrageserver besteht noch nicht. Alle Standardantworten liefern die aktuell gültigen Beträge (inkl. angewandter Nachtragshaushalte, mit ursprünglichen Werten im Feld `replaced`). Jeder mit `x-frozen: true` markierte Pfad (sowie `x-frozen: when-supplemented` für Jahre mit Nachtragshaushalt) löst unter `<Präfix><Pfad>.json` direkt als statische Datei auf.",
		openApiLabel: "OpenAPI-Spezifikation (Haushalt; `servers` nennt den eingefrorenen Präfix)",
		apiEntryLabel: "Einstiegspunkt der eingefrorenen API (`listBudgets`)",
		apiBudgetLabel: "Haushaltsübersicht der Gemeinde (`getBudget`)",
		apiDocumentsLabel: "Offizielle Quelldokumente, Korrekturen und zurückgehaltene Tabellen (`listDocuments`)",
		apiDocumentsLabelNoHeldBack: "Offizielle Quelldokumente und Korrekturen (`listDocuments`)",
		apiTaxOverviewLabel:
			"Mehrjährige Übersicht über Steuern, Finanzzuweisungen und Umlagen aus den Vorberichten (`getTaxOverview`)",
		apiSchedulesLabel:
			"Gesetzliche Übersichten zu Schulden, Rücklagen, Fälligkeiten, nachrichtlichen Zeilen, Prüfungen und Schulden je Einwohnerin und Einwohner (`getSchedules`)",
		apiAccountsLabel: "Jahresabschluss {year} nach Arten und Prüfungen (`getAccounts`)",
		apiIncomeLabel: "Einnahmen, Einzelkonten und Abgaben an Kreis und Land für {year} (`getIncome`)",
		apiAccountsMissingNote:
			"Jahresabschlüsse (`getAccounts`): In dieser Veröffentlichung sind noch keine Jahresabschlüsse enthalten (Pfadmuster laut OpenAPI: `<Präfix>/v1/budget/{ars}/accounts/<Jahr>.json`).",
		apiPlanLabel: "Einzelner Haushaltsplan {year} (gültiger Stand) mit Spalten, Summen und Sichten (`getPlan`)",
		apiOriginalPlanLabel:
			"Ursprünglich beschlossener Haushaltsplan {year} vor Nachtragshaushalten (`getOriginalPlan`, `x-frozen: when-supplemented`)",
		apiLensLabel: "Vollständiger Planbaum {year} (gültiger Stand) nach Sicht `{lens}` (`getLens`)",
		apiOriginalLensLabel:
			"Ursprünglich beschlossener Planbaum {year} vor Nachtragshaushalten nach Sicht `{lens}` (`getOriginalLens`, `x-frozen: when-supplemented`)",
		apiUnitLabel: "Einzelne Haushaltseinheit {year} mit Zeilen und PDF-Seiten (`getUnit`)",
		workedHeading: "Von einer Frage zur Adresse (drei Beispiele)",
		workedTotalTitle: "1. Gesamtsumme, Ergebnis oder Defizit (einschließlich Finanzplanung)",
		workedTotalBody:
			"Rufen Sie {budgetUrl} ab (`years[]` liefert für jedes Haushaltsjahr die beste Zahl, Plan und Finanzplanung) oder {planUrl} (`totals[]` enthält alle Spalten des Plans einschließlich Finanzplanungsjahren).",
		workedTotalAccountsAddendum:
			"Für abgeschlossene Jahre mit Jahresabschluss liefert {accountsUrl} zusätzlich die komplette Ergebnis- und Finanzrechnung nach Arten sowie Gegenprüfungen.",
		workedUnitTitle: "2. Eine Aufgabe oder Einheit über mehrere Jahre",
		workedUnitBody:
			"Suchen Sie Alltagsbegriffe und Produktcodes zuerst in {topicsJsonUrl} oder im Aufgabenbaum {lensUrl} (Beispiel: „{unitLabel}“, Code {unitCode}, Slug `{unitSlug}`). Laden Sie dann die Einzelzeilen samt PDF-Seiten unter {unitUrl} und wiederholen Sie den Abruf für frühere Planjahre aus {budgetUrl} über den stabilen Produktcode (Slugs können sich bei Umgliederungen ändern) – oder lesen Sie die fertige Verlaufsansicht unter {trendUrl}.",
		workedTaxTitle: "3. Eine einzelne Steuer-, Umlage- oder Zinszeile",
		workedTaxBody:
			"Einzelne Steuern (wie Grundsteuer B oder Gewerbesteuer), Kreisumlage, Landesumlagen und Zinskonten liefert {incomeUrl} (`getIncome`) direkt nach Einnahmenarten und Einzelkonten, einschließlich Prüfergebnissen, ausgeschriebener Kontenbezeichnungen und Abgaben an Kreis und Land.",
		workedTaxCsvAddendum:
			"Für mehrjährige Kontenabfragen über alle Pläne hinweg filtern Sie {amountsCsvUrl} nach Kontonummer (`item`) oder Zeile (`row`).",
		workedTaxOverviewAddendum:
			"Wenn ein Nachtragshaushalt einzelne Steuer- oder Umlagekonten im Teilplan der allgemeinen Finanzwirtschaft auslässt (Zellen sind dort `null`), liefert {taxOverviewUrl} (`getTaxOverview`) die geltenden Einzelwerte aus dem Vorbericht nach § 6 Abs. 1 Nr. 1 GemHVO (auf 1.000 € gerundet) sowie die Mehrjahresreihe.",
		workedTaxOverviewCsvAddendum: "Die vollständige Vorberichts-Übersicht als CSV steht unter {taxOverviewCsvUrl}.",
		joinHeading: "Verknüpfung Bevölkerung ↔ Haushalt (Pro-Kopf-Regel)",
		joinRuleBody:
			"Haushaltsdaten und Bevölkerungszahlen sind getrennte Datensätze und werden über den 12-stelligen Regionalschlüssel (`ars`) und den Stichtag verknüpft: Für ein Haushaltsjahr Y gilt die amtliche Einwohnerzahl vom 31. Dezember des Vorjahres (`(Y-1)-12-31`, Stand zu Jahresbeginn). Fehlt dieser Stichtag noch, wird der neueste frühere amtliche Stand verwendet und genannt; für unverbindliche Finanzplanungsjahre (`status: planning`) gilt der neueste amtliche Stand mit Kennzeichnung. Spätere Stichtage und Schätzungen werden nie verwendet; ein Wechsel von `PopulationFigure.basis` (z. B. Zensus 2011 vs. Zensus 2022) unterbricht die Reihe.",
		populationHeading: "Bevölkerungsdaten (eigener Datensatz)",
		populationSummary:
			"Amtliche Einwohnerzahlen je Stichtag (eigener Datensatz, verknüpft über Regionalschlüssel und Stichtag 31. Dezember des Vorjahres).",
		populationPublisherLabel: "Herausgebende Stelle",
		populationSourceUrlLabel: "Quellenseite",
		populationDatesLabel: "Stichtage",
		populationDateRange: "{first} bis {last}",
		populationApiPrefixLabel: "Eingefrorener API-Präfix (Bevölkerung, Release-Adresse)",
		populationApiLatestPrefixLabel: "Fester API-Präfix (Bevölkerung, neuester Stand)",
		populationOpenApiLabel: "OpenAPI-Spezifikation (Bevölkerung; `servers` nennt den eingefrorenen Präfix)",
		populationFilesHeading: "Dateien der Bevölkerungsdaten",
		populationApiAreasLabel: "Eingefrorene Gebietsliste der Bevölkerungsdaten (`listPopulationAreas`)",
		populationApiAreaLabel: "Eingefrorene Einwohnerzahlen der Gemeinde (`getPopulation`)",
		financeStatsHeading: "Amtliche Finanzstatistik (eigener Datensatz)",
		financeStatsSummary:
			"Amtliche Finanzkennzahlen aus externen statistischen Quellen (eigener Datensatz, getrennt von den Haushaltsplänen und Jahresabschlüssen der Gemeinde).",
		financeStatsSourcesHeading: "Quellen und Lizenzen",
		financeStatsSourceLine: "{publisher}: {title} ({address}, {licence})",
		financeStatsYearsLabel: "Abgedeckte Jahre",
		financeStatsYearRange: "{first} bis {last} ({count} Kennzahlen)",
		financeStatsPageDeLabel: "Portalseite (Deutsch)",
		financeStatsPageEnLabel: "Portalseite (Englisch)",
		financeStatsBreaksHeading: "Dokumentierte Brüche in den Zeitreihen",
		financeStatsBreakLine: "{year} ({kind}, {series}): {text}",
		taxOverviewBreaksHeading: "Brüche in der Steuer- und Umlagenübersicht (Vorbericht)",
		financeStatsApiPrefixLabel: "Eingefrorener API-Präfix (Finanzstatistik, Release-Adresse)",
		financeStatsApiLatestPrefixLabel: "Fester API-Präfix (Finanzstatistik, neuester Stand)",
		financeStatsOpenApiLabel: "OpenAPI-Spezifikation (Finanzstatistik; `servers` nennt den eingefrorenen Präfix)",
		financeStatsFilesHeading: "Dateien der amtlichen Finanzstatistik",
		financeStatsApiAreasLabel: "Eingefrorene Gebietsliste der Finanzstatistik (`listFinanceStatsAreas`)",
		financeStatsApiAreaLabel: "Eingefrorene Finanzkennzahlen der Gemeinde (`getFinanceStats`)",
		licencesHeading: "Lizenzen",
		licenceCodeLine: "Portal- und Plattform-Code: MIT",
		licenceBudgetLine: "Haushaltsdaten ({label}): {licence}",
		licencePopulationLine: "Bevölkerungsdaten ({label}): {licence}",
		licenceFinanceStatsLine: "Amtliche Finanzstatistik ({label}): {licence} (Einzellizenzen je Quelle siehe oben)",
	},
	askAi: {
		heading: "Mit ChatGPT, Gemini oder Claude fragen",
		lead: "Stellen Sie Fragen zum Haushalt von {municipality} in eigenen Worten – mit der kostenlosen Version Ihrer KI-App, ohne zusätzliche Anmeldung und ohne Installation.",
		questionsLinkIntro: "Kurze Antworten mit Zahlen gibt es auch direkt hier:",
		questionsLinkLabel: "Häufige Fragen",
		step1Heading: "1. Text kopieren",
		step1Intro:
			"Dieser kurze Text nennt Ihrer KI-App die Adressen der Haushaltsdateien und bittet sie, nur die ein oder zwei passenden zu öffnen und ausschließlich daraus zu antworten.",
		copyPromptButton: "Text kopieren",
		copyQuestionButton: "Mit Frage kopieren",
		copyQuestionAriaSuffix: "– {question}",
		copiedMessage: "Kopiert.",
		copyFailedMessage: "Kopieren fehlgeschlagen.",
		noscriptHint:
			"Ohne JavaScript können Sie den Text im Kasten direkt markieren und kopieren (Strg+C oder Cmd+C) und Ihre Frage einfach dahinter schreiben.",
		promptLabel: "Vorbereiteter Text für Ihre KI-App",
		prompt:
			"Ich möchte eine Frage zum Haushalt von {municipality} stellen. Bitte öffnen Sie nur die ein oder zwei Dateien, die passen:\n{fileList}\n\nLässt sich eine Adresse nicht öffnen, nennen Sie bitte genau diese Adresse – antworten Sie nicht aus dem Gedächtnis.\n\nAntworten Sie kurz nur aus diesen Dateien, mit Jahr und Stand bei jeder Zahl und der Seitenadresse am Ende; fehlt etwas: „steht nicht in den Daten“.\n\nMeine Frage:",
		questionPromptSingle:
			"Ich möchte eine Frage zum Haushalt von {municipality} stellen. Bitte öffnen Sie diese Datei:\n{fileList}\n\nFalls sich die Adresse nicht öffnen lässt, nennen Sie mir bitte genau diese Adresse – antworten Sie nicht aus dem Gedächtnis.\n\nAntworten Sie bitte nur aus dieser Datei, kurz und verständlich, mit Jahr und Stand (Plan, Ergebnis, Finanzplanung) bei jeder Zahl und der Seitenadresse am Ende. Fehlt etwas, sagen Sie „das steht nicht in den Daten“.\n\nMeine Frage:",
		questionPromptMulti:
			"Ich möchte eine Frage zum Haushalt von {municipality} stellen. Bitte öffnen Sie diese Dateien:\n{fileList}\n\nFalls sich eine Adresse nicht öffnen lässt, nennen Sie mir bitte genau diese Adresse – antworten Sie nicht aus dem Gedächtnis.\n\nAntworten Sie bitte nur aus diesen Dateien, kurz und verständlich, mit Jahr und Stand (Plan, Ergebnis, Finanzplanung) bei jeder Zahl und der Seitenadresse am Ende. Fehlt etwas, sagen Sie „das steht nicht in den Daten“.\n\nMeine Frage:",
		step2Heading: "2. KI-App öffnen und einfügen",
		step2Intro:
			"Öffnen Sie Ihre KI-App, fügen Sie den kopierten Text in das Eingabefeld ein und schreiben Sie Ihre Frage direkt dahinter.",
		step2LeavesPortal: "Alle drei Links führen aus diesem Portal heraus zu externen Anbietern (keine Empfehlung):",
		step2AppLink: "{name} ({host})",
		step2OtherApps: "Andere KI-Apps funktionieren genauso – Hauptsache, die App kann Webadressen öffnen.",
		step3Heading: "3. Frage stellen – zum Beispiel eine dieser Fragen",
		step3Intro:
			"Schreiben Sie einfach Ihre eigene Frage hinter den kopierten Text. Oder wählen Sie ein Beispiel: Jeder Knopf kopiert einen kurzen Text mit den ein oder zwei passenden Dateien zusammen mit der Frage.",
		questionGroups: [
			{
				id: "family",
				heading: "Familie und Bildung",
				questions: [
					{
						text: "Wie viel gibt {municipality} für Kinderbetreuung und Schulen aus – und wie viel schießt die Gemeinde nach eigenen Einnahmen zu?",
						files: ["topics", "tasks"],
						areaCodes: ["3", "2"],
					},
					{
						text: "Wie haben sich die Ausgaben für Kinderbetreuung über die Jahre entwickelt?",
						files: ["topics", "tasks"],
						areaCodes: ["3"],
					},
				],
			},
			{
				id: "taxes",
				heading: "Steuern und Abgaben",
				questions: [
					{
						text: "Woher kommt das Geld im Haushalt von {municipality}, und wie hoch sind Grundsteuer und Gewerbesteuer?",
						files: ["taxes"],
						contentTags: ["rates", "taxes", "income-kinds"],
					},
					{
						text: "Wie viel gibt {municipality} an den Kreis und das Land ab, zum Beispiel über die Kreisumlage?",
						files: ["taxes", "topics"],
						contentTags: ["levies"],
					},
				],
			},
			{
				id: "debt",
				heading: "Schulden und Investitionen",
				questions: [
					{
						text: "Wie hoch sind die Schulden von {municipality}, wie viel Zinsen fallen an und welche neuen Kredite sind geplant?",
						files: ["debt"],
						contentTags: ["debt", "loans", "interest"],
					},
					{
						text: "Wofür plant {municipality} im aktuellen Haushaltsplan die größten Investitionen?",
						files: ["investments"],
					},
				],
			},
			{
				id: "community",
				heading: "Verein, Freizeit und Feuerwehr",
				questions: [
					{
						text: "Was kostet die Freiwillige Feuerwehr im aktuellen Haushaltsplan?",
						files: ["topics", "tasks"],
						areaCodes: ["1"],
					},
					{
						text: "Wie viel gibt {municipality} für Sport, Kultur, Vereine oder Bäder aus?",
						files: ["topics", "tasks"],
						areaCodes: ["4", "2"],
					},
				],
			},
			{
				id: "roads",
				heading: "Straßen und Überblick",
				questions: [
					{
						text: "Wie viel Geld fließt in Straßen, Beleuchtung und Wege – und wie hat sich das verändert?",
						files: ["topics", "tasks"],
						areaCodes: ["5"],
					},
					{
						text: "Schließt der aktuelle Haushaltsplan mit einem Überschuss oder Fehlbetrag ab, und was hat ein Nachtragshaushalt daran geändert?",
						files: ["overview", "supplements"],
						contentTags: ["years"],
					},
				],
			},
		] satisfies readonly AskAiQuestionGroup[],
		honestHeading: "Bitte beachten – was eine KI-App kann und was nicht",
		honestItems: [
			"Eine KI-App kann Fehler machen, Zahlen verwechseln oder Lücken füllen. Prüfen Sie wichtige Beträge immer auf der verlinkten Seite dieses Portals – verbindlich sind die offiziellen Dokumente der Gemeinde.",
			"Geben Sie keine persönlichen Daten ein (keinen Namen, keine Adresse, keine privaten Angaben): Ihr Text geht an den Anbieter Ihrer KI-App und unterliegt dessen eigenen Nutzungs- und Datenschutzbedingungen.",
			"Dieses Portal schickt nichts an Dritte, hat keine eigene KI und erfährt nicht, welche App Sie öffnen oder was Sie fragen.",
		],
	},
	compactBrief: {
		headTitle: "Haushalt {municipality}: {title}",
		headMeta: "{municipality} (ARS {ars}) · Release {releaseLabel} ({releaseDate}) · Basis: {baseUrl}",
		headContent: "Inhalt: {description}",
		headRulesHeading: "Regeln:",
		headRules: [
			"Nur aus diesen Dateien antworten; fehlt etwas: „steht nicht in den Daten“.",
			"Zu jeder Zahl Jahr und Stand nennen (Plan, vorl. Ergebnis, Abschluss, Finanzplanung).",
			"Ausgaben ≠ Zuschuss: beide oder das Ergebnis nennen.",
			"Gültige Zahlen nach Nachtrag nutzen.",
			"Am Schluss die Seitenadresse (Basis + Pfad ab /) des Jahres nennen.",
		],
		headTruncatedWarning: "Ohne „Ende der Datei“ am Schluss ist diese Datei abgeschnitten.",
		endOfFile: "Ende der Datei",
		files: {
			overview: {
				title: "Überblick und alle Jahre",
				description: "Alle Haushaltsjahre, Kassenbestand, Kurzstand Schulden/Rücklagen, Lücken und weitere Dateien.",
				promptLabel: "Überblick, alle Jahre, Kasse",
			},
			debt: {
				title: "Schulden, Kredite, Zinsen und Rücklagen",
				description:
					"Schuldenstand (Abschluss/Plan und Statistik), neue Kredite, Tilgung, Zinsen, Eigenkapital und Rücklagen.",
				promptLabel: "Schulden, Kredite, Zinsen, Rücklagen",
			},
			taxes: {
				title: "Steuern, Umlagen und Zuweisungen",
				description: "Laufende Einnahmen nach Arten, einzelne Steuern, Zuweisungen, Kreisumlage und Hebesätze.",
				promptLabel: "Steuern, Hebesätze, Kreisumlage, Zuweisungen",
			},
			tasks: {
				title: "Aufgabenbereiche und Produktgruppen",
				description: "Ausgaben, eigene Einnahmen und Zuschuss nach Aufgabenbereichen und Produktgruppen.",
				promptLabel: "Aufgabenbereiche und Produktgruppen",
			},
			topics: {
				title: "Alltagsthemen über die Jahre",
				description:
					"Alltagsthemen wie Kita, Schule, Feuerwehr, Bäder, Tourismus, Straßen, Steuern, Umlagen und Zinsen.",
				promptLabel: "Alltagsthemen (Kita, Schule, Feuerwehr, Straßen, Bäder)",
			},
			units: {
				title: "Einzelne Einrichtungen und Produkte",
				description: "Alle Einheiten und Produkte des neuesten Plans (Ausgaben, Einnahmen, Zuschuss).",
				promptLabel: "Einzelne Einrichtungen und Produkte",
			},
			investments: {
				title: "Investitionen",
				description: "Investitionen, Kredite, Tilgung und einzelne Vorhaben im neuesten Plan.",
				promptLabel: "Investitionen und Vorhaben",
			},
			supplements: {
				title: "Nachtragshaushalte",
				description: "Änderungen durch Nachtragshaushalte: Gesamtwerte und größte Änderungen (vorher/nachher).",
				promptLabel: "Nachtragshaushalte (vorher und nachher)",
			},
			terms: {
				title: "Wichtige Begriffe (Glossar)",
				description: "Alle wichtigen Haushaltsbegriffe in je einem Satz erklärt.",
				promptLabel: "Begriffe und Glossar",
			},
		} satisfies Record<BriefTopicId, { title: string; description: string; promptLabel: string }>,
		filesOverviewNoReserves: {
			title: "Überblick und alle Jahre",
			description: "Alle Haushaltsjahre, Kassenbestand, Kurzstand Schulden, Lücken und weitere Dateien.",
			promptLabel: "Überblick, alle Jahre, Kasse",
		},
		filesDebtNoSchedules: {
			title: "Schulden, Kredite und Zinsen",
			description: "Schuldenstand laut Statistik, neue Kredite, Tilgung und Zinsen.",
			promptLabel: "Schulden, Kredite, Zinsen",
		},
		filesDebtScheduleNoReserves: {
			title: "Schulden, Kredite und Zinsen",
			description: "Schuldenstand (Abschluss/Plan und Statistik), neue Kredite, Tilgung und Zinsen.",
			promptLabel: "Schulden, Kredite, Zinsen",
		},
		filesDebtNoScheduleWithReserves: {
			title: "Schulden, Kredite, Zinsen und Rücklagen",
			description: "Schuldenstand laut Statistik, neue Kredite, Tilgung, Zinsen, Eigenkapital und Rücklagen.",
			promptLabel: "Schulden, Kredite, Zinsen, Rücklagen",
		},
		sec3Heading: "Wichtige Begriffe (je ein Satz)",
		splitTitle: "{title} – Teil {partNum}",
		splitDescription: "Bereiche: {areas}.",
		splitPromptLabel: "{label} ({areas})",
		splitMoreSuffix: "+ {count} weitere",
		splitIndexHeading: "Teile nach Aufgabenbereichen",
		splitIndexIntro:
			"Diese Liste ist auf {count} Dateien nach Aufgabenbereichen aufgeteilt, damit jede Datei unter {limit} Zeichen bleibt:",
		sectionSplitDescription: "Abschnitte: {sections}.",
		sectionSplitPromptLabel: "Überblick Teil {partNum} ({sections})",
		sectionSplitIndexHeading: "Teile dieser Übersicht",
		sectionSplitIndexIntro: "Diese Übersicht ist auf {count} Dateien aufgeteilt (je unter {limit} Zeichen):",
		overviewSections: {
			years: "Jahre",
			cash: "Kassenbestand",
			debtSummary: "Schulden/Rücklagen (Kurzstand)",
			debtOnlySummary: "Schulden (Kurzstand)",
			reserves: "Rücklagen",
			loans: "Kredite/Zinsen",
			scheduleDebt: "Schulden (Abschluss/Plan)",
			debt: "Schulden",
			gaps: "Lücken",
			sources: "Quellen",
		},
		secOverviewDebtSummaryHeading: "Schulden und Rücklagen (Kurzstand)",
		secOverviewDebtOnlySummaryHeading: "Schulden (Kurzstand)",
		secOverviewDebtMoreLink:
			"Alle Tabellen zu Schulden, neuen Krediten, Tilgung, Zinsen, Eigenkapital und Rücklagen: {path}",
		secOverviewDebtOnlyMoreLink: "Alle Tabellen zu Schulden, neuen Krediten, Tilgung und Zinsen: {path}",
		unassignedAreaLabel: "Ohne Zuordnung",
		sourcesHeading: "Quellen, Lizenz und Begriffe",
		metaStatus: "Hinweis",
		metaStatusText: "Unabhängiges Projekt, keine Stelle von {municipality}; verbindlich: Originale ({documentsUrl}).",
		metaLicence: "Datenlizenz",
		metaLicenceLine: "{licence} ({url}) · Offener Haushalt {municipality}",
		metaPopulationAttribution: "Einwohnerzahlen",
		metaPopulationAttributionLine: "{publisher}, {licence} ({url}), {releaseLabel}",
		metaFinanceStatsAttribution: "Amtliche Finanzstatistik",
		metaFinanceStatsAttributionLine: "{sources} ({releaseLabel})",
		metaGlossary: "Begriffe (Glossar)",
		otherFilesHeading: "Weitere Dateien",
		sec4Heading: "Alle Haushaltsjahre im Überblick",
		sec4Intro:
			"Ergebnisplan/Abschluss, ältestes Jahr zuerst. Ist = Jahresabschluss, Plan = geplant, Finanzplanung = nicht beschlossen; Beträge nach Nachtrag.",
		sec4IntroProvisional:
			"Ergebnisplan, ältestes Jahr zuerst. Ist (vorl.) = vorläufiges Ergebnis aus einem späteren Plan, Plan = geplant, Finanzplanung = nicht beschlossen; Beträge nach Nachtrag.",
		sec4IntroMixed:
			"Ergebnisplan/Abschluss, ältestes Jahr zuerst. Ist (Abschluss) = Jahresabschluss, Ist (vorl.) = vorläufiges Ergebnis aus Plan, Plan = geplant, Finanzplanung = nicht beschlossen; Beträge nach Nachtrag.",
		sec4ColYear: "Jahr",
		sec4ColStatus: "Status",
		sec4ColIncome: "Einnahmen",
		sec4ColExpenses: "Ausgaben",
		sec4ColResult: "Ergebnis",
		sec4ColInterest: "Zinsen (netto)",
		sec4ColPerResident: "Ausg./Einw.",
		sec4ColResidents: "Einwohnerinnen und Einwohner (Stichtag)",
		sec4ColPage: "Pfad",
		sec4PopulationNote:
			"Je Einwohnerin und Einwohner: geteilt durch amtliche Einwohnerzahl am 31.12. des Vorjahres (sonst neueste frühere; Finanzplanung: neueste).",
		sec4NoPopulationNote:
			"Amtliche Einwohnerzahlen sind in dieser Veröffentlichung nicht enthalten; Pro-Kopf-Beträge werden daher nicht ausgewiesen.",
		sec4StatusActualAccounts: "Ist (Abschluss)",
		sec4StatusActualPlan: "Ist (vorl., Plan {planYear})",
		sec4StatusPlan: "Plan {planYear}",
		sec4StatusPlanSupplemented: "Plan {planYear} ({ordinal} Nachtr.)",
		sec4StatusPlanning: "Finanzplanung (Plan {planYear})",
		sec4ResultSurplus: "{amount} (Überschuss)",
		sec4ResultDeficit: "{amount} (Fehlbetrag)",
		sec4ResultBalanced: "{amount} (ausgeglichen)",
		sec4TrendLink: "Gesamtverlauf und Tabelle: {path}",
		secCashHeading: "Kassenbestand am Jahresende",
		secCashColYear: "Jahr",
		secCashColStatus: "Stand",
		secCashColClosing: "Endbestand Kasse",
		secCashColNote: "Hinweis",
		secCashPath: "Verlauf und Tabelle (Zeilen 44 bis 48): {path}",
		secCarryoverHeading: "Übertragene Ermächtigungen aus Jahresabschlüssen",
		secCarryoverIntro:
			"Geld aus einem Abschlussjahr, das nicht ausgegeben wurde und später noch für denselben Zweck ausgegeben werden darf (nur Positionen mit Betrag).",
		secCarryoverYearLine: "{year} ({path}): {items}",
		sec5Heading: "Steuern, Umlagen und Zuweisungen nach Jahren",
		sec5KindsHeading: "Laufende Einnahmen nach Arten",
		sec5KindsPathNote: "Seitenpfad je Jahr: {pattern} ({years}).",
		sec5KindsPathNoteSupp: "Seitenpfad je Jahr: {pattern} ({years}; * = aktueller Plan inkl. Nachtragshaushalt).",
		sec5ColKind: "Einnahmenart",
		sec5YearColActual: "{year} (Ist)",
		sec5YearColProvisional: "{year} (vorl. Ergebnis)",
		sec5YearColPlan: "{year} (Plan)",
		sec5YearColPlanSupp: "{year} (Plan*)",
		sec5YearColOrigPlan: "{year} (Ursprungsplan)",
		sec5DetailsHeading: "Einzelne Steuern, Zuweisungen und Umlagen (allgemeine Finanzwirtschaft)",
		sec5DetailsPathPrefix: "Seitenpfade je Jahr (nur vorhandene Seiten):",
		sec5DetailsPathTax: "Steuern {pattern} ({years})",
		sec5DetailsPathTransfer: "Zuweisungen {pattern} ({years})",
		sec5DetailsPathLevy: "Umlagen {pattern} ({years})",
		sec5DetailsPlanViewPaths: "Plan-Ansicht für {year} (Jahresabschluss ohne Einzelkonten): {paths}.",
		sec5DetailsAccountsOnlyNote:
			"Hinweis zu Jahresabschlüssen ({years}): Der veröffentlichte Jahresabschluss weist Einnahmen nur nach Arten aus (Tabelle unten); einzelne Steuern, Zuweisungen und Umlagen für {years} stammen aus dem jeweiligen Haushaltsplan.",
		sec5DetailsSupplementOriginalNote:
			"Hinweis zum Nachtrag {year}: Der Nachtragshaushalt nennt für {year} nur Zeilensummen ({rowSums}); die Spalte „{colHeader}“ zeigt daher die Einzelkonten des ursprünglichen Haushaltsplans {year} vor dem Nachtrag (Seiten: {taxPath}, {transferPath}; gültige Summen unter {incomePath}, Nachtragsvergleich unter {supplementPath}).",
		sec5TaxOverviewRowSumsNote:
			"Einzelne Posten für {year} laut Vorbericht des {ordinal} Nachtrags {sourcePlanYear} (Seite {page}), auf 1.000 € gerundet. Gültige Zeilensummen laut Nachtrag (exakt): {rowSums}.",
		sec5TaxOverviewTwoColsNote:
			"Für {year} ist die Spalte „{inForceCol}“ gültig (einzelne Posten laut Vorbericht des {ordinal} Nachtrags {sourcePlanYear}, Seite {page}, auf 1.000 € gerundet; rechnerischer Rest exakt); „{origCol}“ zeigt die exakten Einzelkonten des ursprünglichen Plans vor dem Nachtrag. Gültige Zeilensummen laut Nachtrag (exakt): {rowSums}.",
		sec5PartialRemainderRowLabel: "Übrige Posten dieser Zeile (rechnerischer Rest)",
		sec5RowSumEntry: "{label} (Zeile {row}): {amount}",
		sec5ColAccount: "Posten",
		sec5ColCategory: "Gruppe",
		sec5CatTax: "Steuer",
		sec5CatTransfer: "Zuweisung",
		sec5CatLevy: "Umlage",
		sec5NoDetailsNote:
			"Einzelne Steuer-, Zuweisungs- oder Umlagekonten sind in den freigegebenen Plänen dieser Veröffentlichung nicht aufgeschlüsselt.",
		sec5RatesHeading: "Amtliche Hebesätze (Steuersätze)",
		sec5RatesPathNote: "Seitenpfad: {path} (langer Verlauf: {devPath})",
		sec5RatesBreaksNote: "Brüche in den Hebesätzen und Steuern: {breaks}",
		sec5ColRate: "Hebesatz",
		sec5NoDataNote: "Aufgeschlüsselte Einnahmenarten liegen in dieser Veröffentlichung nicht vor.",
		sec6Heading: "Schulden, neue Kredite, Tilgung und Zinsen",
		sec6LoansHeading: "Kreditaufnahmen, Tilgung und Zinsen laut Haushaltsplänen und Jahresabschlüssen",
		sec6ColYear: "Jahr",
		sec6ColStatus: "Status / Quelle",
		sec6ColBorrowing: "Neue Kredite",
		sec6ColRepayment: "Tilgung",
		sec6ColInterestPaid: "Zinsausgaben",
		sec6ColInterestReceived: "Zinserträge",
		sec6ColInterestNet: "Zinsen netto",
		sec6ColPage: "Pfad",
		sec6DebtHeading: "Schuldenstand laut amtlicher Finanzstatistik (Kernhaushalt)",
		sec6DebtIntro:
			"Externe amtliche Quellen („–“ = kein Wert); leichte Abweichungen je Einw. durch unterschiedliche Einwohnerbasis/Rundung.",
		sec6DebtBreaksNote: "Brüche (Werte davor und danach nicht vergleichen): {breaks}",
		sec6BreakShort: {
			censusYear: "Einwohnerbasis Zensus {year}",
			populationBasis: "neue Einwohnerbasis",
			cashCredits: "Kassenkredite zählen mit",
			sharedCashOffice: "Einheitskassen zählen mit",
			cashOfficeOperator: "Kassenführer-Verbindlichkeiten entfallen",
			definition: "geänderte Abgrenzung",
			accountingBasis: "Umstellung Kameralistik → Doppik",
			sourceSwitch: "Quellenwechsel",
		},
		sec6DebtColYear: "Jahr",
		sec6DebtColTotal: "Schulden gesamt",
		sec6DebtColNonPublic: "Nur nicht-öff. Bereich",
		sec6DebtColPerResPrimary: "Je Einw. (Wegweiser)",
		sec6DebtColPerResStat: "Je Einw. (Stat. Amt)",
		sec6DebtColSource: "Quelle",
		sec6DebtPage: "Seitenpfad: {path} (langer Verlauf ab {firstYear}: {devPath})",
		sec6NoDebtStatsNote: "Amtliche Schuldenstatistiken (Kernhaushalt) sind in dieser Veröffentlichung nicht enthalten.",
		sec6ScheduleDebtHeading: "Schuldenstand laut Jahresabschlüssen und Haushaltsplan (Kernhaushalt und Betriebe)",
		sec6ScheduleDebtColCoreLoans: "Investitionskredite",
		sec6ScheduleDebtColCashLoans: "Kassenkredite",
		sec6ScheduleDebtColCoreSum: "Summe Kernhaushalt",
		sec6ScheduleDebtColPublicInst: "Kommunalunternehmen (>50 %, nicht addiert)",
		sec6ScheduleDebtColEnterprises: "Eigenbetriebe (nicht addiert)",
		sec6ScheduleDebtSources: "Quellen: {sources}",
		sec6ScheduleDebtPage: "Langer Verlauf, Fälligkeiten und Tabelle: {devPath}",
		secReservesHeading: "Eigenkapital, Rücklagen und Rückstellungen",
		secReservesColYear: "Jahr",
		secReservesColEquity: "Eigenkapital",
		secReservesColGeneralReserve: "Allg. Rücklage",
		secReservesColResultReserve: "Ergebnisrücklage",
		secReservesColCarriedDeficit: "Vorgetr. Fehlbetrag",
		secReservesColAnnualResult: "Jahresergebnis",
		secReservesPath: "Verlauf und Tabelle: {path}",
		sec7Heading: "Aufgabenbereiche und Produktgruppen",
		sec7Intro:
			"Ausgaben, eigene Einnahmen und Zuschuss (Ausgaben minus Einnahmen; positiv = aus allgemeinen Mitteln finanziert, negativ = Überschuss).",
		sec7CombinedNote:
			"Neuester Plan {planYear} ({planStatus}) und neuestes Ergebnis mit Aufgaben-Aufschlüsselung {actualYear} ({actualStatus}). Pfade mit {yearPlaceholder} gelten für das jeweils genannte Jahr.",
		sec7PathPrefixNote: "Seitenpfad für Einträge ohne führendes „/“: {prefix}{slugPlaceholder}/.",
		sec7SingleNote: "Neuester Haushaltsplan {year} ({status}).",
		sec7AccountsOnlyActualNote:
			"Der veröffentlichte Jahresabschluss {year} schlüsselt den Haushalt nur nach Arten auf, nicht nach Aufgabenbereichen oder Produktgruppen (Pfad: {path}).",
		sec7ColCode: "Code",
		sec7ColName: "Bereich / Produktgruppe",
		sec7ColExpenses: "Ausgaben",
		sec7ColIncome: "Einnahmen",
		sec7ColNet: "Zuschuss",
		sec7ColExpensesYear: "Ausg. {year}",
		sec7ColIncomeYear: "Einn. {year}",
		sec7ColNetYear: "Zuschuss {year}",
		sec7ColPage: "Pfad",
		sec8Heading: "Alltagsthemen über die Jahre (mit Suchbegriffen)",
		sec8Intro:
			"Bündelt zusammengehörige Haushaltsposten unter Alltagsbegriffen. Angegeben sind Suchbegriffe (Synonyme), die Jahresreihe und das Pfadmuster je Haushaltsjahr.",
		sec8SynonymsLabel: "Suchbegriffe",
		sec8NewestSummaryExpenses:
			"Aktuell ({year}, {status}): Ausgaben {expenses}, eigene Einnahmen {income}, Zuschuss {subsidy}.",
		sec8NewestSummaryIncome: "Aktuell ({year}, {status}): Einnahmen {income}.",
		sec8NewestSummaryInterest:
			"Aktuell ({year}, {status}): Zinsausgaben {paid}, Zinserträge {received}, Zinsen netto {net}.",
		sec8SupplementDroppedNote:
			"Hinweis zu {year}: Der Nachtragshaushalt nennt für dieses Thema keine Einzelkonten, sondern nur Zeilensummen ({rowSums}; Einzelkonten des Ursprungsplans siehe {taxesPath}).",
		sec8CourseLabelExpenses: "Verlauf (Ausgaben)",
		sec8CourseLabelIncome: "Verlauf (Einnahmen)",
		sec8CourseLabelInterest: "Verlauf (Zinsausgaben)",
		sec8TagActual: "Ist",
		sec8TagProvisional: "vorl. Ergebnis",
		sec8TagPlanned: "Plan",
		sec8TagPlanning: "Finanzplanung",
		sec8PagePattern: "Seitenpfad je Jahr: {pattern} (vorhanden für {years}; Finanzplanung: {trendPath})",
		sec8PagePatternNoPlanning: "Seitenpfad je Jahr: {pattern} (vorhanden für {years})",
		sec8NoTopicsNote: "Für diese Veröffentlichung sind keine kuratierten Alltagsthemen hinterlegt.",
		sec9Heading: "Alle Einheiten des neuesten Plans ({year}, {status})",
		sec9Intro:
			"Neuester Plan, nach Ausgaben sortiert; Zuschuss = Ausgaben minus Einnahmen. Seitenadresse jeder Einheit: {pathPattern}",
		sec9ColName: "Einheit",
		sec9ColCode: "Code",
		sec9ColExpenses: "Ausgaben",
		sec9ColIncome: "Einnahmen",
		sec9ColNet: "Zuschuss",
		sec9ColSlug: "Slug",
		sec9NoUnitsNote: "Für den neuesten Plan liegen keine einzelnen Einheiten vor.",
		sec10Heading: "Investitionen im neuesten Plan ({year}, {status})",
		sec10SummaryLine:
			"Einzahlungen aus Investitionen: {investingIn} · Auszahlungen für Investitionen: {investingOut} · Investitionssaldo: {investing} · Neue Kredite: {borrowing} · Tilgung: {repayment}. Pfad: {path}",
		sec10ColUnit: "Vorhaben / Einheit",
		sec10ColArea: "Aufgabenbereich",
		sec10ColAmount: "Auszahlungen",
		sec10ColShare: "Anteil",
		sec10ColPage: "Pfad",
		sec10NoInvestmentsNote: "Im neuesten Haushaltsplan sind keine einzelnen Investitionsauszahlungen ausgewiesen.",
		sec11Heading: "Änderungen durch Nachtragshaushalte (vorher und nachher)",
		sec11Subheading: "{docLabel} (Stand {date}) – Vergleichsseite: {path}",
		sec11SubheadingNoDate: "{docLabel} – Vergleichsseite: {path}",
		sec11OverallHeading: "Gesamtwerte (vorher und nachher)",
		sec11UnitsHeading: "Größte Änderungen nach Einheiten",
		sec11ColItem: "Posten",
		sec11ColUnit: "Einheit",
		sec11ColChanges: "Änderungen (vorher → aktuell, Differenz)",
		sec11ColOriginal: "Ursprünglich",
		sec11ColInForce: "Aktuell",
		sec11ColDiff: "Änderung",
		sec11ColNote: "Hinweis",
		sec11ColPage: "Pfad",
		sec11ChangeEntry: "{measure}: {original} → {inForce} ({diff})",
		sec11UnitsPathPrefixNote: "Seitenpfad für Einträge ohne führendes „/“: {prefix}{slugPlaceholder}/.",
		sec11MoreUnitsNote:
			"Weitere {count} geänderte Einheiten (kleinere Abweichungen): vollständige Übersicht unter {path}.",
		sec11NoSupplementsNote: "In dieser Veröffentlichung ist kein Nachtragshaushalt angewandt.",
		sec12Heading: "Was nicht in den Daten steht – und wen man dann fragt",
		sec12HeldBackHeading: "Zurückgehaltene Tabellen in dieser Veröffentlichung",
		sec12HeldBackDocLine: "{docLabel}: {detail}",
		sec12NoAccountsYears: "Ohne Jahresabschluss (Plan oder vorl. Ergebnis): {years}.",
		sec12PlanningYears: "Finanzplanung (nicht beschlossen): {years}.",
		sec12MissingPopulation: "Keine amtlichen Einwohnerzahlen enthalten.",
		sec12MissingFinanceStats: "Keine externe amtliche Finanz- und Schuldenstatistik enthalten.",
		sec12FixedLimits: [
			"Keine Einzelrechnungen, Aufträge, Gehälter oder persönlichen Daten.",
			"Keine politischen Begründungen, Debatten oder Protokolle.",
			"Keine Vergleichszahlen anderer Gemeinden außerhalb dieses Portals.",
		],
		sec12WhomToAsk: "Weitere Auskünfte: Verwaltung {municipality} oder Originale ({documentsUrl}).",
		yearPlaceholder: "<Jahr>",
		slugPlaceholder: "<Slug>",
		notReported: "nicht ausgewiesen",
		dash: "–",
	},
	dataGaps: {
		documentsLinkLabel: "Originaldokumente unter Quellen und Daten",
		comparisonLinkLabel: "{name} ({host})",
		items: {
			reserves: {
				title: "Rücklagen und Bilanz",
				sentence:
					"Rücklagen und Eigenkapital stehen in der Bilanz im Jahresabschluss; den Kassenbestand zeigt das Portal getrennt.",
			},
			balanceSheetOnly: {
				title: "Vollständige Bilanz",
				sentence:
					"Die vollständige Bilanz mit Vermögen und allen Schuldenposten zeigt das Portal nicht; sie steht im Jahresabschluss.",
			},
			staffPlan: {
				title: "Stellenplan",
				sentence: "Den Stellenplan zeigt das Portal nicht; er steht im Original-Haushaltsplan.",
			},
			municipalWorks: {
				title: "Gemeindewerke und ausgegliederte Betriebe",
				sentence: "Ausgegliederte Betriebe wie Gemeindewerke stehen nicht im Kernhaushalt; sie rechnen getrennt ab.",
			},
			comparison: {
				title: "Vergleich mit anderen Gemeinden",
				sentenceWithSource:
					"Vergleichswerte anderer Gemeinden fehlen im Portal; Vergleiche bietet der Wegweiser Kommune.",
				sentenceNoSource:
					"Vergleichswerte anderer Gemeinden fehlen im Portal; Vergleiche bieten amtliche Statistikportale.",
			},
			reasons: {
				title: "Gründe für Änderungen",
				sentence: "Gründe für Änderungen nennt das Portal nicht; sie stehen im Vorbericht der Originaldokumente.",
			},
		},
	},
	cash: {
		heading: "Wie viel Geld ist am Jahresende in der Kasse?",
		answerAccounts: "Ende {year} lagen laut Jahresabschluss {amount} in der Kasse.",
		answerAccountsAndPlan:
			"Ende {accountsYear} lagen laut Jahresabschluss {accountsAmount} in der Kasse; der {planLabel} plant für Ende {planYear} {planAmount}.",
		answerProvisional: "Ende {year} lagen laut vorläufigem Ergebnis ({planLabel}) {amount} in der Kasse.",
		answerProvisionalAndPlan:
			"Ende {provYear} lagen laut vorläufigem Ergebnis ({provPlanLabel}) {provAmount} in der Kasse; der {planLabel} plant für Ende {planYear} {planAmount}.",
		answerPlanOnly: "Der {planLabel} plant für Ende {planYear} {planAmount} in der Kasse.",
		answerFollowUpOriginalPlan: "Nach dem ursprünglichen Plan {planYear} wären es Ende {lastYear} {lastAmount}.",
		answerFollowUpPlan: "Nach dem {planLabel} wären es Ende {lastYear} {lastAmount}.",
		negativePlanNote:
			"Ein negativer geplanter Kassenbestand ist keine langfristige Schuld. Nach dieser Rechnung bräuchte die Gemeinde dann einen Kassenkredit. Ein Plan sagt aber den Kontostand nicht voraus.",
		chartTitle: "Kassenbestand am Jahresende ({firstYear}–{lastYear})",
		chartAltPrefix: "Verlauf des Kassenbestands am Jahresende ({firstYear} bis {lastYear}, nicht preisbereinigt):",
		legendAccounts: "Jahresabschluss",
		legendProvisional: "vorläufiges Ergebnis (Plan)",
		legendPlanInForce: "Plan (gültig)",
		legendOriginalPlan: "beruht auf dem ursprünglichen Plan",
		legendZeroLine: "0 € (darunter Kassenkreditbedarf)",
		pointAlt: "{year} ({status}): {amount}",
		statusAccounts: "Jahresabschluss",
		statusProvisional: "vorläufiges Ergebnis (Plan {planYear})",
		statusPlan: "Plan {planYear}",
		statusPlanSupp: "Plan {planYear} (inkl. {ordinal} Nachtrag)",
		statusOriginalPlan: "beruht auf dem ursprünglichen Plan {planYear}",
		tableSummary: "Als Tabelle anzeigen: Kassenbestand am Jahresende (Zeilen 44 bis 48)",
		tableCaption:
			"Kassenbestand am Jahresende und seine Bestandteile (Zeilen 44 bis 48 des Gesamtfinanzplans bzw. der Gesamtfinanzrechnung, ganze Euro, nicht preisbereinigt).",
		tableRegionLabel: "Tabelle zum Kassenbestand am Jahresende nach Jahren",
		colYear: "Jahr",
		colStatus: "Stand / Quelle",
		colRow44: "Zeile 44 (Änderung Finanzmittel)",
		colRow45: "Zeile 45 (Anfangsbestand)",
		colRow46: "Zeile 46 (Sonstige haushaltsunwirksame Auszahlungen)",
		colRow47: "Zeile 47 (Sonstige haushaltsunwirksame Einzahlungen)",
		colRow48: "Zeile 48 (Endbestand Kasse)",
		colNote: "Hinweis",
		noteOriginalPlan: "beruht auf dem ursprünglichen Plan",
		breaksHeading: "Hinweise zu Brüchen im Verlauf:",
		breakPreSupplement:
			"Im {docLabel} wurde der Anfangsbestand {toYear} mit dem Nachtrag angepasst ({fromYear} endet mit {prevClosing}; {toYear} beginnt mit {nextOpening}).",
		breakPostSupplementOriginal:
			"Der Plan mit Nachtrag endet {fromYear} mit {prevClosing}; der ursprüngliche Plan beginnt {toYear} mit {nextOpening}. Die Jahre ab {toYear} hat der Nachtrag nicht neu gerechnet.",
		breakUnpopulatedOpening:
			"Im {docLabel} war der Anfangsbestand {toYear} nicht ausgefüllt ({fromYear} endet mit {prevClosing}; {toYear} beginnt mit {nextOpening}).",
		breakGeneric: "Im {docLabel} endet {fromYear} mit {prevClosing}; {toYear} beginnt mit {nextOpening}.",
		noteNonComparableHeading: "Dokumente ohne vergleichbaren Kassenbestand (nicht im Diagramm):",
		noteNonComparableUnpopulated:
			"{docLabel}: kein Punkt im Diagramm – der Anfangsbestand (Zeile 45) ist in diesem Plan nicht ausgefüllt.",
		noteNonComparableGeneric:
			"{docLabel}: kein Punkt im Diagramm – der Kassenbestand dieses Dokuments lässt sich nicht mit den anderen Jahren vergleichen.",
		noteAccountsDetailMissing:
			"Für Jahresabschlüsse zeigt dieses Portal bisher nur den Anfangsbestand (Zeile 45) und den Endbestand (Zeile 48). Die Zeilen 44, 46 und 47 stehen im Dokument, fehlen hier aber noch.",
		csvLabel: "Kassenbestand nach Jahren als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
		csvColYear: "Jahr",
		csvColStatus: "Stand",
		csvColRow44: "Zeile 44 (EUR)",
		csvColRow45: "Zeile 45 (EUR)",
		csvColRow46: "Zeile 46 (EUR)",
		csvColRow47: "Zeile 47 (EUR)",
		csvColRow48: "Zeile 48 Endbestand (EUR)",
		csvColNote: "Hinweis",
		thirdPartyNote:
			"Ein Teil des Geldes in der Kasse gehört anderen (fremde Finanzmittel): Ende {year} waren das {amount}.",
		thirdPartyNotePlanned:
			"Ein Teil des geplanten Geldes in der Kasse gehört anderen (fremde Finanzmittel): für Ende {year} sind {amount} eingeplant.",
	},
	schedules: {
		rowLabels: {
			core_loans: "Investitionskredite",
			cash_loans: "Kassenkredite",
			public_institutions_gt50: "Kommunalunternehmen (> 50 %)",
			municipal_enterprises: "Eigenbetriebe und andere Sondervermögen",
			companies: "Gesellschaften (> 50 %)",
			credit_like: "Kreditähnliche Rechtsgeschäfte",
			investment_loans: "Investitionskredite",
			equity_total: "Eigenkapital gesamt",
			general_reserve: "Allgemeine Rücklage",
			result_reserve: "Ergebnisrücklage",
			carried_forward_deficit: "Vorgetragener Fehlbetrag / Überschuss",
			annual_result: "Jahresergebnis",
			provisions_total: "Rückstellungen gesamt",
			provisions_pensions: "Pensionsrückstellungen",
			third_party_closing: "Fremde Finanzmittel (Endbestand)",
		},
		debt: {
			sentenceAuditedPerResPlannedCash:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss), das sind {perResidentAmount} je Einwohnerin und Einwohner. Wird bis Ende {plannedYear} alles so gebaut und geliehen wie geplant, wären es {plannedAmount}, davon {plannedCashAmount} kurzfristige Kassenkredite.",
			sentenceAuditedNoPerResPlannedCash:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss). Wird bis Ende {plannedYear} alles so gebaut und geliehen wie geplant, wären es {plannedAmount}, davon {plannedCashAmount} kurzfristige Kassenkredite.",
			sentenceAuditedPerResPlannedNoCash:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss), das sind {perResidentAmount} je Einwohnerin und Einwohner. Wird bis Ende {plannedYear} alles so gebaut und geliehen wie geplant, wären es {plannedAmount}, ohne kurzfristige Kassenkredite.",
			sentenceAuditedNoPerResPlannedNoCash:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss). Wird bis Ende {plannedYear} alles so gebaut und geliehen wie geplant, wären es {plannedAmount}, ohne kurzfristige Kassenkredite.",
			sentenceAuditedPerResOnly:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss), das sind {perResidentAmount} je Einwohnerin und Einwohner.",
			sentenceAuditedOnly:
				"Ende {auditedYear} hatte {municipality} im Kernhaushalt {auditedAmount} Schulden (laut Jahresabschluss).",
			questionFigureAuditedPerResPlanned:
				"{auditedYear} (Jahresabschluss): {auditedAmount} ({perResidentAmount} je Einwohnerin und Einwohner); {plannedYear} (Plan): {plannedAmount}",
			questionFigureAuditedNoPerResPlanned:
				"{auditedYear} (Jahresabschluss): {auditedAmount}; {plannedYear} (Plan): {plannedAmount}",
			questionFigureAuditedPerResOnly:
				"{auditedYear} (Jahresabschluss): {auditedAmount} ({perResidentAmount} je Einwohnerin und Einwohner)",
			questionFigureAuditedOnly: "{auditedYear} (Jahresabschluss): {auditedAmount}",
			questionBodyPlannedCash:
				"Der Stand für {plannedYear} gilt nur, wenn alles wie geplant gebaut und geliehen wird. Davon wären {plannedCashAmount} kurzfristige Kassenkredite.",
			questionBodyPlannedNoCash:
				"Der Stand für {plannedYear} gilt nur, wenn alles wie geplant gebaut und geliehen wird. Kurzfristige Kassenkredite sind dafür nicht geplant.",
			questionBodyAuditedOnly:
				"Der Betrag umfasst Investitions- und Kassenkredite im Kernhaushalt laut Jahresabschluss.",
			sourceBreakNote:
				"Wechsel der Quelle: Bis {statLastYear} zeigt die Linie die amtliche Statistik, ab {firstAuditedYear} die geprüften Jahresabschlüsse der Gemeinde (Investitions- und Kassenkredite im Kernhaushalt).",
			breaksAndPlanIntro:
				"Die Linie ist an jedem Bruch in der Zeitreihe und zwischen Abschluss und Plan unterbrochen; die Erklärung der Brüche steht unter dem Diagramm. Werte vor und nach einem Bruch werden nicht miteinander verglichen.",
			chartTitle: "Schulden im Kernhaushalt ({firstYear}–{lastYear})",
			chartAltBase:
				"Verlauf der Schulden im Kernhaushalt ({firstYear} bis {lastYear}, Investitions- und Kassenkredite, nicht preisbereinigt).",
			chartAltBreak:
				" Bruch im Jahr {firstAuditedYear}: Wechsel von der amtlichen Statistik (bis {statLastYear}) zu den geprüften Jahresabschlüssen.",
			chartAltAudited: " Neuester geprüfter Stand Ende {auditedYear}: {auditedAmount}.",
			chartAltPlanned:
				" Zwischen Abschluss und Plan ist die Linie unterbrochen. Geplanter Verlauf {plannedFirstYear} bis {plannedLastYear} (gestrichelt, Plan und keine Prognose): Ende {plannedLastYear} {plannedAmount}.",
			chartAltPlannedSingle:
				" Zwischen Abschluss und Plan ist die Linie unterbrochen. Geplanter Stand Ende {plannedYear} (gestrichelt, Plan und keine Prognose): {plannedAmount}.",
			colGroupCore: "Kernhaushalt",
			colGroupEnterprises: "Ausgegliederte Betriebe (nicht addiert)",
			colCoreSum: "Summe Kernhaushalt",
			colStatus: "Stand / Quelle",
			colStatusCore: "Stand / Quelle (Kernhaushalt)",
			csvColEnterpriseSource: "Quelle ausgegliederte Betriebe",
			enterpriseSourcesPrefix: "Quelle ausgegliederte Betriebe:",
			tableBreakRef: "Bruch {num}",
			withdrawnAlt: "entfallen (siehe Fußnote)",
			statusStats: "Amtliche Statistik",
			statusAccounts: "Jahresabschluss {year}",
			statusPlan: "Plan ({doc})",
			docSupplementLabel: "{ordinal} Nachtrag {year}",
			tableCaption:
				"Schulden im Kernhaushalt nach Jahren (Investitionskredite, Kassenkredite und deren Summe; ganze Euro, nicht preisbereinigt). Rechts davon, klar getrennt und nie zur Summe addiert, stehen die im Plan ausgewiesenen Schulden ausgegliederter Betriebe.",
			tableCaptionNoEnterprises:
				"Schulden im Kernhaushalt nach Jahren (Investitionskredite, Kassenkredite und deren Summe; ganze Euro, nicht preisbereinigt).",
			enterpriseFootnotePrefix: "Fußnote aus dem Plan:",
			enterpriseFootnoteWithColumn: "Fußnote aus dem Plan ({column}): {note}",
			enterpriseFootnoteWithColumnAndYears: "Fußnote aus dem Plan ({column}, {years}): {note}",
			maturityHeading: "Wann müssen die Kredite zurückgezahlt werden?",
			maturityBarLead: "Von den {total} Investitionskrediten (Jahresabschluss {year}) werden fällig:",
			maturitySentence:
				"Von den {total} Investitionskrediten (Jahresabschluss {year}) werden {lt1y} innerhalb eines Jahres, {y1to5} in ein bis fünf Jahren und {gt5y} später fällig.",
			maturityBarAria:
				"Restlaufzeiten der Investitionskredite Ende {year} (gesamt {total}): {lt1y} bis 1 Jahr, {y1to5} in 1 bis 5 Jahren, {gt5y} über 5 Jahre.",
			maturityLt1y: "Bis 1 Jahr",
			maturity1to5y: "1 bis 5 Jahre",
			maturityGt5y: "Über 5 Jahre",
			maturityDiffSummary: "Hinweis zur gedruckten Summe im Dokument ({year})",
			maturityDiffIntro:
				"Im Jahresabschluss {year} (Seite {page}) stimmen die gedruckten Teilbeträge und die gedruckte Summe der Restlaufzeiten nicht überein; das Portal zeigt die gedruckten Werte unverändert:",
			maturityDiffTableLabel: "Abweichung der gedruckten Summe in der Verbindlichkeitenübersicht",
		},
		reserves: {
			heading: "Wie viel hat die Gemeinde zurückgelegt?",
			answerSpan:
				"Ende {toYear} lag das Eigenkapital laut Jahresabschluss bei {toAmount}; {fromYear} waren es {fromAmount}.",
			answerSingle: "Ende {year} lag das Eigenkapital laut Jahresabschluss bei {amount}.",
			answerSinglePlanned: "Für Ende {year} ist laut {doc} ein Eigenkapital von {amount} geplant.",
			explainer:
				"Eigenkapital ist kein Geld auf dem Konto, sondern der rechnerische Unterschied zwischen dem Vermögen der Gemeinde (wie Gebäuden und Straßen) und ihren Schulden und Verpflichtungen.",
			provisionsWithPensions:
				"Daneben weist die Gemeinde im Jahresabschluss {year} {totalAmount} an Rückstellungen aus – Geld, das sie später zahlen muss, vor allem für Pensionen ({pensionsAmount}).",
			provisionsTotalOnly:
				"Daneben weist die Gemeinde im Jahresabschluss {year} {totalAmount} an Rückstellungen aus – Geld, das sie später zahlen muss.",
			provisionsPlannedWithPensions:
				"Daneben plant die Gemeinde laut {doc} für Ende {year} {totalAmount} an Rückstellungen ein – Geld, das sie später zahlen muss, vor allem für Pensionen ({pensionsAmount}).",
			provisionsPlannedTotalOnly:
				"Daneben plant die Gemeinde laut {doc} für Ende {year} {totalAmount} an Rückstellungen ein – Geld, das sie später zahlen muss.",
			chartTitle: "Eigenkapital am Jahresende ({firstYear}–{lastYear})",
			chartAlt:
				"Eigenkapital am Jahresende laut Jahresabschlüssen ({firstYear} bis {lastYear}, nicht preisbereinigt): von {firstAmount} ({firstYear}) auf {lastAmount} ({lastYear}).",
			chartAltSingle: "Eigenkapital am Jahresende laut Jahresabschluss ({year}, nicht preisbereinigt): {amount}.",
			chartAltSinglePlanned:
				"Geplantes Eigenkapital am Jahresende ({year}, laut {doc}, nicht preisbereinigt): {amount}.",
			tableTitle: "Eigenkapital und Rücklagen nach Jahren",
			tableSummary: "Als Tabelle anzeigen: Eigenkapital und Rücklagen nach Jahren",
			tableRegionLabel: "Tabelle zu Eigenkapital und Rücklagen nach Jahren",
			tableCaption:
				"Eigenkapital am Jahresende und seine Bestandteile laut Jahresabschlüssen (ganze Euro, nicht preisbereinigt).",
			tableCaptionMixed:
				"Eigenkapital am Jahresende und seine Bestandteile laut Jahresabschlüssen und Plan (ganze Euro, nicht preisbereinigt).",
			tableCaptionPlanned:
				"Geplantes Eigenkapital am Jahresende und seine Bestandteile laut Plan (ganze Euro, nicht preisbereinigt).",
			csvLabel: "Eigenkapital und Rücklagen als CSV herunterladen",
			csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
		},
	},
	carryover: {
		sectionId: "uebertraege",
		heading: "Was aus {year} noch ausgegeben werden darf",
		leadWithPrintedTotal:
			"Aus {year} wurden {total} als übertragene Ermächtigungen in das nächste Jahr mitgenommen – Geld, das nicht ausgegeben wurde und später noch für denselben Zweck ausgegeben werden darf.",
		leadNoPrintedTotal:
			"Aus {year} wurden Mittel als übertragene Ermächtigungen in das nächste Jahr mitgenommen – Geld, das nicht ausgegeben wurde und später noch für denselben Zweck ausgegeben werden darf.",
		unitLineOne: "1 Betrag aus {year} darf noch später ausgegeben werden:",
		unitLineMany: "{count} Beträge aus {year} dürfen noch später ausgegeben werden:",
		unitLineWithTotalOne: "Aus {year} wurden {total} übertragen (1 Posten):",
		unitLineWithTotalMany: "Aus {year} wurden {total} übertragen ({count} Posten):",
		unitLineLinkLabel: "Liste ansehen",
		detailsSummary: "Übertragene Ermächtigungen im Einzelnen anzeigen ({count})",
		groupInvesting: "Investitionen",
		groupFinancing: "Kredite",
		groupOperatingResult: "Laufender Betrieb",
		groupOperatingFinancialNote: "Dieselben Mittel, wie die Finanzrechnung sie als Auszahlung nennt",
		csvGroupOperatingMirror: "Laufender Betrieb (Finanzrechnung – Auszahlung)",
		tableCaption: "Übertragene Ermächtigungen aus dem Jahresabschluss {year} (nur Positionen mit Betrag, ganze Euro).",
		tableRegionLabel: "Tabelle der übertragenen Ermächtigungen aus {year}",
		colGroup: "Gruppe",
		colStatement: "Plan / Bereich",
		colRow: "Zeile",
		colAccount: "Konto",
		colLabel: "Bezeichnung",
		colAmount: "Übertragen ({year})",
		stmtResult: "Ergebnisrechnung",
		stmtFinancial: "Finanzrechnung",
		csvLabel: "Übertragene Ermächtigungen {year} als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
	},
	accountsRestatement: {
		line: "Hinweis zu den Summen {priorYear}: Der spätere Jahresabschluss {laterYear} weicht in seiner Vorjahresspalte davon ab ({diffs}).",
		diffIncome: "Erträge {diff}",
		diffExpenses: "Aufwendungen {diff}",
		diffResult: "Ergebnis {diff}",
		laterDocLink: "Jahresabschluss {laterYear}",
	},
	operatingPayments: {
		heading: "Laufende Zahlungen im Vergleich zum Ergebnis",
		sentenceAccounts:
			"Das Jahresergebnis {year} ({result}) weicht vom Saldo der laufenden Ein- und Auszahlungen ({operatingBalance}) ab, weil im Ergebnis auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen stecken.",
		sentenceAccountsEqual:
			"Das Jahresergebnis {year} und der Saldo der laufenden Ein- und Auszahlungen stimmen überein ({result}); im Ergebnis stehen sonst auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen.",
		sentenceProvisional:
			"Das vorläufige Ergebnis {year} ({result}) weicht vom vorläufigen Saldo der laufenden Ein- und Auszahlungen ({operatingBalance}) ab, weil im Ergebnis auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen stecken.",
		sentenceProvisionalEqual:
			"Das vorläufige Ergebnis {year} und der vorläufige Saldo der laufenden Ein- und Auszahlungen stimmen überein ({result}); im Ergebnis stehen sonst auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen.",
		sentencePlan:
			"Das geplante Ergebnis {year} ({result}) weicht vom geplanten Saldo der laufenden Ein- und Auszahlungen ({operatingBalance}) ab, weil im Ergebnisplan auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen stecken.",
		sentencePlanEqual:
			"Das geplante Ergebnis {year} und der geplante Saldo der laufenden Ein- und Auszahlungen stimmen überein ({result}); im Ergebnisplan stehen sonst auch Buchungen ohne Geldfluss wie Abschreibungen und Rückstellungen.",
		sentenceNoResult:
			"Der Saldo der laufenden Ein- und Auszahlungen liegt {year} bei {operatingBalance}; im Ergebnisplan stehen zusätzlich Buchungen ohne Geldfluss wie Abschreibungen.",
		detailsSummary: "Laufende Ein- und Auszahlungen als Tabelle anzeigen",
		tableCaption: "Laufende Ein- und Auszahlungen und Finanzmittelüberschuss/-fehlbetrag für {year} (ganze Euro).",
		tableRegionLabel: "Tabelle der laufenden Ein- und Auszahlungen {year}",
		colRow: "Zeile",
		colLabel: "Bezeichnung",
		colAmount: "Betrag {year}",
		colUpdatedPlan: "Fortgeschr. Plan {year}",
		totalOperatingInLabel: "Einzahlungen aus laufender Verwaltungstätigkeit",
		totalOperatingOutLabel: "Auszahlungen aus laufender Verwaltungstätigkeit",
		totalOperatingBalanceLabel: "Saldo aus laufender Verwaltungstätigkeit",
		totalNetBalanceLabel: "Finanzmittelüberschuss / -fehlbetrag",
		csvLabel: "Laufende Zahlungen {year} als CSV herunterladen",
		csvMeta: "(UTF-8 mit BOM, kommagetrennt, ganze Euro)",
	},
	wholeBudget: {
		headingActual: "Wie viel hat {municipality} {year} insgesamt ausgegeben?",
		headingPlanned: "Wie viel plant {municipality} {year} insgesamt auszugeben?",
		partsHeading: "Woraus besteht der Gesamthaushalt?",
		yearLinkLabel: "Alle Zeilen des Gesamthaushalts",
		dataCellLink: "Alle Zeilen",
		dataYearLink: "Alle Zeilen des Gesamthaushalts {year}",
		accountsTablesHeading: "Tabellen aus dem Jahresabschluss {year}",
		planTablesHeading: "Tabellen aus dem Haushaltsplan {planYear}",
		accountsBasisNote:
			"Die Hauptzahlen und die Jahresabschluss-Tabellen oben stammen aus dem Jahresabschluss {year}; darunter bleiben die Tabellen des Haushaltsplans {planYear} mit ihren eigenen Spalten erhalten.",
		planSourceHeading: "Quelle der Planzahlen {planYear}",
		accountsTotalLabels: {
			income: "Erträge",
			expenses: "Aufwendungen",
			result: "Jahresergebnis",
			operating_in: "Einzahlungen aus laufender Verwaltungstätigkeit",
			operating_out: "Auszahlungen aus laufender Verwaltungstätigkeit",
			operating: "Saldo aus laufender Verwaltungstätigkeit",
			investing_in: "Einzahlungen aus Investitionstätigkeit",
			investing_out: "Auszahlungen aus Investitionstätigkeit",
			investing: "Saldo aus Investitionstätigkeit",
			balance: "Finanzmittelüberschuss / -fehlbetrag",
			opening_cash: "Anfangsbestand an Finanzmitteln",
			closing_cash: "Endbestand an Finanzmitteln",
		},
	},
	questions: {
		heading: "Häufige Fragen",
		eyebrow: "Kurz erklärt",
		introSentences: [
			"Ein Haushaltsplan legt fest, wie viel Geld die Gemeinde einnehmen und ausgeben will.",
			"Der laufende Betrieb steht im Ergebnisplan, etwa für Kitas, Personal und Straßen.",
			"Bauten, Investitionen und Kredite stehen getrennt davon im Finanzplan.",
			"Ein Plan zeigt geplante Beträge, ein Jahresabschluss die tatsächlichen.",
		],
		topAskAiPrompt: "Eigene Frage stellen?",
		bottomAskAiPrompt: "Ihre Frage war nicht dabei?",
		askAiLinkLabel: "KI fragen",
		notInPortalLabel: "Nicht im Portal enthalten",
		independentLabel: "Unabhängiges Portal, keine offizielle Stelle",
		statusPlanned: "geplant",
		statusActual: "tatsächlich",
		statusPlanWithSupplement: "geplant, inkl. {ordinal} Nachtrag",
		statusStatsActual: "tatsächlich, amtliche Statistik",
		statusTaxRatesBylaw: "Haushaltssatzung",
		statusTaxRatesStats: "amtliche Statistik",
		q1: {
			question: "Was ist ein kommunaler Haushalt – und was bedeutet „Fehlbetrag“?",
			figure: "{year} ({status}): {result} {word}",
			bodyDeficit:
				"Ein Fehlbetrag bedeutet: Die Ausgaben samt Zinsen sind höher als die Einnahmen. Das betrifft ein Jahr, nicht die gesamten Schulden.",
			bodySurplus:
				"Ein Überschuss bedeutet: Die Einnahmen sind höher als die Ausgaben samt Zinsen. Das betrifft ein Jahr, nicht die gesamten Schulden.",
			bodyBalanced:
				"Ausgeglichen bedeutet: Die Einnahmen sind so hoch wie die Ausgaben samt Zinsen. Das betrifft ein Jahr, nicht die gesamten Schulden.",
			linkLabel: "Haushalt {year} ansehen",
		},
		q2: {
			question: "Wie hoch sind die Schulden von {municipality} – und kommen neue dazu?",
			questionScheduled: "Wie hoch sind die Schulden von {municipality} – heute und laut Plan?",
			questionAuditedOnly: "Wie hoch sind die Schulden von {municipality}?",
			figureWithTotal: "{debtYear} ({statsStatus}): {total} ({perResident})",
			figurePerResidentOnly: "{debtYear} ({statsStatus}): {perResident}",
			figureLoansBoth: "{planYear} ({planStatus}): {borrowing} neue Kredite, {repayment} Tilgung",
			figureLoansBorrowingOnly: "{planYear} ({planStatus}): {borrowing} neue Kredite",
			figureLoansRepaymentOnly: "{planYear} ({planStatus}): {repayment} Tilgung",
			bodyDebtMoreBorrowing:
				"Für {planYear} sind {borrowing} neue Kredite und {repayment} Tilgung geplant. Es kommen also neue Schulden dazu.",
			bodyDebtMoreRepayment:
				"Für {planYear} sind {borrowing} neue Kredite und {repayment} Tilgung geplant. Es wird mehr getilgt als neu aufgenommen.",
			bodyDebtEqualLoans:
				"Für {planYear} sind {borrowing} neue Kredite und {repayment} Tilgung geplant. Neue Kredite und Tilgung gleichen sich aus.",
			bodyDebtBorrowingOnly: "Für {planYear} sind {borrowing} neue Kredite geplant. Die Tilgung ist nicht ausgewiesen.",
			bodyDebtRepaymentOnly: "Für {planYear} sind {repayment} Tilgung geplant. Neue Kredite sind nicht ausgewiesen.",
			bodyDebtActualMoreBorrowing:
				"Im Jahr {planYear} gab es {borrowing} neue Kredite und {repayment} Tilgung. Es kamen also neue Schulden dazu.",
			bodyDebtActualMoreRepayment:
				"Im Jahr {planYear} gab es {borrowing} neue Kredite und {repayment} Tilgung. Es wurde mehr getilgt als neu aufgenommen.",
			bodyDebtActualEqualLoans:
				"Im Jahr {planYear} gab es {borrowing} neue Kredite und {repayment} Tilgung. Neue Kredite und Tilgung glichen sich aus.",
			bodyDebtActualBorrowingOnly:
				"Im Jahr {planYear} gab es {borrowing} neue Kredite. Die Tilgung ist nicht ausgewiesen.",
			bodyDebtActualRepaymentOnly:
				"Im Jahr {planYear} gab es {repayment} Tilgung. Neue Kredite sind nicht ausgewiesen.",
			bodyDebtOnly: "Der Wert zeigt die Schulden im Kernhaushalt laut amtlicher Statistik.",
			bodyLoansMoreBorrowing:
				"Es kommen also neue Schulden dazu. Ein amtlicher Schuldenstand ist im Portal nicht enthalten.",
			bodyLoansMoreRepayment:
				"Es wird mehr getilgt als neu aufgenommen. Ein amtlicher Schuldenstand ist im Portal nicht enthalten.",
			bodyLoansEqual:
				"Neue Kredite und Tilgung gleichen sich aus. Ein amtlicher Schuldenstand ist im Portal nicht enthalten.",
			bodyLoansFallback: "Ein amtlicher Schuldenstand ist im Portal nicht enthalten.",
			linkDevelopment: "Schulden über die Jahre",
			linkInvestments: "Investitionen und Kredite {year}",
		},
		qCash: {
			question: "Wie viel Geld ist am Jahresende in der Kasse?",
			figure: "{year} ({status}): {amount} Kassenbestand",
			body: "Der Kassenbestand zeigt das Geld am Jahresende laut Gesamtfinanzrechnung oder Gesamtfinanzplan.",
			bodyNegativePlan:
				"Der Kassenbestand zeigt das Geld am Jahresende. Ein Minus im Plan heißt: Nach dieser Rechnung bräuchte die Gemeinde einen Kassenkredit. Den Kontostand sagt ein Plan nicht voraus.",
			linkLabel: "Kassenbestand über die Jahre",
		},
		q3: {
			question: "Was passiert mit meinem Steuer-Euro?",
			figureFlow: "{year} ({status}): {amount} Steuern ({share} des Haushalts)",
			figureIncome: "{year} ({status}): {amount} Steuern ({share} der laufenden Einnahmen)",
			body: "Steuern sind nicht an eine einzelne Aufgabe gebunden. Sie fließen in allgemeine Mittel und finanzieren alle Aufgaben mit.",
			linkFlow: "Geldfluss im Haushalt {year}",
			linkIncome: "Einnahmen {year}",
		},
		q4: {
			question: "Warum gibt es einen Nachtragshaushalt – und was hat sich geändert?",
			figureResult: "{ordinal} Nachtrag {year}: Ergebnis {after} statt {before}",
			figureInvestments: "{ordinal} Nachtrag {year}: Investitionen {after} statt {before}",
			bodyWithInvestments: "Die geplanten Investitionen änderten sich von {beforeInv} auf {afterInv}. {reasonsGap}",
			bodyResultOnly: "Die Gemeinde hat den laufenden Plan im Jahresverlauf angepasst. {reasonsGap}",
			linkLabel: "{ordinal} Nachtragshaushalt {year}",
		},
		q5: {
			question: "Wofür gibt {municipality} das meiste Geld aus?",
			figure: "{year} ({status}): {topList}",
			body: "Die laufenden Ausgaben liegen insgesamt bei {total}.",
			linkLabel: "Alle Aufgaben {year}",
		},
		q6: {
			questionBoth: "Was kosten Kitas und Schulen – und wie viel schießt {municipality} zu?",
			questionChildcareOnly: "Was kosten Kitas – und wie viel schießt {municipality} zu?",
			questionSchoolsOnly: "Was kosten Schulen – und wie viel schießt {municipality} zu?",
			figure: "{year} ({status}): {parts}",
			partWithSubsidy: "{name} {exp} (Zuschuss {sub})",
			partNoSubsidy: "{name} {exp}",
			fallbackNames: {
				childcare: "Kitas",
				schools: "Schulen",
			},
			bodyWithSubsidy:
				"Der Zuschuss ist der Betrag nach Abzug eigener Einnahmen (ohne interne Verrechnungen). Diesen Anteil trägt {municipality} aus allgemeinen Mitteln.",
			bodyFullyCovered:
				"Eigene Einnahmen decken die laufenden Ausgaben vollständig. Allgemeine Mittel werden dafür nicht benötigt.",
			bodyIncomeUnreported:
				"Die Beträge zeigen die laufenden Ausgaben im Ergebnisplan. Eigene Einnahmen sind hier nicht ausgewiesen.",
			linkTopic: "Thema {name} {year}",
			linkTask: "{name} {year}",
		},
		q7: {
			question: "Welche Bauprojekte und Investitionen sind geplant?",
			figureWithCount: "{year} ({status}): {amount} für {count} Vorhaben",
			figureNoCount: "{year} ({status}): {amount}",
			bodySimple: "Investitionen stehen im Finanzplan, getrennt vom laufenden Betrieb.",
			bodyWithCarryover:
				"Investitionen stehen im Finanzplan, getrennt vom laufenden Betrieb. Übertragene Ermächtigungen aus Abschlussjahren stehen auf der Investitionsseite.",
			linkLabel: "Investitionen und Kredite {year}",
		},
		q8: {
			questionRise: "Warum steigt die Grundsteuer – wo stehen die aktuellen Hebesätze?",
			questionCut: "Wie entwickelt sich die Grundsteuer – wo stehen die aktuellen Hebesätze?",
			questionUnchanged: "Wie hoch ist die Grundsteuer – wo stehen die aktuellen Hebesätze?",
			figureTwo: "{year} ({source}): {labelA} {rateA}, {labelB} {rateB}",
			figureOne: "{year} ({source}): {labelA} {rateA}",
			bodyRise:
				"Zuletzt stieg der Hebesatz {changeYear} von {fromRate} auf {toRate}. Gründe für Änderungen nennt das Portal nicht.",
			bodyCut:
				"Zuletzt sank der Hebesatz {changeYear} von {fromRate} auf {toRate}. Gründe für Änderungen nennt das Portal nicht.",
			bodyBreakSince: "Seit {sinceYear} liegt der Hebesatz bei {rate}. Werte davor sind damit nicht vergleichbar.",
			bodyUnchanged: "Der Hebesatz blieb seit {sinceYear} unverändert. Gründe für die Höhe nennt das Portal nicht.",
			bodyFallback: "Gründe für Änderungen der Hebesätze nennt das Portal nicht.",
			linkLabel: "Steuersätze über die Jahre",
		},
		q9: {
			question: "Wie viel Geld fließt an Kreis, Land und Banken?",
			figureBoth: "{year} ({status}): {levyLabel} {levy}, Zinsausgaben {interest}",
			figureLevyOnly: "{year} ({status}): {levyLabel} {levy}",
			figureInterestOnly: "{year} ({status}): Zinsausgaben {interest}",
			levyLabelDistrict: "Kreisumlage",
			levyLabelAll: "Umlagen an Kreis und Land",
			bodyIncome: "Die Gemeinde zahlt Umlagen an Kreis und Land sowie Zinsen für Kredite.",
			bodyDevelopment: "Die Gemeinde zahlt Umlagen an Kreis und Land.",
			linkDevelopment: "Kreis und Land über die Jahre",
			linkIncome: "Abgaben und Zinsen {year}",
		},
		q10: {
			question: "Was kosten Verwaltung, Personal und Gemeindevertretung?",
			questionMany: "Was kosten {list}?",
			questionAdminOnly: "Was kostet die Verwaltung?",
			questionStaffOnly: "Was kostet das Personal?",
			questionCouncilOnly: "Was kostet die Gemeindevertretung?",
			questionNames: {
				admin: "Verwaltung",
				staff: "Personal",
				council: "Gemeindevertretung",
			},
			figureAdminCouncilStaff:
				"{year} ({status}): {groupLabel} {groupAmount}, davon {councilLabel} {councilAmount}; Personal gesamt {staffAmount}",
			figureAdminCouncilSeparateStaff:
				"{year} ({status}): {groupLabel} {groupAmount}, {councilLabel} {councilAmount}; Personal gesamt {staffAmount}",
			figureAdminStaff: "{year} ({status}): {groupLabel} {groupAmount}; Personal gesamt {staffAmount}",
			figureCouncilStaff: "{year} ({status}): {councilLabel} {councilAmount}; Personal gesamt {staffAmount}",
			figureStaffOnly: "{year} ({status}): Personal im ganzen Haushalt {staffAmount}",
			figureGroupWithCouncil: "{year} ({status}): {groupLabel} {groupAmount}, davon {councilLabel} {councilAmount}",
			figureAdminCouncilSeparate: "{year} ({status}): {groupLabel} {groupAmount}, {councilLabel} {councilAmount}",
			figureCouncilUnit: "{year} ({status}): {councilLabel} {councilAmount}",
			figureAdminOnly: "{year} ({status}): {groupLabel} {groupAmount}",
			bodyWithStaff: "Die Personalaufwendungen umfassen alle Aufgabenbereiche, nicht nur das Rathaus. {staffGap}",
			bodyStaffOnly: "Die Personalaufwendungen umfassen alle Aufgabenbereiche der Gemeinde. {staffGap}",
			bodyNoStaff: "{staffGap}",
			linkGroup: "{groupLabel} {year}",
			linkYear: "Haushalt {year}",
		},
		q11: {
			question: "Was gibt {municipality} für {list} aus?",
			listConjunction: " und ",
			questionNames: {
				fire: "Feuerwehr",
				roads: "Straßen",
				sport: "Sport",
				culture: "Kultur",
			},
			headlineNames: {
				fire: "Feuerwehr",
				roads: "Straßen",
				sport: "Sport",
				culture: "Kultur",
			},
			figure: "{year} ({status}): {parts}",
			partItem: "{label} {amount}",
			body: "Die Beträge sind laufende Ausgaben im Ergebnisplan. Einzelne Einrichtungen und Gebäude finden sich über die Suche.",
			linkLabel: "Aufgaben A–Z",
		},
		q12: {
			question: "Wie hoch sind die Rücklagen von {municipality} – und wo stehen die Gemeindewerke?",
			body: "{reservesGap} {worksGap}",
			reservesLinkLabel: "Eigenkapital und Rücklagen über die Jahre",
		},
		q13: {
			question: "Steht {municipality} finanziell besser oder schlechter da als andere Gemeinden?",
			bodyWithStats: "{comparisonGap} Die eigenen Reihen von {municipality} stehen auf der Statistikseite.",
			bodyNoStats: "{comparisonGap}",
			linkStats: "Amtliche Statistik",
			linkMethod: "Methode",
		},
		q14: {
			question: "Kann ich Fehler melden oder zum Haushalt mitreden?",
			body: "Fehler im Portal können Sie direkt beim Projekt melden. Formelle Einwendungen zum Haushalt nimmt nur die Gemeinde entgegen.",
		},
		searchShortcuts: {
			debt: ["Schulden", "Verschuldung", "Kredite", "Kredit", "Tilgung", "Schuldenstand"],
			cash: ["Kasse", "Kassenbestand", "Kassenkredit", "Liquidität", "Kontostand"],
			reserves: [
				"Rücklage",
				"Rücklagen",
				"Bilanz",
				"Eigenkapital",
				"Kontostand",
				"Gemeindewerke",
				"Eigenbetrieb",
				"Eigenbetriebe",
				"Beteiligungen",
			],
			taxRates: ["Hebesatz", "Hebesätze", "Grundsteuerreform", "Steuersatz", "Steuersätze"],
			staffPlan: ["Stellenplan", "Vollzeitstellen", "Mitarbeiter", "Mitarbeiterinnen"],
			comparison: ["Gemeindevergleich", "Landesdurchschnitt", "Kreisdurchschnitt", "Nachbargemeinden"],
		},
	},
};

export type Copy = typeof de;
