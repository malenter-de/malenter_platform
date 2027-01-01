// Minimal standalone HTML redirect stub renderer (hh-web-polish Req 12).
// Returning a raw Response from an Astro page frontmatter prevents Astro from
// attaching the full-page CSS of sibling views (LensNode, Unit, Income, etc.),
// keeping every redirect stub well below 3 KB with only a few inline CSS rules.

import { type Locale, localeInfo } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { type YearViewMode, yearRoute } from "../i18n/routes.ts";
import { normalizePrintedLabel } from "./text.ts";

export interface RedirectStubOptions {
	locale: Locale;
	fiscalYear?: number;
	view?: YearViewMode;
	/** Explicit destination pathname; defaults to yearRoute(locale, fiscalYear, view). */
	target?: string;
	/** Explicit target title shown in <title> and the link ("Weiter zu: {target title}"). */
	linkLabel?: string;
	/** Optional language tag on the link label (e.g. "de" for printed German names on English pages). */
	linkLabelLang?: string;
	/** Preserve the URL fragment (#anchor) across the client redirect when JavaScript is available. */
	preserveHash?: boolean;
}

function escapeHtml(text: string): string {
	return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;");
}

/** Resolve canonical destination, target link label, and <title> for a redirect stub. */
export function resolveRedirectStub(options: RedirectStubOptions): {
	htmlLang: string;
	destination: string;
	linkLabel: string;
	linkLabelLang?: string;
	message: string;
	pageTitle: string;
} {
	const { locale, fiscalYear, view = "default", target, linkLabel: explicitLinkLabel, linkLabelLang } = options;
	const t = copy[locale];
	const destination = target ?? yearRoute(locale, fiscalYear ?? 0, view);
	const linkLabel = explicitLinkLabel
		? normalizePrintedLabel(explicitLinkLabel)
		: fill(view === "plan" ? t.ui.redirectLinkLabelPlanned : t.ui.redirectLinkLabel, {
				year: fiscalYear ?? 0,
			});
	const pageTitle = fill(t.ui.redirectTitle, { target: linkLabel });
	return {
		htmlLang: localeInfo[locale].htmlLang,
		destination,
		linkLabel,
		linkLabelLang,
		message: t.ui.redirectMessage,
		pageTitle,
	};
}

export const STUB_INLINE_CSS =
	"body{font-family:system-ui,sans-serif;margin:2rem auto;max-width:42rem;padding:0 1rem;line-height:1.5;color:#111;background:#fff}a{color:#0046ad}@media(prefers-color-scheme:dark){body{color:#f3f4f6;background:#111318}a{color:#7cb2ff}}";

const PRESERVE_HASH_SCRIPT =
	'if(location.hash){var m=document.querySelector("meta[http-equiv=refresh]");var c=m&&m.getAttribute("content");var r=c&&c.match(/url=(.+)$/i);if(r&&!r[1].includes("#"))location.replace(r[1]+location.hash)}';

/** Render a standalone, self-contained HTML redirect stub (< 1 KB, zero external stylesheets). */
export function renderRedirectHtml(options: RedirectStubOptions): string {
	const { htmlLang, destination, linkLabel, linkLabelLang, message, pageTitle } = resolveRedirectStub(options);
	const safeDest = escapeHtml(destination);
	const safeTitle = escapeHtml(pageTitle);
	const safeMsg = escapeHtml(message);
	const safeLabel = escapeHtml(linkLabel);
	const langAttr = linkLabelLang ? ` lang="${escapeHtml(linkLabelLang)}"` : "";
	const hashScript = options.preserveHash ? `<script>${PRESERVE_HASH_SCRIPT}</script>` : "";
	return `<!doctype html><html lang="${escapeHtml(htmlLang)}"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex, nofollow"><meta http-equiv="refresh" content="0; url=${safeDest}">${hashScript}<title>${safeTitle}</title><style>${STUB_INLINE_CSS}</style></head><body><p>${safeMsg} <a href="${safeDest}"${langAttr}>${safeLabel}</a></p></body></html>`;
}

/** Return an Astro Response serving a minimal redirect stub without full-page stylesheets. */
export function renderRedirectResponse(options: RedirectStubOptions): Response {
	return new Response(renderRedirectHtml(options), {
		status: 200,
		headers: { "content-type": "text/html; charset=utf-8" },
	});
}
