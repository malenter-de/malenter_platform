// English copy (British English) for the "What is behind this figure?" block
// and its method paragraph. Must fill the exact shape of explain-de.ts.

import type { ExplainCopy } from "./explain-de.ts";

export const explainMethodEn = {
	heading: "What is behind this figure? – computed by arithmetic",
	body: "The explanations on the start page and on every area and unit page are computed purely by arithmetic. They read directly from the rows of the operating plan (result plan). They list every non-zero expense kind and show how own income covers spending. They also state the change against the year before. A short table then steps from income to the surplus or deficit. No language model is used, and the statements do not judge.",
};

export const explainEn: ExplainCopy = {
	heading: "What is behind this figure?",
	footnoteText:
		"These statements are computed from the rows of the operating plan (result plan). They describe the figures without judging them.",
	footnoteLink: "Read the method",
	percentBelowMin: "under 0.1%",
	kinds: {
		"1": "Taxes",
		"2": "Grants and allocations (funds from state, federal and district level)",
		"3": "Other transfers",
		"4": "Fees and contributions",
		"5": "Charges (for example rent and admission fees)",
		"6": "Cost reimbursements",
		"7": "Other income",
		"8": "Self-constructed assets",
		"9": "Changes in inventory",
		"11": "Staff",
		"12": "Pensions",
		"13": "Goods and services",
		"14": "Depreciation (wear on buildings and equipment)",
		"15": "Payments to others (grants, levies, social benefits)",
		"16": "Other expenses",
		"20": "Interest received",
		"21": "Interest paid",
		"24": "Internal charges between units (received)",
		"25": "Internal charges between units (charged)",
	},
	composition: {
		heading: "What are the planned {planYear} expenses made of?",
		intro: "The planned expenses (ordinary expenses) of {total} break down into these kinds:",
		empty: "No operating expenses (ordinary expenses) are planned here for {planYear}.",
		zeroOmittedOne: "1 other kind is planned at €0 and is left out.",
		zeroOmittedMany: "{count} other kinds are planned at €0 and are left out.",
		zeroOnlyOne: "1 kind is planned at €0 and is left out.",
		zeroOnlyMany: "{count} kinds are planned at €0 and are left out.",
	},
	coverage: {
		heading: "What pays for it?",
		rootOrdinarySurplus: "In the {planYear} budget, planned income ({income}) exceeds planned expenses ({expenses}).",
		rootOrdinaryDeficit: "In the {planYear} budget, planned income ({income}) is below planned expenses ({expenses}).",
		rootOrdinaryBalanced: "In the {planYear} budget, planned income ({income}) equals planned expenses ({expenses}).",
		rootResultSurplus: "This leaves a planned surplus of {surplus}.",
		rootResultDeficit: "This leaves a planned deficit of {deficit}.",
		rootResultBalanced: "The whole budget is balanced.",
		rootResultSurplusAdjusted:
			"After interest and internal charges ({nonOrdinary}), this leaves a surplus of {surplus}.",
		rootResultDeficitAdjusted:
			"After interest and internal charges ({nonOrdinary}), this leaves a deficit of {deficit}.",
		rootResultBalancedAdjusted: "After interest and internal charges ({nonOrdinary}), the budget is balanced.",
		unitEmpty: "Neither own income nor expenses are planned here for {planYear}.",
		unitOrdinarySurplus: "Own income ({income}) exceeds operating expenses ({expenses}).",
		unitOrdinaryBalanced: "Own income ({income}) covers operating expenses ({expenses}) in full.",
		unitOrdinaryDeficit: "Own income ({income}) covers {share} of operating expenses ({expenses}).",
		unitOrdinaryNoIncome: "This area has no own income towards expenses ({expenses}).",
		unitOrdinaryNegativeIncome: "Own income is negative ({income}) against expenses of {expenses}.",
		unitResultSurplus: "This area brings in more than it costs, contributing {surplus} to the budget.",
		unitResultDeficit: "General municipal funds (taxes and general grants) cover the remaining {generalFunds}.",
		unitResultBalanced: "No general municipal funds are needed.",
		unitResultSurplusAdjusted:
			"With interest and internal charges ({nonOrdinary}), this area brings in more than it costs, contributing {surplus}.",
		unitResultDeficitAdjusted:
			"After interest and internal charges ({nonOrdinary}), {generalFunds} comes from general municipal funds.",
		unitResultBalancedAdjusted: "With interest and internal charges ({nonOrdinary}), this area is balanced.",
		financialLabel: "Interest (financial result)",
		internalLabel: "Internal charges between units (net)",
		generalFundsLabel: "General municipal funds (taxes and general grants)",
	},
	change: {
		heading: "What changed compared with the year before?",
		unavailable: "The budget plan gives no figure for the year before here. No change can be computed.",
		upWithPercent: "Compared with {prevYear}, planned {planYear} expenses rise by {absAmount} ({signedPercent}).",
		upWithoutPercent: "Compared with {prevYear}, planned {planYear} expenses rise by {absAmount}.",
		downWithPercent: "Compared with {prevYear}, planned {planYear} expenses fall by {absAmount} ({signedPercent}).",
		downWithoutPercent: "Compared with {prevYear}, planned {planYear} expenses fall by {absAmount}.",
		flatWithPercent:
			"Compared with {prevYear}, planned {planYear} expenses stay nearly unchanged ({signedAmount}, {signedPercent}).",
		flatWithoutPercent: "Compared with {prevYear}, planned {planYear} expenses stay nearly unchanged ({signedAmount}).",
		kindsLead: "Which kinds drive the change?",
		otherKindsLabel: "other kinds combined",
		childrenLead: "Areas with the largest change:",
		shiftsLead: "Newly planned or no longer planned (a move between units is not a real rise):",
		childNewDetail: "newly planned: {planAmount} (nothing planned the year before)",
		childEndedDetail: "no longer planned ({prevAmount} the year before, now {planAmount})",
	},
	bridge: {
		heading: "From income to result ({planYear})",
		regionLabel: "Bridge from income to result {planYear}",
		caption: "How the planned {planYear} result is built from the operating plan (result plan).",
		colStep: "Operating plan block (result plan)",
		colAmount: "Amount {planYear} (planned)",
		totalSrPrefix: "Result",
		rows: {
			ordinary_income: {
				label: "Operating income (ordinary income)",
				note: "What day-to-day operations are planned to bring in.",
			},
			ordinary_expenses: {
				label: "Operating spending (ordinary expenses)",
				note: "What day-to-day operations cost. This amount is subtracted.",
			},
			ordinary_balance: {
				label: "Operating balance (ordinary balance)",
				note: "Operating income minus operating expenses, before interest and internal charges.",
			},
			financial_result: {
				label: "Interest (financial result)",
				noteZero: "Interest received minus interest paid. No interest is planned here.",
				noteDetail: "Interest received ({received}) minus interest paid ({paid}).",
			},
			internal_charges: {
				label: "Internal charges between units",
				noteZero: "Charges between municipal units (received minus charged). Here the figure is €0.",
				noteDetail: "Charges between municipal units: {received} received minus {charged} charged.",
			},
			result: {
				label: "Planned result",
				note: "Operating balance plus interest and internal charges between units.",
			},
		},
	},
};
