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

/** Build the prepared main prompt listing all brief addresses and verify it stays within 1,500 characters. */
export function buildAskAiPrompt(
	locale: Locale,
	municipality: string,
	site: URL | undefined,
	files: readonly AskAiFileRef[],
): string {
	const dataFiles = files.filter((f) => !f.isIndex);
	const fileList = formatFileLines(dataFiles, site);
	const prompt = fill(copy[locale].askAi.prompt, { municipality, fileList });
	if (prompt.length > MAX_ASK_AI_PROMPT_CHARS) {
		throw new Error(
			`Ask-AI prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${prompt.length} characters.`,
		);
	}
	return prompt;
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
