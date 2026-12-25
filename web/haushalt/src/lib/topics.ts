// Pure presentation helpers for curated everyday topics delivered by
// `GET /v1/budget/{ars}/topics` (`getTopics`).
//
// All selector matching, ancestor-dominance deduplication, tax-overview
// fallback acceptance, own-income/subsidy/interest aggregation, composition
// change detection, comparable core series and multi-year per-item courses live
// once in Python (`packages/haushalt/src/haushalt/topics.py`). This module only
// formats those backend answers into UI view models, CSV downloads, chart ticks
// and localized labels. Touches no filesystem or network.

import type { ExplorerRow, ExplorerSegment } from "../components/LevelExplorer.svelte";
import type { OverviewChartSlotInput, OverviewChartYTick } from "../components/YearsOverviewChart.svelte";
import type { FigureMode } from "../copy/explain-de.ts";
import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import {
	tableCsvDataHref,
	topicItemsCsvFileName,
	topicOriginalItemsCsvFileName,
	topicRoute,
	topicYearsCsvFileName,
} from "../i18n/routes.ts";
import { formatApiAccountLabel } from "./accounts-chart.ts";
import type {
	Document,
	SupplementRef,
	Topic,
	TopicAccountEntry,
	TopicAccountsBreakdown,
	TopicPart,
	TopicPartRef,
	TopicYear,
} from "./api/index.ts";
import { escapeCsvCell, getChildTargetHref, getTrail, type LensIndex, MIN_SEGMENT_SHARE } from "./budget.ts";
import { type ChartSlot, incomeColour, MAX_SHADED_SEGMENTS, nodeColour, shadeForRank } from "./colours.ts";
import type { PlanSnapshot } from "./compare.ts";
import {
	formatEuroExact,
	formatEuroShort,
	formatOrdinal,
	formatPartShare,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
} from "./format.ts";
import {
	type ItemCourseBasis,
	type PreparedItemsCourse,
	prepareItemsCourseModel,
	type RawItemCourseSeries,
	type RawItemCourseYear,
} from "./items-course.ts";
import { buildRingAnswerSentence, buildRuns, type RingAnswerRun, type RingAnswerSentence } from "./ring-answer.ts";
import { buildSearchHaystack } from "./search.ts";
import { sumSentence } from "./sum-sentence.ts";
import {
	type DroppedOriginalItemRowView,
	type DroppedOriginalItemsTableModel,
	formatTopicPartsSupplementNotice,
	type MultiYearSupplementEntry,
	type SupplementNoticeData,
} from "./supplements.ts";
import { fill, normalizePrintedLabel } from "./text.ts";
import { assignRingShortLabels, displayNodeLabel } from "./view-helpers.ts";

function csvCell(value: string | number | null | undefined): string {
	if (value === null || value === undefined) return "";
	return escapeCsvCell(String(value));
}

export const MAX_HOME_TOPICS = 8;

/** Return true when a topic breaks down printed account lines (`items` configured). */
export function isTopicItemsMode(topic: Pick<Topic, "items">): boolean {
	return topic.items.length > 0;
}

/** Return the localized display name of a topic. */
export function topicDisplayName(topic: Pick<Topic, "name_de" | "name_en">, locale: Locale): string {
	return locale === "de" ? topic.name_de : topic.name_en;
}

/** Return the localized optional description of a topic. */
export function topicDisplayDescription(
	topic: Pick<Topic, "description_de" | "description_en">,
	locale: Locale,
): string | undefined {
	const raw = locale === "de" ? topic.description_de : topic.description_en;
	return raw.trim().length > 0 ? raw : undefined;
}

/** Find a topic's precomputed entry for `fiscalYear`, or null if absent. */
export function findTopicYear(topic: Pick<Topic, "years">, fiscalYear: number): TopicYear | null {
	return topic.years.find((y) => y.fiscal_year === fiscalYear) ?? null;
}

/**
 * Shorten ring labels for a topic explorer: keep the 24-character base
 * truncation when labels are distinct, and apply distinguishing-word
 * shortening (`assignRingShortLabels`) only for colliding labels or equal-base
 * parenthetical pairs whose qualifier would be truncated (Req 6 / L2).
 */
function assignTopicRingShortLabels(labels: readonly string[], maxChars = 26): string[] {
	const result = labels.map((l) => (l.length > maxChars ? `${l.slice(0, maxChars - 2).trimEnd()}…` : l));
	const byTrunc = new Map<string, number[]>();
	const byParenBase = new Map<string, number[]>();
	for (let i = 0; i < labels.length; i++) {
		const truncList = byTrunc.get(result[i]) ?? [];
		truncList.push(i);
		byTrunc.set(result[i], truncList);

		const m = /^(.*?)\s*\(([^()]+)\)\s*$/.exec(labels[i].trim());
		if (m) {
			const baseKey = m[1].trim().toLowerCase();
			const baseList = byParenBase.get(baseKey) ?? [];
			baseList.push(i);
			byParenBase.set(baseKey, baseList);
		}
	}
	const handled = new Set<number>();
	const disambiguateGroup = (indices: readonly number[]) => {
		if (indices.length < 2) return;
		const disambiguated = assignRingShortLabels(
			indices.map((i) => labels[i]),
			maxChars,
		);
		for (let k = 0; k < indices.length; k++) {
			result[indices[k]] = disambiguated[k];
			handled.add(indices[k]);
		}
	};
	for (const indices of byParenBase.values()) {
		if (indices.length >= 2 && indices.some((i) => labels[i].length > maxChars)) {
			disambiguateGroup(indices);
		}
	}
	for (const indices of byTrunc.values()) {
		const remaining = indices.filter((i) => !handled.has(i));
		if (remaining.length >= 2) disambiguateGroup(remaining);
	}
	return result;
}

/** Format a language-neutral `TopicPartRef` into a localized display label. */
export function formatTopicPartRefLabel(ref: TopicPartRef, locale: Locale): string {
	if (ref.is_other_group) return copy[locale].topics.otherItemsLabel;
	if (ref.qualifier_kind === "building") {
		return `${ref.label} (${copy[locale].directory.buildingTag})`;
	}
	if ((ref.qualifier_kind === "area" || ref.qualifier_kind === "code") && ref.qualifier) {
		return `${ref.label} (${ref.qualifier})`;
	}
	return ref.label;
}

/** Resolve the area colour slot for a topic part from the active task lens index. */
export function topicPartColorSlot(part: Pick<TopicPart, "id">, taskIndex: LensIndex | null): ChartSlot {
	if (!taskIndex) return "neutral";
	return nodeColour(taskIndex, part.id).slot;
}

/** Resolve the primary display colour slot of a topic year (income palette, single shared area colour, or neutral). */
export function topicYearColorSlot(
	topic: Pick<Topic, "measure">,
	yearData: Pick<TopicYear, "parts"> | null | undefined,
	taskIndex: LensIndex | null,
): ChartSlot {
	if (topic.measure === "income") return incomeColour(0).slot;
	if (topic.measure === "interest") return "neutral";
	const parts = yearData?.parts ?? [];
	if (!taskIndex || parts.length === 0) return "neutral";
	const slots = new Set<ChartSlot>();
	for (const part of parts) {
		slots.add(nodeColour(taskIndex, part.id).slot);
	}
	return slots.size === 1 ? ([...slots][0] ?? "neutral") : "neutral";
}

function topicPartMeasureValue(part: TopicPart, measure: Topic["measure"]): number | null {
	if (measure === "income") return part.income_eur;
	return part.expenses_eur;
}

function formatEntryLabel(entry: TopicAccountEntry, locale: Locale): { label: string; labelLang?: string } {
	if (entry.is_other_group) {
		return { label: copy[locale].topics.otherItemsLabel };
	}
	return formatApiAccountLabel(
		{
			item: entry.item || null,
			label: entry.label,
			display_label: entry.display_label,
			label_truncated: entry.label_truncated,
		},
		locale,
	);
}

/** Build the normalized search text for a topic (both languages' names, synonyms, parts, and account entries). */
export function buildTopicSearchText(topic: Topic, yearData: TopicYear | null): string {
	const tokens: (string | null | undefined)[] = [
		topic.id,
		topic.name_de,
		topic.name_en,
		topic.description_de,
		topic.description_en,
		...topic.synonyms_de,
		...topic.synonyms_en,
		...topic.codes,
		...topic.unit_names,
		...topic.items,
	];
	if (yearData) {
		for (const part of yearData.parts) {
			tokens.push(part.label, part.code, part.code?.replaceAll(".", ""), part.unit_key);
		}
		if (yearData.accounts) {
			for (const entry of yearData.accounts.entries) {
				if (!entry.is_other_group) {
					tokens.push(entry.display_label ?? entry.label, entry.label, entry.item);
				}
			}
			for (const dropped of yearData.accounts.dropped_original_items) {
				tokens.push(dropped.display_label ?? dropped.label, dropped.label, dropped.item);
			}
		}
	}
	return buildSearchHaystack(tokens);
}

export interface HomeTopicLink {
	id: string;
	name: string;
	href: string;
	partCount: number;
}

/** Prepare the compact "Häufig gesucht" / "Frequently searched" topic links for the start page (max 8 entries). */
export function prepareHomeTopics(topics: readonly Topic[], fiscalYear: number, locale: Locale): HomeTopicLink[] {
	if (topics.length === 0) return [];
	const links: HomeTopicLink[] = [];
	for (const topic of topics) {
		if (!topic.featured) continue;
		const yearData = findTopicYear(topic, fiscalYear);
		if (!yearData || !yearData.has_page || yearData.parts.length === 0) continue;
		links.push({
			id: topic.id,
			name: topicDisplayName(topic, locale),
			href: topicRoute(locale, fiscalYear, topic.id),
			partCount: yearData.parts.length,
		});
		if (links.length >= MAX_HOME_TOPICS) break;
	}
	return links;
}

/** Format the parts-level supplement notice directly from the backend's `TopicPartsSupplement`. */
export function buildTopicPartsSupplementNotice(params: {
	topic: Topic;
	yearData: TopicYear;
	planYear: number;
	originalDoc: Document;
	supplements: readonly SupplementRef[] | undefined | null;
	locale: Locale;
}): SupplementNoticeData | null {
	const { topic, yearData, planYear, originalDoc, supplements, locale } = params;
	return formatTopicPartsSupplementNotice({
		partsSupplement: yearData.parts_supplement,
		topicName: topicDisplayName(topic, locale),
		planYear,
		originalDoc,
		supplements,
		locale,
	});
}

/** Format multi-year supplement notice entries directly from the backend's `TopicYear.year_supplement`. */
export function buildTopicYearsSupplementEntries(params: {
	topic: Topic;
	snapshots: ReadonlyMap<number, PlanSnapshot>;
	locale: Locale;
}): MultiYearSupplementEntry[] {
	const { topic, snapshots, locale } = params;
	const entries: MultiYearSupplementEntry[] = [];
	const topicLabel = locale === "de" ? topic.name_de : topic.name_en;
	for (const y of topic.years) {
		const supp = y.year_supplement;
		if (!supp) continue;
		const snap = snapshots.get(supp.plan_year);
		if (!snap?.supplements?.length || !snap.document) continue;
		entries.push({
			fiscalYear: y.fiscal_year,
			planYear: supp.plan_year,
			originalDoc: snap.document,
			supplements: snap.supplements,
			supplementNumber: supp.supplement_number,
			inForce: supp.in_force_eur,
			original: supp.original_eur,
			label: topicLabel,
			dedupKey: `topic-year:${y.fiscal_year}:${topic.id}`,
			derived: supp.derived,
			supplementPage: supp.supplement_page,
			originalPage: supp.original_page,
		});
	}
	return entries;
}

/**
 * Build-time invariant: fail if a topic page would print 0 EUR as its headline
 * while the underlying unit/parts total is not 0 (unless a supplement
 * explicitly cut the topic's matched account(s) from a non-zero amount to 0).
 */
export function assertTopicHeadlineNotZeroWhenUnitNonZero(params: {
	topicId: string;
	fiscalYear: number;
	locale: Locale;
	headlineAmount: number | null;
	headlineText?: string | null;
	unitTotal: number | null;
	allowCutToZeroBySupplement?: boolean;
}): void {
	const {
		topicId,
		fiscalYear,
		locale,
		headlineAmount,
		headlineText,
		unitTotal,
		allowCutToZeroBySupplement = false,
	} = params;
	if (allowCutToZeroBySupplement) return;
	if (unitTotal === null || unitTotal === 0) return;
	const normalizedText = headlineText?.replace(/\u00a0/g, " ").trim() ?? "";
	const printsZeroText = /^(?:0\s*€|€\s*0)$/.test(normalizedText);
	if (headlineAmount === 0 || printsZeroText) {
		throw new Error(
			`Topic "${topicId}" (${fiscalYear}, ${locale}) would print 0 EUR as its headline while the unit's own total is ${unitTotal} EUR.`,
		);
	}
}

/** Build the pure presentation model for the original single accounts table below a row-fallback or partial-dropped topic. */
export function prepareTopicDroppedOriginalTable(params: {
	topic: Topic;
	accounts: TopicAccountsBreakdown;
	fiscalYear: number;
	locale: Locale;
}): DroppedOriginalItemsTableModel | null {
	const { topic, accounts, fiscalYear, locale } = params;
	if (accounts.dropped_original_items.length === 0) return null;
	const t = copy[locale];
	const tp = t.topics;
	const topicName = topicDisplayName(topic, locale);
	const dataLang = locale === "de" ? undefined : "de";
	const distinctRows = new Set(accounts.dropped_original_items.map((i) => i.row));
	const showRowSub = distinctRows.size > 1;
	const showNumberCol = accounts.dropped_original_items.some((i) => i.item.length > 0);

	const rows: DroppedOriginalItemRowView[] = accounts.dropped_original_items.map((item) => {
		const formatted = formatApiAccountLabel(
			{
				item: item.item || null,
				label: item.label,
				display_label: item.display_label,
				label_truncated: item.label_truncated,
			},
			locale,
		);
		return {
			id: item.id,
			itemCode: item.item,
			label: formatted.label,
			labelLang: formatted.labelLang,
			rowLabel: showRowSub && item.row_label ? item.row_label : undefined,
			rowLabelLang: showRowSub && item.row_label ? dataLang : undefined,
			amountExact: formatEuroExact(item.original_amount_eur, locale),
		};
	});

	const origSum = accounts.dropped_original_total_eur ?? null;
	const csvHeader = [
		tp.droppedOriginalColItem,
		...(showNumberCol ? [tp.droppedOriginalColNumber] : []),
		fill(tp.droppedOriginalCsvColAmount, { year: fiscalYear }),
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...rows.map((row, idx) =>
			[row.label, ...(showNumberCol ? [row.itemCode] : []), accounts.dropped_original_items[idx].original_amount_eur]
				.map(csvCell)
				.join(","),
		),
	];
	const csvText = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	return {
		heading: accounts.mode === "partial-dropped" ? tp.droppedOriginalPartialHeading : tp.droppedOriginalHeading,
		regionLabel: fill(tp.droppedOriginalRegionLabel, { topicName, year: fiscalYear }),
		colItem: tp.droppedOriginalColItem,
		colNumber: tp.droppedOriginalColNumber,
		colAmount: fill(tp.droppedOriginalColAmount, { year: fiscalYear }),
		showNumberCol,
		rows,
		totalLabel: tp.droppedOriginalTotalLabel,
		totalExact: origSum !== null ? formatEuroExact(origSum, locale) : null,
		csvHref: tableCsvDataHref(csvText),
		csvFileName: topicOriginalItemsCsvFileName(locale, fiscalYear, topic.id),
		csvLabel: tp.droppedOriginalCsvLabel,
		csvMeta: t.compare.csvMeta,
	};
}

export interface TopicExplorerModel {
	pictureSwitchLegend: string;
	pictureRingLabel: string;
	pictureBarsLabel: string;
	answerSentence: RingAnswerSentence;
	centreAmountShort: string;
	centreAmountExact: string;
	centreLabel: string;
	sumSummaryPrefix: string;
	sumSummaryAmount: string;
	sumSummaryDetail: string;
	rows: ExplorerRow[];
	segments: ExplorerSegment[];
	otherNote?: string;
	expensesBasisSummary: string;
	expensesBasisNote: string;
}

/** Prepare LevelExplorer ring/bars + ranked list props for a topic's node parts (expenses, income, or interest). */
export function prepareTopicExplorer(
	topic: Topic,
	yearData: TopicYear,
	taskIndex: LensIndex | null,
	fiscalYear: number,
	locale: Locale,
	isActual: boolean,
): TopicExplorerModel {
	const t = copy[locale];
	const exp = t.explorer;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const measure = topic.measure;
	const isIncome = measure === "income";
	const isInterest = measure === "interest";
	const primaryTotal = yearData.unit_total_eur ?? yearData.amount_eur;
	// Never render 0 EUR / 0.0 % rows in a topic's LevelExplorer while keeping unreported (null) parts visible.
	const explorerParts = yearData.parts.filter((p) => topicPartMeasureValue(p, measure) !== 0);
	const positiveParts = explorerParts.filter((p) => {
		const v = topicPartMeasureValue(p, measure);
		return v !== null && v > 0;
	});
	const positiveTotal = primaryTotal !== null && primaryTotal > 0 ? primaryTotal : null;
	const shareDenom = positiveTotal;

	// Detect equal-name parts inside the same topic (e.g. "Strandbad am Dieksee" building vs operating).
	const partsByLabel = new Map<string, TopicPart[]>();
	for (const part of explorerParts) {
		const list = partsByLabel.get(part.label) ?? [];
		list.push(part);
		partsByLabel.set(part.label, list);
	}

	let individualCount = 0;
	if (positiveParts.length <= MAX_SHADED_SEGMENTS) {
		individualCount = positiveParts.length;
	} else {
		for (let i = 0; i < Math.min(MAX_SHADED_SEGMENTS, positiveParts.length); i++) {
			const val = topicPartMeasureValue(positiveParts[i], measure) ?? 0;
			const share = shareDenom !== null && shareDenom > 0 ? val / shareDenom : 0;
			if (share >= MIN_SEGMENT_SHARE) {
				individualCount += 1;
			}
		}
		if (positiveParts.length - individualCount === 1) {
			individualCount = positiveParts.length;
		}
	}

	const individualIds = new Set(positiveParts.slice(0, individualCount).map((p) => p.id));
	const rankBySlot = new Map<ChartSlot, number>();
	const rows: ExplorerRow[] = [];
	const rawSegments: {
		key: string;
		label: string;
		labelLang?: string;
		val: number;
		share: number;
		colorSlot: ChartSlot;
		colorShade: ReturnType<typeof shadeForRank>;
		href?: string;
	}[] = [];
	let otherValue = 0;
	let otherCount = 0;

	for (const part of explorerParts) {
		const treeNode = taskIndex?.byId.get(part.id) ?? null;
		const disp =
			treeNode && taskIndex
				? displayNodeLabel(treeNode, locale, taskIndex)
				: { label: normalizePrintedLabel(part.label), labelLang: locale === "de" ? undefined : ("de" as const) };
		const href =
			treeNode && taskIndex
				? getChildTargetHref(treeNode, taskIndex, locale, fiscalYear, "task", "default")
				: undefined;
		const areaSlot = measure === "income" ? incomeColour(0).slot : topicPartColorSlot(part, taskIndex);
		const partAmount = topicPartMeasureValue(part, measure);
		const reported = partAmount !== null;
		const val = partAmount ?? 0;
		const share = reported && shareDenom !== null && shareDenom > 0 ? val / shareDenom : 0;
		const inRing = individualIds.has(part.id);
		const slotRank = rankBySlot.get(areaSlot) ?? 0;
		rankBySlot.set(areaSlot, slotRank + 1);
		const shade = shadeForRank(slotRank);

		const siblings = partsByLabel.get(part.label) ?? [];
		const collides = siblings.length > 1;
		let rowLabel = disp.label;
		let subLabel: string | undefined;
		let subLabelLang: string | undefined;
		if (collides) {
			const isBuilding = part.kind === "unit" && Boolean(part.building_for);
			if (isBuilding) {
				rowLabel = `${disp.label} (${t.directory.buildingTag})`;
				subLabel = part.area_label ? `${t.directory.buildingTag} · ${part.area_label}` : t.directory.buildingTag;
			} else if (part.area_label) {
				rowLabel = `${disp.label} (${part.area_label})`;
				subLabel = part.area_label;
				subLabelLang = locale === "de" ? undefined : "de";
			} else if (part.code) {
				rowLabel = `${disp.label} (${part.code})`;
				subLabel = fill(t.topics.partCodePrefix, { code: part.code });
			}
		} else if (part.area_label) {
			subLabel = part.area_label;
			subLabelLang = locale === "de" ? undefined : "de";
		}

		const segmentKey = inRing ? part.id : reported && val > 0 ? "other" : part.id;
		rows.push({
			id: part.id,
			label: rowLabel,
			labelLang: disp.labelLang,
			amountShort: reported ? formatEuroShort(val, locale) : t.lensView.notReported,
			amountExact: reported ? formatEuroExact(val, locale) : t.lensView.notReported,
			shareLabel: reported && shareDenom !== null && shareDenom > 0 ? formatPartShare(share, locale) : "—",
			share: reported && val > 0 ? share : 0,
			colorSlot: areaSlot,
			colorShade: shade,
			segmentKey,
			href,
			subLabel,
			ringSubLabel: !inRing && reported && val > 0 ? exp.otherRowTag : undefined,
			subLabelLang,
			reported,
		});

		if (inRing) {
			rawSegments.push({
				key: part.id,
				label: rowLabel,
				labelLang: disp.labelLang,
				val,
				share,
				colorSlot: areaSlot,
				colorShade: shade,
				href,
			});
		} else if (reported && val > 0) {
			otherValue += val;
			otherCount += 1;
		}
	}

	// Req 6 / L2: keep base truncation for unique labels and disambiguate colliding equal-name parts
	// so their distinguishing qualifier stays readable ("Gebäude"/"Building" vs "Gesundheit …").
	const shortLabels = assignTopicRingShortLabels(
		rawSegments.map((s) => s.label),
		26,
	);
	const segments: ExplorerSegment[] = rawSegments.map((seg, idx) => {
		const shareText = formatPartShare(seg.share, locale);
		return {
			key: seg.key,
			label: seg.label,
			shortLabel: shortLabels[idx],
			labelLang: seg.labelLang,
			isOther: false,
			amountShort: formatEuroShort(seg.val, locale),
			amountExact: formatEuroExact(seg.val, locale),
			shareLabel: shareText,
			shareDirectLabel: shareText,
			share: seg.share,
			value: seg.val,
			colorSlot: seg.colorSlot,
			colorShade: seg.colorShade,
			href: seg.href,
		};
	});

	let otherNote: string | undefined;
	if (otherCount >= 2 && otherValue > 0 && shareDenom !== null && shareDenom > 0) {
		const otherShare = otherValue / shareDenom;
		const otherShareText = formatPartShare(otherShare, locale);
		const otherLabel = fill(exp.otherSegmentWithCount, { label: exp.otherSegment, count: otherCount });
		segments.push({
			key: "other",
			label: otherLabel,
			shortLabel: otherLabel,
			isOther: true,
			amountShort: formatEuroShort(otherValue, locale),
			amountExact: formatEuroExact(otherValue, locale),
			shareLabel: otherShareText,
			shareDirectLabel: otherShareText,
			share: otherShare,
			value: otherValue,
			colorSlot: "other",
			href: "#rest",
		});
		otherNote = fill(exp.otherRingNote, {
			label: exp.otherSegment,
			count: otherCount,
			share: otherShareText,
		});
	}

	const isProvisional = isActual && yearData.figure_kind !== "annual_accounts";
	const exactTotal = primaryTotal !== null ? formatEuroExact(primaryTotal, locale) : t.lensView.notReported;
	const shortTotal = primaryTotal !== null ? formatEuroShort(primaryTotal, locale) : t.lensView.notReported;
	const centreTpl = isInterest
		? isProvisional
			? t.topics.ringCentreInterestLabelProvisional
			: t.topics.ringCentreInterestLabel[mode]
		: isIncome
			? isProvisional
				? t.topics.ringCentreIncomeLabelProvisional
				: t.topics.ringCentreIncomeLabel[mode]
			: isProvisional
				? t.topics.ringCentreLabelProvisional
				: t.topics.ringCentreLabel[mode];
	const explainerNote = isInterest
		? t.topics.explainerInterest
		: isIncome
			? t.topics.explainerIncome
			: t.topics.explainer;

	const answerSentence = buildRingAnswerSentence({
		locale,
		fiscalYear,
		isActual,
		isProvisional,
		measure,
		total: primaryTotal,
		termSectionPrefix: `ring-answer-topic-${topic.id}-${fiscalYear}`,
		parts: explorerParts.map((part, idx) => ({
			label: rows[idx].label,
			labelLang: rows[idx].labelLang,
			amount: topicPartMeasureValue(part, measure),
			shareLabel: rows[idx].shareLabel,
			share: rows[idx].share,
			reported: rows[idx].reported,
		})),
	});

	return {
		pictureSwitchLegend: exp.pictureSwitchAria,
		pictureRingLabel: exp.pictureRing,
		pictureBarsLabel: exp.pictureBars,
		answerSentence,
		centreAmountShort: shortTotal,
		centreAmountExact: exactTotal,
		centreLabel: fill(centreTpl, { year: fiscalYear }),
		sumSummaryPrefix: exp.sumPrefix,
		sumSummaryAmount: shortTotal,
		sumSummaryDetail: sumSentence(
			explorerParts.map((part) => topicPartMeasureValue(part, measure) ?? 0),
			primaryTotal,
			locale,
		),
		rows,
		segments,
		otherNote,
		expensesBasisSummary: exp.ringBasisSummary,
		expensesBasisNote: explainerNote,
	};
}

/** Prepare LevelExplorer ring/bars + ranked list props for an account-line topic (`kreisumlage`, `steuern`). */
export function prepareTopicAccountExplorer(params: {
	topic: Topic;
	accounts: TopicAccountsBreakdown;
	baseColorSlot: ChartSlot;
	fiscalYear: number;
	locale: Locale;
	isActual: boolean;
	isProvisional?: boolean;
}): TopicExplorerModel {
	const { topic, accounts, baseColorSlot, fiscalYear, locale, isActual, isProvisional = isActual } = params;
	const t = copy[locale];
	const exp = t.explorer;
	const mode: FigureMode = isActual ? "actual" : "planned";
	const isIncome = topic.measure === "income";

	const positiveEntries = accounts.entries.filter((e) => e.amount_eur > 0);
	const shareDenom =
		accounts.total_eur !== null && accounts.total_eur > 0
			? accounts.total_eur
			: accounts.listed_entries_sum_eur !== null && accounts.listed_entries_sum_eur > 0
				? accounts.listed_entries_sum_eur
				: null;

	let individualCount = 0;
	if (positiveEntries.length <= MAX_SHADED_SEGMENTS) {
		individualCount = positiveEntries.length;
	} else {
		for (let i = 0; i < Math.min(MAX_SHADED_SEGMENTS, positiveEntries.length); i++) {
			const share = shareDenom !== null && shareDenom > 0 ? positiveEntries[i].amount_eur / shareDenom : 0;
			if (share >= MIN_SEGMENT_SHARE) {
				individualCount += 1;
			}
		}
		if (positiveEntries.length - individualCount === 1) {
			individualCount = positiveEntries.length;
		}
	}

	const individualIds = new Set(positiveEntries.slice(0, individualCount).map((e) => e.id));
	const rows: ExplorerRow[] = [];
	const rawSegments: {
		key: string;
		label: string;
		labelLang?: string;
		val: number;
		share: number;
		colorSlot: ChartSlot;
		colorShade?: ReturnType<typeof shadeForRank>;
	}[] = [];
	let otherValue = 0;
	let otherCount = 0;
	let shadedRank = 0;

	for (const entry of accounts.entries) {
		const isPositive = entry.amount_eur > 0;
		const share = shareDenom !== null && shareDenom > 0 ? entry.amount_eur / shareDenom : 0;
		const inRing = isPositive && individualIds.has(entry.id);
		const formatted = formatEntryLabel(entry, locale);

		let colorSlot: ChartSlot | undefined;
		let colorShade: ReturnType<typeof shadeForRank> | undefined;
		if (inRing) {
			if (isIncome) {
				const c = incomeColour(shadedRank);
				colorSlot = c.slot;
				colorShade = c.shade;
			} else {
				colorSlot = baseColorSlot;
				colorShade = shadeForRank(shadedRank);
			}
			shadedRank += 1;
		} else if (isPositive) {
			colorSlot = "other";
			colorShade = undefined;
		}

		const subLabel = entry.is_other_group
			? accounts.has_calculated_remainder
				? entry.grouped_count === 1
					? t.topics.otherItemsSubLabelOneWithRemainder
					: fill(t.topics.otherItemsSubLabelManyWithRemainder, { count: entry.grouped_count })
				: entry.grouped_count === 1
					? t.topics.otherItemsSubLabelOne
					: fill(t.topics.otherItemsSubLabelMany, { count: entry.grouped_count })
			: entry.is_row_fallback
				? t.topics.rowFallbackSubLabel
				: entry.item
					? fill(t.income.accountSubLabel, { item: entry.item })
					: undefined;

		const segmentKey = inRing ? entry.id : isPositive ? "other" : entry.id;
		rows.push({
			id: entry.id,
			label: formatted.label,
			labelLang: formatted.labelLang,
			amountShort: formatEuroShort(entry.amount_eur, locale),
			amountExact: formatEuroExact(entry.amount_eur, locale),
			shareLabel: shareDenom !== null && shareDenom > 0 ? formatPartShare(share, locale) : "—",
			share: isPositive ? share : 0,
			colorSlot,
			colorShade,
			segmentKey,
			href: undefined,
			subLabel,
			ringSubLabel: !inRing && isPositive ? exp.otherRowTag : undefined,
			reported: true,
		});

		if (inRing && colorSlot) {
			rawSegments.push({
				key: entry.id,
				label: formatted.label,
				labelLang: formatted.labelLang,
				val: entry.amount_eur,
				share,
				colorSlot,
				colorShade,
			});
		} else if (isPositive) {
			otherValue += entry.amount_eur;
			otherCount += 1;
		}
	}

	const shortLabels = assignTopicRingShortLabels(
		rawSegments.map((s) => s.label),
		26,
	);
	const segments: ExplorerSegment[] = rawSegments.map((seg, idx) => {
		const shareText = formatPartShare(seg.share, locale);
		return {
			key: seg.key,
			label: seg.label,
			shortLabel: shortLabels[idx],
			labelLang: seg.labelLang,
			isOther: false,
			amountShort: formatEuroShort(seg.val, locale),
			amountExact: formatEuroExact(seg.val, locale),
			shareLabel: shareText,
			shareDirectLabel: shareText,
			share: seg.share,
			value: seg.val,
			colorSlot: seg.colorSlot,
			colorShade: seg.colorShade,
			href: undefined,
		};
	});

	let otherNote: string | undefined;
	if (otherCount >= 2 && otherValue > 0 && shareDenom !== null && shareDenom > 0) {
		const otherShare = otherValue / shareDenom;
		const otherShareText = formatPartShare(otherShare, locale);
		const otherLabel = fill(exp.otherSegmentWithCount, { label: exp.otherSegment, count: otherCount });
		segments.push({
			key: "other",
			label: otherLabel,
			shortLabel: otherLabel,
			isOther: true,
			amountShort: formatEuroShort(otherValue, locale),
			amountExact: formatEuroExact(otherValue, locale),
			shareLabel: otherShareText,
			shareDirectLabel: otherShareText,
			share: otherShare,
			value: otherValue,
			colorSlot: "other",
			href: "#rest",
		});
		otherNote = fill(exp.otherRingNote, {
			label: exp.otherSegment,
			count: otherCount,
			share: otherShareText,
		});
	}

	const exactTotal = accounts.total_eur !== null ? formatEuroExact(accounts.total_eur, locale) : t.lensView.notReported;
	const shortTotal = accounts.total_eur !== null ? formatEuroShort(accounts.total_eur, locale) : t.lensView.notReported;
	const explainerNote =
		accounts.mode === "rows-fallback"
			? isIncome
				? t.topics.explainerRowFallbackIncome
				: t.topics.explainerRowFallbackExpenses
			: isIncome
				? t.topics.explainerItemsIncome
				: t.topics.explainerItemsExpenses;

	const answerSentence = buildRingAnswerSentence({
		locale,
		fiscalYear,
		isActual,
		isProvisional,
		measure: topic.measure,
		total: accounts.total_eur,
		termSectionPrefix: `ring-answer-topic-items-${topic.id}-${fiscalYear}`,
		parts: accounts.entries.map((entry, idx) => ({
			label: rows[idx].label,
			labelLang: rows[idx].labelLang,
			amount: entry.amount_eur,
			shareLabel: rows[idx].shareLabel,
			share: rows[idx].share,
			reported: true,
		})),
	});

	return {
		pictureSwitchLegend: exp.pictureSwitchAria,
		pictureRingLabel: exp.pictureRing,
		pictureBarsLabel: exp.pictureBars,
		answerSentence,
		centreAmountShort: shortTotal,
		centreAmountExact: exactTotal,
		centreLabel: fill(
			isIncome
				? isProvisional
					? t.topics.ringCentreIncomeLabelProvisional
					: t.topics.ringCentreIncomeLabel[mode]
				: isProvisional
					? t.topics.ringCentreLabelProvisional
					: t.topics.ringCentreLabel[mode],
			{
				year: fiscalYear,
			},
		),
		sumSummaryPrefix: exp.sumPrefix,
		sumSummaryAmount: shortTotal,
		sumSummaryDetail: sumSentence(
			accounts.entries.map((entry) => entry.amount_eur),
			accounts.total_eur,
			locale,
			accounts.tax_overview_source
				? {
						roundedParts: {
							totalIsExactPrinted: accounts.total_is_exact_printed,
							hasCalculatedRemainder: accounts.has_calculated_remainder,
						},
					}
				: undefined,
		),
		rows,
		segments,
		otherNote,
		expensesBasisSummary: exp.ringBasisSummary,
		expensesBasisNote: explainerNote,
	};
}

/** Format the backend-computed `Topic.items_course` into a `PreparedItemsCourse` view model. */
export function prepareTopicItemsCourse(params: {
	topic: Topic;
	fiscalYear: number;
	baseColorSlot: ChartSlot;
	locale: Locale;
}): PreparedItemsCourse {
	const { topic, fiscalYear, baseColorSlot, locale } = params;
	const t = copy[locale];
	const tp = t.topics;
	const topicName = topicDisplayName(topic, locale);
	const isIncome = topic.measure === "income";
	const course = topic.items_course;

	const figureKindByYear = new Map(topic.years.map((ty) => [ty.fiscal_year, ty.figure_kind]));
	const rawYears: RawItemCourseYear[] = (course?.years ?? []).map((y) => ({
		year: y.fiscal_year,
		basis: y.basis,
		...(y.basis === "actual" && figureKindByYear.get(y.fiscal_year) !== "annual_accounts"
			? { isProvisional: true }
			: {}),
		isCurrentYear: y.fiscal_year === fiscalYear,
		...(y.basis === "original" && y.dropped_supplement_number !== null
			? { droppedSupplementNumber: y.dropped_supplement_number }
			: {}),
		...(y.precision_eur !== null ? { precisionEur: y.precision_eur } : {}),
	}));

	// Order named items descending by active-year amount (fallback latest), and "Sonstige" last.
	const seriesWithCur = (course?.series ?? []).map((s) => {
		const amountsByYear = new Map<number, number | null>(s.amounts.map((a) => [a.fiscal_year, a.amount_eur]));
		const curVal = amountsByYear.get(fiscalYear) ?? s.latest_amount_eur;
		const formatted = s.is_other_group
			? { label: tp.otherItemsLabel, labelLang: undefined }
			: formatApiAccountLabel(
					{
						item: s.item,
						label: s.label,
						display_label: s.display_label,
						label_truncated: s.label_truncated,
					},
					locale,
				);
		return { raw: s, amountsByYear, curVal, formatted };
	});
	seriesWithCur.sort((a, b) => {
		if (a.raw.is_other_group !== b.raw.is_other_group) return a.raw.is_other_group ? 1 : -1;
		if (b.curVal !== a.curVal) return b.curVal - a.curVal;
		return a.formatted.label.localeCompare(b.formatted.label, "de-DE");
	});

	let shadeIdx = 0;
	const series: RawItemCourseSeries[] = seriesWithCur.map(({ raw, amountsByYear, formatted }) => {
		let colorSlot: ChartSlot;
		let colorShade: ReturnType<typeof shadeForRank> | undefined;
		if (raw.is_other_group) {
			colorSlot = "other";
		} else if (isIncome) {
			const c = incomeColour(shadeIdx);
			colorSlot = c.slot;
			colorShade = c.shade;
			shadeIdx += 1;
		} else {
			colorSlot = baseColorSlot;
			colorShade = shadeForRank(shadeIdx);
			shadeIdx += 1;
		}
		return {
			id: raw.id,
			itemCode: raw.item,
			label: formatted.label,
			labelLang: formatted.labelLang,
			isOtherGroup: raw.is_other_group,
			colorSlot,
			colorShade,
			amountsByYear,
		};
	});

	return prepareItemsCourseModel({
		locale,
		heading: tp.itemsCourseHeading,
		lead: tp.itemsCourseLead,
		tableSummary: tp.itemsCourseTableSummary,
		tableCaption: fill(tp.itemsCourseTableCaption, { topicName }),
		tableRegionLabel: fill(tp.itemsCourseTableRegionLabel, { topicName }),
		csvLabel: tp.itemsCourseCsvLabel,
		csvFileName: topicItemsCsvFileName(locale, topic.id),
		years: rawYears,
		series,
	});
}

export interface TopicYearRow {
	year: number;
	isPlanning: boolean;
	isMissing: boolean;
	missingReason?: string;
	sourceNote?: string;
	href?: string;
	actualAmount: number | null;
	actualShort: string | null;
	actualExact: string | null;
	actualIsProvisional?: boolean;
	plannedAmount: number | null;
	plannedShort: string | null;
	plannedExact: string | null;
	planningAmount: number | null;
	planningShort: string | null;
	planningExact: string | null;
	actualIncome: number | null;
	actualSubsidy: number | null;
	plannedIncome: number | null;
	plannedSubsidy: number | null;
	planningIncome: number | null;
	planningSubsidy: number | null;
	bestIncomeExact: string | null;
	bestSubsidyExact: string | null;
	bestBasis: ItemCourseBasis | null;
	bestBasisLabel: string | null;
	partCount: number;
	partLabels: string[];
	compositionChanged: boolean;
	addedParts: string[];
	removedParts: string[];
	compositionDiffText: string | null;
	coreActualAmount: number | null;
	corePlannedAmount: number | null;
	corePlanningAmount: number | null;
	coreBestExact: string | null;
}

export interface TopicCoreSeries {
	partLabels: string[];
	partCount: number;
	slots: OverviewChartSlotInput[];
	yTicks: OverviewChartYTick[];
	chartAltSentence: string;
}

export interface TopicYearsModel {
	show: boolean;
	measure: Topic["measure"];
	showOwnIncomeAndSubsidy: boolean;
	hasNegativeSubsidy: boolean;
	showInterestBreakdown: boolean;
	colorSlot: ChartSlot;
	slots: OverviewChartSlotInput[];
	yTicks: OverviewChartYTick[];
	rows: TopicYearRow[];
	hasAnyPlanning: boolean;
	hasAnyProvisionalActual: boolean;
	actualLegendLabel: string;
	actualColHeader: string;
	hasPartCountVariation: boolean;
	hasCompositionChange: boolean;
	compositionChanges: { year: number; diffText: string }[];
	missingYearNotes: { year: number; reason: string }[];
	coreSeries: TopicCoreSeries | null;
	coreUnavailableNote: string | null;
	chartAltSentence: string;
	csvHref: string;
	csvFileName: string;
}

function niceEuroCeil(value: number): number {
	if (!Number.isFinite(value) || value <= 0) return 0;
	const exp = Math.floor(Math.log10(value));
	const unit = 10 ** exp;
	for (const mult of [1, 1.5, 2, 2.5, 3, 4, 5, 6, 8, 10]) {
		const cand = mult * unit;
		if (cand >= value) return Math.round(cand);
	}
	return Math.round(10 * unit);
}

/** Build readable y-axis euro ticks (0, mid, top) for a topic course bar chart. */
export function buildEuroBarYTicks(slots: readonly OverviewChartSlotInput[], locale: Locale): OverviewChartYTick[] {
	const values: number[] = [];
	for (const s of slots) {
		if (s.actualExpenses !== null) values.push(s.actualExpenses);
		if (s.plannedExpenses !== null) values.push(s.plannedExpenses);
		if (s.planningExpenses != null) values.push(s.planningExpenses);
	}
	if (values.length === 0) return [];
	const maxPos = Math.max(0, ...values);
	const minNeg = Math.min(0, ...values);
	const top = niceEuroCeil(maxPos);
	const ticks: number[] = [];
	if (minNeg < 0) {
		ticks.push(-niceEuroCeil(Math.abs(minNeg)));
	}
	ticks.push(0);
	if (top > 0) {
		ticks.push(Math.round(top / 2), top);
	}
	return ticks.map((value) => ({
		value,
		label: formatEuroShort(value, locale),
	}));
}

function formatMissingYearReason(y: TopicYear, locale: Locale): string {
	const tp = copy[locale].topics;
	const year = y.fiscal_year;
	const planYear = y.missing_reason_plan_year ?? year;
	switch (y.missing_reason_kind) {
		case "supplement_dropped":
			return fill(tp.missingYearSupplementDropped, {
				ordinal: formatOrdinal(y.missing_reason_supplement ?? 1, locale),
				planYear,
			});
		case "items_unreported":
			return fill(tp.missingYearItemsUnreported, { year });
		case "no_plan":
			return fill(tp.missingYearNoPlan, { year });
		case "held_back":
			return fill(tp.missingYearHeldBack, { year, planYear });
		case "unreported":
			return fill(tp.missingYearUnreported, { year, planYear });
		default:
			return fill(tp.missingYearNotInPlan, { year, planYear });
	}
}

/** Format a topic's backend-computed multi-year course (`Topic.years` and `Topic.core_series`) into `TopicYearsModel`. */
export function prepareTopicYears(topic: Topic, locale: Locale, colorSlot: ChartSlot = "neutral"): TopicYearsModel {
	const t = copy[locale];
	const ov = t.overview;
	const tp = t.topics;
	const topicName = topicDisplayName(topic, locale);
	const measure = topic.measure;
	const isInterest = measure === "interest";
	const isIncome = measure === "income";
	const isItems = isTopicItemsMode(topic);
	const showOwnIncomeAndSubsidy = measure === "expenses" && !isItems;
	const showInterestBreakdown = isInterest;

	const courseYears = topic.years.filter((y) => y.in_course);
	const presentYears = courseYears.filter((y) => !y.is_missing);
	const nonPlanningCount = presentYears.filter((y) => !y.is_planning).length;
	const show = presentYears.length >= 2 && nonPlanningCount >= 1;
	const hasAnyPlanning = topic.has_any_planning;
	const hasPartCountVariation = topic.has_part_count_variation;
	const hasCompositionChange = topic.has_composition_change;

	const fmtSubsidyOrNetExact = (val: number | null): string | null => {
		if (val === null) return null;
		if (isInterest) return formatSignedChangeExact(val, locale);
		if (val < 0) return `${formatEuroExact(val, locale)} (${tp.subsidyWordSurplus})`;
		return formatEuroExact(val, locale);
	};

	const rows: TopicYearRow[] = [];
	const slots: OverviewChartSlotInput[] = [];
	const coreSlots: OverviewChartSlotInput[] = [];
	const altPoints: string[] = [];
	const coreAltPoints: string[] = [];
	const compositionChanges: { year: number; diffText: string }[] = [];
	const missingYearNotes: { year: number; reason: string }[] = [];
	let hasNegativeSubsidy = false;

	const hasCoreSeries = topic.core_series !== null && topic.core_series.parts.length > 0;

	for (const y of courseYears) {
		if (y.is_missing) {
			const reason = formatMissingYearReason(y, locale);
			missingYearNotes.push({ year: y.fiscal_year, reason });
			rows.push({
				year: y.fiscal_year,
				isPlanning: false,
				isMissing: true,
				missingReason: reason,
				actualAmount: null,
				actualShort: null,
				actualExact: null,
				plannedAmount: null,
				plannedShort: null,
				plannedExact: null,
				planningAmount: null,
				planningShort: null,
				planningExact: null,
				actualIncome: null,
				actualSubsidy: null,
				plannedIncome: null,
				plannedSubsidy: null,
				planningIncome: null,
				planningSubsidy: null,
				bestIncomeExact: null,
				bestSubsidyExact: null,
				bestBasis: null,
				bestBasisLabel: null,
				partCount: 0,
				partLabels: [],
				compositionChanged: false,
				addedParts: [],
				removedParts: [],
				compositionDiffText: null,
				coreActualAmount: null,
				corePlannedAmount: null,
				corePlanningAmount: null,
				coreBestExact: null,
			});
			const missingSlot: OverviewChartSlotInput = {
				year: y.fiscal_year,
				present: false,
				actualExpenses: null,
				actualShort: null,
				plannedExpenses: null,
				plannedShort: null,
				hasHeldBack: false,
				heldBackText: null,
				missingNote: reason,
				markAlt: `${y.fiscal_year}: ${reason}`,
			};
			slots.push(missingSlot);
			coreSlots.push(missingSlot);
			altPoints.push(`${y.fiscal_year}: ${reason}`);
			coreAltPoints.push(`${y.fiscal_year}: ${reason}`);
			continue;
		}

		const added = y.added_parts
			.map((ref) => formatTopicPartRefLabel(ref, locale))
			.sort((a, b) => a.localeCompare(b, "de-DE"));
		const removed = y.removed_parts
			.map((ref) => formatTopicPartRefLabel(ref, locale))
			.sort((a, b) => a.localeCompare(b, "de-DE"));
		let diffText: string | null = null;
		if (y.composition_changed && (added.length > 0 || removed.length > 0)) {
			const segs: string[] = [];
			if (added.length > 0) segs.push(`${tp.compositionAddedPrefix} ${added.join(", ")}`);
			if (removed.length > 0) segs.push(`${tp.compositionRemovedPrefix} ${removed.join(", ")}`);
			diffText = segs.join("; ");
			compositionChanges.push({ year: y.fiscal_year, diffText });
		}

		const actualInc = isInterest ? y.actual_interest_income_eur : y.actual_own_income_eur;
		const actualSub = isInterest ? y.actual_net_interest_eur : y.actual_subsidy_eur;
		const plannedInc = isInterest ? y.planned_interest_income_eur : y.planned_own_income_eur;
		const plannedSub = isInterest ? y.planned_net_interest_eur : y.planned_subsidy_eur;
		const planningInc = isInterest ? y.planning_interest_income_eur : y.planning_own_income_eur;
		const planningSub = isInterest ? y.planning_net_interest_eur : y.planning_subsidy_eur;

		const bestIncome = y.actual_eur !== null ? actualInc : y.planned_eur !== null ? plannedInc : planningInc;
		const bestSubsidy = y.actual_eur !== null ? actualSub : y.planned_eur !== null ? plannedSub : planningSub;
		if (showOwnIncomeAndSubsidy && bestSubsidy !== null && bestSubsidy < 0) {
			hasNegativeSubsidy = true;
		}

		const actualIsProv = y.figure_kind !== "annual_accounts";
		const bestBasis: ItemCourseBasis | null = y.best_basis;
		const bestBasisLabel =
			bestBasis === "actual"
				? actualIsProv
					? tp.itemsBasisProvisional
					: tp.itemsBasisActual
				: bestBasis === "plan"
					? tp.itemsBasisPlan
					: bestBasis === "planning"
						? tp.itemsBasisPlanning
						: null;

		const sourceNote =
			y.restated_from_plan_year !== null
				? fill(tp.restatedFromPlanNote, { planYear: y.restated_from_plan_year })
				: undefined;
		const href = y.has_page ? topicRoute(locale, y.fiscal_year, topic.id) : undefined;
		const coreBest = y.core_actual_eur ?? y.core_planned_eur ?? y.core_planning_eur;

		const row: TopicYearRow = {
			year: y.fiscal_year,
			isPlanning: y.is_planning,
			isMissing: false,
			sourceNote,
			href,
			actualAmount: y.actual_eur,
			actualShort: y.actual_eur !== null ? formatEuroShort(y.actual_eur, locale) : null,
			actualExact: y.actual_eur !== null ? formatEuroExact(y.actual_eur, locale) : null,
			actualIsProvisional: y.actual_eur !== null && actualIsProv,
			plannedAmount: y.planned_eur,
			plannedShort: y.planned_eur !== null ? formatEuroShort(y.planned_eur, locale) : null,
			plannedExact: y.planned_eur !== null ? formatEuroExact(y.planned_eur, locale) : null,
			planningAmount: y.planning_eur,
			planningShort: y.planning_eur !== null ? formatEuroShort(y.planning_eur, locale) : null,
			planningExact: y.planning_eur !== null ? formatEuroExact(y.planning_eur, locale) : null,
			actualIncome: actualInc,
			actualSubsidy: actualSub,
			plannedIncome: plannedInc,
			plannedSubsidy: plannedSub,
			planningIncome: planningInc,
			planningSubsidy: planningSub,
			bestIncomeExact: bestIncome !== null ? formatEuroExact(bestIncome, locale) : null,
			bestSubsidyExact: fmtSubsidyOrNetExact(bestSubsidy),
			bestBasis,
			bestBasisLabel,
			partCount: y.part_count,
			partLabels: y.course_parts
				.map((ref) => formatTopicPartRefLabel(ref, locale))
				.sort((a, b) => a.localeCompare(b, "de-DE")),
			compositionChanged: y.composition_changed,
			addedParts: added,
			removedParts: removed,
			compositionDiffText: diffText,
			coreActualAmount: y.core_actual_eur,
			corePlannedAmount: y.core_planned_eur,
			corePlanningAmount: y.core_planning_eur,
			coreBestExact: coreBest !== null ? formatEuroExact(coreBest, locale) : null,
		};
		rows.push(row);

		const partsText: string[] = [];
		if (row.actualShort) {
			partsText.push(fill(actualIsProv ? ov.chartPointProvisional : ov.chartPointActual, { amount: row.actualShort }));
		}
		if (row.plannedShort) partsText.push(fill(ov.chartPointPlanned, { amount: row.plannedShort }));
		if (row.planningShort) partsText.push(fill(ov.chartPointPlanning, { amount: row.planningShort }));
		const compositionText = y.composition_changed && diffText ? `${tp.compositionChangedTag} (${diffText})` : null;
		if (compositionText) partsText.push(compositionText);
		const markAlt = `${y.fiscal_year}: ${partsText.join(", ")}`;
		altPoints.push(markAlt);

		slots.push({
			year: y.fiscal_year,
			present: true,
			href: row.href,
			actualExpenses: row.actualAmount,
			actualShort: row.actualShort,
			plannedExpenses: row.plannedAmount,
			plannedShort: row.plannedShort,
			planningExpenses: row.planningAmount,
			planningShort: row.planningShort,
			hasHeldBack: false,
			heldBackText: null,
			compositionChanged: y.composition_changed,
			compositionText,
			markAlt,
		});

		if (hasCoreSeries) {
			const coreActualShort = y.core_actual_eur !== null ? formatEuroShort(y.core_actual_eur, locale) : null;
			const corePlannedShort = y.core_planned_eur !== null ? formatEuroShort(y.core_planned_eur, locale) : null;
			const corePlanningShort = y.core_planning_eur !== null ? formatEuroShort(y.core_planning_eur, locale) : null;
			const corePartsText: string[] = [];
			if (coreActualShort) {
				corePartsText.push(
					fill(actualIsProv ? ov.chartPointProvisional : ov.chartPointActual, { amount: coreActualShort }),
				);
			}
			if (corePlannedShort) corePartsText.push(fill(ov.chartPointPlanned, { amount: corePlannedShort }));
			if (corePlanningShort) corePartsText.push(fill(ov.chartPointPlanning, { amount: corePlanningShort }));
			const coreAlt = `${y.fiscal_year}: ${corePartsText.join(", ")}`;
			coreAltPoints.push(coreAlt);
			coreSlots.push({
				year: y.fiscal_year,
				present: coreBest !== null,
				href: row.href,
				actualExpenses: y.core_actual_eur,
				actualShort: coreActualShort,
				plannedExpenses: y.core_planned_eur,
				plannedShort: corePlannedShort,
				planningExpenses: y.core_planning_eur,
				planningShort: corePlanningShort,
				hasHeldBack: false,
				heldBackText: null,
				markAlt: coreAlt,
			});
		}
	}

	const yTicks = buildEuroBarYTicks(slots, locale);
	const corePartLabels =
		hasCoreSeries && topic.core_series
			? topic.core_series.parts
					.map((ref) => formatTopicPartRefLabel(ref, locale))
					.sort((a, b) => a.localeCompare(b, "de-DE"))
			: [];
	const coreSeries: TopicCoreSeries | null =
		hasCompositionChange && hasCoreSeries
			? {
					partLabels: corePartLabels,
					partCount: corePartLabels.length,
					slots: coreSlots,
					yTicks: buildEuroBarYTicks(coreSlots, locale),
					chartAltSentence: `${fill(tp.coreChartAltPrefix, { topicName, parts: corePartLabels.join(", ") })} ${coreAltPoints.join("; ")}.`,
				}
			: null;
	const coreUnavailableNote = hasCompositionChange && !hasCoreSeries ? tp.coreUnavailableNote : null;

	const actualCourseYears = courseYears.filter((y) => !y.is_missing && y.actual_eur !== null);
	const hasAnyProvisionalActual = actualCourseYears.some((y) => y.figure_kind !== "annual_accounts");
	const hasAnyConfirmedActual = actualCourseYears.some((y) => y.figure_kind === "annual_accounts");
	const actualLegendLabel =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? t.chartTextures.actualMixed
			: hasAnyProvisionalActual
				? t.chartTextures.provisional
				: t.chartTextures.actual;
	const actualColHeader =
		hasAnyProvisionalActual && hasAnyConfirmedActual
			? ov.tableColActualMixed
			: hasAnyProvisionalActual
				? ov.tableColProvisional
				: ov.tableColActual;
	const pickActualCsv = (actual: string, provisional: string, mixed: string): string =>
		hasAnyProvisionalActual && hasAnyConfirmedActual ? mixed : hasAnyProvisionalActual ? provisional : actual;

	const csvHeader = [
		ov.csvColYear,
		isInterest
			? pickActualCsv(
					tp.yearsCsvColInterestPaidActual,
					tp.yearsCsvColInterestPaidProvisional,
					tp.yearsCsvColInterestPaidMixed,
				)
			: isIncome
				? pickActualCsv(tp.yearsCsvColIncomeActual, tp.yearsCsvColIncomeProvisional, tp.yearsCsvColIncomeMixed)
				: pickActualCsv(ov.csvColActual, ov.csvColProvisional, ov.csvColActualMixed),
		...(showOwnIncomeAndSubsidy
			? [
					pickActualCsv(
						tp.yearsCsvColOwnIncomeActual,
						tp.yearsCsvColOwnIncomeProvisional,
						tp.yearsCsvColOwnIncomeMixed,
					),
					pickActualCsv(tp.yearsCsvColSubsidyActual, tp.yearsCsvColSubsidyProvisional, tp.yearsCsvColSubsidyMixed),
				]
			: []),
		...(showInterestBreakdown
			? [
					pickActualCsv(
						tp.yearsCsvColInterestIncomeActual,
						tp.yearsCsvColInterestIncomeProvisional,
						tp.yearsCsvColInterestIncomeMixed,
					),
					pickActualCsv(
						tp.yearsCsvColInterestNetActual,
						tp.yearsCsvColInterestNetProvisional,
						tp.yearsCsvColInterestNetMixed,
					),
				]
			: []),
		isInterest ? tp.yearsCsvColInterestPaidPlanned : isIncome ? tp.yearsCsvColIncomePlanned : ov.csvColPlanned,
		...(showOwnIncomeAndSubsidy ? [tp.yearsCsvColOwnIncomePlanned, tp.yearsCsvColSubsidyPlanned] : []),
		...(showInterestBreakdown ? [tp.yearsCsvColInterestIncomePlanned, tp.yearsCsvColInterestNetPlanned] : []),
		...(hasAnyPlanning
			? [
					isInterest
						? tp.yearsCsvColInterestPaidPlanning
						: isIncome
							? tp.yearsCsvColIncomePlanning
							: t.trend.csvColPlanning,
					...(showOwnIncomeAndSubsidy ? [tp.yearsCsvColOwnIncomePlanning, tp.yearsCsvColSubsidyPlanning] : []),
					...(showInterestBreakdown ? [tp.yearsCsvColInterestIncomePlanning, tp.yearsCsvColInterestNetPlanning] : []),
				]
			: []),
		...(coreSeries
			? [
					pickActualCsv(tp.yearsCsvColCoreActual, tp.yearsCsvColCoreProvisional, tp.yearsCsvColCoreMixed),
					tp.yearsCsvColCorePlanned,
					...(hasAnyPlanning ? [tp.yearsCsvColCorePlanning] : []),
				]
			: []),
		...(!isInterest ? [tp.yearsCsvColParts] : []),
		...(hasCompositionChange || missingYearNotes.length > 0 ? [tp.yearsCsvColComposition] : []),
	];
	const csvLines = [
		csvHeader.map(csvCell).join(","),
		...rows.map((row) =>
			[
				row.year,
				row.actualAmount,
				...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.actualIncome, row.actualSubsidy] : []),
				row.plannedAmount,
				...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.plannedIncome, row.plannedSubsidy] : []),
				...(hasAnyPlanning
					? [
							row.planningAmount,
							...(showOwnIncomeAndSubsidy || showInterestBreakdown ? [row.planningIncome, row.planningSubsidy] : []),
						]
					: []),
				...(coreSeries
					? [row.coreActualAmount, row.corePlannedAmount, ...(hasAnyPlanning ? [row.corePlanningAmount] : [])]
					: []),
				...(!isInterest ? [row.isMissing ? "" : row.partCount] : []),
				...(hasCompositionChange || missingYearNotes.length > 0
					? [row.isMissing ? (row.missingReason ?? "") : (row.compositionDiffText ?? row.sourceNote ?? "")]
					: []),
			]
				.map(csvCell)
				.join(","),
		),
	];
	const csv = `\uFEFF${csvLines.join("\r\n")}\r\n`;

	const altPrefix = isInterest
		? tp.yearsChartAltPrefixInterest
		: isIncome
			? tp.yearsChartAltPrefixIncome
			: tp.yearsChartAltPrefix;

	return {
		show,
		measure,
		showOwnIncomeAndSubsidy,
		hasNegativeSubsidy,
		showInterestBreakdown,
		colorSlot,
		slots,
		yTicks,
		rows,
		hasAnyPlanning,
		hasAnyProvisionalActual,
		actualLegendLabel,
		actualColHeader,
		hasPartCountVariation,
		hasCompositionChange,
		compositionChanges,
		missingYearNotes,
		coreSeries,
		coreUnavailableNote,
		chartAltSentence: `${fill(altPrefix, { topicName })} ${altPoints.join("; ")}.`,
		csvHref: tableCsvDataHref(csv),
		csvFileName: topicYearsCsvFileName(locale, topic.id),
	};
}

export interface TopicBacklink {
	topicId: string;
	topicName: string;
	href: string;
	prefix: string;
	reason: string;
	/** The reason in pieces: names printed in the plan keep `lang="de"` on English pages. */
	reasonRuns: readonly RingAnswerRun[];
}

/**
 * Find every curated topic for `fiscalYear` that covers a task node or budget
 * unit, reading memberships (`covered_node_ids`, `leaf_unit_slugs`, `parts`),
 * structured `building_for` relations, and basis-matched totals (`planned_eur`
 * vs `actual_eur`) solely from `getTopics`. Never sums or invents figures on
 * the client, never derives membership outside `getTopics`, and never compares
 * printed labels.
 */
export function findTopicBacklinks(params: {
	topics: readonly Topic[];
	fiscalYear: number;
	locale: Locale;
	/** True when the current page shows actual results; false on planned views (including `/plan/`). */
	isActual: boolean;
	pageExpenses: number | null;
	pageIncome: number | null;
	taskNodeId?: string | null;
	unitSlug?: string | null;
	unitTaskNodeId?: string | null;
	taskIndex?: LensIndex | null;
}): TopicBacklink[] {
	const {
		topics,
		fiscalYear,
		locale,
		isActual,
		pageExpenses,
		pageIncome,
		taskNodeId,
		unitSlug,
		unitTaskNodeId,
		taskIndex,
	} = params;
	const tp = copy[locale].topics;

	const selfNodeIds = new Set<string>();
	if (taskNodeId) selfNodeIds.add(taskNodeId);
	if (unitTaskNodeId) selfNodeIds.add(unitTaskNodeId);

	const isPartInsideCurrentNode = (part: TopicPart): boolean => {
		if (selfNodeIds.has(part.id)) return true;
		if (unitSlug && part.unit_slug === unitSlug) return true;
		if (taskNodeId && taskIndex?.byId.has(part.id)) {
			return getTrail(taskIndex, part.id).some((step) => step.id === taskNodeId);
		}
		if (unitTaskNodeId && taskIndex?.byId.has(part.id)) {
			return getTrail(taskIndex, part.id).some((step) => step.id === unitTaskNodeId);
		}
		return false;
	};

	// A part above the current page: the page is one piece of it, not something beside it.
	const pageNodeId = taskNodeId ?? unitTaskNodeId;
	const ancestorIds = new Set(
		pageNodeId && taskIndex?.byId.has(pageNodeId)
			? getTrail(taskIndex, pageNodeId)
					.map((step) => step.id)
					.filter((id) => id !== pageNodeId)
			: [],
	);
	const dataLang = locale === "de" ? undefined : "de";

	/** Say why the topic's amount is another than the page's; "(amount)" alone where it is the same. */
	const buildReason = (
		topic: Topic,
		yearData: TopicYear,
		amount: string | null,
		comparableAmount: number | null,
	): RingAnswerSentence => {
		if (topic.measure === "interest") {
			return amount
				? buildRuns(tp.backlinkInterestWholeBudget, { amount })
				: buildRuns(tp.backlinkInterestWholeBudgetNoAmount, {});
		}
		if (isTopicItemsMode(topic)) {
			return amount ? buildRuns(tp.backlinkItemsOnly, { amount }) : buildRuns(tp.backlinkItemsOnlyNoAmount, {});
		}
		if (amount === null) return { text: "", runs: [] };

		const pageAmount = topic.measure === "income" ? pageIncome : pageExpenses;
		if (pageAmount !== null && comparableAmount === pageAmount) return buildRuns(tp.backlinkSameAmount, { amount });

		// A part above the page with the page's own amount holds nothing else: it stands for the page itself.
		const larger = yearData.parts.find(
			(part) => ancestorIds.has(part.id) && topicPartMeasureValue(part, topic.measure) !== pageAmount,
		);
		const others = yearData.parts.filter((part) => !ancestorIds.has(part.id) && !isPartInsideCurrentNode(part));
		const onlyBuildings = others.length > 0 && others.every((part) => Boolean(part.building_for));
		const withParts = (template: string, names: readonly { text: string; lang?: string; printed?: boolean }[]) =>
			buildRuns(
				template.replace(
					"{parts}",
					names
						.map((name, idx) => (name.printed ? tp.backlinkPartName.replace("{part}", `{part${idx}}`) : `{part${idx}}`))
						.join(tp.backlinkJoinAnd),
				),
				{ amount, ...Object.fromEntries(names.map((name, idx) => [`part${idx}`, name.text])) },
				Object.fromEntries(names.map((name, idx) => [`part${idx}`, name.lang])),
			);
		const printed = (part: TopicPart) => ({
			text: normalizePrintedLabel(part.label),
			lang: dataLang,
			printed: true,
		});

		if (larger) {
			const names: { text: string; lang?: string; printed?: boolean }[] = [printed(larger)];
			if (onlyBuildings) names.push({ text: tp.backlinkCoversBuildings });
			else if (others.length === 1) names.push(printed(others[0]));
			else if (others.length > 1) names.push({ text: tp.backlinkCoversMore });
			return withParts(tp.backlinkCovers, names);
		}
		if (onlyBuildings) return buildRuns(tp.backlinkWithBuildings, { amount });
		if (others.length === 1 || others.length === 2) return withParts(tp.backlinkWithParts, others.map(printed));
		return yearData.parts.length > 1
			? buildRuns(tp.backlinkWithPartCount, { count: yearData.parts.length, amount })
			: buildRuns(tp.backlinkTopicTotal, { amount });
	};

	const results: TopicBacklink[] = [];
	for (const topic of topics) {
		const yearData = findTopicYear(topic, fiscalYear);
		if (!yearData || !yearData.has_page || yearData.parts.length === 0) continue;

		const matchesTaskNode = Boolean(taskNodeId && yearData.covered_node_ids.includes(taskNodeId));
		const matchesUnit = Boolean(
			unitSlug &&
				(yearData.leaf_unit_slugs.includes(unitSlug) ||
					yearData.parts.some((p) => p.unit_slug === unitSlug) ||
					(unitTaskNodeId && yearData.covered_node_ids.includes(unitTaskNodeId))),
		);
		if (!matchesTaskNode && !matchesUnit) continue;

		let topicAmount: number | null;
		let otherBasisKind: "actual" | "plan" | null = null;
		if (!isActual) {
			if (yearData.planned_eur !== null) {
				topicAmount = yearData.planned_eur;
			} else if (yearData.actual_eur !== null) {
				topicAmount = yearData.actual_eur;
				otherBasisKind = "actual";
			} else {
				topicAmount = yearData.amount_eur;
			}
		} else if (yearData.actual_eur !== null) {
			topicAmount = yearData.actual_eur;
		} else if (yearData.planned_eur !== null) {
			topicAmount = yearData.planned_eur;
			otherBasisKind = "plan";
		} else {
			topicAmount = yearData.amount_eur;
		}

		const amountValue = topicAmount !== null ? formatEuroShort(topicAmount, locale) : null;
		// A topic without a figure on the page's basis names the basis its amount has, whatever else the reason says.
		const amount =
			amountValue !== null && otherBasisKind !== null
				? fill(otherBasisKind === "actual" ? tp.backlinkAmountActual : tp.backlinkAmountPlanned, {
						amount: amountValue,
					})
				: amountValue;
		const reason = buildReason(topic, yearData, amount, otherBasisKind === null ? topicAmount : null);

		results.push({
			topicId: topic.id,
			topicName: topicDisplayName(topic, locale),
			href: topicRoute(locale, fiscalYear, topic.id),
			prefix: tp.backlinkPrefix,
			reason: reason.text,
			reasonRuns: reason.runs,
		});
	}

	return results;
}

export interface TopicPlanActualRow {
	label: string;
	plannedShort: string | null;
	plannedExact: string | null;
	actualShort: string | null;
	actualExact: string | null;
}

export interface PreparedTopicPlanActual {
	heading: string;
	caption: string;
	regionLabel: string;
	colItem: string;
	colPlanned: string;
	colActual: string;
	rows: TopicPlanActualRow[];
}

/**
 * Prepare the side-by-side plan and result comparison table for a topic year
 * whenever `getTopics` carries both `planned_eur` and `actual_eur` for that
 * year. Never computes a difference on the client and never guesses whether
 * `actual_eur` is final or provisional (TopicYear carries no source-kind flag).
 */
export function prepareTopicPlanActual(params: {
	topic: Topic;
	yearData: TopicYear;
	fiscalYear: number;
	locale: Locale;
}): PreparedTopicPlanActual | null {
	const { topic, yearData, fiscalYear, locale } = params;
	if (yearData.planned_eur === null || yearData.actual_eur === null) return null;

	const tp = copy[locale].topics;
	const topicName = topicDisplayName(topic, locale);
	const isInterest = topic.measure === "interest";
	const isIncome = topic.measure === "income";
	const showOwnIncomeAndSubsidy = topic.measure === "expenses" && !isTopicItemsMode(topic);

	const fmtCell = (val: number | null, signed: boolean): { short: string | null; exact: string | null } => {
		if (val === null) return { short: null, exact: null };
		if (signed) {
			return {
				short: formatSignedChange(val, locale),
				exact: formatSignedChangeExact(val, locale),
			};
		}
		return {
			short: formatEuroShort(val, locale),
			exact: formatEuroExact(val, locale),
		};
	};

	const makeRow = (
		label: string,
		planned: number | null,
		actual: number | null,
		signed = false,
	): TopicPlanActualRow => {
		const p = fmtCell(planned, signed);
		const a = fmtCell(actual, signed);
		return {
			label,
			plannedShort: p.short,
			plannedExact: p.exact,
			actualShort: a.short,
			actualExact: a.exact,
		};
	};

	const rows: TopicPlanActualRow[] = [];
	if (isInterest) {
		rows.push(makeRow(tp.planActualRowInterestPaid, yearData.planned_eur, yearData.actual_eur, false));
		if (yearData.planned_interest_income_eur !== null || yearData.actual_interest_income_eur !== null) {
			rows.push(
				makeRow(
					tp.planActualRowInterestIncome,
					yearData.planned_interest_income_eur,
					yearData.actual_interest_income_eur,
					false,
				),
			);
		}
		if (yearData.planned_net_interest_eur !== null || yearData.actual_net_interest_eur !== null) {
			rows.push(
				makeRow(tp.planActualRowInterestNet, yearData.planned_net_interest_eur, yearData.actual_net_interest_eur, true),
			);
		}
	} else if (showOwnIncomeAndSubsidy) {
		rows.push(makeRow(tp.planActualRowExpenses, yearData.planned_eur, yearData.actual_eur, false));
		if (yearData.planned_own_income_eur !== null || yearData.actual_own_income_eur !== null) {
			rows.push(
				makeRow(tp.planActualRowOwnIncome, yearData.planned_own_income_eur, yearData.actual_own_income_eur, false),
			);
		}
		if (yearData.planned_subsidy_eur !== null || yearData.actual_subsidy_eur !== null) {
			const hasNegative = (yearData.planned_subsidy_eur ?? 0) < 0 || (yearData.actual_subsidy_eur ?? 0) < 0;
			rows.push(
				makeRow(tp.planActualRowSubsidy, yearData.planned_subsidy_eur, yearData.actual_subsidy_eur, hasNegative),
			);
		}
	} else {
		rows.push(
			makeRow(
				isIncome ? tp.planActualRowIncome : tp.planActualRowExpenses,
				yearData.planned_eur,
				yearData.actual_eur,
				false,
			),
		);
	}

	return {
		heading: fill(tp.planActualHeading, { year: fiscalYear }),
		caption: fill(tp.planActualCaption, { year: fiscalYear, topicName }),
		regionLabel: fill(tp.planActualRegionLabel, { year: fiscalYear, topicName }),
		colItem: tp.planActualColItem,
		colPlanned: fill(tp.planActualColPlanned, { year: fiscalYear }),
		colActual: fill(tp.planActualColActual, { year: fiscalYear }),
		rows,
	};
}
