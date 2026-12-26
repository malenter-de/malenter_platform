// Waiting for something on a page. A limit only says when to give up, so it is
// generous and follows the machine: a busy one gets TIERS_TIMEOUT_FACTOR times as
// long (scripts/tiers.py). How fast the portal is belongs into a test of its own.
import { env } from "node:process";

const factor = Math.max(1, Number(env.TIERS_TIMEOUT_FACTOR) || 1);

/** A limit in milliseconds, stretched by how busy the machine is. */
export function patience(ms) {
	return Math.round(ms * factor);
}

/** Resolves with the first truthy value of `expr` on the page, or rejects after `patience(timeoutMs)`. */
export async function waitFor(browser, expr, timeoutMs = 15_000) {
	return browser.eval(`new Promise((resolve, reject) => {
		const start = Date.now();
		const tick = () => {
			const val = (${expr});
			if (val) return resolve(val);
			if (Date.now() - start > ${patience(timeoutMs)}) {
				return reject(new Error("Timed out waiting for: " + ${JSON.stringify(expr)}));
			}
			setTimeout(tick, 20);
		};
		tick();
	})`);
}

/**
 * Resolves once the search field answers: the prerendered page shows the field, and every number
 * a test may wait for, before its script runs, and what is typed until then is lost.
 */
export async function waitForSearch(browser) {
	return waitFor(
		browser,
		`(() => { const island = document.getElementById('cal-search')?.closest('astro-island'); return Boolean(island) && !island.hasAttribute('ssr'); })()`,
	);
}
