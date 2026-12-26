// Built-site verification for the council page, coming elections page, and
// .ics calendar files (Requirements 1-4 and 6).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { copy } from "../src/copy/index.ts";
import { formatIsoDate, isoYear } from "../src/lib/format.ts";
import { urlHost } from "../src/lib/portal-config.ts";
import { fill } from "../src/shared/text.ts";
import { ensureFixtureDist, fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import {
	parseComingEntries,
	parseCouncilChanges,
	parseCouncilElsewhere,
	parseCouncilMembersTable,
	parseCouncilSeatsSection,
	parseEarlierCouncils,
	parseMembersContactNote,
} from "./helpers/council-dates-html.mjs";

const FIXTURE_ARS = "039990001001";
const UTF8 = new TextEncoder();

async function collectFiles(dir, baseDir = dir) {
	const entries = await readdir(dir, { withFileTypes: true });
	const out = [];
	for (const ent of entries) {
		const full = path.join(dir, ent.name);
		if (ent.isDirectory()) out.push(...(await collectFiles(full, baseDir)));
		else if (ent.isFile()) out.push(path.relative(baseDir, full).split(path.sep).join("/"));
	}
	return out.sort();
}

test("council page renders decorative hemicycle, seat table, members, changes, earlier councils, 4 elsewhere cards, and as_of", async () => {
	const distDir = ensureFixtureDist();
	const deHtml = await readFile(path.join(distDir, "gemeindevertretung/index.html"), "utf8");
	const enHtml = await readFile(path.join(distDir, "en/municipal-council/index.html"), "utf8");

	for (const [label, html] of [
		["de", deHtml],
		["en", enHtml],
	]) {
		// Hemicycle figure is strictly decorative for screen readers; table carries the content.
		assert.match(html, /data-hemicycle-figure[^>]*aria-hidden="true"|aria-hidden="true"[^>]*data-hemicycle-figure/);
		assert.match(html, /data-council-seats-table/, `${label}: missing council seats table`);
		assert.match(html, /data-council-as-of/, `${label}: missing last-checked date badge`);

		// 19 seat marks in the wide hemicycle, across 6 distinct shapes.
		const seatMarks = [...html.matchAll(/data-seat-mark="([^"]+)"/g)].map((m) => m[1]);
		assert.equal(seatMarks.length, 19, `${label}: expected 19 seat marks, got ${seatMarks.length}`);
		assert.equal(new Set(seatMarks).size, 6, `${label}: expected 6 distinct seat shapes`);

		// Majority number 10 marked on hemicycle and in seats summary.
		assert.match(html, /Mehrheit: 10|Majority: 10/, `${label}: majority threshold missing`);

		// All 6 groups including 1-seat FDP and party_key=null Bürgerforum Erlenhagen.
		for (const group of ["CDU", "SPD", "Bürgerforum Erlenhagen", "UBE", "GRÜNE", "FDP"]) {
			assert.ok(html.includes(group), `${label}: missing group "${group}"`);
		}

		// F5: missing direct_seats (null on FDP) renders hidden not-reported text matching missing `since`.
		const fdpSeatRow = html.match(/data-council-seat-row="FDP"[\s\S]*?<\/tr>/)?.[0] ?? "";
		assert.ok(fdpSeatRow.length > 0, `${label}: missing FDP seat row`);
		assert.match(
			fdpSeatRow,
			/<span[^>]*aria-hidden="true"[^>]*>–<\/span>/,
			`${label}: null direct_seats needs aria-hidden dash`,
		);
		assert.match(
			fdpSeatRow,
			label === "de"
				? /<span[^>]*class="sr-only[^"]*"[^>]*>keine Angabe<\/span>/
				: /<span[^>]*class="sr-only[^"]*"[^>]*>not stated<\/span>/,
			`${label}: null direct_seats must announce hidden not-reported wording`,
		);

		// Contact sentence present; no telephone, postal address, or email address in main content.
		assert.match(html, /data-members-contact-note/, `${label}: missing contact-details sentence`);
		const mainHtml = html.match(/<main\b[\s\S]*?<\/main>/i)?.[0] ?? "";
		assert.doesNotMatch(mainHtml, /mailto:|tel:|\b(?:Telefon|E-Mail|Anschrift|Wohnort|telephone|phone|email)\b/i);

		// Member with profile_url is a link; member without profile_url (Dirk Engel) is plain text.
		assert.match(
			html,
			/<a\b[^>]*href="https:\/\/rat\.erlenhagen\.example\/personen\/101"[^>]*>\s*Katrin Albrecht\s*<\/a>/,
		);
		assert.doesNotMatch(html, /<a\b[^>]*>\s*Dirk Engel\s*<\/a>/);
		assert.ok(html.includes("Dirk Engel"), `${label}: member without profile_url must still be listed`);

		// Member without `since` (Svenja Brandt) must not show election date 2023-05-14 in its cell.
		const brandtRow = html.match(/data-council-member="Svenja Brandt"[\s\S]*?<\/tr>/)?.[0] ?? "";
		assert.ok(brandtRow.length > 0, `${label}: missing Svenja Brandt row`);
		assert.doesNotMatch(brandtRow, /2023|14\.\s*Mai|14 May/, `${label}: null since must not show a date`);

		// Changes: dated notices + note-only change; leaving-portal notice beside external links;
		// no departure reason or former member names.
		const changesBlock = html.match(/data-council-changes[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(changesBlock.includes("erlenhagen.example/bekanntmachungen/nachruecken-2025-09.pdf"));
		assert.match(changesBlock, /Bekanntmachung dazu liegt nicht vor|its notice is not at hand/);
		assert.match(changesBlock, /Verlässt dieses Portal|Leaves this portal/i);
		assert.doesNotMatch(changesBlock, /Rücktritt|verstorben|resign|deceased|died|ehemalig|former/i);

		// Earlier councils: 2018 (official) and 2013 (archived on web.archive.org), no SVG/trend line.
		const earlierBlock = html.match(/data-council-earlier[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(earlierBlock.includes("2018") && earlierBlock.includes("2013"));
		assert.ok(earlierBlock.includes("erlenhagen.example/wahlen/gw-2018.pdf"));
		assert.doesNotMatch(earlierBlock, /<svg\b/i, `${label}: earlier councils must not render a trend chart`);
		if (label === "de") {
			assert.ok(earlierBlock.includes("Archivierte amtliche Seite (web.archive.org)"));
			assert.doesNotMatch(earlierBlock, /Amtliche Quelle 2013 auf web\.archive\.org/);
		} else {
			assert.ok(earlierBlock.includes("Archived official page (web.archive.org)"));
			assert.doesNotMatch(earlierBlock, /Open official source 2013 on web\.archive\.org/);
		}

		// Four elsewhere cards that state they leave this portal, using archived wording for archive hosts (F4).
		const elsewhereLevels = [...html.matchAll(/data-elsewhere-level="([^"]+)"/g)].map((m) => m[1]);
		assert.deepEqual(elsewhereLevels, ["district", "state", "federal", "european"]);
		const elsewhereBlock = html.match(/data-council-elsewhere[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.match(elsewhereBlock, /Verlässt dieses Portal|Leaves this portal/i);
		const districtCard = elsewhereBlock.match(/data-elsewhere-level="district"[\s\S]*?<\/li>/)?.[0] ?? "";
		if (label === "de") {
			assert.ok(districtCard.includes("Archivierte amtliche Seite (web.archive.org)"));
			assert.doesNotMatch(districtCard, /Auf web\.archive\.org öffnen/);
			assert.ok(elsewhereBlock.includes("Auf landtag.example.org öffnen"));
		} else {
			assert.ok(districtCard.includes("Archived official page (web.archive.org)"));
			assert.doesNotMatch(districtCard, /Open on web\.archive\.org/);
			assert.ok(elsewhereBlock.includes("Open on landtag.example.org"));
		}
	}

	assert.ok(deHtml.includes("28. Februar 2026"));
	assert.ok(enHtml.includes("28 February 2026"));
});

test("F2 values: every seats row, CSV row, member row, change, earlier council, and coming entry matches fixture JSON in DE and EN", async () => {
	const distDir = ensureFixtureDist();
	const council = JSON.parse(
		await readFile(path.join(fixtureApiDir, `v1/elections/${FIXTURE_ARS}/council.json`), "utf8"),
	);
	const coming = JSON.parse(
		await readFile(path.join(fixtureApiDir, `v1/elections/${FIXTURE_ARS}/coming.json`), "utf8"),
	);

	const locales = [
		{ locale: "de", councilRel: "gemeindevertretung/index.html", datesRel: "termine/index.html" },
		{ locale: "en", councilRel: "en/municipal-council/index.html", datesRel: "en/dates/index.html" },
	];

	for (const { locale, councilRel, datesRel } of locales) {
		const t = copy[locale];
		const councilHtml = await readFile(path.join(distDir, councilRel), "utf8");
		const datesHtml = await readFile(path.join(distDir, datesRel), "utf8");

		// 1. Seats table and CSV match every group's seats and direct_seats in exact order.
		const seats = parseCouncilSeatsSection(councilHtml);
		assert.deepEqual(
			seats.rows,
			council.seats.groups.map((g) => ({
				group: g.name,
				seats: String(g.seats),
				directSeats: g.direct_seats === null ? "–" : String(g.direct_seats),
			})),
			`${locale}: council seats table values mismatch`,
		);
		assert.deepEqual(
			seats.csvRows,
			[
				[t.election.colGroup, t.election.colSeats, t.election.colDirectSeats],
				...council.seats.groups.map((g) => [
					g.name,
					String(g.seats),
					g.direct_seats === null ? "" : String(g.direct_seats),
				]),
			],
			`${locale}: council seats CSV values mismatch`,
		);

		// 2. Members table matches every member's name, profile href, group, role, since date & href.
		const members = parseCouncilMembersTable(councilHtml);
		assert.deepEqual(
			members,
			council.members.map((m) => ({
				name: m.name,
				profileHref: m.profile_url,
				group: m.group,
				role: m.role ? m.role[locale] : "–",
				sinceText: m.since ? formatIsoDate(m.since, locale) : "–",
				sinceIso: m.since,
				sinceHref: m.since ? m.since_url : null,
			})),
			`${locale}: council members table values mismatch`,
		);

		// 3. Changes list matches every date, group, notice href, and note.
		const changes = parseCouncilChanges(councilHtml);
		assert.deepEqual(
			changes,
			council.changes.map((ch) => ({
				dateText: ch.date ? formatIsoDate(ch.date, locale) : t.council.changeUndated,
				dateIso: ch.date,
				group: ch.group,
				sourceHref: ch.source_url,
				note: ch.note ? ch.note[locale] : null,
			})),
			`${locale}: council changes values mismatch`,
		);

		// 4. Earlier councils match every year, total, group seat count, and source href.
		const earlier = parseEarlierCouncils(councilHtml);
		assert.deepEqual(
			earlier,
			council.earlier.map((e) => ({
				year: isoYear(e.date),
				totalText: t.home.seatsSummary.replace("{total}", String(e.seats.total)),
				groups: e.seats.groups.map((g) => ({ name: g.name, seats: String(g.seats) })),
				sourceHref: e.source_url,
			})),
			`${locale}: earlier councils values mismatch`,
		);

		// 5. Members contact-details sentence matches copy with the resolved official host (M2).
		const firstProfile = council.members.find((m) => m.profile_url !== null)?.profile_url ?? council.source_url;
		assert.equal(
			parseMembersContactNote(councilHtml),
			fill(t.council.membersContactNote, { host: urlHost(firstProfile) }),
			`${locale}: members contact-details sentence mismatch`,
		);

		// 6. Four elsewhere cards match level, localised level label, title, and href (M2).
		assert.deepEqual(
			parseCouncilElsewhere(councilHtml),
			council.elsewhere.map((item) => ({
				level: item.level,
				levelLabel: t.council.levels[item.level],
				title: item.title[locale],
				href: item.url,
			})),
			`${locale}: elsewhere cards mismatch`,
		);

		// 7. Coming entries match certainty, badge words, title, when, explanation/note, checked_on, and source href (M2).
		const comingEntries = parseComingEntries(datesHtml);
		assert.deepEqual(
			comingEntries,
			coming.coming.map((e) => ({
				certainty: e.certainty,
				certaintyBadge: t.dates.certaintyLabel[e.certainty],
				title: e.title[locale],
				when: e.when[locale],
				whenIso: e.certainty === "fixed" ? e.from : null,
				detailText: e.note ? e.note[locale] : t.dates.certaintyExplanation[e.certainty],
				checkedText: t.dates.checkedOn.replace("{date}", formatIsoDate(e.checked_on, locale)),
				sourceHref: e.source_url,
			})),
			`${locale}: coming entries values mismatch`,
		);
	}
});

test("F2: every built fixture page in both languages links to council in header & footer and dates in footer", async () => {
	const distDir = ensureFixtureDist();
	const htmlFiles = (await collectFiles(distDir)).filter((f) => f.endsWith(".html"));
	assert.ok(htmlFiles.length >= 20, `Expected at least 20 built HTML pages, got ${htmlFiles.length}`);

	let deCount = 0;
	let enCount = 0;
	for (const rel of htmlFiles) {
		const isEn = rel.startsWith("en/");
		if (isEn) enCount++;
		else deCount++;
		const expectedCouncilHref = isEn ? "/en/municipal-council/" : "/gemeindevertretung/";
		const expectedDatesHref = isEn ? "/en/dates/" : "/termine/";

		const html = await readFile(path.join(distDir, rel), "utf8");
		const header = html.match(/<header\b[\s\S]*?<\/header>/i)?.[0] ?? "";
		const footer = html.match(/<footer\b[\s\S]*?<\/footer>/i)?.[0] ?? "";
		assert.ok(header.length > 0, `${rel}: missing <header>`);
		assert.ok(footer.length > 0, `${rel}: missing <footer>`);

		assert.ok(
			header.includes(`href="${expectedCouncilHref}"`),
			`${rel}: <header> missing council link (${expectedCouncilHref})`,
		);
		assert.ok(
			footer.includes(`href="${expectedCouncilHref}"`),
			`${rel}: <footer> missing council link (${expectedCouncilHref})`,
		);
		assert.ok(
			footer.includes(`href="${expectedDatesHref}"`),
			`${rel}: <footer> missing dates link (${expectedDatesHref})`,
		);
	}
	assert.ok(deCount >= 10 && enCount >= 10, `Expected >= 10 pages per language, got de=${deCount}, en=${enCount}`);
});

test("F5: election page with two archived sources keeps the archive wording followed by each distinct file name", async () => {
	const distDir = ensureFixtureDist();
	const cases = [
		["de", "wahl/europawahl-2024/index.html", "Archivierte amtliche Seite (web.archive.org)"],
		["en", "en/election/europawahl-2024/index.html", "Archived official page (web.archive.org)"],
	];
	for (const [label, rel, prefix] of cases) {
		const html = await readFile(path.join(distDir, rel), "utf8");
		const notice = html.match(/data-source-notice[\s\S]*?<\/aside>/)?.[0] ?? "";
		assert.ok(notice.length > 0, `${label}: missing SourceNotice`);
		const linkTexts = [...notice.matchAll(/<a[^>]*class="text-link source-ext"[^>]*>([\s\S]*?)<\/a>/g)].map((m) =>
			m[1]
				.replace(/<[^>]+>/g, "")
				.replace(/\s+/g, " ")
				.trim(),
		);
		assert.deepEqual(linkTexts, [`${prefix} – erlenhagen-ew24-haupt.csv`, `${prefix} – erlenhagen-ew24-abgleich.csv`]);
		assert.notEqual(linkTexts[0], linkTexts[1], `${label}: two archived sources must have distinct visible labels`);
	}
});

test("dates page and .ics calendar files satisfy order, certainty rules, RFC 5545, and byte determinism", async () => {
	const distDir = ensureFixtureDist();
	const deHtml = await readFile(path.join(distDir, "termine/index.html"), "utf8");
	const enHtml = await readFile(path.join(distDir, "en/dates/index.html"), "utf8");

	for (const [label, html] of [
		["de", deHtml],
		["en", enHtml],
	]) {
		const certainties = [...html.matchAll(/data-certainty="([^"]+)"/g)].map((m) => m[1]);
		assert.deepEqual(certainties, ["fixed", "calculated", "announced", "window"], `${label}: order must match API`);
		assert.match(html, /data-ics-download/, `${label}: missing ICS download button`);
		assert.match(html, /data-ics-subscribe-url/, `${label}: missing ICS subscribe URL`);
	}

	// Calculated never presented as official; spans come from `when` without a duplicate/conflicting second line,
	// and only fixed entries wrap their date in <time>.
	assert.match(deHtml, /Aus dem Amtszeitende berechnet \(nicht amtlich\)/);
	assert.match(enHtml, /Calculated from end of term \(not official\)/);
	assert.match(deHtml, /voraussichtlich zwischen November 2027 und April 2028/);
	assert.match(deHtml, /zwischen Ende Januar und Ende März 2029/);
	assert.doesNotMatch(deHtml, /data-coming-span/, "de: must not render duplicate/conflicting span line");
	assert.doesNotMatch(enHtml, /data-coming-span/, "en: must not render duplicate/conflicting span line");
	for (const [label, html] of [
		["de", deHtml],
		["en", enHtml],
	]) {
		const cards = [...html.matchAll(/<li class="coming-card[^"]*"[^>]*data-certainty="([^"]+)"[\s\S]*?<\/li>/g)];
		assert.equal(cards.length, 4, `${label}: expected 4 coming cards`);
		for (const [cardHtml, certainty] of cards) {
			if (certainty === "fixed") {
				assert.match(cardHtml, /<time\b[^>]*datetime="2027-04-18"[^>]*>/, `${label}: fixed card must use <time>`);
			} else {
				assert.doesNotMatch(cardHtml, /<time\b/, `${label}: ${certainty} card must not wrap span in <time>`);
			}
		}
	}
	assert.match(deHtml, /Wahlen ohne festen Tag folgen/);
	assert.match(enHtml, /follow once their day is fixed/);

	// Verify built .ics files directly.
	const icsDe = await readFile(path.join(distDir, "termine/wahlen.ics"), "utf8");
	const icsEn = await readFile(path.join(distDir, "en/dates/elections.ics"), "utf8");
	for (const ics of [icsDe, icsEn]) {
		assert.ok(ics.endsWith("\r\n"));
		assert.equal(ics.replaceAll("\r\n", "").includes("\n"), false);
		for (const line of ics.split("\r\n").slice(0, -1)) {
			assert.ok(UTF8.encode(line).length <= 75, `Built ICS line exceeds 75 octets: ${line}`);
		}
	}

	// Two independent builds of the same release produce byte-identical .ics files.
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpOut = await mkdtemp(path.join(astroCache, "test-ics-det-"));
	try {
		const second = runWahlenBuild(fixtureApiDir, tmpOut);
		assert.equal(second.status, 0, `Second build failed:\n${second.stdout}\n${second.stderr}`);
		const icsDe2 = await readFile(path.join(tmpOut, "termine/wahlen.ics"));
		const icsEn2 = await readFile(path.join(tmpOut, "en/dates/elections.ics"));
		assert.deepEqual(icsDe2, await readFile(path.join(distDir, "termine/wahlen.ics")));
		assert.deepEqual(icsEn2, await readFile(path.join(distDir, "en/dates/elections.ics")));
	} finally {
		await rm(tmpOut, { recursive: true, force: true });
	}
});

test("Req 4: instance without council or coming builds cleanly with zero pages, calendars, or links to them", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });

	const cases = [
		{ name: "no-council", remove: ["council.json"], expectCouncil: false, expectComing: true },
		{ name: "no-coming", remove: ["coming.json"], expectCouncil: true, expectComing: false },
		{ name: "neither", remove: ["council.json", "coming.json"], expectCouncil: false, expectComing: false },
	];

	for (const c of cases) {
		const tmpBase = await mkdtemp(path.join(astroCache, `test-opt-${c.name}-`));
		const apiDir = path.join(tmpBase, "api");
		const outDir = path.join(tmpBase, "dist");
		try {
			await cp(fixtureApiDir, apiDir, { recursive: true });
			await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
			for (const rel of c.remove) {
				await rm(path.join(apiDir, `v1/elections/${FIXTURE_ARS}/${rel}`));
			}

			const res = runWahlenBuild(apiDir, outDir);
			assert.equal(res.status, 0, `${c.name} build failed:\n${res.stdout}\n${res.stderr}`);

			const files = await collectFiles(outDir);
			assert.equal(files.includes("gemeindevertretung/index.html"), c.expectCouncil, `${c.name}: DE council page`);
			assert.equal(files.includes("en/municipal-council/index.html"), c.expectCouncil, `${c.name}: EN council page`);
			assert.equal(files.includes("termine/index.html"), c.expectComing, `${c.name}: DE dates page`);
			assert.equal(files.includes("en/dates/index.html"), c.expectComing, `${c.name}: EN dates page`);
			assert.equal(files.includes("termine/wahlen.ics"), c.expectComing, `${c.name}: DE ics`);
			assert.equal(files.includes("en/dates/elections.ics"), c.expectComing, `${c.name}: EN ics`);

			for (const rel of files.filter((f) => f.endsWith(".html"))) {
				const html = await readFile(path.join(outDir, rel), "utf8");
				if (!c.expectCouncil) {
					assert.doesNotMatch(
						html,
						/href="\/(?:gemeindevertretung|en\/municipal-council)\//,
						`${c.name} ${rel}: dangling council link`,
					);
				}
				if (!c.expectComing) {
					assert.doesNotMatch(html, /href="\/(?:termine|en\/dates)\//, `${c.name} ${rel}: dangling dates/ics link`);
				}
			}
		} finally {
			await rm(tmpBase, { recursive: true, force: true });
		}
	}
});

test("Req 2 & 3: empty coming list states no date is known in one sentence and writes a valid empty calendar", async () => {
	const astroCache = path.join(pkgRoot, ".astro");
	await mkdir(astroCache, { recursive: true });
	const tmpBase = await mkdtemp(path.join(astroCache, "test-empty-coming-"));
	const apiDir = path.join(tmpBase, "api");
	const outDir = path.join(tmpBase, "dist");
	try {
		await cp(fixtureApiDir, apiDir, { recursive: true });
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmpBase, "instance.toml"));
		const comingPath = path.join(apiDir, `v1/elections/${FIXTURE_ARS}/coming.json`);
		const coming = JSON.parse(await readFile(comingPath, "utf8"));
		coming.coming = [];
		await writeFile(comingPath, JSON.stringify(coming, null, 2), "utf8");

		const res = runWahlenBuild(apiDir, outDir);
		assert.equal(res.status, 0, `Empty coming build failed:\n${res.stdout}\n${res.stderr}`);

		const deHtml = await readFile(path.join(outDir, "termine/index.html"), "utf8");
		const enHtml = await readFile(path.join(outDir, "en/dates/index.html"), "utf8");
		const emptyDe = deHtml.match(/data-dates-empty[^>]*>([\s\S]*?)<\/p>/)?.[1]?.trim() ?? "";
		const emptyEn = enHtml.match(/data-dates-empty[^>]*>([\s\S]*?)<\/p>/)?.[1]?.trim() ?? "";
		assert.match(emptyDe, /kein kommender Wahltermin bekannt\.$/);
		assert.match(emptyEn, /No upcoming election date is currently known/);
		assert.equal(emptyDe.split(".").filter(Boolean).length, 1, "DE empty notice must be one sentence");
		assert.equal(emptyEn.split(".").filter(Boolean).length, 1, "EN empty notice must be one sentence");

		const icsDe = await readFile(path.join(outDir, "termine/wahlen.ics"), "utf8");
		assert.match(icsDe, /^BEGIN:VCALENDAR\r\n/);
		assert.match(icsDe, /\r\nEND:VCALENDAR\r\n$/);
		assert.doesNotMatch(icsDe, /BEGIN:VEVENT/);
		assert.match(icsDe, /\r\nBEGIN:VTIMEZONE\r\n[\s\S]*?\r\nEND:VTIMEZONE\r\n/);
	} finally {
		await rm(tmpBase, { recursive: true, force: true });
	}
});
