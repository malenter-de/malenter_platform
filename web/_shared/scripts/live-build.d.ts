import type { AstroIntegration } from "astro";

export const MAX_SITEMAP_URLS: number;
export const MAX_SITEMAP_BYTES: number;
export const RELEASE_LABEL_RE: RegExp;

export function validateHttpsSite(site: string, label?: string): { siteOrigin: string; host: string };
export function extractInlineScriptHashes(html: string): string[];

export interface HtmlHeadInfo {
	indexable: boolean;
	noindex: boolean;
	metaRefresh: boolean;
	canonical: string | null;
	alternates: Array<{ hreflang: string; href: string }>;
}

export function parseHtmlHeadInfo(html: string, ownUrl: string): HtmlHeadInfo;

export interface SitemapEntry {
	loc: string;
	alternates: Array<{ hreflang: string; href: string }>;
}

export function collectHtmlBuildInfo(
	outDir: string,
	siteOrigin: string,
	opts?: { skipPaths?: ReadonlySet<string> },
): Promise<{
	htmlCount: number;
	scriptHashes: string[];
	sitemapEntries: SitemapEntry[];
}>;

export function buildCspHeader(
	scriptHashes: readonly string[],
	opts?: {
		imgSrc?: string;
		connectSrc?: string;
		formAction?: string;
		allowInlineStyle?: boolean;
		extraDirectives?: readonly string[];
	},
): string;

export function buildCanonicalHttpsRedirect(
	host: string,
	opts?: { indented?: boolean; markers?: boolean; includeRewriteEngine?: boolean },
): string;

export function renderSitemapXml(
	entries: readonly SitemapEntry[],
	lastmod?: string | null,
	opts?: { maxUrls?: number; maxBytes?: number; errorPrefix?: string },
): string;

export function renderRobotsTxt(existingContent: string, siteOrigin: string): string;

export function stripSvelteSsrComments(): AstroIntegration;
