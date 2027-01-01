// Locale-indexed interface copy catalogue for the calendar portal.
import type { Locale } from "web-shared/locales";
import { type Copy, de } from "./de.ts";
import { en } from "./en.ts";

export type { Copy };

export const copy: Record<Locale, Copy> = { de, en };
