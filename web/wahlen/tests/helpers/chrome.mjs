// Headless Chromium CDP driver, axe-core loader and lightweight static server
// for web/wahlen browser tests (delegating to web-shared).

import { startStaticServer } from "web-shared/scripts/static-server";
import { loadAxeCoreSource } from "web-shared/testing/axe";
import {
	findHeadlessChrome,
	launchCdpBrowser as launchSharedCdpBrowser,
	withoutScript as withoutSharedScript,
} from "web-shared/testing/chrome";

export { findHeadlessChrome, loadAxeCoreSource, startStaticServer };

/**
 * Launch headless Chromium for web/wahlen tests. Fails loudly on HTTP 404
 * unless a `goto` call explicitly passes `{ allowNotFound: true }`.
 */
export function launchCdpBrowser(chromeBin, opts = {}) {
	return launchSharedCdpBrowser(chromeBin, { failOnNotFound: true, ...opts });
}

/** Run `body` with page JavaScript disabled, failing on unexpected HTTP 404s. */
export function withoutScript(browser, body) {
	return withoutSharedScript(browser, body, { failOnNotFound: true });
}
