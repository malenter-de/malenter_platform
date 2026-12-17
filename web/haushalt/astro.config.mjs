// @ts-check
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";

// https://astro.build/config
export default defineConfig({
	site: "https://haushalt.malenter.de",
	integrations: [svelte()],
	// Astro 7 defaults to "jsx", which drops the whitespace between inline
	// expressions; keep the Astro 6 behaviour.
	compressHTML: true,
	build: {
		// Emit every stylesheet as a cacheable CSS file rather than inlining small
		// shared component chunks into every static HTML page.
		inlineStylesheets: "never",
	},
	vite: { plugins: [tailwindcss()] },
});
