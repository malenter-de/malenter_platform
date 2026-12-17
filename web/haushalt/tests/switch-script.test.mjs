// Verifies PictureSwitchScript's runtime behaviour in a sandboxed vm context:
// restoring a saved choice across pages, saving on change, clearing storage
// when returning to the default ring, and surviving blocked localStorage.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");

test("PictureSwitchScript persists choice across pages, clears on default, and handles blocked storage", async () => {
	const astroSource = await readFile(path.join(pkgRoot, "src/components/PictureSwitchScript.astro"), "utf8");
	const scriptMatch = astroSource.match(/<script\b[^>]*>([\s\S]*?)<\/script>/i);
	assert.ok(scriptMatch, "PictureSwitchScript.astro must contain an inline <script>");
	const scriptCode = scriptMatch[1];

	function createEnv({ stored = null, storageThrows = false } = {}) {
		const storage = new Map(stored === null ? [] : [["haushalt-picture", stored]]);
		const listeners = new Map();
		const inputs = {
			ring: { checked: true, dataset: { picChoice: "ring" } },
			bars: { checked: false, dataset: { picChoice: "bars" } },
			years: { checked: false, dataset: { picChoice: "years" } },
		};
		const localStorage = {
			getItem(key) {
				if (storageThrows) throw new Error("storage blocked");
				return storage.has(key) ? storage.get(key) : null;
			},
			setItem(key, value) {
				if (storageThrows) throw new Error("storage blocked");
				storage.set(key, value);
			},
			removeItem(key) {
				if (storageThrows) throw new Error("storage blocked");
				storage.delete(key);
			},
		};
		const document = {
			querySelectorAll(selector) {
				const match = selector.match(/data-pic-choice="([^"]+)"/);
				if (!match || !(match[1] in inputs)) return [];
				return [inputs[match[1]]];
			},
			addEventListener(type, fn) {
				const list = listeners.get(type) ?? [];
				list.push(fn);
				listeners.set(type, list);
			},
		};
		vm.runInNewContext(scriptCode, { document, localStorage });
		for (const fn of listeners.get("DOMContentLoaded") ?? []) fn();
		return {
			inputs,
			storage,
			select(choice) {
				for (const [k, inp] of Object.entries(inputs)) {
					inp.checked = k === choice;
				}
				for (const fn of listeners.get("change") ?? []) fn({ target: inputs[choice] });
			},
		};
	}

	// Default with nothing stored keeps ring selected and writes nothing.
	const fresh = createEnv();
	assert.equal(fresh.inputs.ring.checked, true);
	assert.equal(fresh.storage.size, 0);

	// Choosing "years" persists it.
	fresh.select("years");
	assert.equal(fresh.storage.get("haushalt-picture"), "years");

	// Returning to default "ring" clears storage.
	fresh.select("ring");
	assert.equal(fresh.storage.has("haushalt-picture"), false);

	// Next page with "bars" stored restores bars automatically.
	const restored = createEnv({ stored: "bars" });
	assert.equal(restored.inputs.bars.checked, true);

	// Unknown stored value is ignored.
	const unknown = createEnv({ stored: "bogus" });
	assert.equal(unknown.inputs.bars.checked, false);
	assert.equal(unknown.inputs.years.checked, false);

	// Blocked storage does not throw.
	const blocked = createEnv({ storageThrows: true });
	blocked.select("bars");
	assert.equal(blocked.inputs.bars.checked, true);
});
