// Pure helpers for the /ki-fragen/ and /en/ask-ai/ pages:
// builds the prepared main prompt and focused per-question prompts from
// `src/copy/` and enforces the 1,500-character limit.

import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { BriefTopicId } from "../i18n/routes.ts";

/** Hard character limit for the prepared resident prompt in every language. */
export const MAX_ASK_AI_PROMPT_CHARS = 1_500;

/** Maximum number of files an example question prompt names when no list splits. */
export const MAX_EXAMPLE_QUESTION_FILES = 2;

export interface AskAiFileRef {
	topic: BriefTopicId;
	path: string;
	promptLabel: string;
	areaCodes?: readonly string[];
	contentTags?: readonly string[];
	isIndex?: boolean;
}

function formatFileLines(files: readonly AskAiFileRef[], site: URL | undefined): string {
	return files
		.map((f) => {
			const url = site ? new URL(f.path, site).href : f.path;
			return `${f.promptLabel}: ${url}`;
		})
		.join("\n");
}

const GENERIC_LEADING_WORDS = new Set(["einzelne", "single", "all", "alle", "key", "wichtige"]);

function shortenSplitBase(rawBase: string): string {
	const withoutPart = rawBase.replace(/\s+(?:Teil|part)\s+\d+\s*$/i, "").trim();
	const words = withoutPart.split(/\s+/).filter(Boolean);
	if (words.length <= 1) return withoutPart;
	if (GENERIC_LEADING_WORDS.has(words[0].toLowerCase()) && words.length >= 2) {
		return words[1];
	}
	return words[0];
}

interface ParsedSplitLabel {
	file: AskAiFileRef;
	isSplit: boolean;
	shortBase: string;
	hints: string[];
	idx: number;
	total: number;
	droppedAny: boolean;
}

function parseSplitLabels(files: readonly AskAiFileRef[]): ParsedSplitLabel[] {
	const counts = new Map<BriefTopicId, number>();
	for (const f of files) {
		counts.set(f.topic, (counts.get(f.topic) ?? 0) + 1);
	}
	const seen = new Map<BriefTopicId, number>();
	return files.map((f) => {
		const total = counts.get(f.topic) ?? 1;
		if (total <= 1) {
			return { file: f, isSplit: false, shortBase: f.promptLabel, hints: [], idx: 1, total: 1, droppedAny: false };
		}
		const idx = (seen.get(f.topic) ?? 0) + 1;
		seen.set(f.topic, idx);
		const parenMatch = f.promptLabel.match(/^(.*?)\s*\(([^()]+)\)\s*$/);
		if (parenMatch) {
			const shortBase = shortenSplitBase(parenMatch[1].trim()) || parenMatch[1].trim();
			const hints = parenMatch[2]
				.split(",")
				.map((part) => part.trim())
				.filter(Boolean);
			return { file: f, isSplit: true, shortBase, hints, idx, total, droppedAny: false };
		}
		const shortBase = shortenSplitBase(f.promptLabel) || f.promptLabel;
		return { file: f, isSplit: true, shortBase, hints: [], idx, total, droppedAny: false };
	});
}

function renderParsedSplitLabels(parsed: readonly ParsedSplitLabel[]): AskAiFileRef[] {
	return parsed.map((p) => {
		if (!p.isSplit) return p.file;
		if (p.hints.length > 0) {
			const detail = p.droppedAny ? `${p.hints.join(", ")}, …` : p.hints.join(", ");
			return { ...p.file, promptLabel: `${p.shortBase} (${detail})` };
		}
		return { ...p.file, promptLabel: `${p.shortBase} ${p.idx}/${p.total}` };
	});
}

/**
 * Progressively compact split file labels so the rendered prompt stays within
 * `MAX_ASK_AI_PROMPT_CHARS` without ever cutting inside an area or compound word
 * (Review 2 L2): first shortens verbose base prefixes while keeping every whole
 * hint intact, then drops whole trailing hints one at a time from the longest
 * split label until the prompt fits.
 */
function fitPromptWithWholeHints(
	files: readonly AskAiFileRef[],
	renderPrompt: (list: readonly AskAiFileRef[]) => string,
	maxChars = MAX_ASK_AI_PROMPT_CHARS,
): { prompt: string; fits: boolean } {
	const parsed = parseSplitLabels(files);
	let current = renderPrompt(renderParsedSplitLabels(parsed));
	if (current.length <= maxChars) return { prompt: current, fits: true };

	while (true) {
		let longestIdx = -1;
		let longestDetailLen = 0;
		for (let i = 0; i < parsed.length; i += 1) {
			const p = parsed[i];
			if (!p.isSplit || p.hints.length === 0) continue;
			const len = p.hints.join(", ").length;
			if (len > longestDetailLen) {
				longestDetailLen = len;
				longestIdx = i;
			}
		}
		if (longestIdx === -1) break;
		// Drop the last whole hint (never cutting inside a compound like "Ver-" or "Natur-").
		parsed[longestIdx].hints.pop();
		parsed[longestIdx].droppedAny = true;
		current = renderPrompt(renderParsedSplitLabels(parsed));
		if (current.length <= maxChars) return { prompt: current, fits: true };
	}

	return { prompt: current, fits: current.length <= maxChars };
}

function collapseOneSplitTopic(
	current: readonly AskAiFileRef[],
	indexByTopic: ReadonlyMap<BriefTopicId, AskAiFileRef>,
): AskAiFileRef[] | null {
	const counts = new Map<BriefTopicId, number>();
	for (const f of current) {
		counts.set(f.topic, (counts.get(f.topic) ?? 0) + 1);
	}
	let bestTopic: BriefTopicId | null = null;
	let bestCount = 1;
	for (const [topic, count] of counts) {
		if (count <= 1 || !indexByTopic.has(topic)) continue;
		const better = count > bestCount || (count === bestCount && bestTopic === "overview" && topic !== "overview");
		if (better) {
			bestTopic = topic;
			bestCount = count;
		}
	}
	if (!bestTopic) return null;
	const indexFile = indexByTopic.get(bestTopic);
	if (!indexFile) return null;
	const next: AskAiFileRef[] = [];
	let inserted = false;
	for (const f of current) {
		if (f.topic === bestTopic) {
			if (!inserted) {
				next.push(indexFile);
				inserted = true;
			}
		} else {
			next.push(f);
		}
	}
	return next;
}

/** Build the prepared main prompt listing all brief addresses and verify it stays within 1,500 characters. */
export function buildAskAiPrompt(
	locale: Locale,
	municipality: string,
	site: URL | undefined,
	files: readonly AskAiFileRef[],
): string {
	const renderPrompt = (list: readonly AskAiFileRef[]) =>
		fill(copy[locale].askAi.prompt, { municipality, fileList: formatFileLines(list, site) });

	const dataFiles = files.filter((f) => !f.isIndex);
	const initial = renderPrompt(dataFiles);
	if (initial.length <= MAX_ASK_AI_PROMPT_CHARS) return initial;

	// Step 1 (hh-ui-notices L4 / Review 2 L2): shorten verbose base prefixes and drop
	// whole trailing hints if needed (never cutting inside compounds like "Ver-").
	const step1 = fitPromptWithWholeHints(dataFiles, renderPrompt);
	if (step1.fits) return step1.prompt;

	// Step 2: when multiple topics split simultaneously, collapse split topics with a base index file
	// one at a time (largest split first) to their index URL, which links every numbered chunk.
	const indexByTopic = new Map<BriefTopicId, AskAiFileRef>();
	for (const f of files) {
		if (f.isIndex) indexByTopic.set(f.topic, f);
	}
	let working: readonly AskAiFileRef[] = dataFiles;
	let shortest = step1.prompt;
	while (true) {
		const next = collapseOneSplitTopic(working, indexByTopic);
		if (!next) break;
		working = next;
		const withFull = renderPrompt(working);
		if (withFull.length <= MAX_ASK_AI_PROMPT_CHARS) return withFull;
		if (withFull.length < shortest.length) shortest = withFull;
		const withCompact = fitPromptWithWholeHints(working, renderPrompt);
		if (withCompact.fits) return withCompact.prompt;
		if (withCompact.prompt.length < shortest.length) shortest = withCompact.prompt;
	}

	throw new Error(
		`Ask-AI prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${shortest.length} characters.`,
	);
}

function rankMatchingChunks(
	matches: readonly AskAiFileRef[],
	preferred: readonly string[] | undefined,
	getKeys: (file: AskAiFileRef) => readonly string[] | undefined,
): AskAiFileRef[] {
	const pref = preferred ?? [];
	if (pref.length === 0) return [];
	return matches
		.map((file, idx) => {
			const keys = new Set(getKeys(file) ?? []);
			let hits = 0;
			let firstPref = Number.POSITIVE_INFINITY;
			for (let i = 0; i < pref.length; i += 1) {
				if (keys.has(pref[i])) {
					hits += 1;
					if (firstPref === Number.POSITIVE_INFINITY) firstPref = i;
				}
			}
			return { file, hits, firstPref, idx };
		})
		.filter((entry) => entry.hits > 0)
		.sort((a, b) => b.hits - a.hits || a.firstPref - b.firstPref || a.idx - b.idx)
		.map((entry) => entry.file);
}

/**
 * Select the chunks of one brief topic that hold the figures answering an example
 * question (Review 2 M3): picks every chunk matching `preferredContentTags` or
 * `preferredAreaCodes`; when chunks carry no matching metadata (or the question
 * spans the whole topic), returns ALL chunks so no question ever points solely
 * at a chunk lacking its answer.
 */
function selectTopicFiles(
	matches: readonly AskAiFileRef[],
	preferredAreaCodes: readonly string[] | undefined,
	preferredContentTags: readonly string[] | undefined,
): AskAiFileRef[] {
	if (matches.length <= 1) return [...matches];

	const byTag = rankMatchingChunks(matches, preferredContentTags, (f) => f.contentTags);
	if (byTag.length > 0) return byTag;

	const byArea = rankMatchingChunks(matches, preferredAreaCodes, (f) => f.areaCodes);
	if (byArea.length > 0) return byArea;

	return [...matches];
}

/**
 * Build the focused prompt copied by an example question button: names the
 * files matching `topicIds` (every chunk carrying the answer figures when a
 * brief splits, falling back to all chunks of that list if metadata cannot
 * narrow it down), followed by the question itself.
 */
export function buildExampleQuestionPrompt(
	locale: Locale,
	municipality: string,
	site: URL | undefined,
	allFiles: readonly AskAiFileRef[],
	topicIds: readonly BriefTopicId[],
	questionText: string,
	preferredAreaCodes?: readonly string[],
	preferredContentTags?: readonly string[],
): string {
	const dataFiles = allFiles.filter((f) => !f.isIndex);
	const selected: AskAiFileRef[] = [];
	const seenPaths = new Set<string>();
	for (const topicId of topicIds) {
		const matches = dataFiles.filter((f) => f.topic === topicId);
		const picked = selectTopicFiles(matches, preferredAreaCodes, preferredContentTags);
		for (const file of picked) {
			if (!seenPaths.has(file.path)) {
				seenPaths.add(file.path);
				selected.push(file);
			}
		}
	}
	if (selected.length === 0) {
		throw new Error(`Example question topics [${topicIds.join(", ")}] selected 0 files.`);
	}

	const ai = copy[locale].askAi;
	const renderBase = (list: readonly AskAiFileRef[]) => {
		const template = list.length === 1 ? ai.questionPromptSingle : ai.questionPromptMulti;
		return fill(template, { municipality, fileList: formatFileLines(list, site) });
	};

	let base = renderBase(selected);
	if (base.length > MAX_ASK_AI_PROMPT_CHARS) {
		const compact = fitPromptWithWholeHints(selected, renderBase);
		base = compact.prompt;
	}
	if (base.length > MAX_ASK_AI_PROMPT_CHARS) {
		const indexByTopic = new Map<BriefTopicId, AskAiFileRef>();
		for (const f of allFiles) {
			if (f.isIndex) indexByTopic.set(f.topic, f);
		}
		let working: readonly AskAiFileRef[] = selected;
		while (base.length > MAX_ASK_AI_PROMPT_CHARS) {
			const next = collapseOneSplitTopic(working, indexByTopic);
			if (!next) break;
			working = next;
			const full = renderBase(working);
			if (full.length <= MAX_ASK_AI_PROMPT_CHARS) {
				base = full;
				break;
			}
			const compact = fitPromptWithWholeHints(working, renderBase);
			base = compact.prompt;
		}
	}

	if (base.length > MAX_ASK_AI_PROMPT_CHARS) {
		throw new Error(
			`Ask-AI question prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${base.length} characters.`,
		);
	}
	return `${base}\n${questionText}`;
}
