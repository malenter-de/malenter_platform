// Server-side render tests for BarRow.svelte using Svelte 5's own compiler and server renderer.
// Also verifies that BarRow imports no catalogue, locale module, or formatter.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath, pathToFileURL } from "node:url";
import { compile } from "svelte/compiler";
import { render } from "svelte/server";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const componentPath = path.join(pkgRoot, "src/components/BarRow.svelte");
const NBSP = "\u00A0";

async function loadBarRow() {
	const termPath = path.join(pkgRoot, "src/components/Term.svelte");
	const termCompiled = compile(await readFile(termPath, "utf8"), {
		filename: termPath,
		generate: "server",
		css: "injected",
	});
	const svelteServerUrl = import.meta.resolve("svelte/internal/server");
	const termCode = termCompiled.js.code
		.replaceAll("'svelte/internal/server'", JSON.stringify(svelteServerUrl))
		.replaceAll('"svelte/internal/server"', JSON.stringify(svelteServerUrl));
	const termUrl = `data:text/javascript;base64,${Buffer.from(termCode, "utf8").toString("base64")}`;

	const source = await readFile(componentPath, "utf8");
	const compiled = compile(source, {
		filename: componentPath,
		generate: "server",
		css: "injected",
	});
	// Rewrite bare specifiers to file URLs so the compiled SSR module
	// can be imported from memory without creating temporary files.
	const replacements = new Map([
		["svelte/internal/server", svelteServerUrl],
		["d3-scale", import.meta.resolve("d3-scale")],
		["./Term.svelte", termUrl],
	]);
	let code = compiled.js.code;
	code = code.replace(/(from\s+)["'](\.[^"']+\.ts)["']/g, (_, from, relSpec) => {
		const target = path.resolve(path.dirname(componentPath), relSpec);
		return `${from}${JSON.stringify(pathToFileURL(target).href)}`;
	});
	for (const [specifier, resolved] of replacements) {
		code = code
			.replaceAll(`'${specifier}'`, JSON.stringify(resolved))
			.replaceAll(`"${specifier}"`, JSON.stringify(resolved));
	}
	const dataUrl = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	const mod = await import(dataUrl);
	return mod.default;
}

test("BarRow imports no catalogue, locale module or formatter", async () => {
	const source = await readFile(componentPath, "utf8");
	assert.doesNotMatch(source, /from\s+["'][^"']*(?:copy|i18n|format)/);
});

test("BarRow renders plain label, pre-formatted amounts, share and proportional SVG bar", async () => {
	const BarRow = await loadBarRow();
	const { body } = render(BarRow, {
		props: {
			label: "Schule und Kultur",
			amountShort: `10,0${NBSP}Mio.${NBSP}€`,
			amountExact: `10.000.000${NBSP}€`,
			shareLabel: `50,0${NBSP}%`,
			share: 0.5,
		},
	});

	assert.match(body, /<span class="bar-name[^"]*">Schule und Kultur<\/span>/);
	assert.doesNotMatch(body, /<a\b/);
	assert.ok(body.includes(`10,0${NBSP}Mio.${NBSP}€`), "short amount should be rendered");
	assert.ok(body.includes(`<span class="sr-only">10.000.000${NBSP}€</span>`), "exact amount must be accessible text");
	assert.ok(body.includes(`50,0${NBSP}%`), "share in percent should be rendered");
	assert.match(body, /<svg[^>]*aria-hidden="true"/, "decorative SVG bar must carry aria-hidden");
	assert.match(body, /<rect[^>]*class="bar-fill[^"]*"[^>]*width="50"/, "bar width must match share");
});

test("BarRow renders link, labelLang attribute for English pages, and clamps zero share", async () => {
	const BarRow = await loadBarRow();
	const { body } = render(BarRow, {
		props: {
			label: "Innere Verwaltung",
			labelLang: "de",
			amountShort: `€845${NBSP}thousand`,
			amountExact: "€845,000",
			shareLabel: "35.0%",
			share: 0.35,
			href: "/en/2026/task/area-1/",
		},
	});

	assert.match(body, /<a[^>]*href="\/en\/2026\/task\/area-1\/"[^>]*lang="de"[^>]*>Innere Verwaltung<\/a>/);
	assert.ok(body.includes(`€845${NBSP}thousand`));
	assert.ok(body.includes('<span class="sr-only">€845,000</span>'));
	assert.ok(body.includes("35.0%"));
	assert.match(body, /<rect[^>]*class="bar-fill[^"]*"[^>]*width="35"/);

	const plainLang = render(BarRow, {
		props: {
			label: "Ohne Zuordnung",
			labelLang: "de",
			amountShort: "€0",
			amountExact: "€0",
			shareLabel: "0.0%",
			share: 0,
		},
	});
	assert.match(plainLang.body, /<span class="bar-name[^"]*"[^>]*lang="de">Ohne Zuordnung<\/span>/);
	assert.doesNotMatch(plainLang.body, /class="bar-fill/, "zero share draws no fill bar");
});

test("BarRow scales bar-fill-scaled to maxShare, renders stretched-link CSS with one link per row, optional segmentNumber, and printedLabel", async () => {
	const BarRow = await loadBarRow();
	const { body, head } = render(BarRow, {
		props: {
			label: "Staff",
			printedLabel: "Personalaufwendungen",
			printedLabelLang: "de",
			amountShort: "€2.5 million",
			amountExact: "€2,500,000",
			shareLabel: "25.0%",
			share: 0.25,
			maxShare: 0.5,
			href: "/en/2026/task/area-1/#bild",
			colorSlot: "2",
			segmentNumber: 2,
		},
	});

	assert.match(body, /class="bar-row\s+slot-2\s+has-link\b/, "linked row carries has-link");
	assert.match(body, /<span\b[^>]*data-bar-num[^>]*>2<\/span>/, "small segment number rendered");
	assert.match(
		body,
		/<span class="bar-printed[^"]*">\(<span lang="de">Personalaufwendungen<\/span>\)<\/span>/,
		"printed German label rendered with lang=de",
	);
	assert.equal([...body.matchAll(/<a\b/gi)].length, 1, "strictly one focusable link per row");
	assert.doesNotMatch(body, /bar-fill-share/, "ring form draws no bar (bar-fill-share removed)");
	assert.match(
		body,
		/<rect[^>]*class="bar-fill bar-fill-scaled[^"]*"[^>]*width="50"/,
		"bars-mode bar scales to maxShare",
	);
	assert.match(
		body,
		/<span\b[^>]*class="bar-arrow[^"]*"[^>]*aria-hidden="true"[^>]*>›<\/span>/,
		"linked row shows arrow",
	);
	assert.match(
		body,
		/<span\b[^>]*class="bar-share[^"]*"(?![^>]*aria-hidden="true")[^>]*>25\.0%<\/span>/,
		"share is readable by screen readers",
	);
	assert.match(head, /\.bar-track-wrap[^{]*\{[^}]*display\s*:\s*none/s, "bars hidden by default in ring form");
	assert.match(head, /\.bar-row[^{]*\{[^}]*position\s*:\s*relative/s, "row establishes positioning context");
	assert.match(
		head,
		/\.bar-link[^{]*::after\s*\{[^}]*position\s*:\s*absolute[^}]*inset\s*:\s*0/s,
		"stretched link covers entire row",
	);
});
