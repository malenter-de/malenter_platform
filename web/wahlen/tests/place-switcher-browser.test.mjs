// The place page's "change place" menu must open inside the screen: a box that
// leaves it at the left cannot be scrolled to and widens no scroll width.
import assert from "node:assert/strict";
import { test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

test("the place switcher's menu opens inside the screen at every width, for short and long names", async () => {
	const server = await startStaticServer(ensureFixtureDist());
	const browser = await launchCdpBrowser(findHeadlessChrome());
	const outside = [];
	try {
		for (const width of [320, 375, 480, 703, 704, 800, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of ["/ort/oberdorf/", "/ort/erlenhagen-mitte/", "/en/place/oberdorf/"]) {
				await browser.goto(`${server.origin}${route}`);
				for (const longName of [false, true]) {
					const box = await browser.eval(`(() => {
						if (${longName}) document.querySelector(".place-header h1").textContent = "Bad Erlenhagen-Obermühlen am See";
						document.querySelector("[data-place-switcher]").open = true;
						const r = document.querySelector(".switcher-menu").getBoundingClientRect();
						return { left: Math.round(r.left), right: Math.round(r.right), screen: document.documentElement.clientWidth };
					})()`);
					if (box.left < 0 || box.right > box.screen) outside.push({ route, width, longName, ...box });
				}
			}
		}
	} finally {
		await browser.close();
		await server.close();
	}
	assert.deepEqual(outside, []);
});
