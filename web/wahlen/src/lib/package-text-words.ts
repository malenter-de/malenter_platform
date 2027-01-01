// Adapts the fixed bilingual sentences shipped by packages/wahlen
// (reference_areas.toml, _references_notes.py, _glance_rules.py,
// _anomaly_texts.py, checks_reasons.py) to the instance's declared [words].
// With DEFAULT_WORDS this is a strict no-op (zero bytes changed).
// Never guesses German compounds or inflections from a noun. Zero arithmetic.

import { germanForms, type InstanceWords, isDefaultWords } from "./words.ts";

const SKIP_KEYS = new Set([
	"kind",
	"scope",
	"level",
	"coverage",
	"area_level",
	"slug",
	"url",
	"official_url",
	"profile_url",
	"sha256",
	"id",
	"ars",
	"key",
	"party_key",
	"alliance_key",
	"source_id",
	"basis",
	"status",
]);

interface PackageSentenceMap {
	readonly exact: ReadonlyMap<string, string>;
	readonly suffixPairs: readonly (readonly [string, string])[];
}

function buildPackageSentenceMap(words: InstanceWords): PackageSentenceMap {
	const muniDe = germanForms(words.de.municipality);
	const enMuni = words.en.municipality.singular;
	const enMuniPlural = words.en.municipality.plural;
	const enAdj = words.en.municipality.adjective;
	const enCouncil = words.en.council.singular;

	const deIndefDatMuni =
		words.de.municipality.article === "die"
			? `keiner ${words.de.municipality.dative}`
			: `keinem ${words.de.municipality.dative}`;

	const exact = new Map<string, string>([
		// packages/wahlen/src/wahlen/data/reference_areas.toml
		[
			"Für eine Gemeindewahl gibt es kein Ergebnis für ganz Deutschland: Jede Gemeinde wählt ihre eigene Vertretung.",
			`Für eine Gemeindewahl gibt es kein Ergebnis für ganz Deutschland: ${muniDe.everyNomCap} wählt eine eigene Vertretung.`,
		],
		[
			"There is no nationwide result for a municipal election: each municipality elects its own council.",
			`There is no nationwide result for a ${enCouncil} election: each ${enMuni} elects its own council.`,
		],
		[
			"There is no nationwide result for a municipal council election: each municipality elects its own council.",
			`There is no nationwide result for a ${enCouncil} election: each ${enMuni} elects its own council.`,
		],
		[
			"Für eine Bürgermeisterwahl gibt es kein Ergebnis für ganz Deutschland: Jede Gemeinde wählt ihr eigenes Gemeindeoberhaupt.",
			`Für eine Bürgermeisterwahl gibt es kein Ergebnis für ganz Deutschland: ${muniDe.everyNomCap} wählt ein eigenes Oberhaupt.`,
		],
		[
			"There is no nationwide result for a mayoral election: each municipality elects its own mayor.",
			`There is no nationwide result for a mayoral election: each ${enMuni} elects its own mayor.`,
		],
		[
			"Für einen Bürgerentscheid gibt es kein übergeordnetes Vergleichsergebnis: Jede Gemeinde stimmt über ihre eigene Frage ab.",
			`Für einen Bürgerentscheid gibt es kein übergeordnetes Vergleichsergebnis: ${muniDe.everyNomCap} stimmt über eine eigene Frage ab.`,
		],
		[
			"There is no higher-level comparison for a municipal referendum: each municipality votes on its own question.",
			`There is no higher-level comparison for a ${enAdj} referendum: each ${enMuni} votes on its own question.`,
		],

		// packages/wahlen/src/wahlen/_references_notes.py & _glance_rules.py
		[
			"Kein Eintrag im Gemeinde- oder Ortsergebnis für die Wahl dazwischen.",
			`Kein Eintrag im Ergebnis ${muniDe.defGen} oder eines Ortes für die Wahl dazwischen.`,
		],
		[
			"No entry in the municipality or place result for the election in between.",
			`No entry in the ${enMuni} or place result for the election in between.`,
		],
		[
			"Für die Gemeinde liegt kein Ergebnis auf derselben Zählgrundlage wie für die Orte vor.",
			`Für ${muniDe.defAcc} liegt kein Ergebnis auf derselben Zählgrundlage wie für die Orte vor.`,
		],
		[
			"No municipality result is available on the same counting basis as the places.",
			`No ${enMuni} result is available on the same counting basis as the places.`,
		],
		[
			"Für diesen Wahlvorschlag liegt im Gemeindeergebnis dieser Zählgrundlage kein Wert vor.",
			`Für diesen Wahlvorschlag liegt im Ergebnis ${muniDe.defGen} auf dieser Zählgrundlage kein Wert vor.`,
		],
		[
			"No figure is reported for this option in the municipality result on this basis.",
			`No figure is reported for this option in the ${enMuni} result on this basis.`,
		],

		// packages/wahlen/src/wahlen/_anomaly_texts.py
		[
			"Der Briefwahlbezirk in der Quelldatei enthält Briefwahlstimmen weiterer Gemeinden. Das Gemeindeergebnis weist daher nur die Urnenstimmen (ohne Briefwahl) aus; Wahlbeteiligung und Stimmenanteile für die Gesamtgemeinde werden nicht berechnet.",
			`Der Briefwahlbezirk in der Quelldatei enthält Briefwahlstimmen weiterer ${muniDe.plural}. Das Ergebnis ${muniDe.defGen} weist daher nur die Urnenstimmen (ohne Briefwahl) aus; Wahlbeteiligung und Stimmenanteile ${muniDe.wholeGen} werden nicht berechnet.`,
		],
		[
			"The postal district in the source file contains postal votes from other municipalities. The municipality result therefore shows ballot-box votes only (without postal votes); overall turnout and vote shares are not calculated.",
			`The postal district in the source file contains postal votes from other ${enMuniPlural}. The ${enMuni} result therefore shows ballot-box votes only (without postal votes); overall turnout and vote shares are not calculated.`,
		],
		[
			"Der Briefwahlbezirk in der Quelldatei ist keiner Gemeinde eindeutig zugeordnet. Das Gemeindeergebnis weist daher nur die Urnenstimmen (ohne Briefwahl) aus; Wahlbeteiligung und Stimmenanteile für die Gesamtgemeinde werden nicht berechnet.",
			`Der Briefwahlbezirk in der Quelldatei ist ${deIndefDatMuni} eindeutig zugeordnet. Das Ergebnis ${muniDe.defGen} weist daher nur die Urnenstimmen (ohne Briefwahl) aus; Wahlbeteiligung und Stimmenanteile ${muniDe.wholeGen} werden nicht berechnet.`,
		],
		[
			"The postal district in the source file is not linked unambiguously to a municipality. The municipality result therefore shows ballot-box votes only (without postal votes); overall turnout and vote shares are not calculated.",
			`The postal district in the source file is not linked unambiguously to a ${enMuni}. The ${enMuni} result therefore shows ballot-box votes only (without postal votes); overall turnout and vote shares are not calculated.`,
		],
		[
			"Mindestens ein Wahlbezirk in der Quelldatei enthält Briefwahlstimmen anderer Gemeinden. Wahlbeteiligung und Stimmenanteile werden für die betroffenen Ergebnisse nicht berechnet.",
			`Mindestens ein Wahlbezirk in der Quelldatei enthält Briefwahlstimmen anderer ${muniDe.plural}. Wahlbeteiligung und Stimmenanteile werden für die betroffenen Ergebnisse nicht berechnet.`,
		],
		[
			"At least one polling district in the source file contains postal votes from other municipalities. Turnout and vote shares are not calculated for the affected results.",
			`At least one polling district in the source file contains postal votes from other ${enMuniPlural}. Turnout and vote shares are not calculated for the affected results.`,
		],
		[
			"Mindestens ein Wahlbezirk weist mehr Briefwahlstimmen als eigene Wahlscheine aus, während die Wahlscheine der gesamten Gemeinde alle Briefwahlstimmen abdecken. Das Gemeindeergebnis und alle Orte umfassen die Briefwahlstimmen; für den betroffenen Ort wird die Wahlbeteiligung wegen der höheren Zahl an Briefwahlstimmen nicht berechnet, die Stimmenanteile und Vergleiche bleiben ausgewiesen.",
			`Mindestens ein Wahlbezirk weist mehr Briefwahlstimmen als eigene Wahlscheine aus, während die Wahlscheine ${muniDe.wholeGen} alle Briefwahlstimmen abdecken. Das Ergebnis ${muniDe.defGen} und alle Orte umfassen die Briefwahlstimmen; für den betroffenen Ort wird die Wahlbeteiligung wegen der höheren Zahl an Briefwahlstimmen nicht berechnet, die Stimmenanteile und Vergleiche bleiben ausgewiesen.`,
		],
		[
			"At least one polling district records more postal votes than its own polling cards, while the municipality's total polling cards cover all postal votes. The municipality result and all places include postal votes; turnout is withheld for the affected place because postal votes exceed its own polling cards, while vote shares and comparisons remain shown.",
			`At least one polling district records more postal votes than its own polling cards, while the ${enMuni}'s total polling cards cover all postal votes. The ${enMuni} result and all places include postal votes; turnout is withheld for the affected place because postal votes exceed its own polling cards, while vote shares and comparisons remain shown.`,
		],
	]);

	// packages/wahlen/src/wahlen/checks_reasons.py (prefixed by contest label)
	const suffixPairs: readonly (readonly [string, string])[] = [
		[
			": Abgleich nur auf Gemeindeebene (Wahlbezirke nicht verglichen).",
			`: Abgleich nur auf Ebene ${muniDe.defGen} (Wahlbezirke nicht verglichen).`,
		],
		[
			": compared at municipality total only (polling districts not compared).",
			`: compared at ${enMuni} total only (polling districts not compared).`,
		],
	];

	return { exact, suffixPairs };
}

function adaptString(text: string, map: PackageSentenceMap): string {
	const direct = map.exact.get(text);
	if (direct !== undefined) return direct;
	for (const [oldSuffix, newSuffix] of map.suffixPairs) {
		if (text.endsWith(oldSuffix)) {
			const prefix = text.split(oldSuffix)[0] ?? "";
			return `${prefix}${newSuffix}`;
		}
	}
	return text;
}

function walkValue(value: unknown, map: PackageSentenceMap, key = ""): unknown {
	if (typeof value === "string") {
		if (SKIP_KEYS.has(key) || value.startsWith("http://") || value.startsWith("https://")) {
			return value;
		}
		return adaptString(value, map);
	}
	if (Array.isArray(value)) {
		return value.map((item) => walkValue(item, map, key));
	}
	if (value !== null && typeof value === "object") {
		const out: Record<string, unknown> = {};
		for (const [k, v] of Object.entries(value)) {
			out[k] = walkValue(v, map, k);
		}
		return out;
	}
	return value;
}

/**
 * Adapt known package-shipped sentences in a validated API answer to `words`.
 * Returns `value` unchanged when `words` equals `DEFAULT_WORDS`.
 */
export function adaptPackageTexts<T>(value: T, words: InstanceWords): T {
	if (isDefaultWords(words)) return value;
	const map = buildPackageSentenceMap(words);
	return walkValue(value, map) as T;
}
