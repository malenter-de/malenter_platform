import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import test from "node:test";
import { fileURLToPath } from "node:url";

import { getAccounts, getLens, getUnit, listDocuments } from "../src/lib/api/index.ts";
import { prepareAccountsExplainProps } from "../src/lib/explain-props.ts";
import { isOtherIncomeKind, sortIncomeKinds } from "../src/lib/flow.ts";
import { astroBin } from "./helpers/build.mjs";
import { enrichAccountsPayload } from "./helpers/row-meta.mjs";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(__dirname, "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const accountsFixtureApiRoot = path.join(pkgRoot, "tests/fixture-accounts/api");
const popFixtureApiRoot = path.join(pkgRoot, "tests/fixture/population/api");
const fsFixtureApiRoot = path.join(pkgRoot, "tests/fixture/finanzstatistik/api");

async function makeTempDir(prefix) {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	return mkdtemp(path.join(astroCache, prefix));
}

test("hh-arch-blocks: old frozen release without row block fails client reads and Astro portal build loudly", async () => {
	const tmpBase = await makeTempDir("test-missing-block-");
	const apiCopy = path.join(tmpBase, "api");
	const distDir = path.join(tmpBase, "dist");
	const prevDir = process.env.HAUSHALT_API_DIR;

	try {
		await cp(fixtureApiRoot, apiCopy, { recursive: true });

		// 1. Strip `block` from one lens kind in 2026 task.json.
		const taskPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/lenses/task.json");
		const taskJson = JSON.parse(await readFile(taskPath, "utf8"));
		delete taskJson.nodes[0].kinds[0].block;
		await writeFile(taskPath, JSON.stringify(taskJson, null, 2), "utf8");

		process.env.HAUSHALT_API_DIR = apiCopy;
		await assert.rejects(
			() => getLens("999990000000", 2026, "task"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
			"getLens must fail with a clear release-and-freeze-again message when block is missing",
		);

		// 2. Real Astro build against the old release must fail loudly with the same instruction.
		const res = spawnSync(astroBin, ["build", "--outDir", distDir], {
			cwd: pkgRoot,
			encoding: "utf8",
			env: {
				...process.env,
				ASTRO_TELEMETRY_DISABLED: "1",
				HAUSHALT_API_DIR: apiCopy,
				HAUSHALT_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
				BEVOELKERUNG_API_DIR: popFixtureApiRoot,
				FINANZSTATISTIK_API_DIR: fsFixtureApiRoot,
			},
		});
		assert.notEqual(res.status, 0, "Astro build must fail on an old frozen release lacking row block metadata");
		const output = `${res.stdout}\n${res.stderr}`;
		assert.match(
			output,
			/haushalt release.*haushalt freeze/i,
			`Astro build error must tell the operator to release and freeze again, got:\n${output}`,
		);

		// 3. Unit table line lacking `block` also fails getUnit loudly.
		const unitPath = path.join(apiCopy, "v1/budget/999990000000/plans/2026/units/produktbudget-11101.json");
		const unitJson = JSON.parse(await readFile(unitPath, "utf8"));
		delete unitJson.tables[0].lines[0].block;
		await writeFile(unitPath, JSON.stringify(unitJson, null, 2), "utf8");
		await assert.rejects(
			() => getUnit("999990000000", 2026, "produktbudget-11101"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);

		// 4. Amend correction lacking `block` fails listDocuments loudly.
		const docsPath = path.join(apiCopy, "v1/budget/999990000000/documents.json");
		const docsJson = JSON.parse(await readFile(docsPath, "utf8"));
		docsJson.documents[0].corrections = [
			{
				kind: "amend",
				unit: {
					slug: "produktbudget-11101",
					level: "Produktbudget",
					key: "11101",
					name: "Verwaltung",
					code: "1.1.1.01",
					is_whole_budget: false,
				},
				statement: "result",
				part: 1,
				page: 10,
				row: 11,
				item: null,
				label: "Personalaufwendungen",
				column: 1,
				column_kind: "plan",
				fiscal_year: 2026,
				printed_eur: 1000,
				corrected_eur: 2000,
				printed_unit: null,
				note: "Korrektur",
				note_en: "Correction",
			},
		];
		await writeFile(docsPath, JSON.stringify(docsJson, null, 2), "utf8");
		await assert.rejects(
			() => listDocuments("999990000000"),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);

		// 5. Annual accounts kind lacking `block` fails getAccounts loudly.
		const accCopy = path.join(tmpBase, "acc-api");
		await cp(accountsFixtureApiRoot, accCopy, { recursive: true });
		const accPath = path.join(accCopy, "v1/budget/999990000000/accounts/2025.json");
		const accJson = JSON.parse(await readFile(accPath, "utf8"));
		delete accJson.result[0].block;
		await writeFile(accPath, JSON.stringify(accJson, null, 2), "utf8");
		process.env.HAUSHALT_API_DIR = accCopy;
		await assert.rejects(
			() => getAccounts("999990000000", 2025),
			/Missing or invalid row block[\s\S]*haushalt release[\s\S]*haushalt freeze/i,
		);
	} finally {
		if (prevDir === undefined) delete process.env.HAUSHALT_API_DIR;
		else process.env.HAUSHALT_API_DIR = prevDir;
		await rm(tmpBase, { recursive: true, force: true });
	}
});

test("hh-arch-blocks: prepareAccountsExplainProps reads financial rows 19/20 directly from block without renumbering", () => {
	const accounts = enrichAccountsPayload({
		release: { label: "2026-01-15.1", released_at: "2026-01-15T10:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterdorf" },
		fiscal_year: 2025,
		document: {
			kind: "annual_accounts",
			plan_year: 2025,
			sha256: "a".repeat(64),
			official_url: "https://example.invalid/ja2025.pdf",
			fetched_at: "2026-01-10T00:00:00Z",
			title: "Jahresabschluss 2025",
			publisher: "Musterdorf",
			held_back: 0,
		},
		columns: [
			{ column: 1, kind: "result", role: "actual", fiscal_year: 2024 },
			{ column: 2, kind: "result", role: "actual", fiscal_year: 2025 },
		],
		result: [
			{ row: 1, label: "Steuern", sign: 1, feeds: 10, amounts: [1_000_000, 1_100_000], items: [] },
			{ row: 11, label: "Personalaufwendungen", sign: -1, feeds: 17, amounts: [900_000, 950_000], items: [] },
			{ row: 19, label: "Finanzerträge", sign: 1, feeds: 21, amounts: [20_000, 30_000], items: [] },
			{ row: 20, label: "Zinsen und ähnliche Aufwendungen", sign: -1, feeds: 21, amounts: [80_000, 70_000], items: [] },
		],
		financial: [],
	});
	const summary = {
		sha256: "a".repeat(64),
		totals: { fiscal_year: 2025, role: "actual", income: 1_100_000, expenses: 950_000, result: 110_000 },
		updated_plan: null,
		financial: null,
	};

	const propsDe = prepareAccountsExplainProps(accounts, summary, "de");
	assert.ok(propsDe, "prepareAccountsExplainProps must succeed");
	const finRow = propsDe.bridge.rows.find((r) => r.kind === "financial_result");
	assert.ok(finRow, "financial_result bridge row must be present");
	assert.equal(finRow.amount.exact, "−40.000\u00a0€");
	assert.equal(finRow.subRows?.length, 2);
	assert.equal(finRow.subRows?.[0]?.amount.exact, "+30.000\u00a0€");
	assert.equal(finRow.subRows?.[1]?.amount.exact, "−70.000\u00a0€");
});

test("hh-arch-blocks: isOtherIncomeKind relies strictly on block and slug_en, ignoring printed label wording", () => {
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-income" }), true);
	// Arbitrary printed label still matches when API says block=ordinary_income & slug_en=other-income:
	const sorted = sortIncomeKinds([
		{ row: 1, label: "Steuern", block: "ordinary_income", slug_en: "taxes", amount: 5_000_000 },
		{ row: 6, label: "Kostenerstattungen", block: "ordinary_income", slug_en: "reimbursements", amount: 100_000 },
		{ row: 99, label: "Unbekannte Überschrift", block: "ordinary_income", slug_en: "other-income", amount: 500_000 },
	]);
	assert.deepEqual(
		sorted.map((i) => i.row),
		[1, 6, 99],
	);
	// Printed wording alone without block+slug_en does NOT trigger regex matching:
	assert.equal(isOtherIncomeKind({ block: "ordinary_income", slug_en: "other-transfers" }), false);
	assert.equal(isOtherIncomeKind({ block: "ordinary_expenses", slug_en: "other-income" }), false);
});
