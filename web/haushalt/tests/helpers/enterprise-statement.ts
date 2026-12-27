// Type-checked non-municipality StatementView fixture for proving that shared
// components (Svelte charts/tables and decoupled Astro course sections) render
// an enterprise's statement strictly from `src/lib/statement.ts` and neutral
// helpers — never an API type and never a budget/dataset module.

import type { Locale } from "../../src/i18n/locales.ts";
import { CHART_SLOTS } from "../../src/lib/colours.ts";
import {
	formatEuroExact,
	formatEuroPlain,
	formatEuroShort,
	formatShare,
	formatSignedChange,
} from "../../src/lib/format.ts";
import {
	appendSegmentTrailingPunct,
	type CompareRow,
	type CourseTableModel,
	type CourseTableRow,
	type DebtHistorySection,
	type ExplorerRow,
	type ExplorerSegment,
	type OverviewChartSlotInput,
	type ReservesHistorySection,
	type ResultAnswerText,
	type StatementBasis,
	type StatementView,
	type TasksSentencePart,
	type TermTextSegment,
	type TrendPartItem,
} from "../../src/lib/statement.ts";

export interface EnterprisePartInput {
	id: string;
	label: string;
	current: number;
	previous: number;
}

export const ENTERPRISE_PARTS: readonly EnterprisePartInput[] = [
	{ id: "heat-generation", label: "Wärmeerzeugung", current: 2_850_000, previous: 2_600_000 },
	{ id: "distribution-grid", label: "Verteilnetz", current: 1_450_000, previous: 1_380_000 },
	{ id: "customer-service", label: "Kundenservice & Verwaltung", current: 500_000, previous: 470_000 },
];

export const ENTERPRISE_TOTAL_EXPENSES = 4_800_000;
export const ENTERPRISE_TOTAL_INCOME = 5_120_000;
export const ENTERPRISE_NET_RESULT = 320_000;

function basisWord(basis: StatementBasis, locale: Locale): string {
	if (basis === "actual") return locale === "de" ? "Jahresabschluss" : "Annual statement";
	if (basis === "provisional") return locale === "de" ? "Vorläufiger Abschluss" : "Provisional statement";
	return locale === "de" ? "Wirtschaftsplan" : "Business plan";
}

export function buildEnterpriseStatement(locale: Locale): StatementView {
	const subjectName = "Wärmenetz Ostsee GmbH";
	const year = 2025;
	const basis: StatementBasis = "actual";
	const basisLabel = basisWord(basis, locale);
	const maxShare = Math.max(...ENTERPRISE_PARTS.map((p) => p.current / ENTERPRISE_TOTAL_EXPENSES));

	const rows: ExplorerRow[] = ENTERPRISE_PARTS.map((part, idx) => {
		const share = part.current / ENTERPRISE_TOTAL_EXPENSES;
		const slot = CHART_SLOTS[idx];
		return {
			id: part.id,
			label: part.label,
			labelLang: locale === "en" ? "de" : undefined,
			amountShort: formatEuroShort(part.current, locale),
			amountExact: formatEuroExact(part.current, locale),
			shareLabel: formatShare(share, locale),
			share,
			maxShare,
			colorSlot: slot,
			segmentKey: part.id,
			href: `/unternehmen/waermenetz-ostsee/${year}/${part.id}/`,
		};
	});

	const segments: ExplorerSegment[] = rows.map((row, idx) => ({
		key: row.segmentKey,
		label: row.label,
		shortLabel: row.label,
		labelLang: row.labelLang,
		isOther: false,
		amountShort: row.amountShort,
		amountExact: row.amountExact,
		shareLabel: row.shareLabel,
		shareDirectLabel: `${Math.round(row.share * 100)} %`,
		share: row.share,
		value: ENTERPRISE_PARTS[idx].current,
		colorSlot: row.colorSlot ?? "neutral",
		href: row.href,
	}));

	const courseYears = [
		{ year: 2022, status: "actual" as const, income: 4_350_000, expenses: 4_120_000 },
		{ year: 2023, status: "actual" as const, income: 4_720_000, expenses: 4_550_000 },
		{ year: 2024, status: "actual" as const, income: 4_910_000, expenses: 4_450_000 },
		{ year: 2025, status: "actual" as const, income: ENTERPRISE_TOTAL_INCOME, expenses: ENTERPRISE_TOTAL_EXPENSES },
		{ year: 2026, status: "plan" as const, income: 5_300_000, expenses: 4_950_000 },
	];

	const slots: OverviewChartSlotInput[] = courseYears.map((entry) => {
		const res = entry.income - entry.expenses;
		const isActual = entry.status === "actual";
		return {
			year: entry.year,
			present: true,
			href: `/unternehmen/waermenetz-ostsee/${entry.year}/`,
			actualExpenses: isActual ? entry.expenses : null,
			actualShort: isActual ? formatEuroShort(entry.expenses, locale) : null,
			plannedExpenses: isActual ? null : entry.expenses,
			plannedShort: isActual ? null : formatEuroShort(entry.expenses, locale),
			bestIncome: entry.income,
			bestIncomeShort: formatEuroShort(entry.income, locale),
			bestResult: res,
			bestResultShort: formatSignedChange(res, locale),
			bestBasis: isActual ? "actual" : "plan",
			hasHeldBack: false,
			heldBackText: null,
			markAlt: `${entry.year}: ${formatEuroExact(entry.expenses, locale)}`,
		};
	});

	const courseTableRows: CourseTableRow[] = courseYears.map((entry) => {
		const res = entry.income - entry.expenses;
		const isActual = entry.status === "actual";
		return {
			year: entry.year,
			isPlanning: false,
			href: `/unternehmen/waermenetz-ostsee/${entry.year}/`,
			planningTag: null,
			actualShort: isActual ? formatEuroShort(entry.expenses, locale) : null,
			actualExact: isActual ? formatEuroExact(entry.expenses, locale) : null,
			actualHeldBack: false,
			actualIsProvisional: false,
			plannedShort: isActual ? null : formatEuroShort(entry.expenses, locale),
			plannedExact: isActual ? null : formatEuroExact(entry.expenses, locale),
			plannedHeldBack: false,
			planningShort: null,
			planningExact: null,
			planningHeldBack: false,
			bestIncomeShort: formatEuroShort(entry.income, locale),
			bestIncomeExact: formatEuroExact(entry.income, locale),
			bestResultShort: formatSignedChange(res, locale),
			bestResultExact: formatEuroExact(res, locale),
			diffShort: null,
			diffExact: null,
			diffPct: null,
			diffHeldBack: false,
			hasHeldBack: false,
			hasCorrected: false,
			perCapitaShort: null,
			perCapitaTitle: null,
			perCapitaIsPlanned: false,
			perCapitaIsPlanning: false,
			perCapitaPlanningAlt: null,
			perCapitaHeldBack: false,
			perCapitaFallbackDate: null,
			perCapitaAbsentLabel: null,
			sources: [
				{
					label: `${basisWord(entry.status, locale)} ${entry.year}`,
					href: `/unternehmen/waermenetz-ostsee/daten/${entry.year}/`,
					heldBackDetail: null,
				},
			],
		};
	});

	const captionSegments: TermTextSegment[] = appendSegmentTrailingPunct(
		[{ kind: "text", value: `${subjectName} — ${basisLabel} ${year}` }],
		".",
	);

	const courseTable: CourseTableModel = {
		summary: locale === "de" ? "Alle Jahre als Tabelle" : "All years as a table",
		captionSegments,
		regionLabel: locale === "de" ? "Jahrestabelle Wärmenetz Ostsee GmbH" : "Yearly table Wärmenetz Ostsee GmbH",
		showIncomeAndResult: true,
		hasAnyPlanning: false,
		hasPerCapita: false,
		showMixedProvisionalTag: false,
		colYear: locale === "de" ? "Jahr" : "Year",
		colIncome: locale === "de" ? "Erträge" : "Income",
		colActual: basisWord("actual", locale),
		colPlanned: basisWord("plan", locale),
		colPlanning: locale === "de" ? "Planung" : "Planning",
		colResult: locale === "de" ? "Jahresergebnis" : "Annual result",
		colDiff: locale === "de" ? "Abweichung" : "Difference",
		colPerCapita: "",
		colSources: locale === "de" ? "Quelle" : "Source",
		provisionalCellTag: "",
		perCapitaPlannedTag: "",
		notReportedLabel: "–",
		heldBackShortAlt: locale === "de" ? "Hinweis" : "Note",
		heldBackDiffAlt: locale === "de" ? "Hinweis" : "Note",
		rows: courseTableRows,
		planningPopLegend: null,
		csvHref: "data:text/csv;charset=utf-8,year,expenses",
		csvFileName: "waermenetz-ostsee-verlauf.csv",
		csvLabel: "CSV",
	};

	const compareRows: CompareRow[] = ENTERPRISE_PARTS.map((part) => {
		const diff = part.current - part.previous;
		return {
			id: part.id,
			label: part.label,
			labelLang: locale === "en" ? "de" : undefined,
			href: `/unternehmen/waermenetz-ostsee/${year}/${part.id}/`,
			currentAmountShort: formatEuroShort(part.current, locale),
			currentAmountExact: formatEuroExact(part.current, locale),
			currentHeldBack: false,
			currentMissingLabel: "–",
			currentMissingReason: null,
			otherBasis: null,
			prevYear: {
				comparable: true,
				amountShort: formatEuroShort(part.previous, locale),
				amountExact: formatEuroExact(part.previous, locale),
				amountHeldBack: false,
				basisWord: null,
				diffShort: formatSignedChange(diff, locale),
				diffExact: formatEuroExact(diff, locale),
				diffPct: null,
				diffHeldBack: false,
			},
		};
	});

	const table = {
		id: `enterprise-guv-${locale}`,
		captionTitle: `${subjectName}: ${locale === "de" ? "Gewinn- und Verlustrechnung" : "Income statement"} ${year}`,
		captionExplainer: locale === "de" ? "Beträge in Euro." : "Amounts in euros.",
		captionMeta: `${subjectName} · ${basisLabel} ${year}`,
		rowHeader: locale === "de" ? "Nr." : "No.",
		groupsHeader: locale === "de" ? "HGB" : "Code",
		labelHeader: locale === "de" ? "Posten" : "Line item",
		columns: [
			{ roleLabel: basisLabel, yearLabel: "2024", isActive: false },
			{ roleLabel: basisLabel, yearLabel: String(year), isActive: true },
		],
		rows: [
			{
				row: 1,
				item: null,
				groups: ["§ 275 (2) Nr. 1"],
				label: "Umsatzerlöse",
				labelLang: locale === "en" ? "de" : undefined,
				isTotal: false,
				amounts: [formatEuroPlain(4_910_000, locale), formatEuroPlain(ENTERPRISE_TOTAL_INCOME, locale)],
			},
			{
				row: 2,
				item: null,
				groups: ["§ 275 (2) Nr. 5–8"],
				label: "Betriebliche Aufwendungen",
				labelLang: locale === "en" ? "de" : undefined,
				isTotal: false,
				amounts: [formatEuroPlain(4_450_000, locale), formatEuroPlain(ENTERPRISE_TOTAL_EXPENSES, locale)],
			},
			{
				row: 3,
				item: null,
				groups: ["§ 275 (2) Nr. 17"],
				label: "Jahresüberschuss",
				labelLang: locale === "en" ? "de" : undefined,
				isTotal: true,
				amounts: [formatEuroPlain(460_000, locale), formatEuroPlain(ENTERPRISE_NET_RESULT, locale)],
			},
		],
		totalSrPrefix: locale === "de" ? "Summe:" : "Total:",
		checkVerdict: locale === "de" ? "Summe geprüft" : "Sum checked",
		checkKind: "exact" as const,
		csvHref: "data:text/csv;charset=utf-8,placeholder",
		csvFileName: "waermenetz-ostsee-2025.csv",
		csvLabel: "CSV",
		csvMeta: "UTF-8",
	};

	return {
		subject: {
			name: subjectName,
			nameLang: locale === "en" ? "de" : undefined,
		},
		year,
		basis,
		parts: {
			blockId: "enterprise-picture",
			radioName: `enterprise-view-${locale}`,
			pictureSwitchLegend: locale === "de" ? "Darstellung" : "Display",
			pictureRingLabel: locale === "de" ? "Kreis" : "Ring",
			pictureBarsLabel: locale === "de" ? "Balken" : "Bars",
			centreAmountShort: formatEuroShort(ENTERPRISE_TOTAL_EXPENSES, locale),
			centreAmountExact: formatEuroExact(ENTERPRISE_TOTAL_EXPENSES, locale),
			centreLabel: `${locale === "de" ? "Aufwendungen" : "Expenses"} ${year}`,
			sumSummaryPrefix: locale === "de" ? "Summe der Bereiche" : "Sum of divisions",
			sumSummaryAmount: formatEuroExact(ENTERPRISE_TOTAL_EXPENSES, locale),
			sumSummaryDetail: `${subjectName} · ${basisLabel} ${year}`,
			rows,
			segments,
		},
		course: {
			idPrefix: `enterprise-course-${locale}`,
			captionTitle:
				locale === "de"
					? `${subjectName}: Erträge, Aufwendungen und Jahresergebnis 2022–2026`
					: `${subjectName}: income, expenses and annual result 2022–2026`,
			altSentence:
				locale === "de"
					? `Jahresverlauf (${basisLabel}) von 2022 bis 2026.`
					: `Multi-year course (${basisLabel}) from 2022 to 2026.`,
			legendActual: basisWord("actual", locale),
			legendPlanned: basisWord("plan", locale),
			colorSlot: "neutral",
			showIncomeAndResult: true,
			panelIncomeExpensesLabel: locale === "de" ? "Erträge & Aufwendungen" : "Income & expenses",
			panelResultLabel: locale === "de" ? "Jahresergebnis" : "Annual result",
			legendIncome: locale === "de" ? "Erträge" : "Income",
			legendExpenses: locale === "de" ? "Aufwendungen" : "Expenses",
			legendSurplus: locale === "de" ? "Jahresüberschuss" : "Net surplus",
			legendDeficit: locale === "de" ? "Jahresfehlbetrag" : "Net deficit",
			slots,
		},
		courseTable,
		compare: {
			sectionId: `enterprise-parts-${locale}`,
			heading: `${subjectName}: ${locale === "de" ? "Geschäftsbereiche im Vergleich" : "Business divisions compared"}`,
			caption:
				locale === "de"
					? `Aufwendungen ${year} (${basisLabel}) gegenüber 2024`
					: `Expenses ${year} (${basisLabel}) compared with 2024`,
			regionLabel: locale === "de" ? "Vergleichstabelle Geschäftsbereiche" : "Business divisions comparison table",
			colPart: locale === "de" ? "Bereich" : "Division",
			colCurrent: String(year),
			colOtherBasis: null,
			colPrevYear: "2024",
			heldBackShortAlt: locale === "de" ? "Hinweis" : "Note",
			heldBackDiffAlt: locale === "de" ? "Hinweis zur Abweichung" : "Difference note",
			heldBackNotes: [],
			rows: compareRows,
		},
		tables: [table],
	};
}

export function buildEnterpriseResultSectionProps(statement: StatementView, locale: Locale) {
	if (!statement.course || !statement.courseTable) {
		throw new Error("Enterprise statement must carry course and courseTable");
	}
	const basisLabel = basisWord(statement.basis, locale);
	const resultAnswerSentence: ResultAnswerText = {
		short: `${statement.year} (${basisLabel}): ${formatSignedChange(ENTERPRISE_NET_RESULT, locale)}`,
		exact: `${statement.year} (${basisLabel}): ${formatEuroExact(ENTERPRISE_NET_RESULT, locale)}`,
		clauses: [
			{
				short: `${statement.subject.name} (${basisLabel} ${statement.year}): ${formatSignedChange(ENTERPRISE_NET_RESULT, locale)}`,
				exact: `${statement.subject.name} (${basisLabel} ${statement.year}): ${formatEuroExact(ENTERPRISE_NET_RESULT, locale)}`,
				heldBack: false,
				heldBackAlt: "",
			},
		],
	};
	return {
		heading:
			locale === "de"
				? `${statement.subject.name}: Jahresergebnis ${statement.year}`
				: `${statement.subject.name}: annual result ${statement.year}`,
		distributionLink: {
			href: `/unternehmen/waermenetz-ostsee/${statement.year}/`,
			label: locale === "de" ? `Verteilung ${statement.year}` : `Distribution ${statement.year}`,
		},
		resultAnswerSentence,
		course: statement.course,
		sourcePrefix: locale === "de" ? "Quelle:" : "Source:",
		sourcesText: `${statement.subject.name} · ${basisLabel} ${statement.year}`,
		dataHref: "/unternehmen/waermenetz-ostsee/daten/",
		dataLabel: locale === "de" ? "Daten" : "Data",
		table: statement.courseTable,
	};
}

export function buildEnterpriseTasksSectionProps(statement: StatementView, locale: Locale) {
	const basisLabel = basisWord(statement.basis, locale);
	const parts: TrendPartItem[] = ENTERPRISE_PARTS.map((part, idx) => ({
		id: part.id,
		label: part.label,
		labelLang: locale === "en" ? "de" : undefined,
		href: `/unternehmen/waermenetz-ostsee/${statement.year}/${part.id}/`,
		colorSlot: CHART_SLOTS[idx],
		actualLabel: `${basisLabel} ${statement.year}`,
		actualYear: statement.year,
		actualAmountEur: part.current,
		actualShort: formatEuroShort(part.current, locale),
		actualExact: formatEuroExact(part.current, locale),
		actualHeldBack: false,
		plannedLabel: null,
		plannedYear: null,
		plannedAmountEur: null,
		plannedShort: null,
		plannedExact: null,
		plannedHeldBack: false,
		heldBackShortAlt: locale === "de" ? "Hinweis" : "Note",
		sparkPaths: ["M 4 24 L 96 10"],
		sparkPoints: [
			{ fiscalYear: 2024, role: "actual", isActual: true, x: 4, y: 24 },
			{ fiscalYear: statement.year, role: "actual", isActual: true, x: 96, y: 10 },
		],
		sparkAlt: `${part.label}: ${formatEuroExact(part.current, locale)}`,
	}));
	const sentenceParts: TasksSentencePart[] = [
		{ kind: "text", value: `${statement.subject.name} — ${ENTERPRISE_PARTS[0].label}: ` },
		{
			kind: "amount",
			short: formatEuroShort(ENTERPRISE_PARTS[0].current, locale),
			exact: formatEuroExact(ENTERPRISE_PARTS[0].current, locale),
			heldBack: false,
			heldBackAlt: "",
		},
	];
	return {
		idPrefix: `enterprise-tasks-${locale}`,
		heading:
			locale === "de"
				? `${statement.subject.name}: Bereiche im Verlauf`
				: `${statement.subject.name}: divisions over the years`,
		sentenceParts,
		sentenceFallback: `${statement.subject.name} (${statement.year})`,
		parts,
		sourcePrefix: locale === "de" ? "Quelle:" : "Source:",
		sourcesText: `${statement.subject.name} · ${basisLabel} ${statement.year}`,
		dataHref: "/unternehmen/waermenetz-ostsee/daten/",
		dataLabel: locale === "de" ? "Daten" : "Data",
		tableSummary: locale === "de" ? "Alle Bereiche als Tabelle" : "All divisions as a table",
		tableCaption: `${statement.subject.name} (${statement.year})`,
		tableRegionLabel: locale === "de" ? "Bereichstabelle" : "Divisions table",
		colArea: locale === "de" ? "Bereich" : "Division",
		colActual: `${basisLabel} ${statement.year}`,
		colPlanned: locale === "de" ? "Plan" : "Plan",
		csvHref: "data:text/csv;charset=utf-8,part,amount",
		csvFileName: "waermenetz-ostsee-bereiche.csv",
		csvLabel: "CSV",
	};
}

export function buildEnterpriseDebtSection(locale: Locale): DebtHistorySection {
	const d2024 = 3_200_000;
	const d2025 = 2_900_000;
	return {
		heading:
			locale === "de" ? "Wärmenetz Ostsee GmbH: Schulden im Verlauf" : "Wärmenetz Ostsee GmbH: debt over the years",
		sentence:
			locale === "de"
				? `Die Verbindlichkeiten sanken 2025 auf ${formatEuroShort(d2025, locale)}.`
				: `Liabilities fell to ${formatEuroShort(d2025, locale)} in 2025.`,
		chart: {
			captionTitle: locale === "de" ? "Schulden 2024–2025" : "Debt 2024–2025",
			description: "",
			altSentence: locale === "de" ? "Schulden 2024 bis 2025." : "Debt from 2024 to 2025.",
			years: [2024, 2025],
			panels: [
				{
					id: "total",
					title: locale === "de" ? "Verbindlichkeiten gesamt" : "Total liabilities",
					unitLabel: "€",
					yTicks: [
						{ value: 0, label: "0 €" },
						{ value: 4_000_000, label: formatEuroShort(4_000_000, locale) },
					],
					series: [
						{
							id: "debt-total",
							label: locale === "de" ? "Verbindlichkeiten" : "Liabilities",
							unitLabel: "€",
							colorSlot: "neutral",
							colorShade: 1,
							lineStyle: "solid",
							markerShape: "circle",
							seriesKind: "accounts",
							connectLine: true,
							breakYears: [],
							gapYears: [],
							points: [
								{
									year: 2024,
									value: d2024,
									display: formatEuroShort(d2024, locale),
									exact: formatEuroExact(d2024, locale),
									markAlt: `2024: ${formatEuroExact(d2024, locale)}`,
								},
								{
									year: 2025,
									value: d2025,
									display: formatEuroShort(d2025, locale),
									exact: formatEuroExact(d2025, locale),
									markAlt: `2025: ${formatEuroExact(d2025, locale)}`,
								},
							],
						},
					],
					breaks: [],
					gapYears: [],
				},
			],
			breakNotes: [],
			hasPlanMarkers: false,
			hasAccountsSeries: true,
			hasGapLabels: false,
		},
		sharedYearDiffNote: null,
		nonPublicNote: null,
		columns: [{ key: "total", label: locale === "de" ? "Verbindlichkeiten" : "Liabilities" }],
		tableTitle: locale === "de" ? "Schulden" : "Debt",
		tableRegionLabel: locale === "de" ? "Schuldentabelle Wärmenetz Ostsee GmbH" : "Debt table Wärmenetz Ostsee GmbH",
		tableCaption: locale === "de" ? "Verbindlichkeiten 2024–2025" : "Liabilities 2024–2025",
		tableRows: [
			{
				year: 2024,
				cells: [
					{
						state: "value",
						formatted: {
							display: formatEuroShort(d2024, locale),
							exact: formatEuroExact(d2024, locale),
							unitLabel: "€",
						},
					},
				],
				breakNotes: [],
			},
			{
				year: 2025,
				cells: [
					{
						state: "value",
						formatted: {
							display: formatEuroShort(d2025, locale),
							exact: formatEuroExact(d2025, locale),
							unitLabel: "€",
						},
					},
				],
				breakNotes: [],
			},
		],
		hasAnyBreaks: false,
		sourceKeys: ["annual-report"],
		csvHref: "data:text/csv;charset=utf-8,year,debt",
		csvFileName: "waermenetz-ostsee-schulden.csv",
	};
}

export function buildEnterpriseReservesSection(locale: Locale): ReservesHistorySection {
	const eq2024 = 1_850_000;
	const eq2025 = 2_170_000;
	return {
		sectionId: "ruecklagen",
		heading:
			locale === "de"
				? "Wärmenetz Ostsee GmbH: Wie viel wurde zurückgelegt?"
				: "Wärmenetz Ostsee GmbH: how much has been set aside?",
		answerSentence:
			locale === "de"
				? `Das Eigenkapital betrug Ende 2025 ${formatEuroShort(eq2025, locale)} (2024: ${formatEuroShort(eq2024, locale)}).`
				: `Equity stood at ${formatEuroShort(eq2025, locale)} at the end of 2025 (2024: ${formatEuroShort(eq2024, locale)}).`,
		explainerSentence:
			locale === "de"
				? "Eigenkapital ist kein Geld auf dem Konto, sondern der rechnerische Überschuss des Vermögens über die Schulden."
				: "Equity is not money in the bank; it is the accounting excess of assets over liabilities.",
		provisionsSentence:
			locale === "de"
				? "Für spätere Verpflichtungen bestanden 2025 Rückstellungen von 420.000 €."
				: "For obligations due later, provisions stood at €420,000 in 2025.",
		chart: {
			captionTitle: locale === "de" ? "Eigenkapital 2024–2025" : "Equity 2024–2025",
			description: "",
			altSentence: locale === "de" ? "Eigenkapital 2024 bis 2025." : "Equity from 2024 to 2025.",
			years: [2024, 2025],
			panels: [
				{
					id: "equity-eur",
					unitLabel: "€",
					yTicks: [
						{ value: 0, label: "0 €" },
						{ value: 2_500_000, label: formatEuroShort(2_500_000, locale) },
					],
					breaks: [],
					gapYears: [],
					series: [
						{
							id: "equity-total",
							label: locale === "de" ? "Eigenkapital" : "Equity",
							unitLabel: "€",
							colorSlot: "neutral",
							colorShade: 1,
							lineStyle: "solid",
							markerShape: "circle",
							seriesKind: "accounts",
							connectLine: true,
							breakYears: [],
							gapYears: [],
							points: [
								{
									year: 2024,
									value: eq2024,
									display: formatEuroShort(eq2024, locale),
									exact: formatEuroExact(eq2024, locale),
									markAlt: `2024: ${formatEuroExact(eq2024, locale)}`,
								},
								{
									year: 2025,
									value: eq2025,
									display: formatEuroShort(eq2025, locale),
									exact: formatEuroExact(eq2025, locale),
									markAlt: `2025: ${formatEuroExact(eq2025, locale)}`,
								},
							],
						},
					],
				},
			],
			breakNotes: [],
			hasPlanMarkers: false,
			hasAccountsSeries: true,
			hasGapLabels: false,
		},
		columns: [
			{ key: "capital_reserve", label: locale === "de" ? "Kapitalrücklage" : "Capital reserve" },
			{ key: "equity_total", label: locale === "de" ? "Eigenkapital gesamt" : "Total equity", isTotal: true },
		],
		tableTitle: locale === "de" ? "Eigenkapital" : "Equity",
		tableSummary: locale === "de" ? "Eigenkapital als Tabelle" : "Equity as a table",
		tableRegionLabel:
			locale === "de" ? "Eigenkapitaltabelle Wärmenetz Ostsee GmbH" : "Equity table Wärmenetz Ostsee GmbH",
		tableCaption: locale === "de" ? "Eigenkapital 2024–2025" : "Equity 2024–2025",
		tableRows: [
			{
				year: 2024,
				cells: [
					{
						state: "value",
						formatted: {
							display: formatEuroPlain(1_500_000, locale),
							exact: formatEuroExact(1_500_000, locale),
							unitLabel: "€",
						},
					},
					{
						state: "value",
						formatted: {
							display: formatEuroPlain(eq2024, locale),
							exact: formatEuroExact(eq2024, locale),
							unitLabel: "€",
						},
					},
				],
			},
			{
				year: 2025,
				cells: [
					{
						state: "value",
						formatted: {
							display: formatEuroPlain(1_500_000, locale),
							exact: formatEuroExact(1_500_000, locale),
							unitLabel: "€",
						},
					},
					{
						state: "value",
						formatted: {
							display: formatEuroPlain(eq2025, locale),
							exact: formatEuroExact(eq2025, locale),
							unitLabel: "€",
						},
					},
				],
			},
		],
		sources: [
			{
				sha256: "e".repeat(64),
				label: locale === "de" ? "Jahresabschluss 2025" : "Annual statement 2025",
				href: "/unternehmen/waermenetz-ostsee/daten/2025/",
			},
		],
		csvHref: "data:text/csv;charset=utf-8,year,equity",
		csvFileName: "waermenetz-ostsee-eigenkapital.csv",
		csvLabel: "CSV",
		csvMeta: "UTF-8",
	};
}
