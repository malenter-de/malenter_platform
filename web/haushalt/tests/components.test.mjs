// Server-side render tests for LevelExplorer, UnitColumnsChart and BudgetTable
// using Svelte 5's compiler and server renderer, plus boundary verification
// that no Svelte component imports catalogues, locales or formatters.

import assert from "node:assert/strict";
import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const componentsDir = path.join(pkgRoot, "src/components");

async function compileSvelteToDataUrl(filePath, cache = new Map()) {
	if (cache.has(filePath)) return cache.get(filePath);
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, {
		filename: filePath,
		generate: "server",
		css: "injected",
	});
	let code = compiled.js.code;

	// Recursively compile relative .svelte imports (e.g. BarRow.svelte inside LevelExplorer.svelte).
	for (const match of [...code.matchAll(/from\s+["'](\.[^"']+\.svelte)["']/g)]) {
		const relSpec = match[1];
		const targetPath = path.resolve(path.dirname(filePath), relSpec);
		const targetUrl = await compileSvelteToDataUrl(targetPath, cache);
		code = code
			.replaceAll(`'${relSpec}'`, JSON.stringify(targetUrl))
			.replaceAll(`"${relSpec}"`, JSON.stringify(targetUrl));
	}

	// A data URL has no directory, so relative modules are named by their file URL.
	code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(filePath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});

	for (const specifier of ["svelte/internal/server", "d3-scale", "d3-shape"]) {
		const resolved = import.meta.resolve(specifier);
		code = code
			.replaceAll(`'${specifier}'`, JSON.stringify(resolved))
			.replaceAll(`"${specifier}"`, JSON.stringify(resolved));
	}

	const url = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	cache.set(filePath, url);
	return url;
}

async function loadSvelteComponent(filename) {
	const url = await compileSvelteToDataUrl(path.join(componentsDir, filename));
	const mod = await import(url);
	return mod.default;
}

test("no Svelte component imports a catalogue, locale module, or formatter", async () => {
	const entries = await readdir(componentsDir);
	const svelteFiles = entries.filter((name) => name.endsWith(".svelte"));
	assert.ok(svelteFiles.length >= 4, "Expected at least 4 Svelte components");
	for (const file of svelteFiles) {
		const source = await readFile(path.join(componentsDir, file), "utf8");
		assert.doesNotMatch(source, /from\s+["'][^"']*(?:copy|i18n|format)/, `${file} must not import copy/i18n/format`);
	}
});

test("LevelExplorer SSR renders the ring with outer context and 7+Other, radio switch, parent/sibling/rest links, closed basis fold below list, and full BarRow list", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	const rows = Array.from({ length: 9 }, (_, i) => ({
		id: `child-${i}`,
		label: `Produkt ${i + 1}`,
		labelLang: "de",
		amountShort: `${9 - i}00 Tsd. €`,
		amountExact: `${9 - i}00.000 €`,
		shareLabel: "11,1 %",
		share: (9 - i) / 45,
		maxShare: 9 / 45,
		colorSlot: i < 7 ? String(i + 1) : "other",
		segmentKey: i < 7 ? String(i) : "other",
		href: `/2026/einheit/p-${i}/#bild`,
	}));
	const segments = [
		...rows.slice(0, 7).map((r, i) => ({
			key: String(i),
			label: r.label,
			shortLabel: r.label,
			labelLang: "de",
			isOther: false,
			amountShort: r.amountShort,
			amountExact: r.amountExact,
			shareLabel: r.shareLabel,
			shareDirectLabel: `${Math.round(r.share * 100)} %`,
			share: r.share,
			value: (9 - i) * 100_000,
			colorSlot: r.colorSlot,
			href: r.href,
		})),
		{
			key: "other",
			label: "Übrige (2)",
			shortLabel: "Übrige",
			isOther: true,
			amountShort: "300 Tsd. €",
			amountExact: "300.000 €",
			shareLabel: "6,7 %",
			shareDirectLabel: "7 %",
			share: 3 / 45,
			value: 300_000,
			colorSlot: "other",
			href: "#rest",
		},
	];

	const { body } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "4,5 Mio. €",
			centreAmountExact: "4.500.000 €",
			centreLabel: "Schulträgeraufgaben",
			centreLabelLang: "de",
			parentHref: "/2026/aufgabe/area-2/#bild",
			parentLabel: "Schule und Kultur",
			parentLabelLang: "de",
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "4,5 Mio. €",
			sumSummaryDetail: "(genau 4.500.000 €)",
			rows,
			segments,
			expensesBasisSummary: "Was zählt hier mit?",
			expensesBasisNote: "Gezeigt werden ordentliche Ausgaben ohne interne Verrechnungen.",
			outerRing: {
				slices: [
					{ startAngle: 0, endAngle: Math.PI, href: "/2026/aufgabe/area-1/#bild" },
					{ startAngle: Math.PI, endAngle: Math.PI * 2 },
				],
				highlight: { startAngle: 0, endAngle: Math.PI },
				colorSlot: "1",
				nodeName: "Schulträgeraufgaben",
				nodeNameLang: "de",
				shareNoteAfter: ": 50,0 % des Haushalts (äußerer Ring).",
			},
		},
	});

	assert.match(body, /id="bild"/, 'LevelExplorer must carry id="bild"');
	assert.match(body, /<fieldset\b[^>]*data-picture-switch/, "LevelExplorer must render picture switch fieldset");
	assert.match(body, /<legend\b[^>]*>Darstellung<\/legend>/, "LevelExplorer switch legend must say Darstellung");
	assert.match(body, /<input\b[^>]*type="radio"[^>]*value="ring"[^>]*checked/i, "Ring radio checked by default");
	assert.match(body, /<input\b[^>]*type="radio"[^>]*value="bars"/i, "Bars radio present");
	assert.doesNotMatch(body, /<select\b/i, "LevelExplorer must hold no period select controls");
	assert.doesNotMatch(body, /data-compare-jump/, "LevelExplorer must not render compare jump link");
	assert.match(
		body,
		/<a\b[^>]*href="\/2026\/aufgabe\/area-2\/#bild"[^>]*data-ring-parent[^>]*>[\s\S]*↑[\s\S]*Schule und Kultur[\s\S]*<\/a>/,
		"Ring centre must link to parent level with visible ↑ label",
	);
	assert.match(
		body,
		/<a\b[^>]*href="\/2026\/aufgabe\/area-1\/#bild"[^>]*data-outer-slice/,
		"Outer ring sibling slice must link to sibling #bild",
	);
	assert.match(body, /<a\b[^>]*href="#rest"[^>]*data-ring-segment="other"/, "Other segment must jump to #rest");
	assert.match(body, /<li\b[^>]*id="rest"[^>]*data-seg="other"/, 'First Other row must carry id="rest"');
	assert.match(
		body,
		/<details\b[^>]*data-ring-basis-details[^>]*>[\s\S]*<summary\b[^>]*>Was zählt hier mit\?<\/summary>[\s\S]*data-ring-basis-note/,
		"ring basis note sits inside closed fold below the list",
	);
	assert.ok(
		body.indexOf("data-ring-basis-details") > body.indexOf('class="rank-sum'),
		"ring basis fold stands below the ranked list total",
	);
	const desktopSvg = body.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
	assert.ok(desktopSvg.length > 0, "LevelExplorer must render desktop ring SVG");
	assert.equal([...desktopSvg.matchAll(/data-ring-segment="/g)].length, 8, "7 individual segments + 1 Other segment");
	assert.equal([...body.matchAll(/data-bar-row\b/g)].length, 9, "ranked list keeps all 9 rows");
	assert.match(body, /class="ring-rest[^"]*"/, "outer context ring muted slices rendered");
	assert.match(body, /class="ring-hl[^"]*"/, "outer context ring highlight rendered");
	assert.match(body, /<a[^>]*tabindex="-1"[^>]*aria-hidden="true"[^>]*data-ring-segment="0"/);
	assert.ok(body.includes("4,5 Mio. €"));
	assert.ok(body.includes('<span class="sr-only">4.500.000 €</span>'));
});

test("LevelExplorer labels segments >= 5.6% with short name + %, smaller ones with numbers matching their list rows, and keeps chart slots in order (L2, M7)", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	// Shares chosen so 0..4 are >= 5.6% (32%, 24%, 18%, 12%, 8%) and 5..7 are < 5.6% (3%, 2%, 1%).
	const shares = [0.32, 0.24, 0.18, 0.12, 0.08, 0.03, 0.02, 0.01];
	const total = 10_000_000;
	const segments = shares.map((share, i) => {
		const isOther = i === 7;
		const key = isOther ? "other" : String(i);
		const colorSlot = isOther ? "other" : String(i + 1);
		const val = Math.round(share * total);
		return {
			key,
			label: isOther ? "Übrige" : `Bereich ${i + 1}`,
			shortLabel: isOther ? "Übrige" : `Bereich ${i + 1}`,
			isOther,
			amountShort: `${Math.round(val / 1000)} Tsd. €`,
			amountExact: `${val} €`,
			shareLabel: `${(share * 100).toFixed(1)} %`,
			shareDirectLabel: `${Math.round(share * 100)} %`,
			share,
			value: val,
			colorSlot,
			href: isOther ? "#rest" : `/2026/aufgabe/n-${i}/#bild`,
		};
	});
	const rows = segments.map((seg, i) => ({
		id: `n-${i}`,
		label: seg.label,
		amountShort: seg.amountShort,
		amountExact: seg.amountExact,
		shareLabel: seg.shareLabel,
		share: seg.share,
		maxShare: 0.32,
		colorSlot: seg.colorSlot,
		segmentKey: seg.key,
		href: seg.isOther ? `/2026/aufgabe/n-${i}/#bild` : seg.href,
	}));

	const { body } = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "10,0 Mio. €",
			centreAmountExact: "10.000.000 €",
			centreLabel: "Gesamthaushalt",
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "10,0 Mio. €",
			sumSummaryDetail: "(genau 10.000.000 €)",
			rows,
			segments,
		},
	});

	const desktopSvg = body.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
	// S2 room-first desktop layout: every slice whose name fits cleanly beside its slice without overlapping
	// another label, a leader line, or the ring keeps its name; only crowded slices fall back to numbers.
	const fullLabels = [...desktopSvg.matchAll(/<text\b[^>]*data-ring-label="full"[^>]*>([\s\S]*?)<\/text>/gi)].map((m) =>
		m[1]
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
	assert.deepEqual(fullLabels, [
		"32 % Bereich 1",
		"24 % Bereich 2",
		"18 % Bereich 3",
		"12 % Bereich 4",
		"8 % Bereich 5",
		"3 % Bereich 6",
	]);

	// Crowded top slices (7, 8) fall back to 1-based list positions on desktop; all three < 5.6% slices (6, 7, 8)
	// keep their 1-based list positions outside the narrow phone ring and on their matching list rows.
	const numberLabels = [
		...desktopSvg.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*([^<]+?)\s*<\/text>/gi),
	].map((m) => m[1]);
	assert.deepEqual(numberLabels, ["7", "8"]);

	const narrowSvg = body.match(/<svg\b[^>]*class="ring-svg ring-svg-narrow[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
	const narrowNumbers = [
		...narrowSvg.matchAll(/<text\b[^>]*data-ring-label="number"[^>]*>\s*([^<]+?)\s*<\/text>/gi),
	].map((m) => m[1]);
	assert.deepEqual(narrowNumbers, ["6", "7", "8"]);

	const rowNumbers = [...body.matchAll(/<span\b[^>]*data-bar-num[^>]*>\s*([^<]+?)\s*<\/span>/gi)].map((m) => m[1]);
	assert.deepEqual(rowNumbers, ["6", "7", "8"]);

	// Every segment i in 0..6 carries slot-(i+1) in order, and "other" carries slot-other.
	for (let i = 0; i < 7; i++) {
		assert.match(
			body,
			new RegExp(`data-ring-segment="${i}"[^>]*>[\\s\\S]*?class="ring-seg\\s+slot-${i + 1}\\b`),
			`segment ${i} must carry slot-${i + 1}`,
		);
	}
	assert.match(
		body,
		/data-ring-segment="other"[^>]*>[\s\S]*?class="ring-seg\s+slot-other\b/,
		'segment "other" must carry slot-other',
	);
});

test("CompareTable and TrendPartsList SSR render accessible tables, exact sr-only amounts, held-back marks, and sparklines", async () => {
	const CompareTable = await loadSvelteComponent("CompareTable.svelte");
	const { body: cmpBody } = render(CompareTable, {
		props: {
			sectionId: "vergleich",
			heading: "Die Teile im Vergleich",
			caption: "Vergleich der Teile nach Aufwendungen.",
			regionLabel: "Vergleichstabelle",
			colPart: "Teil",
			colCurrent: "2024 tatsächlich",
			colOtherBasis: "2024 geplant",
			colPrevYear: "2023 tatsächlich",
			heldBackShortAlt: "unvollständig",
			heldBackDiffAlt: "Abweichung unvollständig",
			heldBackNotes: ["Haushaltsplan 2026: 1 Tabelle zurückgehalten"],
			csvHref: "data:text/csv;charset=utf-8,test",
			csvFileName: "vergleich-2024.csv",
			csvLabel: "Tabelle als CSV herunterladen",
			csvMeta: "Alle Beträge in ganzen Euro.",
			rows: [
				{
					id: "area-1",
					label: "Innere Verwaltung",
					href: "/2024/aufgabe/area-1/",
					currentAmountShort: "6,4 Mio. €",
					currentAmountExact: "6.400.000 €",
					currentHeldBack: true,
					currentMissingLabel: "nicht vergleichbar",
					currentMissingReason: "nicht ausgewiesen",
					otherBasis: {
						comparable: true,
						amountShort: "6,0 Mio. €",
						amountExact: "6.000.000 €",
						amountHeldBack: false,
						basisWord: null,
						diffShort: "+400 Tsd. €",
						diffExact: "+400.000 €",
						diffPct: null,
						diffHeldBack: true,
					},
					prevYear: {
						comparable: false,
						notComparableLabel: "nicht vergleichbar",
						reasonText: "in diesem Plan nicht vorhanden",
					},
				},
			],
		},
	});

	assert.match(cmpBody, /<div\b[^>]*id="vergleich"[^>]*data-compare-section/);
	assert.match(cmpBody, /<details\b(?![^>]*\bopen\b)[^>]*data-compare-details/);
	assert.match(cmpBody, /<summary\b[^>]*>Die Teile im Vergleich<\/summary>/);
	assert.match(cmpBody, /<caption\b[^>]*>[\s\S]*Vergleich der Teile[\s\S]*<\/caption>/);
	assert.match(cmpBody, /<th scope="col"[^>]*>2024 geplant<\/th>/);
	assert.match(cmpBody, /title="6\.400\.000 €"[\s\S]*<span class="sr-only">6\.400\.000 €<\/span>/);
	assert.match(cmpBody, /title="6\.000\.000 €"[\s\S]*<span class="sr-only">6\.000\.000 €<\/span>/);
	assert.match(cmpBody, /download="vergleich-2024\.csv"[^>]*data-compare-csv/);
	assert.ok(cmpBody.includes("Abweichung unvollständig"));
	assert.ok(cmpBody.includes("nicht vergleichbar"));
	assert.ok(cmpBody.includes("in diesem Plan nicht vorhanden"));

	const TrendPartsList = await loadSvelteComponent("TrendPartsList.svelte");
	const { body: partsBody } = render(TrendPartsList, {
		props: {
			idPrefix: "tp-test",
			parts: [
				{
					id: "area-1",
					label: "Innere Verwaltung",
					href: "/verlauf/aufgabe/area-1/",
					actualLabel: "2024 tatsächlich",
					actualShort: "6,4 Mio. €",
					actualExact: "6.400.000 €",
					actualHeldBack: true,
					plannedLabel: "2026 geplant",
					plannedShort: "7,0 Mio. €",
					plannedExact: "7.000.000 €",
					plannedHeldBack: true,
					heldBackShortAlt: "unvollständig",
					sparkPaths: ["M8 22 L88 6"],
					sparkPoints: [
						{ fiscalYear: 2024, role: "actual", isActual: true, x: 8, y: 22 },
						{ fiscalYear: 2026, role: "plan", isActual: false, x: 88, y: 6 },
					],
					sparkAlt: "Verlauf: 2024 tatsächlich 6,4 Mio. €, 2026 geplant 7,0 Mio. €.",
				},
			],
		},
	});

	assert.match(partsBody, /<a\b[^>]*href="\/verlauf\/aufgabe\/area-1\/"/);
	assert.match(partsBody, /<svg\b[^>]*role="img"[^>]*aria-labelledby="tp-test-spark-area-1"/);
	assert.match(partsBody, /<title id="tp-test-spark-area-1">Verlauf:/);
	assert.match(partsBody, /class="[^"]*\bspark-pt is-actual\b[^"]*"/);
	assert.match(partsBody, /class="[^"]*\bspark-pt is-plan\b[^"]*"/);
});

test("UnitColumnsChart SSR renders figure, caption, desc, zero axis, grouped bars, patterns and roles", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");
	const { body } = render(UnitColumnsChart, {
		props: {
			idPrefix: "unit-ch",
			captionHeading: "Erträge und Aufwendungen nach Spalte",
			captionLegend: "Ist-Ergebnis voll, Ansatz schraffiert, Finanzplanung gestrichelt.",
			altSentence: "Im Jahr 2026 stehen 600 Tsd. € Erträgen 3,0 Mio. € Aufwendungen gegenüber.",
			incomeLegend: "Erträge",
			expensesLegend: "Aufwendungen",
			actualLegend: "Ist-Ergebnis (voll)",
			plannedLegend: "Ansatz geplant (schraffiert)",
			planningLegend: "Finanzplanung (gestrichelt)",
			columns: [
				{
					fiscalYear: 2024,
					role: "actual",
					roleLabel: "Ist-Ergebnis",
					income: 500_000,
					incomeShort: "500 Tsd. €",
					expenses: 2_800_000,
					expensesShort: "2,8 Mio. €",
				},
				{
					fiscalYear: 2026,
					role: "plan",
					roleLabel: "Ansatz",
					income: 600_000,
					incomeShort: "600 Tsd. €",
					expenses: 3_000_000,
					expensesShort: "3,0 Mio. €",
				},
				{
					fiscalYear: 2027,
					role: "planning",
					roleLabel: "Finanzplanung",
					income: 600_000,
					incomeShort: "600 Tsd. €",
					expenses: 3_100_000,
					expensesShort: "3,1 Mio. €",
				},
			],
		},
	});

	assert.match(body, /<figure\b[^>]*data-unit-chart/);
	assert.match(body, /<figcaption\b[^>]*id="unit-ch-cap"/);
	assert.match(body, /<svg\b[^>]*role="img"[^>]*aria-labelledby="unit-ch-title unit-ch-desc"/);
	assert.match(body, /<title\b[^>]*id="unit-ch-title">Erträge und Aufwendungen/);
	assert.match(body, /<desc\b[^>]*id="unit-ch-desc">Im Jahr 2026/);
	assert.match(body, /<line\b[^>]*class="chart-axis[^"]*"/);
	assert.doesNotMatch(body, /hatch/i, "UnitColumnsChart must not define or reference any hatch pattern");
	assert.match(body, /class="bar-inc is-actual\b/);
	assert.match(body, /class="bar-exp is-plan\b/);
	assert.match(body, /class="bar-exp is-planning\b/);
	assert.ok(body.includes("Ist-Ergebnis"));
	assert.ok(body.includes("Ansatz"));
	assert.ok(body.includes("Finanzplanung"));
	assert.ok(body.includes("3,0 Mio. €"));
});

test("UnitColumnsChart direct labels never overlap within or across 6 groups when income ≈ expenses (M3)", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");

	function checkNoLabelOverlaps(svgHtml, caseName) {
		const vbMatch = svgHtml.match(/viewBox="0 0 ([\d.]+) ([\d.]+)"/);
		assert.ok(vbMatch, `${caseName}: missing SVG viewBox`);
		const vbW = Number.parseFloat(vbMatch[1]);
		const vbH = Number.parseFloat(vbMatch[2]);

		const labels = [];
		for (const m of svgHtml.matchAll(/<text\b([^>]*)>([\s\S]*?)<\/text>/gi)) {
			const attrs = m[1];
			if (!/\bclass="[^"]*\bbar-val\b/.test(attrs)) continue;
			const xMatch = attrs.match(/\bx="(-?[\d.]+)"/);
			const yMatch = attrs.match(/\by="(-?[\d.]+)"/);
			const anchorMatch = attrs.match(/\btext-anchor="([^"]+)"/);
			assert.ok(xMatch && yMatch, `${caseName}: bar-val missing x/y`);
			const x = Number.parseFloat(xMatch[1]);
			const y = Number.parseFloat(yMatch[1]);
			const anchor = anchorMatch ? anchorMatch[1] : "start";
			const text = m[2].replace(/<[^>]+>/g, "").trim();
			// Conservative glyph box at 11px font size (0.60em width, 12px height).
			const width = text.length * 11 * 0.6;
			const height = 12;
			const left = anchor === "middle" ? x - width / 2 : anchor === "end" ? x - width : x;
			const right = left + width;
			const top = y - height + 2;
			const bottom = y + 2;
			assert.ok(
				left >= -1 && right <= vbW + 1,
				`${caseName}: label "${text}" [${left.toFixed(1)}, ${right.toFixed(1)}] outside viewBox width ${vbW}`,
			);
			assert.ok(
				top >= -1 && bottom <= vbH + 1,
				`${caseName}: label "${text}" [${top.toFixed(1)}, ${bottom.toFixed(1)}] outside viewBox height ${vbH}`,
			);
			labels.push({ text, x, y, left, right, top, bottom });
		}

		assert.ok(labels.length >= 12, `${caseName}: expected at least 12 bar-val labels, got ${labels.length}`);
		for (let i = 0; i < labels.length; i++) {
			for (let j = i + 1; j < labels.length; j++) {
				const a = labels[i];
				const b = labels[j];
				const hGap = Math.max(b.left - a.right, a.left - b.right);
				const vGap = Math.max(b.top - a.bottom, a.top - b.bottom);
				assert.ok(
					hGap >= 2 || vGap >= 2,
					`${caseName}: labels "${a.text}" @(${a.x},${a.y}) and "${b.text}" @(${b.x},${b.y}) overlap (hGap=${hGap.toFixed(1)}, vGap=${vGap.toFixed(1)})`,
				);
			}
		}
	}

	const sixColsEn = [
		{
			fiscalYear: 2024,
			role: "actual",
			roleLabel: "Actual",
			income: 400_000,
			incomeShort: "€400 thousand",
			expenses: 410_000,
			expensesShort: "€410 thousand",
		},
		{
			fiscalYear: 2025,
			role: "previous_plan",
			roleLabel: "Prev. plan",
			income: 405_000,
			incomeShort: "€405 thousand",
			expenses: 415_000,
			expensesShort: "€415 thousand",
		},
		{
			fiscalYear: 2026,
			role: "plan",
			roleLabel: "Plan",
			income: 420_000,
			incomeShort: "€420 thousand",
			expenses: 420_000,
			expensesShort: "€420 thousand",
		},
		{
			fiscalYear: 2027,
			role: "planning",
			roleLabel: "Planning",
			income: 425_000,
			incomeShort: "€425 thousand",
			expenses: 430_000,
			expensesShort: "€430 thousand",
		},
		{
			fiscalYear: 2028,
			role: "planning",
			roleLabel: "Planning",
			income: 430_000,
			incomeShort: "€430 thousand",
			expenses: 435_000,
			expensesShort: "€435 thousand",
		},
		{
			fiscalYear: 2029,
			role: "planning",
			roleLabel: "Planning",
			income: 440_000,
			incomeShort: "€440 thousand",
			expenses: 445_000,
			expensesShort: "€445 thousand",
		},
	];

	const sixColsDe = [
		{
			fiscalYear: 2024,
			role: "actual",
			roleLabel: "Ist-Ergebnis",
			income: 400_000,
			incomeShort: "400 Tsd. €",
			expenses: 410_000,
			expensesShort: "410 Tsd. €",
		},
		{
			fiscalYear: 2025,
			role: "previous_plan",
			roleLabel: "Vorjahresansatz",
			income: 405_000,
			incomeShort: "405 Tsd. €",
			expenses: 415_000,
			expensesShort: "415 Tsd. €",
		},
		{
			fiscalYear: 2026,
			role: "plan",
			roleLabel: "Ansatz",
			income: 420_000,
			incomeShort: "420 Tsd. €",
			expenses: 420_000,
			expensesShort: "420 Tsd. €",
		},
		{
			fiscalYear: 2027,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 425_000,
			incomeShort: "425 Tsd. €",
			expenses: 430_000,
			expensesShort: "430 Tsd. €",
		},
		{
			fiscalYear: 2028,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 430_000,
			incomeShort: "430 Tsd. €",
			expenses: 435_000,
			expensesShort: "435 Tsd. €",
		},
		{
			fiscalYear: 2029,
			role: "planning",
			roleLabel: "Finanzplanung",
			income: 440_000,
			incomeShort: "440 Tsd. €",
			expenses: 445_000,
			expensesShort: "445 Tsd. €",
		},
	];

	for (const [caseName, columns] of [
		["en-6-cols", sixColsEn],
		["de-6-cols", sixColsDe],
	]) {
		const { body } = render(UnitColumnsChart, {
			props: {
				idPrefix: `overlap-${caseName}`,
				captionHeading: "Income and expenses by column",
				captionLegend: "Legend",
				altSentence: "Chart summary sentence.",
				incomeLegend: "Income",
				expensesLegend: "Expenses",
				actualLegend: "Actual",
				plannedLegend: "Plan",
				planningLegend: "Planning",
				columns,
			},
		});
		checkNoLabelOverlaps(body, caseName);
	}
});

test("BudgetTable SSR renders caption, indented items, total sr-only prefix, blank nulls, lang=de, verdict and CSV link", async () => {
	const BudgetTable = await loadSvelteComponent("BudgetTable.svelte");
	const { body } = render(BudgetTable, {
		props: {
			id: "tbl-1",
			captionTitle: "Partial result plan (Part 2, detailed)",
			captionExplainer: "Result plan: what running the municipality costs and brings in over a year.",
			captionMeta: "Pages 25–26 · Part 2",
			glossaryHref: "/en/glossary/#ergebnisplan",
			glossaryLinkLabel: "Glossary",
			rowHeader: "Row",
			groupsHeader: "Group",
			labelHeader: "Line",
			columns: [
				{ yearLabel: "2024", roleLabel: "Actual", isActive: false },
				{ yearLabel: "2026", roleLabel: "Plan", isActive: true },
			],
			rows: [
				{
					row: 11,
					item: null,
					isTotal: false,
					groups: ["50"],
					label: "Personalaufwendungen",
					labelLang: "de",
					amounts: ["€1,000,000", "€1,100,000"],
				},
				{
					row: 11,
					item: "5011000",
					isTotal: false,
					groups: ["50"],
					label: "Dienstbezüge und Entgelte",
					labelLang: "de",
					amounts: ["€800,000", null],
				},
				{
					row: 18,
					item: null,
					isTotal: true,
					groups: [],
					label: "Summe der Aufwendungen",
					labelLang: "de",
					amounts: ["€1,400,000", "€1,500,000"],
				},
			],
			totalSrPrefix: "Total",
			checkVerdict: "Verified within euro rounding.",
			checkKind: "rounding",
			csvHref: "data:text/csv;charset=utf-8,Row%2CLabel%0A1%2CTaxes",
			csvFileName: "2026-produktbudget-11201-result-2.csv",
			csvLabel: "Download table as CSV",
			csvMeta: "UTF-8",
		},
	});

	assert.match(body, /<table\b[^>]*class="budget-table/);
	const outsideCaptionMatch = body.match(/<div\b[^>]*data-table-caption[^>]*>([\s\S]*?)<\/div>/);
	assert.ok(outsideCaptionMatch, "BudgetTable must render visible caption outside the horizontal scroller");
	assert.ok(outsideCaptionMatch[1].includes("Partial result plan (Part 2, detailed)"), "caption must include title");
	assert.ok(outsideCaptionMatch[1].includes("Pages 25–26 · Part 2"), "caption must include pages and part");
	assert.ok(
		outsideCaptionMatch[1].includes("Result plan: what running the municipality costs and brings in over a year."),
		"caption must include the statement explainer sentence (L1)",
	);
	assert.match(
		outsideCaptionMatch[1],
		/<a\b[^>]*href="\/en\/glossary\/#ergebnisplan"/,
		"caption must include the glossary link beside the statement explainer (L1)",
	);
	const srCaptionMatch = body.match(/<caption\b[^>]*class="sr-only[^"]*"[^>]*>([\s\S]*?)<\/caption>/);
	assert.ok(srCaptionMatch, "BudgetTable must keep an sr-only <caption> inside <table>");
	assert.ok(srCaptionMatch[1].includes("Partial result plan (Part 2, detailed)"), "sr-only caption must include title");
	assert.doesNotMatch(
		body,
		/<h2\b[^>]*>[\s\S]*Partial result plan/,
		"BudgetTable must not duplicate caption title in an <h2> (L1)",
	);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-item\b[^"]*"/);
	assert.match(body, /<tr[^>]*class="[^"]*\bis-total\b[^"]*"/);
	assert.match(body, /<span class="sr-only">Total:\s*<\/span>/);
	assert.match(body, /<span\b[^>]*lang="de">Personalaufwendungen<\/span>/);
	assert.match(body, /<td[^>]*class="cell-groups[^"]*"[^>]*lang="de"[^>]*>50<\/td>/);
	// Null cell stays empty and active column carries is-active + data-active-col.
	assert.match(body, /<td[^>]*class="cell-amount[^"]*\bis-active\b[^"]*"[^>]*data-active-col="true"[^>]*><\/td>/);
	assert.ok(body.includes("Verified within euro rounding."));
	assert.match(
		body,
		/<a[^>]*href="data:text\/csv;charset=utf-8,Row%2CLabel%0A1%2CTaxes"[^>]*download="2026-produktbudget-11201-result-2\.csv"/,
	);
});

test("UnitColumnsChart marks only the active actual column with col-active-bg and data-chart-active", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");
	const { body } = render(UnitColumnsChart, {
		props: {
			idPrefix: "test-active",
			captionTitle: "Erträge und Aufwendungen im Verlauf",
			captionNote: "Spalten des Teilergebnisplans",
			svgTitle: "Erträge und Aufwendungen im Verlauf",
			svgDesc: "Erträge und Aufwendungen je Spalte.",
			legendIncome: "Erträge",
			legendExpenses: "Aufwendungen",
			legendActual: "tatsächlich",
			legendPlanned: "geplant",
			columns: [
				{
					fiscalYear: 2024,
					role: "actual",
					roleLabel: "Ergebnis",
					isActive: true,
					income: 200_000,
					expenses: 400_000,
					incomeShort: "200 Tsd. €",
					expensesShort: "400 Tsd. €",
				},
				{
					fiscalYear: 2026,
					role: "plan",
					roleLabel: "Ansatz",
					isActive: false,
					income: 250_000,
					expenses: 450_000,
					incomeShort: "250 Tsd. €",
					expensesShort: "450 Tsd. €",
				},
			],
		},
	});

	assert.match(body, /data-chart-col="2024"[^>]*data-chart-role="actual"[^>]*data-chart-active="true"/);
	assert.doesNotMatch(body, /data-chart-col="2026"[^>]*data-chart-active="true"/);
	const bgMatches = [...body.matchAll(/class="col-active-bg\b/g)];
	assert.equal(bgMatches.length, 1, "exactly one active column background rect");
});

test("Requirement 4: every ring segment (clickable and non-clickable) in LevelExplorer carries a <title> with label, amount and share, and the hole fits centre text at 320 px", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");

	const segments = [
		{
			key: "0",
			label: "Bildung und Kultur",
			shortLabel: "Bildung",
			labelLang: "de",
			isOther: false,
			amountShort: "12,0 Mio. €",
			amountExact: "12.000.000 €",
			shareLabel: "60,0 %",
			shareDirectLabel: "60 %",
			share: 0.6,
			value: 12_000_000,
			colorSlot: "1",
			href: "/2026/aufgabe/area-2/#bild",
		},
		{
			key: "1",
			label: "Personal",
			shortLabel: "Personal",
			labelLang: "de",
			isOther: false,
			amountShort: "8,0 Mio. €",
			amountExact: "8.000.000 €",
			shareLabel: "40,0 %",
			shareDirectLabel: "40 %",
			share: 0.4,
			value: 8_000_000,
			colorSlot: "2",
		},
	];
	const rows = segments.map((s) => ({
		id: s.key,
		label: s.label,
		labelLang: s.labelLang,
		amountShort: s.amountShort,
		amountExact: s.amountExact,
		shareLabel: s.shareLabel,
		share: s.share,
		maxShare: 0.6,
		colorSlot: s.colorSlot,
		segmentKey: s.key,
		href: s.href,
	}));

	const explorerRender = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Display",
			pictureRingLabel: "Ring",
			pictureBarsLabel: "Bars",
			centreAmountShort: "€20.0 million",
			centreAmountExact: "€20,000,000",
			centreLabel: "Schulträgeraufgaben und Bildung",
			centreLabelLang: "de",
			sumSummaryPrefix: "Total:",
			sumSummaryAmount: "€20.0 million",
			sumSummaryDetail: "(exact €20,000,000)",
			rows,
			segments,
			outerRing: {
				slices: [
					{ startAngle: 0, endAngle: Math.PI },
					{ startAngle: Math.PI, endAngle: Math.PI * 2 },
				],
				highlight: { startAngle: 0, endAngle: Math.PI },
				colorSlot: "1",
				nodeName: "Schulträgeraufgaben",
				nodeNameLang: "de",
				shareNoteAfter: ": 50.0% of total budget",
			},
		},
	});
	const startRender = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "20,0 Mio. €",
			centreAmountExact: "20.000.000 €",
			centreLabel: "Aufwendungen",
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "20,0 Mio. €",
			sumSummaryDetail: "(genau 20.000.000 €)",
			rows,
			segments,
		},
	});

	for (const [name, rendered] of [
		["LevelExplorer (with outerRing)", explorerRender],
		["LevelExplorer (start/root)", startRender],
	]) {
		// Clickable <a> segment AND non-clickable <g> segment both carry <title> with label, exact amount and share.
		const aTitle = rendered.body.match(
			/<a\b[^>]*data-ring-segment="0"[^>]*>[\s\S]*?<title\b[^>]*>([^<]+)<\/title>[\s\S]*?<\/a>/i,
		);
		assert.ok(aTitle, `${name}: clickable segment <a> must contain <title>`);
		assert.ok(
			aTitle[1].includes("Bildung und Kultur") && aTitle[1].includes("12.000.000 €") && aTitle[1].includes("60,0 %"),
			`${name}: clickable <title> must name label, amount and share (got "${aTitle[1]}")`,
		);
		const gTitle = rendered.body.match(
			/<g\b[^>]*data-ring-segment="1"[^>]*>[\s\S]*?<title\b[^>]*>([^<]+)<\/title>[\s\S]*?<\/g>/i,
		);
		assert.ok(gTitle, `${name}: non-clickable segment <g> must contain <title>`);
		assert.ok(
			gTitle[1].includes("Personal") && gTitle[1].includes("8.000.000 €") && gTitle[1].includes("40,0 %"),
			`${name}: non-clickable <title> must name label, amount and share (got "${gTitle[1]}")`,
		);

		// Hole & container query geometry: container-type: inline-size, cqi fluid sizes.
		assert.match(rendered.body, /viewBox="0 0 \d+ \d+"/, `${name}: viewBox must declare numeric width and height`);
		const css = rendered.head;
		assert.match(
			css,
			/container-type\s*:\s*inline-size/i,
			`${name}: .ring-box must declare container-type: inline-size`,
		);
		assert.match(css, /clamp\([^)]*cqi/i, `${name}: centre text must scale in container-relative cqi units`);
		assert.match(css, /overflow-wrap\s*:\s*(?:anywhere|break-word)/i, `${name}: centre text must wrap cleanly`);
	}
	assert.match(explorerRender.body, /ring-box-outer/, "LevelExplorer with outerRing must apply .ring-box-outer");
});

test("Review 1 L1: ring centre box corners stay geometrically inscribed inside the inner hole", async () => {
	const expSrc = await readFile(path.join(pkgRoot, "src/components/LevelExplorer.svelte"), "utf8");
	const desktopInnerR = Number(expSrc.match(/const DESKTOP_INNER_R\s*=\s*(\d+)/)?.[1]);
	const desktopOuterR = Number(expSrc.match(/const DESKTOP_OUTER_R\s*=\s*(\d+)/)?.[1]);
	const narrowInnerR = Number(expSrc.match(/const NARROW_INNER_R\s*=\s*(\d+)/)?.[1]);
	const narrowOuterR = Number(expSrc.match(/const NARROW_OUTER_R\s*=\s*(\d+)/)?.[1]);
	assert.ok(
		desktopOuterR >= 195 && desktopInnerR > 0 && narrowOuterR >= 140 && narrowInnerR > 0,
		"LevelExplorer must declare desktop and narrow outer/inner radii",
	);
	// Band thickness: hole must be clearly thicker than the old 88% thin band (<= 72%).
	assert.ok(desktopInnerR / desktopOuterR <= 0.72, "desktop ring band must be visibly thick");
	assert.ok(narrowInnerR / narrowOuterR <= 0.72, "narrow ring band must be visibly thick");
	const centreRule = expSrc.match(/(?:^|\n)\.ring-centre\s*\{([^}]+)\}/s)?.[1] ?? "";
	const desktopW = Number(centreRule.match(/width\s*:\s*(?:min\()?\s*(\d+)px/)?.[1]);
	const desktopH = Number(centreRule.match(/max-height\s*:\s*(?:min\()?\s*(\d+)px/)?.[1]);
	assert.ok(desktopW > 0 && desktopH > 0, "LevelExplorer .ring-centre must declare bounded desktop dimensions");
	const desktopCornerR = Math.hypot(desktopW / 2, desktopH / 2);
	assert.ok(
		desktopCornerR <= desktopInnerR,
		`Desktop .ring-centre corner radius (${desktopCornerR.toFixed(2)}) exceeds inner hole radius (${desktopInnerR})`,
	);
	// F4: desktop .ring-centre must also scale proportionally with container inline size (cqi).
	assert.match(centreRule, /width\s*:\s*min\([^)]*cqi\)/, "Desktop .ring-centre width must scale with cqi");
	assert.match(centreRule, /max-height\s*:\s*min\([^)]*cqi\)/, "Desktop .ring-centre max-height must scale with cqi");
});

test("Review 2 L2: every outer-ring slice (.ring-rest and .ring-hl) in LevelExplorer carries a <title>", async () => {
	const LevelExplorer = await loadSvelteComponent("LevelExplorer.svelte");
	const rendered = render(LevelExplorer, {
		props: {
			pictureSwitchLegend: "Darstellung",
			pictureRingLabel: "Kreis",
			pictureBarsLabel: "Balken",
			centreAmountShort: "5,0 Mio. €",
			centreAmountExact: "5.000.000 €",
			centreLabel: "Steuerung",
			sumSummaryPrefix: "Zusammen:",
			sumSummaryAmount: "5,0 Mio. €",
			sumSummaryDetail: "(genau 5.000.000 €)",
			rows: [
				{
					id: "u1",
					label: "Verwaltung",
					amountShort: "5,0 Mio. €",
					amountExact: "5.000.000 €",
					shareLabel: "100,0 %",
					share: 1,
					colorSlot: "1",
					segmentKey: "0",
				},
			],
			segments: [
				{
					key: "0",
					label: "Verwaltung",
					isOther: false,
					amountShort: "5,0 Mio. €",
					amountExact: "5.000.000 €",
					shareLabel: "100,0 %",
					shareDirectLabel: "100 %",
					share: 1,
					value: 5_000_000,
					colorSlot: "1",
				},
			],
			outerRing: {
				slices: [
					{
						startAngle: 0,
						endAngle: Math.PI,
						title: "Innere Verwaltung: 10.000.000 € (50,0 %)",
						titleLang: "de",
					},
					{
						startAngle: Math.PI,
						endAngle: Math.PI * 2,
						title: "Schule und Kultur: 10.000.000 € (50,0 %)",
						titleLang: "de",
					},
				],
				highlight: {
					startAngle: 0,
					endAngle: Math.PI / 2,
					title: "Steuerung: 5.000.000 € (25,0 %)",
					titleLang: "de",
				},
				colorSlot: "1",
				nodeName: "Steuerung",
				nodeNameLang: "de",
				shareNoteAfter: ": 25,0 % des Gesamthaushalts",
			},
		},
	});

	const desktopSvg =
		rendered.body.match(/<svg\b[^>]*class="ring-svg ring-svg-desktop[^"]*"[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? "";
	const outerRestPaths = [...desktopSvg.matchAll(/<path\b[^>]*class="ring-rest\b/gi)];
	const outerHlPaths = [...desktopSvg.matchAll(/<path\b[^>]*class="ring-hl\b/gi)];
	assert.equal(outerRestPaths.length, 2, "expected 2 .ring-rest paths");
	assert.equal(outerHlPaths.length, 1, "expected 1 .ring-hl path");

	const outerTitles = [
		...desktopSvg.matchAll(
			/<g\b[^>]*class="ring-(?:rest|hl)-slice\b[^>]*>[\s\S]*?<title\b[^>]*>([^<]+)<\/title>[\s\S]*?<\/g>/gi,
		),
	].map((m) => m[1].trim());
	assert.equal(
		outerTitles.length,
		outerRestPaths.length + outerHlPaths.length,
		`Review 2 L2: every outer-ring slice and highlight must carry a <title> (got ${outerTitles.length} titles for ${outerRestPaths.length + outerHlPaths.length} paths)`,
	);
	assert.ok(
		outerTitles.some((t) => t.includes("Innere Verwaltung") && t.includes("10.000.000 €") && t.includes("50,0 %")),
		"Review 2 L2: outer rest title must carry name, exact amount and share",
	);
	assert.ok(
		outerTitles.some((t) => t.includes("Steuerung") && t.includes("5.000.000 €") && t.includes("25,0 %")),
		"Review 2 L2: outer highlight title must carry name, exact amount and share",
	);
});

test("Requirement 5 & F8: BudgetTable keeps row numbers, renders separate item and PDF page columns, and marks breakdown === false", async () => {
	const BudgetTable = await loadSvelteComponent("BudgetTable.svelte");
	const { body } = render(BudgetTable, {
		props: {
			id: "tbl-f8",
			captionTitle: "Teilergebnisplan (Teil 2, aufgeschlüsselt)",
			captionExplainer: "Ergebnisplan",
			captionMeta: "PDF-Seiten 25–26 · Beträge in Euro",
			rowHeader: "Zeile",
			itemHeader: "Konto/Position",
			groupsHeader: "Kontengruppe",
			labelHeader: "Bezeichnung",
			pageHeader: "PDF-Seite",
			showPageColumn: true,
			notSummedLabel: "nicht summiert",
			columns: [{ yearLabel: "2026", roleLabel: "Ansatz (geplant)", isActive: true }],
			rows: [
				{
					row: 11,
					item: null,
					breakdown: null,
					page: 25,
					isTotal: false,
					groups: ["50"],
					label: "Personalaufwendungen",
					amounts: ["1.000.000"],
				},
				{
					row: 11,
					item: "5011000",
					breakdown: true,
					page: 25,
					isTotal: false,
					groups: ["50"],
					label: "Dienstbezüge",
					amounts: ["800.000"],
				},
				{
					row: 11,
					item: "5099000",
					breakdown: false,
					page: 26,
					isTotal: false,
					groups: ["50"],
					label: "davon nachrichtlich",
					amounts: ["120.000"],
				},
			],
			totalSrPrefix: "Summe",
			checkVerdict: "Geprüft",
			checkKind: "exact",
			csvHref: "data:text/csv;charset=utf-8,a",
			csvFileName: "t.csv",
			csvLabel: "CSV",
			csvMeta: "UTF-8",
		},
	});

	assert.match(body, /<th[^>]*class="col-item\b[^"]*"[^>]*>Konto\/Position<\/th>/, "F8: separate item column header");
	assert.match(body, /<th[^>]*class="col-page\b[^"]*"[^>]*>PDF-Seite<\/th>/, "F8: multi-page PDF-Seite column header");
	// Row 11 must stay "11" in .cell-row even when item="5011000" is set!
	const rowCells = [...body.matchAll(/<td[^>]*class="cell-row[^"]*"[^>]*>([^<]+)<\/td>/g)].map((m) => m[1].trim());
	assert.deepEqual(
		rowCells,
		["11", "11", "11"],
		"F8: .cell-row must keep row numbers instead of overwriting with item",
	);
	const itemCells = [...body.matchAll(/<td[^>]*class="cell-item[^"]*"[^>]*>([^<]*)<\/td>/g)].map((m) => m[1].trim());
	assert.deepEqual(itemCells, ["", "5011000", "5099000"], "F8: .cell-item holds account/item numbers");
	const pageCells = [...body.matchAll(/<td[^>]*class="cell-page[^"]*"[^>]*>([^<]*)<\/td>/g)].map((m) => m[1].trim());
	assert.deepEqual(pageCells, ["25", "25", "26"], "F8: .cell-page holds row PDF page numbers");
	// Non-breakdown row carries class + visible "(nicht summiert)" tag; breakdown=true row does not.
	assert.match(body, /is-non-breakdown/, "F8: breakdown === false row carries is-non-breakdown class");
	const nonBreakdownTags = [...body.matchAll(/data-non-breakdown-tag[^>]*>([^<]+)<\/span>/g)].map((m) => m[1].trim());
	assert.deepEqual(nonBreakdownTags, ["(nicht summiert)"], "F8: only breakdown === false row carries not-summed tag");
});

test("F13 / hh-web-colours Req 7: UnitColumnsChart uses shared filled/outline/dashed texture classes and no hatch pattern", async () => {
	const UnitColumnsChart = await loadSvelteComponent("UnitColumnsChart.svelte");
	const { body } = render(UnitColumnsChart, {
		props: {
			idPrefix: "test-f13",
			captionHeading: "Income and expenses by column",
			captionLegend: "Legend",
			altSentence: "Alt",
			incomeLegend: "Income",
			expensesLegend: "Expenses",
			actualLegend: "actual (filled)",
			plannedLegend: "planned (outline)",
			planningLegend: "financial planning (dashed)",
			expensesColorSlot: "2",
			columns: [
				{
					fiscalYear: 2024,
					role: "actual",
					roleLabel: "Actual",
					income: 100,
					expenses: 120,
					incomeShort: "€100",
					expensesShort: "€120",
				},
				{
					fiscalYear: 2025,
					role: "previous_plan",
					roleLabel: "Prev",
					income: 110,
					expenses: 130,
					incomeShort: "€110",
					expensesShort: "€130",
				},
				{
					fiscalYear: 2026,
					role: "plan",
					roleLabel: "Plan",
					income: 120,
					expenses: 140,
					incomeShort: "€120",
					expensesShort: "€140",
				},
				{
					fiscalYear: 2027,
					role: "planning",
					roleLabel: "Planning",
					income: 130,
					expenses: 150,
					incomeShort: "€130",
					expensesShort: "€150",
				},
			],
		},
	});
	assert.match(body, /leg-swatch leg-texture is-actual/, "actual swatch");
	assert.match(body, /leg-swatch leg-texture is-plan/, "plan swatch");
	assert.match(body, /leg-swatch leg-texture is-planning/, "planning swatch");
	assert.doesNotMatch(body, /hatch/i, "no hatch pattern in UnitColumnsChart");
});

test("F4: non-compact YearsOverviewChart preserves original bar width formula on narrow 18-year series", async () => {
	const { scaleBand } = await import("d3-scale");
	const YearsOverviewChart = await loadSvelteComponent("YearsOverviewChart.svelte");
	const years = Array.from({ length: 18 }, (_, i) => 2008 + i);
	const slots = years.map((year) => ({
		year,
		present: true,
		actualExpenses: 1_000_000,
		actualShort: "1,0 Mio. €",
		plannedExpenses: null,
		plannedShort: null,
		hasHeldBack: false,
		heldBackText: null,
		markAlt: `${year}: 1,0 Mio. €`,
	}));
	const { body } = render(YearsOverviewChart, {
		props: {
			idPrefix: "f4-narrow",
			captionTitle: "Aufwendungen nach Jahr",
			altSentence: "Test",
			legendActual: "Ist-Ergebnis",
			legendPlanned: "Plan",
			legendHeldBack: "zurückgehalten",
			hasAnyHeldBack: false,
			slots,
		},
	});
	const width = Math.max(560, 20 * 2 + years.length * 32);
	const bandW = scaleBand()
		.domain(years)
		.range([20, width - 20])
		.paddingInner(0.24)
		.paddingOuter(0.1)
		.bandwidth();
	const expectedBaseWidth = Math.round(Math.min(28, Math.max(10, bandW * 0.65)) * 10) / 10;
	const desktopSvg = body.match(/<svg\b[^>]*years-svg-desktop[^>]*>([\s\S]*?)<\/svg>/i)?.[1] ?? body;
	const rectWidths = [...desktopSvg.matchAll(/<rect\b[^>]*class="year-bar is-actual"[^>]*\bwidth="([0-9.]+)"/g)].map(
		(m) => Number(m[1]),
	);
	assert.equal(rectWidths.length, 18, "expected 18 actual bars");
	assert.equal(
		rectWidths[0],
		expectedBaseWidth,
		`non-compact bar width must preserve base formula max(10, bandW*0.65) = ${expectedBaseWidth}, got ${rectWidths[0]}`,
	);
});
