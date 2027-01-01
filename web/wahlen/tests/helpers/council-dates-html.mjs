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
		.replace(/<span[^>]*aria-hidden="true"[^>]*>[\s\S]*?<\/span>/g, "")
		.replace(/<span[^>]*class="[^"]*\bsr-only\b[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
		.replace(/<span[^>]*data-term-popover="[^"]*"[^>]*>[\s\S]*?<\/span>/g, "")
		.replace(/<a[^>]*data-term-fallback="[^"]*"[^>]*>[\s\S]*?<\/a>/g, "")
		.replace(/<span[^>]*data-term="[^"]*"[^>]*>\s*<button[^>]*>([\s\S]*?)<\/button>\s*<\/span>/g, (_, label) =>
			label.trim(),
		);
	return decodeHtml(cleaned.replace(/<[^>]+>/g, " "))
		.replace(/\u2060/g, "")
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

/** Read the council seat legend rows and decoded CSV rows from built council HTML. */
export function parseCouncilSeatsSection(html) {
	const section = html.match(/data-council-seats[\s\S]*?<\/section>/)?.[0] ?? "";
	const legend = section.match(/<ul[^>]*data-hemicycle-legend[\s\S]*?<\/ul>/)?.[0] ?? "";
	const rows = [...legend.matchAll(/<li\b[^>]*data-council-seat-row="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
		const body = m[2];
		const nameSpan = body.match(/<span[^>]*class="[^"]*\blegend-name\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const seatsStrong = body.match(/<strong[^>]*>([\s\S]*?)<\/strong>/)?.[1] ?? "";
		const changeSpan = body.match(/<span[^>]*class="[^"]*\blegend-change\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? null;
		return {
			group: visibleText(nameSpan),
			currentSeats: visibleText(seatsStrong),
			changeText: changeSpan ? visibleText(changeSpan) : null,
		};
	});

	const csvMatch = section.match(/<a\b[^>]*href="(data:text\/csv;charset=utf-8,[^"]*)"[^>]*data-csv-download/i);
	const csvHref = csvMatch ? decodeHtml(csvMatch[1]) : null;
	const csvText = csvHref ? decodeURIComponent(csvHref.slice("data:text/csv;charset=utf-8,".length)) : "";
	const csvRows = csvHref ? parseCsv(csvText) : [];
	return { rows, csvHref, csvRows };
}

/** Read every grouped member line from the built council page. */
export function parseCouncilMembersList(html) {
	const section = html.match(/data-council-members[\s\S]*?<\/section>/)?.[0] ?? "";
	const out = [];
	const groupBlocks = [
		...section.matchAll(
			/<div[^>]*class="[^"]*\bmember-group\b[^"]*"[^>]*data-member-group="([^"]*)"[^>]*>([\s\S]*?)<\/ul>\s*<\/div>/g,
		),
	];
	for (const [, groupName, block] of groupBlocks) {
		for (const m of block.matchAll(/<li\b[^>]*data-council-member="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)) {
			const body = m[2];
			const nameHtml = body.split(/<span[^>]*class="[^"]*\bmember-sub\b/)[0] ?? "";
			const subHtml = body.includes("member-sub")
				? `<span${body.split(/<span(?=[^>]*class="[^"]*\bmember-sub\b)/)[1] ?? ""}`
				: "";
			out.push({
				name: visibleText(nameHtml),
				profileHref: firstAttr(nameHtml, "a", "href"),
				group: decodeHtml(groupName),
				subText: visibleText(subHtml),
				sinceIso: firstAttr(subHtml, "time", "datetime"),
				sinceHref: firstAttr(subHtml, "a", "href"),
			});
		}
	}
	return out;
}

/** Read inline council change items merged inside the members section. */
export function parseCouncilChanges(html) {
	const section = html.match(/data-council-members[\s\S]*?<\/section>/)?.[0] ?? "";
	return [...section.matchAll(/<li\b[^>]*data-council-change="[^"]*"[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
		const body = m[1];
		const noteSpan =
			body.match(/<span[^>]*class="[^"]*\bchange-inline-note\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? null;
		return {
			text: visibleText(body),
			dateIso: firstAttr(body, "time", "datetime"),
			sourceHref: firstAttr(body, "a", "href"),
			note: noteSpan ? visibleText(noteSpan).replace(/^—\s*/, "") : null,
		};
	});
}

/** Read every earlier council strip and its screen-reader seat breakdown from the built council page. */
export function parseEarlierCouncils(html) {
	const section = html.match(/data-council-earlier[\s\S]*?<\/section>/)?.[0] ?? "";
	return [...section.matchAll(/<li\b[^>]*data-earlier-council="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g)].map((m) => {
		const body = m[2];
		const titleP = body.match(/<p[^>]*class="[^"]*\bstrip-title\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const srP = body.match(/<p[^>]*class="[^"]*\bsr-only\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const groups = decodeHtml(srP)
			.split(",")
			.map((part) => part.trim())
			.filter(Boolean)
			.map((part) => {
				const idx = part.lastIndexOf(" ");
				return { name: part.slice(0, idx), seats: part.slice(idx + 1) };
			});
		return {
			year: m[1],
			titleText: visibleText(titleP),
			groups,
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
		const levelSpan = body.match(/<span[^>]*class="[^"]*\belsewhere-level\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const linkA = body.match(/<a\b[^>]*class="[^"]*\belsewhere-link\b[^"]*"[^>]*>([\s\S]*?)<\/a>/)?.[0] ?? "";
		return {
			level: m[1],
			levelLabel: visibleText(levelSpan),
			title: visibleText(linkA),
			href: firstAttr(linkA, "a", "href"),
		};
	});
}

/** Read every coming election row from the built dates page and its source fold. */
export function parseComingEntries(html) {
	const list = html.match(/<ol[^>]*data-coming-list[\s\S]*?<\/ol>/)?.[0] ?? "";
	const sourceFold = html.match(/<aside[^>]*data-source-notice[\s\S]*?<\/aside>/)?.[0] ?? "";
	const sourceRows = [
		...sourceFold.matchAll(/<li[^>]*class="[^"]*\bcoming-source-row\b[^"]*"[^>]*>([\s\S]*?)<\/li>/g),
	].map((m) => ({
		checkedText: visibleText(
			m[1].match(/<span[^>]*class="[^"]*\bcoming-source-checked\b[^"]*"[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "",
		),
		sourceHref: firstAttr(m[1], "a", "href"),
	}));
	return [
		...list.matchAll(/<li\b[^>]*data-coming-entry="[^"]*"[^>]*data-certainty="([^"]*)"[^>]*>([\s\S]*?)<\/li>/g),
	].map((m, idx) => {
		const body = m[2];
		const badgeSpan = body.match(/<span[^>]*data-certainty-badge[^>]*>([\s\S]*?)<\/span>/)?.[1] ?? "";
		const titleH2 = body.match(/<h2[^>]*class="[^"]*\bcoming-title\b[^"]*"[^>]*>([\s\S]*?)<\/h2>/)?.[1] ?? "";
		const whenP = body.match(/<p[^>]*class="[^"]*\bcoming-when\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ?? "";
		const detailP =
			body.match(/<p[^>]*class="[^"]*\b(?:coming-note|coming-certainty-explain)\b[^"]*"[^>]*>([\s\S]*?)<\/p>/)?.[1] ??
			"";
		return {
			certainty: m[1],
			certaintyBadge: visibleText(badgeSpan),
			title: visibleText(titleH2),
			when: visibleText(whenP),
			whenIso: firstAttr(whenP, "time", "datetime"),
			detailText: visibleText(detailP),
			checkedText: sourceRows[idx]?.checkedText ?? "",
			sourceHref: sourceRows[idx]?.sourceHref ?? null,
		};
	});
}
