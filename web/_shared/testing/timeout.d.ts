export function getTimeoutFactor(env?: Record<string, string | undefined>): number;
export function patience(ms: number, env?: Record<string, string | undefined>): number;
export function waitFor(
	browser: { eval(expression: string): Promise<unknown> },
	expr: string,
	timeoutMs?: number,
): Promise<unknown>;
