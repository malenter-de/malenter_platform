// Pure helpers for /ki-fragen/ and /en/ask-ai/:
// builds the prepared main prompt (<= 1,500 characters) and three plain-word
// example questions answered by at most 1–2 focused brief files each, with
// zero arithmetic and zero hardcoded municipality, year, party or kind.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { Catalogue, Council, PlaceList } from "./api/client.ts";
import type { BriefFile } from "./brief-format.ts";
import { type BriefTopicId, publishedElectionKinds } from "./routes.ts";

/** Hard character limit for the prepared resident prompt in every language. */
export const MAX_ASK_AI_PROMPT_CHARS = 1_500;

export interface AskAiExampleQuestion {
	readonly id: string;
	readonly text: string;
	readonly copyText: string;
	readonly topics: readonly BriefTopicId[];
}

function formatFileLines(files: readonly BriefFile[], site: URL | string | undefined): string {
	return files
		.map((f) => {
			const url = site ? new URL(f.path, site).href : f.path;
			return `${f.promptLabel}: ${url}`;
		})
		.join("\n");
}

function countByTopic(files: readonly BriefFile[]): Map<BriefTopicId, BriefFile[]> {
	const grouped = new Map<BriefTopicId, BriefFile[]>();
	for (const f of files) {
		const list = grouped.get(f.topic) ?? [];
		list.push(f);
		grouped.set(f.topic, list);
	}
	return grouped;
}

function collapseOneSplitTopic(
	current: readonly BriefFile[],
	indexByTopic: ReadonlyMap<BriefTopicId, BriefFile>,
): BriefFile[] | null {
	const grouped = countByTopic(current);
	let chosen: BriefTopicId | null = null;
	let maxLen = 1;
	for (const [topic, items] of grouped.entries()) {
		if (items.length <= 1 || !indexByTopic.has(topic)) continue;
		if (items.length > maxLen || (items.length === maxLen && chosen === "overview" && topic !== "overview")) {
			chosen = topic;
			maxLen = items.length;
		}
	}
	const replacement = chosen ? indexByTopic.get(chosen) : undefined;
	if (!chosen || !replacement) return null;

	const reduced: BriefFile[] = [];
	let placed = false;
	for (const item of current) {
		if (item.topic !== chosen) {
			reduced.push(item);
		} else if (!placed) {
			reduced.push(replacement);
			placed = true;
		}
	}
	return reduced;
}

function shortenSplitLabels(files: readonly BriefFile[]): BriefFile[] {
	const grouped = countByTopic(files);
	const seen = new Map<BriefTopicId, number[]>();
	return files.map((f) => {
		const group = grouped.get(f.topic);
		if (!group || group.length <= 1) return f;
		const counter = seen.get(f.topic) ?? [];
		const idx = counter.push(0);
		seen.set(f.topic, counter);
		const paren = f.promptLabel.match(/^(.*?)\s*\(([^()]+)\)\s*$/);
		if (paren) {
			const parts = paren[2]
				.split(",")
				.map((s) => s.trim())
				.filter(Boolean);
			if (parts.length > 2) {
				return { ...f, promptLabel: `${paren[1].trim()} (${parts[0]}, …)` };
			}
			return { ...f, promptLabel: `${paren[1].trim()} (${parts.join(", ")})` };
		}
		return { ...f, promptLabel: `${f.promptLabel} ${idx}/${group.length}` };
	});
}

function fitPromptToLimit(
	selected: readonly BriefFile[],
	allFiles: readonly BriefFile[],
	render: (list: readonly BriefFile[]) => string,
	locale: Locale,
	kindLabel: string,
): string {
	const initial = render(selected);
	if (initial.length <= MAX_ASK_AI_PROMPT_CHARS) return initial;

	const compact = render(shortenSplitLabels(selected));
	if (compact.length <= MAX_ASK_AI_PROMPT_CHARS) return compact;

	const indexByTopic = new Map<BriefTopicId, BriefFile>();
	for (const f of allFiles) {
		if (f.isIndex && !indexByTopic.has(f.topic)) indexByTopic.set(f.topic, f);
	}

	let working: readonly BriefFile[] = selected;
	let shortest = compact.length < initial.length ? compact : initial;
	while (true) {
		const next = collapseOneSplitTopic(working, indexByTopic);
		if (!next) break;
		working = next;
		const full = render(working);
		if (full.length <= MAX_ASK_AI_PROMPT_CHARS) return full;
		if (full.length < shortest.length) shortest = full;
		const shrunk = render(shortenSplitLabels(working));
		if (shrunk.length <= MAX_ASK_AI_PROMPT_CHARS) return shrunk;
		if (shrunk.length < shortest.length) shortest = shrunk;
	}

	// Final fallback when a release has very many distinct kinds: keep overview (it links every file).
	const overviewOnly = working.filter((f) => f.topic === "overview");
	if (overviewOnly.length > 0 && overviewOnly.length < working.length) {
		const fallback = render(overviewOnly);
		if (fallback.length <= MAX_ASK_AI_PROMPT_CHARS) return fallback;
	}

	throw new Error(
		`Ask-AI ${kindLabel} (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${shortest.length} characters.`,
	);
}

/** Pick at most two focused brief files covering every requested key (falling back to the topic index when > 2 parts). */
function selectFocusedFiles(
	allFiles: readonly BriefFile[],
	topicId: BriefTopicId,
	targetKeys?: readonly string[],
): BriefFile[] {
	const pool = allFiles.filter((f) => !f.isIndex && f.topic === topicId);
	if (pool.length === 0) return [];
	const topicIndex = allFiles.find((f) => f.isIndex && f.topic === topicId) ?? null;

	if (targetKeys && targetKeys.length > 0) {
		const matched: BriefFile[] = [];
		const seen = new Set<string>();
		for (const f of pool) {
			if (targetKeys.some((k) => f.itemKeys?.includes(k)) && !seen.has(f.path)) {
				seen.add(f.path);
				matched.push(f);
			}
		}
		if (matched.length > 0) {
			if (matched.length <= 2) return matched;
			return topicIndex ? [topicIndex] : matched.slice(0, 2);
		}
	}
	if (pool.length > 2 && topicIndex) return [topicIndex];
	return pool.slice(0, 2);
}

/** Build the prepared main prompt listing the release's brief addresses (<= 1,500 chars). */
export function buildAskAiPrompt(
	locale: Locale,
	municipality: string,
	site: URL | string | undefined,
	files: readonly BriefFile[],
): string {
	const dataFiles = files.filter((f) => !f.isIndex);
	const render = (list: readonly BriefFile[]) =>
		fill(copy[locale].askAi.prompt, { municipality, fileList: formatFileLines(list, site) });
	return fitPromptToLimit(dataFiles, files, render, locale, "prompt");
}

/** Build the focused copy prompt for one example question naming only the matching 1–2 brief files. */
function buildFocusedQuestionPrompt(params: {
	readonly locale: Locale;
	readonly municipality: string;
	readonly site: URL | string | undefined;
	readonly allFiles: readonly BriefFile[];
	readonly selected: readonly BriefFile[];
	readonly questionText: string;
}): string {
	const { locale, municipality, site, allFiles, selected, questionText } = params;
	if (selected.length === 0) {
		throw new Error(`Example question "${questionText}" selected 0 brief files.`);
	}
	const ai = copy[locale].askAi;
	const renderBase = (list: readonly BriefFile[]) => {
		const tpl = list.length === 1 ? ai.questionPromptSingle : ai.questionPromptMulti;
		return fill(tpl, { municipality, fileList: formatFileLines(list, site) });
	};
	const base = fitPromptToLimit(selected, allFiles, renderBase, locale, "question prompt");
	return `${base}\n${questionText}`;
}

/**
 * Build three plain-word example questions guaranteed to be answered by the
 * release's actual brief files, each naming at most 1–2 focused brief files.
 */
export function buildAskAiExampleQuestions(params: {
	readonly locale: Locale;
	readonly site: URL | string | undefined;
	readonly catalogue: Catalogue;
	readonly placeList: PlaceList | null;
	readonly council: Council | null;
	readonly files: readonly BriefFile[];
}): readonly AskAiExampleQuestion[] {
	const { locale, site, catalogue, placeList, council, files } = params;
	const t = copy[locale];
	const ai = t.askAi;
	const municipality = catalogue.area.name;
	const publishedKinds = publishedElectionKinds(catalogue);
	const latestRef = catalogue.elections.find((e) => publishedKinds.includes(e.kind)) ?? null;
	const hasPlaces = Boolean(placeList && placeList.places.length > 0 && files.some((f) => f.topic === "places"));
	const hasCouncil = Boolean(council && files.some((f) => f.topic === "council"));

	const specs: {
		readonly id: string;
		readonly text: string;
		readonly topics: readonly BriefTopicId[];
		readonly selected: readonly BriefFile[];
	}[] = [];

	// Question 1: latest election result -> only the single kind part holding `latestRef.slug` (1 file)
	if (latestRef) {
		const kindTopic: BriefTopicId = `kind:${latestRef.kind}`;
		const chosen = selectFocusedFiles(files, kindTopic, [latestRef.slug]);
		const fallback = chosen.length > 0 ? chosen : selectFocusedFiles(files, "overview");
		specs.push({
			id: "ask-ai-q-1",
			text: fill(ai.exampleLatestKind, { municipality, kind: t.kinds[latestRef.kind] }),
			topics: [kindTopic],
			selected: fallback,
		});
	} else {
		specs.push({
			id: "ask-ai-q-1",
			text: fill(ai.exampleLatestGeneric, { municipality }),
			topics: ["overview"],
			selected: selectFocusedFiles(files, "overview"),
		});
	}

	// Question 2: named place -> only the single places part holding `samplePlace.slug` (1 file); else turnout
	if (hasPlaces && placeList) {
		const samplePlace = placeList.places[0];
		specs.push({
			id: "ask-ai-q-2",
			text: fill(ai.examplePlace, { place: samplePlace.name, municipality }),
			topics: ["places"],
			selected: selectFocusedFiles(files, "places", [samplePlace.slug]),
		});
	} else {
		specs.push({
			id: "ask-ai-q-2",
			text: fill(ai.exampleTurnout, { municipality }),
			topics: ["turnout"],
			selected: selectFocusedFiles(files, "turnout"),
		});
	}

	// Question 3: council -> seats + members part(s) (1–2 files); else turnout or terms
	if (hasCouncil) {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleCouncil, { municipality }),
			topics: ["council"],
			selected: selectFocusedFiles(files, "council", ["seats", "members"]),
		});
	} else if (hasPlaces) {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleTurnout, { municipality }),
			topics: ["turnout"],
			selected: selectFocusedFiles(files, "turnout"),
		});
	} else {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleTerms, { municipality }),
			topics: ["terms"],
			selected: selectFocusedFiles(files, "terms"),
		});
	}

	return specs.map((spec) => ({
		id: spec.id,
		text: spec.text,
		topics: spec.topics,
		copyText: buildFocusedQuestionPrompt({
			locale,
			municipality,
			site,
			allFiles: files,
			selected: spec.selected,
			questionText: spec.text,
		}),
	}));
}

export interface AskAiViewModel {
	readonly municipality: string;
	readonly promptText: string;
	readonly examples: readonly AskAiExampleQuestion[];
}

export function buildAskAiViewModel(input: Parameters<typeof buildAskAiExampleQuestions>[0]): AskAiViewModel {
	const municipality = input.catalogue.area.name;
	return {
		municipality,
		promptText: buildAskAiPrompt(input.locale, municipality, input.site, input.files),
		examples: buildAskAiExampleQuestions(input),
	};
}
