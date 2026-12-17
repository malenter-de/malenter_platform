// Portal copy in every supported language, keyed by locale.

import type { Locale } from "../i18n/locales.ts";
import { type Copy, de } from "./de.ts";
import { en } from "./en.ts";

export const copy: Record<Locale, Copy> = { de, en };
export type { Copy };
