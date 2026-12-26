// Built-site tests for F8 (per-date differing place/address/status/source/correction and
// header cancellation rule) and Second-run Item 1 (long series >= 30 dates with place & source
// above the list, first 10 dates shown, remaining dates in script-free <details>).

import assert from "node:assert/strict";
import { cp, mkdir, mkdtemp, readFile, rm } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { pkgRoot, runTermineBuild } from "./helpers/build.mjs";
import { FIXTURE_NOW, generateFixture, writeFixtureBundle } from "./helpers/fixture.mjs";

const astroTmp = path.join(pkgRoot, ".astro");

function addDays(baseIso, offset) {
	const d = new Date(baseIso);
	d.setUTCDate(d.getUTCDate() + offset);
	return d.toISOString().slice(0, 10);
}

test("F8 + Item 1: differing series fields render per date, header cancels only when all dates are cancelled, and 32-date series folds after 10 under place & source", async () => {
	await mkdir(astroTmp, { recursive: true });
	const tmp = await mkdtemp(path.join(astroTmp, "test-series-"));
	const apiDir = path.join(tmp, "api");
	const outDir = path.join(tmp, "dist");
	try {
		await cp(path.join(pkgRoot, "tests/fixture/instance.toml"), path.join(tmp, "instance.toml"));
		const fx = generateFixture(FIXTURE_NOW);

		// 1. Modify the existing 4-date series (F8):
		//    - occurrence 0 cancelled (header must NOT say Abgesagt since others are confirmed!)
		//    - occurrence 1 moved to a different place + address, different source, and corrected: ["place"].
		const series = fx.dates.dates.filter((d) => d.series).sort((a, b) => a.starts_on.localeCompare(b.starts_on));
		assert.ok(series.length >= 3);
		const mixedSeriesId = series[0].event;
		series[0].status = "cancelled";
		series[0].licence = null;
		series[1].place = {
			...series[1].place,
			name: "Ausweichquartier Alte Meierei",
			address: "Meiereiweg 9",
		};
		series[1].source = {
			id: "kultur",
			name: "Kulturkreis Seedorf",
			url: "https://quellen.seedorf.invalid/kultur/meierei",
		};
		series[1].licence = "CC-BY-SA-4.0";
		series[1].corrected = ["place"];

		// 2. Add a 2-date series where EVERY date is cancelled -> header MUST say Abgesagt.
		const allCancelledId = "40000000-0000-4000-8000-000000000001";
		const template = fx.dates.dates.find((d) => d.starts_on === "2026-05-15" && d.place);
		assert.ok(template);
		for (let i = 0; i < 2; i += 1) {
			const on = addDays("2026-05-20T00:00:00Z", i * 7);
			fx.dates.dates.push({
				...template,
				event: allCancelledId,
				title: "Komplett abgesagte Reihe",
				starts_on: on,
				starts_at: `${on}T17:00:00+02:00`,
				ends_at: null,
				ends_on: null,
				series: true,
				status: "cancelled",
				change: null,
				corrected: [],
			});
		}

		// 3. Add a 32-date uniform series (Item 1: >= 30 dates, identical place & source).
		const longSeriesId = "50000000-0000-4000-8000-000000000001";
		for (let i = 0; i < 32; i += 1) {
			const on = addDays("2026-05-18T00:00:00Z", i * 7);
			fx.dates.dates.push({
				...template,
				event: longSeriesId,
				title: "Wöchentlicher Lauftreff am See",
				starts_on: on,
				starts_at: `${on}T18:30:00+02:00`,
				ends_at: null,
				ends_on: null,
				series: true,
				status: "confirmed",
				place: {
					name: "Bootshaus am See",
					address: "Uferweg 12",
					village: "seedorf",
					outside: false,
					lat: null,
					lon: null,
				},
				source: {
					id: "sport",
					name: "SV Waldhausen",
					url: "https://quellen.seedorf.invalid/sport/lauftreff",
				},
				further_sources: [],
				change: null,
				corrected: [],
			});
		}

		writeFixtureBundle(apiDir, fx);
		const res = runTermineBuild(apiDir, outDir);
		assert.equal(res.status, 0, `${res.stdout}\n${res.stderr}`);

		// Check F8 mixed series page.
		const mixedHtml = (await readFile(path.join(outDir, `termin/${mixedSeriesId}/index.html`), "utf8")).replace(
			/<script[\s\S]*?<\/script>/g,
			"",
		);
		const heroMatch = mixedHtml.match(/<header class="cal-hero">([\s\S]*?)<\/header>/);
		assert.ok(heroMatch, "must have hero header");
		assert.doesNotMatch(
			heroMatch[1],
			/Abgesagt/,
			"F8: header must NOT say Abgesagt when only some dates in the series are cancelled",
		);
		assert.doesNotMatch(heroMatch[1], /<s>/, "F8: header title must NOT be struck through when some dates stand");

		// Per-date differing place, address, source, correction & cancellation must appear on the date cards.
		assert.match(mixedHtml, /Ausweichquartier Alte Meierei/);
		assert.match(mixedHtml, /Meiereiweg 9/);
		assert.match(mixedHtml, /https:\/\/quellen\.seedorf\.invalid\/kultur\/meierei/);
		assert.match(mixedHtml, /data-event-occurrences[\s\S]*?Abgesagt/);
		assert.match(mixedHtml, /data-event-occurrences[\s\S]*?Meiereiweg 9/);
		assert.match(mixedHtml, /data-event-occurrences[\s\S]*?korrigiert:\s*Ort/);
		// M4: per-date differing licence must appear on the 2nd date card, not misrepresented as CC BY 4.0 for all dates.
		assert.match(mixedHtml, /data-event-occurrences[\s\S]*?CC BY-SA 4\.0/, "M4: 2nd date must show CC BY-SA 4.0");
		const mixedSourceBox = mixedHtml.match(/<section[^>]*aria-labelledby="event-source-heading"[\s\S]*?<\/section>/);
		assert.ok(mixedSourceBox);
		assert.doesNotMatch(
			mixedSourceBox[0],
			/CC BY 4\.0/,
			"M4: source summary must not claim a single CC BY 4.0 licence when occurrences differ",
		);

		// Check F8 all-cancelled series page.
		const cancelledHtml = await readFile(path.join(outDir, `termin/${allCancelledId}/index.html`), "utf8");
		const cancelledHero = cancelledHtml.match(/<header class="cal-hero">([\s\S]*?)<\/header>/);
		assert.ok(cancelledHero);
		assert.match(cancelledHero[1], /Abgesagt/, "F8: header MUST say Abgesagt when every coming date is cancelled");
		assert.match(cancelledHero[1], /<s>Komplett abgesagte Reihe<\/s>/);

		// Check Item 1: 32-date series page.
		const longHtml = (await readFile(path.join(outDir, `termin/${longSeriesId}/index.html`), "utf8")).replace(
			/<script[\s\S]*?<\/script>/g,
			"",
		);
		const placePos = longHtml.indexOf('id="event-place-heading"');
		const sourcePos = longHtml.indexOf('id="event-source-heading"');
		const datesPos = longHtml.indexOf("data-event-occurrences");
		assert.ok(placePos > 0 && sourcePos > 0 && datesPos > 0);
		assert.ok(placePos < datesPos, "Item 1: place section must stand above the list of dates");
		assert.ok(sourcePos < datesPos, "Item 1: source section must stand above the list of dates");

		const primaryUlMatch = longHtml.match(/<ul[^>]*data-event-occurrences[^>]*>([\s\S]*?)<\/ul>/);
		assert.ok(primaryUlMatch);
		const primaryCards = (primaryUlMatch[1].match(/class="cal-card(?:\s|")/g) ?? []).length;
		assert.equal(primaryCards, 10, `Item 1: primary list must show next 10 dates (got ${primaryCards})`);

		const detailsMatch = longHtml.match(/<details[^>]*data-more-occurrences[^>]*>([\s\S]*?)<\/details>/);
		assert.ok(detailsMatch, "Item 1: remaining dates must be in a <details data-more-occurrences> element");
		const summaryMatch = detailsMatch[1].match(/<summary[^>]*>([\s\S]*?)<\/summary>/);
		assert.ok(summaryMatch?.[1].includes("22"), `summary must name 22 remaining dates: ${summaryMatch?.[1]}`);
		const foldedCards = (detailsMatch[1].match(/class="cal-card(?:\s|")/g) ?? []).length;
		assert.equal(foldedCards, 22, `Item 1: <details> must contain the other 22 dates (got ${foldedCards})`);

		// Common place/address ("Uferweg 12") is shown once above, not repeated 32 times on every card.
		assert.equal((longHtml.match(/Uferweg 12/g) ?? []).length, 1, "F8: uniform place/address shown once");
	} finally {
		await rm(tmp, { recursive: true, force: true });
	}
});
