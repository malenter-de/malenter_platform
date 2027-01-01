// Pure section renderers for the plain-text AI brief files:
// turnout across all election kinds, municipal council, glossary terms,
// and dedicated data-gaps files when gaps are too large for the overview.
// Performs zero arithmetic, zero sorting, and zero hardcoding of any
// municipality, year, party or election kind.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { Council, ElectionKind } from "./api/client.ts";
import {
	type BilingualBlock,
	type BriefFile,
	type BriefLocaleCtx,
	cleanBriefText,
	renderBriefTable,
	resolveMatchingReferences,
	type TopicMeta,
	turnoutBasisWithheldReason,
} from "./brief-format.ts";
import { buildBilingualSplittableFiles } from "./brief-split.ts";
import { withoutRepeatedSentences } from "./counting-basis.ts";
import { hasSummedValidVotes } from "./election-notes.ts";
import { buildCouncilSentence } from "./finding-sentences.ts";
import { formatCount, formatGapPeriod, formatIsoDate, formatPercent, formatSignedCount, isoYear } from "./format.ts";
import {
	briefFixedPart,
	councilPath,
	glossaryAnchor,
	glossaryPath,
	methodPath,
	pickLeadingContestIndex,
	turnoutPath,
} from "./routes.ts";
import { gapMissingLabel } from "./view-models.ts";

function renderTurnoutKindBlock(ctx: BriefLocaleCtx, kind: ElectionKind): readonly string[] {
	const { locale, turnoutHistory, detailsBySlug } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const series = turnoutHistory.series.find((s) => s.kind === kind);
	if (!series || series.points.length === 0) return [];

	// Disambiguate years that hold more than one ballot (e.g. first ballot + run-off).
	const seenYears = new Set<string>();
	const duplicateYears = new Set<string>();
	const seenDates = new Set<string>();
	const duplicateDates = new Set<string>();
	for (const pt of series.points) {
		const y = isoYear(pt.date);
		if (seenYears.has(y)) duplicateYears.add(y);
		else seenYears.add(y);
		if (seenDates.has(pt.date)) duplicateDates.add(pt.date);
		else seenDates.add(pt.date);
	}
	const pointLabel = (pt: { readonly date: string; readonly election: string }): string => {
		const y = isoYear(pt.date);
		if (!duplicateYears.has(y)) return y;
		const d = formatIsoDate(pt.date, locale);
		return duplicateDates.has(pt.date) ? `${d} (${pt.election})` : d;
	};

	const refAreas: { key: string; name: string }[] = [];
	const seenRef = new Set<string>();
	for (const pt of series.points) {
		const detail = detailsBySlug.get(pt.election);
		if (!detail) continue;
		const lead = detail.result[pickLeadingContestIndex(detail.result)];
		if (!lead) continue;
		for (const m of resolveMatchingReferences(detail.references, lead)) {
			if (!seenRef.has(m.ref.area.key)) {
				seenRef.add(m.ref.area.key);
				refAreas.push({ key: m.ref.area.key, name: m.ref.area.name[locale] });
			}
		}
	}

	const headers = [
		b.colYear,
		b.colBasis,
		b.colEntitled,
		b.colVoters,
		b.colTurnout,
		b.colWithCard,
		b.colValid,
		b.colInvalid,
		...refAreas.map((r) => fill(b.refColumnHeader, { area: r.name })),
	];

	const notes: string[] = [];
	const missingRefReasonElections = new Map<string, string[]>();
	const votesPerVoterElections = new Map<number, readonly string[]>();
	const rows = series.points.map((pt) => {
		const to = pt.turnout;
		const lbl = pointLabel(pt);
		const detail = detailsBySlug.get(pt.election);
		const withheldWhy = turnoutBasisWithheldReason(to, locale);
		const turnoutCell =
			to.basis === "all" && to.turnout_percent !== null
				? cleanBriefText(formatPercent(to.turnout_percent, locale))
				: (to.basis === "ballot_box" || to.basis === "without_postal") && to.ballot_box_percent != null
					? `${cleanBriefText(formatPercent(to.ballot_box_percent, locale))} (${t.election.colBallotBox})`
					: to.turnout_reason || withheldWhy
						? b.turnoutWithheldCell
						: b.dash;
		const withCardCell =
			to.with_card_percent !== null ? cleanBriefText(formatPercent(to.with_card_percent, locale)) : b.dash;
		const validCell =
			to.valid !== null
				? `${cleanBriefText(formatCount(to.valid, locale))}${detail && hasSummedValidVotes(detail) ? b.validSummedTag : ""}`
				: b.dash;

		if (pt.break_reason) {
			notes.push(fill(b.turnoutBreakNote, { election: lbl, reason: cleanBriefText(pt.break_reason[locale]) }));
		}

		const lead = detail ? detail.result[pickLeadingContestIndex(detail.result)] : undefined;
		if (lead && lead.votes_per_voter !== null && lead.votes_per_voter > 1) {
			votesPerVoterElections.set(lead.votes_per_voter, [
				...(votesPerVoterElections.get(lead.votes_per_voter) ?? []),
				lbl,
			]);
		}
		const matchedRefs =
			detail && lead ? resolveMatchingReferences(detail.references, lead).filter((m) => m.sameBasis) : [];
		const refusedByArea = new Map<string, string[]>();
		const addRefused = (areaKey: string, text: string): void => {
			if (!text) return;
			const list = refusedByArea.get(areaKey) ?? [];
			if (!list.includes(text)) list.push(text);
			refusedByArea.set(areaKey, list);
		};
		const refReasonByKey = new Map<string, string>(
			(detail?.references ?? [])
				.filter((r) => r.reason)
				.map((r) => [r.area.key, cleanBriefText(r.reason?.[locale] ?? "")]),
		);
		for (const opt of lead?.options ?? []) {
			for (const ag of opt.against ?? []) {
				if (!ag.reason || ag.points !== null) continue;
				const rawText = cleanBriefText(ag.reason[locale]);
				const refReason = refReasonByKey.get(ag.area_key) ?? "";
				addRefused(ag.area_key, withoutRepeatedSentences(rawText, refReason));
			}
		}
		for (const ref of detail?.references ?? []) {
			if (ref.reason) addRefused(ref.area.key, cleanBriefText(ref.reason[locale]));
		}
		const refNoteLines: string[] = [];
		for (const ref of detail?.references ?? []) {
			const hit = matchedRefs.find((m) => m.ref.area.key === ref.area.key);
			if (!hit) {
				for (const reason of refusedByArea.get(ref.area.key) ?? []) {
					refNoteLines.push(
						fill(b.turnoutRefReasonNote, {
							municipality: ctx.catalogue.area.name,
							area: ref.area.name[locale],
							election: lbl,
							reason,
						}),
					);
				}
			} else if (hit.refContest.turnout.turnout_reason) {
				refNoteLines.push(
					fill(b.turnoutRefReasonNote, {
						municipality: ctx.catalogue.area.name,
						area: ref.area.name[locale],
						election: lbl,
						reason: cleanBriefText(hit.refContest.turnout.turnout_reason[locale]),
					}),
				);
			}
		}
		const refAlreadyExplainsNoPostal =
			(to.basis === "without_postal" || to.basis === "ballot_box") &&
			refNoteLines.some((line) => /ohne Briefwahl|without postal votes/i.test(line));
		if (to.turnout_reason) {
			notes.push(fill(b.turnoutReasonNote, { election: lbl, reason: cleanBriefText(to.turnout_reason[locale]) }));
		} else if (withheldWhy && !refAlreadyExplainsNoPostal) {
			notes.push(fill(b.turnoutReasonNote, { election: lbl, reason: withheldWhy }));
		}
		notes.push(...refNoteLines);

		const hasMissingRefsReason = refAreas.length > 0 && matchedRefs.length === 0 && Boolean(detail?.references_reason);
		if (hasMissingRefsReason && detail?.references_reason) {
			const reasonText = cleanBriefText(detail.references_reason[locale]);
			if (reasonText) {
				const list = missingRefReasonElections.get(reasonText) ?? [];
				list.push(lbl);
				missingRefReasonElections.set(reasonText, list);
			}
		}

		const refCells = refAreas.map((ra) => {
			const hit = matchedRefs.find((m) => m.ref.area.key === ra.key);
			if (!hit) return refusedByArea.has(ra.key) || hasMissingRefsReason ? b.notComparableCell : b.dash;
			const pct =
				to.basis === "ballot_box"
					? (hit.refContest.turnout.ballot_box_percent ?? null)
					: hit.refContest.turnout.turnout_percent;
			if (pct !== null) return cleanBriefText(formatPercent(pct, locale));
			return hit.refContest.turnout.turnout_reason || hit.ref.reason ? b.turnoutWithheldCell : b.dash;
		});

		return [
			lbl,
			t.basisShort[to.basis],
			cleanBriefText(formatCount(to.entitled, locale)),
			cleanBriefText(formatCount(to.voters, locale)),
			turnoutCell,
			withCardCell,
			validCell,
			cleanBriefText(formatCount(to.invalid, locale)),
			...refCells,
		];
	});

	for (const [count, elections] of votesPerVoterElections.entries()) {
		const note = fill(t.election.votesPerVoterNote, { count: formatCount(count, locale) });
		notes.push(fill(b.turnoutReasonNote, { election: elections.join(", "), reason: note }));
	}
	for (const [reason, elections] of missingRefReasonElections.entries()) {
		notes.push(fill(b.turnoutRefMissingNote, { elections: elections.join(", "), reason }));
	}

	const refNotes = refAreas.map((r) => fill(b.refColumnNote, { area: r.name }));
	return [
		`## ${t.kinds[kind]} · ${turnoutPath(locale)}`,
		...renderBriefTable(headers, rows, b.dash),
		...refNotes,
		...notes,
		"",
	];
}

/** Render the turnout brief file across all kinds over the years. */
export function renderTurnoutBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	const blocks: BilingualBlock[] = ctxDe.turnoutHistory.series
		.filter((s) => s.points.length > 0)
		.map((s) => ({
			label: { de: copy.de.kinds[s.kind], en: copy.en.kinds[s.kind] },
			lines: {
				de: renderTurnoutKindBlock(ctxDe, s.kind),
				en: renderTurnoutKindBlock(ctxEn, s.kind),
			},
		}));

	if (blocks.length === 0) {
		blocks.push({
			label: { de: copy.de.briefs.turnoutTitle, en: copy.en.briefs.turnoutTitle },
			lines: {
				de: [copy.de.chart.emptySeries, ""],
				en: [copy.en.chart.emptySeries, ""],
			},
		});
	}

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.turnoutTitle,
		description: copy[locale].briefs.turnoutDescription,
		promptLabel: copy[locale].briefs.turnoutPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "turnout",
		baseParts: { de: briefFixedPart("de", "turnout"), en: briefFixedPart("en", "turnout") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: {
			de: [copy.de.briefs.missingLegend, ""],
			en: [copy.en.briefs.missingLegend, ""],
		},
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, sections) =>
				fill(copy[locale].briefs.splitDescriptionSections, {
					sections,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, sections) =>
				fill(copy[locale].briefs.splitPromptSections, { label: copy[locale].briefs.turnoutTitle, sections }),
		},
	});
}

function buildCouncilBlocksForLocale(
	ctx: BriefLocaleCtx,
	council: Council,
): readonly {
	readonly key: string;
	readonly label: string;
	readonly lines: readonly string[];
}[] {
	const { locale, catalogue } = ctx;
	const t = copy[locale];
	const b = t.briefs;
	const baseElection = catalogue.elections.find((e) => e.slug === council.election);
	const electedIso = baseElection?.date ?? null;
	const cPath = councilPath(locale);

	const metaLine = electedIso
		? fill(b.councilMetaLine, {
				elected: formatIsoDate(electedIso, locale),
				checked: formatIsoDate(council.as_of, locale),
				path: cPath,
			})
		: fill(b.councilCheckedOnlyLine, { checked: formatIsoDate(council.as_of, locale), path: cPath });

	const sentence = buildCouncilSentence({ seats: council.seats, locale });
	const hasDirect = council.seats.groups.some((g) => g.direct_seats !== null);
	const hasChange = council.seats.groups.some((g) => g.seat_change !== null && g.seat_change !== undefined);
	const seatHeaders = [
		b.councilColGroup,
		b.councilColSeats,
		...(hasDirect ? [b.councilColDirect] : []),
		...(hasChange ? [b.councilColChange] : []),
	];
	const seatRows = [
		...council.seats.groups.map((g) => [
			g.name,
			cleanBriefText(formatCount(g.seats, locale)),
			...(hasDirect ? [cleanBriefText(formatCount(g.direct_seats, locale))] : []),
			...(hasChange ? [cleanBriefText(formatSignedCount(g.seat_change ?? null, locale))] : []),
		]),
		[
			fill(b.councilTotalRow, {
				majority: fill(t.council.majorityLabel, { majority: formatCount(council.seats.majority, locale) }),
			}),
			cleanBriefText(formatCount(council.seats.total, locale)),
			...(hasDirect ? [b.dash] : []),
			...(hasChange ? [b.dash] : []),
		],
	];

	const seatsLines = [
		`## ${fill(t.council.seatsHeading, { total: formatCount(council.seats.total, locale) })}`,
		metaLine,
		fill(b.councilOfficialListLine, { url: council.source_url }),
		...(sentence ? [cleanBriefText(sentence.plainText)] : []),
		...renderBriefTable(seatHeaders, seatRows, b.dash),
		"",
	];

	// Members grouped in seat-group order, one line per member under ### group
	// so large councils (e.g. 180 members) subdivide cleanly across split files.
	const byGroup = new Map<string, typeof council.members>();
	for (const m of council.members) {
		const list = byGroup.get(m.group) ?? [];
		list.push(m);
		byGroup.set(m.group, list);
	}
	const orderedGroups: string[] = [];
	const seenGroups = new Set<string>();
	for (const g of council.seats.groups) {
		if (byGroup.has(g.name) && !seenGroups.has(g.name)) {
			seenGroups.add(g.name);
			orderedGroups.push(g.name);
		}
	}
	for (const groupName of byGroup.keys()) {
		if (!seenGroups.has(groupName)) orderedGroups.push(groupName);
	}

	const memberLines: string[] = [`## ${t.council.membersHeading}`, fill(b.councilMembersNote, { path: cPath })];
	for (const groupName of orderedGroups) {
		const members = byGroup.get(groupName) ?? [];
		memberLines.push(`### ${groupName}`);
		for (const m of members) {
			const extras: string[] = [];
			if (m.role) extras.push(cleanBriefText(m.role[locale]));
			if (m.since === null) extras.push(t.council.memberSinceUnknown);
			else if (!electedIso || m.since !== electedIso) {
				extras.push(fill(t.council.memberSincePrefix, { date: formatIsoDate(m.since, locale) }));
			}
			memberLines.push(extras.length > 0 ? `- ${m.name} (${extras.join(", ")})` : `- ${m.name}`);
		}
	}
	memberLines.push("");

	const changesLines: string[] = [
		`## ${b.councilChangesHeading}`,
		...(council.changes.length === 0
			? [b.councilChangesEmpty]
			: council.changes.map((ch) => {
					const base = ch.date
						? fill(t.council.changeDated, { date: formatIsoDate(ch.date, locale), group: ch.group })
						: fill(t.council.changeUndatedLine, { group: ch.group });
					const notePart = ch.note ? ` – ${cleanBriefText(ch.note[locale])}` : "";
					const urlPart = ch.source_url ? ` (${ch.source_url})` : "";
					return `- ${base}${notePart}${urlPart}`;
				})),
		"",
	];

	const earlierLines: string[] = [
		`## ${t.council.earlierCouncilsHeading}`,
		...(council.earlier.length === 0
			? [b.councilEarlierNone]
			: council.earlier.map((entry) => {
					const groups = entry.seats.groups
						.map((g) => `${g.name} ${cleanBriefText(formatCount(g.seats, locale))}`)
						.join(", ");
					return `- ${fill(b.councilEarlierRow, {
						year: isoYear(entry.date),
						total: cleanBriefText(formatCount(entry.seats.total, locale)),
						majority: cleanBriefText(formatCount(entry.seats.majority, locale)),
						groups,
					})}`;
				})),
		"",
	];

	const elsewhereLines: string[] =
		council.elsewhere.length > 0
			? [
					`## ${t.council.elsewhereHeading}`,
					...council.elsewhere.map((e) => `- ${t.council.levels[e.level]}: ${e.title[locale]} (${e.url})`),
					"",
				]
			: [];

	return [
		{ key: "seats", label: b.councilSecSeats, lines: seatsLines },
		{ key: "members", label: b.councilSecMembers, lines: memberLines },
		{ key: "changes", label: b.councilSecChanges, lines: changesLines },
		{ key: "earlier", label: b.councilSecEarlier, lines: earlierLines },
		...(elsewhereLines.length > 0 ? [{ key: "elsewhere", label: b.councilSecElsewhere, lines: elsewhereLines }] : []),
	];
}

/** Render the municipal council brief file; empty when release has no council. */
export function renderCouncilBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	if (!ctxDe.council || !ctxEn.council) return { de: [], en: [] };

	const deBlocks = buildCouncilBlocksForLocale(ctxDe, ctxDe.council);
	const enBlocks = buildCouncilBlocksForLocale(ctxEn, ctxEn.council);
	const blocks: BilingualBlock[] = deBlocks.map((deBlk, idx) => {
		const enBlk = enBlocks[idx];
		return {
			label: { de: deBlk.label, en: enBlk?.label ?? deBlk.label },
			itemKeys: [deBlk.key],
			lines: { de: deBlk.lines, en: enBlk?.lines ?? [] },
		};
	});

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.councilTitle,
		description: copy[locale].briefs.councilDescription,
		promptLabel: copy[locale].briefs.councilPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "council",
		baseParts: { de: briefFixedPart("de", "council"), en: briefFixedPart("en", "council") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: {
			de: [copy.de.briefs.missingLegend, ""],
			en: [copy.en.briefs.missingLegend, ""],
		},
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, sections) =>
				fill(copy[locale].briefs.splitDescriptionSections, {
					sections,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, sections) =>
				fill(copy[locale].briefs.splitPromptSections, { label: copy[locale].briefs.councilTitle, sections }),
		},
	});
}

/** Render dedicated data-gaps brief file(s) when gaps would overflow the overview. */
export function renderGapsBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	const blocks: BilingualBlock[] = [];
	let first = true;

	for (const g of ctxDe.catalogue.gaps) {
		const makeLines = (locale: Locale, includeHeading: boolean): string[] => {
			const t = copy[locale];
			const b = t.briefs;
			const bullet = `- ${fill(b.gapLine, {
				kind: t.kinds[g.kind],
				period: formatGapPeriod(g.from, g.to, locale),
				missing: gapMissingLabel(g.kind, g.missing, locale),
				note: cleanBriefText(g.note[locale]),
			})}`;
			return includeHeading ? [`## ${b.secGapsHeading}`, bullet] : [bullet];
		};
		blocks.push({
			label: { de: copy.de.kinds[g.kind], en: copy.en.kinds[g.kind] },
			lines: { de: makeLines("de", first), en: makeLines("en", first) },
		});
		first = false;
	}

	for (const unres of ctxDe.placeList?.unresolved ?? []) {
		const makeLines = (locale: Locale, includeHeading: boolean): string[] => {
			const b = copy[locale].briefs;
			const title = ctxDe.catalogue.elections.find((e) => e.slug === unres.election)?.title[locale] ?? unres.election;
			const bullet = `- ${fill(b.unresolvedLine, { election: title, reason: cleanBriefText(unres.reason[locale]) })}`;
			return includeHeading ? [`## ${b.secGapsHeading}`, bullet] : [bullet];
		};
		blocks.push({
			label: { de: copy.de.briefs.overviewSecGaps, en: copy.en.briefs.overviewSecGaps },
			lines: { de: makeLines("de", first), en: makeLines("en", first) },
		});
		first = false;
	}

	if (blocks.length === 0) return { de: [], en: [] };

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.gapsTitle,
		description: copy[locale].briefs.gapsDescription,
		promptLabel: copy[locale].briefs.gapsPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "gaps",
		baseParts: { de: briefFixedPart("de", "gaps"), en: briefFixedPart("en", "gaps") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, sections) =>
				fill(copy[locale].briefs.splitDescriptionSections, {
					sections,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, sections) =>
				fill(copy[locale].briefs.splitPromptSections, { label: copy[locale].briefs.gapsTitle, sections }),
		},
	});
}

/** Render the glossary terms brief file from `copy[locale].glossary.terms`. */
export function renderTermsBriefFiles(
	ctxDe: BriefLocaleCtx,
	ctxEn: BriefLocaleCtx,
): { readonly de: BriefFile[]; readonly en: BriefFile[] } {
	const blocks: BilingualBlock[] = copy.de.glossary.terms.map((deEntry, idx) => {
		const enEntry = copy.en.glossary.terms[idx];
		const deLine = `- ${deEntry.term}: ${cleanBriefText(deEntry.definition)} (${glossaryAnchor("de", deEntry.id)})`;
		const enTermLabel = enEntry.germanTerm ? `${enEntry.term} (${enEntry.germanTerm})` : enEntry.term;
		const enLine = `- ${enTermLabel}: ${cleanBriefText(enEntry.definition)} (${glossaryAnchor("en", enEntry.id)})`;
		return {
			label: { de: deEntry.term, en: enEntry.term },
			lines: { de: [deLine], en: [enLine] },
		};
	});

	const makePrefix = (locale: Locale): readonly string[] => [
		fill(copy[locale].briefs.termsIntro, { glossaryPath: glossaryPath(locale), methodPath: methodPath(locale) }),
		"",
	];

	const makeMeta = (locale: Locale): TopicMeta => ({
		title: copy[locale].briefs.termsTitle,
		description: copy[locale].briefs.termsDescription,
		promptLabel: copy[locale].briefs.termsPromptLabel,
	});

	return buildBilingualSplittableFiles({
		ctxDe,
		ctxEn,
		topic: "terms",
		baseParts: { de: briefFixedPart("de", "terms"), en: briefFixedPart("en", "terms") },
		metas: { de: makeMeta("de"), en: makeMeta("en") },
		blocks,
		prefixLines: { de: makePrefix("de"), en: makePrefix("en") },
		splitStrategy: {
			formatDescription: (locale, _subset, partNum, totalParts, sections) =>
				fill(copy[locale].briefs.splitDescriptionSections, {
					sections,
					partNum: String(partNum),
					total: String(totalParts),
				}),
			formatPromptLabel: (locale, _subset, sections) =>
				fill(copy[locale].briefs.splitPromptSections, { label: copy[locale].briefs.termsTitle, sections }),
		},
	});
}
