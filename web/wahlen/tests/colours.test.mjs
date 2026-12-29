// Verifies party colours (src/styles/party-colours.css) and portal accent tokens
// against WCAG contrast requirements in both light and dark themes, and verifies
// that unknown keys and every voter_group resolve to party-neutral.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import { parse as parseToml } from "smol-toml";
import {
	indexParties,
	KNOWN_PARTY_KEYS,
	resolvePartyColourClass,
	TURNOUT_KIND_COLOUR_CLASS,
} from "../src/lib/party-colours.ts";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const tokensPath = path.resolve(pkgRoot, "../haushalt/src/styles/arbo/tokens.css");
const partyCssPath = path.join(pkgRoot, "src/styles/party-colours.css");
const stripCssPath = path.join(pkgRoot, "src/styles/places-strip.css");

function linearToSrgb(c) {
	return c <= 0.0031308 ? 12.92 * c : 1.055 * c ** (1 / 2.4) - 0.055;
}

function srgbToLinear(c) {
	return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
}

function blendOver(fgLinear, bgLinear, alpha) {
	const fg = fgLinear.map(linearToSrgb);
	const bg = bgLinear.map(linearToSrgb);
	return fg.map((c, i) => srgbToLinear(alpha * c + (1 - alpha) * bg[i]));
}

function oklchToLinearRgb(L, C, hDeg) {
	const h = (hDeg * Math.PI) / 180;
	const a = C * Math.cos(h);
	const b = C * Math.sin(h);
	const l_ = L + 0.3963377774 * a + 0.2158037573 * b;
	const m_ = L - 0.1055613458 * a - 0.0638541728 * b;
	const s_ = L - 0.0894841775 * a - 1.291485548 * b;
	const l = l_ ** 3;
	const m = m_ ** 3;
	const s = s_ ** 3;
	const clamp01 = (v) => Math.min(1, Math.max(0, v));
	return [
		clamp01(+4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s),
		clamp01(-1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s),
		clamp01(-0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s),
	];
}

function relativeLuminance([r, g, b]) {
	return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

function contrastRatio(c1, c2) {
	const l1 = relativeLuminance(c1);
	const l2 = relativeLuminance(c2);
	const hi = Math.max(l1, l2);
	const lo = Math.min(l1, l2);
	return (hi + 0.05) / (lo + 0.05);
}

function parseOklchTokens(cssBlock) {
	const tokens = new Map();
	for (const m of cssBlock.matchAll(/(--[a-z0-9_-]+)\s*:\s*oklch\(\s*([\d.]+)%?\s+([\d.]+)\s+([\d.]+)\s*\)/gi)) {
		const rawL = Number.parseFloat(m[2]);
		const L = m[0].includes("%") ? rawL / 100 : rawL;
		tokens.set(m[1], oklchToLinearRgb(L, Number.parseFloat(m[3]), Number.parseFloat(m[4])));
	}
	return tokens;
}

function splitThemeBlocks(css) {
	const lightIdx = css.indexOf('[data-theme$="light"]');
	const mediaIdx = css.indexOf("@media (prefers-color-scheme: dark)");
	const darkIdx = css.indexOf('[data-theme$="dark"]');
	assert.ok(lightIdx >= 0 && darkIdx > lightIdx, "CSS must define both light and dark theme blocks");
	const lightBlock = css.slice(lightIdx, mediaIdx > lightIdx ? mediaIdx : darkIdx);
	const nextBlockIdx = css.indexOf("\n.", darkIdx);
	const sharedIdx = css.indexOf("[data-theme] {", darkIdx);
	const darkEnd = [nextBlockIdx, sharedIdx].filter((n) => n > darkIdx).sort((a, b) => a - b)[0];
	const darkBlock = css.slice(darkIdx, darkEnd);
	return { light: parseOklchTokens(lightBlock), dark: parseOklchTokens(darkBlock) };
}

test("every party colour and neutral clears >= 3:1 contrast against bg, surface and surface-2 in both themes", async () => {
	const arbo = splitThemeBlocks(await readFile(tokensPath, "utf8"));
	const parties = splitThemeBlocks(await readFile(partyCssPath, "utf8"));

	const keysToCheck = [...KNOWN_PARTY_KEYS, "neutral"];
	const grounds = ["--arbo-bg", "--arbo-surface", "--arbo-surface-2"];

	for (const theme of ["light", "dark"]) {
		const arboTok = arbo[theme];
		const partyTok = parties[theme];

		// Verify the elections teal accent text clears >= 4.5:1 against grounds and its own soft pill.
		const tealText = arboTok.get("--arbo-cat-teal-text");
		const tealSoft = arboTok.get("--arbo-cat-teal-soft");
		assert.ok(tealText && tealSoft, `${theme}: missing teal accent tokens`);
		for (const g of [...grounds, "--arbo-cat-teal-soft"]) {
			const bg = arboTok.get(g);
			const ratio = contrastRatio(tealText, bg);
			assert.ok(ratio >= 4.5, `${theme}: --arbo-cat-teal-text vs ${g} contrast ${ratio.toFixed(2)}:1 < 4.5:1`);
		}

		for (const key of keysToCheck) {
			const tokenName = `--wa-party-${key}`;
			const colour = partyTok.get(tokenName);
			assert.ok(colour, `${theme}: missing ${tokenName} in party-colours.css`);
			for (const g of grounds) {
				const bg = arboTok.get(g);
				assert.ok(bg, `${theme}: missing ${g}`);
				const ratio = contrastRatio(colour, bg);
				assert.ok(ratio >= 3.0, `${theme}: ${tokenName} vs ${g} contrast ${ratio.toFixed(2)}:1 must be >= 3.0:1`);
			}
		}

		// Verify neutral turnout line token, municipality comparison, and direct-vote bar token clear >= 3:1 in both themes.
		assert.equal(TURNOUT_KIND_COLOUR_CLASS, "turnout-kind");
		const extraTokens = ["--wa-turnout-line", "--wa-compare-muni", "--wa-dv-bar"];
		for (const tokenName of extraTokens) {
			const colour = partyTok.get(tokenName);
			assert.ok(colour, `${theme}: missing ${tokenName} in party-colours.css`);
			for (const g of grounds) {
				const bg = arboTok.get(g);
				assert.ok(bg, `${theme}: missing ${g}`);
				const ratio = contrastRatio(colour, bg);
				assert.ok(ratio >= 3.0, `${theme}: ${tokenName} vs ${g} contrast ${ratio.toFixed(2)}:1 must be >= 3.0:1`);
			}
		}

		// Verify surface text on every party fill clears >= 4.5:1 (for seat strip counts in both themes).
		const surface = arboTok.get("--arbo-surface");
		assert.ok(surface, `${theme}: missing --arbo-surface`);
		for (const key of keysToCheck) {
			const tokenName = `--wa-party-${key}`;
			const fill = partyTok.get(tokenName);
			assert.ok(fill, `${theme}: missing ${tokenName}`);
			const ratio = contrastRatio(surface, fill);
			assert.ok(
				ratio >= 4.5,
				`${theme}: --arbo-surface on ${tokenName} contrast ${ratio.toFixed(2)}:1 must be >= 4.5:1 for seat strip numbers`,
			);
		}
	}
});

test("resolvePartyColourClass maps known parties, unknown keys, null, and every voter_group accurately", () => {
	const partyMap = indexParties([
		{ key: "cdu", short_name: "CDU", name: "CDU", kind: "party" },
		{ key: "oedp", short_name: "ÖDP", name: "ÖDP", kind: "party" },
		{ key: "ube", short_name: "UBE", name: "Unabhängige Bürger Erlenhagen", kind: "voter_group" },
		// Even if a voter group reuses a known party key, voter_group must still get neutral.
		{ key: "spd", short_name: "SPD-WG", name: "Local voter group", kind: "voter_group" },
	]);

	assert.equal(resolvePartyColourClass("cdu", partyMap), "party-cdu");
	assert.equal(resolvePartyColourClass("gruene", partyMap), "party-gruene");
	assert.equal(resolvePartyColourClass("oedp", partyMap), "party-neutral");
	assert.equal(resolvePartyColourClass("unknown_xyz", partyMap), "party-neutral");
	assert.equal(resolvePartyColourClass(null, partyMap), "party-neutral");
	assert.equal(resolvePartyColourClass("ube", partyMap), "party-neutral");
	assert.equal(resolvePartyColourClass("spd", partyMap), "party-neutral");
});

test("every coloured party key is a key the answers use", async () => {
	const list = path.resolve(pkgRoot, "../../packages/wahlen/src/wahlen/data/national_parties.toml");
	const { parties } = parseToml(await readFile(list, "utf8"));
	const keys = new Set(parties.map((entry) => entry.key));
	assert.deepEqual(
		KNOWN_PARTY_KEYS.filter((key) => !keys.has(key)),
		[],
	);
});

test("L1: blended strip dots clear >= 3:1 contrast for every party colour in both themes", async () => {
	const arbo = splitThemeBlocks(await readFile(tokensPath, "utf8"));
	const parties = splitThemeBlocks(await readFile(partyCssPath, "utf8"));
	const stripCss = await readFile(stripCssPath, "utf8");
	const dotRule = stripCss.match(/\.strip-dot\s*\{[^}]*\}/);
	assert.ok(dotRule, "places-strip.css must define .strip-dot");
	const opacityMatch = dotRule[0].match(/fill-opacity\s*:\s*([\d.]+)/);
	const alpha = opacityMatch ? Number.parseFloat(opacityMatch[1]) : 1;

	const keysToCheck = [...KNOWN_PARTY_KEYS, "neutral"];
	for (const theme of ["light", "dark"]) {
		const bg = arbo[theme].get("--arbo-surface");
		assert.ok(bg, `${theme}: missing --arbo-surface`);
		for (const key of keysToCheck) {
			const tokenName = `--wa-party-${key}`;
			const colour = parties[theme].get(tokenName);
			assert.ok(colour, `${theme}: missing ${tokenName}`);
			const blended = blendOver(colour, bg, alpha);
			const ratio = contrastRatio(blended, bg);
			assert.ok(
				ratio >= 3.0,
				`${theme}: .strip-dot ${tokenName} at fill-opacity ${alpha} over --arbo-surface has contrast ${ratio.toFixed(2)}:1 < 3.0:1`,
			);
		}
	}
});
