// Server-side render tests for BarRow.svelte using Svelte 5's own compiler and server renderer.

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
	const source = await readFile(componentPath, "utf8");
	const compiled = compile(source, {
		filename: componentPath,
		generate: "server",
		css: "injected",
	});
	// Rewrite bare and relative specifiers to file URLs so the compiled SSR module
	// can be imported from memory without creating temporary files.
	const replacements = new Map([
		["svelte/internal/server", import.meta.resolve("svelte/internal/server")],
		["d3-scale", import.meta.resolve("d3-scale")],
		["../lib/format.ts", pathToFileURL(path.join(pkgRoot, "src/lib/format.ts")).href],
	]);
	let code = compiled.js.code;
	for (const [specifier, resolved] of replacements) {
		code = code
			.replaceAll(`'${specifier}'`, JSON.stringify(resolved))
			.replaceAll(`"${specifier}"`, JSON.stringify(resolved));
	}
	const dataUrl = `data:text/javascript;base64,${Buffer.from(code, "utf8").toString("base64")}`;
	const mod = await import(dataUrl);
	return mod.default;
}

test("BarRow renders plain label, short and exact amount, share and proportional SVG bar", async () => {
	const BarRow = await loadBarRow();
	const { body } = render(BarRow, {
		props: {
			label: "Schule und Kultur",
			amount: 10_000_000,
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

test("BarRow renders label as a link when href is given and clamps extreme shares", async () => {
	const BarRow = await loadBarRow();
	const { body } = render(BarRow, {
		props: {
			label: "Innere Verwaltung",
			amount: 845_000,
			share: 0.35,
			href: "/2026/task/area-1/",
		},
	});

	assert.match(body, /<a[^>]*href="\/2026\/task\/area-1\/"[^>]*>Innere Verwaltung<\/a>/);
	assert.ok(body.includes(`845${NBSP}Tsd.${NBSP}€`));
	assert.ok(body.includes(`<span class="sr-only">845.000${NBSP}€</span>`));
	assert.match(body, /<rect[^>]*class="bar-fill[^"]*"[^>]*width="35"/);

	const zero = render(BarRow, {
		props: { label: "Ohne Ausgaben", amount: 0, share: 0 },
	});
	assert.doesNotMatch(zero.body, /class="bar-fill/, "zero share draws no fill bar");
});
