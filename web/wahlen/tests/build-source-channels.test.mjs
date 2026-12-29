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
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});

test("Finding 2 (round 2): election where every place is basis='all' and one place withholds turnout says neither 'nur an der Urne' nor 'gemischt'", async () => {
	const tmpRoot = await mkdtemp(path.join(os.tmpdir(), "wahlen-overflow-all-"));
	const apiCopy = path.join(tmpRoot, "api");
	const outDir = path.join(pkgRoot, `.astro/test-dist-overflow-${process.pid}`);
	try {
		await cp(fixtureApiDir, apiCopy, { recursive: true });
		const grwPath = path.join(apiCopy, "v1/elections/039990001001/elections/gemeindewahl-2023.json");
		const grw = JSON.parse(await readFile(grwPath, "utf8"));
		// Set every place to basis='all', withhold turnout_percent on the first place while keeping its shares,
		// and attach the intra-municipality overflow reader note.
		const overflowNote = {
			de: "Mindestens ein Wahlbezirk weist mehr Briefwahlstimmen als eigene Wahlscheine aus, während die Wahlscheine der gesamten Gemeinde alle Briefwahlstimmen abdecken. Das Gemeindeergebnis und alle Orte umfassen die Briefwahlstimmen; für den betroffenen Ort wird die Wahlbeteiligung wegen der höheren Zahl an Briefwahlstimmen nicht berechnet, die Stimmenanteile und Vergleiche bleiben ausgewiesen.",
			en: "At least one polling district records more postal votes than its own polling cards, while the municipality's total polling cards cover all postal votes. The municipality result and all places include postal votes; turnout is withheld for the affected place because postal votes exceed its own polling cards, while vote shares and comparisons remain shown.",
		};
		for (const [idx, place] of grw.places.entries()) {
			place.basis = "all";
			for (const c of place.contests) {
				c.turnout.basis = "all";
				if (idx === 0) {
					c.turnout.turnout_percent = null;
					c.turnout.with_card_percent = null;
				}
			}
		}
		grw.notes = [...(grw.notes ?? []), overflowNote];
		await writeFile(grwPath, JSON.stringify(grw), "utf8");

		const res = runWahlenBuild(apiCopy, outDir, {
			WAHLEN_INSTANCE_FILE: path.join(pkgRoot, "tests/fixture/instance.toml"),
		});
		assert.equal(res.status, 0, `wahlen build failed:\n${res.stdout}\n${res.stderr}`);

		const deHtml = await readFile(path.join(outDir, "wahl/gemeindewahl-2023/index.html"), "utf8");
		const enHtml = await readFile(path.join(outDir, "en/election/gemeindewahl-2023/index.html"), "utf8");
		assert.doesNotMatch(deHtml, /nur an der Urne/, "DE page must not claim places counted at ballot box only");
		assert.doesNotMatch(deHtml, /gemischt \(Urne \/ gesamt\)/, "DE page must not claim mixed place bases");
		assert.doesNotMatch(deHtml, /Gezählt: gemischt/, "DE page must not claim mixed counting basis");
		assert.doesNotMatch(enHtml, /ballot box only/, "EN page must not claim places counted at ballot box only");
		assert.doesNotMatch(enHtml, /mixed \(ballot box \/ all\)/, "EN page must not claim mixed place bases");
		assert.ok(
			visibleText(deHtml).includes("für den betroffenen Ort wird die Wahlbeteiligung"),
			"DE page must render the intra-municipality turnout note",
		);
		assert.ok(
			visibleText(enHtml).includes("turnout is withheld for the affected place"),
			"EN page must render the intra-municipality turnout note",
		);
	} finally {
		await rm(tmpRoot, { recursive: true, force: true });
		await rm(outDir, { recursive: true, force: true });
	}
});
