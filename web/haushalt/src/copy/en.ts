// English interface text of the budget portal (British English).
// Must fill the exact shape of de.ts: a missing key fails the type check.

import type { Copy, GlossaryEntry } from "./de.ts";
import { explainEn, explainMethodEn } from "./explain-en.ts";

export const en: Copy = {
	portalName: "Open budget",
	ui: {
		skip: "Skip to content",
		skipFooter: "Skip to the list of all pages at the end of the page",
		mainNav: "Main",
		footerNav: "Footer",
		languageNav: "Language",
		breadcrumb: "Path in budget",
		planYears: "Budget year",
		planStatusPlanned: "planned",
		headerPlanBadge: "Budget year {planYear} · {status}",
		breadcrumbTask: "Path by task",
		breadcrumbDepartment: "Path by department",
		themeToggle: "Switch between light and dark view",
		themeToggleToDark: "Switch to dark view",
		themeToggleToLight: "Switch to light view",
		glossaryLink: "Read in glossary",
		termsHeading: "Terms in the glossary",
		columnTermsHeading: "What the columns mean (glossary)",
	},
	nav: {
		home: "Home",
		data: "Data",
		method: "Method",
	},
	format: {
		billion: "billion",
		million: "million",
		thousand: "thousand",
	},
	meta: {
		homeTitle: "{portalName} – {municipality}",
		planHomeTitle: "Budget {planYear}",
		pageTitle: "{title} – {portalName} {municipality}",
		homeDescription:
			"{portalName} {municipality}: planned income, planned expenses ({totalExpenses}) and task areas for {planYear}.",
		lensDescription: "{nodeName} in the {planYear} budget of {municipality} ({lensName}): planned expenses {amount}.",
		unitDescription:
			"{unitName} in the {planYear} budget of {municipality}: partial plans, figures by column and official document source.",
		dataDescription: "Released open budget data, official source documents and API endpoints for {municipality}.",
		methodDescription: "How budget figures for {municipality} are extracted, verified and structured.",
		glossaryDescription: "Municipal budget terms explained in plain sentences.",
	},
	footer: {
		independence: "Independent project – this is not an official site of {municipality}.",
		germanDataNote:
			"Names of municipalities, budget units, row labels and official documents are shown in German as the official document prints them.",
		meta: "As of {releaseDate} (release {releaseLabel})",
		groups: {
			understand: "Understanding the budget",
			data: "Using the data",
			project: "Project and legal",
		},
		links: {
			glossary: "Glossary: terms in one sentence",
			method: "Method: how the figures are read and checked",
			data: "Data and downloads",
			documents: "Source documents",
			licence: "Data licence: {licence}",
			sourceCode: "Source code ({host})",
			project: "Malenter, the project behind the portal ({host})",
			imprint: "Legal notice and contact ({host})",
			privacy: "Privacy statement ({host})",
		},
	},
	roles: {
		actual: "Actual result",
		previous_plan: "Previous plan (planned)",
		plan: "Plan (planned)",
		planning: "Financial planning",
		commitment: "Commitment authorisation",
	},
	rolesHead: {
		actual: "Actual result",
		previous_plan: "Previous plan (planned)",
		plan: "Plan (planned)",
		planning: "Financial planning",
		commitment: "Commitment authorisation",
	},
	rolesShort: {
		actual: "Actual",
		previous_plan: "Prev. plan",
		plan: "Plan",
		planning: "Planning",
		commitment: "Commitment",
	},
	columnRolePrefix: {
		actual: "Actual",
		previous_plan: "Plan",
		plan: "Plan",
		planning: "Planning",
		commitment: "Commitment",
	},
	statements: {
		result: "Partial result plan",
		financial: "Partial financial plan",
	},
	statementExplainers: {
		result: "Result plan: What running the municipality costs and brings in over a year, including depreciation.",
		financial:
			"Financial plan: Which payments actually flow in and out during a year, including investments and loans.",
	},
	nodeKinds: {
		root: "Whole budget",
		area: "Product area",
		group: "Product group",
		unit: "Budget unit",
		unassigned: "Unassigned",
	},
	lenses: {
		task: {
			name: "By task",
			rootTrail: "By task ({planYear})",
			switchLabel: "By task",
			explainer:
				"Ordered by the state product framework (product area, product group, product) – comparable across years and municipalities.",
			rootHeading: "How much do municipal tasks cost {municipality} in {planYear}?",
		},
		department: {
			name: "By department",
			rootTrail: "By department ({planYear})",
			switchLabel: "By department",
			explainer: "Ordered by the municipality's own budgets and responsibilities as printed in the budget plan.",
			rootHeading: "How much does each department account for in {planYear}?",
		},
	},
	explorer: {
		switchLegend: "Choose view",
		ring: "Ring",
		years: "Change over time",
		otherSegment: "Other",
		otherSegmentWithCount: "{label} ({count})",
		otherRingNote: "“{label}” combines the {count} smallest entries ({share}).",
		otherRowTag: "grouped under “Other” in the chart",
		ringRootLabel: "Planned expenses {planYear}",
		outerRingNote: ": {share} of the whole budget (outer ring, highlighted).",
		periodLegend: "Choose period",
		periodFrom: "From",
		periodTo: "To",
		changeCaption:
			"Change in expenses from {from} to {to}. A bar to the right means more, to the left less. The small line between them shows every year of the period: filled points mark actual results, open points mark planned estimates or financial planning.",
		changeHeadName: "Area",
		changeHeadCourse: "Course",
		changeHeadDelta: "Change",
		changeNone: "no figure for this period",
		sparkRowAlt: "Course: {points}.",
		sparkPoint: "{col} {amount}",
		sparkMissing: "{col} {notReported}",
		sumPrefix: "Total:",
		sumDetail: "(exact {exactAmount}; the rows add up to this total, shares are rounded).",
		sumDetailUndistributed:
			"(exact {rowsExact} across the listed rows; the parent level prints {nodeExact}, of which {diffExact} is not distributed across sub-units).",
		sumDetailMismatch:
			"(exact {rowsExact} across the listed rows; the parent level prints {nodeExact}, difference {diffExact}).",
		shareOfWholeSub: "{share} of the whole budget",
	},
	source: {
		heading: "Source",
		docNoticeLabel: "Source: {title}",
		pagesSingle: "Page {page}",
		pagesRange: "Pages {from}–{to}",
		pagesList: "Pages {pages}",
		pagesTotal: "{pages} pages",
		linkLabel: "Open official document at the publisher ({host})",
		leavingNotice: "This link leaves this portal and opens the publisher's own file.",
		methodLinkLabel: "How these figures are read and checked",
		partialPlansNote:
			"Note: The totals shown for the whole budget are the sum of the released partial plans, not the printed overall budget.",
		apiLabel: "API endpoint:",
	},
	home: {
		eyebrow: "Budget plan {planYear} · Result plan · planned",
		heading: "What is {municipality} planning to spend in {planYear}?",
		lead: "In the {planYear} budget year, {municipality} plans operating spending (planned expenses) of {amount}.",
		planExplainer:
			"Budget plan: The municipality's plan for one year: what it intends to take in and what it plans to spend money on.",
		areasHeading: "Planned expenses by task area ({planYear})",
		areasExplainer:
			"Product areas and product groups sort tasks by the state framework. Select an entry to explore deeper into the budget.",
		overviewHeading: "Does planned income cover planned expenses?",
		overviewExplainer:
			"In the result plan, planned income (what is due to the municipality) stands against planned expenses (what running the municipality consumes).",
		plannedIncome: "Planned income ({planYear}, planned)",
		plannedExpenses: "Planned expenses ({planYear}, planned)",
		plannedResult: "Planned result ({planYear}, planned)",
		resultSurplus: "planned surplus, interest and internal charges included.",
		resultDeficit: "planned deficit, interest and internal charges included.",
		resultBalanced: "planned balanced: planned income equals planned expenses.",
		onwardHeading: "Where to go next",
		onwardTaskTitle: "Explore by task",
		onwardTaskDesc: "From product area and product group down to every line of a partial plan.",
		onwardDeptTitle: "Explore by department",
		onwardDeptDesc: "The municipality's own budgets as printed in the official plan.",
		onwardDataTitle: "Data and downloads",
		onwardDataDesc: "Release details, official documents, licence and all frozen API endpoints.",
		onwardMethodTitle: "Method and checks",
		onwardMethodDesc: "How figures are read from the PDF, recomputed and released.",
		onwardGlossaryTitle: "Glossary",
		onwardGlossaryDesc: "Every municipal budget term explained in plain language.",
	},
	lensView: {
		lensControlLabel: "Switch lens",
		nodeHeading: "Where does the {planYear} budget for “{nodeName}” go?",
		eyebrowWithCode: "{kind} {code}",
		eyebrowPlain: "{kind}",
		incomeLabel: "Income {planYear}, planned",
		expensesLabel: "Expenses {planYear}, planned",
		resultLabel: "Result {planYear}, planned",
		notReported: "not reported",
		shareRootSentence: "This level shows the whole released {planYear} result plan (100.0% of planned expenses).",
		shareTopSentence: "{nodeName} accounts for {shareOfWhole} of planned expenses in the {planYear} budget.",
		shareNestedSentence:
			"{nodeName} accounts for {shareOfParent} of planned expenses in {parentName} and {shareOfWhole} of the whole {planYear} budget.",
		unitDetailLink: "View this unit's partial plan ({unitName})",
		childrenHeading: "Breakdown of this level ({planYear}, planned)",
	},
	unitView: {
		heading: "How much does {municipality} plan for “{unitName}” in {planYear}?",
		eyebrowKey: "Key {key}",
		eyebrowCode: "Framework code {code}",
		trailsHeading: "Place in the budget",
		trailTaskPrefix: "By task:",
		trailDepartmentPrefix: "By department:",
		incomeLabel: "Income {planYear}, planned",
		expensesLabel: "Expenses {planYear}, planned",
		resultLabel: "Result {planYear}, planned",
		noResultPlanNote: "No partial result plan is included for this unit in the released dataset.",
		shareNestedSentence:
			"{unitName} accounts for {shareOfParent} of {parentName} and {shareOfWhole} of planned expenses across the whole {planYear} budget.",
		shareTopSentence: "{unitName} accounts for {shareOfWhole} of planned expenses across the whole {planYear} budget.",
		chartSectionHeading: "Income and expenses across the plan's columns",
		chartCaptionHeading: "Income and expenses by column",
		chartCaptionLegend:
			"In each column group, income is on the left and expenses on the right. Actual results are solid, planned estimates outlined or hatched, and planning years dashed.",
		chartAltSentence:
			"Grouped column chart of income and expenses for {unitName} across {years}; in the {planYear} plan year, income is planned at {income} and expenses at {expenses}.",
		chartIncomeLegend: "Income",
		chartExpensesLegend: "Expenses",
		chartActualLegend: "Actual (solid column)",
		chartPlannedLegend: "Planned estimate (outlined/hatched)",
		chartPlanningLegend: "Financial planning (dashed)",
		childrenHeading: "Units below this one",
		childrenIntro: "The budget plan lists the following sub-units below this unit:",
		tablesHeading: "Tables from the budget plan",
		tableAmountsUnit: "amounts in euros",
		tableCaptionPart: "Part {part}",
		tableCaptionDetailed: "Part {part}, detailed",
		tableRowHeader: "Row",
		tableItemHeader: "Item",
		tableGroupsHeader: "Account group",
		tableLabelHeader: "Line",
		tablePageHeader: "Page",
		tableTotalSrPrefix: "Total",
		csvLabel: "Download this table as CSV",
		csvMeta: "(UTF-8, whole euros, one row per table line)",
		checks: {
			exact: "Verified: every printed total in this table was recomputed and matches exactly.",
			rounding:
				"Verified: every printed total in this table was recomputed; small differences are explained by rounding cents to whole euros.",
		},
	},
	pages: {
		data: {
			heading: "Data",
			lead: "Release metadata, official source documents and every frozen address of the read API.",
			releaseHeading: "Current release",
			releaseLabel: "Release",
			releaseDate: "Released on",
			releaseLicence: "Data licence",
			documentsHeading: "Official source documents",
			docPlanYear: "Budget year",
			docPages: "Length",
			docFetched: "Fetched on",
			docTablesReleased: "Released tables",
			docTablesHeldBack: "Tables held back",
			docSha256: "SHA-256 of the file read",
			downloadsHeading: "Dataset downloads",
			downloadsIntro:
				"The complete files of this release are available to download (licence: {licence}); individual tables can also be downloaded as CSV files beside each unit table.",
			datasetFiles: {
				"amounts.csv":
					"Every released amount as a flat table with one row per printed figure in whole euros (licence: {licence}).",
				"units.csv":
					"Every budget unit in this release with its key, framework code, printed name and hierarchy (licence: {licence}).",
				"documents.csv":
					"Every official source document read, with publisher URL, SHA-256 hash, page count and table counts (licence: {licence}).",
				"manifest.json":
					"Machine-readable release metadata with timestamp, licence, file list and checksums (licence: {licence}).",
				"LICENSE.txt":
					"Full text of the data licence ({licence}) governing reuse and redistribution of the released files.",
			},
			apiHeading: "Frozen read API addresses",
			apiIntro:
				"Each frozen API operation takes no query parameters and returns the same JSON response under this path (with .json appended for static files) as a running server:",
			apiEndpoints: [
				{
					path: "/v1/budget",
					description: "Lists every municipality in this release together with its released budget plan years.",
				},
				{
					path: "/v1/budget/{ars}",
					description: "Returns every released budget plan of one municipality with its documents and overall totals.",
				},
				{
					path: "/v1/budget/{ars}/documents",
					description: "Lists the official documents read, including publisher URLs, SHA-256 hashes and table counts.",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}",
					description: "Returns a single budget plan with its columns, overall totals and available lenses.",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}/lenses/{lens}",
					description: "Returns the full tree of one budget plan sorted by a lens (task or department).",
				},
				{
					path: "/v1/budget/{ars}/plans/{plan_year}/units/{slug}",
					description: "Returns one budget unit with both trails, child units and every line of its tables.",
				},
			],
		},
		method: {
			heading: "Method",
			lead: "How published municipal budget PDFs become verified, traceable figures on this portal.",
			sections: [
				{
					heading: "Read automatically from the official PDF",
					body: "A program reads the table rows and amounts directly from the official budget plan PDF. Every line keeps its page number from the document so readers can check any figure in the original file.",
				},
				{
					heading: "Every printed total is recomputed",
					body: "Every printed total of every table is recomputed independently. A table is shown only when all totals hold exactly or within the rounding of cents to whole euros. Tables whose totals cannot be confirmed are held back.",
				},
				{
					heading: "Sum of the partial plans, not the printed overall plan",
					body: "The totals shown for the whole budget are the sum of the released partial plans, not the separately printed overall budget plan. In the column of the plan year the units add up to exactly this total; in the columns of earlier years an upper level may differ, because the municipality has moved units between areas.",
				},
				{
					heading: "Names and labels as printed",
					body: "Names of municipalities, products, budgets, account groups and table rows are shown exactly as the official document prints them. The portal alters no figures and invents no categories of its own.",
				},
				explainMethodEn,
				{
					heading: "What is not here yet",
					body: "This portal does not yet show multi-year series across earlier budget plans, figures per resident, the printed overall plan, or audited annual accounts. Supplementary budgets are not read yet: when the municipality amends a plan during the year, the portal still shows the original plan. The expenses of a task do not include what other parts of the administration charge it internally (internal charges). Those amounts stand in the tables of each unit; an overview in the budget plan that counts them therefore gives higher expenses.",
				},
				{
					heading: "Not a body of the municipality",
					body: "This portal is an independent civic project and is not a body or official site of the municipality. The official document at the publisher is always authoritative.",
				},
			],
		},
		glossary: {
			heading: "Glossary",
			lead: "Key municipal budget terms explained in plain English, with the official German term in brackets.",
			terms: [
				{
					id: "haushaltsplan",
					term: "Budget plan",
					germanTerm: "Haushaltsplan",
					definition:
						"The municipality's plan for one year: what it intends to take in and what it plans to spend money on. The municipal council adopts it.",
				},
				{
					id: "ergebnisplan",
					term: "Result plan",
					germanTerm: "Ergebnisplan",
					definition:
						"What running the municipality costs and brings in over a year, including depreciation. It shows whether the municipality is living off its assets.",
				},
				{
					id: "finanzplan",
					term: "Financial plan",
					germanTerm: "Finanzplan",
					definition: "Which payments actually flow in and out during a year, including investments and loans.",
				},
				{
					id: "ertraege",
					term: "Income",
					germanTerm: "Erträge",
					definition: "What is due to the municipality in a year, for example taxes, grants and fees.",
				},
				{
					id: "aufwendungen",
					term: "Expenses",
					germanTerm: "Aufwendungen",
					definition:
						"What the municipality consumes in a year, for example staff costs, goods and services, and depreciation.",
				},
				{
					id: "ergebnis",
					term: "Result",
					germanTerm: "Ergebnis",
					definition:
						"What remains at the end of the year: income minus expenses, plus interest and charges between units of the administration. That is why it is not simply the difference of the two figures above it. A positive figure is a surplus; a negative figure is a deficit.",
				},
				{
					id: "ansatz",
					term: "Estimate",
					germanTerm: "Ansatz",
					definition: "The amount planned for a given year.",
				},
				{
					id: "ist-ergebnis",
					term: "Actual result",
					germanTerm: "Ist-Ergebnis",
					definition: "The amount that actually occurred in a completed year.",
				},
				{
					id: "finanzplanung",
					term: "Financial planning",
					germanTerm: "Finanzplanung",
					definition:
						"The preview of the three years following the budget year. It is a forecast, not an authorisation to spend.",
				},
				{
					id: "teilplan",
					term: "Partial plan",
					germanTerm: "Teilplan",
					definition: "The plan for one part of the budget, such as a product or a departmental area.",
				},
				{
					id: "produkt",
					term: "Product",
					germanTerm: "Produkt",
					definition:
						"A service of the municipality for which the budget lists income and expenses, such as a school or the fire brigade.",
				},
				{
					id: "produktbereich-produktgruppe",
					term: "Product area and product group",
					germanTerm: "Produktbereich und Produktgruppe",
					definition:
						"The classification of products prescribed by the state for all municipalities, allowing tasks to be compared across years and between municipalities.",
				},
				{
					id: "verpflichtungsermaechtigung",
					term: "Commitment authorisation",
					germanTerm: "Verpflichtungsermächtigung",
					definition: "Permission to enter into contracts today that will only result in payments in later years.",
				},
			] satisfies GlossaryEntry[],
		},
	},
	explain: explainEn,
};
