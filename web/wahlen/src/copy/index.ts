import type { Locale } from "web-shared/locales";
import { loadWahlenWordsSync } from "../lib/portal-config.ts";
import type { InstanceWords } from "../lib/words.ts";
import { buildDe, type Copy } from "./de.ts";
import { buildEn } from "./en.ts";

export type { Copy };

/** Build the bilingual copy catalogue for one instance's declared or default words. */
export function buildCopy(words: InstanceWords): Record<Locale, Copy> {
	return { de: buildDe(words), en: buildEn(words) };
}

export const copy: Record<Locale, Copy> = buildCopy(loadWahlenWordsSync());
