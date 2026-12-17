// German interface text of the budget portal. Defines the shape every other
// language catalogue must fill (en.ts): a missing key fails the type check.
// Visitor-facing texts are German because the portal serves German pages (AGENTS.md).

export const de = {
	portalName: "Offener Haushalt",
	ui: {
		skip: "Zum Inhalt springen",
		mainNav: "Hauptnavigation",
		languageNav: "Sprache",
		themeToggle: "Zwischen heller und dunkler Ansicht wechseln",
		themeToggleToDark: "Zur dunklen Ansicht wechseln",
		themeToggleToLight: "Zur hellen Ansicht wechseln",
	},
	nav: {
		home: "Start",
		data: "Daten",
		method: "Methode",
		glossary: "Glossar",
	},
	format: {
		billion: "Mrd.",
		million: "Mio.",
		thousand: "Tsd.",
	},
	meta: {
		homeTitle: "{portalName} – {municipality}",
		pageTitle: "{title} – {portalName} {municipality}",
		homeDescription:
			"{portalName} {municipality}: geplante Erträge, geplante Aufwendungen ({totalExpenses}) und Aufgabenbereiche für {planYear}.",
		dataDescription: "Daten zum offenen Haushalt von {municipality} – diese Seite entsteht gerade.",
		methodDescription: "Methode hinter dem offenen Haushalt von {municipality} – diese Seite entsteht gerade.",
		glossaryDescription: "Glossar zum offenen Haushalt von {municipality} – diese Seite entsteht gerade.",
	},
	footer: {
		independence: "Unabhängiges Projekt – dies ist keine offizielle Seite von {municipality}.",
		germanDataNote: null as string | null,
		meta: "Stand: {releaseDate} (Release {releaseLabel}) · Datenlizenz: {licence}",
		imprint: "Impressum (malenter.de)",
		privacy: "Datenschutz (malenter.de)",
	},
	home: {
		eyebrow: "Ergebnisplan {planYear} · geplant",
		heading: "Wofür gibt {municipality} {planYear} Geld aus?",
		lead: "Im Haushaltsjahr {planYear} plant {municipality} laufende Ausgaben (geplante Aufwendungen) von {amount}.",
		overviewHeading: "Ergebnisplan {planYear} im Überblick (geplant)",
		overviewExplainer: "Ergebnisplan: was der laufende Betrieb in einem Jahr kostet und einbringt.",
		plannedIncome: "Geplante Erträge ({planYear})",
		plannedExpenses: "Geplante Aufwendungen ({planYear})",
		plannedResult: "Geplantes Ergebnis ({planYear})",
		resultSurplus: "geplanter Überschuss",
		resultDeficit: "geplantes Defizit",
		resultBalanced: "geplant ausgeglichen",
		areasHeading: "Geplante Aufwendungen nach Aufgabenbereich ({planYear})",
		areasExplainer: "Sortiert nach Höhe der geplanten Aufwendungen im Ergebnisplan {planYear}.",
		sourceNote:
			"Hinweis: Die gezeigten Summen sind die Summe der freigegebenen Teilpläne (nicht der abgedruckte Gesamthaushalt). Quelle: {documentTitle} – {sourceLink}.",
		sourceLink: "Originaldokument beim Herausgeber (verlässt malenter.de)",
	},
	pages: {
		data: {
			heading: "Daten",
			placeholder: "Diese Seite entsteht gerade.",
		},
		method: {
			heading: "Methode",
			placeholder: "Diese Seite entsteht gerade.",
		},
		glossary: {
			heading: "Glossar",
			placeholder: "Diese Seite entsteht gerade.",
		},
	},
};

export type Copy = typeof de;
