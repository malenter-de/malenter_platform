// Reads built pages in document order: is the first use of a glossary term in running
// text the one that carries the link, and does that link work without script?

import { readdir, readFile } from "node:fs/promises";
import path from "node:path";
import { TERM_PHRASES } from "../../src/lib/terms.ts";
import { decodeHtml } from "./council-dates-html.mjs";

export async function listHtmlFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await listHtmlFiles(full, baseDir)));
		else if (ent.isFile() && ent.name.endsWith(".html")) {
			out.push(path.relative(baseDir, full).split(path.sep).join("/"));
		}
	}
	return out.sort();
}

function escapeRe(value) {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

export function extractRunningTextWithTermMarkers(mainHtml) {
	return decodeHtml(
		mainHtml
			// Strip closed popover bodies first so outer <span data-term="..."> has no nested <span>.
			.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
			// Replace each inline glossary term wrapper with a document-order sentinel token.
			.replace(/<span[^>]*data-term="([^"]+)"[^>]*>[\s\S]*?<\/span>/g, " \uE000TERM:$1\uE001 ")
			// Remove navigation, official source boxes (verbatim document titles), SVG axis labels,
			// headings, table headers, disclosure summaries, controls, badges, and chips.
			.replace(/<nav\b[^>]*>[\s\S]*?<\/nav>/gi, " ")
			.replace(/<aside\b[^>]*\bid="quelle"[^>]*>[\s\S]*?<\/aside>/gi, " ")
			.replace(/<li\b[^>]*class="[^"]*\bearlier-group-chip\b[^"]*"[^>]*>[\s\S]*?<\/li>/gi, " ")
			.replace(
				/<(?:svg|script|style|code|pre|h[1-6]|a|button|summary|th|label|legend|caption)\b[^>]*>[\s\S]*?<\/(?:svg|script|style|code|pre|h[1-6]|a|button|summary|th|label|legend|caption)>/gi,
				" ",
			)
			.replace(
				/<span[^>]*class="[^"]*\b(?:badge|pill|summary-basis|sr-only|eyebrow|top-name|bar-name|coming-kind|folded-pill|csv-meta|col-basis-sub|break-num|wa-file-meta)\b[^"]*"[^>]*>[\s\S]*?<\/span>/gi,
				" ",
			)
			.replace(/<[^>]+>/g, " ")
			.replace(/\s+/g, " ")
			.trim(),
	);
}

function checkNestedInteractiveControls(mainHtml, rel) {
	const errors = [];
	const outerRe = /<(a|button|summary)\b[^>]*>([\s\S]*?)<\/\1>/gi;
	for (const match of mainHtml.matchAll(outerRe)) {
		const tag = match[1].toLowerCase();
		const inner = match[2];
		if (/<(?:a|button)\b/i.test(inner)) {
			errors.push(`${rel}: nested interactive control inside <${tag}>`);
		}
	}
	return errors;
}

function checkTermNoJsLinks(mainHtml, locale, rel) {
	const errors = [];
	const expectedPrefix = locale === "en" ? "/en/glossary/#" : "/glossar/#";
	const strippedPops = mainHtml.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "");
	for (const match of strippedPops.matchAll(/<span[^>]*data-term="([^"]+)"[^>]*>([\s\S]*?)<\/span>/g)) {
		const termId = match[1];
		const inner = match[2];
		const expectedHref = `href="${expectedPrefix}${termId}"`;
		if (!inner.includes("wa-term-link") || !inner.includes(expectedHref)) {
			errors.push(`${rel}: term "${termId}" missing no-JS fallback link ${expectedHref}`);
		}
	}
	return errors;
}

function auditMainGlossaryDocumentOrder(mainHtml, locale, rel) {
	const errors = [...checkNestedInteractiveControls(mainHtml, rel), ...checkTermNoJsLinks(mainHtml, locale, rel)];
	const stream = extractRunningTextWithTermMarkers(mainHtml);
	const phrases = TERM_PHRASES[locale];
	const byLower = new Map(phrases.map((entry) => [entry.phrase.toLowerCase(), entry]));
	const phraseAlt = phrases.map((entry) => escapeRe(entry.phrase)).join("|");
	const combinedRe = new RegExp(
		`\uE000TERM:([a-z0-9-]+)\uE001|(?<![\\p{L}\\p{N}-])(${phraseAlt})(?![\\p{L}\\p{N}-])`,
		"giu",
	);

	const linked = new Set();
	const unlinkedFirst = new Map();

	for (const match of stream.matchAll(combinedRe)) {
		if (match[1]) {
			const id = match[1];
			if (unlinkedFirst.has(id)) {
				errors.push(
					`${rel}: "${unlinkedFirst.get(id)}" (${id}) appeared unlinked in running text before its data-term link`,
				);
			} else if (linked.has(id)) {
				errors.push(`${rel}: term "${id}" was linked more than once in <main>`);
			}
			linked.add(id);
			continue;
		}
		const word = match[2];
		const entry = byLower.get(word.toLowerCase());
		if (!entry) continue;
		if (entry.caseSensitive && word !== entry.phrase) continue;
		if (!linked.has(entry.termId) && !unlinkedFirst.has(entry.termId)) {
			unlinkedFirst.set(entry.termId, word);
		}
	}

	for (const [id, word] of unlinkedFirst.entries()) {
		if (!linked.has(id)) {
			errors.push(`${rel}: unlinked "${word}" (${id}) in running text`);
		}
	}
	return errors;
}

export async function auditBuiltSiteGlossaryOrder(distDir) {
	const allHtmlFiles = await listHtmlFiles(distDir);
	const errors = [];
	for (const rel of allHtmlFiles) {
		if (rel === "404.html" || rel === "glossar/index.html" || rel === "en/glossary/index.html") continue;
		const locale = rel.startsWith("en/") ? "en" : "de";
		const html = await readFile(path.join(distDir, rel), "utf8");
		const main = html.match(/<main\b[^>]*>([\s\S]*?)<\/main>/i)?.[1] ?? "";
		errors.push(...auditMainGlossaryDocumentOrder(main, locale, rel));
	}
	return errors;
}
