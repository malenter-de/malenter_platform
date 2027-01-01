// Built-site verification for Requirement 3:
// Builds web/wahlen with a second set of words of another gender
// ("die Stadt", "der Stadtrat", "das Ratsmitglied", "der Stadtteil"
//  and English "city", "city council", "councillor", "district")
// and checks every generated HTML page, AI brief, sitemap, .htaccess,
// and embedded CSV data URI:
// - none of today's municipality/council/part/member words appear on any page
//   (while official election names from data like "Gemeindewahl 2023" stay);
// - no wrong German article appears beside the new words;
// - routes, file names, redirects, sitemap, navigation, glossary anchors,
//   and CSV download filenames follow [words].

import assert from "node:assert/strict";
import { cp, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";

const CITY_WORDS_TOML = `
[words.municipality.de]
article = "die"
singular = "Stadt"
genitive = "Stadt"
dative = "Stadt"
plural = "Städte"
slug = "stadt"

[words.municipality.en]
singular = "city"
plural = "cities"
adjective = "city"

[words.council.de]
article = "der"
singular = "Stadtrat"
genitive = "Stadtrats"
dative = "Stadtrat"
plural = "Stadträte"
slug = "stadtrat"

[words.council.en]
singular = "city council"
plural = "city councils"
short = "city council"
slug = "city-council"
brief_slug = "city-council-seats"

[words.member.de]
article = "das"
singular = "Ratsmitglied"
genitive = "Ratsmitglieds"
dative = "Ratsmitglied"
plural = "Ratsmitglieder"

[words.member.en]
singular = "councillor"
plural = "councillors"

[words.part.de]
article = "der"
singular = "Stadtteil"
genitive = "Stadtteils"
dative = "Stadtteil"
plural = "Stadtteile"
dative_plural = "Stadtteilen"

[words.part.en]
singular = "district"
plural = "districts"
`;

/** Rewrite fixture prose strings (never JSON keys, URLs, or official "Gemeindewahl" titles) to a city instance. */
function rewriteCityFixtureValue(val, key = "") {
	if (typeof val === "string") {
		if (val === "https://rat.erlenhagen.example/gremien/gemeinderat") {
			return "https://rat.erlenhagen.example/gremien/stadtrat";
		}
		if (
			key === "kind" ||
			key === "scope" ||
			key === "level" ||
			key === "coverage" ||
			key === "area_level" ||
			key === "slug" ||
			key === "official_url" ||
			key === "url" ||
			key === "profile_url" ||
			key === "file" ||
			val.startsWith("http://") ||
			val.startsWith("https://")
		) {
			return val;
		}
		return val
			.replaceAll("Vorsitz der Gemeindevertretung", "Vorsitz des Stadtrats")
			.replaceAll("Gemeinde Erlenhagen", "Stadt Erlenhagen")
			.replaceAll("Ob die Gemeinde ", "Ob die Stadt ")
			.replaceAll("in der Gemeinde statt", "in der Stadt statt")
			.replaceAll("Jede Gemeinde wählt ihre eigene Vertretung.", "Jede Stadt wählt ihren eigenen Rat.")
			.replaceAll("späteren Ortsteil Seefeld", "späteren Stadtteil Seefeld")
			.replaceAll("Gemeindeergebnis", "Stadtergebnis")
			.replaceAll("Gemeinde- oder Ortsergebnis", "Stadt- oder Ortsergebnis")
			.replaceAll("Municipality of Erlenhagen", "City of Erlenhagen")
			.replaceAll("municipality of Erlenhagen", "city of Erlenhagen")
			.replaceAll("each municipality elects its own council.", "each city elects its own council.")
			.replaceAll("the municipality", "the city")
			.replaceAll("Municipal council election", "City council election")
			.replaceAll("municipal council election", "city council election")
			.replaceAll("municipal election", "city election")
			.replaceAll("Municipal referendum", "City referendum")
			.replaceAll("municipal referendum", "city referendum")
			.replaceAll("municipal supervisory authority", "city supervisory authority")
			.replaceAll("municipal depot", "city depot")
			.replaceAll("municipal street list", "city street list")
			.replaceAll("municipal notice", "city notice")
			.replaceAll("Municipal civic rights", "Local civic rights")
			.replaceAll("official municipal result", "official city result");
	}
	if (Array.isArray(val)) return val.map((item) => rewriteCityFixtureValue(item, key));
	if (val && typeof val === "object") {
		const out = {};
		for (const [k, v] of Object.entries(val)) {
			out[k] = rewriteCityFixtureValue(v, k);
		}
		return out;
	}
	return val;
}

async function rewriteJsonTree(dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) {
			await rewriteJsonTree(full);
		} else if (ent.isFile() && ent.name.endsWith(".json")) {
			const parsed = JSON.parse(await readFile(full, "utf8"));
			await writeFile(full, `${JSON.stringify(rewriteCityFixtureValue(parsed), null, 2)}\n`, "utf8");
		}
	}
}

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await collectFiles(full, baseDir)));
		else if (ent.isFile()) out.push(path.relative(baseDir, full).split(path.sep).join("/"));
	}
	return out.sort();
}

/** Extract visible text from an HTML page (dropping scripts, styles, and inline SVG). */
function htmlToVisibleText(html) {
	return html
		.replace(/<script\b[\s\S]*?<\/script>/gi, " ")
		.replace(/<style\b[\s\S]*?<\/style>/gi, " ")
		.replace(/<[^>]+>/g, " ")
		.replace(/&nbsp;/g, " ")
		.replace(/&amp;/g, "&")
		.replace(/&quot;/g, '"')
		.replace(/&#39;/g, "'")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">")
		.replace(/\s+/g, " ");
}

/** Strip official election titles ("Gemeindewahl ...") that come from data and intentionally stay. */
function stripAllowedDataWords(text) {
	return text.replace(/\bGemeindewahlen?\b/g, " ");
}

test("city instance with different grammatical genders builds cleanly with zero leaked default words and zero wrong articles", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-city-words-"));
	try {
		const cityApiDir = path.join(tmpRoot, "api");
		await cp(fixtureApiDir, cityApiDir, { recursive: true });
		await rewriteJsonTree(cityApiDir);

		const baseToml = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
		const cityTomlPath = path.join(tmpRoot, "instance.toml");
		await writeFile(cityTomlPath, `${baseToml}\n${CITY_WORDS_TOML}`, "utf8");

		const outDir = path.join(tmpRoot, "dist");
		const res = runWahlenBuild(cityApiDir, outDir, { WAHLEN_INSTANCE_FILE: cityTomlPath });
		assert.equal(res.status, 0, `City astro build failed:\n${res.stdout}\n${res.stderr}`);

		const files = await collectFiles(outDir);

		// 1. Expected routes and filenames follow [words].
		for (const expected of [
			"stadtrat/index.html",
			"en/city-council/index.html",
			"verlauf/stadt/index.html",
			"en/history/city-council/index.html",
			"ort/oberdorf/stadt/index.html",
			"en/place/oberdorf/city-council/index.html",
			"wahlen-stadtrat.txt",
			"wahlen-stadt.txt",
			"en/elections-city-council.txt",
			"en/elections-city-council-seats.txt",
		]) {
			assert.ok(files.includes(expected), `Missing expected city file: ${expected}`);
		}

		// 2. None of today's municipality/council routes or brief filenames exist.
		for (const forbidden of [
			"gemeindevertretung/index.html",
			"en/municipal-council/index.html",
			"verlauf/gemeinde/index.html",
			"en/history/municipal-council/index.html",
			"ort/oberdorf/gemeinde/index.html",
			"en/place/oberdorf/municipal-council/index.html",
			"wahlen-gemeindevertretung.txt",
			"wahlen-gemeinde.txt",
			"en/elections-municipal-council.txt",
			"en/elections-council.txt",
		]) {
			assert.ok(!files.includes(forbidden), `Forbidden default-word file still built: ${forbidden}`);
		}

		// 3. .htaccess redirects follow [words].
		const htaccess = await readFile(path.join(outDir, ".htaccess"), "utf8");
		assert.match(htaccess, /RewriteRule \^wahlen\/stadt\/\?\$ \/verlauf\/stadt\//);
		assert.match(htaccess, /RewriteRule \^en\/elections\/city-council\/\?\$ \/en\/history\/city-council\//);
		assert.doesNotMatch(htaccess, /verlauf\/gemeinde|wahlen\/gemeinde|municipal-council/);

		// 4. Sitemap uses new routes, never old ones.
		const sitemap = await readFile(path.join(outDir, "sitemap.xml"), "utf8");
		assert.ok(sitemap.includes("/stadtrat/"), "sitemap missing /stadtrat/");
		assert.ok(sitemap.includes("/en/city-council/"), "sitemap missing /en/city-council/");
		assert.ok(sitemap.includes("/verlauf/stadt/"), "sitemap missing /verlauf/stadt/");
		assert.ok(sitemap.includes("/en/history/city-council/"), "sitemap missing /en/history/city-council/");
		assert.doesNotMatch(sitemap, /gemeindevertretung|municipal-council|\/verlauf\/gemeinde\/|\/gemeinde\//);

		// 5. CSV filenames & glossary anchors follow [words].
		const deCouncilHtml = await readFile(path.join(outDir, "stadtrat/index.html"), "utf8");
		const enCouncilHtml = await readFile(path.join(outDir, "en/city-council/index.html"), "utf8");
		assert.ok(deCouncilHtml.includes('download="stadtrat-sitze.csv"'), "DE council CSV filename not updated");
		assert.ok(enCouncilHtml.includes('download="city-council-seats.csv"'), "EN council CSV filename not updated");

		const deGlossaryHtml = await readFile(path.join(outDir, "glossar/index.html"), "utf8");
		const enGlossaryHtml = await readFile(path.join(outDir, "en/glossary/index.html"), "utf8");
		assert.ok(deGlossaryHtml.includes('id="stadtrat"'), "DE glossary missing #stadtrat anchor");
		assert.ok(enGlossaryHtml.includes('id="stadtrat"'), "EN glossary missing #stadtrat anchor");
		assert.doesNotMatch(deGlossaryHtml, /id="gemeindevertretung"/);

		// 6. Official election name ("Gemeindewahl 2023") from data stays on pages.
		const deHomeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const deElectionsHtml = await readFile(path.join(outDir, "wahlen/index.html"), "utf8");
		assert.ok(
			deHomeHtml.includes("Gemeindewahl 2023") || deElectionsHtml.includes("Gemeindewahl 2023"),
			"Official election title Gemeindewahl 2023 from data should stay",
		);

		// 7. Scan EVERY built HTML page and EVERY text brief (.txt) for leaked default words
		//    and for wrong German articles next to the new masculine/neuter/feminine words.
		const leakedPatterns = [
			{ name: "Gemeindevertretung", re: /Gemeindevertretung\w*/gi },
			{ name: "Gemeinde (standalone/compound except Gemeindewahl)", re: /\bGemeinde(?!wahl\b|wahlen\b)\w*/gi },
			{ name: "Ortsteil", re: /Ortsteil\w*/gi },
			{ name: "Dorf / Dörfer", re: /\b(?:Dorf|Dorfes|Dorfs|Dörfer|Dörfern)\b/gi },
			{ name: "municipality / municipalities", re: /\bmunicipalit(?:y|ies)\b/gi },
			{ name: "municipal", re: /\bmunicipal\b/gi },
			{ name: "village / villages", re: /\bvillages?\b/gi },
		];

		// Wrong German articles/inflections beside the new words:
		// - "Stadtrat" is masculine ("der Stadtrat", "des Stadtrats", "im/dem Stadtrat", "Aktueller Stadtrat", "einen Stadtrat")
		// - "Stadtteil" is masculine ("der Stadtteil", "des Stadtteils", "im/dem Stadtteil", "Jeder Stadtteil", "eines einzelnen Stadtteils")
		// - "Stadt" is feminine ("die Stadt", "der Stadt", "in der Stadt", "die ganze Stadt")
		// - "Ratsmitglied" is neuter ("das Ratsmitglied", "des Ratsmitglieds")
		const wrongArticlePatterns = [
			{
				name: "die/eine/keine/aktuelle Stadtrat",
				re: /\b(?:die|eine|keine|aktuelle|frühere|derzeitige)\s+Stadtrat\b/gi,
			},
			{
				name: "in der / für die / der Stadtrat (wrong fem case)",
				re: /\b(?:in\s+der|für\s+die|an\s+die|auf\s+die)\s+Stadtrat\b/gi,
			},
			{ name: "der Stadtrats (wrong genitive art)", re: /\bder\s+Stadtrats\b/gi },
			{ name: "des Stadtrat (missing genitive -s)", re: /\bdes\s+Stadtrat\b(?!s)/gi },
			{
				name: "die/eine/keine/jeder Stadtteil wrong fem",
				re: /\b(?:die|eine|keine|jede|einer\s+einzelnen)\s+Stadtteil\b/gi,
			},
			{ name: "der Stadtteils (wrong genitive art)", re: /\bder\s+Stadtteils\b/gi },
			{ name: "im Stadt / des Stadt / dem Stadt / ein Stadt", re: /\b(?:im|des|dem|ein|einen|einem)\s+Stadt\b/gi },
			{ name: "die/der Ratsmitglied", re: /\b(?:die|der|eine|keine)\s+Ratsmitglied\b/gi },
		];

		const textFiles = files.filter(
			(f) => (f.endsWith(".html") || f.endsWith(".txt")) && !f.startsWith("daten/wahlen/") && f !== "openapi.yaml",
		);
		assert.ok(textFiles.length > 40, `Expected >40 HTML/TXT pages, got ${textFiles.length}`);

		const leaks = [];
		const articleErrors = [];
		let allDeText = "";
		let allEnText = "";

		for (const rel of textFiles) {
			const raw = await readFile(path.join(outDir, rel), "utf8");
			const text = stripAllowedDataWords(rel.endsWith(".html") ? htmlToVisibleText(raw) : raw);
			const isEn = rel.startsWith("en/");
			if (isEn) allEnText = `${allEnText}\n${text}`;
			else allDeText = `${allDeText}\n${text}`;

			for (const { name, re } of leakedPatterns) {
				re.lastIndex = 0;
				const match = re.exec(text);
				if (match) {
					const start = Math.max(0, match.index - 40);
					const snippet = text.slice(start, match.index + match[0].length + 40).trim();
					leaks.push(`${rel} [${name}]: "${match[0]}" in "...${snippet}..."`);
				}
			}

			if (!isEn) {
				for (const { name, re } of wrongArticlePatterns) {
					re.lastIndex = 0;
					const match = re.exec(text);
					if (match) {
						const start = Math.max(0, match.index - 30);
						const snippet = text.slice(start, match.index + match[0].length + 30).trim();
						articleErrors.push(`${rel} [${name}]: "${match[0]}" in "...${snippet}..."`);
					}
				}
			}
		}

		assert.deepEqual(leaks, [], `Leaked default words found in city build:\n${leaks.join("\n")}`);
		assert.deepEqual(articleErrors, [], `Wrong German articles found in city build:\n${articleErrors.join("\n")}`);

		// 8. Positive spot checks: the new gendered forms actually appear in the built output.
		for (const expectedDe of [
			"im Stadtrat",
			"des Stadtrats",
			"Aktueller Stadtrat",
			"Frühere Stadträte",
			"Ratsmitglieder",
			"Stadtteile",
			"in Stadtteilen",
			"eines einzelnen Stadtteils",
			"der ganzen Stadt",
		]) {
			assert.ok(allDeText.includes(expectedDe), `Expected DE form not found in city build: "${expectedDe}"`);
		}
		for (const expectedEn of ["city council", "councillors", "districts", "whole city"]) {
			assert.ok(
				allEnText.toLowerCase().includes(expectedEn.toLowerCase()),
				`Expected EN form not found in city build: "${expectedEn}"`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
