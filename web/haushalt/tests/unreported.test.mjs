// Requirement 1 (hh-web-ux2): A unit or group without a result plan shows
// "nicht ausgewiesen" / "not reported" everywhere — never "0 €", never "0,0 %"
// in a sub-label, never a bar, never a difference — across the ranked list,
// the table of parts, the ring and its legend, a unit page's list of children,
// and pages over the years.

import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { computeOuterRingContext, groupLevelChildren, indexLensTree } from "../src/lib/budget.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const fixtureApiRoot = path.join(pkgRoot, "tests/fixture/api");
const astroBin = path.join(pkgRoot, "node_modules/.bin/astro");

function stripTags(html) {
	return html
		.replace(/<[^>]+>/g, " ")
		.replace(/\s+/g, " ")
		.trim();
}

function runAstroBuild(apiDir, outDir) {
	const res = spawnSync(astroBin, ["build", "--outDir", outDir], {
		cwd: pkgRoot,
		env: { ...process.env, ASTRO_TELEMETRY_DISABLED: "1", HAUSHALT_API_DIR: apiDir },
		encoding: "utf8",
	});
	assert.equal(res.status, 0, `astro build failed:\n${res.stdout}\n${res.stderr}`);
}

test("Requirement 1 (unit): groupLevelChildren excludes unreported nodes from segments and aligns sumNodeFigures by (fiscal_year, role)", () => {
	const col2026 = { fiscalYear: 2026, role: "plan" };
	const makeChild = (i, figures) => ({
		id: `child-${i}`,
		parent: "root",
		kind: "group",
		label: `Gruppe ${i}`,
		code: `1.${i}`,
		unit: null,
		figures,
	});
	// 8 reported children (so #8 lands in "other") + 1 unreported child with empty figures.
	const children = [];
	for (let i = 1; i <= 8; i++) {
		// Child 8 has a different column order (missing 2024 actual) to test column alignment.
		const figs =
			i === 8
				? [
						{ fiscal_year: 2025, role: "previous_plan", income: 10, expenses: 100, result: -90 },
						{ fiscal_year: 2026, role: "plan", income: 10, expenses: 120, result: -110 },
					]
				: [
						{ fiscal_year: 2024, role: "actual", income: 10, expenses: 50 * i, result: -40 * i },
						{ fiscal_year: 2025, role: "previous_plan", income: 10, expenses: 100 * i, result: -90 * i },
						{ fiscal_year: 2026, role: "plan", income: 10, expenses: 1000 * (9 - i), result: -1000 * (9 - i) },
					];
		children.push(makeChild(i, figs));
	}
	// Add a 9th reported child with null previous_plan expenses to verify null preservation in sumNodeFigures.
	children.push(
		makeChild(9, [
			{ fiscal_year: 2025, role: "previous_plan", income: null, expenses: null, result: null },
			{ fiscal_year: 2026, role: "plan", income: 5, expenses: 50, result: -45 },
		]),
	);
	// Add an unreported child with figures: [].
	children.push(makeChild(10, []));

	const tree = {
		release: { label: "2026-01-15.1", released_at: "2026-01-15T00:00:00Z", licence: "CC-BY-4.0" },
		area: { ars: "999990000000", name: "Musterstadt" },
		plan_year: 2026,
		lens: "task",
		nodes: [
			{
				id: "root",
				parent: null,
				kind: "root",
				label: "Gesamt",
				code: null,
				unit: null,
				figures: [{ fiscal_year: 2026, role: "plan", income: 100, expenses: 35170, result: -35070 }],
			},
			...children,
		],
	};
	const index = indexLensTree(tree);
	const grouped = groupLevelChildren(children, index, "de", 2026, "task", "Übrige", col2026);

	assert.equal(grouped.rows.length, 10);
	const unreportedRow = grouped.rows.find((r) => r.node.id === "child-10");
	assert.ok(unreportedRow);
	assert.equal(unreportedRow.reported, false);
	assert.equal(unreportedRow.colorSlot, undefined);
	assert.equal(grouped.rows[grouped.rows.length - 1].node.id, "child-10", "unreported row sorts last");

	// Segments must contain 7 individual + 1 "other" (child-8 and child-9), NOT child-10.
	assert.equal(grouped.segments.length, 8);
	const otherSeg = grouped.segments.find((s) => s.isOther);
	assert.ok(otherSeg);
	assert.equal(otherSeg.expenses, 170);
	const otherPrev = otherSeg.figures.find((f) => f.fiscal_year === 2025 && f.role === "previous_plan");
	assert.ok(otherPrev);
	assert.equal(otherPrev.expenses, null, "partial null across tail nodes must stay null, never summed as 0");

	// Outer ring must return null for an unreported node (never 0,0 % of the whole budget).
	assert.equal(computeOuterRingContext(index, "child-10", col2026), null);
});

test("Requirement 1 (build): unreported unit & group show 'nicht ausgewiesen'/'not reported' everywhere without 0 €, 0,0 %, bar, or diff", async () => {
	const tmpDir = await mkdtemp(path.join(pkgRoot, ".tmp-unreported-"));
	const apiDir = path.join(tmpDir, "api");
	const outDir = path.join(tmpDir, "dist");

	try {
		await cp(fixtureApiRoot, apiDir, { recursive: true });
		const ars = "999990000000";

		// 1. Add a financial-only child unit (figures: []) under unit-produktbudget-11201 in 2026 task & department,
		//    and an unreported group "group-finonly" under area-1 in 2026 task (no figures in any year).
		const finUnitSlug = "produktbudget-11299";
		const finUnitRef = {
			slug: finUnitSlug,
			level: "Produktbudget",
			key: "11299",
			code: "1.1.2.99",
			name: "Nur Finanzplan Sondermittel",
		};
		const finUnitNodeTask = {
			id: `unit-${finUnitSlug}`,
			parent: "unit-produktbudget-11201",
			kind: "unit",
			label: finUnitRef.name,
			code: finUnitRef.code,
			unit: finUnitRef,
			figures: [],
		};
		const finGroupNode = {
			id: "group-finonly",
			parent: "area-1",
			kind: "group",
			label: "Gruppe ohne Ergebnisplan",
			code: "1.9",
			unit: null,
			figures: [],
		};
		const finGroupLeaf = {
			id: "unit-produktbudget-19901",
			parent: "group-finonly",
			kind: "unit",
			label: "Untereinheit nur Finanzplan",
			code: "1.9.1.01",
			unit: {
				slug: "produktbudget-19901",
				level: "Produktbudget",
				key: "19901",
				code: "1.9.1.01",
				name: "Untereinheit nur Finanzplan",
			},
			figures: [],
		};

		const task2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026/lenses/task.json`);
		const task2026 = JSON.parse(await readFile(task2026Path, "utf8"));
		task2026.nodes.push(finUnitNodeTask, finGroupNode, finGroupLeaf);
		await writeFile(task2026Path, JSON.stringify(task2026, null, 2));

		const dept2026Path = path.join(apiDir, `v1/budget/${ars}/plans/2026/lenses/department.json`);
		const dept2026 = JSON.parse(await readFile(dept2026Path, "utf8"));
		dept2026.nodes.push({ ...finUnitNodeTask, code: null });
		await writeFile(dept2026Path, JSON.stringify(dept2026, null, 2));

		// Update unit-produktbudget-11201.json to include finUnitRef in children.
		const parentUnitPath = path.join(apiDir, `v1/budget/${ars}/plans/2026/units/produktbudget-11201.json`);
		const parentUnit = JSON.parse(await readFile(parentUnitPath, "utf8"));
		parentUnit.children.push(finUnitRef);
		await writeFile(parentUnitPath, JSON.stringify(parentUnit, null, 2));

		// Write unit detail JSON files for the two new financial-only units.
		const sampleUnit = JSON.parse(
			await readFile(path.join(apiDir, `v1/budget/${ars}/plans/2026/units/produktbudget-11101.json`), "utf8"),
		);
		const finTable = sampleUnit.tables.find((t) => t.statement === "financial");
		assert.ok(finTable, "fixture must contain a financial table");

		await writeFile(
			path.join(apiDir, `v1/budget/${ars}/plans/2026/units/${finUnitSlug}.json`),
			JSON.stringify(
				{
					...sampleUnit,
					unit: finUnitRef,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
							{ id: "group-1-1", kind: "group", label: "Steuerung und Service" },
							{ id: "unit-produktbudget-11201", kind: "unit", label: "Bürgerbüro und Wahlen" },
							{ id: `unit-${finUnitSlug}`, kind: "unit", label: finUnitRef.name },
						],
						department: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "unit-produktbudget-11201", kind: "unit", label: "Bürgerbüro und Wahlen" },
							{ id: `unit-${finUnitSlug}`, kind: "unit", label: finUnitRef.name },
						],
					},
					children: [],
					tables: [finTable],
				},
				null,
				2,
			),
		);
		await writeFile(
			path.join(apiDir, `v1/budget/${ars}/plans/2026/units/produktbudget-19901.json`),
			JSON.stringify(
				{
					...sampleUnit,
					unit: finGroupLeaf.unit,
					trails: {
						task: [
							{ id: "root", kind: "root", label: "Gesamthaushalt" },
							{ id: "area-1", kind: "area", label: "Innere Verwaltung" },
							{ id: "group-finonly", kind: "group", label: finGroupNode.label },
							{ id: "unit-produktbudget-19901", kind: "unit", label: finGroupLeaf.label },
						],
						department: [],
					},
					children: [],
					tables: [finTable],
				},
				null,
				2,
			),
		);

		runAstroBuild(apiDir, outDir);

		for (const [
			locale,
			notReported,
			zeroEuroRe,
			zeroPctRe,
			levelSubPath,
			areaSubPath,
			parentUnitSubPath,
			trendAreaPath,
			trendGroupPath,
		] of [
			[
				"de",
				"nicht ausgewiesen",
				/(?:^|[^\d.,])0\s*€/,
				/0,0\s*%/,
				"2026/aufgabe/unit-produktbudget-11201/index.html",
				"2026/aufgabe/area-1/index.html",
				"2026/einheit/produktbudget-11201/index.html",
				"verlauf/aufgabe/area-1/index.html",
				"verlauf/aufgabe/group-finonly/index.html",
			],
			[
				"en",
				"not reported",
				/€0(?:\b|$)/,
				/0\.0\s*%/,
				"en/2026/task/unit-produktbudget-11201/index.html",
				"en/2026/task/area-1/index.html",
				"en/2026/unit/produktbudget-11201/index.html",
				"en/trend/task/area-1/index.html",
				"en/trend/task/group-finonly/index.html",
			],
		]) {
			// A) Ranked list & ring on level page with financial-only child unit.
			const levelHtml = await readFile(path.join(outDir, levelSubPath), "utf8");
			const finLi = levelHtml.match(/<li\b[^>]*data-seg="unreported"[^>]*>([\s\S]*?)<\/li>/i);
			assert.ok(finLi, `${locale}: unreported child must render in ranked list with data-seg="unreported"`);
			assert.ok(finLi[1].includes(finUnitRef.name), `${locale}: unreported child name present`);
			assert.ok(finLi[1].includes(notReported), `${locale}: ranked list row must say "${notReported}"`);
			assert.doesNotMatch(stripTags(finLi[1]), zeroEuroRe, `${locale}: ranked list row must not print 0 €`);
			assert.doesNotMatch(stripTags(finLi[1]), zeroPctRe, `${locale}: ranked list sub-label must not print 0,0 %`);
			assert.doesNotMatch(finLi[1], /bar-track-wrap|bar-svg/, `${locale}: unreported row must draw no bar`);
			assert.doesNotMatch(
				levelHtml,
				new RegExp(`<a[^>]*data-ring-segment[^>]*href="[^"]*${finUnitSlug}`),
				`${locale}: unreported child must not have a ring slice`,
			);

			// B) Area level page: ranked list, ring legend & CompareTable for group-finonly.
			const areaHtml = await readFile(path.join(outDir, areaSubPath), "utf8");
			const groupLi = areaHtml.match(/<li\b[^>]*data-seg="unreported"[^>]*>([\s\S]*?)<\/li>/i);
			assert.ok(groupLi, `${locale}: group-finonly must render with data-seg="unreported"`);
			assert.ok(groupLi[1].includes(notReported));
			assert.doesNotMatch(stripTags(groupLi[1]), zeroEuroRe);
			assert.doesNotMatch(stripTags(groupLi[1]), zeroPctRe);
			assert.doesNotMatch(groupLi[1], /bar-track-wrap|bar-svg/);

			const cmpRow = areaHtml.match(/<tr\b[^>]*data-compare-row="group-finonly"[^>]*>([\s\S]*?)<\/tr>/i);
			assert.ok(cmpRow, `${locale}: group-finonly must appear in CompareTable`);
			const cmpText = stripTags(cmpRow[1]);
			assert.ok(cmpText.includes(notReported), `${locale}: CompareTable row must say "${notReported}"`);
			assert.doesNotMatch(cmpText, zeroEuroRe, `${locale}: CompareTable row must not print 0 €`);
			assert.doesNotMatch(cmpRow[1], /data-compare-diff/, `${locale}: unreported row must have no difference`);

			// C) Parent unit page: list of children must say "nicht ausgewiesen"/"not reported", never "0 €".
			const parentHtml = await readFile(path.join(outDir, parentUnitSubPath), "utf8");
			const childCard = [...parentHtml.matchAll(/<li\b[^>]*class="child-unit-item[^"]*"[^>]*>([\s\S]*?)<\/li>/gi)].find(
				(m) => m[1].includes(finUnitSlug),
			);
			assert.ok(childCard, `${locale}: parent unit page must list ${finUnitSlug}`);
			const childText = stripTags(childCard[1]);
			assert.ok(childText.includes(notReported), `${locale}: child card must say "${notReported}", got "${childText}"`);
			assert.doesNotMatch(childText, zeroEuroRe, `${locale}: child card must not print 0 €`);

			// D) Trend page: parts list & own trend page for group-finonly.
			const trendAreaHtml = await readFile(path.join(outDir, trendAreaPath), "utf8");
			const partLi = trendAreaHtml.match(/<li\b[^>]*data-trend-part="group-finonly"[^>]*>([\s\S]*?)<\/li>/i);
			assert.ok(partLi, `${locale}: trend area page must list group-finonly`);
			assert.ok(stripTags(partLi[1]).includes(notReported), `${locale}: trend part must say "${notReported}"`);
			assert.doesNotMatch(stripTags(partLi[1]), zeroEuroRe, `${locale}: trend part must not print 0 €`);
			assert.doesNotMatch(partLi[1], /<svg\b/, `${locale}: unreported trend part must draw no sparkline`);

			const trendGroupHtml = await readFile(path.join(outDir, trendGroupPath), "utf8");
			assert.ok(
				trendGroupHtml.includes("data-trend-missing") && trendGroupHtml.includes(notReported),
				`${locale}: trend page for unreported group must show "${notReported}"`,
			);
			assert.doesNotMatch(
				stripTags(trendGroupHtml.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? ""),
				zeroEuroRe,
				`${locale}: unreported trend page main must not print 0 €`,
			);

			// E) Compare L5: level page for group-finonly in 2026 has no trend row for 2026, so its view-switch link omits #jahr-2026.
			const groupLevelPath =
				locale === "de" ? "2026/aufgabe/group-finonly/index.html" : "en/2026/task/group-finonly/index.html";
			const groupLevelHtml = await readFile(path.join(outDir, groupLevelPath), "utf8");
			const expectedPlainTrendHref =
				locale === "de" ? "/verlauf/aufgabe/group-finonly/" : "/en/trend/task/group-finonly/";
			assert.ok(
				groupLevelHtml.includes(`href="${expectedPlainTrendHref}"`),
				`${locale}: L5 — level page without a trend row for 2026 must link ${expectedPlainTrendHref} without #jahr-2026`,
			);
			assert.equal(
				groupLevelHtml.includes("#jahr-2026"),
				false,
				`${locale}: L5 — level page without a trend row for 2026 must not emit dead #jahr-2026 fragment`,
			);
		}
	} finally {
		await rm(tmpDir, { recursive: true, force: true });
	}
});
