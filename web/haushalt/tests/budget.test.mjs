// Unit tests for bilingual route builders, budget tree indexing, 7+"other"
// segment grouping, outer-ring context arcs, lens-switch target resolution,
// and RFC 4180 CSV table serialization.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	datasetFileRoute,
	glossaryAnchor,
	lensAlternates,
	lensRoute,
	tableCsvDataHref,
	tableCsvFileName,
	unitAlternates,
	unitRoute,
	yearAlternates,
	yearRoute,
} from "../src/i18n/routes.ts";
import {
	computeOuterRingContext,
	computeSparklineGeometry,
	getBranchNodes,
	getNavigableYears,
	getTrail,
	groupLevelChildren,
	indexLensTree,
	resolveLensSwitchHref,
	resolveLensTarget,
	resolveUnitTarget,
	resolveYearContext,
	selectStartYear,
	selectTargetYearView,
	serializeTableCsv,
} from "../src/lib/budget.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureRoot = path.join(pkgRoot, "tests/fixture/api/v1/budget/999990000000/plans/2026");

async function loadJson(rel) {
	return JSON.parse(await readFile(path.join(fixtureRoot, rel), "utf8"));
}

test("route builders emit plain German paths and /en/ English paths for default and plan views", () => {
	assert.equal(yearRoute("de", 2025), "/2025/");
	assert.equal(yearRoute("en", 2025), "/en/2025/");
	assert.equal(yearRoute("de", 2024, "plan"), "/2024/plan/");
	assert.equal(yearRoute("en", 2024, "plan"), "/en/2024/plan/");
	assert.deepEqual(yearAlternates(2025), { de: "/2025/", en: "/en/2025/" });
	assert.deepEqual(yearAlternates(2024, "plan"), { de: "/2024/plan/", en: "/en/2024/plan/" });
	assert.equal(datasetFileRoute("2026-01-15.1", "amounts.csv"), "/daten/2026-01-15.1/amounts.csv");
	assert.equal(lensRoute("de", 2026, "task"), "/2026/");
	assert.equal(lensRoute("en", 2026, "task"), "/en/2026/");
	assert.equal(lensRoute("de", 2026, "task", "root"), "/2026/");
	assert.equal(lensRoute("de", 2024, "task", undefined, "plan"), "/2024/plan/");
	assert.equal(lensRoute("en", 2024, "task", "root", "plan"), "/en/2024/plan/");
	assert.equal(lensRoute("de", 2026, "task", "area-1"), "/2026/aufgabe/area-1/");
	assert.equal(lensRoute("de", 2024, "task", "area-1", "plan"), "/2024/plan/aufgabe/area-1/");
	assert.equal(lensRoute("en", 2026, "department", "unit-1"), "/en/2026/department/unit-1/");
	assert.equal(lensRoute("en", 2024, "department", "unit-1", "plan"), "/en/2024/plan/department/unit-1/");
	assert.deepEqual(lensAlternates(2026, "department"), {
		de: "/2026/amt/",
		en: "/en/2026/department/",
	});
	assert.equal(unitRoute("de", 2026, "produktbudget-11101"), "/2026/einheit/produktbudget-11101/");
	assert.equal(unitRoute("en", 2026, "produktbudget-11101"), "/en/2026/unit/produktbudget-11101/");
	assert.equal(unitRoute("de", 2024, "produktbudget-11101", "plan"), "/2024/plan/einheit/produktbudget-11101/");
	assert.equal(unitRoute("en", 2024, "produktbudget-11101", "plan"), "/en/2024/plan/unit/produktbudget-11101/");
	assert.deepEqual(unitAlternates(2026, "produktbudget-11101"), {
		de: "/2026/einheit/produktbudget-11101/",
		en: "/en/2026/unit/produktbudget-11101/",
	});
	assert.equal(tableCsvFileName(2026, "produktbudget-11101", "result", 1), "2026-produktbudget-11101-result-1.csv");
	assert.equal(
		decodeURIComponent(tableCsvDataHref('Zeile,"Erträge, gesamt"\n1,5').split(",").slice(1).join(",")),
		'Zeile,"Erträge, gesamt"\n1,5',
	);
	assert.ok(tableCsvDataHref("a").startsWith("data:text/csv;charset=utf-8,"));
	assert.equal(glossaryAnchor("de", "ergebnisplan"), "/glossar/#ergebnisplan");
	assert.equal(glossaryAnchor("en", "ergebnisplan"), "/en/glossary/#ergebnisplan");
});

test("groupLevelChildren keeps all rows and combines children past 7 into one Other segment", async () => {
	const taskTree = await loadJson("lenses/task.json");
	const index = indexLensTree(taskTree);
	const col2026 = { fiscalYear: 2026, role: "plan" };

	// Root has 3 children -> 3 rows, 3 individual segments.
	const rootChildren = index.childrenByParent.get("root") ?? [];
	const rootGrouped = groupLevelChildren(rootChildren, index, "de", 2026, "task", "Übrige", col2026);
	assert.equal(rootGrouped.rows.length, 3);
	assert.equal(rootGrouped.segments.length, 3);
	assert.equal(
		rootGrouped.segments.some((s) => s.isOther),
		false,
	);
	assert.equal(rootGrouped.rows[0].href, "/2026/aufgabe/area-2/#bild");

	// group-2-1 has 9 children -> 9 rows, 7 individual segments + 1 "Übrige" segment.
	const groupChildren = index.childrenByParent.get("group-2-1") ?? [];
	const grouped = groupLevelChildren(groupChildren, index, "de", 2026, "task", "Übrige", col2026);
	assert.equal(grouped.rows.length, 9);
	assert.equal(grouped.segments.length, 8);
	assert.equal(grouped.segments[7].isOther, true);
	assert.equal(grouped.segments[7].label, "Übrige");
	assert.equal(grouped.segments[7].colorSlot, "other");
	assert.equal(grouped.segments[7].expenses, 400_000);
	// group-2-1 sits under area-2 (code "2"): individual segments and rows 0..6 inherit slot "2" with cycling shade steps 1..5.
	for (let i = 0; i < 7; i++) {
		assert.equal(grouped.segments[i].colorSlot, "2", `segment ${i} under area-2 must inherit slot "2"`);
		assert.equal(grouped.rows[i].colorSlot, "2", `row ${i} under area-2 must inherit slot "2"`);
		assert.equal(grouped.segments[i].colorShade, (i % 5) + 1, `segment ${i} must use shade ${(i % 5) + 1}`);
		assert.equal(grouped.rows[i].colorShade, (i % 5) + 1, `row ${i} must use shade ${(i % 5) + 1}`);
	}
	assert.equal(grouped.rows[7].colorSlot, "other");
	assert.equal(grouped.rows[7].colorShade, undefined);
	assert.equal(grouped.rows[8].colorSlot, "other");
	assert.equal(grouped.rows[8].colorShade, undefined);
	assert.equal(grouped.otherCount, 2);
	assert.equal(grouped.rows[8].href, "/2026/einheit/produktbudget-21109/#bild");
	assert.equal(grouped.segments[7].href, "#rest");

	const totalShare = grouped.segments.reduce((sum, seg) => sum + seg.share, 0);
	assert.ok(Math.abs(totalShare - 1) < 1e-9);
});

test("resolveLensSwitchHref keeps units on the same unit and falls back to the other lens root", async () => {
	const taskIndex = indexLensTree(await loadJson("lenses/task.json"));
	const deptIndex = indexLensTree(await loadJson("lenses/department.json"));

	// Non-unit area switches to the other lens root.
	const area1 = taskIndex.byId.get("area-1");
	assert.equal(resolveLensSwitchHref(area1, "department", deptIndex, "de", 2026), "/2026/amt/");
	assert.equal(resolveLensSwitchHref(area1, "department", deptIndex, "en", 2026), "/en/2026/department/");

	// Branch unit in task switches to the same branch unit in department.
	const branchUnit = taskIndex.byId.get("unit-produktbudget-11201");
	assert.equal(
		resolveLensSwitchHref(branchUnit, "department", deptIndex, "de", 2026),
		"/2026/amt/unit-produktbudget-11201/",
	);

	// Leaf unit switches to its unit detail page.
	const leafUnit = taskIndex.byId.get("unit-produktbudget-11101");
	assert.equal(
		resolveLensSwitchHref(leafUnit, "department", deptIndex, "en", 2026),
		"/en/2026/unit/produktbudget-11101/",
	);
});

test("selectTargetYearView, resolveLensTarget and resolveUnitTarget follow rule 3 resolution order", async () => {
	const budget = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/budget/999990000000.json"), "utf8"),
	);
	const byYear = new Map(budget.years.map((y) => [y.fiscal_year, y]));
	// From a /plan/ page of a year with both views (stayInPlanView=true): keep /plan/ for years with both views, else default.
	assert.equal(selectTargetYearView(true, byYear.get(2024)).view, "plan");
	assert.equal(selectTargetYearView(true, byYear.get(2023)).view, "default");
	assert.equal(selectTargetYearView(true, byYear.get(2025)).view, "default");
	// From any default page (including plan-only 2026) or neutral page (stayInPlanView=false): always target.best ("default").
	assert.equal(selectTargetYearView(false, byYear.get(2024)).view, "default");
	assert.equal(selectTargetYearView(false, byYear.get(2023)).view, "default");
	assert.equal(selectTargetYearView(false, byYear.get(2025)).view, "default");

	const task2026 = indexLensTree(await loadJson("lenses/task.json"));
	const task2025 = indexLensTree(
		JSON.parse(
			await readFile(
				path.join(pkgRoot, "tests/fixture/api/v1/budget/999990000000/plans/2025/lenses/task.json"),
				"utf8",
			),
		),
	);

	// Node existing as a branch in both years keeps the same node id without fallback.
	assert.deepEqual(
		resolveLensTarget(
			task2026.byId.get("area-1"),
			"task",
			getTrail(task2026, "area-1"),
			task2025,
			task2025,
			"de",
			2025,
			"default",
		),
		{ href: "/2025/aufgabe/area-1/", isFallback: false, fallbackTargetLabel: null },
	);
	assert.deepEqual(
		resolveLensTarget(
			task2026.byId.get("unit-produktbudget-11201"),
			"task",
			getTrail(task2026, "unit-produktbudget-11201"),
			task2025,
			task2025,
			"en",
			2025,
			"default",
		),
		{ href: "/en/2025/task/unit-produktbudget-11201/", isFallback: false, fallbackTargetLabel: null },
	);

	// Node absent in target view (unassigned) has no non-root task ancestor -> falls back to year's root.
	assert.deepEqual(
		resolveLensTarget(
			task2026.byId.get("unassigned"),
			"task",
			getTrail(task2026, "unassigned"),
			task2025,
			task2025,
			"de",
			2024,
			"plan",
		),
		{ href: "/2024/plan/", isFallback: true, fallbackTargetLabel: null },
	);

	// Unit existing in target view keeps its slug without fallback.
	assert.deepEqual(
		resolveUnitTarget(
			"produktbudget-11101",
			getTrail(task2026, "unit-produktbudget-11101"),
			true,
			task2025,
			"de",
			2025,
		),
		{ href: "/2025/einheit/produktbudget-11101/", isFallback: false, fallbackTargetLabel: null },
	);
	// Unit absent in target view walks its trail by task to the nearest held ancestor.
	assert.deepEqual(
		resolveUnitTarget(
			"produktbudget-11203",
			getTrail(task2026, "unit-produktbudget-11203"),
			false,
			task2025,
			"de",
			2024,
			"plan",
		),
		{
			href: "/2024/plan/aufgabe/unit-produktbudget-11201/",
			isFallback: true,
			fallbackTargetLabel: "Bürgerbüro und Wahlen",
		},
	);
	assert.deepEqual(
		resolveUnitTarget(
			"produktbudget-21199",
			getTrail(task2025, "unit-produktbudget-21199"),
			false,
			task2026,
			"en",
			2024,
			"default",
		),
		{ href: "/en/2024/task/group-2-1/", isFallback: true, fallbackTargetLabel: "Schulträgeraufgaben" },
	);
	// Unit whose only task ancestor (unassigned) is also absent in target falls back to year's root.
	assert.deepEqual(
		resolveUnitTarget(
			"produktbudget-90001",
			getTrail(task2026, "unit-produktbudget-90001"),
			false,
			task2025,
			"en",
			2024,
			"plan",
		),
		{ href: "/en/2024/plan/", isFallback: true, fallbackTargetLabel: null },
	);

	// M1: a unit that is a branch on a lens page in one plan and a leaf in the target plan keeps its unit page without fallback.
	const leafOnlyTarget = indexLensTree({
		release: { label: "test", released_at: "2026-01-01T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2025,
		lens: "task",
		nodes: [
			{ id: "root", parent: null, kind: "root", label: "Gesamthaushalt", code: null, unit: null, figures: [] },
			{ id: "area-1", parent: "root", kind: "area", label: "Innere Verwaltung", code: "1", unit: null, figures: [] },
			{
				id: "unit-produktbudget-11201",
				parent: "area-1",
				kind: "unit",
				label: "Bürgerbüro und Wahlen",
				code: "1.1.2",
				unit: {
					slug: "produktbudget-11201",
					level: "Produktbudget",
					key: "11201",
					code: "1.1.2",
					name: "Bürgerbüro und Wahlen",
				},
				figures: [],
			},
		],
	});
	assert.deepEqual(
		resolveLensTarget(
			task2026.byId.get("unit-produktbudget-11201"),
			"task",
			getTrail(task2026, "unit-produktbudget-11201"),
			leafOnlyTarget,
			leafOnlyTarget,
			"de",
			2025,
			"default",
		),
		{ href: "/2025/einheit/produktbudget-11201/", isFallback: false, fallbackTargetLabel: null },
	);
	assert.deepEqual(
		resolveLensTarget(
			task2026.byId.get("unit-produktbudget-11201"),
			"department",
			getTrail(task2026, "unit-produktbudget-11201"),
			null,
			leafOnlyTarget,
			"en",
			2024,
			"plan",
		),
		{ href: "/en/2024/plan/unit/produktbudget-11201/", isFallback: false, fallbackTargetLabel: null },
	);

	// Context L5: when a child unit is absent in the target plan and its nearest held ancestor in the task trail is a leaf unit there, route to that unit's page rather than a non-existent lens page.
	assert.deepEqual(
		resolveUnitTarget(
			"produktbudget-11203",
			getTrail(task2026, "unit-produktbudget-11203"),
			false,
			leafOnlyTarget,
			"de",
			2025,
			"default",
		),
		{
			href: "/2025/einheit/produktbudget-11201/",
			isFallback: true,
			fallbackTargetLabel: "Bürgerbüro und Wahlen",
		},
	);
});

test("getNavigableYears, selectStartYear and resolveYearContext exclude planning years and resolve both views", async () => {
	const budget = JSON.parse(
		await readFile(path.join(pkgRoot, "tests/fixture/api/v1/budget/999990000000.json"), "utf8"),
	);
	const navigable = getNavigableYears(budget);
	assert.deepEqual(
		navigable.map((y) => y.fiscal_year),
		[2026, 2025, 2024, 2023],
	);
	assert.equal(selectStartYear(budget).fiscal_year, 2026);

	const ctx2024Actual = resolveYearContext(budget, 2024, "default");
	assert.equal(ctx2024Actual.isActual, true);
	assert.equal(ctx2024Actual.hasBothViews, true);
	assert.equal(ctx2024Actual.source.plan_year, 2026);
	assert.deepEqual(ctx2024Actual.column, { fiscalYear: 2024, role: "actual" });

	const ctx2024Plan = resolveYearContext(budget, 2024, "plan");
	assert.equal(ctx2024Plan.isActual, false);
	assert.equal(ctx2024Plan.hasBothViews, true);
	assert.equal(ctx2024Plan.source.plan_year, 2025);
	assert.deepEqual(ctx2024Plan.column, { fiscalYear: 2024, role: "previous_plan" });

	const ctx2023 = resolveYearContext(budget, 2023, "default");
	assert.equal(ctx2023.isActual, true);
	assert.equal(ctx2023.hasBothViews, false);
	assert.throws(() => resolveYearContext(budget, 2023, "plan"));
	assert.throws(() => resolveYearContext(budget, 2027, "default"));

	// Req 10: plan-only years with non-null `planned` also resolve in "plan" view with hasBothViews=false.
	const ctx2026Plan = resolveYearContext(budget, 2026, "plan");
	assert.equal(ctx2026Plan.isActual, false);
	assert.equal(ctx2026Plan.hasBothViews, false);
	assert.equal(ctx2026Plan.source.plan_year, 2026);
	assert.deepEqual(ctx2026Plan.column, { fiscalYear: 2026, role: "plan" });
});

test("computeOuterRingContext returns null on root and nested proportional arcs below root", async () => {
	const taskIndex = indexLensTree(await loadJson("lenses/task.json"));
	const col2026 = { fiscalYear: 2026, role: "plan" };
	assert.equal(computeOuterRingContext(taskIndex, "root", col2026), null);

	const area1Ctx = computeOuterRingContext(taskIndex, "area-1", col2026);
	assert.ok(area1Ctx);
	assert.equal(area1Ctx.slices.length, 3);
	assert.ok(Math.abs(area1Ctx.shareOfWhole - 0.35) < 1e-9);

	const group11Ctx = computeOuterRingContext(taskIndex, "group-1-1", col2026);
	assert.ok(group11Ctx);
	assert.ok(group11Ctx.highlight.startAngle >= area1Ctx.highlight.startAngle - 1e-9);
	assert.ok(group11Ctx.highlight.endAngle <= area1Ctx.highlight.endAngle + 1e-9);
	assert.ok(Math.abs(group11Ctx.shareOfWhole - 0.225) < 1e-9);
	assert.equal(group11Ctx.colorSlot, area1Ctx.colorSlot);

	const branches = getBranchNodes(taskIndex).map((n) => n.id);
	assert.ok(branches.includes("root"));
	assert.ok(branches.includes("unit-produktbudget-11201"));
	assert.equal(branches.includes("unit-produktbudget-11101"), false);

	const trail = getTrail(taskIndex, "unit-produktbudget-11201");
	assert.deepEqual(
		trail.map((n) => n.id),
		["root", "area-1", "group-1-1", "unit-produktbudget-11201"],
	);
});

test("serializeTableCsv writes header plus one line per table line with blank nulls and RFC 4180 escaping", async () => {
	const unit = await loadJson("units/produktbudget-11201.json");
	const detailedTable = unit.tables[1];
	const csv = serializeTableCsv(detailedTable, {
		row: "Zeile",
		item: "Konto",
		groups: "Kontengruppe",
		label: "Bezeichnung",
		page: "Seite",
		columns: ["Ist-Ergebnis 2024", "Vorjahresansatz 2025", "Ansatz 2026", "Finanzplanung 2027"],
	});

	assert.equal(csv.startsWith("\uFEFF"), true, "Req 12: table CSV must start with UTF-8 BOM");
	const lines = csv.slice(1).trimEnd().split("\n");
	assert.equal(lines.length, detailedTable.lines.length + 1);
	assert.equal(
		lines[0],
		"Zeile,Konto,Kontengruppe,Bezeichnung,Seite,Ist-Ergebnis 2024,Vorjahresansatz 2025,Ansatz 2026,Finanzplanung 2027",
	);
	// Indented item line includes item code and exact integer amounts.
	assert.ok(lines.includes("4,4311000,43,Verwaltungsgebühren Meldewesen,25,300000,300000,300000,300000"));
	// Null amounts stay empty.
	assert.ok(lines.includes("15,,53,Transferaufwendungen,26,,,,"));
	// Escapes commas and quotes when present.
	const quotedCsv = serializeTableCsv(
		{
			...detailedTable,
			lines: [
				{
					row: 1,
					item: null,
					breakdown: null,
					total: false,
					groups: ["40", "41"],
					label: 'Steuern, "Abgaben"',
					page: 5,
					amounts: [100, null, 200, 300],
				},
			],
		},
		{
			row: "Row",
			item: "Item",
			groups: "Groups",
			label: "Label",
			page: "Page",
			columns: ["2024", "2025", "2026", "2027"],
		},
	);
	assert.equal(quotedCsv.trimEnd().split("\n")[1], '1,,40 41,"Steuern, ""Abgaben""",5,100,,200,300');
});

test("formatEuroPlain gives table figures without a currency sign, grouped, with a true minus", async () => {
	const { formatEuroPlain } = await import("../src/lib/format.ts");
	assert.equal(formatEuroPlain(31156300, "de"), "31.156.300");
	assert.equal(formatEuroPlain(31156300, "en"), "31,156,300");
	assert.equal(formatEuroPlain(1040, "de"), "1.040");
	assert.equal(formatEuroPlain(-1878359, "de"), "−1.878.359");
	assert.equal(formatEuroPlain(-0, "de"), "0");
	assert.equal(formatEuroPlain(0, "en"), "0");
});

test("computeSparklineGeometry emits one point per non-null year with actual/planned flags and splits null gaps", () => {
	const cols = [
		{ fiscalYear: 2024, role: "actual" },
		{ fiscalYear: 2025, role: "previous_plan" },
		{ fiscalYear: 2026, role: "plan" },
		{ fiscalYear: 2027, role: "planning" },
	];
	const full = computeSparklineGeometry([100, 150, 200, 250], cols);
	assert.equal(full.points.length, 4);
	assert.equal(full.points[0].isActual, true);
	assert.equal(full.points[1].isActual, false);
	assert.equal(full.points[2].isActual, false);
	assert.equal(full.points[3].isActual, false);
	assert.equal(full.paths.length, 1);

	// Gap in the middle splits into two paths and omits the null point.
	const gapped = computeSparklineGeometry([100, 120, null, 200], cols);
	assert.equal(gapped.points.length, 3);
	assert.equal(gapped.paths.length, 1);
	assert.equal(
		gapped.points.some((p) => p.fiscalYear === 2026),
		false,
	);

	// hh-web-ux1 L3: falling series places higher earlier values higher up (smaller SVG y) than lower later values.
	const falling = computeSparklineGeometry([250, 200, 150, 100], cols);
	assert.equal(falling.points.length, 4);
	assert.ok(
		falling.points[0].y < falling.points[1].y &&
			falling.points[1].y < falling.points[2].y &&
			falling.points[2].y < falling.points[3].y,
		"falling values must yield strictly increasing SVG y coordinates",
	);
});
