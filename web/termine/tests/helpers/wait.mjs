// Calendar-specific page readiness helpers built on web-shared/testing/timeout.
import { patience } from "web-shared/testing/timeout";

export { patience };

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

/** Resolves once the data file has arrived too: until then the list and its count are cut short. */
export async function waitForAllDates(browser) {
	await waitForSearch(browser);
	return waitFor(browser, `!document.querySelector('[data-more-months], [data-loading-dates]')`);
}
