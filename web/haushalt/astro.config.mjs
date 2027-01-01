// @ts-check
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";
import { stripSvelteSsrComments } from "web-shared/scripts/live-build";
import { liveBuildArtifacts } from "./scripts/live-build.mjs";
import { loadPortalConfigSync } from "./src/lib/api/instance.ts";

const portal = loadPortalConfigSync();

// https://astro.build/config
export default defineConfig({
	site: portal.site,
	integrations: [svelte(), stripSvelteSsrComments(), liveBuildArtifacts()],
	// Astro 7 defaults to "jsx", which drops the whitespace between inline
	// expressions; keep the Astro 6 behaviour.
	compressHTML: true,
	vite: {
		plugins: [tailwindcss()],
	},
});
