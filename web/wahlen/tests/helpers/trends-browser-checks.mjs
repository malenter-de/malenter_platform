// Shared browser test helpers for ux-trends-browser.test.mjs:
// - recursive route discovery across built static dist directories
// - panel label overlap detector (Share, Change including .tp-clabel, All-in-one, and .tp-ref-item)
// - WCAG 2.1 blended contrast checker for .tp-cbar against its card surface.

import { readdir } from "node:fs/promises";
import path from "node:path";

/** Recursively discover every rendered HTML route under a directory prefix (e.g. "ort"). */
export async function collectRoutes(distDir, prefix) {
	const root = path.join(distDir, prefix);
	const routes = [];
	async function walk(dir) {
		let entries;
		try {
			entries = await readdir(dir, { withFileTypes: true });
		} catch {
			return;
		}
		for (const entry of entries) {
			const full = path.join(dir, entry.name);
			if (entry.isDirectory()) {
				await walk(full);
			} else if (entry.name === "index.html") {
				const rel = path.relative(distDir, dir).split(path.sep).join("/");
				routes.push(`/${rel}/`);
			}
		}
	}
	await walk(root);
	return routes.sort();
}

/** Browser JS expression measuring pairwise overlaps inside the active trend view. */
export function panelOverlapCheckExpr(view) {
	return `(() => {
		const overflow = document.documentElement.scrollWidth > document.documentElement.clientWidth;
		const activeView = document.querySelector('[data-trend-view="${view}"]');
		const hidden = activeView?.hasAttribute("hidden") ?? true;
		const stepper = document.querySelector("[data-trend-stepper]");
		const stepperHidden = stepper?.hasAttribute("hidden") ?? true;
		const overlaps = [];
		const rectsOverlap = (a, b) =>
			a.width > 1 &&
			b.width > 1 &&
			a.height > 1 &&
			b.height > 1 &&
			a.left < b.right - 1 &&
			b.left < a.right - 1 &&
			a.top < b.bottom - 1 &&
			b.top < a.bottom - 1;

		if ("${view}" !== "all") {
			for (const panel of activeView.querySelectorAll("[data-trend-panel], [data-trend-change-panel]")) {
				const els = [
					...panel.querySelectorAll(".tp-name, .tp-val:not([hidden]), .tp-ref-item, .tp-first-lb, .tp-xax span, .tp-clabel"),
				].filter((el) => {
					const cs = getComputedStyle(el);
					return cs.display !== "none" && cs.visibility !== "hidden" && el.getBoundingClientRect().width > 0;
				});
				const rects = els.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }));
				for (let i = 0; i < rects.length; i++) {
					for (let j = i + 1; j < rects.length; j++) {
						if (rectsOverlap(rects[i].r, rects[j].r)) {
							overlaps.push(rects[i].text + " <-> " + rects[j].text);
						}
					}
				}
			}
		} else {
			const svg = [...activeView.querySelectorAll("svg.line-chart-svg")].find(
				(s) => getComputedStyle(s).display !== "none",
			);
			if (svg) {
				const labels = [...svg.querySelectorAll("text.end-label, text.axis-label")].filter(
					(t) => t.getBoundingClientRect().width > 0,
				);
				const rects = labels.map((el) => ({ text: el.textContent.trim(), r: el.getBoundingClientRect() }));
				for (let i = 0; i < rects.length; i++) {
					for (let j = i + 1; j < rects.length; j++) {
						if (rectsOverlap(rects[i].r, rects[j].r)) {
							overlaps.push(rects[i].text + " <-> " + rects[j].text);
						}
					}
				}
			}
		}

		const cols =
			"${view}" === "share"
				? getComputedStyle(activeView.querySelector(".tp-grid")).gridTemplateColumns.split(" ").length
				: null;

		return { overflow, hidden, stepperHidden, overlaps, cols };
	})()`;
}

/** Browser JS expression computing WCAG 2.1 blended contrast for every visible .tp-cbar against its card surface. */
export function changeBarContrastExpr() {
	return `(() => {
		const canvas = document.createElement("canvas");
		canvas.width = 1;
		canvas.height = 1;
		const ctx = canvas.getContext("2d", { willReadFrequently: true });
		const toRgba = (cssColor) => {
			ctx.clearRect(0, 0, 1, 1);
			ctx.fillStyle = cssColor;
			ctx.fillRect(0, 0, 1, 1);
			const d = ctx.getImageData(0, 0, 1, 1).data;
			return [d[0], d[1], d[2], d[3] / 255];
		};
		const relLum = ([r, g, b]) => {
			const f = (c) => {
				const s = c / 255;
				return s <= 0.03928 ? s / 12.92 : ((s + 0.055) / 1.055) ** 2.4;
			};
			return 0.2126 * f(r) + 0.7152 * f(g) + 0.0722 * f(b);
		};
		const contrast = (c1, c2) => {
			const l1 = relLum(c1);
			const l2 = relLum(c2);
			return (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
		};
		const bars = [...document.querySelectorAll('[data-trend-view="change"] .tp-cbar')].filter(
			(el) => el.getBoundingClientRect().width > 0 && el.getBoundingClientRect().height > 0,
		);
		let minRatio = Infinity;
		const failures = [];
		for (const bar of bars) {
			const card = bar.closest(".arbo-surface") ?? document.body;
			const bg = toRgba(getComputedStyle(card).backgroundColor);
			const cs = getComputedStyle(bar);
			const fg = toRgba(cs.backgroundColor);
			const alpha = Number(cs.opacity) * fg[3];
			const blended = [
				fg[0] * alpha + bg[0] * (1 - alpha),
				fg[1] * alpha + bg[1] * (1 - alpha),
				fg[2] * alpha + bg[2] * (1 - alpha),
			];
			const ratio = Math.round(contrast(blended, bg) * 100) / 100;
			if (ratio < minRatio) minRatio = ratio;
			if (ratio < 3.0) {
				const panel = bar.closest("[data-trend-change-panel]")?.getAttribute("data-trend-change-panel") ?? "?";
				const yr = bar.getAttribute("data-trend-bar-year") ?? "?";
				failures.push({ panel, yr, ratio });
			}
		}
		return { count: bars.length, minRatio: Number.isFinite(minRatio) ? minRatio : 0, failures: failures.slice(0, 12) };
	})()`;
}
