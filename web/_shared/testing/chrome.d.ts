import type { IncomingMessage, ServerResponse } from "node:http";

export const MIME_TYPES: Record<string, string>;

export function findHeadlessChrome(): string | null;

export interface StaticServer {
	port: number;
	origin: string;
	close(): Promise<void>;
}

export function startStaticServer(
	distDir: string,
	opts?: {
		mimeTypes?: Record<string, string>;
		onRequest?: (
			req: IncomingMessage,
			res: ServerResponse,
			ctx: { pathname: string; urlObj: URL },
		) => boolean | Promise<boolean>;
		transformHtml?: (html: string, urlObj: URL) => string;
	},
): Promise<StaticServer>;

export interface CdpBrowser {
	send(method: string, params?: Record<string, unknown>): Promise<Record<string, unknown>>;
	setViewport(width: number, height?: number): Promise<void>;
	goto(url: string, opts?: { allowNotFound?: boolean }): Promise<void>;
	eval<T = unknown>(expression: string): Promise<T>;
	close(): Promise<void>;
}

export function launchCdpBrowser(
	chromeBin: string,
	opts?: { readyTimeoutMs?: number; failOnNotFound?: boolean },
): Promise<CdpBrowser>;

export interface NoScriptDriver {
	setViewport(width: number, height?: number): Promise<void>;
	goto(url: string, opts?: { allowNotFound?: boolean }): Promise<void>;
	eval<T = unknown>(expression: string): Promise<T>;
}

export function withoutScript<T>(
	browser: CdpBrowser,
	body: (driver: NoScriptDriver) => Promise<T>,
	opts?: { failOnNotFound?: boolean },
): Promise<T>;
