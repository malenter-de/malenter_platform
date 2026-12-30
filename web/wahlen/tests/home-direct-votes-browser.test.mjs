// Live headless Chromium + axe-core verification for the Start page (`/`,
// `/en/`) and Direct Votes (`/abstimmungen/`, `/en/direct-votes/`):
// - Req 1: Phone order (next election -> places -> latest -> turnout -> council
//   -> earlier) and 1280 px side-by-side pairs (next+places, turnout+council)
// - Req 2: Phone first screen (375 x 812) shows next election in full and the
//   beginning of villages without scrolling
// - Req 4: Direct-vote bars use neutral patterns (no party colour, no green/red)
// - Req 7: 320, 375 and 1280 px in light & dark with zero overflow and zero
//   axe violations; works without script (`withoutScript`); print from dark
//   theme uses light ground & >= 4.5:1 SVG text; forced colours pass cleanly.

import assert from "node:assert/strict";
import { after, before, test } from "node:test";
import { ensureFixtureDist } from "./helpers/build.mjs";
import {
	findHeadlessChrome,
	launchCdpBrowser,
	loadAxeCoreSource,
	startStaticServer,
	withoutScript,
} from "./helpers/chrome.mjs";

const ROUTES = ["/", "/en/", "/abstimmungen/", "/en/direct-votes/"];

const chromeBin = findHeadlessChrome();
let server;
let browser;
let axeSource = null;

before(async () => {
	if (!chromeBin) return;
	const distDir = ensureFixtureDist();
	server = await startStaticServer(distDir);
	browser = await launchCdpBrowser(chromeBin);
	const loaded = await loadAxeCoreSource();
	axeSource = loaded?.source ?? null;
});

after(async () => {
	if (browser) await browser.close();
	if (server) await server.close();
});

async function runAxe(label, { skip = [] } = {}) {
	if (!axeSource) throw new Error("axe-core bundle not found");
	await browser.eval(`(() => { if (!window.axe) { ${axeSource} } })()`);
	const result = await browser.eval(`(async () => {
		const r = await window.axe.run(document, {
			runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "best-practice"] },
			rules: ${JSON.stringify(Object.fromEntries(skip.map((rule) => [rule, { enabled: false }])))},
		});
		return r.violations.map(v => ({
			id: v.id,
			impact: v.impact,
			help: v.help,
			nodes: v.nodes.slice(0, 3).map(n => n.html)
		}));
	})()`);
	assert.deepEqual(result, [], `${label}: axe-core found violations:\n${JSON.stringify(result, null, 2)}`);
}

test("Req 1 & Req 2: Start page phone order, first screen at 375x812, and 1280 px side-by-side pairs", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const route of ["/", "/en/"]) {
		await browser.setViewport(375, 812);
		await browser.goto(`${server.origin}${route}`);

		const phone = await browser.eval(`(() => {
			const rect = (sel) => {
				const el = document.querySelector(sel);
				if (!el) return null;
				const r = el.getBoundingClientRect();
				return { top: r.top, bottom: r.bottom, left: r.left, right: r.right, height: r.height };
			};
			const latestEl = document.querySelector("[data-latest-election]");
			const placesEl = document.querySelector("[data-home-places]");
			return {
				next: rect("[data-home-next-election]"),
				placesInsideLatest: Boolean(latestEl && placesEl && latestEl.contains(placesEl)),
				latest: rect("[data-latest-election]"),
				turnout: rect("[data-home-turnout-card]"),
				trend: rect("[data-home-trend-card]"),
				council: rect("[data-home-council]"),
				earlier: rect("[data-earlier-elections]"),
			};
		})()`);

		assert.ok(
			phone.next && phone.placesInsideLatest && phone.latest && phone.turnout && phone.council && phone.earlier,
			`${route}: missing Start sections`,
		);

		// Strict phone vertical order (P1 Req 4):
		// slim next strip -> latest election (with place picker inside) -> other elections -> turnout -> trend -> council
		assert.ok(phone.next.top < phone.latest.top, `${route}: slim next strip must precede latest on phone`);
		assert.ok(phone.latest.top < phone.earlier.top, `${route}: latest must precede other elections on phone`);
		assert.ok(phone.earlier.top < phone.turnout.top, `${route}: other elections must precede turnout on phone`);
		if (phone.trend) {
			assert.ok(phone.turnout.top < phone.trend.top, `${route}: turnout must precede trend on phone`);
			assert.ok(phone.trend.top < phone.council.top, `${route}: trend must precede council on phone`);
		} else {
			assert.ok(phone.turnout.top < phone.council.top, `${route}: turnout must precede council on phone`);
		}

		// First screen (375 x 812) shows the slim next strip and the beginning of the latest election
		assert.ok(
			phone.next.top >= 0 && phone.next.bottom <= 812 && phone.next.height <= 120,
			`${route}: slim next strip must stay compact in first screen (375x812), got height=${phone.next.height.toFixed(1)}`,
		);
		assert.ok(
			phone.latest.top < 812,
			`${route}: latest election must begin inside the first screen at 375x812, got latest.top=${phone.latest.top.toFixed(1)}`,
		);

		// 1280 px desktop: latest on the left beside right rail (other elections + turnout); council full width below
		await browser.setViewport(1280, 900);
		const desktop = await browser.eval(`(() => {
			const rect = (sel) => {
				const r = document.querySelector(sel).getBoundingClientRect();
				return { top: r.top, bottom: r.bottom, left: r.left, right: r.right };
			};
			return {
				latest: rect("[data-latest-election]"),
				earlier: rect("[data-earlier-elections]"),
				turnout: rect("[data-home-turnout-card]"),
				council: rect("[data-home-council]"),
			};
		})()`);

		assert.ok(
			Math.abs(desktop.latest.top - desktop.earlier.top) <= 4 && desktop.earlier.left >= desktop.latest.right,
			`${route} @1280: latest election and right rail must stand side by side`,
		);
		assert.ok(
			desktop.turnout.top >= desktop.earlier.bottom - 2 && Math.abs(desktop.turnout.left - desktop.earlier.left) <= 4,
			`${route} @1280: turnout must sit under other elections in the right rail`,
		);
		assert.ok(
			desktop.council.top >= desktop.latest.bottom - 2,
			`${route} @1280: council card must sit below the top grid`,
		);

		// Req 6, Review 2 L7, Round 3 #9: single party list on Start, source box type >= 0.75rem (12px),
		// and "Termine ›" / "Dates ›" link keeps the same trailing-arrow space as .text-link.
		const startExtras = await browser.eval(`(() => {
			const partyLists = document.querySelectorAll("[data-party-rows]").length;
			const sourceSmall = [];
			for (const el of document.querySelectorAll("[data-source-notice] *")) {
				if (el.children.length > 0 && !el.classList.contains("source-hash")) continue;
				const text = el.textContent?.trim() ?? "";
				if (!text) continue;
				const px = Number.parseFloat(getComputedStyle(el).fontSize);
				if (px < 12) sourceSmall.push({ cls: el.className, px });
			}
			const nextLink = document.querySelector("[data-home-next-dates-link]");
			const arrow = nextLink?.querySelector("span[aria-hidden='true']");
			const arrowPad = arrow ? Number.parseFloat(getComputedStyle(arrow).paddingInlineStart) : 0;
			return {
				partyLists,
				sourceSmall,
				nextHasTextLink: Boolean(nextLink?.classList.contains("text-link")),
				arrowPad,
			};
		})()`);
		assert.equal(startExtras.partyLists, 1, `${route}: party list must appear exactly once on Start`);
		assert.deepEqual(
			startExtras.sourceSmall,
			[],
			`${route}: L7 source box type must be >= 0.75rem (12px) everywhere, got ${JSON.stringify(startExtras.sourceSmall)}`,
		);
		assert.equal(
			startExtras.nextHasTextLink && startExtras.arrowPad >= 2,
			true,
			`${route}: Round 3 #9 next-election dates link must share .text-link spacing before › (pad=${startExtras.arrowPad})`,
		);
	}
});

test("H1, L3 & Req 3: Start SVG text stays >= 11 px without clipping across 320..1280 px and 375 px height stays < 5000 px", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const route of ["/", "/en/"]) {
		const tooSmall = [];
		const clipped = [];
		for (const width of [320, 375, 896, 1024, 1280]) {
			await browser.setViewport(width, 900);
			await browser.goto(`${server.origin}${route}`);
			const audit = await browser.eval(`(() => {
				const small = [];
				const clip = [];
				for (const textEl of document.querySelectorAll("main svg text")) {
					const svg = textEl.ownerSVGElement;
					if (!svg || getComputedStyle(svg).display === "none") continue;
					const svgRect = svg.getBoundingClientRect();
					const r = textEl.getBoundingClientRect();
					if (svgRect.width <= 0 || r.width <= 0) continue;
					const ctm = svg.getScreenCTM();
					const scale = ctm ? ctm.a : svgRect.width / svg.viewBox.baseVal.width;
					const px = +(Number.parseFloat(getComputedStyle(textEl).fontSize) * scale).toFixed(1);
					if (px < 11) {
						small.push({ width: window.innerWidth, text: textEl.textContent.trim(), px });
					}
					if (r.right > svgRect.right + 2 || r.left < svgRect.left - 2) {
						clip.push({ width: window.innerWidth, text: textEl.textContent.trim() });
					}
				}
				return {
					scrollHeight: document.documentElement.scrollHeight,
					small,
					clip,
				};
			})()`);
			if (width === 375) {
				assert.ok(
					audit.scrollHeight < 5000,
					`${route} @375px: expected scrollHeight < 5000 px, got ${audit.scrollHeight} px`,
				);
			}
			tooSmall.push(...audit.small);
			clipped.push(...audit.clip);
		}
		assert.deepEqual(tooSmall, [], `${route}: SVG text below 11 px:\n${JSON.stringify(tooSmall.slice(0, 10))}`);
		assert.deepEqual(clipped, [], `${route}: clipped SVG text:\n${JSON.stringify(clipped.slice(0, 10))}`);
	}
});

test("Req 4: direct-vote bars use neutral non-green, non-red pattern fills in light & dark", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await browser.setViewport(1280, 900);
	for (const theme of ["light", "dark"]) {
		await browser.goto(`${server.origin}/abstimmungen/`);
		await browser.eval(`(() => {
			document.documentElement.dataset.theme = ${JSON.stringify(theme)};
			return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
		})()`);

		const bars = await browser.eval(`(() => {
			const ctx = document.createElement("canvas").getContext("2d");
			const toRgb = (cssColor) => {
				ctx.fillStyle = "#000000";
				ctx.fillStyle = cssColor;
				ctx.clearRect(0, 0, 1, 1);
				ctx.fillRect(0, 0, 1, 1);
				const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
				return [r, g, b];
			};
			return [...document.querySelectorAll(".dv-bar-row")].map((row) => {
				const fill = row.querySelector(".dv-bar-fill");
				const cs = getComputedStyle(fill);
				return {
					pattern: row.getAttribute("data-dv-pattern"),
					bg: toRgb(cs.backgroundColor),
					bgImage: cs.backgroundImage,
				};
			});
		})()`);

		assert.ok(bars.length >= 4, `${theme}: expected direct-vote bars`);
		for (const bar of bars) {
			assert.ok(bar.bg, `${theme}: bar missing RGB background`);
			const [r, g, b] = bar.bg;
			const chroma = Math.max(r, g, b) - Math.min(r, g, b);
			assert.ok(
				chroma <= 45,
				`${theme}: direct-vote bar colour rgb(${r},${g},${b}) looks chromatic (chroma=${chroma}); expected neutral slate`,
			);
			assert.ok(
				g - r < 25 && r - g < 25,
				`${theme}: direct-vote bar colour rgb(${r},${g},${b}) must not be green or red`,
			);
		}
		const boxes = await browser.eval(`(() =>
			[...document.querySelectorAll("[data-direct-vote-bars]")].map((box) =>
				[...box.querySelectorAll(".dv-bar-fill")].map((el) => getComputedStyle(el).backgroundImage))
		)()`);
		assert.ok(
			boxes.some((images) => images.length >= 3),
			`${theme}: expected a result with three options`,
		);
		for (const images of boxes) {
			assert.equal(new Set(images).size, images.length, `${theme}: two options of one result share a pattern`);
		}

		const stepListStyles = await browser.eval(`(() =>
			[...document.querySelectorAll(".dv-steps")].map((ol) => getComputedStyle(ol).listStyleType)
		)()`);
		assert.ok(stepListStyles.length >= 2, `${theme}: expected rules step lists`);
		for (const style of stepListStyles) {
			assert.equal(style, "decimal", `${theme}: direct-vote rules steps must render decimal numbers`);
		}
	}
});

test("Req 7: Start and Direct Votes have zero overflow and zero axe violations at 320, 375 and 1280 px in light & dark", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	for (const theme of ["light", "dark"]) {
		for (const width of [320, 375, 1280]) {
			await browser.setViewport(width, 900);
			for (const route of ROUTES) {
				await browser.goto(`${server.origin}${route}`);
				await browser.eval(`(() => {
					document.documentElement.dataset.theme = ${JSON.stringify(theme)};
					return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
				})()`);

				const metrics = await browser.eval(`(() => ({
					scrollWidth: document.documentElement.scrollWidth,
					clientWidth: document.documentElement.clientWidth
				}))()`);
				assert.ok(
					metrics.scrollWidth <= metrics.clientWidth,
					`${route} (${theme} @ ${width}px): horizontal overflow (${metrics.scrollWidth} > ${metrics.clientWidth})`,
				);

				await runAxe(`${route} (${theme} @ ${width}px)`);
			}
		}
	}
});

test("Req 7: Start and Direct Votes work without JavaScript (withoutScript)", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	await withoutScript(browser, async (page) => {
		await page.setViewport(375, 812);
		for (const route of ROUTES) {
			await page.goto(`${server.origin}${route}`);
			const state = await page.eval(`(() => {
				const toggles = [...document.querySelectorAll("button.theme-toggle")];
				return {
					overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
					togglesHidden: toggles.every((el) => getComputedStyle(el).display === "none"),
					hasMainText: (document.querySelector("main")?.textContent?.trim().length ?? 0) > 100,
				};
			})()`);
			assert.equal(state.overflow, false, `${route} (no-JS): horizontal overflow`);
			assert.equal(state.togglesHidden, true, `${route} (no-JS): theme toggle must stay hidden`);
			assert.equal(state.hasMainText, true, `${route} (no-JS): main content must render`);
		}
	});
});

test("Req 7 & Council M1: Start and Direct Votes print light with >= 4.5:1 SVG text from dark theme and pass forced colours", async (t) => {
	if (!chromeBin) {
		t.skip("No headless Chromium binary available");
		return;
	}

	const checkRoutes = ["/", "/abstimmungen/"];
	await browser.setViewport(1280, 900);

	// Print from dark theme
	for (const route of checkRoutes) {
		await browser.goto(`${server.origin}${route}`);
		await browser.eval(`(() => {
			document.documentElement.dataset.theme = "dark";
			return new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
		})()`);
		await browser.send("Emulation.setEmulatedMedia", { media: "print", features: [] });
		try {
			const audit = await browser.eval(`(() => {
				const ctx = document.createElement("canvas").getContext("2d");
				const toRgb = (cssColor) => {
					ctx.fillStyle = "#ffffff";
					ctx.fillRect(0, 0, 1, 1);
					ctx.fillStyle = cssColor;
					ctx.fillRect(0, 0, 1, 1);
					const [r, g, b] = ctx.getImageData(0, 0, 1, 1).data;
					return [r, g, b];
				};
				const relLum = ([r, g, b]) => {
					const c = [r, g, b].map((v) => {
						const x = v / 255;
						return x <= 0.03928 ? x / 12.92 : ((x + 0.055) / 1.055) ** 2.4;
					});
					return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2];
				};
				const bg = toRgb(getComputedStyle(document.body).backgroundColor);
				const svgTexts = [...document.querySelectorAll("svg text")]
					.filter((el) => {
						const r = el.getBoundingClientRect();
						return r.width > 0 && r.height > 0 && getComputedStyle(el).display !== "none";
					})
					.map((el) => {
						const fill = toRgb(getComputedStyle(el).fill);
						const ratio = 1.05 / (relLum(fill) + 0.05);
						return { text: el.textContent.trim(), ratio: Number(ratio.toFixed(2)) };
					});
				return { bgLum: relLum(bg), svgTexts };
			})()`);
			assert.ok(audit.bgLum >= 0.9, `${route} print-from-dark: expected white/light ground, got lum=${audit.bgLum}`);
			for (const entry of audit.svgTexts) {
				assert.ok(
					entry.ratio >= 4.5,
					`${route} print-from-dark: SVG text "${entry.text}" contrast ${entry.ratio}:1 < 4.5:1 against white`,
				);
			}
			if (route === "/") {
				const border = `getComputedStyle(document.querySelector(".pr-bar-rail")).borderLeftColor`;
				const fromDark = await browser.eval(border);
				await browser.eval(`document.documentElement.dataset.theme = "light"`);
				assert.equal(fromDark, await browser.eval(border), "bar tracks must print alike from both themes");
			}
			if (route === "/abstimmungen/") {
				const adjustments = await browser.eval(
					`[...document.querySelectorAll(".dv-bar-fill, .dv-swatch")].map((el) => getComputedStyle(el).printColorAdjust)`,
				);
				assert.ok(adjustments.length >= 8, "expected direct-vote bars and swatches in print");
				assert.ok(
					adjustments.every((val) => val === "exact"),
					`M1: direct-vote bars and swatches must preserve patterns in print (print-color-adjust: ${[...new Set(adjustments)]})`,
				);
			}
		} finally {
			await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
		}
	}

	// Forced colours (light & dark): overflow, axe, text readability, and preserved bar/swatch patterns.
	for (const scheme of ["light", "dark"]) {
		await browser.send("Emulation.setEmulatedMedia", {
			media: "screen",
			features: [
				{ name: "forced-colors", value: "active" },
				{ name: "prefers-color-scheme", value: scheme },
			],
		});
		try {
			for (const route of checkRoutes) {
				await browser.goto(`${server.origin}${route}`);
				await runAxe(`${route} (forced-colors ${scheme})`, { skip: ["color-contrast"] });
				const fc = await browser.eval(`(() => {
					const lum = (rgb) => rgb.match(/[\\d.]+/g).slice(0, 3).map(Number)
						.map((v) => v / 255).map((v) => (v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4))
						.reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
					const canvas = lum(getComputedStyle(document.body).backgroundColor);
					const unreadable = [...document.querySelectorAll("body *")]
						.filter((el) => [...el.childNodes].some((n) => n.nodeType === 3 && n.textContent.trim()))
						.filter((el) => el.checkVisibility() && getComputedStyle(el).forcedColorAdjust === "auto" && !el.closest("script,style,noscript,svg"))
						.map((el) => [el.outerHTML.slice(0, 80), lum(getComputedStyle(el).color)])
						.map(([html, fg]) => [html, (Math.max(fg, canvas) + 0.05) / (Math.min(fg, canvas) + 0.05)])
						.filter(([, ratio]) => ratio < 4.5);
					const dvPreserved = [...document.querySelectorAll(".dv-bar-fill, .dv-swatch")].every(
						(el) => getComputedStyle(el).forcedColorAdjust === "none",
					);
					return {
						overflow: document.documentElement.scrollWidth > document.documentElement.clientWidth,
						unreadable,
						dvPreserved,
					};
				})()`);
				assert.equal(fc.overflow, false, `${route} (forced-colors ${scheme}): horizontal overflow`);
				assert.deepEqual(fc.unreadable, [], `${route} (forced-colors ${scheme}): text below 4.5:1`);
				assert.equal(fc.dvPreserved, true, `${route} (forced-colors ${scheme}): direct-vote bar/swatch patterns lost`);
			}
		} finally {
			await browser.send("Emulation.setEmulatedMedia", { media: "", features: [] });
		}
	}
});
