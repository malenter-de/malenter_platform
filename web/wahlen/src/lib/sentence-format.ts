// Template rendering and list-joining primitives for headline finding sentences.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill, tokenize } from "../shared/text.ts";
import type { ElectionRef, Seats } from "./api/client.ts";
import { formatCount, formatSharePercent, isoYear } from "./format.ts";
import { annotateTextWithTerms, type PageTermTracker, type TermTextSegment } from "./terms.ts";

export interface SentenceRun {
	readonly text: string;
	readonly strong?: boolean;
	readonly lang?: string;
	readonly segments?: readonly TermTextSegment[];
}

export interface SentenceModel {
	readonly runs: readonly SentenceRun[];
	readonly plainText: string;
	readonly findingKey?: string;
}

/** Attach a model-derived semantic finding key to a SentenceModel. */
export function withFindingKey(sentence: SentenceModel | null, findingKey: string): SentenceModel | null {
	if (!sentence) return null;
	return { ...sentence, findingKey };
}

export interface SlotValue {
	readonly text: string;
	readonly strong?: boolean;
	readonly lang?: string;
}

/** Join a list of names with locale-appropriate comma and conjunction ("und" / "and"). */
export function joinList(items: readonly string[], locale: Locale): string {
	const s = copy[locale].findings.sentences;
	if (items.length <= 1) return items[0] ?? "";
	return `${items.slice(0, -1).join(s.listComma)}${s.listAnd}${items.at(-1) ?? ""}`;
}

/** Resolve a compared-with election slug to a short year (or title when same year). */
export function resolveComparisonRefLabel(
	comparedWithSlug: string | null | undefined,
	currentDate: string,
	elections: readonly ElectionRef[],
	locale: Locale,
): string | null {
	if (!comparedWithSlug) return null;
	const ref = elections.find((e) => e.slug === comparedWithSlug);
	if (!ref) return comparedWithSlug;
	const refYear = isoYear(ref.date);
	return refYear !== isoYear(currentDate) ? refYear : ref.title[locale];
}

/** Render a template with typed slots and optional first-use glossary term annotations. */
export function renderTemplate(
	template: string,
	slots: Readonly<Record<string, SlotValue>>,
	termTracker?: PageTermTracker,
): SentenceModel {
	const runs: SentenceRun[] = [];
	const plainParts: string[] = [];
	for (const token of tokenize(template)) {
		if (token.kind === "text") {
			plainParts.push(token.value);
			runs.push(
				termTracker
					? { text: token.value, segments: annotateTextWithTerms(token.value, termTracker) }
					: { text: token.value },
			);
			continue;
		}
		const slot = slots[token.key];
		if (!slot) continue;
		plainParts.push(slot.text);
		if (slot.strong || slot.lang) {
			runs.push({ text: slot.text, strong: slot.strong, lang: slot.lang });
		} else {
			runs.push(
				termTracker
					? { text: slot.text, segments: annotateTextWithTerms(slot.text, termTracker) }
					: { text: slot.text },
			);
		}
	}
	return { runs, plainText: plainParts.join("") };
}

/** Concatenate multiple sentence models with a single space between them. */
export function joinSentences(parts: readonly SentenceModel[]): SentenceModel | null {
	if (parts.length === 0) return null;
	const runs: SentenceRun[] = [];
	const plain: string[] = [];
	for (const [idx, part] of parts.entries()) {
		if (idx > 0) {
			runs.push({ text: " " });
			plain.push(" ");
		}
		for (const run of part.runs) runs.push(run);
		plain.push(part.plainText);
	}
	return { runs, plainText: plain.join("") };
}

/** Format a compact plain string for a spread endpoint ("Benz 23,1 %", ties joined with "und"/"and"). */
export function formatSpreadEndpoints(
	items: readonly { readonly name: string; readonly share_percent: number | null; readonly votes: number | null }[],
	locale: Locale,
): string {
	if (items.length === 0) return "";
	return fill("{names} {share}", {
		names: joinList(
			items.map((item) => item.name),
			locale,
		),
		share: formatSharePercent(items[0].share_percent, items[0].votes, locale),
	});
}

/** Build the neutral headline sentence for the municipal council (Concept 3.7). */
export function buildCouncilSentence(params: {
	readonly seats: Seats;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly areaKey?: string;
	readonly electionSlug?: string;
}): SentenceModel | null {
	const { seats, locale, termTracker, areaKey = "municipality", electionSlug = "current" } = params;
	if (seats.groups.length === 0) return null;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	let topSeats = seats.groups[0].seats;
	for (const group of seats.groups) {
		if (group.seats > topSeats) topSeats = group.seats;
	}
	const leaders = seats.groups.filter((g) => g.seats === topSeats);
	const names = joinList(
		leaders.map((g) => g.name),
		locale,
	);
	const isTie = leaders.length > 1;

	return withFindingKey(
		joinSentences([
			renderTemplate(
				isTie ? s.councilMostSeatsTie : s.councilMostSeats,
				{
					party: { text: names, strong: true, lang: dataLang },
					parties: { text: names, strong: true, lang: dataLang },
					seats: { text: formatCount(topSeats, locale), strong: true },
					total: { text: formatCount(seats.total, locale), strong: true },
				},
				termTracker,
			),
			renderTemplate(s.councilMajorityNeeded, { majority: { text: formatCount(seats.majority, locale) } }, termTracker),
			!isTie && topSeats >= seats.majority
				? renderTemplate(s.councilSingleMajority, { party: { text: names, strong: true, lang: dataLang } }, termTracker)
				: renderTemplate(s.councilNoSingleMajority, {}, termTracker),
		]),
		`finding:${areaKey}:${electionSlug}:council_seats`,
	);
}
