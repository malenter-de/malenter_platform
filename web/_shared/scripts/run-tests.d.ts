export const DEFAULT_SLOW_HELPER_RE: RegExp;

export function needsBuiltSite(
	file: string,
	options?: { extraSlowPattern?: RegExp | null; seen?: Set<string> },
): boolean;

export function isMeasurement(file: string): boolean;

export function splitTests(
	testsDir: string,
	options?: { extraSlowPattern?: RegExp | null },
): { unit: string[]; built: string[] };

export function runPortalTests(options: {
	scriptUrl: string;
	mode?: string;
	extraSlowPattern?: RegExp | null;
	testTimeoutMs?: number | null;
	concurrency?: number;
}): void;
