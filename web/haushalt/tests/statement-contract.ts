// Compile-time contract checked by `svelte-check` and `astro check`:
// proves exact bidirectional assignability between the neutral statement
// shapes in `src/lib/statement.ts`, the shared Svelte components' Props,
// the budget adapter (`src/lib/budget-statement.ts`), and the derived budget
// view models (`TrendYearRow`, `PreparedPartsCompare`, `PreparedLevelExplorer`).

import type { ComponentProps } from "svelte";
import type BudgetTable from "../src/components/BudgetTable.svelte";
import type CompareTable from "../src/components/CompareTable.svelte";
import type LevelExplorer from "../src/components/LevelExplorer.svelte";
import type YearsOverviewChart from "../src/components/YearsOverviewChart.svelte";
import type {
	adaptBudgetLevelStatement,
	adaptBudgetUnitStatement,
	adaptBudgetYearsStatement,
} from "../src/lib/budget-statement.ts";
import type { PreparedPartsCompare, TrendYearRow } from "../src/lib/compare.ts";
import type {
	CourseTableRow,
	DebtHistorySection,
	DebtHistoryTableRow,
	StatementCompareTableView,
	StatementCourseView,
	StatementNoticesView,
	StatementPartsView,
	StatementSubject,
	StatementTableView,
	StatementView,
} from "../src/lib/statement.ts";
import type { TopicExplorerModel } from "../src/lib/topics.ts";
import type { PreparedLevelExplorer } from "../src/lib/view-helpers.ts";
import type { buildEnterpriseStatement } from "./helpers/enterprise-statement.ts";

type AssertMutualAssignable<A, B> = [A] extends [B] ? ([B] extends [A] ? true : never) : never;
type AssertExtends<Sub, Super> = [Sub] extends [Super] ? true : never;

export type PartsContract = AssertMutualAssignable<StatementPartsView, ComponentProps<typeof LevelExplorer>>;
export type CourseContract = AssertMutualAssignable<StatementCourseView, ComponentProps<typeof YearsOverviewChart>>;
export type CompareContract = AssertMutualAssignable<StatementCompareTableView, ComponentProps<typeof CompareTable>>;
export type TableContract = AssertMutualAssignable<StatementTableView, ComponentProps<typeof BudgetTable>>;
export type BudgetYearsAdapterContract = AssertMutualAssignable<
	ReturnType<typeof adaptBudgetYearsStatement>,
	StatementView
>;
export type BudgetLevelAdapterContract = AssertMutualAssignable<
	ReturnType<typeof adaptBudgetLevelStatement>,
	StatementView
>;
export type BudgetUnitAdapterContract = AssertMutualAssignable<
	ReturnType<typeof adaptBudgetUnitStatement>,
	StatementView
>;
export type EnterpriseAdapterContract = AssertMutualAssignable<
	ReturnType<typeof buildEnterpriseStatement>,
	StatementView
>;
export type TrendRowExtendsCourseRow = AssertExtends<TrendYearRow, CourseTableRow>;
export type PartsCompareExtendsStatementCompare = AssertExtends<
	PreparedPartsCompare,
	Omit<StatementCompareTableView, "supplementTag">
>;
export type LevelExplorerExtendsStatementParts = AssertExtends<PreparedLevelExplorer, StatementPartsView>;
export type TopicExplorerExtendsStatementParts = AssertExtends<TopicExplorerModel, StatementPartsView>;
export type NoDuplicateTableField = "table" extends keyof StatementView ? never : true;
export type NoUnreadSubjectKindField = "kind" extends keyof StatementSubject ? never : true;
export type NoUnusedCorrectionLinesField = "correctionLines" extends keyof StatementNoticesView ? never : true;
export type NoUnusedMovedRefilesField = "movedRefiles" extends keyof StatementNoticesView ? never : true;
// `Extract` keeps every name that is present, so one of the two alone is enough to fail.
export type NoMunicipalDebtColumnNames = [
	Extract<keyof DebtHistorySection, "colWegweiserLabel" | "colStatPerResLabel">,
] extends [never]
	? true
	: never;
export type NoMunicipalDebtRowNames = [
	Extract<keyof DebtHistoryTableRow, "wegweiserPerResident" | "statOfficePerResident">,
] extends [never]
	? true
	: never;

export const _statementContracts: [
	PartsContract,
	CourseContract,
	CompareContract,
	TableContract,
	BudgetYearsAdapterContract,
	BudgetLevelAdapterContract,
	BudgetUnitAdapterContract,
	EnterpriseAdapterContract,
	TrendRowExtendsCourseRow,
	PartsCompareExtendsStatementCompare,
	LevelExplorerExtendsStatementParts,
	TopicExplorerExtendsStatementParts,
	NoDuplicateTableField,
	NoUnreadSubjectKindField,
	NoUnusedCorrectionLinesField,
	NoUnusedMovedRefilesField,
	NoMunicipalDebtColumnNames,
	NoMunicipalDebtRowNames,
] = [true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true, true];
