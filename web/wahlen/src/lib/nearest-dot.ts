// The one distance the chart script measures: from a tap to the dots on the
// screen. It reads positions only, never a figure.

/** The strip dot nearest to a point of the viewport, or null beyond 24 px. */
export function nearestDot(svg: SVGSVGElement, x: number, y: number): SVGGElement | null {
	let best: SVGGElement | null = null;
	let bestDistance = 24;
	for (const dot of svg.querySelectorAll<SVGGElement>("[data-strip-dot]")) {
		const box = dot.getBoundingClientRect();
		const distance = Math.hypot(box.left + box.width / 2 - x, box.top + box.height / 2 - y);
		if (distance < bestDistance) {
			best = dot;
			bestDistance = distance;
		}
	}
	return best;
}

/** Classify touch pointer movement so vertical scrolling stays native pan-y. */
export function classifyPointerMove(
	startX: number,
	startY: number,
	curX: number,
	curY: number,
): "horizontal" | "vertical" | "tap" {
	const dx = Math.abs(curX - startX);
	const dy = Math.abs(curY - startY);
	if (dy > 8 && dy > dx) return "vertical";
	if (dx > 8 && dx >= dy) return "horizontal";
	return "tap";
}
