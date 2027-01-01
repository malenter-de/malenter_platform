// Pure view model for SourceNotice and SourceNoticeList so components
// render plain display strings without importing contract types from api/client.ts.
// Zero arithmetic.

import { fileNameFromUrl } from "web-shared/licences";
import type { Locale } from "web-shared/locales";
import { fill } from "web-shared/text";
import { copy } from "../copy/index.ts";
import type { Source } from "./api/client.ts";
import { formatIsoDate } from "./format.ts";
import { urlHost } from "./portal-config.ts";
import { formatSourceLinkLabel, isArchiveHost, licenceSummary } from "./source-links.ts";

export interface RenderedSourceItem {
	readonly title: string;
	readonly publisher: string;
	readonly retrievedOnFormatted: string;
	readonly sha256: string;
	readonly officialUrl: string;
	readonly visibleLabel: string;
	readonly licenceLabel: string;
	readonly licenceUrl: string | null;
	readonly roleLabel: string;
	readonly channelLabel: string;
	readonly noteText: string | null;
}

export interface SourceNoticeModel {
	readonly items: readonly RenderedSourceItem[];
	readonly publishers: readonly string[];
	readonly headingText: string;
}

export function buildSourceNoticeModel(sources: readonly Source[], locale: Locale): SourceNoticeModel {
	const t = copy[locale].sources;

	const publishers: string[] = [];
	const seenPublishers = new Set<string>();
	for (const src of sources) {
		const trimmed = src.publisher.trim();
		if (trimmed && !seenPublishers.has(trimmed)) {
			seenPublishers.add(trimmed);
			publishers.push(trimmed);
		}
	}

	const items: RenderedSourceItem[] = sources.map((src) => {
		const host = urlHost(src.official_url);
		const archived = src.channel !== "mirror" && src.channel !== "transcribed" && isArchiveHost(host);
		const baseLabel = formatSourceLinkLabel(src.official_url, locale, fill(t.openOfficial, { host }), src.channel);
		const fileName = fileNameFromUrl(src.official_url);
		const visibleLabel = archived ? `${baseLabel} – ${fileName}` : `${baseLabel} (${fileName})`;
		const lic = licenceSummary(src.licence, locale);
		return {
			title: src.title,
			publisher: src.publisher,
			retrievedOnFormatted: formatIsoDate(src.retrieved_on, locale),
			sha256: src.sha256,
			officialUrl: src.official_url,
			visibleLabel,
			licenceLabel: lic.label,
			licenceUrl: lic.url,
			roleLabel:
				src.role === "second_source" ? t.secondSource : src.role === "reference" ? t.referenceSource : t.primary,
			channelLabel: t.channels[src.channel] ?? src.channel,
			noteText: src.note ? src.note[locale] : null,
		};
	});

	const allOfficial =
		sources.length > 0 &&
		sources.every((src) => src.channel === "official" && !isArchiveHost(urlHost(src.official_url)));
	const headingText = sources.length === 0 || allOfficial ? t.heading : t.headingMixed;

	return {
		items,
		publishers,
		headingText,
	};
}
