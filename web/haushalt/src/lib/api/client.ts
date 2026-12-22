// Data client for the read API's frozen answers.
// This is the only module in the package that knows where API answers come from:
// it reads JSON files under HAUSHALT_API_DIR at each operation's path + ".json".

import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import type { components, operations } from "./schema";

export type AccountsChecks = components["schemas"]["AccountsChecks"];
export type AccountsSummary = components["schemas"]["AccountsSummary"];
export type AnnualAccounts = operations["getAccounts"]["responses"]["200"]["content"]["application/json"];
export type Area = components["schemas"]["Area"];
export type Budget = operations["getBudget"]["responses"]["200"]["content"]["application/json"];
export type BudgetList = operations["listBudgets"]["responses"]["200"]["content"]["application/json"];
export type Check = components["schemas"]["Check"];
export type Column = components["schemas"]["Column"];
export type Correction = components["schemas"]["Correction"];
export type Document = components["schemas"]["Document"];
export type DocumentList = operations["listDocuments"]["responses"]["200"]["content"]["application/json"];
export type FinancialFigures = components["schemas"]["FinancialFigures"];
export type FiscalYear = components["schemas"]["FiscalYear"];
export type HeldBackTable = components["schemas"]["HeldBackTable"];
export type Kind = components["schemas"]["Kind"];
export type KindFigures = components["schemas"]["KindFigures"];
export type LensId = components["schemas"]["LensId"];
export type LensTree = operations["getLens"]["responses"]["200"]["content"]["application/json"];
export type Line = components["schemas"]["Line"];
export type Node = components["schemas"]["Node"];
export type NodeKind = components["schemas"]["NodeKind"];
export type NodeRef = components["schemas"]["NodeRef"];
export type Plan = operations["getPlan"]["responses"]["200"]["content"]["application/json"];
export type PlanComparisonCheck = components["schemas"]["PlanComparisonCheck"];
export type PlanSummary = components["schemas"]["PlanSummary"];
export type PreviousYearCheck = components["schemas"]["PreviousYearCheck"];
export type Release = components["schemas"]["Release"];
export type ReplacedAmount = components["schemas"]["ReplacedAmount"];
export type ReplacedFinancialFigures = components["schemas"]["ReplacedFinancialFigures"];
export type ReplacedResultFigures = components["schemas"]["ReplacedResultFigures"];
export type ResultFigures = components["schemas"]["ResultFigures"];
export type Role = components["schemas"]["Role"];
export type SeriesBreak = components["schemas"]["SeriesBreak"];
export type Statement = components["schemas"]["Statement"];
export type SupplementRef = components["schemas"]["SupplementRef"];
export type Table = components["schemas"]["Table"];
export type TaxOverview = operations["getTaxOverview"]["responses"]["200"]["content"]["application/json"];
export type TaxOverviewCorrection = components["schemas"]["TaxOverviewCorrection"];
export type TaxOverviewLine = components["schemas"]["TaxOverviewLine"];
export type TaxOverviewObservation = components["schemas"]["TaxOverviewObservation"];
export type TaxOverviewYearValue = components["schemas"]["TaxOverviewYearValue"];
export type UnitDetail = operations["getUnit"]["responses"]["200"]["content"]["application/json"];
export type UnitRef = components["schemas"]["UnitRef"];
export type YearSource = components["schemas"]["YearSource"];

export interface SelectedMunicipality {
	release: Release;
	area: Area;
	plan_years: number[];
}

const ARS_PATTERN = /^[0-9]{12}$/;
const SLUG_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;
const ALLOWED_LENSES: ReadonlySet<string> = new Set<LensId>(["task", "department"]);

/** Resolve the active frozen-API directory from HAUSHALT_API_DIR. */
export function resolveApiDir(): string {
	const raw = process.env.HAUSHALT_API_DIR;
	if (!raw || raw.trim() === "") {
		throw new Error(
			"Environment variable HAUSHALT_API_DIR is not set; point it at the directory of frozen API answers.",
		);
	}
	return path.resolve(raw.trim());
}

function assertArs(ars: string): void {
	if (!ARS_PATTERN.test(ars)) {
		throw new Error(`Invalid ARS "${ars}": expected a 12-digit regional key.`);
	}
}

function assertPlanYear(planYear: number): void {
	if (!Number.isInteger(planYear) || planYear < 1900 || planYear > 9999) {
		throw new Error(`Invalid plan_year "${String(planYear)}": expected an integer budget year.`);
	}
}

function assertLens(lens: LensId): void {
	if (!ALLOWED_LENSES.has(lens)) {
		throw new Error(`Invalid lens "${String(lens)}": allowed values are task, department.`);
	}
}

function assertSlug(slug: string): void {
	if (!SLUG_PATTERN.test(slug)) {
		throw new Error(`Invalid unit slug "${slug}": expected lowercase alphanumeric segments separated by hyphens.`);
	}
}

async function readFrozenJson<T>(operationPath: string): Promise<T> {
	const apiDir = resolveApiDir();
	const relativeFile = `${operationPath.replace(/^\/+/, "")}.json`;
	const filePath = path.join(apiDir, relativeFile);
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	try {
		return JSON.parse(content) as T;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
}

/** List every municipality with a released budget and its plan years. */
export async function listBudgets(): Promise<BudgetList> {
	return readFrozenJson<BudgetList>("/v1/budget");
}

function formatAvailableMunicipalities(budgetList: BudgetList): string {
	return budgetList.budgets.map((entry) => `${entry.area.ars} (${entry.area.name})`).join(", ");
}

/**
 * Resolve the single municipality this build renders.
 * Reads optional HAUSHALT_ARS: when set, selects that municipality or fails
 * listing all available ones; when unset, succeeds only if the release holds
 * exactly one municipality and otherwise fails listing all available ones.
 */
export async function resolveMunicipality(): Promise<SelectedMunicipality> {
	const budgetList = await listBudgets();
	if (budgetList.budgets.length === 0) {
		throw new Error("Release contains no municipalities in /v1/budget.");
	}

	const rawArs = process.env.HAUSHALT_ARS?.trim();
	if (rawArs) {
		const match = budgetList.budgets.find((entry) => entry.area.ars === rawArs);
		if (!match) {
			throw new Error(
				`HAUSHALT_ARS="${rawArs}" is not in this release. Available municipalities: ${formatAvailableMunicipalities(budgetList)}.`,
			);
		}
		return {
			release: budgetList.release,
			area: match.area,
			plan_years: match.plan_years,
		};
	}

	if (budgetList.budgets.length > 1) {
		throw new Error(
			`Release holds ${budgetList.budgets.length} municipalities; set HAUSHALT_ARS to choose one. Available municipalities: ${formatAvailableMunicipalities(budgetList)}.`,
		);
	}

	const only = budgetList.budgets[0];
	return {
		release: budgetList.release,
		area: only.area,
		plan_years: only.plan_years,
	};
}

/** Read one municipality's released plans, newest first. */
export async function getBudget(ars: string): Promise<Budget> {
	assertArs(ars);
	return readFrozenJson<Budget>(`/v1/budget/${ars}`);
}

/** List the official documents for a municipality, newest plan first. */
export async function listDocuments(ars: string): Promise<DocumentList> {
	assertArs(ars);
	return readFrozenJson<DocumentList>(`/v1/budget/${ars}/documents`);
}

/**
 * Read the municipality's preliminary-report tax overview (§ 6 Abs. 1 Nr. 1 GemHVO),
 * returning null when the release predates `tax-overview.json`.
 */
export async function getTaxOverview(ars: string): Promise<TaxOverview | null> {
	assertArs(ars);
	const apiDir = resolveApiDir();
	const filePath = path.join(apiDir, "v1", "budget", ars, "tax-overview.json");
	let content: string;
	try {
		content = await readFile(filePath, "utf8");
	} catch (error) {
		if ((error as NodeJS.ErrnoException | null)?.code === "ENOENT") {
			return null;
		}
		throw new Error(`Failed to read frozen API answer at "${filePath}" (HAUSHALT_API_DIR="${apiDir}").`, {
			cause: error,
		});
	}
	try {
		return JSON.parse(content) as TaxOverview;
	} catch (error) {
		throw new Error(`Invalid JSON in frozen API answer at "${filePath}".`, { cause: error });
	}
}

/** Read one fiscal year's released annual accounts, its statements by kind and cross-document checks. */
export async function getAccounts(ars: string, fiscalYear: number): Promise<AnnualAccounts> {
	assertArs(ars);
	assertPlanYear(fiscalYear);
	return readFrozenJson<AnnualAccounts>(`/v1/budget/${ars}/accounts/${fiscalYear}`);
}

/** Read one budget plan with its columns, totals and lenses. */
export async function getPlan(ars: string, planYear: number): Promise<Plan> {
	assertArs(ars);
	assertPlanYear(planYear);
	return readFrozenJson<Plan>(`/v1/budget/${ars}/plans/${planYear}`);
}

/** Read one budget plan as first decided, before any supplementary budget (`x-frozen: when-supplemented`). */
export async function getOriginalPlan(ars: string, planYear: number): Promise<Plan> {
	assertArs(ars);
	assertPlanYear(planYear);
	return readFrozenJson<Plan>(`/v1/budget/${ars}/plans/${planYear}/original`);
}

/** Read a plan's node tree under one lens (`task` or `department`). */
export async function getLens(ars: string, planYear: number, lens: LensId): Promise<LensTree> {
	assertArs(ars);
	assertPlanYear(planYear);
	assertLens(lens);
	return readFrozenJson<LensTree>(`/v1/budget/${ars}/plans/${planYear}/lenses/${lens}`);
}

/** Read a plan's node tree as first decided, before any supplementary budget (`x-frozen: when-supplemented`). */
export async function getOriginalLens(ars: string, planYear: number, lens: LensId): Promise<LensTree> {
	assertArs(ars);
	assertPlanYear(planYear);
	assertLens(lens);
	return readFrozenJson<LensTree>(`/v1/budget/${ars}/plans/${planYear}/original/lenses/${lens}`);
}

/** Read one budget unit with its trails, children and line-by-line tables. */
export async function getUnit(ars: string, planYear: number, slug: string): Promise<UnitDetail> {
	assertArs(ars);
	assertPlanYear(planYear);
	assertSlug(slug);
	return readFrozenJson<UnitDetail>(`/v1/budget/${ars}/plans/${planYear}/units/${slug}`);
}

/** Return a mtime+size fingerprint for a plan's frozen JSON files, or null if any cannot be stat'd. */
export async function fingerprintPlanFiles(
	ars: string,
	planYear: number,
	lenses: readonly LensId[] = [],
): Promise<string | null> {
	assertArs(ars);
	assertPlanYear(planYear);
	const apiDir = resolveApiDir();
	const relPaths = [
		`v1/budget/${ars}/plans/${planYear}.json`,
		...lenses.map((lens) => `v1/budget/${ars}/plans/${planYear}/lenses/${lens}.json`),
	];
	const parts: string[] = [];
	for (const rel of relPaths) {
		try {
			const info = await stat(path.join(apiDir, rel));
			parts.push(`${info.mtimeMs}:${info.size}`);
		} catch {
			return null;
		}
	}
	return parts.join("|");
}

export interface ReleaseManifestFile {
	path: string;
	bytes?: number;
	sha256?: string;
}

export interface ReleaseManifestAssigned {
	plan_year: number;
	unit: {
		slug: string;
		level: string;
		key: string | null;
		name: string;
	};
	code: string;
	reason: string;
}

export interface ReleaseManifest {
	files: ReleaseManifestFile[];
	assigned?: ReleaseManifestAssigned[];
}

let cachedManifestKey: string | null = null;
let cachedManifestValue: ReleaseManifest | null = null;

/**
 * Read `manifest.json` from the release directory beside HAUSHALT_API_DIR when
 * present, returning null for bare API-only fixtures that carry no manifest.
 */
export async function readReleaseManifest(): Promise<ReleaseManifest | null> {
	const apiDir = resolveApiDir();
	const manifestPath = path.join(path.dirname(apiDir), "manifest.json");
	let info: { mtimeMs: number; size: number };
	try {
		info = await stat(manifestPath);
	} catch {
		return null;
	}
	const cacheKey = `${manifestPath}|${info.mtimeMs}|${info.size}`;
	if (cachedManifestKey === cacheKey) {
		return cachedManifestValue;
	}
	let raw: string;
	try {
		raw = await readFile(manifestPath, "utf8");
	} catch {
		return null;
	}
	let parsed: unknown;
	try {
		parsed = JSON.parse(raw);
	} catch {
		return null;
	}
	if (typeof parsed !== "object" || parsed === null || !Array.isArray((parsed as { files?: unknown }).files)) {
		return null;
	}
	const files: ReleaseManifestFile[] = [];
	for (const entry of (parsed as { files: unknown[] }).files) {
		if (typeof entry === "object" && entry !== null && typeof (entry as { path?: unknown }).path === "string") {
			const item = entry as { path: string; bytes?: unknown; sha256?: unknown };
			files.push({
				path: item.path,
				bytes: typeof item.bytes === "number" ? item.bytes : undefined,
				sha256: typeof item.sha256 === "string" ? item.sha256 : undefined,
			});
		}
	}
	const assigned: ReleaseManifestAssigned[] = [];
	const rawAssigned = (parsed as { assigned?: unknown }).assigned;
	if (Array.isArray(rawAssigned)) {
		for (const entry of rawAssigned) {
			if (typeof entry !== "object" || entry === null) continue;
			const item = entry as {
				plan_year?: unknown;
				unit?: unknown;
				code?: unknown;
				reason?: unknown;
			};
			if (
				typeof item.plan_year !== "number" ||
				typeof item.code !== "string" ||
				typeof item.reason !== "string" ||
				typeof item.unit !== "object" ||
				item.unit === null
			) {
				continue;
			}
			const unit = item.unit as { slug?: unknown; level?: unknown; key?: unknown; name?: unknown };
			if (typeof unit.slug !== "string" || typeof unit.level !== "string" || typeof unit.name !== "string") {
				continue;
			}
			assigned.push({
				plan_year: item.plan_year,
				unit: {
					slug: unit.slug,
					level: unit.level,
					key: typeof unit.key === "string" ? unit.key : null,
					name: unit.name,
				},
				code: item.code,
				reason: item.reason,
			});
		}
	}
	const result: ReleaseManifest = { files, assigned };
	cachedManifestKey = cacheKey;
	cachedManifestValue = result;
	return result;
}

/**
 * Return the reviewed product-framework assignment entry from `manifest.json`
 * when a unit's code was assigned by the release rather than printed in the
 * original plan, or null when the plan printed the code (or no assignment exists).
 */
export async function getAssignedCodeForUnit(planYear: number, slug: string): Promise<ReleaseManifestAssigned | null> {
	const manifest = await readReleaseManifest();
	if (!manifest?.assigned || manifest.assigned.length === 0) return null;
	return manifest.assigned.find((entry) => entry.plan_year === planYear && entry.unit.slug === slug) ?? null;
}

const RELEASE_FILE_ORDER = [
	"amounts.csv",
	"amounts.parquet",
	"units.csv",
	"documents.csv",
	"tax_overview.csv",
	"datapackage.json",
	"manifest.json",
	"LICENSE.txt",
];

/**
 * Return the ordered list of top-level files deployed for this release.
 * Reads `manifest.json` beside HAUSHALT_API_DIR and never invents file names
 * when no manifest is present.
 */
export async function getReleaseFileList(): Promise<string[]> {
	const manifest = await readReleaseManifest();
	if (!manifest) return [];
	return [...new Set([...manifest.files.map((f) => f.path).filter((p) => !p.includes("/")), "manifest.json"])].sort(
		(a, b) => {
			const ia = RELEASE_FILE_ORDER.indexOf(a);
			const ib = RELEASE_FILE_ORDER.indexOf(b);
			if (ia !== -1 && ib !== -1) return ia - ib;
			if (ia !== -1) return -1;
			if (ib !== -1) return 1;
			return a.localeCompare(b);
		},
	);
}

export type OpenApiDataset = "haushalt" | "bevoelkerung" | "finanzstatistik";

/** Read a single-source OpenAPI specification from `spec/api/<dataset>.openapi.yaml`. */
export async function readOpenApiSpec(dataset: OpenApiDataset = "haushalt"): Promise<string> {
	const relPath = `spec/api/${dataset}.openapi.yaml`;
	let dir = process.cwd();
	for (let depth = 0; depth < 6; depth++) {
		const candidate = path.join(dir, relPath);
		try {
			return await readFile(candidate, "utf8");
		} catch {
			const parent = path.dirname(dir);
			if (parent === dir) break;
			dir = parent;
		}
	}
	throw new Error(`Could not locate ${relPath} above current working directory.`);
}
