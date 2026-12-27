// Compile-time contract checked by `svelte-check` and `astro check`:
// proves exact bidirectional assignability between the neutral statement
// shapes in `src/lib/statement.ts`, the shared Svelte components' Props, and
// the budget adapter `buildBudgetStatementView`.

import type { ComponentProps } from "svelte";
import type BudgetTable from "../src/components/BudgetTable.svelte";
import type CompareTable from "../src/components/CompareTable.svelte";
import type LevelExplorer from "../src/components/LevelExplorer.svelte";
import type YearsOverviewChart from "../src/components/YearsOverviewChart.svelte";
import type {
	StatementCompareTableView,
	StatementCourseView,
	StatementPartsView,
	StatementSubject,
	StatementTableView,
	StatementView,
} from "../src/lib/statement.ts";
import type { buildBudgetStatementView } from "../src/lib/view-helpers.ts";
import type { buildEnterpriseStatement } from "./helpers/enterprise-statement.ts";

type AssertMutualAssignable<A, B> = [A] extends [B] ? ([B] extends [A] ? true : never) : never;

export type PartsContract = AssertMutualAssignable<StatementPartsView, ComponentProps<typeof LevelExplorer>>;
export type CourseContract = AssertMutualAssignable<StatementCourseView, ComponentProps<typeof YearsOverviewChart>>;
export type CompareContract = AssertMutualAssignable<StatementCompareTableView, ComponentProps<typeof CompareTable>>;
export type TableContract = AssertMutualAssignable<StatementTableView, ComponentProps<typeof BudgetTable>>;
export type BudgetAdapterContract = AssertMutualAssignable<ReturnType<typeof buildBudgetStatementView>, StatementView>;
export type EnterpriseAdapterContract = AssertMutualAssignable<
	ReturnType<typeof buildEnterpriseStatement>,
	StatementView
>;
export type NoDuplicateTableField = "table" extends keyof StatementView ? never : true;
export type NoUnreadSubjectKindField = "kind" extends keyof StatementSubject ? never : true;

export const _statementContracts: [
	PartsContract,
	CourseContract,
	CompareContract,
	TableContract,
	BudgetAdapterContract,
	EnterpriseAdapterContract,
	NoDuplicateTableField,
	NoUnreadSubjectKindField,
] = [true, true, true, true, true, true, true, true];
