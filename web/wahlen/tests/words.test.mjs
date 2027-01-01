// Unit tests for [words] instance.toml parsing, strict validation (file + key
// error messages), default words, and German article declensions.

import assert from "node:assert/strict";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseToml } from "smol-toml";
import { buildCopy } from "../src/copy/index.ts";
import { loadWahlenPortalConfigSync } from "../src/lib/portal-config.ts";
import { capitalize, DEFAULT_WORDS, germanForms, parseWordsConfig } from "../src/lib/words.ts";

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
slug = "city-council"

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

test("undeclared [words] returns DEFAULT_WORDS unchanged", () => {
	assert.deepEqual(parseWordsConfig(undefined, "test/instance.toml"), DEFAULT_WORDS);
	assert.equal(DEFAULT_WORDS.de.municipality.singular, "Gemeinde");
	assert.equal(DEFAULT_WORDS.de.council.singular, "Gemeindevertretung");
	assert.equal(DEFAULT_WORDS.de.council.slug, "gemeindevertretung");
	assert.equal(DEFAULT_WORDS.de.member.singular, "Mitglied");
	assert.equal(DEFAULT_WORDS.de.part.singular, "Ortsteil");
	assert.equal(DEFAULT_WORDS.en.council.slug, "municipal-council");
	assert.equal(DEFAULT_WORDS.en.council.briefSlug, "council");
});

test("valid [words] parses every form and derives non-colliding EN briefSlug", () => {
	const parsed = parseToml(CITY_WORDS_TOML);
	const words = parseWordsConfig(parsed.words, "city/instance.toml");
	assert.equal(words.de.municipality.singular, "Stadt");
	assert.equal(words.de.municipality.slug, "stadt");
	assert.equal(words.de.council.article, "der");
	assert.equal(words.de.council.genitive, "Stadtrats");
	assert.equal(words.de.council.plural, "Stadträte");
	assert.equal(words.de.council.slug, "stadtrat");
	assert.equal(words.de.council.short, "Stadtrat");
	assert.equal(words.de.member.plural, "Ratsmitglieder");
	assert.equal(words.de.part.dativePlural, "Stadtteilen");
	assert.equal(words.en.municipality.adjective, "city");
	assert.equal(words.en.council.slug, "city-council");
	assert.equal(words.en.council.briefSlug, "city-council-seats");
	assert.equal(words.en.member.plural, "councillors");
	assert.equal(words.en.part.plural, "districts");
});

test("partial [words] overrides only declared concepts and keeps defaults for others", () => {
	const parsed = parseToml(`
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
slug = "city-council"
`);
	const words = parseWordsConfig(parsed.words, "partial/instance.toml");
	assert.equal(words.de.council.singular, "Stadtrat");
	assert.equal(words.de.municipality.singular, DEFAULT_WORDS.de.municipality.singular);
	assert.equal(words.de.member.singular, DEFAULT_WORDS.de.member.singular);
	assert.equal(words.de.part.singular, DEFAULT_WORDS.de.part.singular);
});

test("incomplete, malformed or unknown [words] entries are refused with file path and key", () => {
	const src = "/tmp/sample/instance.toml";

	// Unknown top-level key under [words]
	assert.throws(
		() => parseWordsConfig({ bogus: {} }, src),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.bogus"),
	);

	// Missing English side for a declared concept
	assert.throws(
		() =>
			parseWordsConfig(
				{
					council: {
						de: {
							article: "der",
							singular: "Stadtrat",
							genitive: "Stadtrats",
							dative: "Stadtrat",
							plural: "Stadträte",
							slug: "stadtrat",
						},
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.en"),
	);

	// Missing required form inside [words.council.de]
	assert.throws(
		() =>
			parseWordsConfig(
				{
					council: {
						de: {
							article: "der",
							singular: "Stadtrat",
							dative: "Stadtrat",
							plural: "Stadträte",
							slug: "stadtrat",
						},
						en: { singular: "city council", plural: "city councils", slug: "city-council" },
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.de.genitive"),
	);

	// Unknown key inside [words.part.en]
	assert.throws(
		() =>
			parseWordsConfig(
				{
					part: {
						de: {
							article: "der",
							singular: "Stadtteil",
							genitive: "Stadtteils",
							dative: "Stadtteil",
							plural: "Stadtteile",
							dative_plural: "Stadtteilen",
						},
						en: { singular: "district", plural: "districts", extra: "nope" },
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.part.en.extra"),
	);

	// Invalid German article
	assert.throws(
		() =>
			parseWordsConfig(
				{
					council: {
						de: {
							article: "den",
							singular: "Stadtrat",
							genitive: "Stadtrats",
							dative: "Stadtrat",
							plural: "Stadträte",
							slug: "stadtrat",
						},
						en: { singular: "city council", plural: "city councils", slug: "city-council" },
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.de.article"),
	);

	// Invalid slug with umlaut / spaces
	assert.throws(
		() =>
			parseWordsConfig(
				{
					council: {
						de: {
							article: "der",
							singular: "Stadtrat",
							genitive: "Stadtrats",
							dative: "Stadtrat",
							plural: "Stadträte",
							slug: "Stadtrat!",
						},
						en: { singular: "city council", plural: "city councils", slug: "city-council" },
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.de.slug"),
	);

	// Reserved route slug collision
	assert.throws(
		() =>
			parseWordsConfig(
				{
					council: {
						de: {
							article: "der",
							singular: "Stadtrat",
							genitive: "Stadtrats",
							dative: "Stadtrat",
							plural: "Stadträte",
							slug: "wahlen",
						},
						en: { singular: "city council", plural: "city councils", slug: "city-council" },
					},
				},
				src,
			),
		(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.de.slug"),
	);
});

test("germanForms produces grammatically exact phrases across der, die and das", () => {
	const stadtrat = germanForms({
		article: "der",
		singular: "Stadtrat",
		genitive: "Stadtrats",
		dative: "Stadtrat",
		accusative: "Stadtrat",
		plural: "Stadträte",
	});
	assert.equal(stadtrat.defNom, "der Stadtrat");
	assert.equal(stadtrat.defGen, "des Stadtrats");
	assert.equal(stadtrat.defDat, "dem Stadtrat");
	assert.equal(stadtrat.defAcc, "den Stadtrat");
	assert.equal(stadtrat.inDat, "im Stadtrat");
	assert.equal(stadtrat.inCurrentDat, "im laufenden Stadtrat");
	assert.equal(stadtrat.currentNomCap, "Aktueller Stadtrat");
	assert.equal(stadtrat.noneNom, "kein Stadtrat");
	assert.equal(stadtrat.everyNomCap, "Jeder Stadtrat");

	const stadt = germanForms({
		article: "die",
		singular: "Stadt",
		genitive: "Stadt",
		dative: "Stadt",
		accusative: "Stadt",
		plural: "Städte",
	});
	assert.equal(stadt.defGen, "der Stadt");
	assert.equal(stadt.inDat, "in der Stadt");
	assert.equal(stadt.wholeNomCap, "Gesamte Stadt");
	assert.equal(stadt.wholeGen, "der ganzen Stadt");
	assert.equal(stadt.wholeAcc, "die ganze Stadt");
	assert.equal(stadt.inWholeDat, "in der ganzen Stadt");
	assert.equal(stadt.thisGen, "dieser Stadt");

	const amt = germanForms({
		article: "das",
		singular: "Amt",
		genitive: "Amts",
		dative: "Amt",
		accusative: "Amt",
		plural: "Ämter",
	});
	assert.equal(amt.defGen, "des Amts");
	assert.equal(amt.inDat, "im Amt");
	assert.equal(amt.wholeNomCap, "Gesamtes Amt");
	assert.equal(amt.wholeAcc, "das ganze Amt");
	assert.equal(amt.oneSingleGen, "eines einzelnen Amts");
	assert.equal(capitalize("city council"), "City council");
});

test("loadWahlenPortalConfigSync reads [words] through web-shared/portal-config and refuses bad entries", async () => {
	const tmp = await mkdtemp(path.join(os.tmpdir(), "wahlen-words-cfg-"));
	const prevInst = process.env.WAHLEN_INSTANCE_FILE;
	try {
		const validFile = path.join(tmp, "valid.toml");
		const baseToml = `
[area]
ars = "039990001001"
name = "Musterstadt"
level = "municipality"

[portal]
site = "https://haushalt.musterstadt.example"
project_name = "Musterstadt"
source_code = "https://github.com/example/musterstadt"

[portal.project]
de = "https://musterstadt.example/"
en = "https://musterstadt.example/en/"

[portal.imprint]
de = "https://musterstadt.example/impressum/"
en = "https://musterstadt.example/en/legal/"

[portal.privacy]
de = "https://musterstadt.example/datenschutz/"
en = "https://musterstadt.example/en/privacy/"

[portal.accessibility]
de = "https://musterstadt.example/barrierefreiheit/"
en = "https://musterstadt.example/en/accessibility/"

[portal.feedback]
de = "https://musterstadt.example/#haushalt"
en = "https://musterstadt.example/en/#budget"

[portals.wahlen]
site = "https://wahlen.musterstadt.example"

[portals.wahlen.feedback]
de = "https://musterstadt.example/#wahlen"
en = "https://musterstadt.example/en/#elections"
`;
		await writeFile(validFile, `${baseToml}\n${CITY_WORDS_TOML}`, "utf8");
		process.env.WAHLEN_INSTANCE_FILE = validFile;
		const cfg = loadWahlenPortalConfigSync();
		assert.equal(cfg.words.de.council.singular, "Stadtrat");
		assert.equal(cfg.words.en.council.slug, "city-council");

		const badFile = path.join(tmp, "bad.toml");
		await writeFile(badFile, `${baseToml}\n[words]\nunknown_slot = 1\n`, "utf8");
		process.env.WAHLEN_INSTANCE_FILE = badFile;
		assert.throws(
			() => loadWahlenPortalConfigSync(),
			(err) => err instanceof Error && err.message.includes(badFile) && err.message.includes("words.unknown_slot"),
		);
	} finally {
		if (prevInst === undefined) delete process.env.WAHLEN_INSTANCE_FILE;
		else process.env.WAHLEN_INSTANCE_FILE = prevInst;
		await rm(tmp, { recursive: true, force: true });
	}
});

test("M3: refuses slugs colliding with fixed election kinds, portal routes, brief names, or glossary anchors", () => {
	const src = "instances/city/instance.toml";
	const makeMuni = (slug) => ({
		municipality: {
			de: {
				article: "die",
				singular: "Stadt",
				genitive: "Stadt",
				dative: "Stadt",
				plural: "Städte",
				slug,
			},
			en: { singular: "city", plural: "cities", adjective: "city" },
		},
	});
	const makeCouncil = (deSlug, enSlug, enBriefSlug) => ({
		council: {
			de: {
				article: "der",
				singular: "Stadtrat",
				genitive: "Stadtrats",
				dative: "Stadtrat",
				accusative: "Stadtrat",
				plural: "Stadträte",
				slug: deSlug,
			},
			en: {
				singular: "city council",
				plural: "city councils",
				slug: enSlug,
				...(enBriefSlug ? { brief_slug: enBriefSlug } : {}),
			},
		},
	});

	for (const badDeMuniSlug of [
		"bundestag",
		"europa",
		"landtag",
		"kreistag",
		"buergermeister",
		"landrat",
		"volksentscheid",
		"buergerentscheid",
		"termine",
		"wahlen",
		"wahlbeteiligung",
	]) {
		assert.throws(
			() => parseWordsConfig(makeMuni(badDeMuniSlug), src),
			(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.municipality.de.slug"),
			`Expected words.municipality.de.slug=${badDeMuniSlug} to be refused`,
		);
	}

	for (const badEnCouncilSlug of [
		"federal",
		"european",
		"state",
		"district-council",
		"mayor",
		"district-administrator",
		"state-referendum",
		"municipal-referendum",
		"de",
		"en",
		"turnout",
		"dates",
	]) {
		assert.throws(
			() => parseWordsConfig(makeCouncil("stadtrat", badEnCouncilSlug), src),
			(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.en.slug"),
			`Expected words.council.en.slug=${badEnCouncilSlug} to be refused`,
		);
	}

	for (const badDeCouncilSlug of [
		"quorum",
		"briefwahl",
		"stichwahl",
		"urnenergebnis",
		"vergleichswert",
		"bruch-zeitreihe",
		"bundestag",
		"kreistag",
		"termine",
	]) {
		assert.throws(
			() => parseWordsConfig(makeCouncil(badDeCouncilSlug, "city-council"), src),
			(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.de.slug"),
			`Expected words.council.de.slug=${badDeCouncilSlug} to be refused`,
		);
	}

	for (const badEnBriefSlug of ["federal", "district-council", "state", "mayor", "brief", "places", "turnout"]) {
		assert.throws(
			() => parseWordsConfig(makeCouncil("stadtrat", "city-council", badEnBriefSlug), src),
			(err) => err instanceof Error && err.message.includes(src) && err.message.includes("words.council.en.brief_slug"),
			`Expected words.council.en.brief_slug=${badEnBriefSlug} to be refused`,
		);
	}
});

test("M2: default words preserve today's exact method and places fallback sentences", () => {
	const def = buildCopy(DEFAULT_WORDS);
	const deMethodJson = JSON.stringify(def.de.method);
	for (const expected of ["in Dörfern und Ortsteilen", "seines Dorfes", "Für das Dorf", "in einem kleinen Dorf"]) {
		assert.ok(deMethodJson.includes(expected), `DE default method copy missing baseline wording: "${expected}"`);
	}
	const enMethodJson = JSON.stringify(def.en.method);
	assert.ok(enMethodJson.includes("in villages and districts."), "EN default method copy missing baseline wording");
	assert.ok(
		def.en.places.lead.includes("Every village and district"),
		"EN default places.lead missing baseline wording",
	);
});

test("M4: custom adjectival member and multi-word municipality never produce guessed German compounds", () => {
	const words = parseWordsConfig({
		municipality: {
			de: {
				article: "die",
				singular: "Große Kreisstadt",
				genitive: "Großen Kreisstadt",
				dative: "Großen Kreisstadt",
				accusative: "Große Kreisstadt",
				plural: "Große Kreisstädte",
				slug: "kreisstadt",
			},
			en: { singular: "district town", plural: "district towns", adjective: "district-town" },
		},
		council: {
			de: {
				article: "die",
				singular: "Stadtverordnetenversammlung",
				genitive: "Stadtverordnetenversammlung",
				dative: "Stadtverordnetenversammlung",
				plural: "Stadtverordnetenversammlungen",
				slug: "stadtverordnetenversammlung",
			},
			en: {
				singular: "city assembly",
				plural: "city assemblies",
				slug: "city-assembly",
				brief_slug: "city-assembly-seats",
			},
		},
		member: {
			de: {
				article: "der",
				singular: "Stadtverordnete",
				genitive: "Stadtverordneten",
				dative: "Stadtverordneten",
				accusative: "Stadtverordneten",
				plural: "Stadtverordnete",
			},
			en: { singular: "assembly member", plural: "assembly members" },
		},
	});
	const built = buildCopy(words);
	const deAll = JSON.stringify(built.de);
	for (const badCompound of [
		"Stadtverordneteliste",
		"Stadtverordnetenseite",
		"Stadtverordneteseite",
		"Kreisstadtergebnis",
		"Kreisstadtebene",
	]) {
		assert.equal(deAll.includes(badCompound), false, `Found guessed compound "${badCompound}" in DE copy`);
	}
	assert.ok(built.de.council.sourceOpenLink.includes("Stadtverordnete"));
	assert.ok(built.de.directVotes.areaNotMunicipalityNote.includes("für die Große Kreisstadt"));
	assert.ok(built.de.directVotes.rulesLevel.municipality.includes("der Großen Kreisstadt"));
});

test("L4: documented [words] TOML example in docs/development/elections-records.md validates", async () => {
	const docPath = path.resolve(
		path.dirname(fileURLToPath(import.meta.url)),
		"../../../docs/development/elections-records.md",
	);
	const md = await readFile(docPath, "utf8");
	const tomlBlocks = [...md.matchAll(/```toml\n([\s\S]*?)```/g)].map((m) => m[1]);
	const wordsBlock = tomlBlocks.find((block) => block.includes("[words."));
	assert.ok(wordsBlock, "Expected a fenced ```toml [words.*] example in docs/development/elections-records.md");
	const parsed = parseToml(wordsBlock);
	const words = parseWordsConfig(parsed.words, docPath);
	assert.equal(words.de.council.slug, "stadtrat");
	assert.equal(words.en.council.slug, "city-council");
});

test("L5: no English a/an before declared words and no article-less German adjectival-noun clashes", () => {
	const words = parseWordsConfig({
		municipality: {
			de: {
				article: "die",
				singular: "Große Kreisstadt",
				genitive: "Großen Kreisstadt",
				dative: "Großen Kreisstadt",
				plural: "Große Kreisstädte",
				slug: "kreisstadt",
			},
			en: {
				singular: "urban area",
				plural: "urban areas",
				adjective: "urban",
			},
		},
		council: {
			de: {
				article: "die",
				singular: "Stadtverordnetenversammlung",
				genitive: "Stadtverordnetenversammlung",
				dative: "Stadtverordnetenversammlung",
				plural: "Stadtverordnetenversammlungen",
				slug: "versammlung",
			},
			en: {
				singular: "assembly",
				plural: "assemblies",
				short: "assembly",
				slug: "assembly",
				brief_slug: "assembly-seats",
			},
		},
		member: {
			de: {
				article: "der",
				singular: "Stadtverordnete",
				genitive: "Stadtverordneten",
				dative: "Stadtverordneten",
				accusative: "Stadtverordneten",
				plural: "Stadtverordnete",
			},
			en: {
				singular: "elected representative",
				plural: "elected representatives",
			},
		},
		part: {
			de: {
				article: "der",
				singular: "Ortsbezirk",
				genitive: "Ortsbezirks",
				dative: "Ortsbezirk",
				accusative: "Ortsbezirk",
				plural: "Ortsbezirke",
				dative_plural: "Ortsbezirken",
			},
			en: {
				singular: "electoral district",
				plural: "electoral districts",
			},
		},
	});

	const collectStrings = (obj, prefix = "") => {
		const out = [];
		if (typeof obj === "string") {
			out.push([prefix, obj]);
		} else if (Array.isArray(obj)) {
			for (const [i, v] of obj.entries()) out.push(...collectStrings(v, `${prefix}[${i}]`));
		} else if (obj && typeof obj === "object") {
			for (const [k, v] of Object.entries(obj)) out.push(...collectStrings(v, prefix ? `${prefix}.${k}` : k));
		}
		return out;
	};

	const built = buildCopy(words);

	const enViolations = [];
	const badEnArticle = /\b(?:a|an)\s+(?:urban|assembly|assemblies|elected|electoral)\b/gi;
	for (const [key, text] of collectStrings(built.en, "en")) {
		const m = badEnArticle.exec(text);
		badEnArticle.lastIndex = 0;
		if (m) enViolations.push(`${key}: "${m[0]}" in ${JSON.stringify(text)}`);
	}
	assert.deepEqual(enViolations, [], `English a/an directly before declared words:\n${enViolations.join("\n")}`);

	const deViolations = [];
	const badDePatterns = [
		/nach Große Kreisstadt\b/,
		/Alle Große Kreisstädte\b/,
		/Ohne Angabe:\s*Stadtverordnete\b/,
		/früherer Stadtverordnete\b/,
	];
	for (const [key, text] of collectStrings(built.de, "de")) {
		for (const re of badDePatterns) {
			if (re.test(text)) deViolations.push(`${key}: matched ${re} in ${JSON.stringify(text)}`);
		}
	}
	assert.deepEqual(deViolations, [], `German article-less adjectival-noun mismatches:\n${deViolations.join("\n")}`);
});

test("L3: masculine (article = 'der') entries must declare accusative explicitly instead of guessing from singular", () => {
	const missingAccusativeCases = [
		{
			key: "words.municipality.de.accusative",
			raw: {
				municipality: {
					de: {
						article: "der",
						singular: "Große Markt",
						genitive: "Großen Markts",
						dative: "Großen Markt",
						plural: "Große Märkte",
						slug: "markt",
					},
					en: { singular: "market town", plural: "market towns", adjective: "market-town" },
				},
			},
		},
		{
			key: "words.council.de.accusative",
			raw: {
				council: {
					de: {
						article: "der",
						singular: "Stadtrat",
						genitive: "Stadtrats",
						dative: "Stadtrat",
						plural: "Stadträte",
						slug: "stadtrat",
					},
					en: { singular: "city council", plural: "city councils", slug: "city-council" },
				},
			},
		},
		{
			key: "words.member.de.accusative",
			raw: {
				member: {
					de: {
						article: "der",
						singular: "Stadtverordnete",
						genitive: "Stadtverordneten",
						dative: "Stadtverordneten",
						plural: "Stadtverordnete",
					},
					en: { singular: "councillor", plural: "councillors" },
				},
			},
		},
		{
			key: "words.part.de.accusative",
			raw: {
				part: {
					de: {
						article: "der",
						singular: "Stadtteil",
						genitive: "Stadtteils",
						dative: "Stadtteil",
						plural: "Stadtteile",
						dative_plural: "Stadtteilen",
					},
					en: { singular: "district", plural: "districts" },
				},
			},
		},
	];

	for (const { key, raw } of missingAccusativeCases) {
		assert.throws(
			() => parseWordsConfig(raw, "/tmp/test-markt/instance.toml"),
			(err) => {
				assert.match(err.message, /\/tmp\/test-markt\/instance\.toml/);
				assert.ok(err.message.includes(key), `Expected "${key}" in error: ${err.message}`);
				return true;
			},
			`Expected missing ${key} to be refused`,
		);
	}
});
