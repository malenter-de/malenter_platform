export const MIME_TYPES: Record<string, string>;

export function resolveHeadlessChrome(opts?: {
	env?: Record<string, string | undefined>;
	homedir?: string;
	existsSyncFn?: (p: string) => boolean;
	readdirSyncFn?: (dir: string) => string[];
	whichFn?: (cmd: string) => string | null;
}): string | null;

export function getChromeVersion(chromeBin: string): string;
export function computeAnnounceRunId(ppid?: number): string;
export function announceChromeOnce(
	chromeBin: string | null,
	opts?: {
		markerDir?: string;
		runId?: string;
		versionFn?: (bin: string) => string;
		writeFn?: (line: string) => void;
	},
): boolean;
export function findHeadlessChrome(): string | null;

export interface StaticServerHandle {
	port: number;
	origin: string;
	close(): Promise<void>;
}

export function startStaticServer(
	distDir: string,
	opts?: {
		mimeTypes?: Record<string, string>;
		onRequest?: (req: unknown, res: unknown, info: { pathname: string; urlObj: URL }) => boolean | Promise<boolean>;
		transformHtml?: (html: string, urlObj: URL) => string;
	},
): Promise<StaticServerHandle>;

export interface CdpBrowser {
	send(method: string, params?: Record<string, unknown>): Promise<unknown>;
	nextEvent(method: string, timeoutMs?: number): Promise<unknown>;
	setViewport(width: number, height: number): Promise<void>;
	waitForFonts(): Promise<void>;
	goto(url: string, opts?: { allowNotFound?: boolean }): Promise<void>;
	eval(expression: string): Promise<unknown>;
	close(): Promise<void>;
}

export function launchCdpBrowser(
	chromeBin: string,
	opts?: { readyTimeoutMs?: number; failOnNotFound?: boolean },
): Promise<CdpBrowser>;

export function withoutScript(
	browser: CdpBrowser,
	body: (page: Pick<CdpBrowser, "setViewport" | "goto" | "eval">) => Promise<void>,
	opts?: { failOnNotFound?: boolean },
): Promise<void>;
