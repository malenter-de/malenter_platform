// Fast unit tests for hh-ui-leftovers (Brief items 3, 4, 6 and open findings).

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";
import { buildRingAnswerSentence } from "../src/lib/ring-answer.ts";
import { annotateTextWithTerms, createSectionTermTracker } from "../src/lib/terms.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

async function compileSvelteToDataUrl(filePath, extraRewrites = {}) {
	const source = await readFile(filePath, "utf8");
	const compiled = compile(source, { filename: filePath, generate: "server", css: "injected" });
	let code = compiled.js.code;
	const replacements = {
		"svelte/internal/server": import.meta.resolve("svelte/internal/server"),
		...extraRewrites,
	};
	for (const [spec, resolved] of Object.entries(replacements)) {
		code = code.replaceAll(`'${spec}'`, JSON.stringify(resolved)).replaceAll(`"${spec}"`, JSON.stringify(resolved));
	}
	return `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
}

test("Brief 3 (unit): annotateTextWithTerms binds adjacent brackets and sentence punctuation to the Term popover", async () => {
	const tracker = createSectionTermTracker("de", "punct-test");
	const segs = annotateTextWithTerms(
		"Größter Posten: Personal (71 % von 2,8 Mio. €, 2024, vorläufiges Ergebnis).",
		tracker,
	);
	const termSeg = segs.find((s) => s.kind === "term");
	assert.ok(termSeg, "expected vorlaeufiges-ergebnis term");
	assert.equal(termSeg.term.label, "vorläufiges Ergebnis", "button label stays clean without punctuation");
	assert.equal(termSeg.term.trailingPunct, ").", "closing bracket and full stop must bind to the term");

	const rebuilt = segs
		.map((s) =>
			s.kind === "text" ? s.value : `${s.term.leadingPunct ?? ""}${s.term.label}${s.term.trailingPunct ?? ""}`,
		)
		.join("");
	assert.equal(rebuilt, "Größter Posten: Personal (71 % von 2,8 Mio. €, 2024, vorläufiges Ergebnis).");

	// Leading opening bracket and trailing comma/period also bind to their term.
	const segs2 = annotateTextWithTerms("Im (Ergebnisplan), siehe Aufwendungen.", tracker);
	const planTerm = segs2.find((s) => s.kind === "term" && s.term.termId === "ergebnisplan");
	const expTerm = segs2.find((s) => s.kind === "term" && s.term.termId === "aufwendungen");
	assert.ok(planTerm && expTerm);
	assert.equal(planTerm.term.leadingPunct, "(");
	assert.equal(planTerm.term.trailingPunct, "),");
	assert.equal(expTerm.term.trailingPunct, ".");

	// Ring answer runs preserve the bound punctuation on the term run.
	const answer = buildRingAnswerSentence({
		locale: "de",
		fiscalYear: 2024,
		isActual: true,
		isProvisional: true,
		measure: "expenses",
		total: 2_800_000,
		parts: [
			{ label: "Personal", amount: 2_000_000, share: 2 / 2.8 },
			{ label: "Sachkosten", amount: 800_000, share: 0.8 / 2.8 },
		],
		termSectionPrefix: "ring-punct",
	});
	const provRun = answer.runs.find((r) => r.term?.termId === "vorlaeufiges-ergebnis");
	assert.ok(provRun?.term, "ring answer should carry vorlaeufiges-ergebnis term");
	assert.equal(provRun.term.trailingPunct, ").");

	// Rendered Term.svelte keeps the trailing punctuation inside the non-breaking .term-inline wrapper,
	// outside the button label so the accessible name stays clean.
	const termUrl = await compileSvelteToDataUrl(path.join(pkgRoot, "src/components/Term.svelte"));
	const Term = (await import(termUrl)).default;
	const { body } = render(Term, { props: { data: termSeg.term } });
	assert.match(body, /class="term-inline[^"]*has-punct/, "Term with punctuation must mark .term-inline.has-punct");
	assert.match(body, /<span class="term-punct[^"]*">\)\.<\/span>/, "trailing punctuation renders inside .term-inline");
	assert.match(body, />vorläufiges Ergebnis<\/button>/, "button text stays clean without whitespace or punctuation");
});
