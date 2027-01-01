// Shared test time limits that follow the machine's load factor.
// `scripts/tiers.py` stretches test limits by TIERS_TIMEOUT_FACTOR (same rule as root conftest.py).
// Limits set inside tests must scale through `patience(ms)` so a busy machine does not
// fail a test that is merely waiting for a slow child process or browser render.

import { env as processEnv } from "node:process";

function getTimeoutFactor(env = processEnv) {
	const raw = Number(env?.TIERS_TIMEOUT_FACTOR);
	return Number.isFinite(raw) && raw > 1 ? raw : 1;
}

/** Stretch a millisecond limit by `TIERS_TIMEOUT_FACTOR` (never shortening it below `ms`). */
export function patience(ms, env = processEnv) {
	return Math.round(ms * getTimeoutFactor(env));
}
