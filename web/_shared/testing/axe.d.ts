export interface AxeOptions {
	readonly env?: Record<string, string | undefined>;
	readonly fallbackPaths?: readonly string[];
}

export const DEFAULT_AXE_PATHS: readonly string[];
export function getDefaultAxePaths(cwd?: string): string[];
export function resolveAxeCorePath(opts?: AxeOptions): string | null;
export function loadAxeCoreSource(opts?: AxeOptions): Promise<{ path: string; source: string } | null>;
