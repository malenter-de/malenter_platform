// @ts-check
import { mkdir, writeFile } from "node:fs/promises";
import path from "node:path";
import { fileURLToPath } from "node:url";
import svelte from "@astrojs/svelte";
import tailwindcss from "@tailwindcss/vite";
import { defineConfig } from "astro/config";
import termineLiveBuild from "./scripts/live-build.mjs";
import { loadCalendarData, loadCalendarPortalConfigSync } from "./src/lib/api/frozen.ts";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const webWorkspaceRoot = path.resolve(__dirname, "..");
const portal = loadCalendarPortalConfigSync();

/** Emit the content-hashed static copy of built dates.json under /_data/ (F2). */
/** @returns {import("astro").AstroIntegration} */
function builtDatesSnapshot() {
	return {
		name: "termine-built-dates-snapshot",
		hooks: {
			"astro:build:done": async ({ dir }) => {
				const data = await loadCalendarData();
				const outDir = fileURLToPath(dir);
				const target = path.join(outDir, data.builtDatesUrl.replace(/^\/+/, ""));
				await mkdir(path.dirname(target), { recursive: true });
				await writeFile(target, data.builtDatesJson, "utf8");
			},
		},
	};
}

// https://astro.build/config
export default defineConfig({
	site: portal.site,
	integrations: [svelte(), builtDatesSnapshot(), termineLiveBuild()],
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
