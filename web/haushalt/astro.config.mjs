// @ts-check
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";

/**
 * Strip Svelte 5 SSR hydration anchor comments (<!--[-->, <!--]-->, <!--[-1-->,
 * <!--[0-->, <!---->) from statically built HTML pages. No Svelte component in
 * this portal hydrates on the client, so these markers add pure parse weight on
 * table- and chart-heavy pages.
 * @returns {import("astro").AstroIntegration}
 */
function stripSvelteSsrComments() {
	const SVELTE_SSR_COMMENT = /<!--(?:\[-?\d*|\])?-->/g;
	/** @param {string} dir */
	async function walkHtml(dir) {
		const entries = await readdir(dir, { withFileTypes: true });
		for (const entry of entries) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				await walkHtml(full);
			} else if (entry.isFile() && entry.name.endsWith(".html")) {
				const raw = await readFile(full, "utf8");
				const cleaned = raw.replace(SVELTE_SSR_COMMENT, "");
				if (cleaned !== raw) {
					await writeFile(full, cleaned, "utf8");
				}
			}
		}
	}
	return {
		name: "strip-svelte-ssr-comments",
		hooks: {
			"astro:build:done": async ({ dir }) => {
				await walkHtml(fileURLToPath(dir));
			},
		},
	};
}

// https://astro.build/config
export default defineConfig({
	site: "https://haushalt.malenter.de",
	integrations: [svelte(), stripSvelteSsrComments()],
	// Astro 7 defaults to "jsx", which drops the whitespace between inline
	// expressions; keep the Astro 6 behaviour.
	compressHTML: true,
	// Externalize component stylesheets into one shared cached bundle so pages
	// neither duplicate inline <style> blocks nor trigger 13-15 render-blocking
	// CSS requests per page (N2, review_1 F8).
	build: { inlineStylesheets: "never" },
	vite: {
		plugins: [tailwindcss()],
		build: { cssCodeSplit: false },
	},
});
