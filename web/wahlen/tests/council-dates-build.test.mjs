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
	parseCouncilMembersList,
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
		// Hemicycle SVG is decorative (aria-hidden); legend and comparison table carry the content.
		assert.match(
			html,
			/class="hemicycle-svg[^"]*"[^>]*aria-hidden="true"|aria-hidden="true"[^>]*class="hemicycle-svg[^"]*"/,
		);
		assert.match(html, /data-council-seats-table/, `${label}: missing council comparison table`);
		assert.match(html, /data-council-as-of/, `${label}: missing last-checked date line`);

		// 19 seat marks in the hemicycle, across 6 distinct shapes.
		const seatMarks = [...html.matchAll(/data-seat-mark="([^"]+)"/g)].map((m) => m[1]);
		assert.equal(seatMarks.length, 19, `${label}: expected 19 seat marks, got ${seatMarks.length}`);
		assert.equal(new Set(seatMarks).size, 6, `${label}: expected 6 distinct seat shapes`);

		// Majority wording: "Für eine Mehrheit der Sitze braucht es 10." / "A majority of seats requires 10."
		assert.match(
			html,
			label === "de" ? /Für eine Mehrheit der Sitze braucht es 10\./ : /A majority of seats requires 10\./,
			`${label}: majority sentence wording missing`,
		);
		assert.match(html, /Mehrheit ab 10 Sitzen|Majority: 10|Majority from 10/, `${label}: majority SVG label missing`);

		// All 6 groups including 1-seat FDP and party_key=null Bürgerforum Erlenhagen.
		for (const group of ["CDU", "SPD", "Bürgerforum Erlenhagen", "UBE", "GRÜNE", "FDP"]) {
			assert.ok(html.includes(group), `${label}: missing group "${group}"`);
		}

		// Group without party_key (Bürgerforum Erlenhagen) shows hidden not-reported text for previous council column.
		const bfSeatRow = html.match(/data-council-seat-row="Bürgerforum Erlenhagen"[\s\S]*?<\/tr>/)?.[0] ?? "";
		assert.ok(bfSeatRow.length > 0, `${label}: missing Bürgerforum Erlenhagen seat row`);
		assert.match(
			bfSeatRow,
			/<span[^>]*aria-hidden="true"[^>]*>–<\/span>/,
			`${label}: unmapped group previous column needs aria-hidden dash`,
		);
		assert.match(
			bfSeatRow,
			label === "de"
				? /<span[^>]*class="sr-only[^"]*"[^>]*>keine Angabe<\/span>/
				: /<span[^>]*class="sr-only[^"]*"[^>]*>not stated<\/span>/,
			`${label}: unmapped group previous column must announce hidden not-reported wording`,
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

		// Member without `since` (Svenja Brandt) must not show election date 2023-05-14 in its line.
		const brandtLine = html.match(/data-council-member="Svenja Brandt"[\s\S]*?<\/li>/)?.[0] ?? "";
		assert.ok(brandtLine.length > 0, `${label}: missing Svenja Brandt line`);
		assert.doesNotMatch(brandtLine, /2023|14\.\s*Mai|14 May/, `${label}: null since must not show a date`);

		// Changes: dated notices + note-only change; leaving-portal notice beside external links;
		// no departure reason or former member names.
		const changesBlock = html.match(/data-council-changes[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(changesBlock.includes("erlenhagen.example/bekanntmachungen/nachruecken-2025-09.pdf"));
		assert.match(changesBlock, /Bekanntmachung dazu liegt nicht vor|its notice is not at hand/);
		assert.match(changesBlock, /Verlässt dieses Portal|Leaves this portal/i);
		assert.doesNotMatch(changesBlock, /Rücktritt|verstorben|resign|deceased|died|ehemalig|former/i);

		// All councils as proportional seat strips (2023, 2018 official, 2013 archived on web.archive.org) with majority notches.
		const earlierBlock = html.match(/data-council-earlier[\s\S]*?<\/section>/)?.[0] ?? "";
		assert.ok(earlierBlock.includes("2023") && earlierBlock.includes("2018") && earlierBlock.includes("2013"));
		assert.ok(earlierBlock.includes("erlenhagen.example/wahlen/gw-2018.pdf"));
		assert.match(earlierBlock, /data-strip-width="/, `${label}: seat strips must carry proportional width`);
		assert.match(earlierBlock, /data-majority-pct="/, `${label}: seat strips must carry majority notch`);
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

	// Election page seats card: proportional seat bar with unified marker shapes, seats in words, folded table & CSV.
	const gw23De = await readFile(path.join(distDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
	assert.match(gw23De, /data-seats-summary/);
	assert.match(gw23De, /class="seat-bar-majority/);
	assert.match(gw23De, /data-seats-words[\s\S]*CDU 6 Sitze, 4 direkt gewählt/);
	assert.match(gw23De, /<details[^>]*data-seats-table-fold[^>]*>[\s\S]*<table[^>]*class="seats-table/);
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

		// 1. Comparison table and CSV match every group's current/previous seats and direct_seats.
		const seats = parseCouncilSeatsSection(councilHtml);
		const prevByKey = new Map(
			(council.earlier[0]?.seats.groups ?? []).filter((g) => g.party_key).map((g) => [g.party_key, g.seats]),
		);
		assert.deepEqual(
			seats.rows,
			council.seats.groups.map((g) => ({
				group: g.name,
				currentSeats: String(g.seats),
				previousSeats: g.party_key && prevByKey.has(g.party_key) ? String(prevByKey.get(g.party_key)) : "–",
			})),
			`${locale}: council comparison table values mismatch`,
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

		// 2. Grouped members list matches every member's name, profile href, group, role, and non-election since date/href.
		const members = parseCouncilMembersList(councilHtml);
		assert.equal(members.length, council.members.length, `${locale}: member count mismatch`);
		for (const m of council.members) {
			const rendered = members.find((r) => r.name === m.name);
			assert.ok(rendered, `${locale}: missing member ${m.name}`);
			assert.equal(rendered.profileHref, m.profile_url, `${locale}: profile href for ${m.name}`);
			assert.equal(rendered.group, m.group, `${locale}: group for ${m.name}`);
			if (m.role) assert.ok(rendered.subText.includes(m.role[locale]), `${locale}: role for ${m.name}`);
			if (m.since === null) {
				assert.ok(rendered.subText.includes(t.council.memberSinceUnknown), `${locale}: unknown since for ${m.name}`);
			} else if (m.since !== "2023-05-14") {
				assert.ok(
					rendered.subText.includes(formatIsoDate(m.since, locale)),
					`${locale}: non-election since date for ${m.name}`,
				);
				assert.equal(rendered.sinceHref, m.since_url, `${locale}: since href for ${m.name}`);
			}
		}

		// 3. Compact changes list matches every date, group, notice href, and note.
		const changes = parseCouncilChanges(councilHtml);
		assert.equal(changes.length, council.changes.length, `${locale}: changes count mismatch`);
		for (const [idx, ch] of council.changes.entries()) {
			const rendered = changes[idx];
			assert.equal(rendered.dateIso, ch.date, `${locale}: change ${idx} dateIso`);
			assert.ok(rendered.text.includes(ch.group), `${locale}: change ${idx} group`);
			assert.equal(rendered.sourceHref, ch.source_url, `${locale}: change ${idx} sourceHref`);
			assert.equal(rendered.note, ch.note ? ch.note[locale] : null, `${locale}: change ${idx} note`);
		}

		// 4. Earlier council strips match every year, total, group seat count, and source href.
		const earlier = parseEarlierCouncils(councilHtml);
		assert.deepEqual(
			earlier,
			council.earlier.map((e) => ({
				year: isoYear(e.date),
				titleText: `${isoYear(e.date)} · ${fill(t.council.stripRowMeta, {
					total: String(e.seats.total),
					majority: String(e.seats.majority),
				})}`,
				groups: e.seats.groups.map((g) => ({ name: g.name, seats: String(g.seats) })),
				sourceHref: e.source_url,
			})),
			`${locale}: earlier councils values mismatch`,
		);

		// 5. Members default/contact sentence matches copy with election date & official host.
		const firstProfile = council.members.find((m) => m.profile_url !== null)?.profile_url ?? council.source_url;
		assert.equal(
			parseMembersContactNote(councilHtml),
			fill(t.council.membersDefaultNote, {
				date: formatIsoDate("2023-05-14", locale),
				host: urlHost(firstProfile),
			}),
			`${locale}: members note mismatch`,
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
