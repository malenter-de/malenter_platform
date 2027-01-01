// Calendar-specific page readiness helpers built on web-shared/testing/timeout.
import { patience, waitFor } from "web-shared/testing/timeout";

export { patience, waitFor };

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
