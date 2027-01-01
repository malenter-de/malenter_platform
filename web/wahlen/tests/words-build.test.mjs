// Built-site verification for Requirement 3 (H1 + M1):
// Builds web/wahlen with a second set of words of another gender
// ("die Stadt", "der Stadtrat", "das Ratsmitglied", "der Stadtteil"
//  and English "city", "city council", "councillor", "district")
// and checks every generated HTML page (visible text AND reader-facing HTML
// attributes: meta description, aria-label, title, alt, placeholder, download),
// AI brief, sitemap, .htaccess, and embedded CSV data URI:
// - rewrites ONLY instance-authored fixture prose (never package-shipped
//   sentences such as reference_areas.toml or line-break reasons);
// - none of today's municipality/council/member/part words appear anywhere
//   (while official DE election names from data like "Gemeindewahl 2023" stay);
// - every determiner/article before any declared German noun matches its
//   declared grammatical gender and case;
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

/**
 * Rewrite ONLY instance-authored fixture prose (source titles, member roles,
 * direct-vote texts, gap notes, street-list notes) to a city instance.
 * Package-shipped sentences (reference_areas.toml, line-break reasons,
 * anomaly/check reasons) are already area-neutral and stay untouched.
 */
function rewriteInstanceAuthoredFixtureValue(val, key = "") {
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
			.replaceAll("späteren Ortsteil Seefeld", "späteren Stadtteil Seefeld")
			.replaceAll("Zweitquelle Gemeindeergebnis", "Zweitquelle Stadtergebnis")
			.replaceAll("Gemeindeergebnis Erlenhagen", "Stadtergebnis Erlenhagen")
			.replaceAll("amtliches Gemeindeergebnis", "amtliches Stadtergebnis")
			.replaceAll("Municipality of Erlenhagen", "City of Erlenhagen")
			.replaceAll("municipality of Erlenhagen", "city of Erlenhagen")
			.replaceAll("Whether the municipality ", "Whether the city ")
			.replaceAll("in the municipality.", "in the city.")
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
	if (Array.isArray(val)) return val.map((item) => rewriteInstanceAuthoredFixtureValue(item, key));
	if (val && typeof val === "object") {
		const out = {};
		for (const [k, v] of Object.entries(val)) {
			out[k] = rewriteInstanceAuthoredFixtureValue(v, k);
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
			await writeFile(full, `${JSON.stringify(rewriteInstanceAuthoredFixtureValue(parsed), null, 2)}\n`, "utf8");
		}
	}
}

/**
 * Inject the two M1 package-shipped reasons (other-authority postal votes on
 * an option comparison, and joint/cross-authority postal district on
 * second_source check) into the city fixture's bundestagswahl-2025 answer so
 * the city build proves they render neutrally on pages and AI briefs.
 */
async function injectNeutralPackageReasons(apiDir) {
	const btwPath = path.join(apiDir, "v1/elections/039990001001/elections/bundestagswahl-2025.json");
	const btw = JSON.parse(await readFile(btwPath, "utf8"));
	const secondVote = btw.result.find((c) => c.kind === "second_vote");
	const lastOpt = secondVote?.options?.at(-1);
	if (lastOpt) {
		lastOpt.comparison = {
			with: null,
			points: null,
			previous_share_percent: null,
			votes: null,
			reason: {
				de: "Briefwahlstimmen anderer Kommunen sind enthalten; Anteile und Wahlbeteiligung werden nicht berechnet.",
				en: "Postal votes from other local authorities are included; shares and turnout are not calculated.",
			},
		};
	}
	const secondSource = btw.checks.find((c) => c.name === "second_source");
	if (secondSource) {
		secondSource.passed = null;
		secondSource.status = "not_compared";
		secondSource.note = "not compared: lsn-btw25 second_vote: joint postal district or shared across local authorities";
		secondSource.reason = {
			de: "Zweitstimme: gemeinsamer oder kommunenübergreifender Briefwahlbezirk.",
			en: "Second vote: joint postal district or shared across local authorities.",
		};
	}
	await writeFile(btwPath, `${JSON.stringify(btw, null, 2)}\n`, "utf8");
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

function decodeHtmlEntities(text) {
	return text
		.replace(/&nbsp;/g, " ")
		.replace(/&amp;/g, "&")
		.replace(/&quot;/g, '"')
		.replace(/&#39;/g, "'")
		.replace(/&lt;/g, "<")
		.replace(/&gt;/g, ">");
}

/** Extract visible text AND reader-facing HTML attributes (meta description, aria-label, title, alt, placeholder, download). */
function htmlToReaderTexts(html) {
	const stripped = html.replace(/<script\b[\s\S]*?<\/script>/gi, " ").replace(/<style\b[\s\S]*?<\/style>/gi, " ");

	const chunks = [decodeHtmlEntities(stripped.replace(/<[^>]+>/g, " ")).replace(/\s+/g, " ")];

	for (const m of stripped.matchAll(/<meta\b[^>]*\bname=["']description["'][^>]*\bcontent=["']([^"']*)["'][^>]*>/gi)) {
		chunks.push(decodeHtmlEntities(m[1]));
	}
	for (const m of stripped.matchAll(/<meta\b[^>]*\bcontent=["']([^"']*)["'][^>]*\bname=["']description["'][^>]*>/gi)) {
		chunks.push(decodeHtmlEntities(m[1]));
	}
	for (const m of stripped.matchAll(/\b(?:aria-label|title|alt|placeholder|download)=["']([^"']*)["']/gi)) {
		chunks.push(decodeHtmlEntities(m[1]));
	}
	return chunks;
}

/** Strip official election titles ("Gemeindewahl ...") that come from data and intentionally stay. */
function stripAllowedDataWords(text) {
	return text.replace(/\bGemeindewahlen?\b/g, " ");
}

const DE_LEAKED_PATTERNS = [
	{ name: "Gemeindevertretung", re: /Gemeindevertretung\w*/gi },
	{ name: "Gemeinde (except Gemeindewahl)", re: /\bGemeinde(?!wahl\b|wahlen\b)\w*/gi },
	{ name: "Ortsteil", re: /Ortsteil\w*/gi },
	{ name: "Dorf / Dörfer", re: /\b(?:Dorf|Dorfes|Dorfs|Dörfer|Dörfern)\b/gi },
	{ name: "Mitglied / Mitglieder", re: /\bMitglied(?:er|ern|s|es)?\b/gi },
];

const EN_LEAKED_PATTERNS = [
	{ name: "Gemeindevertretung", re: /Gemeindevertretung\w*/gi },
	{ name: "Gemeinde (except Gemeindewahl)", re: /\bGemeinde(?!wahl\b|wahlen\b)\w*/gi },
	{ name: "Ortsteil", re: /Ortsteil\w*/gi },
	{ name: "Dorf / Dörfer", re: /\b(?:Dorf|Dorfes|Dorfs|Dörfer|Dörfern)\b/gi },
	{ name: "municipality / municipalities", re: /\bmunicipalit(?:y|ies)\b/gi },
	{ name: "municipal", re: /\bmunicipal\b/gi },
	{ name: "village / villages", re: /\bvillages?\b/gi },
	{ name: "member / members", re: /\bmembers?\b/gi },
];

// All German determiners, possessives, preposition contractions, and inflected
// adjectives that signal gender/case before a noun.
const DETERMINER_WORDS = new Set([
	"der",
	"die",
	"das",
	"des",
	"dem",
	"den",
	"ein",
	"eine",
	"einer",
	"eines",
	"einem",
	"einen",
	"kein",
	"keine",
	"keiner",
	"keines",
	"keinem",
	"keinen",
	"sein",
	"seine",
	"seiner",
	"seines",
	"seinem",
	"seinen",
	"ihr",
	"ihre",
	"ihrer",
	"ihres",
	"ihrem",
	"ihren",
	"dieser",
	"diese",
	"dieses",
	"diesem",
	"diesen",
	"jeder",
	"jede",
	"jedes",
	"jedem",
	"jeden",
	"im",
	"am",
	"zum",
	"zur",
	"vom",
	"beim",
	"aktueller",
	"aktuelle",
	"aktuelles",
	"aktuellen",
	"aktuellem",
	"früherer",
	"frühere",
	"früheres",
	"früheren",
	"derzeitiger",
	"derzeitige",
	"derzeitiges",
	"derzeitigen",
	"ganzer",
	"ganze",
	"ganzes",
	"ganzen",
	"ganzem",
	"kleiner",
	"kleine",
	"kleines",
	"kleinen",
	"kleinem",
	"einzelner",
	"einzelne",
	"einzelnes",
	"einzelnen",
	"einzelnem",
	"gesamter",
	"gesamte",
	"gesamtes",
	"gesamten",
	"gesamtem",
	"eigener",
	"eigene",
	"eigenes",
	"eigenen",
	"eigenem",
	"laufender",
	"laufende",
	"laufendes",
	"laufenden",
	"laufendem",
]);

// Allowed immediately preceding determiner/adjective per declared city noun form.
const CITY_NOUN_RULES = [
	{
		// Masculine nom/dat/acc singular ("der Stadtrat", "im Stadtrat", "einen Stadtrat", "Aktueller Stadtrat")
		re: /\b(?:Stadtrat|Stadtteil)\b/g,
		allowedPrev1: new Set([
			"der",
			"dem",
			"den",
			"ein",
			"einem",
			"einen",
			"kein",
			"keinem",
			"keinen",
			"sein",
			"seinem",
			"seinen",
			"ihr",
			"ihrem",
			"ihren",
			"dieser",
			"diesem",
			"diesen",
			"jeder",
			"jedem",
			"jeden",
			"im",
			"am",
			"zum",
			"vom",
			"beim",
			"aktueller",
			"aktuellen",
			"aktuellem",
			"früherer",
			"früheren",
			"derzeitiger",
			"derzeitigen",
			"ganzer",
			"ganzen",
			"ganzem",
			"kleiner",
			"kleinen",
			"kleinem",
			"einzelner",
			"einzelnen",
			"einzelnem",
			"gesamter",
			"gesamten",
			"gesamtem",
			"eigener",
			"eigenen",
			"eigenem",
			"laufender",
			"laufenden",
			"laufendem",
		]),
		forbiddenPrev2: new Set(["in der", "für die", "an die", "auf die", "von der", "aus der", "mit der"]),
	},
	{
		// Masculine/neuter genitive singular ("des Stadtrats", "seines Stadtteils", "eines einzelnen Stadtteils")
		re: /\b(?:Stadtrats|Stadtteils|Ratsmitglieds)\b/g,
		allowedPrev1: new Set([
			"des",
			"eines",
			"keines",
			"seines",
			"ihres",
			"dieses",
			"jedes",
			"aktuellen",
			"früheren",
			"derzeitigen",
			"ganzen",
			"kleinen",
			"einzelnen",
			"gesamten",
			"eigenen",
			"laufenden",
		]),
		forbiddenPrev2: new Set(["der", "die", "das", "dem", "den", "in der", "für die", "einer einzelnen"]),
	},
	{
		// Neuter nom/dat/acc singular ("das Ratsmitglied", "ein Ratsmitglied")
		re: /\bRatsmitglied\b/g,
		allowedPrev1: new Set([
			"das",
			"dem",
			"ein",
			"einem",
			"kein",
			"keinem",
			"sein",
			"seinem",
			"ihr",
			"ihrem",
			"dieses",
			"diesem",
			"jedes",
			"jedem",
			"im",
			"am",
			"zum",
			"vom",
			"beim",
			"aktuelles",
			"aktuellen",
			"aktuellem",
			"früheres",
			"früheren",
			"derzeitiges",
			"derzeitigen",
			"ganzes",
			"ganzen",
			"ganzem",
			"kleines",
			"kleinen",
			"kleinem",
			"einzelnes",
			"einzelnen",
			"einzelnem",
			"gesamtes",
			"gesamten",
			"gesamtem",
			"eigenes",
			"eigenen",
			"eigenem",
		]),
		forbiddenPrev2: new Set(["in der", "für die", "an die", "auf die", "von der", "aus der", "mit der"]),
	},
	{
		// Feminine singular ("die Stadt", "der Stadt", "in der Stadt", "die ganze Stadt", "der ganzen Stadt")
		re: /\bStadt\b/g,
		allowedPrev1: new Set([
			"die",
			"der",
			"eine",
			"einer",
			"keine",
			"keiner",
			"seine",
			"seiner",
			"ihre",
			"ihrer",
			"diese",
			"dieser",
			"jede",
			"jeder",
			"zur",
			"aktuelle",
			"aktuellen",
			"aktueller",
			"frühere",
			"früheren",
			"früherer",
			"derzeitige",
			"derzeitigen",
			"ganze",
			"ganzen",
			"ganzer",
			"kleine",
			"kleinen",
			"kleiner",
			"einzelne",
			"einzelnen",
			"einzelner",
			"gesamte",
			"gesamten",
			"gesamter",
			"eigene",
			"eigenen",
			"eigener",
			"laufende",
			"laufenden",
		]),
		forbiddenPrev2: new Set(["in dem", "in den", "für den", "für das", "von dem", "aus dem", "mit dem"]),
	},
];

// Capitalized nouns that take a genitive attribute ("Parlament der Stadt", never "Parlament die Stadt").
const GENITIVE_HEAD_NOUN_BEFORE_DIE_STADT =
	/\b(?:Parlament|Vertretung|Zusammensetzung|Ergebnis|Ergebnisse|Ebene|Wählerverzeichnis|Sitzverteilung|Verwaltung|Aufgaben|Entscheidungen|Name|Gebiet|Mehrheit|Wahlen)\s+die\s+Stadt\b/g;

function scanReaderTexts(rel, chunks, isEn) {
	const leaks = [];
	const articleErrors = [];
	const patterns = isEn ? EN_LEAKED_PATTERNS : DE_LEAKED_PATTERNS;

	for (const rawChunk of chunks) {
		const text = stripAllowedDataWords(rawChunk);

		for (const { name, re } of patterns) {
			re.lastIndex = 0;
			const match = re.exec(text);
			if (match) {
				const start = Math.max(0, match.index - 40);
				const snippet = text.slice(start, match.index + match[0].length + 40).trim();
				leaks.push(`${rel} [${name}]: "${match[0]}" in "...${snippet}..."`);
			}
		}

		if (!isEn) {
			for (const rule of CITY_NOUN_RULES) {
				for (const m of text.matchAll(rule.re)) {
					const before = text.slice(Math.max(0, m.index - 48), m.index);
					// Skip across sentence/clause boundaries.
					const clause = before.split(/[.,;:!?()[\]–—/]/).at(-1) ?? "";
					const tokens = clause
						.trim()
						.split(/\s+/)
						.filter(Boolean)
						.map((w) => w.toLowerCase());
					const prev1 = tokens.at(-1) ?? "";
					const prev2 = tokens.length >= 2 ? `${tokens.at(-2)} ${prev1}` : "";
					if (prev1 && DETERMINER_WORDS.has(prev1) && !rule.allowedPrev1.has(prev1)) {
						articleErrors.push(
							`${rel}: wrong determiner "${prev1}" before "${m[0]}" in "...${clause.trim()} ${m[0]}..."`,
						);
					} else if (prev2 && rule.forbiddenPrev2.has(prev2)) {
						articleErrors.push(`${rel}: wrong phrase "${prev2}" before "${m[0]}" in "...${clause.trim()} ${m[0]}..."`);
					}
				}
			}

			GENITIVE_HEAD_NOUN_BEFORE_DIE_STADT.lastIndex = 0;
			const genHit = GENITIVE_HEAD_NOUN_BEFORE_DIE_STADT.exec(text);
			if (genHit) {
				articleErrors.push(`${rel}: wrong nominative "die Stadt" in genitive position: "${genHit[0]}"`);
			}
		}
	}

	return { leaks, articleErrors };
}

test("M1: audit scanner catches planted attribute leaks, member leaks, and wrong German articles", () => {
	// 1. Control: visible heading leak
	const c1 = scanReaderTexts("stadtrat/index.html", htmlToReaderTexts("<h1>Gemeindevertretung</h1>"), false);
	assert.ok(c1.leaks.length > 0, "Expected visible Gemeindevertretung leak to be caught");

	// 2. Meta description attribute leak
	const c2 = scanReaderTexts(
		"stadtrat/index.html",
		htmlToReaderTexts(
			'<meta name="description" content="Aktuelle Zusammensetzung der Gemeindevertretung"><p>Stadtrat</p>',
		),
		false,
	);
	assert.ok(c2.leaks.length > 0, "Expected meta description leak to be caught");

	// 3. DE member word leak ("Mitglieder")
	const c3 = scanReaderTexts("stadtrat/index.html", htmlToReaderTexts("<h2>Mitglieder</h2>"), false);
	assert.ok(c3.leaks.length > 0, "Expected DE Mitglieder leak to be caught");

	// 4. EN member word leak ("members")
	const c4 = scanReaderTexts("en/city-council/index.html", htmlToReaderTexts("<p>All members</p>"), true);
	assert.ok(c4.leaks.length > 0, "Expected EN members leak to be caught");

	// 5. Wrong possessive article ("seiner Stadtteil")
	const c5 = scanReaderTexts(
		"methode/index.html",
		htmlToReaderTexts("<p>im Wählerverzeichnis seiner Stadtteil</p>"),
		false,
	);
	assert.ok(c5.articleErrors.length > 0, "Expected 'seiner Stadtteil' wrong article to be caught");

	// 6. Wrong nominative in genitive position ("Parlament die Stadt")
	const c6 = scanReaderTexts(
		"glossar/index.html",
		htmlToReaderTexts("<p>das gewählte Parlament die Stadt.</p>"),
		false,
	);
	assert.ok(c6.articleErrors.length > 0, "Expected 'Parlament die Stadt' wrong article to be caught");
});

test("city instance with different grammatical genders builds cleanly with zero leaked default words and zero wrong articles", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-city-words-"));
	try {
		const cityApiDir = path.join(tmpRoot, "api");
		await cp(fixtureApiDir, cityApiDir, { recursive: true });
		await rewriteJsonTree(cityApiDir);
		await injectNeutralPackageReasons(cityApiDir);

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

		// 7. Scan EVERY built HTML page (visible text + reader-facing attributes)
		//    and EVERY text brief (.txt).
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
			const chunks = rel.endsWith(".html") ? htmlToReaderTexts(raw) : [raw];
			const isEn = rel.startsWith("en/");
			if (isEn) allEnText = `${allEnText}\n${chunks.join("\n")}`;
			else allDeText = `${allDeText}\n${chunks.join("\n")}`;

			const resScan = scanReaderTexts(rel, chunks, isEn);
			leaks.push(...resScan.leaks);
			articleErrors.push(...resScan.articleErrors);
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
			"Briefwahlstimmen anderer Kommunen sind enthalten",
			"kommunenübergreifender Briefwahlbezirk",
		]) {
			assert.ok(allDeText.includes(expectedDe), `Expected DE form not found in city build: "${expectedDe}"`);
		}
		for (const expectedEn of [
			"city council",
			"councillors",
			"districts",
			"whole city",
			"Postal votes from other local authorities are included",
			"shared across local authorities",
		]) {
			assert.ok(
				allEnText.toLowerCase().includes(expectedEn.toLowerCase()),
				`Expected EN form not found in city build: "${expectedEn}"`,
			);
		}
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
