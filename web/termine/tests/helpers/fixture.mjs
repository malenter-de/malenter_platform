// Deterministic fixture generator for the invented municipality "Seedorf" (4 villages,
// 6 sources, ~42 dates covering every scenario in Requirement 16, relative to a fixed "now"),
// plus a 2,000-date generator for Requirement 17 performance testing.

import { mkdirSync, writeFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import {
	BASE_ORIGIN,
	buildSources,
	FEED_DEFS,
	PLACES,
	SOURCE_REFS,
	TAG_DEFS,
	TITLE_150_CHARS,
} from "./fixture-data.mjs";
import { buildDateSpecs } from "./fixture-specs.mjs";

export { TITLE_150_CHARS };
export const FIXTURE_NOW = "2026-05-15T10:00:00+02:00";

function uuidFor(n) {
	return `10000000-0000-4000-8000-${n.toString(16).padStart(12, "0")}`;
}

function getBerlinDateStr(nowIso) {
	return new Intl.DateTimeFormat("en-CA", {
		timeZone: "Europe/Berlin",
		year: "numeric",
		month: "2-digit",
		day: "2-digit",
	}).format(new Date(nowIso));
}

function addDays(dateKey, delta) {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	const dt = new Date(Date.UTC(y, m - 1, d + delta));
	return `${String(dt.getUTCFullYear()).padStart(4, "0")}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-${String(dt.getUTCDate()).padStart(2, "0")}`;
}

function berlinOffsetForDateKey(dateKey) {
	const [y, m, d] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	const noon = new Date(Date.UTC(y, m - 1, d, 12, 0, 0));
	const parts = new Intl.DateTimeFormat("en-GB", {
		timeZone: "Europe/Berlin",
		timeZoneName: "shortOffset",
	}).formatToParts(noon);
	const tz = parts.find((p) => p.type === "timeZoneName")?.value ?? "GMT+1";
	const match = /GMT([+-])(\d+)(?::(\d+))?/.exec(tz);
	if (!match) return "+01:00";
	return `${match[1]}${match[2].padStart(2, "0")}:${(match[3] ?? "00").padStart(2, "0")}`;
}

function atTime(dateKey, hhmm) {
	return `${dateKey}T${hhmm}:00${berlinOffsetForDateKey(dateKey)}`;
}

function firstDayOfMonthOffset(dateKey, monthDelta) {
	const [y, m] = dateKey.split("-").map((v) => Number.parseInt(v, 10));
	const dt = new Date(Date.UTC(y, m - 1 + monthDelta, 1));
	return `${String(dt.getUTCFullYear()).padStart(4, "0")}-${String(dt.getUTCMonth() + 1).padStart(2, "0")}-01`;
}

function deriveFixtureTags(spec) {
	if (Array.isArray(spec.tags)) return spec.tags;
	const out = [];
	const low = spec.title.toLowerCase();
	if (low.includes("konzert") || low.includes("chor") || low.includes("musik")) out.push("musik");
	if (low.includes("lesung") || low.includes("theater") || low.includes("vortrag")) out.push("kultur");
	if (low.includes("kino")) out.push("kino");
	if (low.includes("kinder") || low.includes("familie") || low.includes("jugend")) out.push("kinder");
	if (low.includes("sport") || low.includes("lauf") || low.includes("turnier") || low.includes("training")) {
		out.push("sport-gesundheit");
	}
	if (low.includes("markt") || low.includes("brunch") || low.includes("koch")) out.push("essen-maerkte");
	if (low.includes("fest") || low.includes("sommerfest")) out.push("feste");
	if (low.includes("gottesdienst") || low.includes("andacht")) out.push("gottesdienste");
	if (spec.category === "rathaus" || spec.category === "kreistag" || spec.category === "parteien") {
		out.push("politik");
	}
	return out;
}

/** Generate contract-valid DateList, FeedList and SourceList relative to `nowIso`. */
export function generateFixture(nowIso = FIXTURE_NOW) {
	const today = getBerlinDateStr(nowIso);
	const writtenAt = nowIso;
	const staleReading = atTime(addDays(today, -4), "07:15");
	const freshReading = atTime(today, "08:30");

	const makeDate = (idx, spec) => {
		const startsOn = spec.starts_on;
		const startsAt = spec.time ? atTime(startsOn, spec.time) : null;
		const endsAt = spec.endTime ? atTime(spec.endDate ?? startsOn, spec.endTime) : null;
		const src = SOURCE_REFS[spec.sourceId];
		const villageFeed = spec.place?.village ? [spec.place.village] : [];
		const baseFeeds =
			spec.feeds ??
			(spec.category === "kreistag" ? ["kreistag"] : [...new Set(["alles", spec.category, ...villageFeed])]);
		return {
			event: spec.event ?? uuidFor(idx),
			title: spec.title,
			summary: spec.summary ?? null,
			starts_on: startsOn,
			starts_at: startsAt,
			ends_at: endsAt,
			ends_on: spec.ends_on ?? null,
			series: spec.series ?? false,
			status: spec.status ?? "confirmed",
			place: spec.place ?? null,
			category: spec.category,
			tags: deriveFixtureTags(spec),
			organiser: spec.organiser ?? src.name,
			feeds: baseFeeds,
			source: { ...src, url: `${src.url}/${idx}` },
			further_sources: spec.further_sources ?? [],
			change: spec.change ?? null,
			corrected: spec.corrected ?? [],
			read_by_model: spec.read_by_model ?? false,
			licence: spec.licence ?? (spec.sourceId === "kultur" ? "CC-BY-SA-4.0" : null),
			council_meeting: spec.council_meeting ?? null,
			updated_at: writtenAt,
		};
	};

	const rawSpecs = buildDateSpecs({
		today,
		nextMonthStart: firstDayOfMonthOffset(today, 1),
		monthPlus3Start: firstDayOfMonthOffset(today, 3),
		monthPlus4Start: firstDayOfMonthOffset(today, 4),
		seriesEventId: uuidFor(900),
		addDays,
		atTime,
	});

	const dates = rawSpecs.map((spec, i) => makeDate(i + 1, spec));
	dates.sort((a, b) => a.starts_on.localeCompare(b.starts_on) || (a.starts_at ?? "").localeCompare(b.starts_at ?? ""));

	const upcoming = dates.filter((d) => (d.ends_on ?? d.starts_on) >= today);
	const countFeed = (slug) => upcoming.filter((d) => d.feeds.includes(slug)).length;
	const countSource = (id) => upcoming.filter((d) => d.source.id === id).length;

	const feeds = FEED_DEFS.map((f) => ({
		...f,
		ics: `${BASE_ORIGIN}/abo/${f.slug}.ics`,
		rss: `${BASE_ORIGIN}/abo/${f.slug}.xml`,
		ahead: countFeed(f.slug),
	}));

	const findByTitle = (needle) => dates.find((d) => d.title.includes(needle));
	const texts = [];
	const kino = findByTitle("Kult-Kino am Abend");
	if (kino) {
		texts.push({
			event: kino.event,
			text: "Filmabend mit Einführung im Bürgerhaus.\n\nDas aktuelle Programm steht auf https://kultur.seedorf.invalid/kino-programm und an der Abendkasse.",
			source: kino.source,
			licence: "CC-BY-SA-4.0",
			may_excerpt: true,
		});
	}
	const chor = findByTitle("Sonntagsgottesdienst mit Chor");
	if (chor) {
		texts.push({
			event: chor.event,
			text: "Festlicher Gottesdienst mit dem Seedorfer Kirchenchor.\nIm Anschluss gibt es Kirchenkaffee im Gemeindesaal.",
			source: chor.source,
			licence: null,
			may_excerpt: true,
		});
	}
	const gaerten = findByTitle("Tag der offenen Gärten");
	if (gaerten) {
		texts.push({
			event: gaerten.event,
			text: "Nachbarschaftliche Gärten öffnen ihre Tore für Besucherinnen und Besucher.\n\nFragen vorab an [Kontakt: siehe Quelle].",
			source: gaerten.source,
			licence: null,
			may_excerpt: true,
		});
	}

	return {
		dates: { written_at: writtenAt, licence: "CC-BY-4.0", dates, texts, tags: TAG_DEFS },
		feeds: { written_at: writtenAt, feeds },
		sources: { written_at: writtenAt, sources: buildSources(freshReading, staleReading, countSource) },
	};
}

function buildThousandCharText(seedIdx, placeName) {
	const topic = ["Kammermusik", "Naturschutz", "Heimatgeschichte", "Jugendsport", "Vorlesestunde", "Sternenwanderung"][
		seedIdx % 6
	];
	const paragraph1 = `Ausführliche Beschreibung #${seedIdx + 1} zum Thema ${topic} am Ort ${placeName}. Die Veranstalterinnen und Veranstalter laden Bürgerinnen und Bürger aller Altersgruppen herzlich ein, gemeinsam einen abwechslungsreichen Termin mit Programm, Austausch und offenen Fragen zu erleben.`;
	const paragraph2 = `Weitere Hinweise zur Anreise mit Bus und Fahrrad, zum barrierefreien Zugang sowie zu Wetterausweichorten finden Interessierte auf https://quellen.seedorf.invalid/info/${seedIdx + 1} vorab online. Für Getränke und kleine Speisen vor Ort sorgen örtliche Gruppen; eine vorherige Anmeldung ist nicht erforderlich, außer es ist im Aushang vermerkt.`;
	const paragraph3 = `Dieser Einladungstext enthält gezielt rund eintausend Zeichen für den Leistungstest mit zweitausend Terminen, damit Suche, Vorschau und Seitengröße unter realistischen Textlängen gemessen werden. Ein besonderes Stichwort für die Volltextsuche lautet Mondscheinpfad-${seedIdx + 1} im Ortsteil Seedorf.`;
	const combined = `${paragraph1}\n\n${paragraph2}\n\n${paragraph3}`;
	return combined.length >= 1000 ? combined.slice(0, 1000) : combined.padEnd(1000, " .");
}

/** Generate a large contract-valid fixture with `count` dates spanning 18 months and 1,000-char texts (Req 10 & 17). */
export function generateLargeFixture(nowIso = FIXTURE_NOW, count = 2000) {
	const base = generateFixture(nowIso);
	const today = getBerlinDateStr(nowIso);
	const placeList = [
		PLACES.rathaus,
		PLACES.buergerhaus,
		PLACES.sporthalle,
		PLACES.dorfhaus,
		PLACES.kapelle,
		PLACES.strand,
	];
	const categories = ["rathaus", "veranstaltungen", "kirche", "vereine", "parteien"];
	const sourceIds = ["gemeinde", "kultur", "kirche", "sport", "buergerforum"];
	const times = ["09:00", "11:00", "14:00", "16:30", "18:00", "19:30", null];
	const words = ["Treffen", "Konzert", "Ausschuss", "Markt", "Vortrag", "Übungsabend", "Führung", "Lesung"];

	const dates = [...base.dates.dates];
	const textByEvent = new Map((base.dates.texts ?? []).map((t) => [t.event, t]));
	let idx = dates.length;
	while (dates.length < count) {
		const offset = Math.floor(((dates.length - base.dates.dates.length) * 520) / count);
		const dayKey = addDays(today, offset);
		const place = placeList[idx % placeList.length];
		const category = categories[idx % categories.length];
		const sourceId = sourceIds[idx % sourceIds.length];
		const src = SOURCE_REFS[sourceId];
		const time = times[idx % times.length];
		const word = words[idx % words.length];
		const eventId = uuidFor(2000 + idx);
		const sourceRef = { ...src, url: `${src.url}/bulk-${idx + 1}` };
		const licence = sourceId === "kultur" ? "CC-BY-SA-4.0" : null;
		dates.push({
			event: eventId,
			title: `${word} #${idx + 1} in ${place.name.split(",")[0]}`,
			summary: null,
			starts_on: dayKey,
			starts_at: time ? atTime(dayKey, time) : null,
			ends_at: null,
			ends_on: null,
			series: false,
			status: "confirmed",
			place,
			category,
			organiser: src.name,
			feeds: [...new Set(["alles", category, ...(place.village ? [place.village] : [])])],
			source: sourceRef,
			further_sources: [],
			change: null,
			corrected: [],
			read_by_model: sourceId === "sport",
			licence,
			council_meeting: null,
			updated_at: nowIso,
		});
		textByEvent.set(eventId, {
			event: eventId,
			text: buildThousandCharText(idx, place.name.split(",")[0]),
			source: sourceRef,
			licence,
			may_excerpt: true,
		});
		idx += 1;
	}
	dates.sort((a, b) => a.starts_on.localeCompare(b.starts_on) || (a.starts_at ?? "").localeCompare(b.starts_at ?? ""));
	return {
		dates: { ...base.dates, dates, texts: [...textByEvent.values()] },
		feeds: base.feeds,
		sources: base.sources,
	};
}

/** Write a generated fixture bundle (`dates.json`, `feeds.json`, `sources.json`) to `outDir`. */
export function writeFixtureBundle(outDir, bundle) {
	mkdirSync(outDir, { recursive: true });
	writeFileSync(path.join(outDir, "dates.json"), `${JSON.stringify(bundle.dates, null, "\t")}\n`, "utf8");
	writeFileSync(path.join(outDir, "feeds.json"), `${JSON.stringify(bundle.feeds, null, "\t")}\n`, "utf8");
	writeFileSync(path.join(outDir, "sources.json"), `${JSON.stringify(bundle.sources, null, "\t")}\n`, "utf8");
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
	const here = path.dirname(fileURLToPath(import.meta.url));
	const targetDir = path.resolve(here, "../fixture/api");
	writeFixtureBundle(targetDir, generateFixture(FIXTURE_NOW));
	console.log(`Wrote Seedorf fixture to ${targetDir}`);
}
