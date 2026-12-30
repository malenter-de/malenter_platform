// Pure helpers for /ki-fragen/ and /en/ask-ai/:
// builds the prepared main prompt (<= 1,500 characters) and three plain-word
// example questions answered by the release's actual brief files, with zero
// arithmetic and zero hardcoded municipality, year, party or election kind.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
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
		if (f.isIndex) indexByTopic.set(f.topic, f);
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

	// Final fallback when a release has very many distinct kinds: keep overview + terms (overview links every file).
	const overviewOnly = working.filter((f) => f.topic === "overview");
	if (overviewOnly.length > 0 && overviewOnly.length < working.length) {
		const fallback = render(overviewOnly);
		if (fallback.length <= MAX_ASK_AI_PROMPT_CHARS) return fallback;
	}

	throw new Error(
		`Ask-AI ${kindLabel} (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${shortest.length} characters.`,
	);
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

/** Build the focused copy prompt for one example question naming only the matching brief file(s). */
export function buildExampleQuestionPrompt(
	locale: Locale,
	municipality: string,
	site: URL | string | undefined,
	allFiles: readonly BriefFile[],
	topicIds: readonly BriefTopicId[],
	questionText: string,
): string {
	const dataFiles = allFiles.filter((f) => !f.isIndex);
	const selected: BriefFile[] = [];
	const seenPaths = new Set<string>();
	for (const topicId of topicIds) {
		for (const f of dataFiles) {
			if (f.topic === topicId && !seenPaths.has(f.path)) {
				seenPaths.add(f.path);
				selected.push(f);
			}
		}
	}
	if (selected.length === 0) {
		throw new Error(`Example question topics [${topicIds.join(", ")}] selected 0 files.`);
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
 * release's actual brief files (adapting cleanly when places or council are absent).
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

	const specs: { readonly id: string; readonly text: string; readonly topics: readonly BriefTopicId[] }[] = [];

	// Question 1: latest election result (overview + latest kind brief when available)
	if (latestRef) {
		specs.push({
			id: "ask-ai-q-1",
			text: fill(ai.exampleLatestKind, { municipality, kind: t.kinds[latestRef.kind] }),
			topics: ["overview", `kind:${latestRef.kind}`],
		});
	} else {
		specs.push({
			id: "ask-ai-q-1",
			text: fill(ai.exampleLatestGeneric, { municipality }),
			topics: ["overview"],
		});
	}

	// Question 2: place comparison when places exist; else turnout over the years
	if (hasPlaces && placeList) {
		const samplePlace = placeList.places[0].name;
		specs.push({
			id: "ask-ai-q-2",
			text: fill(ai.examplePlace, { place: samplePlace, municipality }),
			topics: ["places"],
		});
	} else {
		specs.push({
			id: "ask-ai-q-2",
			text: fill(ai.exampleTurnout, { municipality }),
			topics: ["turnout"],
		});
	}

	// Question 3: council when present; else turnout (if Q2 was places) or terms (minimal instance)
	if (hasCouncil) {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleCouncil, { municipality }),
			topics: ["council"],
		});
	} else if (hasPlaces) {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleTurnout, { municipality }),
			topics: ["turnout"],
		});
	} else {
		specs.push({
			id: "ask-ai-q-3",
			text: fill(ai.exampleTerms, { municipality }),
			topics: ["terms"],
		});
	}

	return specs.map((spec) => ({
		...spec,
		copyText: buildExampleQuestionPrompt(locale, municipality, site, files, spec.topics, spec.text),
	}));
}
