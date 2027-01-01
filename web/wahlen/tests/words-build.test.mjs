// Built-site verification for Requirement 3 (H1 + M1 + L1):
// Builds web/wahlen with a second set of words of another gender
// ("die Stadt", "der Stadtrat", "das Ratsmitglied", "der Stadtteil"
//  and English "city", "city council", "councillor", "district")
// and checks every generated HTML page (visible text, reader-facing HTML
// attributes: meta description, aria-label, title, alt, placeholder, download,
// and decoded `data:text/...` CSV download URIs), AI brief, `.ics` calendar,
// non-API `.json` manifest, sitemap, and `.htaccess`:
// - rewrites ONLY instance-authored fixture prose (never package-shipped
//   sentences and never official election titles such as "Gemeindewahl 2023"
//   or "Municipal council election 2023");
// - none of today's municipality/council/member/part words appear anywhere
//   (while official election names from data stay);
// - a second build with invented words, one per case, shows that every declared
//   German word stands in the case its sentence needs (helpers/german-cases.mjs);
// - routes, file names, redirects, sitemap, navigation, glossary anchors,
//   and CSV download filenames follow [words].

import assert from "node:assert/strict";
import { cp, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { parse as parseToml } from "smol-toml";
import { buildCopy } from "../src/copy/index.ts";
import { parseWordsConfig } from "../src/lib/words.ts";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { caseWordsToml, wrongCases } from "./helpers/german-cases.mjs";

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
accusative = "Stadtrat"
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
accusative = "Stadtteil"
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

/** Decode embedded `href="data:text/..."` URIs (such as CSV downloads) into plain text. */
function extractDataUriTexts(html) {
	const decoded = [];
	for (const m of html.matchAll(/\bhref=["'](data:text\/[^"']+)["']/gi)) {
		const rawUri = decodeHtmlEntities(m[1]);
		const comma = rawUri.indexOf(",");
		if (comma < 0) continue;
		const meta = rawUri.slice(0, comma);
		const payload = rawUri.slice(comma + 1);
		const text = /;base64$/i.test(meta) ? Buffer.from(payload, "base64").toString("utf8") : decodeURIComponent(payload);
		decoded.push(text);
	}
	return decoded;
}

/** Unfold RFC 5545 line continuations in an `.ics` file for scanning. */
function icsToReaderTexts(ics) {
	return [ics.replace(/\r?\n[ \t]/g, "")];
}

/** Collect all string values from a JSON document (skipping schema enum keys like `kind`). */
function jsonToReaderTexts(rawJson) {
	const out = [];
	const visit = (val, key = "") => {
		if (typeof val === "string") {
			if (key !== "kind" && key !== "topic") out.push(val);
			return;
		}
		if (Array.isArray(val)) {
			for (const item of val) visit(item, key);
			return;
		}
		if (val && typeof val === "object") {
			for (const [k, v] of Object.entries(val)) visit(v, k);
		}
	};
	visit(JSON.parse(rawJson));
	return out;
}

/** Extract visible text, reader-facing HTML attributes, and decoded `data:text/...` URIs. */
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
	chunks.push(...extractDataUriTexts(stripped));
	return chunks;
}

/** Strip official election titles ("Gemeindewahl ...", "Municipal council election ...") from data that intentionally stay. */
function stripAllowedDataWords(text) {
	return text
		.replace(/\bGemeindewahlen?\b/g, " ")
		.replace(/\bmunicipal council elections?\b/gi, " ")
		.replace(/\bmunicipal elections?\b/gi, " ")
		.replace(/\bmunicipal referendums?\b/gi, " ");
}

const DE_LEAKED_PATTERNS = [
	{ name: "Gemeindevertretung", re: /Gemeindevertretung\w*/gi },
	{ name: "Gemeinde (except Gemeindewahl)", re: /\bGemeinde(?!wahl\b|wahlen\b)\w*/gi },
	{ name: "Ortsteil", re: /Ortsteil\w*/gi },
	{ name: "Dorf / Dörfer", re: /\b(?:Dorf|Dorfes|Dorfs|Dörfer|Dörfern)\b/gi },
	{ name: "Mitglied* (except declared Ratsmitglied*)", re: /(?<!Rats)Mitglied\w*/gi },
];

const EN_LEAKED_PATTERNS = [
	{ name: "Gemeindevertretung", re: /Gemeindevertretung\w*/gi },
	{ name: "Gemeinde (except Gemeindewahl)", re: /\bGemeinde(?!wahl\b|wahlen\b)\w*/gi },
	{ name: "Ortsteil", re: /Ortsteil\w*/gi },
	{ name: "Dorf / Dörfer", re: /\b(?:Dorf|Dorfes|Dorfs|Dörfer|Dörfern)\b/gi },
	{ name: "Mitglied* (except declared Ratsmitglied*)", re: /(?<!Rats)Mitglied\w*/gi },
	{ name: "municipality / municipalities", re: /\bmunicipalit(?:y|ies)\b/gi },
	{ name: "municipal", re: /\bmunicipal\b/gi },
	{ name: "village / villages", re: /\bvillages?\b/gi },
	{ name: "member / members", re: /\bmembers?\b/gi },
];

function scanReaderTexts(rel, chunks, isEn) {
	const leaks = [];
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
	}

	return leaks;
}

test("M1: audit scanner catches planted leaks in text, attributes, downloads and data files", () => {
	// 1. Control: visible heading leak
	const c1 = scanReaderTexts("stadtrat/index.html", htmlToReaderTexts("<h1>Gemeindevertretung</h1>"), false);
	assert.ok(c1.length > 0, "Expected visible Gemeindevertretung leak to be caught");

	// 2. Meta description attribute leak
	const c2 = scanReaderTexts(
		"stadtrat/index.html",
		htmlToReaderTexts(
			'<meta name="description" content="Aktuelle Zusammensetzung der Gemeindevertretung"><p>Stadtrat</p>',
		),
		false,
	);
	assert.ok(c2.length > 0, "Expected meta description leak to be caught");

	// 3. DE member word leak ("Mitglieder")
	const c3 = scanReaderTexts("stadtrat/index.html", htmlToReaderTexts("<h2>Mitglieder</h2>"), false);
	assert.ok(c3.length > 0, "Expected DE Mitglieder leak to be caught");

	// 4. EN member word leak ("members")
	const c4 = scanReaderTexts("en/city-council/index.html", htmlToReaderTexts("<p>All members</p>"), true);
	assert.ok(c4.length > 0, "Expected EN members leak to be caught");

	// 5. A planted word inside an encoded data:text/csv URI
	const csvUri = `data:text/csv;charset=utf-8,${encodeURIComponent("Spalte,Gemeindevertretung\nA,1\n")}`;
	const c7 = scanReaderTexts(
		"stadtrat/index.html",
		htmlToReaderTexts(`<a href="${csvUri}" download="stadtrat-sitze.csv">CSV</a>`),
		false,
	);
	assert.ok(c7.length > 0, "Expected planted word in data:text/csv URI to be caught");

	// 6. A planted word inside an .ics calendar file (including folded lines)
	const icsSample = "BEGIN:VCALENDAR\r\nSUMMARY:Wahl der Gemein\r\n devertretung\r\nEND:VCALENDAR\r\n";
	const c8 = scanReaderTexts("termine/wahlen.ics", icsToReaderTexts(icsSample), false);
	assert.ok(c8.length > 0, "Expected planted word in .ics file to be caught");

	// 7. A planted word inside a JSON manifest file
	const jsonSample = JSON.stringify({
		briefs: { en: [{ topic: "council", path: "/en/elections-municipal-council.txt" }] },
	});
	const c9 = scanReaderTexts("aktuell.json", jsonToReaderTexts(jsonSample), true);
	assert.ok(c9.length > 0, "Expected planted word in JSON manifest to be caught");

	// 8. Planted German Mitglied* compounds ("Mitgliederliste", "Mitgliedsseite") caught while declared "Ratsmitglieder" stays allowed
	const c10a = scanReaderTexts("stadtrat/index.html", ["Amtliche Mitgliederliste auf rat.example"], false);
	assert.ok(c10a.length > 0, "Expected Mitgliederliste compound leak to be caught");
	const c10b = scanReaderTexts("stadtrat/index.html", ["amtliche Mitgliedsseite"], false);
	assert.ok(c10b.length > 0, "Expected Mitgliedsseite compound leak to be caught");
	const c10ok = scanReaderTexts("stadtrat/index.html", ["Alle Ratsmitglieder des Stadtrats"], false);
	assert.deepEqual(c10ok, [], "Declared Ratsmitglieder must not trigger leak");
});

test("L1: every string in buildCopy(cityWords) (rendered or unrendered) has zero leaked default words", () => {
	const cityWords = parseWordsConfig(parseToml(CITY_WORDS_TOML).words, "city.toml");
	const built = buildCopy(cityWords);

	const collectCopyStrings = (val, prefix) => {
		const out = [];
		if (typeof val === "string") {
			out.push([prefix, val]);
		} else if (Array.isArray(val)) {
			for (const [i, item] of val.entries()) out.push(...collectCopyStrings(item, `${prefix}[${i}]`));
		} else if (val && typeof val === "object") {
			for (const [k, v] of Object.entries(val)) out.push(...collectCopyStrings(v, `${prefix}.${k}`));
		}
		return out;
	};

	const deStrings = collectCopyStrings(built.de, "copy.de");
	const enStrings = collectCopyStrings(built.en, "copy.en");
	assert.ok(deStrings.length > 500, `Expected >500 DE copy strings, got ${deStrings.length}`);
	assert.ok(enStrings.length > 500, `Expected >500 EN copy strings, got ${enStrings.length}`);

	const leaks = [];
	for (const [key, text] of deStrings) {
		leaks.push(...scanReaderTexts(key, [text.replaceAll("{municipality}", "Erlenhagen")], false));
	}
	for (const [key, text] of enStrings) {
		leaks.push(...scanReaderTexts(key, [text.replaceAll("{municipality}", "Erlenhagen")], true));
	}

	assert.deepEqual(leaks, [], `Leaked default words in buildCopy(cityWords):\n${leaks.join("\n")}`);
});

test("city instance with different grammatical genders builds cleanly with zero leaked default words", async () => {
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

		// 6. Official election names from data ("Gemeindewahl 2023" and "Municipal council election 2023") stay.
		const deHomeHtml = await readFile(path.join(outDir, "index.html"), "utf8");
		const deElectionsHtml = await readFile(path.join(outDir, "wahlen/index.html"), "utf8");
		assert.ok(
			deHomeHtml.includes("Gemeindewahl 2023") || deElectionsHtml.includes("Gemeindewahl 2023"),
			"Official election title Gemeindewahl 2023 from data should stay",
		);
		const enHomeHtml = await readFile(path.join(outDir, "en/index.html"), "utf8");
		const enElectionsHtml = await readFile(path.join(outDir, "en/elections/index.html"), "utf8");
		assert.ok(
			enHomeHtml.includes("Municipal council election 2023") ||
				enElectionsHtml.includes("Municipal council election 2023"),
			"Official English election title Municipal council election 2023 from data should stay",
		);

		// 7. Scan EVERY built HTML page (visible text + reader-facing attributes + decoded data:text/... CSV URIs),
		//    EVERY text brief (.txt), EVERY .ics calendar, and EVERY non-API .json manifest.
		const scannedFiles = files.filter(
			(f) =>
				(f.endsWith(".html") || f.endsWith(".txt") || f.endsWith(".ics") || f.endsWith(".json")) &&
				!f.startsWith("daten/wahlen/") &&
				f !== "openapi.yaml",
		);
		assert.ok(scannedFiles.length > 40, `Expected >40 built reader files, got ${scannedFiles.length}`);

		const leaks = [];
		let allDeText = "";
		let allEnText = "";
		let decodedDataUriCount = 0;
		let scannedIcsCount = 0;
		let scannedJsonCount = 0;

		for (const rel of scannedFiles) {
			const raw = await readFile(path.join(outDir, rel), "utf8");
			let chunks;
			let isEn = rel.startsWith("en/");
			if (rel.endsWith(".html")) {
				decodedDataUriCount += extractDataUriTexts(raw).length;
				chunks = htmlToReaderTexts(raw);
			} else if (rel.endsWith(".ics")) {
				scannedIcsCount += 1;
				chunks = icsToReaderTexts(raw);
			} else if (rel.endsWith(".json")) {
				scannedJsonCount += 1;
				chunks = jsonToReaderTexts(raw);
				// EN_LEAKED_PATTERNS checks both German and English leaked words.
				isEn = true;
			} else {
				chunks = [raw];
			}
			if (isEn) allEnText = `${allEnText}\n${chunks.join("\n")}`;
			else allDeText = `${allDeText}\n${chunks.join("\n")}`;

			leaks.push(...scanReaderTexts(rel, chunks, isEn));
		}

		assert.ok(decodedDataUriCount > 0, "Expected at least one decoded data:text/... CSV URI in built HTML");
		assert.ok(scannedIcsCount >= 2, `Expected >=2 built .ics files scanned, got ${scannedIcsCount}`);
		assert.ok(scannedJsonCount >= 1, `Expected >=1 built .json manifest scanned, got ${scannedJsonCount}`);

		assert.deepEqual(leaks, [], `Leaked default words found in city build:\n${leaks.join("\n")}`);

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

test("every German page and brief puts a declared word in the case its sentence needs", async () => {
	const genders = { muni: "das", rat: "der", mit: "die", teil: "der" };
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-case-words-"));
	try {
		const baseToml = await readFile(path.join(pkgRoot, "tests/fixture/instance.toml"), "utf8");
		const instanceFile = path.join(tmpRoot, "instance.toml");
		await writeFile(instanceFile, `${baseToml}\n${caseWordsToml(genders)}`, "utf8");
		const outDir = path.join(tmpRoot, "dist");
		const res = runWahlenBuild(fixtureApiDir, outDir, { WAHLEN_INSTANCE_FILE: instanceFile });
		assert.equal(res.status, 0, `Build with invented words failed:\n${res.stdout}\n${res.stderr}`);

		const errors = new Set();
		let used = 0;
		for (const rel of await collectFiles(outDir)) {
			if (rel.startsWith("en/") || !/\.(?:html|txt)$/.test(rel)) continue;
			const raw = await readFile(path.join(outDir, rel), "utf8");
			// A heading, a cell or a paragraph ends its sentence; an inline tag does
			// not. A glossary term prints its word twice, as button and as link.
			const prose = raw
				.replace(/<a\b[^>]*\bclass="wa-term-link"[^>]*>[\s\S]*?<\/a>/g, "")
				.replace(/<\/?(?!(?:a|abbr|b|button|em|i|meta|script|span|strong|style)\b)[a-z][^>]*>/gi, " | ");
			const sentences = rel.endsWith(".html")
				? [htmlToReaderTexts(prose)[0], ...htmlToReaderTexts(raw).slice(1)]
				: raw.split("\n");
			for (const text of sentences) {
				used += text.match(/Q(?:muni|rat|mit|teil)/g)?.length ?? 0;
				for (const error of wrongCases(text, genders)) errors.add(`${rel}: ${error}`);
			}
		}
		assert.ok(used > 200, `only ${used} declared words on the German pages`);
		assert.deepEqual([...errors], []);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
	}
});
