// German glossary copy for the elections portal (/glossar/).
// At most 25 terms genuinely used by the portal, one plain sentence each,
// written for residents with no party judged.

import { germanForms, type InstanceWords } from "../lib/words.ts";

export interface GlossaryEntry {
	readonly id: string;
	readonly term: string;
	readonly germanTerm: string | null;
	readonly definition: string;
}

export function buildGlossaryDe(words: InstanceWords["de"]) {
	const muni = germanForms(words.municipality);
	const council = words.council;
	const part = words.part;
	return {
		heading: "Glossar",
		lead: "Die wichtigsten Begriffe rund um die Wahlergebnisse, jeweils in einem kurzen Satz erklärt.",
		terms: [
			{
				id: "wahlberechtigte",
				term: "Wahlberechtigte",
				germanTerm: null,
				definition: "Alle Bürgerinnen und Bürger, die für eine Wahl im Wählerverzeichnis stehen und abstimmen dürfen.",
			},
			{
				id: "wahlbeteiligung",
				term: "Wahlbeteiligung",
				germanTerm: null,
				definition: "Der Anteil der Wahlberechtigten, die bei einer Wahl tatsächlich eine Stimme abgegeben haben.",
			},
			{
				id: "erststimme",
				term: "Erststimme",
				germanTerm: null,
				definition:
					"Deine Stimme für eine einzelne Kandidatin oder einen einzelnen Kandidaten direkt aus deinem Wahlkreis.",
			},
			{
				id: "zweitstimme",
				term: "Zweitstimme",
				germanTerm: null,
				definition:
					"Deine Stimme für die Landesliste einer Partei, die vor allem über die Sitzverteilung im Parlament entscheidet.",
			},
			{
				id: "wahlbezirk",
				term: "Wahlbezirk",
				germanTerm: null,
				definition: `Ein kleines Gebiet aus festgelegten Straßen mit eigenem Wahllokal, für das ${muni.defNom} Stimmen gesondert auszählt.`,
			},
			{
				id: "briefwahl",
				term: "Briefwahl",
				germanTerm: null,
				definition: "Die Stimmabgabe per Post oder vorab im Rathaus statt am Wahltag im Wahllokal.",
			},
			{
				id: "briefwahlbezirk",
				term: "Briefwahlbezirk",
				germanTerm: null,
				definition:
					"Ein eigener Auszählbezirk, in dem Briefwahlstimmen aus mehreren Wahlbezirken zusammen gezählt werden.",
			},
			{
				id: "wahlschein",
				term: "Wahlschein",
				germanTerm: null,
				definition:
					"Die amtliche Bescheinigung, mit der du per Briefwahl oder in einem anderen Wahllokal deines Wahlkreises abstimmen kannst.",
			},
			{
				id: "urnenergebnis",
				term: "Urnenergebnis",
				germanTerm: null,
				definition: `Das Ergebnis allein aus den Wahllokalen eines Ortes oder ${muni.defGen}, ohne gesondert gezählte Briefwahlstimmen.`,
			},
			{
				id: "zaehlgrundlage",
				term: "Zählgrundlage",
				germanTerm: null,
				definition:
					"Die Angabe an jeder Zahl, ob sie an der Urne, per Brief, zusammen oder ohne Briefwahl gezählt wurde; bei verschiedener Grundlage können amtliche Anteile nebeneinanderstehen, ein Unterschied steht dann nicht dabei.",
			},
			{
				id: "gueltige-stimmen",
				term: "Gültige und ungültige Stimmen",
				germanTerm: null,
				definition:
					"Nur gültige Stimmen zählen für die Prozentanteile der Wahlvorschläge, während ungültige Stimmzettel allein bei der Wahlbeteiligung mitzählen.",
			},
			{
				id: "prozentpunkte",
				term: "Prozentpunkte (Pp.)",
				germanTerm: null,
				definition:
					"Der einfache Unterschied zwischen zwei Prozentanteilen, etwa plus zwei Prozentpunkte von zwanzig auf zweiundzwanzig Prozent.",
			},
			{
				id: "uebrige",
				term: "Übrige",
				germanTerm: null,
				definition:
					"Alle Wahlvorschläge unter fünf Prozent sowie amtlich zusammengefasste Sammelgruppen in einer Wahl, die nach einer festen Regel gebündelt werden und sich einzeln aufklappen lassen.",
			},
			{
				id: "vergleichswert",
				term: "Vergleichswert",
				germanTerm: null,
				definition: `Die Bezugszeile ${muni.wholeGen} auf genau derselben Zählgrundlage wie die ${part.plural}, bei gesonderter Briefwahl also das Urnenergebnis ${muni.defGen}.`,
			},
			{
				id: "bruch-zeitreihe",
				term: "Bruch in der Zeitreihe",
				germanTerm: null,
				definition:
					"Eine unterbrochene Linie im Verlauf, weil neue Grenzen, eine andere Zählweise oder eine fehlende Wahl keinen sauberen Vergleich erlauben.",
			},
			{
				id: "stichwahl",
				term: "Stichwahl",
				germanTerm: null,
				definition:
					"Ein zweiter Wahlgang zwischen den beiden stärksten Kandidierenden, wenn im ersten Wahlgang niemand mehr als die Hälfte der Stimmen erhält.",
			},
			{
				id: council.slug,
				term: council.singular,
				germanTerm: null,
				definition: `Das von den Bürgerinnen und Bürgern gewählte Parlament ${muni.defGen}, das über Satzungen, Haushalt und Vorhaben entscheidet.`,
			},
			{
				id: "waehlergruppe",
				term: "Wählergruppe",
				germanTerm: null,
				definition:
					"Eine örtliche Vereinigung von Bürgerinnen und Bürgern, die ohne Parteistatus zu einer Kommunalwahl antritt.",
			},
			{
				id: "direktmandat",
				term: "Direktmandat",
				germanTerm: null,
				definition:
					"Ein Sitz für die Person mit den meisten Stimmen im eigenen Wahlkreis; bei Bundestagswahlen gilt das seit 2025 nur, wenn die Zweitstimmen ihrer Partei den Sitz decken.",
			},
			{
				id: "buergerentscheid",
				term: "Bürgerentscheid und Bürgerbegehren",
				germanTerm: null,
				definition: `Eine direkte Abstimmung aller Stimmberechtigten ${muni.defGen} über eine Sachfrage, die meist durch ein erfolgreiches Bürgerbegehren aus der Bürgerschaft entsteht.`,
			},
			{
				id: "volksentscheid",
				term: "Volksentscheid",
				germanTerm: null,
				definition:
					"Eine direkte Abstimmung der Stimmberechtigten im gesamten Bundesland über ein Gesetz oder eine politische Frage.",
			},
			{
				id: "quorum",
				term: "Quorum",
				germanTerm: null,
				definition:
					"Der gesetzlich vorgeschriebene Mindestanteil aller Stimmberechtigten, der einer direkten Abstimmung zustimmen muss, damit sie gilt.",
			},
		] as readonly GlossaryEntry[],
	};
}

export type GlossaryCopy = ReturnType<typeof buildGlossaryDe>;
export type GlossaryTermId = string;
