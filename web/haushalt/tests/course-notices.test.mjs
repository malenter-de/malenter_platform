// Integration test verifying that YearsResultSection forwards every optional
// notice, break, description and legend field of StatementCourseView to
// YearsOverviewChart instead of dropping them.

import assert from "node:assert/strict";
import { mkdir, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import { build as astroBuild } from "astro";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("YearsResultSection keeps the notices of the StatementCourseView it is given", async () => {
	const prevTelemetry = process.env.ASTRO_TELEMETRY_DISABLED;
	process.env.ASTRO_TELEMETRY_DISABLED = "1";
	await mkdir(path.join(pkgRoot, ".astro"), { recursive: true });
	const tmp = await mkdtemp(path.join(pkgRoot, ".astro/course-notices-"));
	try {
		await mkdir(path.join(tmp, "pages"), { recursive: true });
		const sectionPath = path.join(pkgRoot, "src/components/years/YearsResultSection.astro");
		const chartPath = path.join(pkgRoot, "src/components/YearsOverviewChart.svelte");
		const helperPath = path.join(pkgRoot, "tests/helpers/enterprise-statement.ts");
		await writeFile(
			path.join(tmp, "pages/index.astro"),
			`---
import S from ${JSON.stringify(sectionPath)};
import C from ${JSON.stringify(chartPath)};
import { buildEnterpriseResultSectionProps, buildEnterpriseStatement } from ${JSON.stringify(helperPath)};

const st = buildEnterpriseStatement("de");
if (!st.course) throw new Error("missing course");
st.course = {
	...st.course,
	description: "BESCHREIBUNG",
	breakNotes: [{ year: 2024, kind: "method", text: "BRUCHTEXT" }],
	censusBreaks: [{ year: 2024, label: "Zensus" }],
	legendCensusBreak: "ZENSUSLEGENDE",
	compositionNote: "ZUSAMMENSETZUNG",
	emptyBarsNote: "LEERJAHRE",
	legendComposition: "KOMPOSITIONSLEGENDE",
	hasAnyCompositionChange: true,
};
const p = buildEnterpriseResultSectionProps(st, "de");
---
<main><div id="direct"><C {...st.course} /></div><!--CUT--><S {...p} /></main>
`,
		);
		await astroBuild({
			root: pkgRoot,
			srcDir: tmp,
			outDir: path.join(tmp, "dist"),
			cacheDir: path.join(tmp, "cache"),
			integrations: [svelte()],
			logLevel: "silent",
			configFile: false,
		});
		const html = await readFile(path.join(tmp, "dist/index.html"), "utf8");
		const [direct, section] = html.split('id="ergebnis"');
		assert.ok(direct && section, "expected both direct chart and YearsResultSection markup");
		const words = ["BESCHREIBUNG", "BRUCHTEXT", "ZENSUSLEGENDE", "ZUSAMMENSETZUNG", "LEERJAHRE", "KOMPOSITIONSLEGENDE"];
		assert.deepEqual(
			words.filter((w) => !direct.includes(w)),
			[],
			"direct YearsOverviewChart should render all course notices",
		);
		assert.deepEqual(
			words.filter((w) => !section.includes(w)),
			[],
			"YearsResultSection must forward all StatementCourseView notices to YearsOverviewChart",
		);
	} finally {
		if (prevTelemetry === undefined) {
			delete process.env.ASTRO_TELEMETRY_DISABLED;
		} else {
			process.env.ASTRO_TELEMETRY_DISABLED = prevTelemetry;
		}
		await rm(tmp, { recursive: true, force: true });
	}
});
