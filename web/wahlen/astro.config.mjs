// @ts-check
import { readdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";
import wahlenLiveBuild from "./scripts/live-build.mjs";
import { loadWahlenPortalConfigSync } from "./src/lib/portal-config.ts";

const portal = loadWahlenPortalConfigSync();

/**
 * Strip Svelte 5 SSR hydration anchor comments from statically built HTML.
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

export default defineConfig({
	site: portal.site,
	integrations: [svelte(), stripSvelteSsrComments(), wahlenLiveBuild()],
	compressHTML: true,
	vite: {
		plugins: [tailwindcss()],
		build: {
			// Keep bundled page scripts as self-hosted external modules under `/_astro/`
			// so CSP script-src hashes cover ThemeScript only.
			assetsInlineLimit: (filePath) => (filePath.endsWith(".js") ? false : undefined),
		},
	},
});
