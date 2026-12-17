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
		planYears: "Fiscal year",
		allYearsHeading: "All years",
		yearDecadeHeading: "{decade}s",
		yearStatusActual: "actual",
		yearStatusPlanned: "planned",
		yearFallbackLabel: "the level above only",
		yearFallbackAria: "{year}, {fallback}",
		yearFallbackWithStatusAria: "{year} ({status}), {fallback}",
		basisSwitchLabel: "Figure basis",
		basisSwitchPrefix: "Figures:",
		viewActual: "Actual",
		viewPlanned: "Planned",
		basisNotePlanOnly: "Planned. This release holds no result for {year}.",
		basisNoteActualOnly: "Actual. This release does not hold the plan for {year}.",
		basisNoteUnitMissingInPlan:
			"Actual. This unit stands under another key in the {year} plan; planned figures for the level above: {link}.",
		basisNoteUnitMissingInActual:
			"Planned. This unit stands under another key in the {year} result; actual figures for the level above: {link}.",
		basisNoteLevelMissingInPlan:
			"Actual. The {year} plan holds no figures of its own for this level; planned figures for the level above: {link}.",
		basisNoteLevelMissingInActual:
			"Planned. The {year} result holds no figures of its own for this level; actual figures for the level above: {link}.",
		basisNoteFallbackSuffix: ", {status}",
		breadcrumbTask: "Path by task",
		breadcrumbDepartment: "Path by department",
		trailSummary: "Path",
		trailsSummary: "Paths",
		parentLinkAria: "Up to parent level: {label}",
		redirectTitle: "Redirecting to {target}",
		redirectMessage: "This address has moved. Continue to:",
		redirectLinkLabel: "Budget {year}",
		redirectLinkLabelPlanned: "Budget {year} (planned)",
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
		yearHomeTitle: {
			actual: "Budget {year} (actual)",
			planned: "Budget {year} (planned)",
		},
		pageTitle: "{title} – {portalName} {municipality}",
		homeDescription:
			"{portalName} {municipality}: all fiscal years at a glance, the latest budget plan and the latest actual result.",
		lensDescription: {
			actual: "{nodeName} in the {year} budget of {municipality} ({lensName}): actual expenses {amount}.",
			planned: "{nodeName} in the {year} budget of {municipality} ({lensName}): planned expenses {amount}.",
		},
		unitDescription:
			"{unitName} in the {year} budget of {municipality}: partial plans, figures by column and official document source.",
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
			rootTrail: "By task ({year})",
			switchLabel: "By task",
			explainer:
				"Ordered by the state product framework (product area, product group, product) – comparable across years and municipalities.",
			rootHeading: {
				actual: "How much did municipal tasks cost {municipality} in {year}?",
				planned: "How much do municipal tasks cost {municipality} in {year}?",
			},
		},
		department: {
			name: "By department",
			rootTrail: "By department ({year})",
			switchLabel: "By department",
			explainer: "Ordered by the municipality's own budgets and responsibilities as printed in the budget plan.",
			rootHeading: {
				actual: "How much did each department account for in {year}?",
				planned: "How much does each department account for in {year}?",
			},
		},
	},
	explorer: {
		otherSegment: "Other",
		otherSegmentWithCount: "{label} ({count})",
		otherRingNote: "“{label}” combines the {count} smallest entries ({share}).",
		otherRowTag: "grouped under “Other” in the chart",
		ringRootLabel: {
			actual: "Actual expenses {year}",
			planned: "Planned expenses {year}",
		},
		outerRingNote: ": {share} of the whole budget (outer ring, highlighted).",
		sumPrefix: "Total:",
		sumDetail: "(exact {exactAmount}; the rows add up to this total, shares are rounded).",
		sumDetailUndistributed:
			"(exact {rowsExact} across the listed rows; the parent level prints {nodeExact}, of which {diffExact} is not distributed across sub-units).",
		sumDetailMismatch:
			"(exact {rowsExact} across the listed rows; the parent level prints {nodeExact}, difference {diffExact}).",
		shareOfWholeSub: "{share} of the whole budget",
	},
	compare: {
		sectionId: "comparison",
		sectionHeading: "Parts in comparison",
		jumpLink: "Jump to parts in comparison",
		viewSwitchLabel: "Choose view",
		viewDistribution: "Distribution {year}",
		viewOverYears: "Over the years",
		leadOtherBasisPlanned: "Planned ({year})",
		leadOtherBasisActual: "Actual ({year})",
		leadPrevYearActual: "The year before, {year}, actual",
		leadPrevYearPlanned: "The year before, {year}, planned",
		leadNoDiffOtherBasis: "different basis, no difference",
		diffMore: "{amount} more",
		diffLess: "{amount} less",
		diffSame: "unchanged",
		tableColPart: "Part",
		tableColActual: "{year} actual",
		tableColPlanned: "{year} planned",
		tableCaption: "Comparison of this level's parts by expenses (amounts in euros, not adjusted for inflation).",
		tableRegionLabel: "Comparison table of parts",
		notComparable: "not comparable",
		reasons: {
			no_year_in_release: "year not in this release",
			no_basis_in_release: "basis not in this release",
			not_linked: "units are not yet linked across plans",
			unassigned: "not assigned in the product framework",
			missing_in_plan: "not present in this plan",
			not_reported: "not reported",
		},
		unavailableUnits:
			"Individual budget units cannot yet be compared with the plan or the previous year because the budget plans name them differently.",
		unavailableNoData:
			"This release holds neither a plan for the same year nor figures for the previous year to compare the parts of this level.",
		unavailableNotMatched: "The parts of this level do not match by id in the comparison plan and cannot be compared.",
		departmentUnlinkedNote:
			"Under “By department”, years are not yet linked across budget plans because plans name departments and budgets differently. For the view across years, switch to the same year by task:",
		unitUnlinkedNote:
			"Earlier budget plans are not yet linked for individual units because plans key and name units differently. Same year by task:",
		sameYearByTaskLink: "View {year} by task",
		sameYearByTaskLinkPlanned: "View {year} (planned) by task",
	},
	trend: {
		metaTitleRoot: "Over the years",
		metaTitleNode: "{nodeName} – Over the years",
		metaDescription:
			"Expenses for {nodeName} in {municipality} across all released fiscal years: actual results and planned estimates.",
		breadcrumbRoot: "Over the years",
		headingRoot: "How have {municipality}'s expenses developed?",
		headingNode: "How have expenses for “{nodeName}” developed?",
		leadBoth: "In {actualYear}, actual expenses were {actualAmount}. For {planYear}, {planAmount} are planned.",
		leadActualOnly:
			"In {actualYear}, actual expenses were {actualAmount}. This release holds no planned figure for this level.",
		leadPlanOnly: "For {planYear}, {planAmount} are planned. This release holds no actual result for this level.",
		chartCaptionTitle: "Expenses over all years (not adjusted for inflation)",
		tableCaption:
			"Expenses for {nodeName} per fiscal year: actual results, planned estimates, same-year difference and budget plans read (not adjusted for inflation).",
		tableRegionLabel: "Fiscal years table for {nodeName}",
		partsHeading: "Parts over the years",
		partsUnitsNote:
			"The individual budget units in this product group are not yet linked across budget plans and therefore have no trend pages of their own.",
		partActualLabel: "{year} actual",
		partPlannedLabel: "{year} planned",
		partLinkLabel: "View trend",
		sparkPointActual: "{year} actual {amount}",
		sparkPointPlanned: "{year} planned {amount}",
		sparkMissing: "{year} {notReported}",
		sparkAlt: "Trend over recent years (not adjusted for inflation): {points}.",
	},
	source: {
		heading: "Source",
		docNoticeLabel: "Source: {title}",
		pagesSingle: "Page {page}",
		pagesRange: "Pages {from}–{to}",
		pagesList: "Pages {pages}",
		pagesTotal: "{pages} pages",
		sourceColumn: {
			actual: "Budget plan {sourcePlanYear}, column Actual result {year}",
			previous_plan: "Budget plan {sourcePlanYear}, column Previous plan {year}",
			plan: "Budget plan {sourcePlanYear}, column Plan {year}",
			planning: "Budget plan {sourcePlanYear}, column Financial planning {year}",
			commitment: "Budget plan {sourcePlanYear}, column Commitment authorisation",
		},
		noAuditedAccount: "no audited annual account",
		actualCaveat: "This is the actual result as a later budget plan prints it – no audited annual account.",
		tableActualColumnCaveat:
			"The table's actual-result column is printed in this budget plan – no audited annual account.",
		linkLabel: "Open official document at the publisher ({host})",
		leavingNotice: "This link leaves this portal and opens the publisher's own file.",
		methodLinkLabel: "How these figures are read and checked",
		partialPlansNote:
			"Note: The totals shown for the whole budget are the sum of the released partial plans, not the printed overall budget.",
		apiLabel: "API endpoint:",
	},
	overview: {
		heading: "How much does {municipality} spend – and on what?",
		planCardHeading: "The {year} budget · planned",
		planCardExpensesLabel: "Expenses, planned",
		planCardIncomeLabel: "Income, planned",
		planCardResultLabel: "Result, planned",
		planCardSurplus: "planned surplus (including interest and internal charges)",
		planCardDeficit: "planned deficit (including interest and internal charges)",
		planCardBalanced: "planned balanced",
		actualCardHeading: "Latest result: {year} · actual",
		actualCardExpensesLabel: "Expenses, actual",
		actualCardPlannedLabel: "Planned ({year})",
		actualCardDiffLabel: "Difference from plan",
		actualCardDiffLess: "{amount} less",
		actualCardDiffMore: "{amount} more",
		actualCardDiffSame: "as planned",
		actualCardSourceCaveat: "from budget plan {planYear}, no audited annual account",
		cardYearLink: "Open {year}",
		yearsHeading: "The years at a glance",
		chartCaptionTitle: "Expenses by fiscal year (not adjusted for inflation)",
		chartLegendActual: "actual (filled)",
		chartLegendPlanned: "planned (outline)",
		chartLegendHeldBack: "incomplete (tables held back)",
		chartAltPrefix: "Column chart of expenses by fiscal year, not adjusted for inflation:",
		chartPointActual: "actual {amount}",
		chartPointPlanned: "planned {amount}",
		tableRegionLabel: "Fiscal years table",
		tableCaption:
			"Expenses per fiscal year: actual results, planned estimates, difference within the same year and budget plans read (not adjusted for inflation).",
		tableColYear: "Year",
		tableColActual: "actual",
		tableColPlanned: "planned",
		tableColDiff: "Difference",
		tableColSources: "Read from",
		tableDecadeSummary: "{decade}s ({count})",
		tableDecadeCaption: "Fiscal years of the {decade}s",
		heldBackShortAlt: "incomplete",
		heldBackDetailOne: "Budget plan {planYear}: 1 table held back",
		heldBackDetailMany: "Budget plan {planYear}: {count} tables held back",
		heldBackDiffAlt: "Difference rests on incomplete data; no percentage shown",
		planYearNoResultYet: "plan year, no result yet",
		planYearNoDiffYet: "plan year, no difference yet",
		sourcePlanActual: "Budget plan {planYear} (no audited annual account)",
		sourcePlanPlanned: "Budget plan {planYear}",
		csvColYear: "Year",
		csvColActual: "Actual (EUR)",
		csvColPlanned: "Planned (EUR)",
		csvColDiffEur: "Difference (EUR)",
		csvColDiffPct: "Difference (%)",
		csvColSources: "Read from",
		areasHeadingPlanned: "Where does the {year} budget go? (planned)",
		areasHeadingActual: "Where did the {year} budget go? (actual)",
		areasExplainer:
			"Product areas and product groups sort tasks by the state framework. Select an entry to explore deeper into the budget.",
		areasYearLink: "View the full {year} budget",
		trendLink: "Task areas over the years",
		linksHeading: "Further pages",
		linkData: "Data and downloads",
		linkMethod: "How the figures are produced",
		linkGlossary: "Glossary",
		sourceLinePrefix: "Source:",
		sourceLinePlan: "Budget plan {planYear}",
		sourceLineDataLink: "All sources and data",
		sourceLineCsvLink: "Download table as CSV",
	},
	lensView: {
		lensControlLabel: "Switch lens",
		eyebrowWithCode: "{kind} {code}",
		eyebrowPlain: "{kind}",
		notReported: "not reported",
		unitDetailLink: "View this unit's partial plan ({unitName})",
		modes: {
			planned: {
				nodeHeading: "Where does the {year} budget for “{nodeName}” go?",
				incomeLabel: "Income {year}, planned",
				expensesLabel: "Expenses {year}, planned",
				resultLabel: "Result {year}, planned",
				shareRootSentence: "This level shows the whole released {year} result plan (100.0% of planned expenses).",
				shareTopSentence: "{nodeName} accounts for {shareOfWhole} of planned expenses in the {year} budget.",
				shareNestedSentence:
					"{nodeName} accounts for {shareOfParent} of planned expenses in {parentName} and {shareOfWhole} of the whole {year} budget.",
				childrenHeading: "Breakdown of this level ({year}, planned)",
			},
			actual: {
				nodeHeading: "Where did the {year} budget for “{nodeName}” go?",
				incomeLabel: "Income {year}, actual",
				expensesLabel: "Expenses {year}, actual",
				resultLabel: "Result {year}, actual",
				shareRootSentence: "This level shows the whole released {year} actual result (100.0% of actual expenses).",
				shareTopSentence: "{nodeName} accounted for {shareOfWhole} of actual expenses in the {year} budget.",
				shareNestedSentence:
					"{nodeName} accounted for {shareOfParent} of actual expenses in {parentName} and {shareOfWhole} of the whole {year} budget.",
				childrenHeading: "Breakdown of this level ({year}, actual)",
			},
		},
	},
	unitView: {
		eyebrowKey: "Key {key}",
		eyebrowCode: "Framework code {code}",
		trailsHeading: "Place in the budget",
		trailTaskPrefix: "By task:",
		trailDepartmentPrefix: "By department:",
		noResultPlanNote: "No partial result plan is included for this unit in the released dataset.",
		chartSectionHeading: "Income and expenses across the plan's columns",
		chartCaptionHeading: "Income and expenses by column",
		chartCaptionLegend:
			"In each column group, income is on the left and expenses on the right. Actual results are solid, planned estimates outlined or hatched, and planning years dashed.",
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
		modes: {
			planned: {
				heading: "How much does {municipality} plan for “{unitName}” in {year}?",
				incomeLabel: "Income {year}, planned",
				expensesLabel: "Expenses {year}, planned",
				resultLabel: "Result {year}, planned",
				shareNestedSentence:
					"{unitName} accounts for {shareOfParent} of {parentName} and {shareOfWhole} of planned expenses across the whole {year} budget.",
				shareTopSentence: "{unitName} accounts for {shareOfWhole} of planned expenses across the whole {year} budget.",
				chartAltSentence:
					"Grouped column chart of income and expenses for {unitName} across {years}; for {year}, income is planned at {income} and expenses at {expenses}.",
			},
			actual: {
				heading: "How much did {municipality} spend on “{unitName}” in {year}?",
				incomeLabel: "Income {year}, actual",
				expensesLabel: "Expenses {year}, actual",
				resultLabel: "Result {year}, actual",
				shareNestedSentence:
					"{unitName} accounted for {shareOfParent} of {parentName} and {shareOfWhole} of actual expenses across the whole {year} budget.",
				shareTopSentence: "{unitName} accounted for {shareOfWhole} of actual expenses across the whole {year} budget.",
				chartAltSentence:
					"Grouped column chart of income and expenses for {unitName} across {years}; for {year}, actual income was {income} and actual expenses were {expenses}.",
			},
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
			yearsHeading: "Fiscal years at a glance",
			yearsCaption:
				"For each fiscal year, this table names the best available figure and the budget plan it is read from.",
			yearsRegionLabel: "Fiscal years table",
			yearsColYear: "Fiscal year",
			yearsColBest: "Best figure",
			yearsColPlan: "Read from",
			yearsSourcePlan: "Budget plan {planYear}",
			yearsSourcePlanActual: "Budget plan {planYear}, no audited annual account",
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
					description:
						"Returns every released budget plan of one municipality with its documents, overall totals and fiscal-year mapping.",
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
					heading: "Which figure a year shows – actual result before plan",
					body: "The year in the header is the fiscal year, not the year of a single document. Every page shows the best available figure for that year: the actual result once a later budget plan prints one, otherwise the adopted estimate. Residents ask first what was spent; what was originally planned remains one switch away on the page below the heading whenever a year has both. An actual result is read from the result column of a later budget plan and follows that plan's structure – no audited annual account. Years that appear only in financial planning have not been adopted as a budget and have no page of their own. The start page stands above the years: it shows the newest budget year and the newest actual result side by side alongside an overview of all years.",
				},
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
					body: "Earlier budget plans are not yet linked for individual units or under “By department”; trend pages and cross-plan comparisons currently cover the whole budget, product areas and product groups by task. Also not yet included are figures per resident, the printed overall plan, or audited annual accounts. Supplementary budgets are not read yet: when the municipality amends a plan during the year, the portal still shows the original plan. The expenses of a task do not include what other parts of the administration charge it internally (internal charges). Those amounts stand in the tables of each unit; an overview in the budget plan that counts them therefore gives higher expenses.",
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
