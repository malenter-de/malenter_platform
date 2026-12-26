// Pure glossary term resolution and first-occurrence-per-section text
// annotation for inline Term popovers (hh-web-terms Requirement 1 & 8).
// Keeps all catalogue lookups and regex matching out of components.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { type GlossaryTermId, glossaryAnchor } from "../i18n/routes.ts";
import { fill, glueInlineMiddots } from "./text.ts";

export interface TermPopoverData {
	/** Unique DOM id for the native popover element. */
	id: string;
	/** Stable glossary term id (anchor target on /glossar/ or /en/glossary/). */
	termId: GlossaryTermId;
	/** Visible surface text rendered inside the dotted-underlined trigger button. */
	label: string;
	/** Glossary term title shown at the top of the popover. */
	term: string;
	/** One-sentence definition from the glossary catalogue. */
	definition: string;
	/** Anchor URL targeting the term on the glossary page. */
	href: string;
	/** Visible link text inside the popover ("im Glossar" / "in the glossary"). */
	linkLabel: string;
	/** Accessible name disambiguating links to different term anchors (WCAG 2.4.4 & 2.5.3). */
	linkAriaLabel: string;
	/** Optional language tag on the visible trigger text. */
	lang?: string;
	/** Immediately preceding opening punctuation kept on the same line as the trigger (e.g. "("). */
	leadingPunct?: string;
	/** Immediately following closing/sentence punctuation kept on the same line as the trigger (e.g. ").", "."). */
	trailingPunct?: string;
}

export type TermTextSegment = { kind: "text"; value: string } | { kind: "term"; term: TermPopoverData };

interface TermPattern {
	termId: GlossaryTermId;
	phrase: string;
}

// Surface forms per locale. Longest phrases win automatically when compiled into one alternation.
const TERM_PHRASES: Record<Locale, readonly TermPattern[]> = {
	de: [
		{ termId: "interne-leistungsbeziehungen", phrase: "interne Leistungsbeziehungen" },
		{ termId: "interne-leistungsbeziehungen", phrase: "internen Leistungsbeziehungen" },
		{ termId: "interne-leistungsbeziehungen", phrase: "interne Verrechnungen" },
		{ termId: "interne-leistungsbeziehungen", phrase: "internen Verrechnungen" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentliche Erträge" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentlichen Erträge" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentliche Aufwendungen" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentlichen Aufwendungen" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentlicher Haushalt" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentlichen Haushalt" },
		{ termId: "ordentlicher-haushalt", phrase: "ordentlichen Haushalts" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "Fehlbetrag" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "Fehlbetrags" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "Überschuss" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "Überschusses" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "Defizit" },
		{ termId: "einwohner-amtlich", phrase: "amtlich gemeldete Einwohnerinnen und Einwohner" },
		{ termId: "einwohner-amtlich", phrase: "amtliche Einwohnerzahlen" },
		{ termId: "einwohner-amtlich", phrase: "amtliche Einwohnerzahl" },
		{ termId: "verpflichtungsermaechtigung", phrase: "Verpflichtungsermächtigungen" },
		{ termId: "verpflichtungsermaechtigung", phrase: "Verpflichtungsermächtigung" },
		{ termId: "produktbereich-produktgruppe", phrase: "Produktbereich" },
		{ termId: "produktbereich-produktgruppe", phrase: "Produktbereiche" },
		{ termId: "produktbereich-produktgruppe", phrase: "Produktgruppe" },
		{ termId: "produktbereich-produktgruppe", phrase: "Produktgruppen" },
		{ termId: "produktbereich-produktgruppe", phrase: "Produktrahmen" },
		{ termId: "ergebnisplan", phrase: "Gesamtergebnisplan" },
		{ termId: "ergebnisplan", phrase: "Gesamtergebnisrechnung" },
		{ termId: "ergebnisplan", phrase: "Teilergebnisplan" },
		{ termId: "ergebnisplan", phrase: "Ergebnisrechnung" },
		{ termId: "ergebnisplan", phrase: "Ergebnisplans" },
		{ termId: "ergebnisplan", phrase: "Ergebnisplan" },
		{ termId: "finanzplan", phrase: "Gesamtfinanzplan" },
		{ termId: "finanzplan", phrase: "Gesamtfinanzrechnung" },
		{ termId: "finanzplan", phrase: "Teilfinanzplan" },
		{ termId: "finanzplan", phrase: "Finanzrechnung" },
		{ termId: "finanzplan", phrase: "Finanzplans" },
		{ termId: "finanzplan", phrase: "Finanzplan" },
		{ termId: "kassenbestand", phrase: "Kassenbestände" },
		{ termId: "kassenbestand", phrase: "Kassenbestands" },
		{ termId: "kassenbestand", phrase: "Kassenbestand" },
		{ termId: "kassenkredit", phrase: "Kassenkrediten" },
		{ termId: "kassenkredit", phrase: "Kassenkredite" },
		{ termId: "kassenkredit", phrase: "Kassenkredits" },
		{ termId: "kassenkredit", phrase: "Kassenkredit" },
		{ termId: "uebertragene-ermaechtigungen", phrase: "übertragene Ermächtigungen" },
		{ termId: "uebertragene-ermaechtigungen", phrase: "übertragenen Ermächtigungen" },
		{ termId: "uebertragene-ermaechtigungen", phrase: "Übertragene Ermächtigungen" },
		{ termId: "finanzplanung", phrase: "Finanzplanungsjahre" },
		{ termId: "finanzplanung", phrase: "Finanzplanung" },
		{ termId: "haushaltsplan", phrase: "Haushaltsplänen" },
		{ termId: "haushaltsplan", phrase: "Haushaltspläne" },
		{ termId: "haushaltsplan", phrase: "Haushaltsplans" },
		{ termId: "haushaltsplan", phrase: "Haushaltsplan" },
		{ termId: "nachtragshaushalt", phrase: "Nachtragshaushalten" },
		{ termId: "nachtragshaushalt", phrase: "Nachtragshaushalte" },
		{ termId: "nachtragshaushalt", phrase: "Nachtragshaushalts" },
		{ termId: "nachtragshaushalt", phrase: "Nachtragshaushalt" },
		{ termId: "nachtragshaushalt", phrase: "Nachträgen" },
		{ termId: "nachtragshaushalt", phrase: "Nachträge" },
		{ termId: "nachtragshaushalt", phrase: "Nachtrags" },
		{ termId: "nachtragshaushalt", phrase: "Nachtrag" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufiges Ist-Ergebnis" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufiges Ergebnis" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufigen Ergebnis" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufige Ergebnisse" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufigen" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "vorläufig" },
		{ termId: "ist-ergebnis", phrase: "Ist-Ergebnisse" },
		{ termId: "ist-ergebnis", phrase: "Ist-Ergebnis" },
		{ termId: "ertraege", phrase: "Erträgen" },
		{ termId: "ertraege", phrase: "Erträge" },
		{ termId: "aufwendungen", phrase: "Aufwendungen" },
		{ termId: "ergebnis", phrase: "Jahresergebnis" },
		{ termId: "ergebnis", phrase: "Gesamtergebnis" },
		{ termId: "ergebnis", phrase: "Ergebnis" },
		{ termId: "ansatz", phrase: "Vorjahresansatz" },
		{ termId: "ansatz", phrase: "Ansätzen" },
		{ termId: "ansatz", phrase: "Ansätze" },
		{ termId: "ansatz", phrase: "Ansatz" },
		{ termId: "teilplan", phrase: "Teilplänen" },
		{ termId: "teilplan", phrase: "Teilpläne" },
		{ termId: "teilplan", phrase: "Teilplan" },
		{ termId: "produkt", phrase: "Produktbudget" },
		{ termId: "produkt", phrase: "Produkten" },
		{ termId: "produkt", phrase: "Produkte" },
		{ termId: "produkt", phrase: "Produkt" },
		{ termId: "kernhaushalt", phrase: "Kernhaushalts" },
		{ termId: "kernhaushalt", phrase: "Kernhaushalt" },
		{ termId: "hebesatz", phrase: "Hebesätzen" },
		{ termId: "hebesatz", phrase: "Hebesätze" },
		{ termId: "hebesatz", phrase: "Hebesatz" },
		{ termId: "umlage", phrase: "Finanzausgleichsumlage" },
		{ termId: "umlage", phrase: "Gewerbesteuerumlage" },
		{ termId: "umlage", phrase: "Kreisumlage" },
		{ termId: "umlage", phrase: "Amtsumlage" },
		{ termId: "umlage", phrase: "Schulumlage" },
		{ termId: "umlage", phrase: "Umlagen" },
		{ termId: "umlage", phrase: "Umlage" },
		{ termId: "schulden-kredite", phrase: "Kreditaufnahmen" },
		{ termId: "schulden-kredite", phrase: "Kreditaufnahme" },
		{ termId: "schulden-kredite", phrase: "Kredittilgungen" },
		{ termId: "schulden-kredite", phrase: "Kredittilgung" },
		{ termId: "schulden-kredite", phrase: "Verschuldung" },
		{ termId: "schulden-kredite", phrase: "Schulden" },
		{ termId: "schulden-kredite", phrase: "Krediten" },
		{ termId: "schulden-kredite", phrase: "Kredite" },
		{ termId: "schulden-kredite", phrase: "Kredit" },
		{ termId: "schulden-kredite", phrase: "Tilgungen" },
		{ termId: "schulden-kredite", phrase: "Tilgung" },
		{ termId: "investition", phrase: "Investitionstätigkeit" },
		{ termId: "investition", phrase: "Investitionen" },
		{ termId: "investition", phrase: "Investition" },
		{ termId: "zuweisung", phrase: "Schlüsselzuweisungen" },
		{ termId: "zuweisung", phrase: "Schlüsselzuweisung" },
		{ termId: "zuweisung", phrase: "Zuweisungen" },
		{ termId: "zuweisung", phrase: "Zuweisung" },
		{ termId: "doppik", phrase: "Doppik" },
		{ termId: "kameralistik", phrase: "Kameralistik" },
		{ termId: "bruch-zeitreihe", phrase: "Bruch in der Zeitreihe" },
		{ termId: "bruch-zeitreihe", phrase: "Brüche in der Zeitreihe" },
		{ termId: "bruch-zeitreihe", phrase: "Zeitreihenbruch" },
		{ termId: "bruch-zeitreihe", phrase: "Zeitreihenbrüche" },
	],
	en: [
		{ termId: "interne-leistungsbeziehungen", phrase: "internal charges between units" },
		{ termId: "interne-leistungsbeziehungen", phrase: "internal charges" },
		{ termId: "einwohner-amtlich", phrase: "officially registered residents" },
		{ termId: "einwohner-amtlich", phrase: "official count of residents" },
		{ termId: "einwohner-amtlich", phrase: "official resident count" },
		{ termId: "verpflichtungsermaechtigung", phrase: "commitment authorisations" },
		{ termId: "verpflichtungsermaechtigung", phrase: "commitment authorisation" },
		{ termId: "produktbereich-produktgruppe", phrase: "product framework" },
		{ termId: "produktbereich-produktgruppe", phrase: "product areas" },
		{ termId: "produktbereich-produktgruppe", phrase: "product area" },
		{ termId: "produktbereich-produktgruppe", phrase: "product groups" },
		{ termId: "produktbereich-produktgruppe", phrase: "product group" },
		{ termId: "ergebnisplan", phrase: "overall result plan" },
		{ termId: "ergebnisplan", phrase: "overall result statement" },
		{ termId: "ergebnisplan", phrase: "partial result plan" },
		{ termId: "ergebnisplan", phrase: "result statement" },
		{ termId: "ergebnisplan", phrase: "result plan" },
		{ termId: "finanzplan", phrase: "overall financial plan" },
		{ termId: "finanzplan", phrase: "overall financial statement" },
		{ termId: "finanzplan", phrase: "partial financial plan" },
		{ termId: "finanzplan", phrase: "financial statement" },
		{ termId: "finanzplan", phrase: "financial plan" },
		{ termId: "kassenbestand", phrase: "cash balances" },
		{ termId: "kassenbestand", phrase: "cash balance" },
		{ termId: "kassenkredit", phrase: "cash loans" },
		{ termId: "kassenkredit", phrase: "cash loan" },
		{ termId: "uebertragene-ermaechtigungen", phrase: "carried-over authorisations" },
		{ termId: "uebertragene-ermaechtigungen", phrase: "carried-over authorisation" },
		{ termId: "finanzplanung", phrase: "financial planning" },
		{ termId: "haushaltsplan", phrase: "budget plans" },
		{ termId: "haushaltsplan", phrase: "budget plan" },
		{ termId: "nachtragshaushalt", phrase: "supplementary budgets" },
		{ termId: "nachtragshaushalt", phrase: "supplementary budget" },
		{ termId: "nachtragshaushalt", phrase: "supplements" },
		{ termId: "nachtragshaushalt", phrase: "supplement" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "provisional actual result" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "provisional results" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "provisional result" },
		{ termId: "vorlaeufiges-ergebnis", phrase: "provisional" },
		{ termId: "ist-ergebnis", phrase: "actual results" },
		{ termId: "ist-ergebnis", phrase: "actual result" },
		{ termId: "ordentlicher-haushalt", phrase: "ordinary income and expenses" },
		{ termId: "ordentlicher-haushalt", phrase: "ordinary budget" },
		{ termId: "ordentlicher-haushalt", phrase: "ordinary income" },
		{ termId: "ordentlicher-haushalt", phrase: "ordinary expenses" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "deficit" },
		{ termId: "fehlbetrag-ueberschuss", phrase: "surplus" },
		{ termId: "ergebnis", phrase: "ordinary balance" },
		{ termId: "ergebnis", phrase: "annual result" },
		{ termId: "ergebnis", phrase: "overall result" },
		{ termId: "ergebnis", phrase: "result" },
		{ termId: "ansatz", phrase: "planned estimates" },
		{ termId: "ansatz", phrase: "planned estimate" },
		{ termId: "ansatz", phrase: "previous plan" },
		{ termId: "teilplan", phrase: "partial plans" },
		{ termId: "teilplan", phrase: "partial plan" },
		{ termId: "produkt", phrase: "products" },
		{ termId: "produkt", phrase: "product" },
		{ termId: "kernhaushalt", phrase: "core budget" },
		{ termId: "hebesatz", phrase: "assessment rates" },
		{ termId: "hebesatz", phrase: "assessment rate" },
		{ termId: "umlage", phrase: "district levy" },
		{ termId: "umlage", phrase: "trade tax levy" },
		{ termId: "umlage", phrase: "levies" },
		{ termId: "umlage", phrase: "levy" },
		{ termId: "schulden-kredite", phrase: "loan repayments" },
		{ termId: "schulden-kredite", phrase: "loan repayment" },
		{ termId: "schulden-kredite", phrase: "borrowing" },
		{ termId: "schulden-kredite", phrase: "repayments" },
		{ termId: "schulden-kredite", phrase: "repayment" },
		{ termId: "schulden-kredite", phrase: "loans" },
		{ termId: "schulden-kredite", phrase: "loan" },
		{ termId: "schulden-kredite", phrase: "debt" },
		{ termId: "investition", phrase: "investments" },
		{ termId: "investition", phrase: "investment" },
		{ termId: "zuweisung", phrase: "key grants" },
		{ termId: "zuweisung", phrase: "key grant" },
		{ termId: "zuweisung", phrase: "grants" },
		{ termId: "zuweisung", phrase: "grant" },
		{ termId: "doppik", phrase: "Doppik" },
		{ termId: "kameralistik", phrase: "Kameralistik" },
		{ termId: "bruch-zeitreihe", phrase: "break in a time series" },
		{ termId: "bruch-zeitreihe", phrase: "breaks in the time series" },
		{ termId: "bruch-zeitreihe", phrase: "time-series break" },
		{ termId: "bruch-zeitreihe", phrase: "series break" },
	],
};

function escapeRegExp(value: string): string {
	return value.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

interface CompiledMatcher {
	regex: RegExp;
	byLowerPhrase: Map<string, GlossaryTermId>;
}

function compileMatcher(locale: Locale): CompiledMatcher {
	const sorted = [...TERM_PHRASES[locale]].sort((a, b) => b.phrase.length - a.phrase.length);
	const byLowerPhrase = new Map<string, GlossaryTermId>();
	for (const entry of sorted) {
		byLowerPhrase.set(entry.phrase.toLowerCase(), entry.termId);
	}
	const alternation = sorted.map((entry) => escapeRegExp(entry.phrase)).join("|");
	const regex = new RegExp(`(?<![\\p{L}\\p{N}-])(${alternation})(?![\\p{L}\\p{N}-])`, "giu");
	return { regex, byLowerPhrase };
}

const matchers: Record<Locale, CompiledMatcher> = {
	de: compileMatcher("de"),
	en: compileMatcher("en"),
};

function sanitizeIdPart(raw: string): string {
	return raw.replace(/[^a-zA-Z0-9_-]+/g, "-").replace(/^-+|-+$/g, "") || "s";
}

export interface SectionTermTracker {
	readonly locale: Locale;
	readonly prefix: string;
	readonly seen: Set<GlossaryTermId>;
	nextId(termId: GlossaryTermId): string;
}

/** Create a per-section tracker so each glossary term is annotated at most once in that section. */
export function createSectionTermTracker(locale: Locale, sectionPrefix: string): SectionTermTracker {
	const cleanPrefix = sanitizeIdPart(sectionPrefix);
	let seq = 0;
	const seen = new Set<GlossaryTermId>();
	return {
		locale,
		prefix: cleanPrefix,
		seen,
		nextId(termId: GlossaryTermId): string {
			seq += 1;
			return `term-${cleanPrefix}-${termId}-${seq}`;
		},
	};
}

/** Build TermPopoverData for a known glossary term if not yet explained in this section. */
export function claimTermPopover(
	termId: GlossaryTermId,
	label: string,
	tracker: SectionTermTracker,
	lang?: string,
): TermPopoverData | null {
	if (tracker.seen.has(termId)) return null;
	const t = copy[tracker.locale];
	const entry = t.pages.glossary.terms.find((item) => item.id === termId);
	if (!entry) return null;
	tracker.seen.add(termId);
	return {
		id: tracker.nextId(termId),
		termId: entry.id,
		label,
		term: entry.term,
		definition: entry.short,
		href: glossaryAnchor(tracker.locale, entry.id),
		linkLabel: t.ui.termPopoverGlossaryLink,
		linkAriaLabel: fill(t.ui.termPopoverGlossaryAria, { term: entry.term }),
		lang,
	};
}

const LEADING_TERM_PUNCT_RE = /[([„“"]+$/;
const TRAILING_TERM_PUNCT_RE = /^(?:[.,;:!?)\]}“”"]+|[ \u00A0]·)+/;

/**
 * Split plain text into text and Term segments, annotating ONLY the first
 * occurrence of each glossary term within the tracker's section.
 * Adjacent opening/closing punctuation is bound to the TermPopoverData so
 * a `<button>` trigger never breaks before a closing bracket or full stop.
 * Optionally restrict matching to an allowlist of term ids.
 */
export function annotateTextWithTerms(
	text: string,
	tracker: SectionTermTracker,
	allowedTermIds?: ReadonlySet<GlossaryTermId>,
): TermTextSegment[] {
	if (!text) return [];
	const sourceText = glueInlineMiddots(text);
	const { regex, byLowerPhrase } = matchers[tracker.locale];
	regex.lastIndex = 0;
	const segments: TermTextSegment[] = [];
	let cursor = 0;

	for (const match of sourceText.matchAll(regex)) {
		const matchedText = match[0];
		const start = match.index ?? 0;
		const termId = byLowerPhrase.get(matchedText.toLowerCase());
		if (!termId) continue;
		if (allowedTermIds && !allowedTermIds.has(termId)) continue;
		if (tracker.seen.has(termId)) continue;

		const popover = claimTermPopover(termId, matchedText, tracker);
		if (!popover) continue;

		let before = start > cursor ? sourceText.slice(cursor, start) : "";
		const leadMatch = LEADING_TERM_PUNCT_RE.exec(before);
		if (leadMatch) {
			popover.leadingPunct = leadMatch[0];
			before = before.slice(0, before.length - leadMatch[0].length);
		}
		if (before) {
			segments.push({ kind: "text", value: before });
		}

		let nextCursor = start + matchedText.length;
		const trailMatch = TRAILING_TERM_PUNCT_RE.exec(sourceText.slice(nextCursor));
		if (trailMatch) {
			popover.trailingPunct = trailMatch[0].replace(/ ·/g, "\u00A0·");
			nextCursor += trailMatch[0].length;
		}

		segments.push({ kind: "term", term: popover });
		cursor = nextCursor;
	}

	if (cursor < sourceText.length) {
		segments.push({ kind: "text", value: sourceText.slice(cursor) });
	}
	return segments;
}

/** Append literal trailing punctuation (such as ":") to the end of a segment list without splitting it from a trailing Term. */
export function appendSegmentTrailingPunct(segments: readonly TermTextSegment[], punct: string): TermTextSegment[] {
	if (!punct || segments.length === 0) return [...segments];
	const out = segments.map((s) => (s.kind === "term" ? { kind: "term" as const, term: { ...s.term } } : { ...s }));
	const last = out[out.length - 1];
	if (last.kind === "term") {
		last.term.trailingPunct = `${last.term.trailingPunct ?? ""}${punct}`;
	} else {
		last.value = `${last.value}${punct}`;
	}
	return out;
}

/** Check whether a TermTextSegment array contains at least one interactive Term popover. */
export function hasTermSegments(segments: readonly TermTextSegment[] | undefined): boolean {
	return Boolean(segments?.some((seg) => seg.kind === "term"));
}
