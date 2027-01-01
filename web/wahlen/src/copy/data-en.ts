// British English copy for /en/data/ and /en/llms.txt in the elections portal.
// Must match the exact shape of data-de.ts.

import { capitalize, type InstanceWords } from "../lib/words.ts";
import type { DataCopy } from "./data-de.ts";

export function buildDataEn(words: InstanceWords["en"]): DataCopy {
	const muni = words.municipality;
	const muniCap = capitalize(muni.singular);
	const adj = muni.adjective;
	const adjCap = capitalize(adj);
	const council = words.council;
	const councilCap = capitalize(council.singular);
	const member = words.member;
	return {
		heading: "Data and sources",
		lead: "Here you find all open files of this release, the frozen read-API addresses, version metadata, and how to cite the data.",
		jumpNavLabel: "Sections on this page",
		downloadsHeading: "Dataset files",
		downloadsIntro:
			"You may freely reuse the full dataset (licence: {licence}). The three core tables come first; all remaining files unfold below.",
		moreFilesToggle: "Show {count} more release files (Parquet, districts, seats, sources, checks)",
		moreFilesToggleSingular: "Show 1 more release file",
		downloadsEmptyNotice:
			"This release currently ships only the frozen read-API JSON answers (plus CSV tables directly on the individual election, place and history pages). Full CSV and Parquet dataset files are not included in this archive yet.",
		downloadsEmptyReleaseLink: "Open release {tag} on {host}",
		formats: {
			csv: "CSV",
			parquet: "Parquet",
			json: "JSON",
			txt: "Text",
			other: "File",
		},
		fileDescriptions: {
			"votes.csv":
				"All official vote counts per election, polling district, contest, and ballot option as a flat table.",
			"turnout.csv":
				"Entitled voters, voters, polling cards, and valid and invalid votes per election, district, and contest.",
			"elections.csv": "Every published election with date, kind, granularity, result status, and reader notes.",
			"votes.parquet": "All vote counts from votes.csv in columnar Parquet format for fast analysis.",
			"turnout.parquet": "All turnout figures from turnout.csv in columnar Parquet format.",
			"options.csv": "All active ballot options, lists, candidates, and party mappings per election.",
			"units.csv":
				"All counted polling districts, postal districts, and printed totals with place assignment, counting basis, and evidence.",
			"places.csv": `The places of the ${muni.singular} with stable slugs, display names, and ordering.`,
			"seats.csv": "Official seat distributions and direct seats per party or voter group.",
			"council.csv": `Current composition of the ${council.singular} from official public notices.`,
			"dates.csv": "Known upcoming election dates with certainty level, official source, and check date.",
			"gaps.csv": "All documented data gaps with period, missing coverage, and current status.",
			"sources.csv":
				"Every official source file read into the release with publisher, URL, SHA-256 digest, retrieval date, and licence.",
			"checks.csv": "All arithmetic checks and second-source cross-checks per election and source file.",
			"reference_turnout.csv":
				"Turnout and ballot totals for larger reference areas (country and state) per election and counting basis.",
			"references.csv": "Official vote counts per party or alliance in larger reference areas (country and state).",
			"direct_votes.csv": `All documented ${adj} and state referendums and inadmissible petitions with date, outcome, and source.`,
			"direct_vote_options.csv": `Ballot choices and wording for each documented ${adj} or state referendum.`,
			"direct_vote_results.csv": "Official turnout counts and source references per counted area of each referendum.",
			"direct_vote_counts.csv": "Official vote counts per ballot choice and counted area for each referendum.",
			"direct_vote_rules.csv": `Statutory steps and official sources explaining how ${adj} and state referendums work.`,
			"council_earlier.csv": `Seat distributions of earlier ${council.plural} from earlier elections and verified public notices.`,
			"council_changes.csv": `Mid-term seat changes in the current ${council.singular} since election day, without former ${member.singular} names.`,
			"council_elsewhere.csv": "Official links to seat distributions at county, state, federal, and European level.",
			"election_notes.csv": "Reader-facing bilingual comparability and editorial notes shown on individual elections.",
			"datapackage.json":
				"Machine-readable Frictionless Data Package describing every CSV table in this release with columns, units, and codes.",
			"manifest.json":
				"Release manifest listing the version, publisher summary, byte size, and SHA-256 digest of every file.",
			"LICENSE.txt":
				"Licence and attribution notice ({licence}) linking to the licence, together with sources and terms of every publisher.",
		},
		fileDescriptionFallback: "Open file belonging to this release ({licence}).",
		apiHeading: "Read API and machine-readable files",
		apiIntro:
			"Every frozen read-API answer is published as a static JSON file under this release. Simply append “.json” to any path listed below or marked as a static file in the OpenAPI description.",
		apiPrefixLabel: "Path prefix of this release:",
		apiOpenApiDesc: "Machine-readable OpenAPI 3.1 description of all addresses and fields, bound to this release.",
		apiAktuellDesc:
			"Fixed address without a release date: names the current release, its path prefix, all elections, the OpenAPI specification and the short text files.",
		apiBriefsDesc:
			"Short plain-text overview with the latest elections, dates, gaps and links to all further text files (at most 9,000 characters each).",
		apiAskAiLabel: "Ask with ChatGPT, Gemini or Claude",
		apiAskAiBadge: "Guide",
		apiAskAiDesc:
			"Short guide for copying the text-file addresses together with three plain-language example questions.",
		apiLlmsDeDesc: "Compact German guide for AI assistants and scripts with all URLs and rules.",
		apiLlmsEnDesc: "Compact English guide for AI assistants and scripts built from the same facts.",
		apiRunningOnlyNote:
			"For full raw rows use votes.csv or votes.parquet above on this page; every JSON address below is served as a static file in this release.",
		apiRunningOnlyEmptyNote:
			"In this release use the static JSON addresses below or the CSV tables directly on the election, place, and history pages.",
		workedHeading: "Worked example",
		workedLead: "In two steps you first fetch the list of all elections and then retrieve one full election result:",
		workedStep1: `1. Fetch all elections and named gaps for the ${muni.singular}:`,
		workedStep2: "2. Use an election's short key from that list to fetch its complete result – here {title}:",
		workedFieldsNote: `The JSON response holds the election's key facts (field “election”), ${muni.singular} totals (“result”), local places (“places”), single polling and postal districts (“units”), automated verification checks (“checks”), reader notes (“notes”), and official sources (“sources”).`,
		apiEndpointsHeading: "The kinds of JSON address, with one example each",
		apiEndpoints: {
			areas: `All ${muni.plural} included in this release.`,
			catalogue: `Every election for this ${muni.singular} (newest first), parties, and known gaps.`,
			election: "Full result of a single election – example: {title}.",
			places: `All places of the ${muni.singular} and which polling districts belonged to each.`,
			place: "One place across all elections – example: {place}.",
			history: `One kind of election over the years for the whole ${muni.singular} – example: {kind}.`,
			turnout: "Turnout and polling-card share across all election kinds.",
			council: `Current ${council.singular}, seat changes since the election, and earlier ${council.shortPlural}.`,
			coming: "Coming election dates with certainty levels.",
			directVotes: `${adjCap} and state referendums, inadmissible petitions, and statutory rules.`,
		},
		releaseHeading: "Version and date",
		releaseLabel: "Version (release)",
		releaseDate: "Published on",
		releaseLicence: "Data licence",
		releaseLicenceFile: "Licence and source notice (LICENSE.txt)",
		releaseCodeLicence: "Code licence",
		releaseCodeLicenceValue: "MIT",
		releaseArs: "Official regional key (ARS)",
		releaseCoverage: "Coverage",
		releaseCoverageValue: "{elections} elections ({fromYear}–{toYear})",
		releaseCoverageSingleYear: "{elections} elections ({year})",
		releaseCoverageOne: "1 election ({year})",
		releaseCoverageNone: "No elections in this release",
		releasePlacesValue: "{count} places",
		citeHeading: "How to cite these data",
		citeLead:
			"Every release keeps its own permanent address carrying its version label. Cite that versioned address so every figure remains reproducible later.",
		citeExampleLabel: "Suggested citation:",
		citeTemplate:
			"{project}: Elections {municipality}, release {label} (published {date}), {url}, licence: {licence} – based on official election results from the respective returning officers.",
		citePublisherNote:
			"For specific figures please also credit the official returning officer or statistical office named at each result (and in LICENSE.txt / sources.csv). Original files are not redistributed here; the publisher's official notice remains binding.",
		citePublisherEmptyNote:
			"For specific figures please also credit the official returning officer or statistical office named at each result. Original files are not redistributed here; the publisher's official notice remains binding.",
		methodLinkText: "How figures are checked and combined is explained on the method page",
		llms: {
			title: "Elections {municipality}",
			summary:
				"Official election results for {municipality} (ARS {ars}) – no forecasts, no commentary; every figure carries its counting basis and official source.",
			independence: "Independent project – this is not an official website of {municipality}.",
			compactHeading: "Compact text files for AI assistants",
			compactSummary:
				"Each file is self-contained, at most 9,000 characters long, and states the rules, counting basis and page addresses. Open only the one or two files that fit the question.",
			aktuellLabel: "Stable discovery address of the current release (JSON)",
			askAiPageLabel: 'Guide "Ask with ChatGPT, Gemini or Claude"',
			releaseHeading: "Release",
			municipalityLabel: muniCap,
			arsLabel: "Official regional key (ARS)",
			releaseLabel: "Version (release)",
			releasedAtLabel: "Published at",
			dataLicenceLabel: "Data licence",
			codeLicenceLabel: "Code licence",
			electionsLabel: "Elections included",
			placesLabel: "Places",
			portalHeading: "Portal pages",
			homeLabel: "Start page",
			electionsPageLabel: "All elections and gaps",
			placesPageLabel: "Places and polling districts",
			turnoutPageLabel: "Turnout and postal voting",
			historyPageLabel: "Over time: {kind}",
			councilPageLabel: councilCap,
			datesPageLabel: "Coming election dates",
			icsLabel: "Election dates calendar (ICS)",
			directVotesPageLabel: "Direct votes (referendums)",
			dataPageLabel: "Data and sources",
			methodPageLabel: "Method",
			glossaryPageLabel: "Glossary",
			counterpartLlmsLabel: "German guide (llms.txt)",
			apiHeading: "Frozen read API",
			apiNote:
				"Every path in /openapi.yaml is served as a static JSON file (path + .json). Use the fixed prefix `/daten/wahlen/aktuell/api` to read the newest release, and this release's dated prefix for permanent citations.",
			apiPrefixLabel: "Dated prefix for citing (immutable)",
			latestApiPrefixLabel: "Fixed prefix for reading (newest release)",
			apiEntryLabel: "Entry point",
			openApiLabel: "OpenAPI 3.1 (YAML)",
			workedHeading: "Worked example",
			workedIntro: "1) Fetch the election list, 2) fetch a single election by its short key (slug):",
			filesHeading: "Open dataset files",
			filesEmptyNote:
				"This release archive holds no separate CSV/Parquet files; use the frozen JSON answers or the CSV downloads on individual pages. Release: {releaseUrl}",
			rulesHeading: "Key rules for reading the figures",
			rules: [
				"Every figure carries a counting basis: all (ballot box and post), ballot_box (ballot box only, postal votes pooled), postal (postal votes only), without_postal (postal votes omitted), or unknown (source does not state).",
				`Never compare a place's ballot-box result against the ${muni.singular} total including post; follow only the API's comparison and against objects (where counting bases differ, against[] may carry the official share with points: null and a reason, never a difference).`,
				"Null means the official source did not state the figure – never zero per cent or zero votes.",
				"All shares and percentage-point changes are computed from exact integer counts and rounded once half up to one decimal place; shares rounding to 0.0 with votes > 0 display as “< 0.1 %”.",
				"Changes are exact differences between two official results (gains and losses), never estimated voter transitions.",
			],
			citeHeading: "Citation",
		},
	};
}
