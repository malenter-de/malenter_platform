// Clean-up invariant test (Requirement 6 / Review 1 L2 / Review 2 L2):
// Ensures no dead exports/types in src/, no unused parent-qualified copy keys
// across all src/copy/*.ts files, no unused CSS classes or [data-*] attribute
// selectors in src/styles/*.css or component <style> blocks (including
// <noscript><style>), and no unread fields on council-types.ts interfaces.

import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { copy } from "../src/copy/index.ts";

const srcRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../src");
const sharedSrcRoot = path.resolve(srcRoot, "../../_shared/src");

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
const sharedNonCssSources = walkFiles(sharedSrcRoot, [".ts", ".astro", ".svelte", ".mjs", ".js"]).map((f) =>
	readFileSync(f, "utf8").replace(/<style[^>]*>[\s\S]*?<\/style>/g, ""),
);

// Dynamic class prefixes constructed via template strings in markup/JS.
const DYNAMIC_CLASS_PREFIXES = ["party-", "dv-pattern-"];
const DYNAMIC_CLASS_EXACT = new Set(["is-start", "is-center", "is-end", "is-right", "is-dotted-wide"]);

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
	"formats",
]);

function escapeRegExp(s) {
	return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function collectCopyLeaves(obj, prefix = [], out = []) {
	for (const [k, v] of Object.entries(obj)) {
		if (v && typeof v === "object" && !Array.isArray(v)) {
			if (DYNAMIC_COPY_PARENTS.has(k)) continue;
			collectCopyLeaves(v, [...prefix, k], out);
		} else {
			out.push([...prefix, k]);
		}
	}
	return out;
}

function collectCopyFileBindings() {
	const files = [];
	for (const [rel, txt] of sourceByRel.entries()) {
		if (rel.startsWith("copy/") || rel.startsWith("lib/api/") || rel.endsWith(".css")) continue;
		/** @type {Map<string, string[][]>} */
		const bindings = new Map();
		const addBinding = (name, chain) => {
			const list = bindings.get(name) ?? [];
			const sig = chain.join(".");
			if (!list.some((c) => c.join(".") === sig)) list.push(chain);
			bindings.set(name, list);
		};

		// Root copy imports (`import { de, en } from "../copy/..."`).
		for (const m of txt.matchAll(/import\s*\{([^}]+)\}\s*from\s*["'][^"']*\/copy\/[^"']*["']/g)) {
			for (const part of m[1].split(",")) {
				const clean = part.trim().replace(/^type\s+/, "");
				const asMatch = clean.match(/^(\w+)\s+as\s+(\w+)$/);
				const orig = asMatch ? asMatch[1] : clean;
				const local = asMatch ? asMatch[2] : clean;
				if (orig === "de" || orig === "en") addBinding(local, []);
			}
		}

		// Direct bindings from `copy[...]` or `copy.de` / `copy.en`.
		for (const m of txt.matchAll(
			/(?:const|let)\s+([A-Za-z0-9_]+)\s*=\s*(?:\$derived\s*\(\s*)?copy(?:\[[^\]]+\]|\.(?:de|en))((?:\.[A-Za-z0-9_]+)*)/g,
		)) {
			const chain = m[2] ? m[2].slice(1).split(".") : [];
			addBinding(m[1], chain);
		}

		// Propagate derived object aliases (e.g. `const c = t.council;`, `const tr = t.findings.trends;`).
		for (let pass = 0; pass < 4; pass++) {
			for (const m of txt.matchAll(
				/(?:const|let)\s+([A-Za-z0-9_]+)\s*=\s*(?:\$derived\s*\(\s*)?([A-Za-z0-9_]+)((?:\.[A-Za-z0-9_]+)+)\s*\)?\s*[;,]/g,
			)) {
				const baseChains = bindings.get(m[2]);
				if (!baseChains) continue;
				const tail = m[3].slice(1).split(".");
				for (const base of baseChains) addBinding(m[1], [...base, ...tail]);
			}
		}

		// Destructured keys from any bound copy object.
		const destructuredPaths = new Set();
		for (const m of txt.matchAll(
			/(?:const|let)\s*\{([^}]+)\}\s*=\s*(?:\$derived\s*\(\s*)?([A-Za-z0-9_]+)((?:\.[A-Za-z0-9_]+)*)/g,
		)) {
			const baseChains = bindings.get(m[2]);
			if (!baseChains) continue;
			const tail = m[3] ? m[3].slice(1).split(".") : [];
			for (const base of baseChains) {
				const prefix = [...base, ...tail];
				for (const part of m[1].split(",")) {
					const k = part.trim().split(/[:=]/)[0]?.trim();
					if (k && /^[A-Za-z0-9_]+$/.test(k)) destructuredPaths.add([...prefix, k].join("."));
				}
			}
		}

		files.push({ rel, txt, bindings, destructuredPaths });
	}
	return files;
}

test("L1/L2: every exported symbol and type in src/ (outside generated api/) is referenced outside its definition", () => {
	const unused = [];
	for (const [rel, txt] of sourceByRel.entries()) {
		if (!rel.endsWith(".ts") || rel.endsWith(".d.ts") || rel.startsWith("lib/api/")) continue;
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
	assert.deepEqual(unused, [], `Unused exports/types in src/: ${unused.join(", ")}`);
});

test("L1/L2 (parent-qualified): every non-dictionary copy key in copy.de and copy.en is referenced through its parent object", () => {
	const codeFiles = collectCopyFileBindings();
	const unused = [];
	for (const [locale, tree] of [
		["de", copy.de],
		["en", copy.en],
	]) {
		const leaves = collectCopyLeaves(tree);
		assert.ok(leaves.length >= 550, `${locale}: expected >= 550 copy leaves, got ${leaves.length}`);
		for (const leaf of leaves) {
			const fullPath = leaf.join(".");
			const directRe = new RegExp(`copy(?:\\[[^\\]]+\\]|\\.(?:de|en))\\.${leaf.map(escapeRegExp).join("\\.")}\\b`);
			let used = false;
			for (const { txt, bindings, destructuredPaths } of codeFiles) {
				if (destructuredPaths.has(fullPath) || directRe.test(txt)) {
					used = true;
					break;
				}
				for (const [varName, chains] of bindings.entries()) {
					for (const chain of chains) {
						if (chain.length < leaf.length && chain.every((seg, i) => seg === leaf[i])) {
							const rest = leaf.slice(chain.length).map(escapeRegExp).join("\\.");
							if (new RegExp(`\\b${escapeRegExp(varName)}\\.${rest}\\b`).test(txt)) {
								used = true;
								break;
							}
						}
					}
					if (used) break;
				}
				if (used) break;
			}
			if (!used) unused.push(`${locale}: ${fullPath}`);
		}
	}
	assert.deepEqual(unused, [], `Unused copy keys in src/copy/: ${unused.join(", ")}`);
});

test("Review 2 L2: every [data-*] attribute selector in CSS and <style> blocks matches an element or script attribute in src/ or web/_shared/src/", () => {
	const markupAndScripts = [
		...[...sourceByRel.entries()]
			.filter(([rel]) => !rel.endsWith(".css"))
			.map(([, txt]) => txt.replace(/<style[^>]*>[\s\S]*?<\/style>/g, "")),
		...sharedNonCssSources,
	].join("\n");

	const dead = [];
	const seen = new Map();
	for (const [rel, txt] of sourceByRel.entries()) {
		const blocks = rel.endsWith(".css")
			? [txt]
			: [...txt.matchAll(/<style[^>]*>([\s\S]*?)<\/style>/g)].map((m) => m[1]);
		for (const rawBlock of blocks) {
			const block = rawBlock.replace(/\/\*[\s\S]*?\*\//g, "");
			for (const m of block.matchAll(/\[(data-[a-z0-9-]+)(?:[~|^$*]?=[^\]]*)?\]/gi)) {
				const attr = m[1];
				if (!seen.has(attr)) seen.set(attr, rel);
			}
		}
	}
	assert.ok(seen.size >= 10, `Expected >= 10 [data-*] selectors across styles, got ${seen.size}`);

	for (const [attr, rel] of seen.entries()) {
		const re = new RegExp(`(?<![A-Za-z0-9_-])${escapeRegExp(attr)}(?![A-Za-z0-9_-])`);
		if (!re.test(markupAndScripts)) {
			dead.push(`${rel}: [${attr}]`);
		}
	}
	assert.deepEqual(dead, [], `Dead [data-*] CSS selectors: ${dead.join(", ")}`);
});

test("L2: every CSS class in src/styles/ and component <style> blocks is referenced in markup", () => {
	const markup = [
		...[...sourceByRel.entries()]
			.filter(([rel]) => !rel.endsWith(".css"))
			.map(([, txt]) => txt.replace(/<style[^>]*>[\s\S]*?<\/style>/g, "")),
		...sharedNonCssSources,
	].join("\n");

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

test("Review 2 L1: every field on every interface in council-types.ts is read by its view/component", () => {
	const typesSrc = sourceByRel.get("lib/council-types.ts") ?? "";
	const councilViewSrc = sourceByRel.get("views/CouncilView.astro") ?? "";
	const hemicycleSrc = sourceByRel.get("components/CouncilHemicycle.svelte") ?? "";
	const homeCouncilSrc = sourceByRel.get("components/home/HomeCouncilCard.astro") ?? "";

	const membersSection =
		councilViewSrc.match(/data-council-members[\s\S]*?(?=data-council-earlier)/)?.[0] ?? councilViewSrc;
	const stripsSection =
		councilViewSrc.match(/data-council-earlier[\s\S]*?(?=data-council-elsewhere)/)?.[0] ?? councilViewSrc;

	// Map each interface in council-types.ts to the variable names + consumer sections that read it.
	const interfaceConsumers = {
		CouncilSeatRow: { src: `${hemicycleSrc}\n${councilViewSrc}\n${homeCouncilSrc}`, vars: ["row", "item"] },
		CouncilLostGroup: { src: councilViewSrc, vars: ["grp"] },
		CouncilStripGroup: { src: stripsSection, vars: ["grp"] },
		CouncilLegendItem: { src: stripsSection, vars: ["item"] },
		CouncilStripItem: { src: stripsSection, vars: ["strip", "s"] },
		CouncilSourceLink: { src: councilViewSrc, vars: ["src"] },
		CouncilMemberItem: { src: membersSection, vars: ["member"] },
		CouncilChangeRow: { src: membersSection, vars: ["change", "ch"] },
		CouncilMemberGroup: { src: membersSection, vars: ["grp"] },
		ElsewhereCard: { src: councilViewSrc, vars: ["card"] },
		CouncilViewModel: { src: `${councilViewSrc}\n${homeCouncilSrc}`, vars: ["vm"] },
	};

	const unusedFields = [];
	const seenInterfaces = [];
	for (const m of typesSrc.matchAll(/export interface ([A-Za-z0-9_]+)\s*\{([\s\S]*?)\}/g)) {
		const ifaceName = m[1];
		seenInterfaces.push(ifaceName);
		const consumer = interfaceConsumers[ifaceName];
		assert.ok(consumer, `Interface ${ifaceName} in council-types.ts must have a registered consumer check`);
		const fields = [...m[2].matchAll(/readonly\s+([A-Za-z0-9_]+)\s*:/g)].map((fm) => fm[1]);
		assert.ok(fields.length > 0, `Interface ${ifaceName} must declare fields`);
		const varGroup = consumer.vars.join("|");
		for (const field of fields) {
			const re = new RegExp(`\\b(?:${varGroup})\\.${field}\\b`);
			if (!re.test(consumer.src)) {
				unusedFields.push(`${ifaceName}.${field}`);
			}
		}
	}
	assert.ok(seenInterfaces.length >= 10, `Expected >= 10 interfaces in council-types.ts, got ${seenInterfaces.length}`);
	assert.deepEqual(unusedFields, [], `Unread council-types.ts fields: ${unusedFields.join(", ")}`);
});
