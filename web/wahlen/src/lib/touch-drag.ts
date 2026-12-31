// Pure touch-coordinate gesture classifier for YearsPicture horizontal drag.
// Reads screen pixel deltas only, never election figures.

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
