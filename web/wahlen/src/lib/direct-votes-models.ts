// Pure view models for the direct votes page (/abstimmungen/, /en/direct-votes/).
// Performs zero arithmetic: every vote count, share, turnout figure, gap note,
// petition and procedural rule comes straight from the validated read API.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type { Catalogue, DirectVote, DirectVotes, Gap } from "./api/client.ts";
import { formatCount, formatIsoDate, formatPercent, formatSharePercent, isoYear } from "./format.ts";
import { urlHost } from "./portal-config.ts";
import { formatSourceLinkLabel } from "./source-links.ts";
import { type ReleasePublisherIndex, resolveSourcePublisher } from "./source-publishers.ts";

export type DirectVotePattern = 0 | 1 | 2 | 3;

const PATTERN_CYCLE: readonly DirectVotePattern[] = [0, 1, 2, 3, 0, 1, 2, 3, 0, 1, 2, 3];

export interface DirectVoteOptionBarItem {
	readonly name: string;
	readonly pattern: DirectVotePattern;
	readonly votes: number | null;
	readonly votesText: string;
	readonly sharePercent: number | null;
	readonly shareText: string;
	readonly ofEntitledText: string | null;
}

export interface DirectVoteAreaResultModel {
	readonly areaName: string;
	readonly areaLevel: "municipality" | "county" | "state";
	readonly areaLevelLabel: string;
	readonly isMunicipality: boolean;
	readonly nonMunicipalityNote: string | null;
	readonly turnoutLine: string | null;
	readonly ballotsLine: string | null;
	readonly options: readonly DirectVoteOptionBarItem[];
	readonly sourceUrl: string;
	readonly sourceTitle: string;
	readonly sourceOpenLabel: string;
	readonly sourceRef: string;
}

export interface DirectVoteCardModel {
	readonly kind: DirectVote["kind"];
	readonly kindLabel: string;
	readonly dateIso: string;
	readonly dateFormatted: string;
	readonly year: string;
	readonly title: string;
	readonly questionNote: string;
	readonly scope: DirectVote["scope"];
	readonly outcome: DirectVote["outcome"];
	readonly outcomeLabel: string;
	readonly note: string | null;
	readonly gapNote: string | null;
	readonly hasMunicipalResult: boolean;
	readonly ballotOptions: readonly { readonly name: string; readonly text: string }[];
	readonly results: readonly DirectVoteAreaResultModel[];
	readonly sourceUrl: string | null;
	readonly sourceTitle: string | null;
	readonly sourceOpenLabel: string | null;
	readonly checkedOnFormatted: string;
	readonly checkedOnIso: string;
}

export interface DirectVotePetitionModel {
	readonly year: number;
	readonly dateIso: string | null;
	readonly dateFormatted: string | null;
	readonly title: string;
	readonly note: string;
	readonly sourceUrl: string;
	readonly sourceTitle: string;
	readonly sourceOpenLabel: string;
	readonly checkedOnFormatted: string | null;
}

export interface DirectVoteRuleModel {
	readonly level: "municipality" | "state";
	readonly levelLabel: string;
	readonly title: string;
	readonly steps: readonly string[];
	readonly sourceUrl: string;
	readonly sourceTitle: string;
	readonly sourceOpenLabel: string;
	readonly asOfIso: string;
	readonly asOfFormatted: string;
	readonly checkedOnFormatted: string;
}

export interface DirectVoteSourceEntry {
	readonly title: string;
	readonly label: string;
	readonly href: string;
	readonly aria: string;
	readonly checkedFormatted: string | null;
}

export interface DirectVotesSourceSummary {
	readonly entries: readonly DirectVoteSourceEntry[];
	readonly checkedSummaryLabel: string | null;
	readonly sourcePublishers: readonly string[];
}

export function buildDirectVotesSourceSummary(
	directVotes: DirectVotes,
	vm: DirectVotesViewModel,
	locale: Locale,
	publisherIndex?: ReleasePublisherIndex,
	municipalityHost?: string | null,
): DirectVotesSourceSummary {
	const t = copy[locale];
	const dv = t.directVotes;
	const entries: DirectVoteSourceEntry[] = [];
	const publishers: string[] = [];
	const seenEntries = new Set<string>();
	const seenPublishers = new Set<string>();
	const record = (
		title: string,
		label: string,
		href: string,
		aria: string,
		checkedFormatted: string | null,
		sourceTitle: string | null,
		kind?: DirectVote["kind"],
		defaultToMunicipality = false,
	) => {
		const pub = resolveSourcePublisher({
			url: href,
			municipality: vm.municipality,
			locale,
			publisherIndex,
			municipalityHost,
			sourceTitle,
			kind,
			defaultToMunicipality,
		});
		if (pub && !seenPublishers.has(pub)) {
			seenPublishers.add(pub);
			publishers.push(pub);
		}
		const key = `${title}|${href}`;
		if (seenEntries.has(key)) return;
		seenEntries.add(key);
		entries.push({ title, label, href, aria, checkedFormatted });
	};

	for (const vote of vm.votes) {
		for (const res of vote.results) {
			record(
				`${vote.title} (${res.areaName})`,
				res.sourceOpenLabel,
				res.sourceUrl,
				`${res.sourceOpenLabel} (${res.areaName})`,
				vote.checkedOnFormatted,
				res.sourceTitle,
				vote.kind,
				res.isMunicipality,
			);
		}
		if (vote.sourceUrl && vote.sourceOpenLabel) {
			record(
				vote.title,
				vote.sourceOpenLabel,
				vote.sourceUrl,
				`${vote.sourceOpenLabel} (${vote.year})`,
				vote.checkedOnFormatted,
				vote.sourceTitle,
				vote.kind,
				vote.scope === "municipality",
			);
		}
	}
	for (const pet of vm.petitions) {
		record(
			pet.title,
			pet.sourceOpenLabel,
			pet.sourceUrl,
			`${pet.sourceOpenLabel} (${pet.title})`,
			pet.checkedOnFormatted,
			pet.sourceTitle,
			"municipal_referendum",
			true,
		);
	}
	for (const rule of vm.rules) {
		record(
			rule.title,
			rule.sourceOpenLabel,
			rule.sourceUrl,
			rule.sourceOpenLabel,
			rule.checkedOnFormatted,
			rule.sourceTitle,
			rule.level === "state" ? "state_referendum" : "municipal_referendum",
			false,
		);
	}

	let oldestCheckedIso = "";
	let newestCheckedIso = "";
	const recordIso = (iso: string | null) => {
		if (!iso) return;
		if (!oldestCheckedIso || iso < oldestCheckedIso) oldestCheckedIso = iso;
		if (!newestCheckedIso || iso > newestCheckedIso) newestCheckedIso = iso;
	};
	for (const v of directVotes.votes) recordIso(v.checked_on);
	for (const p of directVotes.petitions) recordIso(p.checked_on);
	for (const r of directVotes.rules) recordIso(r.checked_on);

	const checkedSummaryLabel = !oldestCheckedIso
		? null
		: oldestCheckedIso === newestCheckedIso
			? fill(dv.checkedOn, { date: formatIsoDate(oldestCheckedIso, locale) })
			: fill(t.dates.checkedRange, {
					from: formatIsoDate(oldestCheckedIso, locale),
					to: formatIsoDate(newestCheckedIso, locale),
				});

	return { entries, checkedSummaryLabel, sourcePublishers: publishers };
}

export interface DirectVotesViewModel {
	readonly municipality: string;
	readonly votes: readonly DirectVoteCardModel[];
	readonly petitions: readonly DirectVotePetitionModel[];
	readonly rules: readonly DirectVoteRuleModel[];
}

function findMatchingGap(vote: DirectVote, gaps: readonly Gap[]): Gap | null {
	for (const gap of gaps) {
		if (gap.kind !== vote.kind) continue;
		if (gap.from <= vote.date && vote.date <= gap.to) return gap;
	}
	return null;
}

function formatVotesWithUnit(votes: number | null, locale: Locale): string {
	const t = copy[locale].election;
	if (votes === null) return t.notReported;
	const unit = votes === 1 ? t.voteSingular : t.votesUnit;
	return `${formatCount(votes, locale)}\u00A0${unit}`;
}

function formatResultTurnoutLine(
	turnoutPercent: number | null,
	voters: number | null,
	entitled: number | null,
	locale: Locale,
): string | null {
	const dv = copy[locale].directVotes;
	if (turnoutPercent !== null && voters !== null && entitled !== null) {
		return fill(dv.turnoutLine, {
			percent: formatPercent(turnoutPercent, locale),
			voters: formatCount(voters, locale),
			entitled: formatCount(entitled, locale),
		});
	}
	if (voters !== null) {
		return fill(dv.votersOnlyLine, { voters: formatCount(voters, locale) });
	}
	return null;
}

/** Build the complete view model for /abstimmungen/ and /en/direct-votes/. */
export function buildDirectVotesViewModel(
	directVotes: DirectVotes,
	catalogue: Catalogue,
	locale: Locale,
): DirectVotesViewModel {
	const t = copy[locale];
	const dv = t.directVotes;
	const municipality = directVotes.area.name;

	const votes: DirectVoteCardModel[] = directVotes.votes.map((vote) => {
		const matchedGap = findMatchingGap(vote, catalogue.gaps);
		const gapNote = matchedGap ? matchedGap.note[locale] : null;
		const rawNote = vote.note ? vote.note[locale] : null;
		// Omit vote.note only when the exact text (ignoring case) is already
		// carried verbatim inside the matching catalogue gap note.
		const note = rawNote && gapNote?.toLowerCase().includes(rawNote.toLowerCase()) ? null : rawNote;

		const results: DirectVoteAreaResultModel[] = vote.results.map((res) => {
			const areaName = res.area_name[locale];
			const areaLevelLabel = dv.areaLevel[res.area_level];
			const isMunicipality = res.area_level === "municipality";
			const sourceTitle = res.source_title[locale];
			const sourceHost = urlHost(res.source_url);
			const sourceOpenLabel = formatSourceLinkLabel(
				res.source_url,
				locale,
				fill(dv.sourceLink, { title: sourceTitle, host: sourceHost }),
			);

			const ballotsLine =
				res.valid !== null || res.invalid !== null
					? fill(dv.ballotsLine, {
							valid: formatCount(res.valid, locale),
							invalid: formatCount(res.invalid, locale),
						})
					: null;

			return {
				areaName,
				areaLevel: res.area_level,
				areaLevelLabel,
				isMunicipality,
				nonMunicipalityNote: isMunicipality
					? null
					: fill(dv.areaNotMunicipalityNote, {
							area: areaName,
							level: areaLevelLabel,
							municipality,
						}),
				turnoutLine: formatResultTurnoutLine(res.turnout_percent, res.voters, res.entitled, locale),
				ballotsLine,
				options: res.options.map((opt, idx) => ({
					name: opt.name[locale],
					pattern: PATTERN_CYCLE[idx] ?? 0,
					votes: opt.votes,
					votesText: formatVotesWithUnit(opt.votes, locale),
					sharePercent: opt.share_percent,
					shareText: formatSharePercent(opt.share_percent, opt.votes, locale),
					ofEntitledText:
						opt.of_entitled_percent !== null
							? fill(dv.ofEntitled, { percent: formatPercent(opt.of_entitled_percent, locale) })
							: null,
				})),
				sourceUrl: res.source_url,
				sourceTitle,
				sourceOpenLabel,
				sourceRef: res.source_ref,
			};
		});

		const sourceTitle = vote.source_title ? vote.source_title[locale] : null;
		const sourceOpenLabel =
			vote.source_url && sourceTitle
				? formatSourceLinkLabel(
						vote.source_url,
						locale,
						fill(dv.sourceLink, { title: sourceTitle, host: urlHost(vote.source_url) }),
					)
				: null;

		return {
			kind: vote.kind,
			kindLabel: t.kinds[vote.kind],
			dateIso: vote.date,
			dateFormatted: formatIsoDate(vote.date, locale),
			year: isoYear(vote.date),
			title: vote.title[locale],
			questionNote: vote.question_note[locale],
			scope: vote.scope,
			outcome: vote.outcome,
			outcomeLabel: dv.outcome[vote.outcome],
			note,
			gapNote,
			hasMunicipalResult: results.some((r) => r.isMunicipality),
			ballotOptions: vote.options.map((opt) => ({
				name: opt.name[locale],
				text: opt.text[locale],
			})),
			results,
			sourceUrl: vote.source_url,
			sourceTitle,
			sourceOpenLabel,
			checkedOnFormatted: formatIsoDate(vote.checked_on, locale),
			checkedOnIso: vote.checked_on,
		};
	});

	const petitions: DirectVotePetitionModel[] = directVotes.petitions.map((pet) => {
		const sourceTitle = pet.source_title[locale];
		return {
			year: pet.year,
			dateIso: pet.date,
			dateFormatted: pet.date ? formatIsoDate(pet.date, locale) : null,
			title: pet.title[locale],
			note: pet.note[locale],
			sourceUrl: pet.source_url,
			sourceTitle,
			sourceOpenLabel: formatSourceLinkLabel(
				pet.source_url,
				locale,
				fill(dv.sourceLink, { title: sourceTitle, host: urlHost(pet.source_url) }),
			),
			checkedOnFormatted: pet.checked_on ? formatIsoDate(pet.checked_on, locale) : null,
		};
	});

	const rules: DirectVoteRuleModel[] = directVotes.rules.map((rule) => {
		const sourceTitle = rule.source_title[locale];
		return {
			level: rule.level,
			levelLabel: dv.rulesLevel[rule.level],
			title: rule.title[locale],
			steps: rule.steps.map((step) => step[locale]),
			sourceUrl: rule.source_url,
			sourceTitle,
			sourceOpenLabel: formatSourceLinkLabel(
				rule.source_url,
				locale,
				fill(dv.sourceLink, { title: sourceTitle, host: urlHost(rule.source_url) }),
			),
			asOfIso: rule.as_of,
			asOfFormatted: formatIsoDate(rule.as_of, locale),
			checkedOnFormatted: formatIsoDate(rule.checked_on, locale),
		};
	});

	return {
		municipality,
		votes,
		petitions,
		rules,
	};
}
