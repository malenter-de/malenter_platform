import type { AstroIntegration } from "astro";

export const MAX_SITEMAP_URLS: number;
export const MAX_SITEMAP_BYTES: number;
export const RELEASE_LABEL_RE: RegExp;

export function codePointOrder(a: string, b: string): number;
export function escapeRegex(value: string): string;
export function escapeXml(value: string): string;
export function parseAttributes(attrSource: string): Record<string, string>;
export function walkFiles(dir: string, prefix?: string): Promise<string[]>;
export function relHtmlToUrl(relPath: string, siteOrigin: string): string;
export function validateHttpsSite(site: string, label?: string): { siteOrigin: string; host: string };
export function extractInlineScriptHashes(html: string): string[];
export function collectInlineScriptHashes(htmlSources: Iterable<string>): string[];

export interface HtmlHeadInfo {
	indexable: boolean;
	noindex: boolean;
	metaRefresh: boolean;
	canonical: string | null;
	alternates: Array<{ hreflang: string; href: string }>;
}

export function parseHtmlHeadInfo(html: string, ownUrl: string): HtmlHeadInfo;

export function collectHtmlBuildInfo(
	outDir: string,
	siteOrigin: string,
	opts?: {
		requireBilingualHreflang?: boolean;
		label?: string;
		onPage?: (rel: string, html: string) => void;
	},
): Promise<{
	allFiles: string[];
	htmlFiles: string[];
	scriptHashes: string[];
	sitemapEntries: Array<{ loc: string; alternates: Array<{ hreflang: string; href: string }> }>;
}>;

export function buildCspHeader(
	scriptHashes: readonly string[],
	opts?: { imgSrc?: string; connectSrc?: string | null; formAction?: string },
): string;

export function buildCanonicalHttpsRedirect(host: string, opts?: { indented?: boolean; markers?: boolean }): string;

export function renderSitemapXml(
	entries: ReadonlyArray<{ loc: string; alternates: ReadonlyArray<{ hreflang: string; href: string }> }>,
	lastmod: string,
	limits?: { maxUrls?: number; maxBytes?: number; allowEmpty?: boolean },
): string;

export function renderRobotsTxt(existingContent: string, siteOrigin: string): string;
export function stripSvelteSsrComments(): AstroIntegration;
