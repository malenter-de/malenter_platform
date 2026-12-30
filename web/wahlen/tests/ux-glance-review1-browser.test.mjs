// Browser regression tests for wa-ux-glance review_1 findings (M3, L1, L2).
// Runs against the built fixture site in headless Chromium.

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

let server = null;
let browser = null;
let distDir = "";

before(async () => {
	const chromeBin = findHeadlessChrome();
	if (!chromeBin) {
		throw new Error("No headless Chromium binary available for ux-glance-review1 browser tests");
	}
	distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
});

after(async () => {
	await browser?.close();
	await server?.close();
});

test("M3: at 1280 px on Start (DE & EN), other elections do not repeat the turnout card's 'x von 100' figures", async () => {
	await browser.setViewport(1280, 900);
	for (const [route, of100Re] of [
		["/", /\b\d+\s+von\s+100\b/g],
		["/en/", /\b\d+\s+in\s+100\b/g],
	]) {
		await browser.goto(`${server.origin}${route}`);
		const state = await browser.eval(`(() => {
			const earlier = document.querySelector("[data-earlier-elections]");
			const turnout = document.querySelector("[data-home-turnout-card]");
			return {
				earlierText: earlier?.innerText ?? "",
				turnoutRows: [...(turnout?.querySelectorAll("[data-home-turnout-row]") ?? [])].map((row) => ({
					kind: row.dataset.homeTurnoutRow,
					text: row.innerText.replace(/\\s+/g, " ").trim(),
				})),
			};
		})()`);

		// "Weitere Wahlen" / "Other elections" must not repeat any "x von 100" / "x in 100" turnout line.
		const earlierMatches = state.earlierText.match(of100Re) ?? [];
		assert.deepEqual(
			earlierMatches,
			[],
			`${route} @ 1280 px: [data-earlier-elections] must not repeat turnout figures, found ${JSON.stringify(earlierMatches)}`,
		);

		// Each non-latest kind's "x von 100" figure appears once in Start's visible text (in HomeTurnoutCard).
		const nonFederalRow = state.turnoutRows.find((r) => r.kind !== "federal");
		assert.ok(nonFederalRow, `${route}: expected a non-federal turnout row in HomeTurnoutCard`);
		const phrase = nonFederalRow.text.match(of100Re)?.[0] ?? "";
		assert.ok(phrase.length > 0, `${route}: expected 'x von/in 100' phrase in ${nonFederalRow.text}`);
		const mainText = await browser.eval(`document.querySelector("main")?.innerText ?? ""`);
		const occurrences = mainText.split(phrase).length - 1;
		assert.equal(
			occurrences,
			1,
			`${route} @ 1280 px: "${phrase}" must occur once in Start's visible text, found ${occurrences}`,
		);
	}
});
