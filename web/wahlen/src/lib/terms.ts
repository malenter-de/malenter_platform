// Pure glossary term resolution and first-use-per-page text annotation for
// inline Term popovers. Contains zero arithmetic operators and zero .sort() calls;
// surface phrases are pre-ordered longest-first so longer phrases always win.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import type { GlossaryTermId } from "../copy/glossary-de.ts";
import { copy } from "../copy/index.ts";
import { loadWahlenWordsSync } from "./portal-config.ts";
import { glossaryAnchor } from "./routes.ts";
import type { InstanceWords } from "./words.ts";

export interface TermPopoverData {
	readonly id: string;
	readonly termId: GlossaryTermId;
	readonly label: string;
	readonly term: string;
	readonly definition: string;
	readonly href: string;
	readonly linkLabel: string;
	readonly linkAriaLabel: string;
	readonly fallbackAriaLabel: string;
	readonly lang?: string;
}

export type TermTextSegment =
	| { kind: "text"; value: string }
	| { kind: "term"; term: TermPopoverData; keepBefore?: string; keepAfter?: string };

interface TermPattern {
	readonly termId: GlossaryTermId;
	readonly phrase: string;
	readonly caseSensitive?: boolean;
}

// Pre-ordered longest phrase first per locale so regex alternation prefers
// longer matches without needing runtime sorting. Dynamic instance words are
// inserted into the pre-ordered list by length comparison (zero arithmetic).
const BASE_TERM_PHRASES_DE: readonly TermPattern[] = [
	{ termId: "bruch-zeitreihe", phrase: "Brüche in der Zeitreihe" },
	{ termId: "bruch-zeitreihe", phrase: "Bruch in der Zeitreihe" },
	{ termId: "gueltige-stimmen", phrase: "ungültige Stimmzettel" },
	{ termId: "gueltige-stimmen", phrase: "ungültigen Stimmzetteln" },
	{ termId: "gueltige-stimmen", phrase: "ungültige Stimmen" },
	{ termId: "gueltige-stimmen", phrase: "ungültigen Stimmen" },
	{ termId: "gueltige-stimmen", phrase: "gültige Stimmen" },
	{ termId: "gueltige-stimmen", phrase: "gültigen Stimmen" },
	{ termId: "briefwahlbezirk", phrase: "Briefwahlbezirken" },
	{ termId: "briefwahlbezirk", phrase: "Briefwahlbezirke" },
	{ termId: "briefwahlbezirk", phrase: "Briefwahlbezirk" },
	{ termId: "wahlberechtigte", phrase: "Wahlberechtigten" },
	{ termId: "wahlberechtigte", phrase: "Wahlberechtigte" },
	{ termId: "wahlbeteiligung", phrase: "Wahlbeteiligung" },
	{ termId: "buergerentscheid", phrase: "Bürgerentscheiden" },
	{ termId: "buergerentscheid", phrase: "Bürgerentscheide" },
	{ termId: "buergerentscheid", phrase: "Bürgerentscheid" },
	{ termId: "buergerentscheid", phrase: "Bürgerbegehren" },
	{ termId: "volksentscheid", phrase: "Volksentscheiden" },
	{ termId: "volksentscheid", phrase: "Volksentscheide" },
	{ termId: "volksentscheid", phrase: "Volksentscheid" },
	{ termId: "vergleichswert", phrase: "Vergleichswert" },
	{ termId: "zaehlgrundlage", phrase: "Zählgrundlage" },
	{ termId: "urnenergebnis", phrase: "Urnenergebnisse" },
	{ termId: "urnenergebnis", phrase: "Urnenergebnis" },
	{ termId: "prozentpunkte", phrase: "Prozentpunkten" },
	{ termId: "prozentpunkte", phrase: "Prozentpunkte" },
	{ termId: "direktmandat", phrase: "Direktmandate" },
	{ termId: "direktmandat", phrase: "Direktmandat" },
	{ termId: "waehlergruppe", phrase: "Wählergruppen" },
	{ termId: "waehlergruppe", phrase: "Wählergruppe" },
	{ termId: "zweitstimme", phrase: "Zweitstimmen" },
	{ termId: "zweitstimme", phrase: "Zweitstimme" },
	{ termId: "erststimme", phrase: "Erststimmen" },
	{ termId: "erststimme", phrase: "Erststimme" },
	{ termId: "wahlbezirk", phrase: "Wahlbezirken" },
	{ termId: "wahlbezirk", phrase: "Wahlbezirke" },
	{ termId: "wahlbezirk", phrase: "Wahlbezirk" },
	{ termId: "wahlschein", phrase: "Wahlscheinen" },
	{ termId: "wahlschein", phrase: "Wahlscheine" },
	{ termId: "wahlschein", phrase: "Wahlschein" },
	{ termId: "briefwahl", phrase: "Briefwahlstimmen" },
	{ termId: "briefwahl", phrase: "Briefwahl" },
	{ termId: "stichwahl", phrase: "Stichwahlen" },
	{ termId: "stichwahl", phrase: "Stichwahl" },
	{ termId: "uebrige", phrase: "Übrige" },
	{ termId: "quorum", phrase: "Quorum" },
	{ termId: "prozentpunkte", phrase: "Pp.", caseSensitive: true },
];

const BASE_TERM_PHRASES_EN: readonly TermPattern[] = [
	{ termId: "buergerentscheid", phrase: "citizens' petitions" },
	{ termId: "bruch-zeitreihe", phrase: "breaks in the series" },
	{ termId: "bruch-zeitreihe", phrase: "break in the series" },
	{ termId: "bruch-zeitreihe", phrase: "comparability break" },
	{ termId: "prozentpunkte", phrase: "percentage points" },
	{ termId: "volksentscheid", phrase: "state referendums" },
	{ termId: "volksentscheid", phrase: "state referendum" },
	{ termId: "wahlbezirk", phrase: "polling districts" },
	{ termId: "wahlbezirk", phrase: "polling district" },
	{ termId: "urnenergebnis", phrase: "ballot-box result" },
	{ termId: "wahlberechtigte", phrase: "entitled voters" },
	{ termId: "briefwahlbezirk", phrase: "postal districts" },
	{ termId: "briefwahlbezirk", phrase: "postal district" },
	{ termId: "zaehlgrundlage", phrase: "counting basis" },
	{ termId: "gueltige-stimmen", phrase: "invalid ballots" },
	{ termId: "gueltige-stimmen", phrase: "invalid votes" },
	{ termId: "gueltige-stimmen", phrase: "valid votes" },
	{ termId: "briefwahl", phrase: "postal ballots" },
	{ termId: "briefwahl", phrase: "postal voting" },
	{ termId: "briefwahl", phrase: "postal votes" },
	{ termId: "wahlschein", phrase: "polling cards" },
	{ termId: "wahlschein", phrase: "polling card" },
	{ termId: "waehlergruppe", phrase: "voter groups" },
	{ termId: "waehlergruppe", phrase: "voter group" },
	{ termId: "direktmandat", phrase: "direct seats" },
	{ termId: "direktmandat", phrase: "direct seat" },
	{ termId: "zweitstimme", phrase: "second votes" },
	{ termId: "zweitstimme", phrase: "second vote" },
	{ termId: "erststimme", phrase: "first votes" },
	{ termId: "erststimme", phrase: "first vote" },
	{ termId: "vergleichswert", phrase: "yardstick" },
	{ termId: "wahlbeteiligung", phrase: "turnout" },
	{ termId: "stichwahl", phrase: "run-off" },
	{ termId: "quorum", phrase: "quorum" },
	{ termId: "uebrige", phrase: "Other", caseSensitive: true },
	{ termId: "prozentpunkte", phrase: "pp", caseSensitive: true },
];

function insertLongestFirst(list: TermPattern[], seen: Set<string>, entry: TermPattern): void {
	const key = entry.phrase.toLowerCase();
	if (!key || seen.has(key)) return;
	seen.add(key);
	const idx = list.findIndex((existing) => existing.phrase.length < entry.phrase.length);
	if (idx < 0) list.push(entry);
	else list.splice(idx, 0, entry);
}

function buildTermPhrases(words: InstanceWords): Readonly<Record<Locale, readonly TermPattern[]>> {
	const deList: TermPattern[] = [...BASE_TERM_PHRASES_DE];
	const deSeen = new Set(deList.map((e) => e.phrase.toLowerCase()));
	const councilDe = words.de.council;
	for (const phrase of [
		councilDe.plural,
		councilDe.genitive,
		councilDe.dative,
		councilDe.accusative,
		councilDe.singular,
	]) {
		insertLongestFirst(deList, deSeen, { termId: councilDe.slug, phrase });
	}

	const enList: TermPattern[] = [...BASE_TERM_PHRASES_EN];
	const enSeen = new Set(enList.map((e) => e.phrase.toLowerCase()));
	const adjEn = words.en.municipality.adjective;
	insertLongestFirst(enList, enSeen, { termId: "buergerentscheid", phrase: `${adjEn} referendums` });
	insertLongestFirst(enList, enSeen, { termId: "buergerentscheid", phrase: `${adjEn} referendum` });
	insertLongestFirst(enList, enSeen, { termId: councilDe.slug, phrase: words.en.council.plural });
	insertLongestFirst(enList, enSeen, { termId: councilDe.slug, phrase: words.en.council.singular });

	return { de: deList, en: enList };
}

export const TERM_PHRASES: Readonly<Record<Locale, readonly TermPattern[]>> = buildTermPhrases(loadWahlenWordsSync());

function escapeRegExp(value: string): string {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

interface CompiledMatcher {
	readonly regex: RegExp;
	readonly byLowerPhrase: ReadonlyMap<string, TermPattern>;
}

function compileMatcher(locale: Locale): CompiledMatcher {
	const byLowerPhrase = new Map<string, TermPattern>();
	const parts: string[] = [];
	for (const entry of TERM_PHRASES[locale]) {
		byLowerPhrase.set(entry.phrase.toLowerCase(), entry);
		parts.push(escapeRegExp(entry.phrase));
	}
	const alternation = parts.join("|");
	const regex = new RegExp(`(?<![\\p{L}\\p{N}-])(${alternation})(?![\\p{L}\\p{N}-])`, "giu");
	return { regex, byLowerPhrase };
}

const matchers: Readonly<Record<Locale, CompiledMatcher>> = {
	de: compileMatcher("de"),
	en: compileMatcher("en"),
};

function sanitizeIdPart(raw: string): string {
	return raw.replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "p";
}

// A term is a button, and a line may break on either side of one. What belongs to the
// word stays on its line: a number joined by a no-break space, brackets, quotation
// marks and the punctuation that follows.
const KEEP_BEFORE = /([^\s]+\u00A0|[([„“"‚‘«»]+)$/;
const KEEP_AFTER = /^(\u00A0[^\s]+|[.,:;!?)\]“”"‘’«»…/-]+)/;

export interface PageTermTracker {
	readonly locale: Locale;
	readonly prefix: string;
	readonly seen: Set<GlossaryTermId>;
}

/** Create a per-page tracker so each glossary term links on its first use on that page. */
export function createPageTermTracker(locale: Locale, pagePrefix: string): PageTermTracker {
	return {
		locale,
		prefix: sanitizeIdPart(pagePrefix),
		seen: new Set<GlossaryTermId>(),
	};
}

/** Claim popover data for a glossary term if it has not yet been explained on this page. */
export function claimTermPopover(
	termId: GlossaryTermId,
	label: string,
	tracker: PageTermTracker,
	lang?: string,
): TermPopoverData | null {
	if (tracker.seen.has(termId)) return null;
	const t = copy[tracker.locale];
	const entry = t.glossary.terms.find((item) => item.id === termId);
	if (!entry) return null;
	tracker.seen.add(termId);
	return {
		id: `term-${tracker.prefix}-${termId}`,
		termId: entry.id,
		label,
		term: entry.term,
		definition: entry.definition,
		href: glossaryAnchor(tracker.locale, entry.id),
		linkLabel: t.ui.termGlossaryLink,
		linkAriaLabel: fill(t.ui.termGlossaryAria, { term: entry.term }),
		fallbackAriaLabel: fill(t.ui.termFallbackAria, { label }),
		lang,
	};
}

/**
 * Split plain text into text and Term segments, linking only the first occurrence
 * of each glossary term within the tracker's page.
 */
export function annotateTextWithTerms(
	text: string,
	tracker: PageTermTracker,
	allowedTermIds?: ReadonlySet<GlossaryTermId>,
): TermTextSegment[] {
	if (!text) return [];
	const { regex, byLowerPhrase } = matchers[tracker.locale];
	const segments: TermTextSegment[] = [];
	let isMatch = false;

	for (const part of text.split(regex)) {
		const matched = isMatch;
		isMatch = !isMatch;
		if (!part) continue;

		if (matched) {
			const entry = byLowerPhrase.get(part.toLowerCase());
			const caseOk = entry ? !entry.caseSensitive || part === entry.phrase : false;
			if (entry && caseOk && (!allowedTermIds || allowedTermIds.has(entry.termId)) && !tracker.seen.has(entry.termId)) {
				const popover = claimTermPopover(entry.termId, part, tracker);
				if (popover) {
					let keepBefore: string | undefined;
					const prevText = segments.at(-1);
					if (prevText && prevText.kind === "text") {
						const prefixMatch = prevText.value.match(KEEP_BEFORE);
						if (prefixMatch && prefixMatch.index !== undefined) {
							keepBefore = prefixMatch[1];
							prevText.value = prevText.value.slice(0, prefixMatch.index);
							if (!prevText.value) segments.pop();
						}
					}
					segments.push(keepBefore ? { kind: "term", term: popover, keepBefore } : { kind: "term", term: popover });
					continue;
				}
			}
		}

		let remaining = part;
		const prev = segments.at(-1);
		if (prev && prev.kind === "term" && prev.keepAfter === undefined) {
			const nbspMatch = remaining.match(KEEP_AFTER);
			if (nbspMatch) {
				prev.keepAfter = nbspMatch[1];
				remaining = remaining.slice(nbspMatch[1].length);
			}
		}
		if (!remaining) continue;

		const tail = segments.at(-1);
		if (tail && tail.kind === "text") {
			tail.value = `${tail.value}${remaining}`;
		} else {
			segments.push({ kind: "text", value: remaining });
		}
	}

	return segments;
}
