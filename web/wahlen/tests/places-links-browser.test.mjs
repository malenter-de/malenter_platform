// What an address with a party or another place does on a page that lacks the
// party, and what a jump within the page must leave alone.

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import { findHeadlessChrome, launchCdpBrowser, startStaticServer } from "./helpers/chrome.mjs";

let browser;
let server;

before(async () => {
	const chromeBin = findHeadlessChrome();
	assert.ok(chromeBin, "Expected headless Chromium binary");
	server = await startStaticServer(ensureFixtureDist());
	browser = await launchCdpBrowser(chromeBin);
	await browser.setViewport(1280, 900);
});

after(async () => {
	await browser?.close();
	await server?.close();
});

/** Leave the page first: a new hash on the same path would not load it again. */
async function open(route) {
	await browser.goto(`${server.origin}/orte/`);
	await browser.goto(`${server.origin}${route}`);
}

const placeState = () =>
	browser.eval(`(() => ({
		other: document.querySelector("[data-cmp-kind='other_place']").checked,
		place: document.querySelector("[data-other-place-select]").value,
		knows: [...document.querySelectorAll(".yp-p")].map((i) => i.dataset.ypPartyKey),
		chips: [...document.querySelectorAll("[data-place-kind-switch] a:not([aria-current='page'])")].map((a) => a.hash),
	}))()`);

test("a place page keeps the other place when its picture of the years lacks the party", async () => {
	await open("/ort/oberdorf/#lange-liste-seefeld");
	const arrived = await placeState();
	assert.ok(arrived.knows.length > 1 && !arrived.knows.includes("lange-liste"), "The case needs an absent party");
	assert.equal(arrived.other, true);
	assert.equal(arrived.place, "seefeld");
	assert.ok(arrived.chips.length > 0);
	assert.ok(
		arrived.chips.every((h) => h === "#lange-liste-seefeld"),
		JSON.stringify(arrived.chips),
	);

	await browser.eval(`(() => {
		const select = document.querySelector("[data-other-place-select]");
		select.value = "erlenhagen-mitte";
		select.dispatchEvent(new Event("change", { bubbles: true }));
	})()`);
	const changed = await placeState();
	assert.ok(
		changed.chips.every((h) => h === "#lange-liste-erlenhagen-mitte"),
		`The first place must not stay in the address: ${JSON.stringify(changed.chips)}`,
	);
});

test("an election page hands a party it lacks on to the next election", async () => {
	await open("/wahl/bundestagswahl-2025/#lange-liste");
	const state = await browser.eval(`(() => ({
		knows: [...document.querySelectorAll("[data-pbp-radio]")].map((r) => r.dataset.pbpPartyKey),
		prev: document.querySelector("[data-election-prev]").hash,
	}))()`);
	assert.ok(state.knows.length > 1 && !state.knows.includes("lange-liste"));
	assert.equal(state.prev, "#lange-liste");
});

test("a jump within the page changes neither the comparison nor the links", async () => {
	const jump = async () => {
		await browser.eval(`document.querySelector("a.skip[href='#main']").click()`);
		await new Promise((resolve) => setTimeout(resolve, 200));
		assert.equal(await browser.eval("location.hash"), "#main");
	};

	await open("/ort/oberdorf/#cdu-2025-seefeld");
	await jump();
	const place = await placeState();
	assert.equal(place.other, true);
	assert.equal(place.place, "seefeld");
	assert.ok(
		place.chips.every((h) => h === "#cdu-seefeld"),
		JSON.stringify(place.chips),
	);

	await open("/wahl/bundestagswahl-2025/#spd");
	await jump();
	assert.equal(await browser.eval(`document.querySelector("[data-election-prev]").hash`), "#spd");
});
