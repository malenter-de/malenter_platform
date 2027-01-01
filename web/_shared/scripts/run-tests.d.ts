export function isMeasurement(file: string): boolean;

export function needsBuiltSite(file: string, opts?: { extraSlowPattern?: RegExp | null; seen?: Set<string> }): boolean;

export function splitTests(
	testsDir: string,
	opts?: { extraSlowPattern?: RegExp | null },
): { unit: string[]; built: string[] };

export function runPortalTests(opts: {
	scriptUrl: string;
	mode?: string;
	extraSlowPattern?: RegExp | null;
	testTimeoutMs?: number | null;
	concurrency?: number;
}): void;
