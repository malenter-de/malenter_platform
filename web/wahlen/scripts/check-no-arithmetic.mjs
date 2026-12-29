// AST-based zero-arithmetic check for web/wahlen/src/ (Requirement 10 / M3).
// Parses .ts/.js/.mjs with TypeScript, .svelte with svelte/compiler, and .astro
// with @astrojs/compiler-rs (all already installed in the workspace).
// Fails loudly on syntax/parse errors and refuses binary arithmetic (+, -, *, /,
// %, ** — including + joining text), compound assignments, ++/--, Math.*(),
// .reduce(), .reduceRight(), .sort(), d3.sum(), and sumAmounts().

import { readdirSync, readFileSync } from "node:fs";
import { createRequire } from "node:module";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { parse as parseSvelte } from "svelte/compiler";
import ts from "typescript";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const pkgRequire = createRequire(path.join(pkgRoot, "package.json"));
const astroRequire = createRequire(pkgRequire.resolve("astro"));
const astroCompiler = await import(astroRequire.resolve("@astrojs/compiler-rs"));

const SCAN_EXTS = new Set([".ts", ".js", ".mjs", ".astro", ".svelte"]);
const SKIP_DIRS = new Set(["node_modules", ".astro", "dist"]);

/**
 * Primary line-chart geometry file (kept exported for existing callers/tests).
 */
export const ALLOWED_GEOMETRY_FILE = "src/lib/chart-layout.ts";

/**
 * Pure SVG geometry files allowed to compute visual coordinates and label
 * positions. Every entry must exist on disk and is audited by
 * checkGeometryFileGuard so it never reads raw vote/share API fields or
 * imports the read-API client.
 */
export const ALLOWED_GEOMETRY_FILES = new Map([
	[
		"src/lib/chart-layout.ts",
		"Computes SVG date-to-X coordinates, Y-axis scale and ticks, straight polyline segments, break markers, end-label lanes, and year hit targets for LineChart.",
	],
	[
		"src/lib/trend-panels-layout.ts",
		"Computes proportional date-to-X positions, shared Y scales (next full ten >= 20), straight polyline segments stopping at breaks, non-clipping first-value and grid-value label anchors, and deterministic party marker shapes for TrendPanels.",
	],
	[
		"src/lib/trend-change-layout.ts",
		"Computes proportional date-to-X positions, symmetric change scale, diverging bar geometry, and non-overlapping scale labels for TrendChangePanels.",
	],
	[
		"src/lib/trend-marker-shapes.ts",
		"Maps stable release party keys deterministically to the 10 distinct marker shapes for TrendPanels and TrendAllInOne.",
	],
	[
		"src/lib/party-rows-layout.ts",
		"Computes shared bar scale (0-50, 0-75, 0-100%), bar widths, municipality tick and reference-area mark positions, symmetric diverging change scale/rects, and optional desktop sparkline coordinates for PartyRows.",
	],
	[
		"src/lib/places-strip-layout.ts",
		"Computes shared horizontal percent scale, beeswarm dot positions for coinciding values, municipality stroke geometry, and non-overlapping selected-place value labels for PlacesStripChart.",
	],
	[
		"src/lib/nearest-dot.ts",
		"Measures the distance on the screen from a tap to the dots of PlacesStripChart, so the nearest one is chosen.",
	],
	[
		"src/lib/turnout-sparkline-layout.ts",
		"Computes proportional date-to-X and 0-to-100%-to-Y SVG sparkline coordinates for the Start page turnout rows.",
	],
]);

const GEOMETRY_FORBIDDEN_FIELDS = new Set([
	"votes",
	"voters",
	"entitled",
	"valid",
	"invalid",
	"with_card",
	"share_percent",
	"turnout_percent",
	"ballot_box_percent",
	"with_card_percent",
]);

// Files explicitly permitted to perform geometric calculations, keyed by
// web/wahlen-relative POSIX path -> reason. Every entry must exist on disk
// so the allowlist cannot go stale.
export const ALLOWED_ARITHMETIC_FILES = new Map([
	[
		"src/lib/hemicycle-geometry.ts",
		"Computes SVG polar-to-Cartesian coordinates for seat marks, group arcs/labels, and the majority marker in the council half circle; never computes shares, totals, or majorities.",
	],
]);

const BINARY_ARITH_OPS = new Set(["+", "-", "*", "/", "%", "**"]);
const COMPOUND_ARITH_OPS = new Set(["+=", "-=", "*=", "/=", "%=", "**="]);
const FORBIDDEN_METHODS = new Set(["reduce", "reduceRight", "sort"]);
const FORBIDDEN_CALLS = new Set(["sumAmounts"]);

const TS_BINARY_ARITH_KINDS = new Set([
	ts.SyntaxKind.PlusToken,
	ts.SyntaxKind.MinusToken,
	ts.SyntaxKind.AsteriskToken,
	ts.SyntaxKind.SlashToken,
	ts.SyntaxKind.PercentToken,
	ts.SyntaxKind.AsteriskAsteriskToken,
]);
const TS_COMPOUND_ARITH_KINDS = new Set([
	ts.SyntaxKind.PlusEqualsToken,
	ts.SyntaxKind.MinusEqualsToken,
	ts.SyntaxKind.AsteriskEqualsToken,
	ts.SyntaxKind.SlashEqualsToken,
	ts.SyntaxKind.PercentEqualsToken,
	ts.SyntaxKind.AsteriskAsteriskEqualsToken,
]);

function lineAtOffset(source, offset) {
	let line = 1;
	const end = Math.min(Math.max(offset ?? 0, 0), source.length);
	for (let i = 0; i < end; i++) {
		if (source.charCodeAt(i) === 10) line++;
	}
	return line;
}

function report(violations, relPath, line, reason) {
	violations.push(
		`${relPath}:${line}: forbidden arithmetic (${reason}); every share, sum, change and comparison comes from the read API`,
	);
}

function checkTypeScriptAst(source, relPath) {
	const violations = [];
	const kind = relPath.endsWith(".ts") ? ts.ScriptKind.TS : ts.ScriptKind.JS;
	const sf = ts.createSourceFile(relPath, source, ts.ScriptTarget.Latest, true, kind);

	if (Array.isArray(sf.parseDiagnostics) && sf.parseDiagnostics.length > 0) {
		const diag = sf.parseDiagnostics[0];
		const line = diag.start !== undefined ? lineAtOffset(source, diag.start) : 1;
		const msg = ts.flattenDiagnosticMessageText(diag.messageText, " ");
		violations.push(`${relPath}:${line}: parse error (${msg})`);
		return violations;
	}

	function visit(node) {
		if (ts.isBinaryExpression(node)) {
			const op = node.operatorToken.kind;
			if (TS_BINARY_ARITH_KINDS.has(op) || TS_COMPOUND_ARITH_KINDS.has(op)) {
				const line = lineAtOffset(source, node.operatorToken.getStart(sf));
				report(violations, relPath, line, `operator ${JSON.stringify(node.operatorToken.getText(sf))}`);
			}
		} else if (ts.isPrefixUnaryExpression(node) || ts.isPostfixUnaryExpression(node)) {
			if (node.operator === ts.SyntaxKind.PlusPlusToken || node.operator === ts.SyntaxKind.MinusMinusToken) {
				const line = lineAtOffset(source, node.getStart(sf));
				const sym = node.operator === ts.SyntaxKind.PlusPlusToken ? "++" : "--";
				report(violations, relPath, line, `update ${JSON.stringify(sym)}`);
			}
		} else if (ts.isCallExpression(node)) {
			const expr = node.expression;
			const line = lineAtOffset(source, node.getStart(sf));
			if (ts.isIdentifier(expr) && FORBIDDEN_CALLS.has(expr.text)) {
				report(violations, relPath, line, expr.text);
			} else if (
				ts.isPropertyAccessExpression(expr) ||
				(ts.isElementAccessExpression(expr) && ts.isStringLiteralLike(expr.argumentExpression))
			) {
				const prop = ts.isPropertyAccessExpression(expr) ? expr.name.text : expr.argumentExpression.text;
				const objText = ts.isIdentifier(expr.expression) ? expr.expression.text : null;
				if (objText === "Math") {
					report(violations, relPath, line, `Math.${prop}`);
				} else if (objText === "d3" && prop === "sum") {
					report(violations, relPath, line, "d3.sum");
				} else if (FORBIDDEN_METHODS.has(prop)) {
					report(violations, relPath, line, `.${prop}`);
				}
			}
		}
		ts.forEachChild(node, visit);
	}

	visit(sf);
	return violations;
}

function getEstreePropName(prop, computed) {
	if (!prop) return null;
	if (!computed && prop.type === "Identifier") return prop.name;
	if (computed && prop.type === "Literal" && typeof prop.value === "string") return prop.value;
	return null;
}

function walkEstree(root, source, relPath, violations) {
	const seen = new Set();

	function visit(node) {
		if (!node || typeof node !== "object") return;
		if (seen.has(node)) return;
		seen.add(node);

		if (Array.isArray(node)) {
			for (const item of node) visit(item);
			return;
		}

		// Skip CSS AST subtrees inside Svelte/Astro styles.
		if (node.type === "StyleSheet" || node.type === "AstroStyle") return;

		const line = node.loc?.start?.line ?? lineAtOffset(source, node.start);

		if (node.type === "BinaryExpression" && BINARY_ARITH_OPS.has(node.operator)) {
			report(violations, relPath, line, `operator ${JSON.stringify(node.operator)}`);
		} else if (node.type === "AssignmentExpression" && COMPOUND_ARITH_OPS.has(node.operator)) {
			report(violations, relPath, line, `operator ${JSON.stringify(node.operator)}`);
		} else if (node.type === "UpdateExpression" && (node.operator === "++" || node.operator === "--")) {
			report(violations, relPath, line, `update ${JSON.stringify(node.operator)}`);
		} else if (node.type === "CallExpression") {
			const callee = node.callee?.type === "ChainExpression" ? node.callee.expression : node.callee;
			if (callee?.type === "Identifier" && FORBIDDEN_CALLS.has(callee.name)) {
				report(violations, relPath, line, callee.name);
			} else if (callee?.type === "MemberExpression") {
				const prop = getEstreePropName(callee.property, callee.computed);
				const objName = callee.object?.type === "Identifier" ? callee.object.name : null;
				if (objName === "Math" && prop) {
					report(violations, relPath, line, `Math.${prop}`);
				} else if (objName === "d3" && prop === "sum") {
					report(violations, relPath, line, "d3.sum");
				} else if (prop && FORBIDDEN_METHODS.has(prop)) {
					report(violations, relPath, line, `.${prop}`);
				}
			}
		}

		for (const [key, value] of Object.entries(node)) {
			if (key === "loc" || key === "comments" || key === "leadingComments" || key === "trailingComments") continue;
			if (value && typeof value === "object") visit(value);
		}
	}

	visit(root);
}

function checkSvelteAst(source, relPath) {
	const violations = [];
	let ast;
	try {
		ast = parseSvelte(source, { modern: true, filename: relPath });
	} catch (err) {
		const line = err?.start?.line ?? 1;
		violations.push(`${relPath}:${line}: parse error (${err?.message ?? String(err)})`);
		return violations;
	}
	walkEstree(ast, source, relPath, violations);
	return violations;
}

function checkAstroAst(source, relPath) {
	const violations = [];
	let parsed;
	try {
		parsed = astroCompiler.parse(source);
	} catch (err) {
		violations.push(`${relPath}:1: parse error (${err?.message ?? String(err)})`);
		return violations;
	}
	if (Array.isArray(parsed.diagnostics) && parsed.diagnostics.length > 0) {
		const errors = parsed.diagnostics.filter((d) => d.severity === 1 || d.severity === "error" || !d.severity);
		if (errors.length > 0) {
			const first = errors[0];
			const line = first.location?.line ?? 1;
			violations.push(`${relPath}:${line}: parse error (${first.text ?? first.message ?? "invalid syntax"})`);
			return violations;
		}
	}
	walkEstree(parsed.ast, source, relPath, violations);
	return violations;
}

// A value placed inside CSS calc() is arithmetic the browser does for us.
const CALC_WITH_VALUE_RE = /\bcalc\((?:[^(){}]|\([^(){}]*\))*\$?\{/g;

function checkCalcWithValue(source, relPath) {
	const violations = [];
	for (const match of source.matchAll(CALC_WITH_VALUE_RE)) {
		report(violations, relPath, lineAtOffset(source, match.index), "value inside calc()");
	}
	return violations;
}

/**
 * Verify that the sole allowed geometry file computes only visual positions and
 * never accesses election vote/voter counts or imports the read-API client.
 */
export function checkGeometryFileGuard(source, relPath = ALLOWED_GEOMETRY_FILE) {
	const violations = [];
	const sf = ts.createSourceFile(relPath, source, ts.ScriptTarget.Latest, true, ts.ScriptKind.TS);
	if (Array.isArray(sf.parseDiagnostics) && sf.parseDiagnostics.length > 0) {
		const diag = sf.parseDiagnostics[0];
		const line = diag.start !== undefined ? lineAtOffset(source, diag.start) : 1;
		const msg = ts.flattenDiagnosticMessageText(diag.messageText, " ");
		violations.push(`${relPath}:${line}: parse error (${msg})`);
		return violations;
	}
	function propNameText(nameNode) {
		if (!nameNode) return null;
		if (ts.isIdentifier(nameNode)) return nameNode.text;
		if (ts.isStringLiteralLike(nameNode)) return nameNode.text;
		if (ts.isComputedPropertyName(nameNode) && ts.isStringLiteralLike(nameNode.expression)) {
			return nameNode.expression.text;
		}
		return null;
	}

	function checkDestructureTarget(target) {
		if (ts.isParenthesizedExpression(target)) {
			checkDestructureTarget(target.expression);
			return;
		}
		if (ts.isObjectLiteralExpression(target)) {
			for (const prop of target.properties) {
				if (ts.isShorthandPropertyAssignment(prop)) {
					const name = prop.name.text;
					if (GEOMETRY_FORBIDDEN_FIELDS.has(name)) {
						const line = lineAtOffset(source, prop.name.getStart(sf));
						violations.push(`${relPath}:${line}: geometry file must not destructure API figure field "${name}"`);
					}
				} else if (ts.isPropertyAssignment(prop)) {
					const name = propNameText(prop.name);
					if (name && GEOMETRY_FORBIDDEN_FIELDS.has(name)) {
						const line = lineAtOffset(source, prop.name.getStart(sf));
						violations.push(`${relPath}:${line}: geometry file must not destructure API figure field "${name}"`);
					}
					checkDestructureTarget(prop.initializer);
				}
			}
		} else if (ts.isArrayLiteralExpression(target)) {
			for (const el of target.elements) checkDestructureTarget(el);
		}
	}

	function visit(node) {
		if (ts.isImportDeclaration(node) && ts.isStringLiteral(node.moduleSpecifier)) {
			if (node.moduleSpecifier.text.includes("api/client") || node.moduleSpecifier.text.includes("schema")) {
				const line = lineAtOffset(source, node.getStart(sf));
				violations.push(`${relPath}:${line}: geometry file must not import API schema or client`);
			}
		} else if (ts.isPropertyAccessExpression(node) && GEOMETRY_FORBIDDEN_FIELDS.has(node.name.text)) {
			const line = lineAtOffset(source, node.name.getStart(sf));
			violations.push(`${relPath}:${line}: geometry file must not read API figure field ".${node.name.text}"`);
		} else if (
			ts.isElementAccessExpression(node) &&
			ts.isStringLiteralLike(node.argumentExpression) &&
			GEOMETRY_FORBIDDEN_FIELDS.has(node.argumentExpression.text)
		) {
			const line = lineAtOffset(source, node.argumentExpression.getStart(sf));
			violations.push(
				`${relPath}:${line}: geometry file must not read API figure field [${JSON.stringify(node.argumentExpression.text)}]`,
			);
		} else if (ts.isBindingElement(node) && ts.isObjectBindingPattern(node.parent)) {
			const fieldName = node.propertyName
				? propNameText(node.propertyName)
				: ts.isIdentifier(node.name)
					? node.name.text
					: null;
			if (fieldName && GEOMETRY_FORBIDDEN_FIELDS.has(fieldName)) {
				const line = lineAtOffset(source, (node.propertyName ?? node.name).getStart(sf));
				violations.push(`${relPath}:${line}: geometry file must not destructure API figure field "${fieldName}"`);
			}
		} else if (ts.isBinaryExpression(node) && node.operatorToken.kind === ts.SyntaxKind.EqualsToken) {
			checkDestructureTarget(node.left);
		}
		ts.forEachChild(node, visit);
	}
	visit(sf);
	return violations;
}

/** Audit a single source string using the compiler matching its file extension. */
export function checkNoArithmeticInSource(source, relPath) {
	if (ALLOWED_GEOMETRY_FILES.has(relPath)) {
		return checkGeometryFileGuard(source, relPath);
	}
	return [...checkSyntaxTree(source, relPath), ...checkCalcWithValue(source, relPath)];
}

function checkSyntaxTree(source, relPath) {
	const ext = path.extname(relPath);
	if (ext === ".ts" || ext === ".js" || ext === ".mjs") return checkTypeScriptAst(source, relPath);
	if (ext === ".svelte") return checkSvelteAst(source, relPath);
	if (ext === ".astro") return checkAstroAst(source, relPath);
	return [];
}

function listSourceFiles(dir) {
	const out = [];
	for (const ent of readdirSync(dir, { withFileTypes: true })) {
		if (ent.isDirectory()) {
			if (SKIP_DIRS.has(ent.name)) continue;
			out.push(...listSourceFiles(path.join(dir, ent.name)));
		} else if (ent.isFile() && SCAN_EXTS.has(path.extname(ent.name)) && !ent.name.endsWith(".d.ts")) {
			out.push(path.join(dir, ent.name));
		}
	}
	return out.sort();
}

/** Audit every source file under `srcDir` (default `web/wahlen/src`). */
export function findArithmeticViolations(srcDir = path.join(pkgRoot, "src")) {
	const violations = [];
	const matchedAllowlist = new Set();
	const matchedGeometry = new Set();
	for (const fullPath of listSourceFiles(srcDir)) {
		const relPath = path.relative(pkgRoot, fullPath).split(path.sep).join("/");
		if (ALLOWED_ARITHMETIC_FILES.has(relPath)) {
			matchedAllowlist.add(relPath);
			continue;
		}
		if (ALLOWED_GEOMETRY_FILES.has(relPath)) {
			matchedGeometry.add(relPath);
		}
		const source = readFileSync(fullPath, "utf8");
		violations.push(...checkNoArithmeticInSource(source, relPath));
	}
	if (path.resolve(srcDir) === path.resolve(path.join(pkgRoot, "src"))) {
		for (const allowedPath of ALLOWED_ARITHMETIC_FILES.keys()) {
			if (!matchedAllowlist.has(allowedPath)) {
				violations.push(`${allowedPath}: stale ALLOWED_ARITHMETIC_FILES entry (file does not exist)`);
			}
		}
		for (const geomPath of ALLOWED_GEOMETRY_FILES.keys()) {
			if (!matchedGeometry.has(geomPath)) {
				violations.push(`${geomPath}: stale ALLOWED_GEOMETRY_FILES entry (file does not exist)`);
			}
		}
	}
	return violations;
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const violations = findArithmeticViolations();
	if (violations.length > 0) {
		console.error("Client-side arithmetic found in web/wahlen/src/:");
		for (const v of violations) console.error(`  ${v}`);
		process.exit(1);
	}
}
