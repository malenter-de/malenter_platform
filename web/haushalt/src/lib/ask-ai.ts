// Pure helpers for the /ki-fragen/ and /en/ask-ai/ pages:
// builds the prepared main prompt and focused per-question prompts from
// `src/copy/` and enforces the 1,500-character limit.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { BriefTopicId } from "../i18n/routes.ts";
import { fill } from "./text.ts";

/** Hard character limit for the prepared resident prompt in every language. */
export const MAX_ASK_AI_PROMPT_CHARS = 1_500;

/** Maximum number of files an example question prompt may name. */
export const MAX_EXAMPLE_QUESTION_FILES = 2;

export interface AskAiFileRef {
	topic: BriefTopicId;
	path: string;
	promptLabel: string;
	areaCodes?: readonly string[];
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

function shortenSplitDetails(rawDetails: string): string {
	return rawDetails
		.split(",")
		.map((part) => {
			const words = part.trim().split(/\s+/).filter(Boolean);
			if (words.length === 0) return "";
			return words[0];
		})
		.filter(Boolean)
		.join(", ");
}

function compactSplitPromptLabels(files: readonly AskAiFileRef[]): AskAiFileRef[] {
	const counts = new Map<BriefTopicId, number>();
	for (const f of files) {
		counts.set(f.topic, (counts.get(f.topic) ?? 0) + 1);
	}
	const seen = new Map<BriefTopicId, number>();
	return files.map((f) => {
		const total = counts.get(f.topic) ?? 1;
		if (total <= 1) return f;
		const idx = (seen.get(f.topic) ?? 0) + 1;
		seen.set(f.topic, idx);
		const parenMatch = f.promptLabel.match(/^(.*?)\s*\(([^()]+)\)\s*$/);
		if (parenMatch) {
			const shortBase = shortenSplitBase(parenMatch[1].trim());
			const shortDetails = shortenSplitDetails(parenMatch[2]);
			if (shortBase && shortDetails) {
				return { ...f, promptLabel: `${shortBase} (${shortDetails})` };
			}
		}
		const shortBase = shortenSplitBase(f.promptLabel);
		return { ...f, promptLabel: `${shortBase || f.promptLabel} ${idx}/${total}` };
	});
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

	// Step 1 (hh-ui-notices L4): shorten verbose split parenthetical labels while keeping every direct data URL.
	const compacted = renderPrompt(compactSplitPromptLabels(dataFiles));
	if (compacted.length <= MAX_ASK_AI_PROMPT_CHARS) return compacted;

	// Step 2: when multiple topics split simultaneously, collapse split topics with a base index file
	// one at a time (largest split first) to their index URL, which links every numbered chunk.
	const indexByTopic = new Map<BriefTopicId, AskAiFileRef>();
	for (const f of files) {
		if (f.isIndex) indexByTopic.set(f.topic, f);
	}
	let working: readonly AskAiFileRef[] = dataFiles;
	let shortest = compacted;
	while (true) {
		const next = collapseOneSplitTopic(working, indexByTopic);
		if (!next) break;
		working = next;
		const withFull = renderPrompt(working);
		if (withFull.length <= MAX_ASK_AI_PROMPT_CHARS) return withFull;
		if (withFull.length < shortest.length) shortest = withFull;
		const withCompact = renderPrompt(compactSplitPromptLabels(working));
		if (withCompact.length <= MAX_ASK_AI_PROMPT_CHARS) return withCompact;
		if (withCompact.length < shortest.length) shortest = withCompact;
	}

	throw new Error(
		`Ask-AI prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${shortest.length} characters.`,
	);
}

function selectTopicFiles(
	matches: readonly AskAiFileRef[],
	preferredAreaCodes: readonly string[] | undefined,
	alreadySelectedCount: number,
	maxSlots: number,
): AskAiFileRef[] {
	if (maxSlots <= 0 || matches.length === 0) return [];
	if (matches.length === 1) return [matches[0]];

	const pref = preferredAreaCodes ?? [];
	if (pref.length > 0) {
		const scored = matches
			.map((file, idx) => {
				const codes = new Set(file.areaCodes ?? []);
				let hits = 0;
				let firstPref = Number.POSITIVE_INFINITY;
				for (let i = 0; i < pref.length; i += 1) {
					if (codes.has(pref[i])) {
						hits += 1;
						if (firstPref === Number.POSITIVE_INFINITY) firstPref = i;
					}
				}
				return { file, hits, firstPref, idx };
			})
			.filter((entry) => entry.hits > 0)
			.sort((a, b) => b.hits - a.hits || a.firstPref - b.firstPref || a.idx - b.idx);
		if (scored.length > 0) {
			return scored.slice(0, maxSlots).map((entry) => entry.file);
		}
	}
	// If a secondary topic split and no area code matches, keep the primary file(s)
	// rather than pointing the AI app to an unrelated chunk.
	if (alreadySelectedCount > 0) return [];
	return matches.slice(0, maxSlots);
}

/**
 * Build the focused prompt copied by an example question button: names only
 * the one or two files matching `topicIds` (picking matching main-area chunks
 * when a topic list splits), followed by the question itself.
 */
export function buildExampleQuestionPrompt(
	locale: Locale,
	municipality: string,
	site: URL | undefined,
	allFiles: readonly AskAiFileRef[],
	topicIds: readonly BriefTopicId[],
	questionText: string,
	preferredAreaCodes?: readonly string[],
): string {
	const dataFiles = allFiles.filter((f) => !f.isIndex);
	const selected: AskAiFileRef[] = [];
	const seenPaths = new Set<string>();
	for (let i = 0; i < topicIds.length; i += 1) {
		const topicId = topicIds[i];
		const remaining = MAX_EXAMPLE_QUESTION_FILES - selected.length;
		if (remaining <= 0) break;
		const reservedForLater = Math.min(topicIds.length - 1 - i, Math.max(0, remaining - 1));
		const maxForThis = Math.max(1, remaining - reservedForLater);
		const matches = dataFiles.filter((f) => f.topic === topicId);
		const picked = selectTopicFiles(matches, preferredAreaCodes, selected.length, maxForThis);
		for (const file of picked) {
			if (!seenPaths.has(file.path) && selected.length < MAX_EXAMPLE_QUESTION_FILES) {
				seenPaths.add(file.path);
				selected.push(file);
			}
		}
	}
	if (selected.length === 0 || selected.length > MAX_EXAMPLE_QUESTION_FILES) {
		throw new Error(
			`Example question topics [${topicIds.join(", ")}] selected ${selected.length} files (expected 1–${MAX_EXAMPLE_QUESTION_FILES}).`,
		);
	}
	const ai = copy[locale].askAi;
	const template = selected.length === 1 ? ai.questionPromptSingle : ai.questionPromptMulti;
	const base = fill(template, { municipality, fileList: formatFileLines(selected, site) });
	if (base.length > MAX_ASK_AI_PROMPT_CHARS) {
		throw new Error(
			`Ask-AI question prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${base.length} characters.`,
		);
	}
	return `${base}\n${questionText}`;
}
