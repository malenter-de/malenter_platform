// Pure helpers for the /ki-fragen/ and /en/ask-ai/ pages:
// builds the prepared main prompt and focused per-question prompts from
// `src/copy/` and enforces the 1,500-character limit.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import type { BriefTopicId } from "../i18n/routes.ts";
import { fill } from "./text.ts";

/** Hard character limit for the prepared resident prompt in every language. */
export const MAX_ASK_AI_PROMPT_CHARS = 1_500;

export interface AskAiFileRef {
	topic: BriefTopicId;
	path: string;
	promptLabel: string;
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
	const fileList = formatFileLines(files, site);
	const prompt = fill(copy[locale].askAi.prompt, { municipality, fileList });
	if (prompt.length > MAX_ASK_AI_PROMPT_CHARS) {
		throw new Error(
			`Ask-AI prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${prompt.length} characters.`,
		);
	}
	return prompt;
}

/**
 * Build the focused prompt copied by an example question button: names only
 * the one or two files matching `topicIds`, followed by the question itself.
 */
export function buildExampleQuestionPrompt(
	locale: Locale,
	municipality: string,
	site: URL | undefined,
	allFiles: readonly AskAiFileRef[],
	topicIds: readonly BriefTopicId[],
	questionText: string,
): string {
	const topicSet = new Set(topicIds);
	const selected = allFiles.filter((f) => topicSet.has(f.topic));
	if (selected.length === 0) {
		throw new Error(`Example question topics [${topicIds.join(", ")}] matched no brief files.`);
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
