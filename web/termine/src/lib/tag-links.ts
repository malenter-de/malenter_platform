// Progressive enhancement for static pages (event detail and month archive):
// Without JavaScript, tags stay plain text <span> elements so a no-script
// visitor never meets a filter link that cannot filter. When script runs, each
// span carrying a validated same-origin `data-tag-href` upgrades to an <a> link.

const SAFE_TAG_HREF_RE = /^(?:\/|\/en\/)\?thema=[a-z0-9-]+$/;

/** Upgrade static plain-text tag spans into links to the filtered list when JS runs. */
export function enhanceTagLinks(root: ParentNode = document): void {
	const nodes = root.querySelectorAll<HTMLElement>("span[data-event-tag][data-tag-href]");
	for (const span of nodes) {
		const href = span.getAttribute("data-tag-href") ?? "";
		const slug = span.getAttribute("data-event-tag") ?? "";
		if (!slug || !SAFE_TAG_HREF_RE.test(href)) continue;
		const link = document.createElement("a");
		link.className = "cal-tag cal-tag-link";
		link.setAttribute("href", href);
		link.setAttribute("data-event-tag", slug);
		link.textContent = span.textContent;
		span.replaceWith(link);
	}
}
