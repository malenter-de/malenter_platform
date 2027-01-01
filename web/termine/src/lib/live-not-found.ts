// Client-side live event lookup for 404.html (Requirement 4):
// A page is built for events to come only. When a visitor opens /termin/<uuid>/
// or /en/event/<uuid>/ for an event that is over, one added after the last build,
// or a freshly joined one, looks the id up in the live
// /api/v1/dates.json and renders the date with its source strictly via safe DOM
// APIs (never innerHTML). For any other unknown path, makes zero requests.

import { resolveFlexibleLicence as resolveCalendarLicence } from "web-shared/licences";
import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import { eventIcsRoute, eventRoute, PAGE_BY_KEY } from "../i18n/pages.ts";
import type { CalendarDate, DateList, EventText, Tag } from "./api/types.ts";
import {
	compareDatesWithinDay,
	fetchValidDateList,
	getEffectiveEndOn,
	getLocalDateKey,
	safeHttpUrl,
	urlHost,
} from "./calendar-logic.ts";
import {
	buildTagMap,
	formatDateTimeRange,
	formatDayHeading,
	formatMultiDayUntil,
	formatTagLabel,
	tagFilterRoute,
} from "./format.ts";
import { findEventText, linkifyPlainText } from "./text-format.ts";

const DE_EVENT_RE = /^\/termin\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i;
const EN_EVENT_RE = /^\/en\/event\/([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})\/?$/i;
const LIVE_LOOKUP_TIMEOUT_MS = 5000;

/** Parse a `/termin/<uuid>/` or `/en/event/<uuid>/` pathname; returns null for any other path. */
export function parseEventPathname(pathname: string): { locale: Locale; eventId: string } | null {
	const deMatch = DE_EVENT_RE.exec(pathname);
	if (deMatch) return { locale: "de", eventId: deMatch[1].toLowerCase() };
	const enMatch = EN_EVENT_RE.exec(pathname);
	if (enMatch) return { locale: "en", eventId: enMatch[1].toLowerCase() };
	return null;
}

/** Resolve an event id (following optional `redirects`) against a validated DateList. */
export function resolveLiveEvent(
	dateList: DateList,
	eventId: string,
): { targetId: string; redirected: boolean; occurrences: CalendarDate[] } | null {
	const needle = eventId.toLowerCase();
	let targetId = needle;
	let redirected = false;
	for (const pair of dateList.redirects ?? []) {
		if (pair.from.toLowerCase() === needle && pair.to.toLowerCase() !== needle) {
			targetId = pair.to.toLowerCase();
			redirected = true;
			break;
		}
	}
	const matches = dateList.dates.filter((d) => d.event.toLowerCase() === targetId);
	if (matches.length === 0) return null;
	matches.sort((a, b) => a.starts_on.localeCompare(b.starts_on) || compareDatesWithinDay(a, b));
	return { targetId, redirected, occurrences: matches };
}

function el<K extends keyof HTMLElementTagNameMap>(
	tag: K,
	attrs: Record<string, string> = {},
	text?: string,
): HTMLElementTagNameMap[K] {
	const node = document.createElement(tag);
	for (const [k, v] of Object.entries(attrs)) {
		node.setAttribute(k, v);
	}
	if (text !== undefined) node.textContent = text;
	return node;
}

function renderNotFound(root: HTMLElement, locale: Locale): void {
	const t = copy[locale];
	const otherLocale: Locale = locale === "de" ? "en" : "de";
	root.replaceChildren();
	root.removeAttribute("data-live-event-resolved");
	root.setAttribute("data-live-event-missing", "true");
	const section = el("section", { class: "arbo-surface cal-empty" });
	section.append(el("h1", { class: "display-lg" }, t.notFound.heading), el("p", {}, t.notFound.body));
	const row = el("div", { class: "cal-btn-row" });
	row.append(
		el("a", { class: "cal-btn cal-btn-primary", href: PAGE_BY_KEY.home.paths[locale] }, t.notFound.backHome),
		el("a", { class: "cal-btn", href: PAGE_BY_KEY.home.paths[otherLocale] }, t.notFound.otherLocaleOverview),
	);
	section.append(row);
	root.append(section);
}

function buildDescriptionBox(locale: Locale, eventText: EventText): HTMLElement | null {
	const paragraphs = linkifyPlainText(eventText.text);
	if (paragraphs.length === 0) return null;
	const t = copy[locale];
	const box = el("section", { class: "arbo-surface cal-box", "data-event-description": "true" });
	box.append(el("h2", { class: "display-md" }, t.event.descriptionHeading));
	const bodyAttrs: Record<string, string> = { class: "cal-description-text", "data-event-description-body": "true" };
	if (locale === "en") bodyAttrs.lang = "de";
	const body = el("div", bodyAttrs);
	for (const para of paragraphs) {
		const p = el("p");
		para.lines.forEach((line, lineIdx) => {
			if (lineIdx > 0) p.append(el("br"));
			for (const seg of line) {
				if (seg.kind === "link") {
					p.append(el("a", { class: "cal-source-link", href: seg.href, rel: "nofollow noopener" }, seg.label));
				} else {
					p.append(document.createTextNode(seg.value));
				}
			}
		});
		body.append(p);
	}
	box.append(body);

	const attrP = el("p", {
		class: "cal-meta-line cal-description-attribution",
		"data-event-text-attribution": "true",
	});
	attrP.append(document.createTextNode(`${t.event.textSourcePrefix} `));
	const safeSrc = safeHttpUrl(eventText.source.url);
	if (safeSrc) {
		attrP.append(
			el(
				"a",
				{ class: "cal-source-link", href: safeSrc, rel: "noopener noreferrer external" },
				`${eventText.source.name} (${urlHost(safeSrc)})`,
			),
		);
	} else {
		attrP.append(el("span", {}, eventText.source.name));
	}
	if (eventText.licence) {
		const lic = resolveCalendarLicence(eventText.licence);
		attrP.append(document.createTextNode(" · "));
		if (lic.url) {
			attrP.append(
				el(
					"a",
					{ class: "cal-source-link", href: lic.url, rel: "noopener noreferrer external" },
					`${lic.name[locale]} (${urlHost(lic.url)})`,
				),
			);
		} else {
			attrP.append(el("span", {}, lic.name[locale]));
		}
	} else {
		attrP.append(document.createTextNode(` · ${t.event.textNoLicence}`));
	}
	box.append(attrP);
	return box;
}

function renderResolvedEvent(
	root: HTMLElement,
	locale: Locale,
	targetId: string,
	redirected: boolean,
	occurrences: readonly CalendarDate[],
	eventText: EventText | null,
	tags?: readonly Tag[],
): void {
	const t = copy[locale];
	const primary = occurrences[0];
	const todayKey = getLocalDateKey(new Date());
	const referenceYear = Number.parseInt(todayKey.slice(0, 4), 10);
	const isOver = occurrences.every((d) => getEffectiveEndOn(d) < todayKey);
	const allCancelled = occurrences.every((d) => d.status === "cancelled");
	const allWithdrawn = occurrences.every((d) => d.status === "withdrawn");
	const allTentative = occurrences.every((d) => d.status === "tentative");
	const allStruck = occurrences.every((d) => d.status === "cancelled" || d.status === "withdrawn");

	root.replaceChildren();
	root.setAttribute("data-live-event-resolved", targetId);

	const header = el("header", { class: "cal-hero" });
	const badges = el("div", { class: "cal-badges" });
	if (occurrences.length > 1 || primary.series) {
		badges.append(el("span", { class: "cal-badge cal-badge-info" }, t.event.seriesBadge));
	}
	if (allCancelled) badges.append(el("span", { class: "cal-badge cal-badge-danger" }, t.home.statusCancelled));
	if (allWithdrawn) badges.append(el("span", { class: "cal-badge cal-badge-danger" }, t.home.statusWithdrawn));
	if (allTentative) badges.append(el("span", { class: "cal-badge cal-badge-warning" }, t.home.statusTentative));
	if (badges.childElementCount > 0) header.append(badges);

	const h1 = el("h1", { class: "display-lg" });
	if (allStruck) h1.append(el("s", {}, primary.title));
	else h1.textContent = primary.title;
	header.append(h1);
	const tagMap = buildTagMap(tags);
	const eventTagSlugs = [...new Set(occurrences.flatMap((occ) => occ.tags ?? []))].filter((slug) => tagMap.has(slug));
	if (eventTagSlugs.length > 0) {
		const tagRow = el("div", { class: "cal-tags", "data-event-tags": "true" });
		for (const slug of eventTagSlugs) {
			tagRow.append(
				el(
					"a",
					{
						class: "cal-tag cal-tag-link",
						href: tagFilterRoute(locale, slug),
						"data-event-tag": slug,
					},
					formatTagLabel(slug, locale, tagMap),
				),
			);
		}
		header.append(tagRow);
	}
	if (primary.summary) header.append(el("p", { class: "lead" }, primary.summary));

	const notice = el(
		"p",
		{ class: "cal-notice", "data-live-event-notice": "true" },
		isOver ? t.notFound.overNotice : t.notFound.liveNotice,
	);
	root.append(header, notice);

	if (redirected) {
		const redirNotice = el("p", { class: "cal-notice", "data-live-event-redirected": targetId });
		redirNotice.append(document.createTextNode(`${t.notFound.redirectedFromJoined} `));
		if (!isOver) {
			redirNotice.append(
				el("a", { class: "cal-source-link", href: eventRoute(locale, targetId) }, t.notFound.openShownPage),
			);
		}
		root.append(redirNotice);
	}

	const datesBox = el("section", { class: "arbo-surface cal-box", "data-live-event-dates": "true" });
	const seriesHeading = isOver ? t.event.pastDatesHeading : t.event.datesHeading;
	datesBox.append(
		el("h2", { class: "display-md" }, occurrences.length > 1 ? seriesHeading : t.event.singleDateHeading),
	);
	const list = el("ul", { class: "cal-date-list" });
	for (const occ of occurrences) {
		const li = el("li", { class: "cal-card" });
		const dayLine = formatDayHeading(occ.starts_on, locale, referenceYear);
		const timeLine = formatDateTimeRange(occ, locale);
		const multiUntil = formatMultiDayUntil(occ, locale, referenceYear);
		const whenText = multiUntil ? `${dayLine}, ${timeLine} (${multiUntil})` : `${dayLine}, ${timeLine}`;
		li.append(el("p", { class: "cal-meta-line" }, whenText));
		if (occ.place) {
			const placeText = occ.place.address ? `${occ.place.name}, ${occ.place.address}` : occ.place.name;
			li.append(el("p", { class: "cal-meta-line" }, placeText));
		}
		list.append(li);
	}
	datesBox.append(list);

	const btnRow = el("div", { class: "cal-btn-row" });
	btnRow.append(el("a", { class: "cal-btn cal-btn-primary", href: eventIcsRoute(targetId) }, t.event.icsButton));
	datesBox.append(btnRow);

	const sourceBox = el("section", { class: "arbo-surface cal-box", "data-live-event-source": "true" });
	sourceBox.append(el("h2", { class: "display-md" }, t.event.sourceHeading));
	const srcP = el("p");
	const safeSrcUrl = safeHttpUrl(primary.source.url);
	if (safeSrcUrl) {
		srcP.append(
			el(
				"a",
				{ class: "cal-source-link", href: safeSrcUrl, rel: "noopener noreferrer external" },
				fill(t.event.sourceLink, { name: primary.source.name, host: urlHost(safeSrcUrl) }),
			),
		);
	} else {
		srcP.append(el("span", {}, primary.source.name));
	}
	sourceBox.append(srcP);

	if (primary.further_sources.length > 0) {
		sourceBox.append(el("h3", { class: "foot-group-label" }, t.event.furtherSourcesHeading));
		const fsList = el("ul");
		for (const fs of primary.further_sources) {
			const li = el("li");
			const safeFsUrl = safeHttpUrl(fs.url);
			if (safeFsUrl) {
				li.append(
					el(
						"a",
						{ class: "cal-source-link", href: safeFsUrl, rel: "noopener noreferrer external" },
						`${fs.name} (${urlHost(safeFsUrl)})`,
					),
				);
			} else {
				li.append(el("span", {}, fs.name));
			}
			fsList.append(li);
		}
		sourceBox.append(fsList);
	}

	const backP = el("p");
	backP.append(el("a", { class: "cal-source-link", href: PAGE_BY_KEY.home.paths[locale] }, `← ${t.event.backToList}`));

	const descBox = eventText ? buildDescriptionBox(locale, eventText) : null;
	if (descBox) {
		root.append(datesBox, descBox, sourceBox, backP);
	} else {
		root.append(datesBox, sourceBox, backP);
	}
	document.title = primary.title;
}

/** Run on 404.html load: resolve an unbuilt `/termin/<uuid>/` or `/en/event/<uuid>/` from live `/api/v1/dates.json`. */
export async function hydrateNotFoundEvent(): Promise<void> {
	if (typeof window === "undefined" || typeof document === "undefined") return;
	const parsed = parseEventPathname(window.location.pathname);
	if (!parsed) return;

	const root = document.querySelector<HTMLElement>("[data-not-found-root]");
	if (!root) return;

	const { locale, eventId } = parsed;
	const t = copy[locale];
	const loading = el("section", { class: "arbo-surface cal-empty", "data-live-event-loading": "true" });
	loading.append(el("p", { role: "status" }, t.notFound.loadingEvent));
	root.replaceChildren(loading);

	const controller = new AbortController();
	const dateList = await fetchValidDateList("/api/v1/dates.json", controller.signal, LIVE_LOOKUP_TIMEOUT_MS);
	if (!dateList) {
		renderNotFound(root, locale);
		return;
	}
	const resolved = resolveLiveEvent(dateList, eventId);
	if (!resolved) {
		renderNotFound(root, locale);
		return;
	}
	const eventText = findEventText(dateList.texts, resolved.targetId);
	renderResolvedEvent(
		root,
		locale,
		resolved.targetId,
		resolved.redirected,
		resolved.occurrences,
		eventText,
		dateList.tags,
	);
}
