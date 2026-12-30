// Single list of pages for the elections portal (Requirement 4).
// German and English address, title, description and view of every page come
// from one entry; src/pages/[...route].astro renders all of them so no page
// file ever exists twice.

import { copy } from "../copy/index.ts";
import type { Locale } from "../shared/locales.ts";
import { fill } from "../shared/text.ts";
import type {
	Catalogue,
	ContestResult,
	ElectionDetail,
	ElectionKind,
	History,
	PartySeries,
	PlaceDetail,
	PlaceList,
	TurnoutHistory,
} from "./api/client.ts";
import { formatIsoDate } from "./format.ts";
import {
	activeElectionKinds,
	askAiPath,
	contestDisplayLabel,
	councilPath,
	dataPath,
	datesPath,
	directVotesPath,
	distinctSeriesContests,
	electionContestPath,
	electionPath,
	electionsPath,
	electionsWithYearPage,
	glossaryPath,
	historyPath,
	historyYearToken,
	homePath,
	isReferendumKind,
	methodPath,
	type NavKey,
	pickLeadingContestIndex,
	placePath,
	placesPath,
	publishedElectionKinds,
	turnoutPath,
	type ViewKind,
} from "./routes.ts";

export * from "./routes.ts";

export interface PageDefinition {
	readonly id: string;
	readonly view: ViewKind;
	readonly navKey: NavKey;
	readonly paths: Readonly<Record<Locale, string>>;
	readonly titles: Readonly<Record<Locale, string | undefined>>;
	readonly descriptions: Readonly<Record<Locale, string>>;
	readonly filterKind?: ElectionKind;
	readonly electionSlug?: string;
	readonly placeSlug?: string;
	readonly seriesKind?: ElectionKind;
	readonly contestKind?: ContestResult["kind"];
	readonly contestIndex?: number;
	readonly selectedElectionSlug?: string;
}

export interface BuildPageListExtras {
	readonly placeList?: PlaceList | null;
	readonly placesBySlug?: ReadonlyMap<string, PlaceDetail>;
	readonly historiesByKind?: ReadonlyMap<ElectionKind, History>;
	readonly turnoutHistory?: TurnoutHistory;
	readonly hasCouncil?: boolean;
	readonly hasComing?: boolean;
	readonly hasDirectVotes?: boolean;
}

/**
 * Build the complete, single list of pages (German + English per entry) for
 * the active catalogue and its loaded frozen read-API answers.
 */
export function buildPageList(
	catalogue: Catalogue,
	detailsBySlug: ReadonlyMap<string, ElectionDetail>,
	extras: BuildPageListExtras = {},
): PageDefinition[] {
	const municipality = catalogue.area.name;
	const pages: PageDefinition[] = [
		{
			id: "home",
			view: "home",
			navKey: "home",
			paths: { de: homePath("de"), en: homePath("en") },
			titles: { de: undefined, en: undefined },
			descriptions: {
				de: fill(copy.de.meta.homeDescription, { municipality }),
				en: fill(copy.en.meta.homeDescription, { municipality }),
			},
		},
		{
			id: "elections",
			view: "elections",
			navKey: "elections",
			paths: { de: electionsPath("de"), en: electionsPath("en") },
			titles: {
				de: fill(copy.de.elections.heading, { municipality }),
				en: fill(copy.en.elections.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.electionsDescription, { municipality }),
				en: fill(copy.en.meta.electionsDescription, { municipality }),
			},
		},
	];

	for (const kind of activeElectionKinds(catalogue)) {
		pages.push({
			id: `elections:${kind}`,
			view: "elections",
			navKey: "elections",
			filterKind: kind,
			paths: { de: electionsPath("de", kind), en: electionsPath("en", kind) },
			titles: {
				de: fill(copy.de.elections.headingKind, { kind: copy.de.kinds[kind], municipality }),
				en: fill(copy.en.elections.headingKind, { kind: copy.en.kinds[kind], municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.electionsKindDescription, { kind: copy.de.kinds[kind], municipality }),
				en: fill(copy.en.meta.electionsKindDescription, { kind: copy.en.kinds[kind], municipality }),
			},
		});
	}

	const describeElection = (
		locale: Locale,
		title: string,
		date: string,
		detail: ElectionDetail | undefined,
	): string => {
		const m = copy[locale].meta;
		const hasVotes = (detail?.result.length ?? 0) > 0;
		const hasPlaces = (detail?.places.length ?? 0) > 0;
		const hasSeats = detail?.seats !== null && detail?.seats !== undefined;
		const tpl = hasVotes
			? hasPlaces
				? m.electionDescription
				: m.electionDescriptionNoPlaces
			: hasSeats
				? m.electionDescriptionSeatsOnly
				: m.electionDescriptionBasic;
		return fill(tpl, { title, date: formatIsoDate(date, locale), municipality });
	};

	for (const ref of catalogue.elections) {
		const detail = detailsBySlug.get(ref.slug);
		const contests = detail?.result ?? [];
		const leadingIndex = pickLeadingContestIndex(contests);
		const leading = contests[leadingIndex];

		pages.push({
			id: `election:${ref.slug}`,
			view: "election",
			navKey: "elections",
			electionSlug: ref.slug,
			contestKind: leading?.kind,
			contestIndex: leading ? leadingIndex : undefined,
			paths: { de: electionPath("de", ref.slug), en: electionPath("en", ref.slug) },
			titles: { de: ref.title.de, en: ref.title.en },
			descriptions: {
				de: describeElection("de", ref.title.de, ref.date, detail),
				en: describeElection("en", ref.title.en, ref.date, detail),
			},
		});

		for (const [idx, contest] of contests.entries()) {
			if (idx === leadingIndex) continue;
			const labelDe = contestDisplayLabel(contests, idx, "de");
			const labelEn = contestDisplayLabel(contests, idx, "en");
			pages.push({
				id: `election:${ref.slug}:${contest.kind}:${idx}`,
				view: "election",
				navKey: "elections",
				electionSlug: ref.slug,
				contestKind: contest.kind,
				contestIndex: idx,
				paths: {
					de: electionContestPath("de", ref.slug, contests, idx),
					en: electionContestPath("en", ref.slug, contests, idx),
				},
				titles: {
					de: `${ref.title.de} – ${labelDe}`,
					en: `${ref.title.en} – ${labelEn}`,
				},
				descriptions: {
					de: describeElection("de", `${ref.title.de} (${labelDe})`, ref.date, detail),
					en: describeElection("en", `${ref.title.en} (${labelEn})`, ref.date, detail),
				},
			});
		}
	}

	if (extras.placeList) {
		pages.push({
			id: "places",
			view: "places",
			navKey: "places",
			paths: { de: placesPath("de"), en: placesPath("en") },
			titles: {
				de: fill(copy.de.places.heading, { municipality }),
				en: fill(copy.en.places.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.placesDescription, { municipality }),
				en: fill(copy.en.meta.placesDescription, { municipality }),
			},
		});

		for (const entry of extras.placeList.places) {
			const detail = extras.placesBySlug?.get(entry.slug);
			const kinds = (detail?.kinds ?? []).filter((k) => !isReferendumKind(k.kind));
			const defaultKind = kinds[0]?.kind;

			if (kinds.length === 0) {
				pages.push({
					id: `place:${entry.slug}`,
					view: "place",
					navKey: "places",
					placeSlug: entry.slug,
					paths: { de: placePath("de", entry.slug), en: placePath("en", entry.slug) },
					titles: { de: entry.name, en: entry.name },
					descriptions: {
						de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
						en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
					},
				});
				continue;
			}

			for (const [kIdx, kindEntry] of kinds.entries()) {
				const isDefaultKind = kIdx === 0 || kindEntry.kind === defaultKind;
				const contests = distinctSeriesContests(kindEntry.series);
				const leadingContest = contests[0];

				pages.push({
					id: isDefaultKind ? `place:${entry.slug}` : `place:${entry.slug}:${kindEntry.kind}`,
					view: "place",
					navKey: "places",
					placeSlug: entry.slug,
					seriesKind: kindEntry.kind,
					contestKind: leadingContest,
					paths: {
						de: placePath("de", entry.slug, kindEntry.kind, isDefaultKind),
						en: placePath("en", entry.slug, kindEntry.kind, isDefaultKind),
					},
					titles: {
						de: isDefaultKind ? entry.name : `${entry.name} – ${copy.de.kinds[kindEntry.kind]}`,
						en: isDefaultKind ? entry.name : `${entry.name} – ${copy.en.kinds[kindEntry.kind]}`,
					},
					descriptions: {
						de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
						en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
					},
				});

				for (const contest of contests.slice(1)) {
					pages.push({
						id: `place:${entry.slug}:${kindEntry.kind}:${contest}`,
						view: "place",
						navKey: "places",
						placeSlug: entry.slug,
						seriesKind: kindEntry.kind,
						contestKind: contest,
						paths: {
							de: placePath("de", entry.slug, kindEntry.kind, isDefaultKind, contest, false),
							en: placePath("en", entry.slug, kindEntry.kind, isDefaultKind, contest, false),
						},
						titles: {
							de: `${entry.name} – ${copy.de.kinds[kindEntry.kind]} (${copy.de.contests[contest]})`,
							en: `${entry.name} – ${copy.en.kinds[kindEntry.kind]} (${copy.en.contests[contest]})`,
						},
						descriptions: {
							de: fill(copy.de.meta.placeDescription, { place: entry.name, municipality }),
							en: fill(copy.en.meta.placeDescription, { place: entry.name, municipality }),
						},
					});
				}
			}
		}
	}

	if (extras.historiesByKind) {
		for (const kind of publishedElectionKinds(catalogue)) {
			const history = extras.historiesByKind.get(kind);
			if (!history) continue;
			const contests = distinctSeriesContests(history.series);
			const leadingContest = contests[0];

			pages.push({
				id: `history:${kind}`,
				view: "history",
				navKey: "elections",
				seriesKind: kind,
				contestKind: leadingContest,
				paths: { de: historyPath("de", kind), en: historyPath("en", kind) },
				titles: {
					de: fill(copy.de.history.heading, { kind: copy.de.kinds[kind], municipality }),
					en: fill(copy.en.history.heading, { kind: copy.en.kinds[kind], municipality }),
				},
				descriptions: {
					de: fill(copy.de.meta.historyDescription, { kind: copy.de.kinds[kind], municipality }),
					en: fill(copy.en.meta.historyDescription, { kind: copy.en.kinds[kind], municipality }),
				},
			});

			const pushYearPages = (contest: PartySeries["contest"] | undefined, isLeading: boolean) => {
				if (!contest) return;
				for (const pt of electionsWithYearPage(history.turnout.points, history.series, contest)) {
					const yearToken = historyYearToken(history.turnout.points, pt.election);
					const ref = catalogue.elections.find((e) => e.slug === pt.election);
					const yearLabel = pt.date.slice(0, 4);
					const suffixDe = isLeading ? yearLabel : `${copy.de.contests[contest]} · ${yearLabel}`;
					const suffixEn = isLeading ? yearLabel : `${copy.en.contests[contest]} · ${yearLabel}`;
					pages.push({
						id: isLeading ? `history:${kind}:year:${pt.election}` : `history:${kind}:${contest}:year:${pt.election}`,
						view: "history",
						navKey: "elections",
						seriesKind: kind,
						contestKind: contest,
						selectedElectionSlug: pt.election,
						paths: {
							de: historyPath("de", kind, contest, isLeading, yearToken),
							en: historyPath("en", kind, contest, isLeading, yearToken),
						},
						titles: {
							de: `${fill(copy.de.history.heading, { kind: copy.de.kinds[kind], municipality })} – ${suffixDe}`,
							en: `${fill(copy.en.history.heading, { kind: copy.en.kinds[kind], municipality })} – ${suffixEn}`,
						},
						descriptions: {
							de: fill(copy.de.meta.historyDescription, {
								kind: ref ? ref.title.de : copy.de.kinds[kind],
								municipality,
							}),
							en: fill(copy.en.meta.historyDescription, {
								kind: ref ? ref.title.en : copy.en.kinds[kind],
								municipality,
							}),
						},
					});
				}
			};

			pushYearPages(leadingContest, true);

			for (const contest of contests.slice(1)) {
				pages.push({
					id: `history:${kind}:${contest}`,
					view: "history",
					navKey: "elections",
					seriesKind: kind,
					contestKind: contest,
					paths: {
						de: historyPath("de", kind, contest, false),
						en: historyPath("en", kind, contest, false),
					},
					titles: {
						de: `${fill(copy.de.history.heading, { kind: copy.de.kinds[kind], municipality })} – ${copy.de.contests[contest]}`,
						en: `${fill(copy.en.history.heading, { kind: copy.en.kinds[kind], municipality })} – ${copy.en.contests[contest]}`,
					},
					descriptions: {
						de: fill(copy.de.meta.historyDescription, { kind: copy.de.kinds[kind], municipality }),
						en: fill(copy.en.meta.historyDescription, { kind: copy.en.kinds[kind], municipality }),
					},
				});
				pushYearPages(contest, false);
			}
		}
	}

	if (extras.turnoutHistory) {
		pages.push({
			id: "turnout",
			view: "turnout",
			navKey: "elections",
			paths: { de: turnoutPath("de"), en: turnoutPath("en") },
			titles: {
				de: fill(copy.de.turnout.heading, { municipality }),
				en: fill(copy.en.turnout.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.turnoutDescription, { municipality }),
				en: fill(copy.en.meta.turnoutDescription, { municipality }),
			},
		});
	}

	if (extras.hasCouncil) {
		pages.push({
			id: "council",
			view: "council",
			navKey: "council",
			paths: { de: councilPath("de"), en: councilPath("en") },
			titles: {
				de: fill(copy.de.council.heading, { municipality }),
				en: fill(copy.en.council.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.councilDescription, { municipality }),
				en: fill(copy.en.meta.councilDescription, { municipality }),
			},
		});
	}

	if (extras.hasComing) {
		pages.push({
			id: "dates",
			view: "dates",
			navKey: "dates",
			paths: { de: datesPath("de"), en: datesPath("en") },
			titles: {
				de: fill(copy.de.dates.heading, { municipality }),
				en: fill(copy.en.dates.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.datesDescription, { municipality }),
				en: fill(copy.en.meta.datesDescription, { municipality }),
			},
		});
	}

	if (extras.hasDirectVotes) {
		pages.push({
			id: "direct-votes",
			view: "directVotes",
			navKey: "directVotes",
			paths: { de: directVotesPath("de"), en: directVotesPath("en") },
			titles: {
				de: fill(copy.de.directVotes.heading, { municipality }),
				en: fill(copy.en.directVotes.heading, { municipality }),
			},
			descriptions: {
				de: fill(copy.de.meta.directVotesDescription, { municipality }),
				en: fill(copy.en.meta.directVotesDescription, { municipality }),
			},
		});
	}

	pages.push(
		{
			id: "data",
			view: "data",
			navKey: "data",
			paths: { de: dataPath("de"), en: dataPath("en") },
			titles: { de: copy.de.data.heading, en: copy.en.data.heading },
			descriptions: {
				de: fill(copy.de.meta.dataDescription, { municipality }),
				en: fill(copy.en.meta.dataDescription, { municipality }),
			},
		},
		{
			id: "method",
			view: "method",
			navKey: "method",
			paths: { de: methodPath("de"), en: methodPath("en") },
			titles: { de: copy.de.method.heading, en: copy.en.method.heading },
			descriptions: {
				de: fill(copy.de.meta.methodDescription, { municipality }),
				en: fill(copy.en.meta.methodDescription, { municipality }),
			},
		},
		{
			id: "glossary",
			view: "glossary",
			navKey: "glossary",
			paths: { de: glossaryPath("de"), en: glossaryPath("en") },
			titles: { de: copy.de.glossary.heading, en: copy.en.glossary.heading },
			descriptions: {
				de: fill(copy.de.meta.glossaryDescription, { municipality }),
				en: fill(copy.en.meta.glossaryDescription, { municipality }),
			},
		},
		{
			id: "ask-ai",
			view: "askAi",
			navKey: "askAi",
			paths: { de: askAiPath("de"), en: askAiPath("en") },
			titles: { de: copy.de.askAi.heading, en: copy.en.askAi.heading },
			descriptions: {
				de: fill(copy.de.meta.askAiDescription, { municipality }),
				en: fill(copy.en.meta.askAiDescription, { municipality }),
			},
		},
	);

	return pages;
}
