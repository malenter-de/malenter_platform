// Zero-JS inline `data:text/csv` download URL helper shared across portals.

/**
 * Encode CSV text as a `data:text/csv;charset=utf-8,...` download URL so a
 * table download needs no server file and works without JavaScript. Keeps RFC
 * 2397 safe delimiters (`,`, `;`, `:`, `/`, `(`, `)`, `+`) unencoded to avoid
 * 3x percent-encoding bloat while staying 100% decodeURIComponent()-compatible.
 */
export function csvDataHref(csv: string): string {
	return `data:text/csv;charset=utf-8,${encodeURIComponent(csv).replace(/%(?:2C|3B|3A|2F|28|29|2B)/g, (m) =>
		String.fromCharCode(Number.parseInt(m.slice(1), 16)),
	)}`;
}
