// Neutral headline sentences for time-series views (History, Place, Start)
// built strictly from read-API `SeriesContestFindings` and `reference_series`.
// Zero arithmetic, zero sorting, and zero hardcoded names.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { tokenize } from "../shared/text.ts";
import type {
	Basis,
	ElectionKind,
	ReferenceSeries,
	SeriesContestFindings,
	SeriesElectionSnapshot,
	SeriesLeader,
	SeriesSnapshotOption,
} from "./api/client.ts";
import { formatCount, formatSharePercent } from "./format.ts";
import {
	joinList,
	joinSentences,
	renderTemplate,
	type SentenceModel,
	type SentenceRun,
	withFindingKey,
} from "./sentence-format.ts";
import { annotateTextWithTerms, type PageTermTracker } from "./terms.ts";

export interface SeriesFindingSentences {
	readonly led: SentenceModel | null;
	readonly snapshots: SentenceModel | null;
	readonly referenceDifferences: readonly SentenceModel[];
}

export const isBallotBoxOnly = (basis: Basis): boolean => basis === "ballot_box" || basis === "without_postal";

function leaderDisplayName(leader: Pick<SeriesLeader, "party" | "printed_name">): string {
	return leader.printed_name ?? leader.party?.short_name ?? leader.party?.name ?? "";
}

function leaderIdentityKey(leader: Pick<SeriesLeader, "party" | "printed_name">): string {
	if (leader.party?.key) return `party:${leader.party.key}`;
	return `name:${leader.printed_name ?? ""}`;
}

function snapshotOptionText(opt: SeriesSnapshotOption, locale: Locale): string {
	const name = opt.printed_name ?? opt.party?.short_name ?? opt.party?.name ?? "";
	if (opt.share_percent !== null) {
		return `${name} ${formatSharePercent(opt.share_percent, opt.votes, locale)}`;
	}
	if (opt.votes !== null) {
		const te = copy[locale].election;
		const unit = opt.votes === 1 ? te.voteSingular : te.votesUnit;
		return `${name} (${formatCount(opt.votes, locale)}\u00A0${unit})`;
	}
	return name;
}

function formatYearTokens(
	elections: readonly { readonly year: number; readonly tied: boolean }[],
	locale: Locale,
): string {
	const suffix = copy[locale].findings.sentences.seriesLedTiedSuffix;
	return joinList(
		elections.map((el) => `${el.year}${el.tied ? suffix : ""}`),
		locale,
	);
}

function buildLedSentence(
	findings: SeriesContestFindings,
	basis: Basis,
	locale: Locale,
	termTracker?: PageTermTracker,
): SentenceModel | null {
	if (findings.led.length === 0 || findings.elections_count === 0) return null;
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(basis);
	const { led, elections_count: total } = findings;

	if (led.length === 1 && led[0].count === total && !led[0].elections.some((e) => e.tied)) {
		return renderTemplate(
			bb ? s.seriesLedAllBallotBox : s.seriesLedAll,
			{
				party: { text: leaderDisplayName(led[0]), strong: true, lang: dataLang },
				total: { text: formatCount(total, locale) },
			},
			termTracker,
		);
	}

	const runs: SentenceRun[] = [];
	const plainParts: string[] = [];
	const appendText = (text: string) => {
		plainParts.push(text);
		runs.push(termTracker ? { text, segments: annotateTextWithTerms(text, termTracker) } : { text });
	};

	for (const token of tokenize(bb ? s.seriesLedPrefixBallotBox : s.seriesLedPrefix)) {
		if (token.kind === "text") {
			appendText(token.value);
		} else if (token.key === "parts") {
			for (const [idx, entry] of led.entries()) {
				if (idx > 0) appendText(s.listComma);
				const name = leaderDisplayName(entry);
				const tpl =
					idx === 0 && entry.count > 1
						? s.seriesLedOfTotal
						: entry.elections.length <= 3
							? s.seriesLedInYears
							: s.seriesLedInCount;
				const rendered = renderTemplate(
					tpl,
					{
						party: { text: name, strong: true, lang: dataLang },
						count: { text: formatCount(entry.count, locale) },
						total: { text: formatCount(total, locale) },
						years: { text: formatYearTokens(entry.elections, locale) },
					},
					termTracker,
				);
				for (const r of rendered.runs) runs.push(r);
				plainParts.push(rendered.plainText);
			}
		}
	}

	return { runs, plainText: plainParts.join("") };
}

function buildSnapshotSentence(
	first: SeriesElectionSnapshot,
	last: SeriesElectionSnapshot,
	locale: Locale,
	termTracker?: PageTermTracker,
): SentenceModel | null {
	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const parts: SentenceModel[] = [];

	const renderSnap = (snap: SeriesElectionSnapshot): SentenceModel | null => {
		if (snap.top_two.length === 0) return null;
		const items = snap.top_two.map((opt) => snapshotOptionText(opt, locale)).join(s.listComma);
		return renderTemplate(
			s.seriesSnapshot,
			{
				year: { text: String(snap.year) },
				items: { text: items, lang: dataLang },
			},
			termTracker,
		);
	};

	const firstPart = renderSnap(first);
	if (firstPart) parts.push(firstPart);
	if (last.election !== first.election) {
		const lastPart = renderSnap(last);
		if (lastPart) parts.push(lastPart);
	}
	return joinSentences(parts);
}

function buildLeaderKeySets(led: readonly SeriesLeader[]): Map<string, Set<string>> {
	const byElection = new Map<string, Set<string>>();
	for (const entry of led) {
		const key = leaderIdentityKey(entry);
		for (const el of entry.elections) {
			const set = byElection.get(el.election) ?? new Set<string>();
			set.add(key);
			byElection.set(el.election, set);
		}
	}
	return byElection;
}

function setsEqual(a: ReadonlySet<string>, b: ReadonlySet<string>): boolean {
	if (a.size !== b.size) return false;
	for (const item of a) {
		if (!b.has(item)) return false;
	}
	return true;
}

function buildReferenceDifferenceSentence(params: {
	readonly ownLed: readonly SeriesLeader[];
	readonly refAreaName: string;
	readonly refLed: readonly SeriesLeader[];
	readonly orderedSlugs: readonly string[];
	readonly basis: Basis;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
}): SentenceModel | null {
	const { ownLed, refAreaName, refLed, orderedSlugs, basis, locale, termTracker } = params;
	if (ownLed.length === 0 || refLed.length === 0) return null;

	const ownKeysByElection = buildLeaderKeySets(ownLed);
	const refKeysByElection = buildLeaderKeySets(refLed);

	interface RefElectionDetail {
		readonly year: number;
		readonly tied: boolean;
		readonly label: string;
	}
	const refEntriesByElection = new Map<string, RefElectionDetail[]>();
	for (const entry of refLed) {
		const baseLabel = leaderDisplayName(entry);
		for (const el of entry.elections) {
			const list = refEntriesByElection.get(el.election) ?? [];
			list.push({
				year: el.year,
				tied: el.tied,
				label: el.printed_name ?? baseLabel,
			});
			refEntriesByElection.set(el.election, list);
		}
	}

	// Walk elections in timeline order so differing years stay chronological with zero sorting.
	const slugsToCheck = orderedSlugs.length > 0 ? orderedSlugs : [...refKeysByElection.keys()];
	const groupedByLabel = new Map<string, { year: number; tied: boolean }[]>();

	for (const slug of slugsToCheck) {
		const ownSet = ownKeysByElection.get(slug);
		const refSet = refKeysByElection.get(slug);
		if (!ownSet || !refSet || setsEqual(ownSet, refSet)) continue;
		const details = refEntriesByElection.get(slug);
		if (!details || details.length === 0) continue;
		const combinedLabel = joinList(
			details.map((d) => d.label),
			locale,
		);
		const yearList = groupedByLabel.get(combinedLabel) ?? [];
		yearList.push({ year: details[0].year, tied: details[0].tied });
		groupedByLabel.set(combinedLabel, yearList);
	}

	if (groupedByLabel.size === 0) return null;

	const s = copy[locale].findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const bb = isBallotBoxOnly(basis);
	const runs: SentenceRun[] = [];
	const plainParts: string[] = [];
	const appendText = (text: string) => {
		plainParts.push(text);
		runs.push(termTracker ? { text, segments: annotateTextWithTerms(text, termTracker) } : { text });
	};

	const entries = [...groupedByLabel.entries()];
	for (const token of tokenize(bb ? s.seriesRefDiffBallotBox : s.seriesRefDiffAll)) {
		if (token.kind === "text") {
			appendText(token.value);
		} else if (token.key === "area") {
			appendText(refAreaName);
		} else if (token.key === "parts") {
			for (const [idx, [label, years]] of entries.entries()) {
				if (idx > 0) appendText(s.listComma);
				const rendered = renderTemplate(
					s.seriesRefDiffItem,
					{
						party: { text: label, strong: true, lang: dataLang },
						years: { text: formatYearTokens(years, locale) },
					},
					termTracker,
				);
				for (const r of rendered.runs) runs.push(r);
				plainParts.push(rendered.plainText);
			}
		}
	}

	return { runs, plainText: plainParts.join("") };
}

/** Build headline series sentences (leader frequency, first & last top two, and reference leader differences). */
export function buildSeriesFindingsSentences(params: {
	readonly findings: SeriesContestFindings | null | undefined;
	readonly referenceSeries?: readonly ReferenceSeries[];
	readonly contest: SeriesContestFindings["contest"];
	readonly orderedSlugs: readonly string[];
	readonly basis: Basis;
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly omitBasisPhrase?: boolean;
	readonly areaKey?: string;
	readonly kind?: ElectionKind;
}): SeriesFindingSentences {
	const {
		findings,
		referenceSeries = [],
		contest,
		orderedSlugs,
		basis,
		locale,
		termTracker,
		omitBasisPhrase = false,
		areaKey = "municipality",
		kind = "federal",
	} = params;
	if (!findings) return { led: null, snapshots: null, referenceDifferences: [] };

	const phraseBasis: Basis = omitBasisPhrase ? "all" : basis;
	const span = `${findings.first.election}..${findings.last.election}`;
	const keyPrefix = `finding:${areaKey}:${kind}:${contest}:${span}`;
	const led = withFindingKey(buildLedSentence(findings, phraseBasis, locale, termTracker), `${keyPrefix}:led`);
	const snapshots = withFindingKey(
		buildSnapshotSentence(findings.first, findings.last, locale, termTracker),
		`${keyPrefix}:snapshots`,
	);

	const referenceDifferences: SentenceModel[] = [];
	for (const rs of referenceSeries) {
		const refFindings = rs.findings?.find((f) => f.contest === contest);
		if (!refFindings) continue;
		const diff = buildReferenceDifferenceSentence({
			ownLed: findings.led,
			refAreaName: rs.area.name[locale],
			refLed: refFindings.led,
			orderedSlugs,
			basis: phraseBasis,
			locale,
			termTracker,
		});
		if (diff) referenceDifferences.push(withFindingKey(diff, `${keyPrefix}:ref_diff:${rs.area.key}`) ?? diff);
	}

	return { led, snapshots, referenceDifferences };
}

/** Build the single sentence shown instead of panels when a series has only 1 or 2 elections. */
export function buildFewElectionsSentence(params: {
	readonly areaName: string;
	readonly kind: ElectionKind;
	readonly years: readonly string[];
	readonly locale: Locale;
	readonly termTracker?: PageTermTracker;
	readonly areaKey?: string;
}): SentenceModel | null {
	const { areaName, kind, years, locale, termTracker, areaKey = areaName } = params;
	if (years.length === 0 || years.length > 2) return null;
	const t = copy[locale];
	const s = t.findings.sentences;
	const dataLang = locale === "de" ? undefined : "de";
	const tpl = years.length === 1 ? s.fewElectionsOne : s.fewElectionsTwo;
	return withFindingKey(
		renderTemplate(
			tpl,
			{
				area: { text: areaName, lang: dataLang },
				kind: { text: t.kinds[kind] },
				kindsPlural: { text: t.kindsPlural[kind] },
				years: { text: joinList(years, locale) },
			},
			termTracker,
		),
		`finding:${areaKey}:${kind}:${years.join(",")}:few_elections`,
	);
}
