// Clean-up invariant test (Requirement 6 / Review 1 L2):
// Ensures no dead exports/types in src/lib/, no unused copy keys across all
// src/copy/*.ts files, no unused CSS classes in src/styles/*.css or component
// <style> blocks, and no unused CouncilChangeRow fields slip back in.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

const srcRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");

function walkFiles(dir, exts) {
	const out = [];
	for (const entry of readdirSync(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) out.push(...walkFiles(full, exts));
		else if (exts.some((ext) => entry.name.endsWith(ext))) out.push(full);
	}
	return out.sort();
}

const allFiles = walkFiles(srcRoot, [".ts", ".astro", ".svelte", ".css", ".mjs", ".js"]);
const sourceByRel = new Map(allFiles.map((f) => [path.relative(srcRoot, f), readFileSync(f, "utf8")]));
const nonCopyNonCssCode = [...sourceByRel.entries()]
	.filter(([rel]) => !rel.startsWith("copy/") && !rel.endsWith(".css"))
	.map(([, txt]) => txt)
	.join("\n");

// Dynamic class prefixes constructed via template strings in markup/JS.
const DYNAMIC_CLASS_PREFIXES = ["party-", "dv-pattern-", "strip-svg-"];
const DYNAMIC_CLASS_EXACT = new Set(["is-start", "is-center", "is-end", "is-right", "is-dotted-wide", "theme-toggle"]);

// Copy sub-objects indexed dynamically by API enum values (e.g. t.kinds[kind]).
const DYNAMIC_COPY_PARENTS = new Set([
	"kinds",
	"kindsPlural",
	"kindsShort",
	"contests",
	"status",
	"coverage",
	"basis",
	"basisShort",
	"missing",
	"checkNames",
	"channels",
	"levels",
	"certaintyLabel",
	"certaintyExplanation",
	"outcome",
	"areaLevel",
	"rulesLevel",
	"checkLabels",
	"fileDescriptions",
]);

test("L2: every exported symbol and type in src/lib/ (outside generated api/) is referenced outside its definition", () => {
	const unused = [];
	for (const [rel, txt] of sourceByRel.entries()) {
		if (!rel.startsWith("lib/") || rel.startsWith("lib/api/") || !rel.endsWith(".ts")) continue;
		for (const m of txt.matchAll(
			/^export\s+(?:async\s+)?(?:interface|type|function|const|class)\s+([A-Za-z0-9_]+)/gm,
		)) {
			const name = m[1];
			const re = new RegExp(`\\b${name}\\b`);
			const usedElsewhere = [...sourceByRel.entries()].some(
				([otherRel, otherTxt]) => otherRel !== rel && re.test(otherTxt),
			);
			const ownUses = (txt.match(new RegExp(`\\b${name}\\b`, "g")) ?? []).length;
			if (!usedElsewhere && ownUses <= 1) {
				unused.push(`${rel}: ${name}`);
			}
		}
	}
	assert.deepEqual(unused, [], `Unused exports/types in src/lib/: ${unused.join(", ")}`);
});

test("L2: every non-dictionary copy key across all src/copy/*de.ts files is referenced in src/", () => {
	const unused = [];
	for (const [rel, txt] of sourceByRel.entries()) {
		if (!rel.startsWith("copy/") || !rel.endsWith("de.ts")) continue;
		const stack = [];
		for (const line of txt.split("\n")) {
			const m = line.match(/^(\t+)([A-Za-z0-9_]+):\s*(\{)?/);
			if (!m) continue;
			const depth = m[1].length;
			stack.length = Math.max(0, depth - 1);
			const key = m[2];
			if (m[3] && !line.trimEnd().endsWith("},")) {
				stack.push(key);
				continue;
			}
			const parent = stack.at(-1);
			if (parent && DYNAMIC_COPY_PARENTS.has(parent)) continue;
			if (!new RegExp(`\\.${key}\\b`).test(nonCopyNonCssCode)) {
				unused.push(`${rel}: ${[...stack, key].join(".")}`);
			}
		}
	}
	assert.deepEqual(unused, [], `Unused copy keys in src/copy/: ${unused.join(", ")}`);
});

test("L2: every CSS class in src/styles/ and component <style> blocks is referenced in markup", () => {
	const markup = [...sourceByRel.entries()]
		.filter(([rel]) => !rel.endsWith(".css"))
		.map(([, txt]) => txt.replace(/<style[^>]*>[\s\S]*?<\/style>/g, ""))
		.join("\n");

	const unused = [];
	const seen = new Map();
	for (const [rel, txt] of sourceByRel.entries()) {
		const blocks = rel.endsWith(".css")
			? [txt]
			: [...txt.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]);
		for (const rawBlock of blocks) {
			const block = rawBlock.replace(/\/\*[\s\S]*?\*\//g, "");
			for (const m of block.matchAll(/([^{}]+)\{/g)) {
				const sel = m[1].trim();
				if (sel.startsWith("@")) continue;
				for (const cm of sel.matchAll(/\.([A-Za-z_][A-Za-z0-9_-]*)/g)) {
					const cls = cm[1];
					if (!seen.has(cls)) seen.set(cls, rel);
				}
			}
		}
	}

	for (const [cls, rel] of seen.entries()) {
		if (DYNAMIC_CLASS_EXACT.has(cls) || DYNAMIC_CLASS_PREFIXES.some((p) => cls.startsWith(p))) continue;
		const re = new RegExp(`(?<![A-Za-z0-9_-])${cls.replace(/[-/\\^$*+?.()|[\]{}]/g, "\\$&")}(?![A-Za-z0-9_-])`);
		if (!re.test(markup)) {
			unused.push(`${rel}: .${cls}`);
		}
	}
	assert.deepEqual(unused, [], `Unused CSS classes: ${unused.join(", ")}`);
});

test("L2: every field on CouncilChangeRow is read by CouncilView", () => {
	const typesSrc = sourceByRel.get("lib/council-types.ts") ?? "";
	const ifaceBlock = typesSrc.match(/export interface CouncilChangeRow\s*\{([\s\S]*?)\}/)?.[1] ?? "";
	assert.ok(ifaceBlock.length > 0, "CouncilChangeRow interface must exist");
	const fields = [...ifaceBlock.matchAll(/readonly\s+([A-Za-z0-9_]+)\s*:/g)].map((m) => m[1]);
	assert.ok(fields.length > 0);

	const councilViewSrc = sourceByRel.get("views/CouncilView.astro") ?? "";
	const unusedFields = fields.filter((field) => !new RegExp(`\\bchange\\.${field}\\b`).test(councilViewSrc));
	assert.deepEqual(unusedFields, [], `Unread CouncilChangeRow fields in CouncilView: ${unusedFields.join(", ")}`);
});
