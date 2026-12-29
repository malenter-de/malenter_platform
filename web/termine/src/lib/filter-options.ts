// Pure filter-option derivation for village, category, source and topic controls.

import type { Locale } from "../shared/locales.ts";
import type { CalendarDate, Feed, Source, Tag } from "./api/types.ts";
import { formatCategoryLabel, formatVillageLabel } from "./format.ts";
import type { RegularEventSummary } from "./regular-events.ts";

export interface SlugOption {
	readonly slug: string;
	readonly label: string;
}

export interface SourceOption {
	readonly id: string;
	readonly name: string;
}

export interface CalendarFilterOptions {
	readonly villageOptions: readonly SlugOption[];
	readonly categoryOptions: readonly SlugOption[];
	readonly sourceOptions: readonly SourceOption[];
	readonly tagOptions: readonly SlugOption[];
}

/** Derive sorted village, category, source and topic options from upcoming dates and catalogs. */
export function buildCalendarFilterOptions(opts: {
	locale: Locale;
	feeds: readonly Feed[];
	sources: readonly Source[];
	allTags: readonly Tag[];
	allUpcomingDates: readonly CalendarDate[];
	villageLabels: Readonly<Record<string, string>>;
	fullDatasetLoaded: boolean;
	initialUpcomingTagSlugs: readonly string[];
	initialRegularSummaries?: readonly RegularEventSummary[];
}): CalendarFilterOptions {
	const {
		locale,
		feeds,
		sources,
		allTags,
		allUpcomingDates,
		villageLabels,
		fullDatasetLoaded,
		initialUpcomingTagSlugs,
		initialRegularSummaries = [],
	} = opts;

	const villageSlugs = new Set<string>();
	for (const f of feeds) {
		if (f.group === "village") villageSlugs.add(f.slug);
	}
	const categorySlugs = new Set<string>();
	const sourceMap = new Map<string, string>();
	for (const s of sources) sourceMap.set(s.id, s.name);
	const presentTags = new Set<string>();
	if (!fullDatasetLoaded) {
		for (const slug of initialUpcomingTagSlugs) presentTags.add(slug);
	}

	const addDate = (d: CalendarDate) => {
		if (d.place?.village) villageSlugs.add(d.place.village);
		categorySlugs.add(d.category);
		if (!sourceMap.has(d.source.id)) sourceMap.set(d.source.id, d.source.name);
		if (d.tags) {
			for (let j = 0; j < d.tags.length; j += 1) {
				presentTags.add(d.tags[j]);
			}
		}
	};

	for (let i = 0; i < allUpcomingDates.length; i += 1) {
		addDate(allUpcomingDates[i]);
	}
	if (!fullDatasetLoaded) {
		for (let i = 0; i < initialRegularSummaries.length; i += 1) {
			addDate(initialRegularSummaries[i].nextDate);
		}
	}

	const villageOptions = [...villageSlugs]
		.map((slug) => ({ slug, label: formatVillageLabel(slug, villageLabels) }))
		.sort((a, b) => a.label.localeCompare(b.label, locale));

	const categoryOptions = [...categorySlugs]
		.map((slug) => ({ slug, label: formatCategoryLabel(slug, locale, feeds) }))
		.sort((a, b) => a.label.localeCompare(b.label, locale));

	const sourceOptions = [...sourceMap.entries()]
		.map(([id, name]) => ({ id, name }))
		.sort((a, b) => a.name.localeCompare(b.name, locale));

	const tagOptions: SlugOption[] = [];
	if (presentTags.size > 0 && allTags.length > 0) {
		for (const meta of allTags) {
			if (presentTags.has(meta.slug)) {
				tagOptions.push({ slug: meta.slug, label: meta.name[locale] });
			}
		}
	}

	return { villageOptions, categoryOptions, sourceOptions, tagOptions };
}
