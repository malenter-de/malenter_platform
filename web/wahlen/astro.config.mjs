// @ts-check
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";
import { stripSvelteSsrComments } from "web-shared/scripts/live-build";
import wahlenLiveBuild from "./scripts/live-build.mjs";
import { loadWahlenPortalConfigSync } from "./src/lib/portal-config.ts";

const portal = loadWahlenPortalConfigSync();

export default defineConfig({
	site: portal.site,
	integrations: [svelte(), stripSvelteSsrComments(), wahlenLiveBuild({ words: portal.words })],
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
