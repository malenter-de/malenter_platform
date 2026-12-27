// Lightweight HTML & RFC 4180 CSV parser for built council and coming-elections
// pages, used by tests/council-dates-build.test.mjs to verify every rendered
// table cell, list item, date, link href, and CSV row against fixture JSON.

const NAMED_ENTITIES = {
	"&amp;": "&",
	"&lt;": "<",
	"&gt;": ">",
	"&quot;": '"',
	"&#39;": "'",
	"&apos;": "'",
	"&ndash;": "–",
	"&mdash;": "—",
	"&nbsp;": " ",
};

export function decodeHtml(raw) {
	return raw
		.replace(/&(?:amp|lt|gt|quot|apos|ndash|mdash|nbsp|#39);/g, (m) => NAMED_ENTITIES[m] ?? m)
		.replace(/&#(\d+);/g, (_, n) => String.fromCodePoint(Number(n)))
		.replace(/&#x([0-9a-fA-F]+);/g, (_, h) => String.fromCodePoint(Number.parseInt(h, 16)));
}

/** Visible text of an HTML fragment (strips `.sr-only`, hidden term popovers/fallbacks, and tags). */
export function visibleText(fragment) {
	const cleaned = fragment
		.replace(/<span[^>]*class="[^"]*\bsr-only\b[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
		.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
		.replace(/<a[^>]*data-term-fallback="[^"]*"[^>]*>[\s\S]*?<\/a>/g, "")
		.replace(/<span[^>]*data-term="[^"]*"[^>]*>\s*<button[^>]*>([\s\S]*?)<\/button>\s*<\/span>/g, (_, label) =>
			label.trim(),
		);
	return decodeHtml(cleaned.replace(/<[^>]+>/g, " "))
		.replace(/\s+/g, " ")
		.trim();
}

function firstAttr(fragment, tag, attr) {
	const m = fragment.match(new RegExp(`<${tag}\\b[^>]*\\b${attr}="([^"]*)"`, "i"));
	return m ? decodeHtml(m[1]) : null;
}

/** Parse RFC 4180 CSV text (with optional UTF-8 BOM) into string rows. */
export function parseCsv(rawText) {
	const text = rawText.startsWith("\uFEFF") ? rawText.slice(1) : rawText;
	const rows = [];
	let row = [];
	let cell = "";
	let inQuotes = false;

	for (let i = 0; i < text.length; i++) {
		const ch = text[i];
		if (inQuotes) {
			if (ch === '"' && text[i + 1] === '"') {
				cell += '"';
				i++;
			} else if (ch === '"') {
				inQuotes = false;
			} else {
				cell += ch;
			}
		} else if (ch === '"') {
			inQuotes = true;
		} else if (ch === ",") {
			row.push(cell);
			cell = "";
		} else if (ch === "\r" && text[i + 1] === "\n") {
			row.push(cell);
			rows.push(row);
			row = [];
			cell = "";
			i++;
		} else if (ch === "\n") {
			row.push(cell);
			rows.push(row);
			row = [];
			cell = "";
		} else {
			cell += ch;
		}
	}
	if (cell.length > 0 || row.length > 0) {
		row.push(cell);
		rows.push(row);
	}
	return rows;
}

/** Read the council seats table rows and decoded CSV rows from built council HTML. */
export function parseCouncilSeatsSection(html) {
	const section = html.match(/data-council-seats[\s\S]*?<p[^>]*class="[^"]*\bcsv-bar\b[^"]*"[\s\S]*?<\/p>/)?.[0] ?? "";
	const tbody = section.match(/<table[^>]*data-council-seats-table[\s\S]*?<tbody[^>]*>([\s\S]*?)<\/tbody>/)?.[1] ?? "";
	const rows = [...tbody.matchAll(/<tr\b[^>]*data-council-seat-row="([^"]*)"[^>]*>([\s\S]*?)<\/tr>/g)].map((m) => {
		const body = m[2];
		const th = body.match(/<th\b[^>]*>([\s\S]*?)<\/th>/)?.[1] ?? "";
		const tds = [...body.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((td) => visibleText(td[1]));
		return {
			group: visibleText(th),
			seats: tds[0] ?? "",
			directSeats: tds.length > 1 ? tds[1] : null,
		};
	});

	const csvMatch = section.match(/<a\b[^>]*href="(data:text\/csv;charset=utf-8,[^"]*)"[^>]*data-csv-download/i);
	const csvHref = csvMatch ? decodeHtml(csvMatch[1]) : null;
	const csvText = csvHref ? decodeURIComponent(csvHref.slice("data:text/csv;charset=utf-8,".length)) : "";
	const csvRows = csvHref ? parseCsv(csvText) : [];
	return { rows, csvHref, csvRows };
}

/** Read every member row from the built council page's members table. */
export function parseCouncilMembersTable(html) {
	const section = html.match(/data-council-members[\s\S]*?<\/section>\s*<\/div>\s*<\/section>/)?.[0] ?? "";
	const tbody = section.match(/<tbody[^>]*>([\s\S]*?)<\/tbody>/)?.[1] ?? "";
	return [...tbody.matchAll(/<tr\b[^>]*data-council-member="([^"]*)"[^>]*>([\s\S]*?)<\/tr>/g)].map((m) => {
		const body = m[2];
		const th = body.match(/<th\b[^>]*>([\s\S]*?)<\/th>/)?.[1] ?? "";
		const tds = [...body.matchAll(/<td\b[^>]*>([\s\S]*?)<\/td>/g)].map((td) => td[1]);
		return {
			name: visibleText(th),
			profileHref: firstAttr(th, "a", "href"),
			group: visibleText(tds[0] ?? ""),
			role: visibleText(tds[1] ?? ""),
			sinceText: visibleText(tds[2] ?? ""),
			sinceIso: firstAttr(tds[2] ?? "", "time", "datetime"),
			sinceHref: firstAttr(tds[2] ?? "", "a", "href"),
		};
	});
}

/** Read every change item from the built council page. */
export function parseCouncilChanges(html) {
	const section = html.match(/data-council-changes[\s\S]*?<\/section>/)?.[0] ?? "";
	return [...section.matchAll(/<li\b[^>]*data-council-change="[^"]*"[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
		const body = m[1];
		const dateSpan = body.match(/<span[^>]*class="[^"]*\bchange-date\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const groupSpan = body.match(/<span[^>]*class="[^"]*\bgroup-pill\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const noteP = body.match(/<p[^>]*class="[^"]*\bchange-note\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? null;
		return {
			dateText: visibleText(dateSpan),
			dateIso: firstAttr(dateSpan, "time", "datetime"),
			group: visibleText(groupSpan),
			sourceHref: firstAttr(body, "a", "href"),
			note: noteP ? visibleText(noteP) : null,
		};
	});
}

/** Read every earlier council entry and its group chips from the built council page. */
export function parseEarlierCouncils(html) {
	const section = html.match(/data-council-earlier[\s\S]*?<\/section>/)?.[0] ?? "";
	return [
		...section.matchAll(
			/<li\b[^>]*data-earlier-council="([^"]*)"[^>]*>([\s\S]*?)<\/li>(?=\s*(?:<li\b[^>]*data-earlier-council|<\/ol>))/g,
		),
	].map((m) => {
		const body = m[2];
		const totalSpan = body.match(/<span[^>]*class="[^"]*\bearlier-total\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const groups = [...body.matchAll(/<li\b[^>]*class="[^"]*\bearlier-group-chip\b[^"]*"[^>]*>([\s\S]*?)<\/li>/g)].map(
			(gm) => {
				const chip = gm[1];
				const seats = visibleText(chip.match(/<strong[^>]*>([\s\S]*?)<\/strong>/)?.[1] ?? "");
				const withoutStrong = chip.replace(/<strong[^>]*>[\s\S]*?<\/strong>/g, "");
				return { name: visibleText(withoutStrong), seats };
			},
		);
		const sourceP = body.match(/<p[^>]*class="[^"]*\bearlier-source\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		return {
			year: m[1],
			totalText: visibleText(totalSpan),
			groups,
			sourceHref: firstAttr(sourceP, "a", "href"),
		};
	});
}

/** Read the members contact-details sentence from the built council page. */
export function parseMembersContactNote(html) {
	const m = html.match(/<p[^>]*data-members-contact-note[^>]*>([\s\S]*?)<\/p>/);
	return m ? visibleText(m[1]) : null;
}

/** Read every elsewhere card (level, heading, title, href) from the built council page. */
export function parseCouncilElsewhere(html) {
	const section = html.match(/data-council-elsewhere[\s\S]*?<\/section>/)?.[0] ?? "";
	return [...section.matchAll(/<li\b[^>]*data-elsewhere-level="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
		const body = m[2];
		const levelP = body.match(/<p[^>]*class="[^"]*\belsewhere-level\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const titleH3 = body.match(/<h3[^>]*class="[^"]*\belsewhere-title\b[^"]*"[^>]*>([\s\S]*?)<\/h3>/)?.[1] ?? "";
		return {
			level: m[1],
			levelLabel: visibleText(levelP),
			title: visibleText(titleH3),
			href: firstAttr(body, "a", "href"),
		};
	});
}

/** Read every coming election card from the built dates page. */
export function parseComingEntries(html) {
	const list = html.match(/<ol[^>]*data-coming-list[\s\S]*?<\/ol>/)?.[0] ?? "";
	return [
		...list.matchAll(/<li\b[^>]*data-coming-entry="[^"]*"[^>]*data-certainty="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g),
	].map((m) => {
		const body = m[2];
		const badgeSpan = body.match(/<span[^>]*data-certainty-badge[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const titleH2 = body.match(/<h2[^>]*class="[^"]*\bcoming-title\b[^"]*"[^>]*>([\s\S]*?)<\/h2>/)?.[1] ?? "";
		const whenP = body.match(/<p[^>]*class="[^"]*\bcoming-when\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const detailP =
			body.match(/<p[^>]*class="[^"]*\b(?:coming-note|coming-certainty-explain)\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ??
			"";
		const checkedSpan = body.match(/<span[^>]*class="[^"]*\bcoming-checked\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const metaDiv = body.match(/<div[^>]*class="[^"]*\bcoming-meta\b[^"]*"[^>]*>([\s\S]*?)<\/div>/)?.[1] ?? "";
		return {
			certainty: m[1],
			certaintyBadge: visibleText(badgeSpan),
			title: visibleText(titleH2),
			when: visibleText(whenP),
			whenIso: firstAttr(whenP, "time", "datetime"),
			detailText: visibleText(detailP),
			checkedText: visibleText(checkedSpan),
			sourceHref: firstAttr(metaDiv, "a", "href"),
		};
	});
}
