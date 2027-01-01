import type { IncomingMessage, ServerResponse } from "node:http";

export const MIME_TYPES: Record<string, string>;

export interface StaticServer {
	host: "127.0.0.1";
	port: number;
	origin: string;
	close(): Promise<void>;
}

export function startStaticServer(
	distDir: string,
	opts?: {
		port?: number;
		fallbackToEphemeralPort?: boolean;
		mimeTypes?: Record<string, string>;
		onRequest?: (
			req: IncomingMessage,
			res: ServerResponse,
			ctx: { pathname: string; urlObj: URL },
		) => boolean | Promise<boolean>;
	},
): Promise<StaticServer>;
