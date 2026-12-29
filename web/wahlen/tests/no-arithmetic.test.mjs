// Unit tests for the AST-based zero-arithmetic check (Requirement 10 / M3).
// Covers the real web/wahlen/src/ tree, all 8 Review-1 expressions, all 5
// Review-2 template apostrophe/regex/comment cases, Astro client <script>,
// string-joining +, and parse failure on unclosed braces/quotes.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	ALLOWED_ARITHMETIC_FILES,
	ALLOWED_GEOMETRY_FILE,
	ALLOWED_GEOMETRY_FILES,
	checkGeometryFileGuard,
	checkNoArithmeticInSource,
	findArithmeticViolations,
} from "../scripts/check-no-arithmetic.mjs";

test("web/wahlen/src/ passes AST zero-arithmetic check with only the documented geometry exceptions", () => {
	assert.equal(ALLOWED_GEOMETRY_FILE, "src/lib/chart-layout.ts");
	assert.deepEqual(
		[...ALLOWED_GEOMETRY_FILES.keys()],
		[
			"src/lib/chart-layout.ts",
			"src/lib/trend-panels-layout.ts",
			"src/lib/trend-change-layout.ts",
			"src/lib/trend-marker-shapes.ts",
			"src/lib/party-rows-layout.ts",
			"src/lib/places-strip-layout.ts",
			"src/lib/nearest-dot.ts",
			"src/lib/turnout-sparkline-layout.ts",
		],
	);
	for (const [file, reason] of ALLOWED_GEOMETRY_FILES) {
		assert.ok(reason.length > 20, `Expected non-empty reason for geometry file ${file}`);
	}
	assert.deepEqual([...ALLOWED_ARITHMETIC_FILES.keys()], ["src/lib/hemicycle-geometry.ts"]);
	assert.ok((ALLOWED_ARITHMETIC_FILES.get("src/lib/hemicycle-geometry.ts") ?? "").length > 20);
	assert.deepEqual(findArithmeticViolations(), []);
});

test("geometry file guard allows SVG position math in geometry files but refuses API figure fields or client imports", () => {
	for (const geomFile of ALLOWED_GEOMETRY_FILES.keys()) {
		assert.deepEqual(
			checkNoArithmeticInSource("export const mid = (a: number, b: number) => (a + b) / 2;\n", geomFile),
			[],
		);
	}
	assert.ok(
		checkNoArithmeticInSource("export const mid = (a: number, b: number) => (a + b) / 2;\n", "src/lib/other.ts")
			.length > 0,
		"Arithmetic must remain forbidden in every file outside chart-layout.ts",
	);
	assert.ok(
		checkGeometryFileGuard("export const bad = (p: any) => p.votes + 1;\n").length > 0,
		"Geometry file must not access .votes",
	);
	assert.ok(
		checkGeometryFileGuard("export const bad = (p: any) => p.entitled;\n").length > 0,
		"Geometry file must not access .entitled",
	);
	assert.ok(
		checkGeometryFileGuard('import type { History } from "./api/client.ts";\nexport const x = 1;\n').length > 0,
		"Geometry file must not import api/client",
	);
	// Places review L2: destructuring reads of API figure fields must also be refused.
	assert.ok(
		checkGeometryFileGuard("export const f = ({ votes }: any) => votes + 1;\n").length > 0,
		"Geometry file must not destructure votes in parameter",
	);
	assert.ok(
		checkGeometryFileGuard("export const f = (p: any) => { const { entitled: e } = p; return e; };\n").length > 0,
		"Geometry file must not destructure renamed entitled",
	);
	assert.ok(
		checkGeometryFileGuard('export const f = (p: any) => { const { ["voters"]: v } = p; return v; };\n').length > 0,
		"Geometry file must not destructure computed voters",
	);
	assert.ok(
		checkGeometryFileGuard(
			"export const f = (p: any) => { let share_percent = 0; ({ share_percent } = p); return share_percent; };\n",
		).length > 0,
		"Geometry file must not read share_percent via assignment destructuring",
	);
	assert.deepEqual(
		checkGeometryFileGuard(
			"export const f = ({ value, date }: { value: number; date: string }) => value + date.length;\n",
		),
		[],
		"Geometry file may still destructure allowed chart layout fields",
	);
});

const MUST_REFUSE_CASES = [
	// Review 1 M3 (8 TypeScript expressions)
	[
		"nullish_coalesced_sum",
		"src/lib/bad.ts",
		"export const s = (a: any, b: any) => (a.votes ?? 0) + (b.votes ?? 0);\n",
	],
	["raw_share_diff", "src/lib/bad.ts", "export const d = (cell: any, other: any) => cell.rawShare - other.rawShare;\n"],
	["raw_voters_div", "src/lib/bad.ts", "export const r = (row: any) => row.rawVoters / row.rawSecondaryCount;\n"],
	["non_null_assertion_div", "src/lib/bad.ts", "export const r = (opt: any, total: number) => opt.votes! / total;\n"],
	["bracket_property_diff", "src/lib/bad.ts", 'export const d = (a: any, b: any) => a["votes"] - b["votes"];\n'],
	[
		"destructured_local_div",
		"src/lib/bad.ts",
		"export const r = (opt: any, total: number) => { const { votes } = opt; return votes / total; };\n",
	],
	["math_round_scaled", "src/lib/bad.ts", "export const p = (opt: any) => Math.round(100 * (opt.votes ?? 0));\n"],
	["seats_total_minus_one", "src/lib/bad.ts", "export const n = (a: any) => a.seats.total - 1;\n"],
	// Review 2 M3 (5 missed apostrophe/regex/comment cases + Astro client <script>)
	[
		"astro_comment_apostrophe",
		"src/views/Bad.astro",
		"---\nconst a = 1;\nconst b = 2;\n---\n{/* the party's share */}\n<p>{a / b}</p>\n",
	],
	[
		"astro_jsx_text_apostrophe",
		"src/views/Bad.astro",
		"---\nconst show = true;\nconst a = 1;\nconst b = 2;\n---\n{show && <p>Voters' share</p>}\n<p>{a / b}</p>\n",
	],
	[
		"astro_regex_apostrophe",
		"src/views/Bad.astro",
		"---\nconst x = 'a';\nconst a = 1;\nconst b = 2;\n---\n<p>{x.replace(/'/g, '')}</p>\n<p>{a / b}</p>\n",
	],
	[
		"svelte_comment_apostrophe",
		"src/components/Bad.svelte",
		'<script lang="ts">\nconst a = 1;\nconst b = 2;\n</script>\n<p>{/* the party\'s share */ a / b}</p>\n',
	],
	[
		"astro_client_script",
		"src/views/Bad.astro",
		"---\nconst label = 'ok';\n---\n<p>{label}</p>\n<script>const x = 1 + 2;</script>\n",
	],
	// Text-joining +, compound assignments, update ops, reduce/sort/sum calls, and syntax errors
	["string_plus_concat", "src/lib/bad.ts", 'export const label = (a: string, b: string) => a + " " + b;\n'],
	["reduce_sum", "src/lib/bad.ts", "export const total = (xs: number[]) => xs.reduce((a, b) => a, 0);\n"],
	["array_sort", "src/lib/bad.ts", "export const sorted = (xs: number[]) => xs.sort();\n"],
	["bracket_reduce", "src/lib/bad.ts", 'export const total = (xs: number[]) => xs["reduce"]((a, b) => a, 0);\n'],
	["bracket_math", "src/lib/bad.ts", 'export const r = (x: number) => Math["round"](x);\n'],
	[
		"calc_in_template",
		"src/lib/bad.ts",
		// biome-ignore lint/suspicious/noTemplateCurlyInString: the source under test holds the placeholder.
		"export const w = (a: number, b: number) => `width: calc(${a} / ${b} * 100%)`;\n",
	],
	[
		"calc_in_svelte_style",
		"src/components/Bad.svelte",
		'<script lang="ts">\nconst a = 1;\nconst b = 2;\n</script>\n<i style="width: calc(100% * {a} / {b})"></i>\n',
	],
	["compound_plus_equals", "src/lib/bad.ts", "export function f() { let x = 0; x += 1; return x; }\n"],
	["update_increment", "src/lib/bad.ts", "export function f() { let x = 0; x++; return x; }\n"],
	["unclosed_brace_astro", "src/views/Broken.astro", "---\nconst a = 1;\n---\n<p>{a</p>\n"],
	["unclosed_quote_ts", "src/lib/broken.ts", 'export const x = "unclosed;\n'],
	["unclosed_brace_svelte", "src/components/Broken.svelte", "<script>\nconst a = 1;\n</script>\n<p>{a</p>\n"],
];

test("AST checker refuses all Review-1 & Review-2 arithmetic forms, string +, and syntax errors", () => {
	for (const [name, relPath, source] of MUST_REFUSE_CASES) {
		const violations = checkNoArithmeticInSource(source, relPath);
		assert.ok(violations.length > 0, `Expected violation for ${name} (${relPath}), got []`);
	}
});
