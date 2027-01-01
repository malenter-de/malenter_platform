// Finds a declared German word that stands in the wrong case.
//
// Real nouns hide the mistake: "Stadt" is the same word in every case, and
// "der" is right before "Stadtrat" in one case and wrong in another. So the
// copy is built with invented words, one per case ("Qratnom", "Qratgen", …),
// for a masculine, a feminine and a neuter noun. Then the form itself says
// which case the sentence uses, and the words before it say which it needs.

const CONCEPTS = ["muni", "rat", "mit", "teil"];
const CASE_OF_SUFFIX = { nom: "nom", gen: "gen", dat: "dat", akk: "akk", plu: "plural", dpl: "dativePlural" };

/** One concept's invented forms, as `[words.<concept>.de]` declares them. */
export function caseWord(concept, article) {
	return {
		article,
		singular: `Q${concept}nom`,
		genitive: `Q${concept}gen`,
		dative: `Q${concept}dat`,
		accusative: `Q${concept}akk`,
		plural: `Q${concept}plu`,
	};
}

const words = (list) => new Set(list.split(" "));

// The cases a determiner (or an adjective standing in for one) leaves open.
const DETERMINERS = {
	der: [
		["nom", words("der dieser jeder ein kein sein ihr aktueller gesamter früherer")],
		["gen", words("des dieses jedes eines keines seines ihres")],
		["dat", words("dem diesem jedem einem keinem seinem ihrem im am vom zum beim")],
		["akk", words("den diesen jeden einen keinen seinen ihren")],
	],
	die: [
		["nom", words("die diese jede eine keine seine ihre aktuelle gesamte frühere")],
		["akk", words("die diese jede eine keine seine ihre")],
		["gen", words("der dieser jeder einer keiner seiner ihrer")],
		["dat", words("der dieser jeder einer keiner seiner ihrer zur")],
	],
	das: [
		["nom", words("das dieses jedes ein kein sein ihr aktuelles gesamtes früheres")],
		["akk", words("das dieses jedes ein kein sein ihr")],
		["gen", words("des dieses jedes eines keines seines ihres")],
		["dat", words("dem diesem jedem einem keinem seinem ihrem im am vom zum beim")],
	],
};
const ANY_DETERMINER = new Set(Object.values(DETERMINERS).flatMap((rows) => rows.flatMap(([, set]) => [...set])));

// An adjective after a determiner: the determiner before it decides.
const WEAK_ADJECTIVES = words(
	"ganze ganzen laufende laufenden einzelne einzelnen kleine kleinen aktuellen früheren gesamten eigenen",
);

const PREPOSITIONS = [
	[["dat"], words("mit von aus bei nach seit zu gegenüber")],
	[["akk"], words("für durch ohne gegen um")],
	[["dat", "akk"], words("in an auf über unter vor hinter neben zwischen")],
	[["gen"], words("wegen während innerhalb außerhalb statt")],
];
const casesAfterPreposition = (word) => PREPOSITIONS.find(([, set]) => set.has(word.toLowerCase()))?.[0];
const TAKES_DATIVE_PLURAL = words("den mit von aus bei nach seit zu in an auf");

const isNoun = (word) => /^\p{Lu}/u.test(word) && !/^Q(?:muni|rat|mit|teil)/.test(word);

/**
 * Every invented form in `text` that does not fit the words before it.
 * `genders` maps a concept to its article: `{ muni: "die", rat: "der", … }`.
 */
export function wrongCases(text, genders) {
	const errors = [];
	for (const match of text.matchAll(/Q(muni|rat|mit|teil)(nom|gen|dat|akk|plu|dpl)(?![a-z])/g)) {
		const [form, concept, suffix] = match;
		const used = CASE_OF_SUFFIX[suffix];
		const clause =
			text
				.slice(0, match.index)
				.split(/[.,;:!?()[\]–—/|"„“»«]/)
				.at(-1) ?? "";
		const before = clause.trim().split(/\s+/).filter(Boolean);
		const fail = (why) => errors.push(`${why}: "${[...before.slice(-4), form].join(" ")}"`);

		let last = before.at(-1)?.toLowerCase();
		if (last === undefined) continue;
		if (used === "plural") {
			if (TAKES_DATIVE_PLURAL.has(last)) fail("plural without its dative form");
			continue;
		}
		if (used === "dativePlural") {
			if (!TAKES_DATIVE_PLURAL.has(last)) fail("dative plural without a word that asks for it");
			continue;
		}

		const rest = [...before];
		while (rest.length > 1 && WEAK_ADJECTIVES.has(last)) {
			rest.pop();
			last = rest.at(-1).toLowerCase();
		}
		if (casesAfterPreposition(last)) {
			fail("no article after a preposition");
			continue;
		}
		if (!ANY_DETERMINER.has(last)) {
			if (used !== "nom") fail("a bent form without a determiner");
			continue;
		}
		const open = DETERMINERS[genders[concept]].filter(([, set]) => set.has(last)).map(([name]) => name);
		if (!open.includes(used)) {
			fail(`"${last}" does not go with the ${used} of a ${genders[concept]}-word`);
			continue;
		}
		const governor = rest.at(-2);
		if (governor === undefined) continue;
		const needed = casesAfterPreposition(governor);
		if (needed && !needed.includes(used)) fail(`"${governor}" does not take the ${used}`);
		// "Zusammensetzung der Stadtrat": a noun directly before asks for the genitive.
		else if (used === "nom" && /^(?:der|die|das)$/.test(last) && isNoun(governor)) {
			fail("nominative where the noun before it asks for a genitive");
		}
	}
	return errors;
}

/** The invented words for all four concepts with the given articles. */
export function caseWords(genders) {
	const forms = Object.fromEntries(CONCEPTS.map((concept) => [concept, caseWord(concept, genders[concept])]));
	return {
		municipality: { ...forms.muni, slug: "qmuni" },
		council: { ...forms.rat, slug: "qrat", short: forms.rat.singular },
		member: forms.mit,
		part: { ...forms.teil, dativePlural: "Qteildpl" },
	};
}

/** The same words as a `[words]` table for an `instance.toml`. */
export function caseWordsToml(genders) {
	const english = {
		municipality: { singular: "city", plural: "cities", adjective: "city" },
		council: { singular: "city council", plural: "city councils", slug: "city-council" },
		member: { singular: "councillor", plural: "councillors" },
		part: { singular: "district", plural: "districts" },
	};
	const table = (name, entries) =>
		`[${name}]\n${Object.entries(entries)
			.map(([key, value]) => `${key === "dativePlural" ? "dative_plural" : key} = ${JSON.stringify(value)}`)
			.join("\n")}\n`;
	return Object.entries(caseWords(genders))
		.map(([concept, de]) => table(`words.${concept}.de`, de) + table(`words.${concept}.en`, english[concept]))
		.join("\n");
}
