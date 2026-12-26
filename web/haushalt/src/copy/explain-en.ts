// English copy (British English) for the "What is behind this figure?" block
// and its method paragraph. Must fill the exact shape of explain-de.ts.

import type { ExplainCopy } from "./explain-de.ts";

export const explainMethodEn = {
	id: "explain" as const,
	heading: "What is behind this figure? – computed by arithmetic",
	body: "Nobody writes the sections “What is behind this figure?” by hand. A program builds them from the plan’s figures, and for the whole budget of a closed year from the annual accounts: it lists every kind of expense that is not zero, shows how much of it the area’s own income covers, and names what changed since the year before. It uses no artificial intelligence and judges nothing.",
};

export const explainEn: ExplainCopy = {
	/** Short explanations beside the plain names the API delivers, by the kind's English address part. */
	kindHints: {
		transfers: "funds from state, federal and district level",
		"rents-and-sales": "also admission fees",
		depreciation: "wear on buildings and equipment",
		"grants-and-levies": "also social benefits",
	} as Record<string, string>,
	heading: "What is behind this figure?",
	footnoteText:
		"These statements are computed from the rows of the operating plan (result plan). They describe the figures without judging them.",
	accountsFootnoteText:
		"These statements are computed from the rows of the annual accounts' result statement. They describe the figures without judging them.",
	footnoteLink: "Read the method",
	percentBelowMin: "under 0.1%",
	composition: {
		zeroOmittedSummaryOne: "1 kind at €0",
		zeroOmittedSummaryMany: "{count} kinds at €0",
		zeroOmittedOne: "1 other kind is reported at €0 and is left out.",
		zeroOmittedMany: "{count} other kinds are reported at €0 and are left out.",
		zeroOnlyOne: "1 kind is reported at €0 and is left out.",
		zeroOnlyMany: "{count} kinds are reported at €0 and are left out.",
		roundingDiffSummary: "Rounding difference",
		roundingDiffNote:
			"Rounding difference: the rounded kinds add up to {kindsTotal}, while the operating total is {nodeTotal} (difference {diff}).",
		modes: {
			planned: {
				heading: "What are the planned {year} expenses made of?",
				intro: "The planned expenses of {total} break down into these kinds:",
				empty: "No operating expenses are planned here for {year}.",
				zeroOmittedOne: "1 other kind is planned at €0 and is left out.",
				zeroOmittedMany: "{count} other kinds are planned at €0 and are left out.",
				zeroOnlyOne: "1 kind is planned at €0 and is left out.",
				zeroOnlyMany: "{count} kinds are planned at €0 and are left out.",
			},
			actual: {
				heading: "What were the actual {year} expenses made of?",
				intro: "The actual expenses of {total} broke down into these kinds:",
				empty: "No operating expenses occurred here in {year}.",
				zeroOmittedOne: "1 other kind is reported at €0 and is left out.",
				zeroOmittedMany: "{count} other kinds are reported at €0 and are left out.",
				zeroOnlyOne: "1 kind is reported at €0 and is left out.",
				zeroOnlyMany: "{count} kinds are reported at €0 and are left out.",
			},
			provisional: {
				heading: "What were the provisional {year} expenses made of?",
				intro: "The provisional expenses of {total} broke down into these kinds:",
				empty: "No operating expenses were reported here for {year}.",
				zeroOmittedOne: "1 other kind is reported at €0 and is left out.",
				zeroOmittedMany: "{count} other kinds are reported at €0 and are left out.",
				zeroOnlyOne: "1 kind is reported at €0 and is left out.",
				zeroOnlyMany: "{count} kinds are reported at €0 and are left out.",
			},
		},
	},
	coverage: {
		financialLabel: "Interest",
		internalLabel: "Internal charges between units (net)",
		generalFundsLabel: "General municipal funds (taxes and general grants)",
		nonOrdinaryPlus: "plus {amount}",
		nonOrdinaryMinus: "minus {amount}",
		modes: {
			planned: {
				heading: "What pays for it? (planned)",
				rootOrdinarySurplus: "In the {year} budget, planned income ({income}) exceeds planned expenses ({expenses}).",
				rootOrdinaryDeficit: "In the {year} budget, planned income ({income}) is below planned expenses ({expenses}).",
				rootOrdinaryBalanced: "In the {year} budget, planned income ({income}) equals planned expenses ({expenses}).",
				rootResultSurplus: "This leaves a planned surplus of {surplus}.",
				rootResultDeficit: "This leaves a planned deficit of {deficit}.",
				rootResultBalanced: "The whole budget is balanced.",
				rootResultSurplusAdjusted:
					"After interest and internal charges ({nonOrdinary}), this leaves a surplus of {surplus}.",
				rootResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), this leaves a deficit of {deficit}.",
				rootResultBalancedAdjusted: "After interest and internal charges ({nonOrdinary}), the budget is balanced.",
				unitEmpty: "Neither own income nor expenses are planned here for {year}.",
				unitOrdinarySurplus: "Own income ({income}) exceeds operating expenses ({expenses}).",
				unitOrdinaryBalanced: "Own income ({income}) covers operating expenses ({expenses}) in full.",
				unitOrdinaryDeficit: "Own income ({income}) covers {share} of operating expenses ({expenses}).",
				unitOrdinaryNoIncome: "This area has no own income towards expenses ({expenses}).",
				unitOrdinaryNoIncomeUnit: "This unit has no own income towards expenses ({expenses}).",
				unitOrdinaryNegativeIncome: "Own income is negative ({income}) against expenses of {expenses}.",
				unitResultSurplus: "This area brings in more than it costs, contributing {surplus} to the budget.",
				unitResultSurplusUnit: "This unit brings in more than it costs, contributing {surplus} to the budget.",
				unitResultDeficit: "General municipal funds (taxes and general grants) cover the remaining {generalFunds}.",
				unitResultBalanced: "No general municipal funds are needed.",
				unitResultSurplusAdjusted:
					"With interest and internal charges ({nonOrdinary}), this area brings in more than it costs, contributing {surplus}.",
				unitResultSurplusAdjustedUnit:
					"With interest and internal charges ({nonOrdinary}), this unit brings in more than it costs, contributing {surplus}.",
				unitResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), {generalFunds} comes from general municipal funds.",
				unitResultBalancedAdjusted: "With interest and internal charges ({nonOrdinary}), this area is balanced.",
				unitResultBalancedAdjustedUnit: "With interest and internal charges ({nonOrdinary}), this unit is balanced.",
			},
			actual: {
				heading: "What paid for it? (actual)",
				rootOrdinarySurplus: "In the {year} budget, actual income ({income}) exceeded actual expenses ({expenses}).",
				rootOrdinaryDeficit: "In the {year} budget, actual income ({income}) was below actual expenses ({expenses}).",
				rootOrdinaryBalanced: "In the {year} budget, actual income ({income}) equalled actual expenses ({expenses}).",
				rootResultSurplus: "This left an actual surplus of {surplus}.",
				rootResultDeficit: "This left an actual deficit of {deficit}.",
				rootResultBalanced: "The whole budget was balanced.",
				rootResultSurplusAdjusted:
					"After interest and internal charges ({nonOrdinary}), this left a surplus of {surplus}.",
				rootResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), this left a deficit of {deficit}.",
				rootResultBalancedAdjusted: "After interest and internal charges ({nonOrdinary}), the budget was balanced.",
				unitEmpty: "Neither own income nor expenses occurred here in {year}.",
				unitOrdinarySurplus: "Own income ({income}) exceeded operating expenses ({expenses}).",
				unitOrdinaryBalanced: "Own income ({income}) covered operating expenses ({expenses}) in full.",
				unitOrdinaryDeficit: "Own income ({income}) covered {share} of operating expenses ({expenses}).",
				unitOrdinaryNoIncome: "This area had no own income towards expenses ({expenses}).",
				unitOrdinaryNoIncomeUnit: "This unit had no own income towards expenses ({expenses}).",
				unitOrdinaryNegativeIncome: "Own income was negative ({income}) against expenses of {expenses}.",
				unitResultSurplus: "This area brought in more than it cost, contributing {surplus} to the budget.",
				unitResultSurplusUnit: "This unit brought in more than it cost, contributing {surplus} to the budget.",
				unitResultDeficit: "General municipal funds (taxes and general grants) covered the remaining {generalFunds}.",
				unitResultBalanced: "No general municipal funds were needed.",
				unitResultSurplusAdjusted:
					"With interest and internal charges ({nonOrdinary}), this area brought in more than it cost, contributing {surplus}.",
				unitResultSurplusAdjustedUnit:
					"With interest and internal charges ({nonOrdinary}), this unit brought in more than it cost, contributing {surplus}.",
				unitResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), {generalFunds} came from general municipal funds.",
				unitResultBalancedAdjusted: "With interest and internal charges ({nonOrdinary}), this area was balanced.",
				unitResultBalancedAdjustedUnit: "With interest and internal charges ({nonOrdinary}), this unit was balanced.",
			},
			provisional: {
				heading: "What paid for it? (provisional result)",
				rootOrdinarySurplus:
					"In the {year} budget, provisional income ({income}) exceeded provisional expenses ({expenses}).",
				rootOrdinaryDeficit:
					"In the {year} budget, provisional income ({income}) was below provisional expenses ({expenses}).",
				rootOrdinaryBalanced:
					"In the {year} budget, provisional income ({income}) equalled provisional expenses ({expenses}).",
				rootResultSurplus: "This left a provisional surplus of {surplus}.",
				rootResultDeficit: "This left a provisional deficit of {deficit}.",
				rootResultBalanced: "The whole budget was balanced.",
				rootResultSurplusAdjusted:
					"After interest and internal charges ({nonOrdinary}), this left a surplus of {surplus}.",
				rootResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), this left a deficit of {deficit}.",
				rootResultBalancedAdjusted: "After interest and internal charges ({nonOrdinary}), the budget was balanced.",
				unitEmpty: "Neither own income nor expenses occurred here in {year}.",
				unitOrdinarySurplus: "Own income ({income}) exceeded operating expenses ({expenses}).",
				unitOrdinaryBalanced: "Own income ({income}) covered operating expenses ({expenses}) in full.",
				unitOrdinaryDeficit: "Own income ({income}) covered {share} of operating expenses ({expenses}).",
				unitOrdinaryNoIncome: "This area had no own income towards expenses ({expenses}).",
				unitOrdinaryNoIncomeUnit: "This unit had no own income towards expenses ({expenses}).",
				unitOrdinaryNegativeIncome: "Own income was negative ({income}) against expenses of {expenses}.",
				unitResultSurplus: "This area brought in more than it cost, contributing {surplus} to the budget.",
				unitResultSurplusUnit: "This unit brought in more than it cost, contributing {surplus} to the budget.",
				unitResultDeficit: "General municipal funds (taxes and general grants) covered the remaining {generalFunds}.",
				unitResultBalanced: "No general municipal funds were needed.",
				unitResultSurplusAdjusted:
					"With interest and internal charges ({nonOrdinary}), this area brought in more than it cost, contributing {surplus}.",
				unitResultSurplusAdjustedUnit:
					"With interest and internal charges ({nonOrdinary}), this unit brought in more than it cost, contributing {surplus}.",
				unitResultDeficitAdjusted:
					"After interest and internal charges ({nonOrdinary}), {generalFunds} came from general municipal funds.",
				unitResultBalancedAdjusted: "With interest and internal charges ({nonOrdinary}), this area was balanced.",
				unitResultBalancedAdjustedUnit: "With interest and internal charges ({nonOrdinary}), this unit was balanced.",
			},
		},
	},
	change: {
		heading: "What changed compared with the year before?",
		unavailable: "The budget plan gives no figure for the year before ({prevYear}) here. No change can be computed.",
		unavailableTarget: "The budget plan reports no expenses here for {year}. No change can be computed.",
		kindsLead: "Which kinds drive the change?",
		otherKindsLabel: "other kinds combined",
		childrenLead: "Areas with the largest change:",
		childrenLeadUnit: "Sub-units with the largest change:",
		modes: {
			planned: {
				heading: "What changed compared with the previous plan? (planned)",
				upWithPercent:
					"Compared with the {prevYear} plan, planned {year} expenses rise by {absAmount} ({signedPercent}).",
				upWithoutPercent: "Compared with the {prevYear} plan, planned {year} expenses rise by {absAmount}.",
				downWithPercent:
					"Compared with the {prevYear} plan, planned {year} expenses fall by {absAmount} ({signedPercent}).",
				downWithoutPercent: "Compared with the {prevYear} plan, planned {year} expenses fall by {absAmount}.",
				flatWithPercent:
					"Compared with the {prevYear} plan, planned {year} expenses stay nearly unchanged ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Compared with the {prevYear} plan, planned {year} expenses stay nearly unchanged ({signedAmount}).",
				unchanged: "Compared with the {prevYear} plan, planned {year} expenses stay unchanged.",
				shiftsLead: "Newly planned or no longer planned (a move between units is not a real rise):",
				childNewDetail: "newly planned: {planAmount} (nothing planned the year before)",
				childEndedDetail: "no longer planned ({prevAmount} the year before, now {planAmount})",
			},
			actual: {
				heading: "What changed compared with the year before? (actual)",
				upWithPercent: "Compared with {prevYear}, actual {year} expenses rose by {absAmount} ({signedPercent}).",
				upWithoutPercent: "Compared with {prevYear}, actual {year} expenses rose by {absAmount}.",
				downWithPercent: "Compared with {prevYear}, actual {year} expenses fell by {absAmount} ({signedPercent}).",
				downWithoutPercent: "Compared with {prevYear}, actual {year} expenses fell by {absAmount}.",
				flatWithPercent:
					"Compared with {prevYear}, actual {year} expenses stayed nearly unchanged ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Compared with {prevYear}, actual {year} expenses stayed nearly unchanged ({signedAmount}).",
				unchanged: "Compared with {prevYear}, actual {year} expenses stayed unchanged.",
				shiftsLead: "Newly occurred or no longer occurred (a move between units is not a real rise):",
				childNewDetail: "newly occurred: {planAmount} (nothing the year before)",
				childEndedDetail: "no longer occurred ({prevAmount} the year before, then {planAmount})",
			},
			provisional: {
				heading: "What changed compared with the year before? (provisional result)",
				upWithPercent: "Compared with {prevYear}, provisional {year} expenses rose by {absAmount} ({signedPercent}).",
				upWithoutPercent: "Compared with {prevYear}, provisional {year} expenses rose by {absAmount}.",
				downWithPercent: "Compared with {prevYear}, provisional {year} expenses fell by {absAmount} ({signedPercent}).",
				downWithoutPercent: "Compared with {prevYear}, provisional {year} expenses fell by {absAmount}.",
				flatWithPercent:
					"Compared with {prevYear}, provisional {year} expenses stayed nearly unchanged ({signedAmount}, {signedPercent}).",
				flatWithoutPercent:
					"Compared with {prevYear}, provisional {year} expenses stayed nearly unchanged ({signedAmount}).",
				unchanged: "Compared with {prevYear}, provisional {year} expenses stayed unchanged.",
				shiftsLead: "Newly occurred or no longer occurred (a move between units is not a real rise):",
				childNewDetail: "newly occurred: {planAmount} (nothing the year before)",
				childEndedDetail: "no longer occurred ({prevAmount} the year before, then {planAmount})",
			},
		},
	},
	bridge: {
		sectionId: "bridge",
		heading: "From income to result ({year})",
		regionLabel: "Bridge from income to result {year}",
		tableSummary: "Show as table: exact bridge",
		chartCaption: "Steps from income to result ({year})",
		chartLegendPositive: "Income / plus",
		chartLegendNegative: "Expenses / minus",
		chartAltPrefix: "Step chart from income to result {year}:",
		chartStepLabels: {
			ordinary_income: "Income",
			ordinary_expenses: "Expenses",
			financial_result: "Interest (net)",
			internal_charges: "Internal charges",
			result: "Result",
		},
		interestReceivedRowLabel: "of which interest income",
		interestPaidRowLabel: "of which interest expenses",
		roundingDiffNote:
			"Rounding difference: the rounded lines add up to {computed}, while the result shown is {result} (difference {diff}).",
		colStep: "Operating plan block",
		accountsColStep: "Annual accounts block",
		accountsCaption: "How the {year} annual result was built from the result statement blocks.",
		totalSrPrefix: "Result",
		internalNote: "Internal charges are part of the result and not of operating expenses.",
		internalGlossaryLink: "Internal charges in the glossary",
		modes: {
			planned: {
				heading: "From income to result ({year}, planned)",
				caption: "How the planned {year} result is built from the operating plan blocks.",
				colAmount: "Amount {year} (planned)",
				rows: {
					ordinary_income: {
						label: "Operating income",
						note: "What day-to-day operations are planned to bring in.",
					},
					ordinary_expenses: {
						label: "Operating expenses",
						note: "What day-to-day operations cost. This amount is subtracted.",
					},
					ordinary_balance: {
						label: "Operating balance (ordinary balance)",
						note: "Operating income minus operating expenses, before interest and internal charges.",
					},
					financial_result: {
						label: "Interest (net)",
						noteZero: "Interest income minus interest expenses. No interest is planned here.",
						noteDetail: "Interest income including profit shares ({received}) minus interest expenses ({paid}).",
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
			actual: {
				heading: "From income to result ({year}, actual)",
				caption: "How the actual {year} result was built from the operating plan blocks.",
				colAmount: "Amount {year} (actual)",
				rows: {
					ordinary_income: {
						label: "Operating income",
						note: "What day-to-day operations brought in.",
					},
					ordinary_expenses: {
						label: "Operating expenses",
						note: "What day-to-day operations cost. This amount is subtracted.",
					},
					ordinary_balance: {
						label: "Operating balance (ordinary balance)",
						note: "Operating income minus operating expenses, before interest and internal charges.",
					},
					financial_result: {
						label: "Interest (net)",
						noteZero: "Interest income minus interest expenses. No interest occurred here.",
						noteDetail: "Interest income including profit shares ({received}) minus interest expenses ({paid}).",
					},
					internal_charges: {
						label: "Internal charges between units",
						noteZero: "Charges between municipal units (received minus charged). Here the figure was €0.",
						noteDetail: "Charges between municipal units: {received} received minus {charged} charged.",
					},
					result: {
						label: "Actual result",
						note: "Operating balance plus interest and internal charges between units.",
					},
				},
			},
			provisional: {
				heading: "From income to result ({year}, provisional result)",
				caption: "How the provisional {year} result was built from the operating plan blocks.",
				colAmount: "Amount {year} (provisional)",
				rows: {
					ordinary_income: {
						label: "Operating income",
						note: "What day-to-day operations brought in.",
					},
					ordinary_expenses: {
						label: "Operating expenses",
						note: "What day-to-day operations cost. This amount is subtracted.",
					},
					ordinary_balance: {
						label: "Operating balance (ordinary balance)",
						note: "Operating income minus operating expenses, before interest and internal charges.",
					},
					financial_result: {
						label: "Interest (net)",
						noteZero: "Interest income minus interest expenses. No interest occurred here.",
						noteDetail: "Interest income including profit shares ({received}) minus interest expenses ({paid}).",
					},
					internal_charges: {
						label: "Internal charges between units",
						noteZero: "Charges between municipal units (received minus charged). Here the figure was €0.",
						noteDetail: "Charges between municipal units: {received} received minus {charged} charged.",
					},
					result: {
						label: "Provisional result",
						note: "Operating balance plus interest and internal charges between units.",
					},
				},
			},
		},
	},
};
