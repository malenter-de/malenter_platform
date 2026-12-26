// @ts-check
import path from "node:path";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";
import { loadCalendarPortalConfigSync } from "./src/lib/api/frozen.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webWorkspaceRoot = path.resolve(__dirname, "..");
const portal = loadCalendarPortalConfigSync();

// https://astro.build/config
export default defineConfig({
	site: portal.site,
	integrations: [svelte()],
	compressHTML: true,
	vite: {
		plugins: [tailwindcss()],
		server: {
			fs: {
				allow: [webWorkspaceRoot],
			},
		},
	},
});
