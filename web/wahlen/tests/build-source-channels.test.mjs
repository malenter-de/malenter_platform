// Built-site verification for Findings 2 and 7 of wa-history-mirrors:
// - An election whose source is a kept copy (`channel = "mirror"`) renders its
//   bilingual `note`, uses a neutral heading ("Quellen" / "Sources") instead of
//   "Amtliche Quellen" / "Official sources", and links as "Aufbewahrte Kopie" /
//   "Open kept copy" (never "Amtliche Originaldatei" / "Open official file").
// - An election whose source is a transcription (`channel = "transcribed"`)
//   renders its bilingual `note`, uses the neutral heading, labels the channel
//   as a transcription of a printed official report, and links as a transcription
//   (never "Amtliche Originaldatei" / "Open official file").

import assert from "node:assert/strict";
import { cp, mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import os from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fixtureApiDir, pkgRoot, runWahlenBuild } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

const MIRROR_NOTE = {
	de: "Aus einer bei einem Forschungsprojekt aufbewahrten Kopie gelesen; stimmt mit dem gedruckten Bericht überein.",
	en: "Read from a kept copy held by a research project; agrees with the printed report.",
};
const TRANSCRIBED_NOTE = {
	de: "Aus einer 2024 erstellten Übertragung des gedruckten Berichts B VII 3/5 gelesen; Gemeindezeile am Scan geprüft.",
	en: "Read from a 2024 transcription of printed report B VII 3/5; municipality row verified against the scan.",
};

test("Findings 2 & 7: mirror and transcribed sources show their note and neither official heading nor official file link", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-src-channels-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-channels-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const electionsDir = path.join(apiCopy, "v1/elections/039990001001/elections");

		const btw21Path = path.join(electionsDir, "bundestagswahl-2021.json");
		const btw21 = JSON.parse(await readFile(btw21Path, "utf8"));
		btw21.sources = [
			{
				...btw21.sources[0],
				official_url: "https://github.com/example/archive/blob/deadbeef/raw_2000.xls",
				channel: "mirror",
				role: "primary",
				note: MIRROR_NOTE,
			},
		];
		await writeFile(btw21Path, JSON.stringify(btw21), "utf8");

		const btw17Path = path.join(electionsDir, "bundestagswahl-2017.json");
		const btw17 = JSON.parse(await readFile(btw17Path, "utf8"));
		btw17.sources = [
			{
				...btw17.sources[0],
				official_url: "https://github.com/example/archive/blob/deadbeef/sh_1998.xlsx",
				channel: "transcribed",
				role: "primary",
				note: TRANSCRIBED_NOTE,
			},
		];
		await writeFile(btw17Path, JSON.stringify(btw17), "utf8");

		const ew24Path = path.join(electionsDir, "europawahl-2024.json");
		const ew24 = JSON.parse(await readFile(ew24Path, "utf8"));
		ew24.sources = [
			{
				...ew24.sources[0],
				official_url: "https://reports.example/archive/B_VII_2_5_1988.pdf",
				channel: "transcribed",
				role: "primary",
				note: {
					de: "Zweimal von diesem Projekt aus dem Scan des gedruckten amtlichen Berichts gelesen (S. 52–53).",
					en: "Read twice by this project from the scan of the printed official report (pp. 52–53).",
				},
			},
		];
		await writeFile(ew24Path, JSON.stringify(ew24), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		// Mirror page (DE & EN)
		const mirrorDe = await readFile(path.join(outDir, "wahl/bundestagswahl-2021/index.html"), "utf8");
		const mirrorEn = await readFile(path.join(outDir, "en/election/bundestagswahl-2021/index.html"), "utf8");
		assert.match(
			mirrorDe,
			new RegExp(`data-source-note[^>]*>\\s*${MIRROR_NOTE.de.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*</p>`),
			"DE mirror page must render source note",
		);
		assert.match(
			mirrorEn,
			new RegExp(`data-source-note[^>]*>\\s*${MIRROR_NOTE.en.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*</p>`),
			"EN mirror page must render source note",
		);
		assert.doesNotMatch(
			mirrorDe,
			/Amtliche Quellen/,
			"DE mirror-only page must not head source box 'Amtliche Quellen'",
		);
		assert.doesNotMatch(
			mirrorEn,
			/Official sources/,
			"EN mirror-only page must not head source box 'Official sources'",
		);
		assert.doesNotMatch(
			mirrorDe,
			/Amtliche Originaldatei/,
			"DE mirror page must not call link 'Amtliche Originaldatei'",
		);
		assert.doesNotMatch(mirrorEn, /Open official file/, "EN mirror page must not call link 'Open official file'");
		assert.match(mirrorDe, /Aufbewahrte Kopie auf github\.com öffnen/);
		assert.match(mirrorEn, /Open kept copy on github\.com/);

		// Transcribed page (DE & EN)
		const transDe = await readFile(path.join(outDir, "wahl/bundestagswahl-2017/index.html"), "utf8");
		const transEn = await readFile(path.join(outDir, "en/election/bundestagswahl-2017/index.html"), "utf8");
		assert.match(
			transDe,
			new RegExp(`data-source-note[^>]*>\\s*${TRANSCRIBED_NOTE.de.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*</p>`),
			"DE transcribed page must render source note",
		);
		assert.match(
			transEn,
			new RegExp(`data-source-note[^>]*>\\s*${TRANSCRIBED_NOTE.en.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}\\s*</p>`),
			"EN transcribed page must render source note",
		);
		assert.doesNotMatch(transDe, /Amtliche Quellen/, "DE transcribed page must not head source box 'Amtliche Quellen'");
		assert.doesNotMatch(transEn, /Official sources/, "EN transcribed page must not head source box 'Official sources'");
		assert.doesNotMatch(
			transDe,
			/Amtliche Originaldatei/,
			"DE transcribed page must not call link 'Amtliche Originaldatei'",
		);
		assert.doesNotMatch(transEn, /Open official file/, "EN transcribed page must not call link 'Open official file'");
		assert.match(transDe, /Übertragung eines gedruckten amtlichen Berichts/);
		assert.match(transEn, /Transcription of a printed official report/);
		assert.match(transDe, /Übertragung auf github\.com öffnen/);
		assert.match(transEn, /Open transcription on github\.com/);

		// Own transcription pointing to an official printed PDF report:
		// must link to the printed report, never claim somebody else hosts a transcription.
		const pdfDe = await readFile(path.join(outDir, "wahl/europawahl-2024/index.html"), "utf8");
		const pdfEn = await readFile(path.join(outDir, "en/election/europawahl-2024/index.html"), "utf8");
		assert.match(pdfDe, /Gedruckten amtlichen Bericht auf reports\.example öffnen/);
		assert.match(pdfEn, /Open printed official report on reports\.example/);
		assert.doesNotMatch(pdfDe, /Übertragung auf reports\.example öffnen/);
		assert.doesNotMatch(pdfEn, /Open transcription on reports\.example/);
		assert.doesNotMatch(pdfDe, /Amtliche Quellen/);
		assert.doesNotMatch(pdfEn, /Official sources/);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});

test("Findings 2 & 4 (round 3): place with basis='all' and withheld turnout renders turnout_reason and card share on place page, contrasted against unknown basis", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-overflow-all-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-overflow-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const grwPath = path.join(apiCopy, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const grw = JSON.parse(await readFile(grwPath, "utf8"));
		const overflowNote = {
			kind: "reading",
			de: "Mindestens ein Wahlbezirk weist mehr Briefwahlstimmen als eigene Wahlscheine aus, während die Wahlscheine der gesamten Gemeinde alle Briefwahlstimmen abdecken. Das Gemeindeergebnis und alle Orte umfassen die Briefwahlstimmen; für den betroffenen Ort wird die Wahlbeteiligung wegen der höheren Zahl an Briefwahlstimmen nicht berechnet, die Stimmenanteile und Vergleiche bleiben ausgewiesen.",
			en: "At least one polling district records more postal votes than its own polling cards, while the municipality's total polling cards cover all postal votes. The municipality result and all places include postal votes; turnout is withheld for the affected place because postal votes exceed its own polling cards, while vote shares and comparisons remain shown.",
		};
		const turnoutReason = {
			de: "In diesem Ort wurden mehr Briefwahlstimmen gezählt als eigene Wahlscheine ausgegeben wurden; die Wahlbeteiligung wird daher nicht berechnet.",
			en: "This place recorded more postal votes than its own polling cards; turnout is therefore withheld.",
		};
		const affectedSlug = grw.places[0].slug;
		for (const [idx, place] of grw.places.entries()) {
			place.basis = "all";
			for (const c of place.contests) {
				c.turnout.basis = "all";
				if (idx === 0) {
					c.turnout.turnout_percent = null;
					c.turnout.turnout_reason = turnoutReason;
					c.turnout.with_card = 27;
					c.turnout.with_card_percent = 7.5;
				}
			}
		}
		grw.notes = [...(grw.notes ?? []), overflowNote];
		await writeFile(grwPath, JSON.stringify(grw), "utf8");

		// Contrast election: one place has basis='unknown' so the election page MUST say 'mixed' / 'gemischt'.
		const btw21Path = path.join(apiCopy, "v1/elections/039990001001/elections/bundestagswahl-2021.json");
		const btw21 = JSON.parse(await readFile(btw21Path, "utf8"));
		btw21.places[0].basis = "unknown";
		for (const c of btw21.places[0].contests) {
			c.turnout.basis = "unknown";
			c.turnout.turnout_percent = null;
			c.turnout.ballot_box_percent = null;
		}
		await writeFile(btw21Path, JSON.stringify(btw21), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		// 1. Election page with all places basis='all': neither 'nur an der Urne' nor 'gemischt'.
		const deHtml = await readFile(path.join(outDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
		const enHtml = await readFile(path.join(outDir, "en/election/gemeindewahl-2023/index.html"), "utf8");
		assert.doesNotMatch(deHtml, /nur an der Urne/, "DE page must not claim places counted at ballot box only");
		assert.doesNotMatch(deHtml, /gemischt \(Urne \/ gesamt\)/, "DE page must not claim mixed place bases");
		assert.doesNotMatch(deHtml, /Gezählt: gemischt/, "DE page must not claim mixed counting basis");
		assert.doesNotMatch(enHtml, /ballot box only/, "EN page must not claim places counted at ballot box only");
		assert.doesNotMatch(enHtml, /mixed \(ballot box \/ all\)/, "EN page must not claim mixed place bases");
		assert.ok(
			visibleText(deHtml).includes("für den betroffenen Ort wird die Wahlbeteiligung"),
			"DE election page must render the intra-municipality turnout note",
		);
		assert.ok(
			visibleText(enHtml).includes("turnout is withheld for the affected place"),
			"EN election page must render the intra-municipality turnout note",
		);

		// 2. Contrast election with one place basis='unknown': MUST warn about mixed basis
		// in plain language (P1 Req 5: no "gemischt" jargon; proves assertions above are non-vacuous).
		const contrastDe = await readFile(path.join(outDir, "wahl/bundestagswahl-2021/index.html"), "utf8");
		const contrastEn = await readFile(path.join(outDir, "en/election/bundestagswahl-2021/index.html"), "utf8");
		assert.match(contrastDe, /data-counting-basis="mixed"/, "DE contrast page must mark mixed basis");
		assert.match(contrastDe, /Briefwahl nicht überall dabei/, "DE contrast page must warn in plain German");
		assert.doesNotMatch(contrastDe, /\bgemischt\b/i, "DE contrast page must not use jargon 'gemischt'");
		assert.match(contrastEn, /data-counting-basis="mixed"/, "EN contrast page must mark mixed basis");
		assert.match(contrastEn, /Postal votes not included everywhere/, "EN contrast page must warn in plain English");

		// 3. Affected place page (DE & EN): renders turnout_reason AND published with_card_percent (7.5%).
		const placeDe = await readFile(path.join(outDir, `ort/${affectedSlug}/gemeinde/index.html`), "utf8");
		const placeEn = await readFile(path.join(outDir, `en/place/${affectedSlug}/municipal-council/index.html`), "utf8");
		const placeDeText = visibleText(placeDe);
		const placeEnText = visibleText(placeEn);
		assert.ok(
			placeDeText.includes("mehr Briefwahlstimmen gezählt als eigene Wahlscheine"),
			"DE place page must explain why turnout is withheld",
		);
		assert.ok(
			placeEnText.includes("recorded more postal votes than its own polling cards"),
			"EN place page must explain why turnout is withheld",
		);
		assert.match(placeDeText, /7,5\s*%/, "DE place page must publish polling-card share (7,5 %)");
		assert.match(placeEnText, /7\.5\s*%/, "EN place page must publish polling-card share (7.5%)");
		assert.match(placeDe, /data-place-turnout-reason/, "DE place election row must mark turnout reason");
		assert.match(placeEn, /data-place-turnout-reason/, "EN place election row must mark turnout reason");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});

test("reference-role source is labelled as a reference source, never as primary source", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-src-ref-role-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-ref-role-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const btw21Path = path.join(apiCopy, "v1/elections/039990001001/elections/bundestagswahl-2021.json");
		const btw21 = JSON.parse(await readFile(btw21Path, "utf8"));
		btw21.sources = [
			{
				...btw21.sources[0],
				id: "prim-2021",
				title: "Municipal primary file",
				role: "primary",
			},
			{
				...btw21.sources[0],
				id: "ref-kerg-2021",
				title: "National comparison table",
				role: "reference",
			},
		];
		await writeFile(btw21Path, JSON.stringify(btw21), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		const deHtml = await readFile(path.join(outDir, "wahl/bundestagswahl-2021/index.html"), "utf8");
		const enHtml = await readFile(path.join(outDir, "en/election/bundestagswahl-2021/index.html"), "utf8");

		const refItemRe =
			/<li\b[^>]*class="source-item"[^>]*>(?:(?!<\/li>)[\s\S])*?National comparison table[\s\S]*?<\/li>/;
		const deRefItem = deHtml.match(refItemRe)?.[0] ?? "";
		const enRefItem = enHtml.match(refItemRe)?.[0] ?? "";
		assert.ok(deRefItem, "DE page must render the reference source item");
		assert.ok(enRefItem, "EN page must render the reference source item");
		assert.doesNotMatch(deRefItem, /Hauptquelle/, "DE reference source must not be labelled Hauptquelle");
		assert.doesNotMatch(enRefItem, /Primary source/, "EN reference source must not be labelled Primary source");
		assert.match(deRefItem, /Vergleichsquelle/, "DE reference source must carry its reference label");
		assert.match(enRefItem, /Reference source/, "EN reference source must carry its reference label");
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});
