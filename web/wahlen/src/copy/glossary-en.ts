// British English glossary copy for the elections portal (/en/glossary/).
// Matches glossary-de.ts entry for entry, keeping official German terms in
// brackets for lang="de" display.

import { capitalize, type InstanceWords } from "../lib/words.ts";
import type { GlossaryCopy } from "./glossary-de.ts";

export function buildGlossaryEn(words: InstanceWords): GlossaryCopy {
	const muni = words.en.municipality;
	const adj = muni.adjective;
	const adjCap = capitalize(adj);
	const councilEn = words.en.council;
	const councilDe = words.de.council;
	return {
		heading: "Glossary",
		lead: "The key terms used across the elections portal, each explained in one short sentence.",
		terms: [
			{
				id: "wahlberechtigte",
				term: "Entitled voters",
				germanTerm: "Wahlberechtigte",
				definition: "All residents listed on the electoral roll who are eligible to vote in an election.",
			},
			{
				id: "wahlbeteiligung",
				term: "Turnout",
				germanTerm: "Wahlbeteiligung",
				definition: "The share of entitled voters who actually cast a ballot in an election.",
			},
			{
				id: "erststimme",
				term: "First vote",
				germanTerm: "Erststimme",
				definition: "Your vote for an individual candidate standing directly in your constituency.",
			},
			{
				id: "zweitstimme",
				term: "Second vote",
				germanTerm: "Zweitstimme",
				definition: "Your vote for a party list, which mainly decides how seats are shared in parliament.",
			},
			{
				id: "wahlbezirk",
				term: "Polling district",
				germanTerm: "Wahlbezirk",
				definition: `A small set of streets with its own polling station for which the ${muni.singular} counts ballots separately.`,
			},
			{
				id: "briefwahl",
				term: "Postal voting",
				germanTerm: "Briefwahl",
				definition:
					"Casting your ballot by post or in advance at the town hall instead of at a polling station on election day.",
			},
			{
				id: "briefwahlbezirk",
				term: "Postal district",
				germanTerm: "Briefwahlbezirk",
				definition:
					"A separate counting unit where postal ballots from several polling districts are pooled and counted together.",
			},
			{
				id: "wahlschein",
				term: "Polling card",
				germanTerm: "Wahlschein",
				definition:
					"The official certificate allowing you to vote by post or at another polling station within your constituency.",
			},
			{
				id: "urnenergebnis",
				term: "Ballot-box result",
				germanTerm: "Urnenergebnis",
				definition:
					"The result counted at polling stations alone, excluding postal ballots that were counted in separate postal districts.",
			},
			{
				id: "zaehlgrundlage",
				term: "Counting basis",
				germanTerm: "Zählgrundlage",
				definition:
					"The label beside every figure stating whether it counts ballot-box votes, postal votes, both together, or omits post; where counting bases differ, official shares can stand side by side without a difference.",
			},
			{
				id: "gueltige-stimmen",
				term: "Valid and invalid votes",
				germanTerm: "Gültige und ungültige Stimmen",
				definition:
					"Only valid votes enter party share percentages, whereas invalid ballots count only towards turnout.",
			},
			{
				id: "prozentpunkte",
				term: "Percentage points (pp)",
				germanTerm: "Prozentpunkte",
				definition:
					"The simple difference between two percentage shares, such as plus two percentage points from twenty to twenty-two per cent.",
			},
			{
				id: "uebrige",
				term: "Other",
				germanTerm: "Übrige",
				definition:
					"All options below five per cent and any residual summary groups already grouped in the official file, folded by one neutral rule and expandable with a single click.",
			},
			{
				id: "vergleichswert",
				term: "Yardstick",
				germanTerm: "Vergleichswert",
				definition: `The ${muni.singular} reference row on the exact same counting basis as the places, meaning the ballot-box total whenever postal votes are pooled.`,
			},
			{
				id: "bruch-zeitreihe",
				term: "Break in the series",
				germanTerm: "Bruch in der Zeitreihe",
				definition:
					"An interrupted line over time where redrawn boundaries, a different counting basis, or a missing election prevents a clean comparison.",
			},
			{
				id: "stichwahl",
				term: "Run-off",
				germanTerm: "Stichwahl",
				definition:
					"A second ballot between the top two candidates when nobody wins more than half the votes in the first round.",
			},
			{
				id: councilDe.slug,
				term: capitalize(councilEn.singular),
				germanTerm: councilDe.singular,
				definition: `The locally elected ${councilEn.short} of the ${muni.singular} that decides bylaws, the budget, and local projects.`,
			},
			{
				id: "waehlergruppe",
				term: "Voter group",
				germanTerm: "Wählergruppe",
				definition: `A local association of residents that stands in a ${adj} election without being a political party.`,
			},
			{
				id: "direktmandat",
				term: "Direct seat",
				germanTerm: "Direktmandat",
				definition:
					"A seat for the candidate with the most votes in their ward or constituency; in federal elections since 2025 only if their party's second votes cover it.",
			},
			{
				id: "buergerentscheid",
				term: `${adjCap} referendum and petition`,
				germanTerm: "Bürgerentscheid und Bürgerbegehren",
				definition: `A direct vote of all eligible residents in the ${muni.singular} on a local question, usually triggered by a citizens' petition.`,
			},
			{
				id: "volksentscheid",
				term: "State referendum",
				germanTerm: "Volksentscheid",
				definition: "A direct vote of eligible residents across the whole federal state on a law or public question.",
			},
			{
				id: "quorum",
				term: "Quorum",
				germanTerm: "Quorum",
				definition:
					"The statutory minimum share of all eligible voters that must vote in favour for a direct vote to take effect.",
			},
		],
	};
}
