// Shared break-signature and deduplication helpers for LineChart groups.
// Zero arithmetic: compares break signatures and counts matches via arrays.

import { computeLineChartLayout } from "./chart-layout.ts";
import type { ChartLayoutOptions, ChartSeriesInput, LayoutBreak } from "./chart-types.ts";

/** Deterministic key for a chart's ordered break list (used to match a shared panel). */
export function chartBreakSignature(breaks: readonly LayoutBreak[]): string {
	return breaks
		.map((b) => `${b.number}|${b.fromDate}|${b.toDate}|${b.isShared ? "*" : b.seriesLabels.join(",")}|${b.reason}`)
		.join("||");
}

/** Find a non-empty break list shared identically by at least two charts in a group. */
export function findSharedChartBreaks(
	seriesLists: readonly (readonly ChartSeriesInput[])[],
	timelineDates?: readonly string[],
): { readonly breaks: readonly LayoutBreak[]; readonly signature: string } {
	if (seriesLists.length < 2) return { breaks: [], signature: "" };
	const opts: ChartLayoutOptions = {
		width: 460,
		height: 190,
		padLeft: 34,
		padRight: 172,
		padTop: 24,
		padBottom: 28,
		minLabelGap: 17,
		minTickGap: 36,
		timelineDates,
	};
	const groups = new Map<string, { breaks: readonly LayoutBreak[]; lists: (readonly ChartSeriesInput[])[] }>();
	for (const list of seriesLists) {
		const breaks = computeLineChartLayout(list, opts).breaks;
		if (breaks.length === 0) continue;
		const sig = chartBreakSignature(breaks);
		const hit = groups.get(sig);
		if (hit) hit.lists.push(list);
		else groups.set(sig, { breaks, lists: [list] });
	}
	let best: { sig: string; breaks: readonly LayoutBreak[]; size: number } | null = null;
	for (const [sig, entry] of groups) {
		if (entry.lists.length >= 2 && (!best || entry.lists.length > best.size)) {
			best = { sig, breaks: entry.breaks, size: entry.lists.length };
		}
	}
	return best ? { breaks: best.breaks, signature: best.sig } : { breaks: [], signature: "" };
}
