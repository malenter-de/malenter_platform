// Pure helpers for the /ki-fragen/ and /en/ask-ai/ pages:
// builds the prepared AI prompt from `src/copy/` and enforces the 900-character limit.

import { copy } from "../copy/index.ts";
import type { Locale } from "../i18n/locales.ts";
import { compactBriefRoutes } from "../i18n/routes.ts";
import { fill } from "./text.ts";

/** Hard character limit for the prepared resident prompt in every language. */
export const MAX_ASK_AI_PROMPT_CHARS = 900;

/** Build the prepared prompt text for `locale` and verify it stays within 900 characters. */
export function buildAskAiPrompt(locale: Locale, municipality: string, site: URL | undefined): string {
	const compactUrl = site ? new URL(compactBriefRoutes[locale], site).href : compactBriefRoutes[locale];
	const prompt = fill(copy[locale].askAi.prompt, { municipality, compactUrl });
	if (prompt.length > MAX_ASK_AI_PROMPT_CHARS) {
		throw new Error(
			`Ask-AI prompt (${locale}) exceeds ${MAX_ASK_AI_PROMPT_CHARS} characters: ${prompt.length} characters.`,
		);
	}
	return prompt;
}

/** Format a UTF-8 byte size cleanly in KB for the download button label (e.g. "28 KB"). */
export function formatCompactFileSizeKb(bytes: number): string {
	const kb = Math.max(1, Math.round(bytes / 1024));
	return `${kb} KB`;
}
