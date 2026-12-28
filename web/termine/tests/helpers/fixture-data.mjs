// Static catalog data for the synthetic Seedorf test fixture (4 villages, 6 sources,
// 11 feeds in 3 groups, and the ~42 date specifications covering Requirement 16).

export const BASE_ORIGIN = "https://kalender.seedorf.invalid";
export const SRC_ORIGIN = "https://quellen.seedorf.invalid";

/** Exactly 150 characters long (verified by unit tests). */
export const TITLE_150_CHARS =
	"Öffentliche Informationsveranstaltung der Gemeinde Seedorf zur nachhaltigen Umgestaltung des Marktplatzes, der Radwege und der Uferpromenade am See !!";

export const PLACES = {
	rathaus: {
		name: "Rathaus Seedorf, Sitzungssaal",
		address: "Marktplatz 1, 99991 Seedorf",
		village: "seedorf",
		outside: false,
		lat: 54.17,
		lon: 10.55,
	},
	buergerhaus: {
		name: "Bürgerhaus Seedorf",
		address: "Seestraße 12, 99991 Seedorf",
		village: "seedorf",
		outside: false,
		lat: 54.171,
		lon: 10.552,
	},
	sporthalle: {
		name: "Sporthalle Nordbach",
		address: "Mühlenweg 4, 99991 Nordbach",
		village: "nordbach",
		outside: false,
		lat: 54.18,
		lon: 10.56,
	},
	dorfhaus: {
		name: "Dorfhaus Waldhausen",
		address: "Forstweg 8, 99991 Waldhausen",
		village: "waldhausen",
		outside: false,
		lat: 54.16,
		lon: 10.54,
	},
	kapelle: {
		name: "St.-Petri-Kirche Seedorf",
		address: "Kirchberg 2, 99991 Seedorf",
		village: "seedorf",
		outside: false,
		lat: 54.172,
		lon: 10.548,
	},
	strand: {
		name: "Pavillon Küstenblick",
		address: "Uferweg 19, 99991 Küstenblick",
		village: "kuestenblick",
		outside: false,
		lat: 54.19,
		lon: 10.58,
	},
	kreishaus: {
		name: "Kreishaus Nordstadt",
		address: "Kreisplatz 5, 99990 Nordstadt",
		village: null,
		outside: true,
		lat: 54.22,
		lon: 10.61,
	},
};

export const SOURCE_REFS = {
	gemeinde: { id: "gemeinde", name: "Gemeinde Seedorf", url: `${SRC_ORIGIN}/gemeinde/sitzungen` },
	kreis: { id: "kreis", name: "Kreistag Nordkreis", url: `${SRC_ORIGIN}/kreis/sitzungen` },
	kultur: { id: "kultur", name: "Kulturverein Seedorf", url: `${SRC_ORIGIN}/kultur/programm` },
	kirche: { id: "kirche", name: "Kirchengemeinde Seedorf", url: `${SRC_ORIGIN}/kirche/termine` },
	sport: { id: "sport", name: "Sportverein Nordbach", url: `${SRC_ORIGIN}/sport/kalender` },
	buergerforum: { id: "buergerforum", name: "Bürgerforum Waldhausen", url: `${SRC_ORIGIN}/forum/aktionen` },
};

export const TAG_DEFS = [
	{ slug: "musik", name: { de: "Musik", en: "Music" } },
	{ slug: "kultur", name: { de: "Kultur und Bühne", en: "Culture and stage" } },
	{ slug: "kino", name: { de: "Kino", en: "Cinema" } },
	{ slug: "kinder", name: { de: "Kinder und Familie", en: "Children and family" } },
	{ slug: "sport-gesundheit", name: { de: "Sport und Gesundheit", en: "Sport and health" } },
	{ slug: "essen-maerkte", name: { de: "Essen und Märkte", en: "Food and markets" } },
	{ slug: "feste", name: { de: "Feste", en: "Festivals and celebrations" } },
	{ slug: "gottesdienste", name: { de: "Gottesdienste", en: "Church services" } },
	{ slug: "politik", name: { de: "Politik", en: "Politics" } },
	{ slug: "ausstellungen", name: { de: "Ausstellungen", en: "Exhibitions" } },
];

export const FEED_DEFS = [
	{
		slug: "alles",
		group: "all",
		title: { de: "Alles in Seedorf", en: "All in Seedorf" },
		description: {
			de: "Alle öffentlichen Termine aus der Gemeinde Seedorf und ihren Ortsteilen (ohne Kreistag).",
			en: "All public dates in the municipality of Seedorf and its villages (excluding district council).",
		},
	},
	{
		slug: "rathaus",
		group: "topic",
		title: { de: "Rathaus und Politik", en: "Council and politics" },
		description: {
			de: "Sitzungen der Gemeindevertretung, Ausschüsse und öffentliche Beteiligungen.",
			en: "Meetings of the municipal council, committees and public consultations.",
		},
	},
	{
		slug: "kreistag",
		group: "topic",
		title: { de: "Kreistag", en: "District council" },
		description: {
			de: "Öffentliche Sitzungen des Kreistags Nordkreis und seiner Ausschüsse.",
			en: "Public meetings of the Nordkreis district council and its committees.",
		},
	},
	{
		slug: "veranstaltungen",
		group: "topic",
		title: { de: "Veranstaltungen", en: "Events" },
		description: {
			de: "Märkte, Kultur, Konzerte, Lesungen und offene Feste.",
			en: "Markets, culture, concerts, readings and open festivals.",
		},
	},
	{
		slug: "kirche",
		group: "topic",
		title: { de: "Kirche", en: "Church" },
		description: {
			de: "Gottesdienste, Chorproben und Veranstaltungen der Kirchengemeinde.",
			en: "Services, choir rehearsals and parish events.",
		},
	},
	{
		slug: "vereine",
		group: "topic",
		title: { de: "Vereine", en: "Clubs and associations" },
		description: {
			de: "Öffentliche Termine der Sport-, Kultur- und Bürgervereine.",
			en: "Public dates of sports, cultural and civic associations.",
		},
	},
	{
		slug: "parteien",
		group: "topic",
		title: { de: "Parteien und Wählergruppen", en: "Parties and voter groups" },
		description: {
			de: "Öffentliche Veranstaltungen aller Parteien und Wählergruppen zu gleichen Bedingungen.",
			en: "Public events of all parties and voter groups on equal terms.",
		},
	},
	{
		slug: "seedorf",
		group: "village",
		title: { de: "Seedorf", en: "Seedorf" },
		description: { de: "Alle Termine im Hauptort Seedorf.", en: "All dates in Seedorf centre." },
	},
	{
		slug: "nordbach",
		group: "village",
		title: { de: "Nordbach", en: "Nordbach" },
		description: { de: "Alle Termine im Ortsteil Nordbach.", en: "All dates in Nordbach." },
	},
	{
		slug: "waldhausen",
		group: "village",
		title: { de: "Waldhausen", en: "Waldhausen" },
		description: { de: "Alle Termine im Ortsteil Waldhausen.", en: "All dates in Waldhausen." },
	},
	{
		slug: "kuestenblick",
		group: "village",
		title: { de: "Küstenblick", en: "Küstenblick" },
		description: { de: "Alle Termine im Ortsteil Küstenblick.", en: "All dates in Küstenblick." },
	},
];

/** Build the 6 source metadata records with dynamic reading timestamps and upcoming counts. */
export function buildSources(freshReading, staleReading, countSource) {
	return [
		{
			id: "gemeinde",
			name: "Gemeinde Seedorf",
			homepage: `${SRC_ORIGIN}/gemeinde/`,
			kind: "calendar",
			licence: null,
			terms: {
				de: "Öffentlicher Sitzungskalender der Gemeinde; Terminangaben frei zugänglich.",
				en: "Public municipal meeting calendar; date facts openly accessible.",
			},
			last_good_reading: freshReading,
			stale: false,
			ahead: countSource("gemeinde"),
		},
		{
			id: "kreis",
			name: "Kreistag Nordkreis",
			homepage: `${SRC_ORIGIN}/kreis/`,
			kind: "calendar",
			licence: null,
			terms: {
				de: "Öffentlicher Sitzungskalender des Kreises; Angaben mit Quellenlink.",
				en: "Public district council calendar; facts linked to the source.",
			},
			last_good_reading: freshReading,
			stale: false,
			ahead: countSource("kreis"),
		},
		{
			id: "kultur",
			name: "Kulturverein Seedorf",
			homepage: `${SRC_ORIGIN}/kultur/`,
			kind: "calendar",
			licence: "CC-BY-SA-4.0",
			terms: {
				de: "Veröffentlicht unter CC BY-SA 4.0 mit Nennung des Kulturvereins Seedorf.",
				en: "Published under CC BY-SA 4.0 with attribution to Kulturverein Seedorf.",
			},
			last_good_reading: freshReading,
			stale: false,
			ahead: countSource("kultur"),
		},
		{
			id: "kirche",
			name: "Kirchengemeinde Seedorf",
			homepage: `${SRC_ORIGIN}/kirche/`,
			kind: "calendar",
			licence: null,
			terms: {
				de: "Öffentlicher iCalendar-Feed der Kirchengemeinde.",
				en: "Public iCalendar feed of the parish.",
			},
			last_good_reading: freshReading,
			stale: false,
			ahead: countSource("kirche"),
		},
		{
			id: "sport",
			name: "Sportverein Nordbach",
			homepage: `${SRC_ORIGIN}/sport/`,
			kind: "page",
			licence: null,
			terms: {
				de: "Termine aus der öffentlichen Vereinsseite gelesen und redaktionell freigegeben.",
				en: "Dates read from the public club page and released after review.",
			},
			last_good_reading: staleReading,
			stale: true,
			ahead: countSource("sport"),
		},
		{
			id: "buergerforum",
			name: "Bürgerforum Waldhausen",
			homepage: `${SRC_ORIGIN}/forum/`,
			kind: "submission",
			licence: null,
			terms: {
				de: "Vom Verein eingereichte Termine, geprüft und freigegeben.",
				en: "Dates submitted by the association, checked and released.",
			},
			last_good_reading: freshReading,
			stale: false,
			ahead: countSource("buergerforum"),
		},
	];
}
