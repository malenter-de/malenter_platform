// Shared test time limits that follow the machine's load factor.
// `scripts/tiers.py` stretches test limits by TIERS_TIMEOUT_FACTOR (same rule as root conftest.py).
// Limits set inside tests must scale through `patience(ms)` so a busy machine does not
// fail a test that is merely waiting for a slow child process or browser render.

import { env as processEnv } from "node:process";

/** Read the positive timeout stretch factor (>= 1) from `env.TIERS_TIMEOUT_FACTOR`. */
export function getTimeoutFactor(env = processEnv) {
	const raw = Number(env?.TIERS_TIMEOUT_FACTOR);
	return Number.isFinite(raw) && raw > 1 ? raw : 1;
}

/** Stretch a millisecond limit by `TIERS_TIMEOUT_FACTOR` (never shortening it below `ms`). */
export function patience(ms, env = processEnv) {
	return Math.round(ms * getTimeoutFactor(env));
}

// What Chromium answers when the page that was asked has just made way for the next one.
const PAGE_LEFT = /navigated or closed|context was destroyed|Cannot find context/;

/**
 * Resolve with the first truthy value of `expr` evaluated on `browser`, or reject
 * after `patience(timeoutMs)`. A link that opens another page may do so while this
 * waits; it then continues waiting on the new document.
 */
export async function waitFor(browser, expr, timeoutMs = 15_000) {
	const budgetMs = patience(timeoutMs);
	const giveUpAt = Date.now() + budgetMs;
	for (;;) {
		try {
			const remaining = Math.max(100, giveUpAt - Date.now());
			return await waitOnThisPage(browser, expr, remaining);
		} catch (error) {
			if (!PAGE_LEFT.test(error.message) || Date.now() > giveUpAt) throw error;
		}
	}
}

function waitOnThisPage(browser, expr, budgetMs) {
	return browser.eval(`new Promise((resolve, reject) => {
		const start = Date.now();
		const tick = () => {
			const val = (${expr});
			if (val) return resolve(val);
			if (Date.now() - start > ${budgetMs}) {
				return reject(new Error("Timed out waiting for: " + ${JSON.stringify(expr)}));
			}
			setTimeout(tick, 20);
		};
		tick();
	})`);
}
