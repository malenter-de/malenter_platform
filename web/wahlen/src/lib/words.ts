// Single source of municipality-level terminology for the elections portal.
// Today's default words hold whenever [words] (or a sub-table of it) is not
// declared in instance.toml. Every form is declared explicitly — no grammar
// engine and no guessing of forms from a noun. Zero arithmetic.

export type GermanArticle = "der" | "die" | "das";

export interface GermanWord {
	readonly article: GermanArticle;
	readonly singular: string;
	readonly genitive: string;
	readonly dative: string;
	readonly accusative: string;
	readonly plural: string;
}

export interface GermanMunicipalityWord extends GermanWord {
	readonly slug: string;
}

export interface GermanCouncilWord extends GermanWord {
	readonly slug: string;
	readonly short: string;
}

export interface GermanPartWord extends GermanWord {
	readonly dativePlural: string;
}

export interface EnglishMunicipalityWord {
	readonly singular: string;
	readonly plural: string;
	readonly adjective: string;
}

export interface EnglishCouncilWord {
	readonly singular: string;
	readonly plural: string;
	readonly short: string;
	readonly shortPlural: string;
	readonly slug: string;
	readonly briefSlug: string;
}

export interface EnglishWord {
	readonly singular: string;
	readonly plural: string;
}

export interface InstanceWords {
	readonly de: {
		readonly municipality: GermanMunicipalityWord;
		readonly council: GermanCouncilWord;
		readonly member: GermanWord;
		readonly part: GermanPartWord;
	};
	readonly en: {
		readonly municipality: EnglishMunicipalityWord;
		readonly council: EnglishCouncilWord;
		readonly member: EnglishWord;
		readonly part: EnglishWord;
	};
}

export interface GermanForms {
	readonly singular: string;
	readonly genitive: string;
	readonly dative: string;
	readonly accusative: string;
	readonly plural: string;
	readonly defNom: string;
	readonly defGen: string;
	readonly defDat: string;
	readonly defAcc: string;
	readonly inDat: string;
	readonly inCurrentDat: string;
	readonly currentNomCap: string;
	readonly noneNom: string;
	readonly everyNomCap: string;
	readonly wholeNomCap: string;
	readonly wholeGen: string;
	readonly wholeAcc: string;
	readonly inWholeDat: string;
	readonly thisGen: string;
	readonly oneSingleGen: string;
	readonly itsGen: string;
	readonly smallIndefDat: string;
}

/** Today's words — the sole place in web/wahlen declaring the defaults. */
export const DEFAULT_WORDS: InstanceWords = {
	de: {
		municipality: {
			article: "die",
			singular: "Gemeinde",
			genitive: "Gemeinde",
			dative: "Gemeinde",
			accusative: "Gemeinde",
			plural: "Gemeinden",
			slug: "gemeinde",
		},
		council: {
			article: "die",
			singular: "Gemeindevertretung",
			genitive: "Gemeindevertretung",
			dative: "Gemeindevertretung",
			accusative: "Gemeindevertretung",
			plural: "Gemeindevertretungen",
			slug: "gemeindevertretung",
			short: "Rat",
		},
		member: {
			article: "das",
			singular: "Mitglied",
			genitive: "Mitglieds",
			dative: "Mitglied",
			accusative: "Mitglied",
			plural: "Mitglieder",
		},
		part: {
			article: "der",
			singular: "Ortsteil",
			genitive: "Ortsteils",
			dative: "Ortsteil",
			accusative: "Ortsteil",
			plural: "Ortsteile",
			dativePlural: "Ortsteilen",
		},
	},
	en: {
		municipality: {
			singular: "municipality",
			plural: "municipalities",
			adjective: "municipal",
		},
		council: {
			singular: "municipal council",
			plural: "municipal councils",
			short: "council",
			shortPlural: "councils",
			slug: "municipal-council",
			briefSlug: "council",
		},
		member: {
			singular: "member",
			plural: "members",
		},
		part: {
			singular: "village",
			plural: "villages",
		},
	},
};

const VALID_CONCEPTS = new Set(["municipality", "council", "member", "part"]);
const VALID_LOCALES = new Set(["de", "en"]);
const VALID_ARTICLES = new Set<GermanArticle>(["der", "die", "das"]);
const SLUG_RE = /^[a-z0-9]+(?:-[a-z0-9]+)*$/;

const RESERVED_DE_KIND_SLUGS = new Set([
	"bundestag",
	"europa",
	"landtag",
	"kreistag",
	"buergermeister",
	"landrat",
	"volksentscheid",
	"buergerentscheid",
]);

const RESERVED_EN_KIND_SLUGS = new Set([
	"federal",
	"european",
	"state",
	"district-council",
	"mayor",
	"district-administrator",
	"state-referendum",
	"municipal-referendum",
]);

const RESERVED_DE_SLUGS = new Set([
	"wahlen",
	"wahl",
	"orte",
	"ort",
	"verlauf",
	"termine",
	"abstimmungen",
	"daten",
	"methode",
	"glossar",
	"ki-fragen",
	"en",
	"de",
	"404",
]);

const RESERVED_EN_SLUGS = new Set([
	"elections",
	"election",
	"places",
	"place",
	"history",
	"dates",
	"direct-votes",
	"data",
	"method",
	"glossary",
	"ask-ai",
	"de",
	"en",
	"404",
]);

const RESERVED_BRIEF_DE_PARTS = new Set([
	"kompakt",
	"orte",
	"wahlbeteiligung",
	"begriffe",
	"luecken",
	...RESERVED_DE_KIND_SLUGS,
]);
const RESERVED_BRIEF_EN_PARTS = new Set(["brief", "places", "turnout", "terms", "gaps", ...RESERVED_EN_KIND_SLUGS]);

// Every fixed glossary anchor id from glossary-de.ts / glossary-en.ts (except the council entry itself).
const RESERVED_GLOSSARY_IDS = new Set([
	"wahlberechtigte",
	"wahlbeteiligung",
	"erststimme",
	"zweitstimme",
	"wahlbezirk",
	"briefwahl",
	"briefwahlbezirk",
	"wahlschein",
	"urnenergebnis",
	"zaehlgrundlage",
	"gueltige-stimmen",
	"prozentpunkte",
	"uebrige",
	"vergleichswert",
	"bruch-zeitreihe",
	"stichwahl",
	"waehlergruppe",
	"direktmandat",
	"buergerentscheid",
	"volksentscheid",
	"quorum",
]);

function isPlainRecord(value: unknown): value is Record<string, unknown> {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

function assertAllowedKeys(
	table: Record<string, unknown>,
	allowed: ReadonlySet<string>,
	prefix: string,
	sourceLabel: string,
): void {
	for (const key of Object.keys(table)) {
		if (!allowed.has(key)) {
			throw new Error(`${sourceLabel}: unknown [words] entry "${prefix}.${key}".`);
		}
	}
}

function requireNonEmptyString(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string {
	const value = table[key];
	if (typeof value !== "string" || !value.trim()) {
		throw new Error(`${sourceLabel}: missing or empty [words] entry "${fieldPath}".`);
	}
	return value.trim();
}

function optionalNonEmptyString(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string | undefined {
	if (table[key] === undefined) return undefined;
	return requireNonEmptyString(table, key, fieldPath, sourceLabel);
}

function requireArticle(table: Record<string, unknown>, fieldPath: string, sourceLabel: string): GermanArticle {
	const value = requireNonEmptyString(table, "article", fieldPath, sourceLabel);
	if (!VALID_ARTICLES.has(value as GermanArticle)) {
		throw new Error(
			`${sourceLabel}: invalid [words] entry "${fieldPath}" (${JSON.stringify(value)}); expected "der", "die", or "das".`,
		);
	}
	return value as GermanArticle;
}

function requireSlug(table: Record<string, unknown>, key: string, fieldPath: string, sourceLabel: string): string {
	const value = requireNonEmptyString(table, key, fieldPath, sourceLabel);
	if (!SLUG_RE.test(value)) {
		throw new Error(
			`${sourceLabel}: invalid [words] slug "${fieldPath}" (${JSON.stringify(value)}); use ASCII letters a-z, digits and hyphens.`,
		);
	}
	return value;
}

function optionalSlug(
	table: Record<string, unknown>,
	key: string,
	fieldPath: string,
	sourceLabel: string,
): string | undefined {
	if (table[key] === undefined) return undefined;
	return requireSlug(table, key, fieldPath, sourceLabel);
}

function requireConceptTables(
	wordsTable: Record<string, unknown>,
	concept: "municipality" | "council" | "member" | "part",
	sourceLabel: string,
): { readonly de: Record<string, unknown>; readonly en: Record<string, unknown> } | null {
	const raw = wordsTable[concept];
	if (raw === undefined) return null;
	if (!isPlainRecord(raw)) {
		throw new Error(`${sourceLabel}: [words.${concept}] must be a TOML table with "de" and "en" entries.`);
	}
	assertAllowedKeys(raw, VALID_LOCALES, `words.${concept}`, sourceLabel);
	const deRaw = raw.de;
	const enRaw = raw.en;
	if (!isPlainRecord(deRaw)) {
		throw new Error(`${sourceLabel}: incomplete [words.${concept}] table — missing required "words.${concept}.de".`);
	}
	if (!isPlainRecord(enRaw)) {
		throw new Error(`${sourceLabel}: incomplete [words.${concept}] table — missing required "words.${concept}.en".`);
	}
	return { de: deRaw, en: enRaw };
}

function deriveAsciiSlug(raw: string): string {
	return raw
		.trim()
		.toLowerCase()
		.replace(/[^a-z0-9]+/g, "-")
		.replace(/^-+|-+$/g, "");
}

/**
 * Strictly parse and validate an optional `[words]` table from `instance.toml`.
 * Undeclared concepts keep `DEFAULT_WORDS`; any incomplete, malformed or unknown
 * entry throws an Error naming both `sourceLabel` and the exact key path.
 */
export function parseWordsConfig(rawWords: unknown, sourceLabel = "instance.toml"): InstanceWords {
	if (rawWords === undefined) return DEFAULT_WORDS;
	if (!isPlainRecord(rawWords)) {
		throw new Error(`${sourceLabel}: "words" must be a TOML table.`);
	}
	assertAllowedKeys(rawWords, VALID_CONCEPTS, "words", sourceLabel);

	let deMuni = DEFAULT_WORDS.de.municipality;
	let enMuni = DEFAULT_WORDS.en.municipality;
	const muniTables = requireConceptTables(rawWords, "municipality", sourceLabel);
	if (muniTables) {
		assertAllowedKeys(
			muniTables.de,
			new Set(["article", "singular", "genitive", "dative", "accusative", "plural", "slug"]),
			"words.municipality.de",
			sourceLabel,
		);
		assertAllowedKeys(
			muniTables.en,
			new Set(["singular", "plural", "adjective"]),
			"words.municipality.en",
			sourceLabel,
		);
		const singularDe = requireNonEmptyString(muniTables.de, "singular", "words.municipality.de.singular", sourceLabel);
		const slugDe = requireSlug(muniTables.de, "slug", "words.municipality.de.slug", sourceLabel);
		if (RESERVED_DE_SLUGS.has(slugDe) || RESERVED_BRIEF_DE_PARTS.has(slugDe)) {
			throw new Error(
				`${sourceLabel}: [words] entry "words.municipality.de.slug" (${JSON.stringify(slugDe)}) collides with a fixed election kind, route, or brief file name.`,
			);
		}
		deMuni = {
			article: requireArticle(muniTables.de, "words.municipality.de.article", sourceLabel),
			singular: singularDe,
			genitive: requireNonEmptyString(muniTables.de, "genitive", "words.municipality.de.genitive", sourceLabel),
			dative: requireNonEmptyString(muniTables.de, "dative", "words.municipality.de.dative", sourceLabel),
			accusative:
				optionalNonEmptyString(muniTables.de, "accusative", "words.municipality.de.accusative", sourceLabel) ??
				singularDe,
			plural: requireNonEmptyString(muniTables.de, "plural", "words.municipality.de.plural", sourceLabel),
			slug: slugDe,
		};
		enMuni = {
			singular: requireNonEmptyString(muniTables.en, "singular", "words.municipality.en.singular", sourceLabel),
			plural: requireNonEmptyString(muniTables.en, "plural", "words.municipality.en.plural", sourceLabel),
			adjective: requireNonEmptyString(muniTables.en, "adjective", "words.municipality.en.adjective", sourceLabel),
		};
	}

	let deCouncil = DEFAULT_WORDS.de.council;
	let enCouncil = DEFAULT_WORDS.en.council;
	const councilTables = requireConceptTables(rawWords, "council", sourceLabel);
	if (councilTables) {
		assertAllowedKeys(
			councilTables.de,
			new Set(["article", "singular", "genitive", "dative", "accusative", "plural", "slug", "short"]),
			"words.council.de",
			sourceLabel,
		);
		assertAllowedKeys(
			councilTables.en,
			new Set(["singular", "plural", "short", "short_plural", "slug", "brief_slug"]),
			"words.council.en",
			sourceLabel,
		);
		const singularDe = requireNonEmptyString(councilTables.de, "singular", "words.council.de.singular", sourceLabel);
		const slugDe = requireSlug(councilTables.de, "slug", "words.council.de.slug", sourceLabel);
		if (RESERVED_DE_SLUGS.has(slugDe) || RESERVED_BRIEF_DE_PARTS.has(slugDe) || RESERVED_GLOSSARY_IDS.has(slugDe)) {
			throw new Error(
				`${sourceLabel}: [words] entry "words.council.de.slug" (${JSON.stringify(slugDe)}) collides with a fixed route, election kind, brief file name, or glossary anchor.`,
			);
		}
		deCouncil = {
			article: requireArticle(councilTables.de, "words.council.de.article", sourceLabel),
			singular: singularDe,
			genitive: requireNonEmptyString(councilTables.de, "genitive", "words.council.de.genitive", sourceLabel),
			dative: requireNonEmptyString(councilTables.de, "dative", "words.council.de.dative", sourceLabel),
			accusative:
				optionalNonEmptyString(councilTables.de, "accusative", "words.council.de.accusative", sourceLabel) ??
				singularDe,
			plural: requireNonEmptyString(councilTables.de, "plural", "words.council.de.plural", sourceLabel),
			slug: slugDe,
			short: optionalNonEmptyString(councilTables.de, "short", "words.council.de.short", sourceLabel) ?? singularDe,
		};

		const singularEn = requireNonEmptyString(councilTables.en, "singular", "words.council.en.singular", sourceLabel);
		const pluralEn = requireNonEmptyString(councilTables.en, "plural", "words.council.en.plural", sourceLabel);
		const shortEn =
			optionalNonEmptyString(councilTables.en, "short", "words.council.en.short", sourceLabel) ?? singularEn;
		const shortPluralEn =
			optionalNonEmptyString(councilTables.en, "short_plural", "words.council.en.short_plural", sourceLabel) ??
			pluralEn;
		const slugEn = requireSlug(councilTables.en, "slug", "words.council.en.slug", sourceLabel);
		const enReferendumSlug = `${deriveAsciiSlug(enMuni.adjective)}-referendum`;
		if (RESERVED_EN_SLUGS.has(slugEn) || RESERVED_BRIEF_EN_PARTS.has(slugEn) || slugEn === enReferendumSlug) {
			throw new Error(
				`${sourceLabel}: [words] entry "words.council.en.slug" (${JSON.stringify(slugEn)}) collides with a fixed route, election kind, or brief file name.`,
			);
		}
		const explicitBriefSlugEn = optionalSlug(
			councilTables.en,
			"brief_slug",
			"words.council.en.brief_slug",
			sourceLabel,
		);
		const shortDerived = deriveAsciiSlug(shortEn);
		const briefSlugEn =
			explicitBriefSlugEn ??
			(shortDerived &&
			SLUG_RE.test(shortDerived) &&
			shortDerived !== slugEn &&
			shortDerived !== enReferendumSlug &&
			!RESERVED_BRIEF_EN_PARTS.has(shortDerived)
				? shortDerived
				: `${slugEn}-seats`);
		if (briefSlugEn === slugEn || briefSlugEn === enReferendumSlug || RESERVED_BRIEF_EN_PARTS.has(briefSlugEn)) {
			throw new Error(
				`${sourceLabel}: [words] entry "words.council.en.brief_slug" (${JSON.stringify(briefSlugEn)}) collides with another brief file name or election kind.`,
			);
		}
		enCouncil = {
			singular: singularEn,
			plural: pluralEn,
			short: shortEn,
			shortPlural: shortPluralEn,
			slug: slugEn,
			briefSlug: briefSlugEn,
		};
	}

	if (deMuni.slug === deCouncil.slug) {
		throw new Error(
			`${sourceLabel}: [words] entries "words.municipality.de.slug" and "words.council.de.slug" must differ (${JSON.stringify(deMuni.slug)}).`,
		);
	}

	let deMember = DEFAULT_WORDS.de.member;
	let enMember = DEFAULT_WORDS.en.member;
	const memberTables = requireConceptTables(rawWords, "member", sourceLabel);
	if (memberTables) {
		assertAllowedKeys(
			memberTables.de,
			new Set(["article", "singular", "genitive", "dative", "accusative", "plural"]),
			"words.member.de",
			sourceLabel,
		);
		assertAllowedKeys(memberTables.en, new Set(["singular", "plural"]), "words.member.en", sourceLabel);
		const singularDe = requireNonEmptyString(memberTables.de, "singular", "words.member.de.singular", sourceLabel);
		deMember = {
			article: requireArticle(memberTables.de, "words.member.de.article", sourceLabel),
			singular: singularDe,
			genitive: requireNonEmptyString(memberTables.de, "genitive", "words.member.de.genitive", sourceLabel),
			dative: requireNonEmptyString(memberTables.de, "dative", "words.member.de.dative", sourceLabel),
			accusative:
				optionalNonEmptyString(memberTables.de, "accusative", "words.member.de.accusative", sourceLabel) ?? singularDe,
			plural: requireNonEmptyString(memberTables.de, "plural", "words.member.de.plural", sourceLabel),
		};
		enMember = {
			singular: requireNonEmptyString(memberTables.en, "singular", "words.member.en.singular", sourceLabel),
			plural: requireNonEmptyString(memberTables.en, "plural", "words.member.en.plural", sourceLabel),
		};
	}

	let dePart = DEFAULT_WORDS.de.part;
	let enPart = DEFAULT_WORDS.en.part;
	const partTables = requireConceptTables(rawWords, "part", sourceLabel);
	if (partTables) {
		assertAllowedKeys(
			partTables.de,
			new Set(["article", "singular", "genitive", "dative", "accusative", "plural", "dative_plural"]),
			"words.part.de",
			sourceLabel,
		);
		assertAllowedKeys(partTables.en, new Set(["singular", "plural"]), "words.part.en", sourceLabel);
		const singularDe = requireNonEmptyString(partTables.de, "singular", "words.part.de.singular", sourceLabel);
		dePart = {
			article: requireArticle(partTables.de, "words.part.de.article", sourceLabel),
			singular: singularDe,
			genitive: requireNonEmptyString(partTables.de, "genitive", "words.part.de.genitive", sourceLabel),
			dative: requireNonEmptyString(partTables.de, "dative", "words.part.de.dative", sourceLabel),
			accusative:
				optionalNonEmptyString(partTables.de, "accusative", "words.part.de.accusative", sourceLabel) ?? singularDe,
			plural: requireNonEmptyString(partTables.de, "plural", "words.part.de.plural", sourceLabel),
			dativePlural: requireNonEmptyString(partTables.de, "dative_plural", "words.part.de.dative_plural", sourceLabel),
		};
		enPart = {
			singular: requireNonEmptyString(partTables.en, "singular", "words.part.en.singular", sourceLabel),
			plural: requireNonEmptyString(partTables.en, "plural", "words.part.en.plural", sourceLabel),
		};
	}

	return {
		de: { municipality: deMuni, council: deCouncil, member: deMember, part: dePart },
		en: { municipality: enMuni, council: enCouncil, member: enMember, part: enPart },
	};
}

interface ArticleDeterminers {
	readonly nom: string;
	readonly gen: string;
	readonly dat: string;
	readonly acc: string;
	readonly inDat: string;
	readonly inCurrentDat: string;
	readonly currentNomCap: string;
	readonly noneNom: string;
	readonly everyNomCap: string;
	readonly wholeNomCap: string;
	readonly wholeGen: string;
	readonly wholeAcc: string;
	readonly inWholeDat: string;
	readonly thisGen: string;
	readonly oneSingleGen: string;
	readonly itsGen: string;
	readonly smallIndefDat: string;
}

const DETERMINERS: Readonly<Record<GermanArticle, ArticleDeterminers>> = {
	der: {
		nom: "der",
		gen: "des",
		dat: "dem",
		acc: "den",
		inDat: "im",
		inCurrentDat: "im laufenden",
		currentNomCap: "Aktueller",
		noneNom: "kein",
		everyNomCap: "Jeder",
		wholeNomCap: "Gesamter",
		wholeGen: "des ganzen",
		wholeAcc: "den ganzen",
		inWholeDat: "im ganzen",
		thisGen: "dieses",
		oneSingleGen: "eines einzelnen",
		itsGen: "seines",
		smallIndefDat: "einem kleinen",
	},
	die: {
		nom: "die",
		gen: "der",
		dat: "der",
		acc: "die",
		inDat: "in der",
		inCurrentDat: "in der laufenden",
		currentNomCap: "Aktuelle",
		noneNom: "keine",
		everyNomCap: "Jede",
		wholeNomCap: "Gesamte",
		wholeGen: "der ganzen",
		wholeAcc: "die ganze",
		inWholeDat: "in der ganzen",
		thisGen: "dieser",
		oneSingleGen: "einer einzelnen",
		itsGen: "seiner",
		smallIndefDat: "einer kleinen",
	},
	das: {
		nom: "das",
		gen: "des",
		dat: "dem",
		acc: "das",
		inDat: "im",
		inCurrentDat: "im laufenden",
		currentNomCap: "Aktuelles",
		noneNom: "kein",
		everyNomCap: "Jedes",
		wholeNomCap: "Gesamtes",
		wholeGen: "des ganzen",
		wholeAcc: "das ganze",
		inWholeDat: "im ganzen",
		thisGen: "dieses",
		oneSingleGen: "eines einzelnen",
		itsGen: "seines",
		smallIndefDat: "einem kleinen",
	},
};

/** Combine a German word's explicitly declared forms with its article's determiners. */
export function germanForms(word: GermanWord): GermanForms {
	const d = DETERMINERS[word.article];
	return {
		singular: word.singular,
		genitive: word.genitive,
		dative: word.dative,
		accusative: word.accusative,
		plural: word.plural,
		defNom: `${d.nom} ${word.singular}`,
		defGen: `${d.gen} ${word.genitive}`,
		defDat: `${d.dat} ${word.dative}`,
		defAcc: `${d.acc} ${word.accusative}`,
		inDat: `${d.inDat} ${word.dative}`,
		inCurrentDat: `${d.inCurrentDat} ${word.dative}`,
		currentNomCap: `${d.currentNomCap} ${word.singular}`,
		noneNom: `${d.noneNom} ${word.singular}`,
		everyNomCap: `${d.everyNomCap} ${word.singular}`,
		wholeNomCap: `${d.wholeNomCap} ${word.singular}`,
		wholeGen: `${d.wholeGen} ${word.genitive}`,
		wholeAcc: `${d.wholeAcc} ${word.accusative}`,
		inWholeDat: `${d.inWholeDat} ${word.dative}`,
		thisGen: `${d.thisGen} ${word.genitive}`,
		oneSingleGen: `${d.oneSingleGen} ${word.genitive}`,
		itsGen: `${d.itsGen} ${word.genitive}`,
		smallIndefDat: `${d.smallIndefDat} ${word.dative}`,
	};
}

/** Capitalise the first character of a string without arithmetic operators. */
export function capitalize(text: string): string {
	return text ? `${text.slice(0, 1).toUpperCase()}${text.slice(1)}` : text;
}

function sameDeWord(a: GermanWord, b: GermanWord): boolean {
	return (
		a.article === b.article &&
		a.singular === b.singular &&
		a.genitive === b.genitive &&
		a.dative === b.dative &&
		a.accusative === b.accusative &&
		a.plural === b.plural
	);
}

function sameDeMunicipality(a: GermanMunicipalityWord, b: GermanMunicipalityWord): boolean {
	return sameDeWord(a, b) && a.slug === b.slug;
}

function sameDePart(a: GermanPartWord, b: GermanPartWord): boolean {
	return sameDeWord(a, b) && a.dativePlural === b.dativePlural;
}

function sameEnWord(a: EnglishWord, b: EnglishWord): boolean {
	return a.singular === b.singular && a.plural === b.plural;
}

/** True when all four concepts match DEFAULT_WORDS (today's words). */
export function isDefaultWords(words: InstanceWords): boolean {
	const d = DEFAULT_WORDS;
	return (
		sameDeMunicipality(words.de.municipality, d.de.municipality) &&
		sameDeWord(words.de.council, d.de.council) &&
		words.de.council.slug === d.de.council.slug &&
		words.de.council.short === d.de.council.short &&
		sameDeWord(words.de.member, d.de.member) &&
		sameDePart(words.de.part, d.de.part) &&
		words.en.municipality.singular === d.en.municipality.singular &&
		words.en.municipality.plural === d.en.municipality.plural &&
		words.en.municipality.adjective === d.en.municipality.adjective &&
		words.en.council.singular === d.en.council.singular &&
		words.en.council.plural === d.en.council.plural &&
		words.en.council.short === d.en.council.short &&
		words.en.council.shortPlural === d.en.council.shortPlural &&
		words.en.council.slug === d.en.council.slug &&
		words.en.council.briefSlug === d.en.council.briefSlug &&
		sameEnWord(words.en.member, d.en.member) &&
		sameEnWord(words.en.part, d.en.part)
	);
}

// Default-word helpers below preserve today's exact German/English compounds and
// rural-municipality phrasing when undeclared, and switch to compound-free
// phrasings when an instance declares its own words (never gluing nouns).

export function deMemberListLabel(member: GermanWord): string {
	return sameDeWord(member, DEFAULT_WORDS.de.member) ? "Amtliche Mitgliederliste" : `Amtliche Liste (${member.plural})`;
}

export function deMemberPagePhrase(member: GermanWord): string {
	return sameDeWord(member, DEFAULT_WORDS.de.member) ? "amtliche Mitgliedsseite" : "amtliche Seite";
}

export function deMemberPagesPhrase(member: GermanWord): string {
	return sameDeWord(member, DEFAULT_WORDS.de.member) ? "amtliche Mitgliedsseiten" : "amtliche Seiten";
}

export function deNotOwnMunicipalityResult(muni: GermanMunicipalityWord): string {
	return sameDeMunicipality(muni, DEFAULT_WORDS.de.municipality)
		? "kein eigenes Gemeindeergebnis für {municipality}"
		: `kein eigenes Ergebnis für ${germanForms(muni).defAcc} {municipality}`;
}

export function deMunicipalityLevelLabel(muni: GermanMunicipalityWord): string {
	return sameDeMunicipality(muni, DEFAULT_WORDS.de.municipality)
		? "Gemeindeebene"
		: `Ebene ${germanForms(muni).defGen}`;
}

export function deMethodPartPhrases(part: GermanPartWord): {
	readonly inParts: string;
	readonly itsPartGen: string;
	readonly forPartAcc: string;
	readonly inSmallPartDat: string;
} {
	if (sameDePart(part, DEFAULT_WORDS.de.part)) {
		return {
			inParts: "in Dörfern und Ortsteilen",
			itsPartGen: "seines Dorfes",
			forPartAcc: "Für das Dorf",
			inSmallPartDat: "in einem kleinen Dorf",
		};
	}
	const f = germanForms(part);
	return {
		inParts: `in ${part.dativePlural}`,
		itsPartGen: f.itsGen,
		forPartAcc: `Für ${f.defAcc}`,
		inSmallPartDat: `in ${f.smallIndefDat}`,
	};
}

export function enMethodPartPluralPhrase(part: EnglishWord): string {
	return sameEnWord(part, DEFAULT_WORDS.en.part) ? "villages and districts" : part.plural;
}

export function enPlacesLeadPartPhrase(part: EnglishWord): string {
	return sameEnWord(part, DEFAULT_WORDS.en.part) ? "village and district" : part.singular;
}
