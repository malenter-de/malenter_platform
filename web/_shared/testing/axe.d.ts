export interface AxeOptions {
	env?: Record<string, string | undefined>;
	fallbackPaths?: readonly string[];
}

export function loadAxeCoreSource(opts?: AxeOptions): Promise<{ path: string; source: string } | null>;
