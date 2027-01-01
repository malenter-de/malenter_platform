// Every word and figure of /abstimmungen/ and /en/direct-votes/ against the
// answer it was built from: outcome, question, each option of each area with
// its share and votes, turnout, ballots, source reference, every step of every
// rule and every petition's note.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import * as format from "../src/lib/format.ts";
import { ensureFixtureDist, fixtureApiDir } from "./helpers/build.mjs";
import { visibleText } from "./helpers/council-dates-html.mjs";

const WORDS = {
	de: {
		outcome: {
			accepted: "Angenommen",
			rejected: "Abgelehnt",
			quorum_missed: "Quorum nicht erreicht",
			unknown: "Amtliches Ergebnis unbekannt",
		},
		votes: (n) => `${n} Stimmen`,
		ofEntitled: (p) => `(${p} der Stimmberechtigten)`,
		turnout: (p, v, e) => `Beteiligung: ${p} (${v} von ${e} Stimmberechtigten)`,
		ballots: (v, i) => `Gültige Stimmen: ${v} · Ungültige Stimmen: ${i}`,
		notMunicipal: (m) => `kein eigenes Gemeindeergebnis für ${m}`,
	},
	en: {
		outcome: {
			accepted: "Accepted",
			rejected: "Rejected",
			quorum_missed: "Quorum not reached",
			unknown: "Official outcome unknown",
		},
		votes: (n) => `${n} votes`,
		ofEntitled: (p) => `(${p} of eligible voters)`,
		turnout: (p, v, e) => `Turnout: ${p} (${v} of ${e} eligible voters)`,
		ballots: (v, i) => `Valid votes: ${v} · Invalid votes: ${i}`,
		notMunicipal: (m) => `not the municipal result for ${m}`,
	},
};

// visibleText() turns every kind of space into a plain one.
const plain = (text) => text.replace(/\s+/g, " ");
const formatCount = (value, locale) => plain(format.formatCount(value, locale));
const formatPercent = (value, locale) => plain(format.formatPercent(value, locale));

/** The parts of `html` that begin at each match of `start`. */
function parts(html, start) {
	const at = [...html.matchAll(start)].map((m) => m.index);
	return at.map((from, i) => html.slice(from, at[i + 1] ?? html.length));
}

function section(main, marker) {
	return parts(main, /<section\b[^>]*data-dv-(?:petitions|rules)\b/g).find((s) => s.slice(0, 400).includes(marker));
}

for (const [locale, rel] of [
	["de", "abstimmungen/index.html"],
	["en", "en/direct-votes/index.html"],
]) {
	test(`Direct votes (${locale}): every word and figure of the answer stands in its own card`, async () => {
		const w = WORDS[locale];
		const html = await readFile(path.join(ensureFixtureDist(), rel), "utf8");
		const main = html.match(/<main\b[\s\S]*?<\/main>/i)[0];
		const answer = JSON.parse(
			await readFile(path.join(fixtureApiDir, "v1/elections/039990001001/direct-votes.json"), "utf8"),
		);

		const cards = parts(main.split(/<section\b[^>]*data-dv-petitions/)[0], /<li\b[^>]*data-dv-vote="/g);
		assert.equal(cards.length, answer.votes.length);
		for (const [i, vote] of answer.votes.entries()) {
			const label = cards[i].match(/<span\b[^>]*data-dv-outcome-label[^>]*>([\s\S]*?)<\/span>/);
			assert.equal(visibleText(label[1]), w.outcome[vote.outcome], `vote ${i}: outcome`);
			assert.ok(visibleText(cards[i]).includes(vote.question_note[locale]), `vote ${i}: what it was about`);

			const boxes = parts(cards[i], /<section\b[^>]*data-dv-area-level="/g);
			assert.equal(boxes.length, vote.results.length);
			for (const [r, res] of vote.results.entries()) {
				const where = `vote ${i}, ${res.area_name[locale]}`;
				const text = visibleText(boxes[r]);
				const rows = parts(boxes[r], /<li\b[^>]*data-dv-pattern="/g).map(visibleText);
				assert.equal(rows.length, res.options.length, `${where}: options`);
				for (const [o, opt] of res.options.entries()) {
					assert.ok(rows[o].includes(opt.name[locale]), `${where}: name of option ${o}`);
					assert.ok(rows[o].includes(formatPercent(opt.share_percent, locale)), `${where}: share of option ${o}`);
					assert.ok(rows[o].includes(w.votes(formatCount(opt.votes, locale))), `${where}: votes of option ${o}`);
					if (opt.of_entitled_percent !== null) {
						const ofEntitled = w.ofEntitled(formatPercent(opt.of_entitled_percent, locale));
						assert.ok(rows[o].includes(ofEntitled), `${where}: share of the entitled, option ${o}`);
					}
				}
				if (res.turnout_percent !== null && res.voters !== null && res.entitled !== null) {
					const line = w.turnout(
						formatPercent(res.turnout_percent, locale),
						formatCount(res.voters, locale),
						formatCount(res.entitled, locale),
					);
					assert.ok(text.includes(line), `${where}: turnout line`);
				}
				if (res.valid !== null && res.invalid !== null) {
					const line = w.ballots(formatCount(res.valid, locale), formatCount(res.invalid, locale));
					assert.ok(text.includes(line), `${where}: ballot line`);
				}
				assert.equal(
					text.includes(w.notMunicipal(answer.area.name)),
					res.area_level !== "municipality",
					`${where}: said not to be the municipality's result`,
				);
				// The reference quotes a German document, on the English page too.
				const ref = boxes[r].match(/<span\b[^>]*data-dv-source-ref[^>]*>([\s\S]*?)<\/span>/);
				assert.ok(ref, `${where}: source reference`);
				assert.equal(visibleText(ref[1]), res.source_ref, `${where}: source reference`);
				assert.equal(/\blang="de"/.test(ref[0]), locale === "en", `${where}: language of the source reference`);
			}
		}

		const petitions = parts(section(main, "data-dv-petitions"), /<li\b[^>]*data-dv-petition="/g).map(visibleText);
		assert.equal(petitions.length, answer.petitions.length);
		for (const [i, petition] of answer.petitions.entries()) {
			assert.ok(petitions[i].includes(petition.title[locale]), `petition ${i}: title`);
			assert.ok(petitions[i].includes(petition.note[locale]), `petition ${i}: note`);
		}

		const rules = parts(section(main, "data-dv-rules"), /<article\b[^>]*data-dv-rule="/g);
		assert.equal(rules.length, answer.rules.length);
		for (const [i, rule] of answer.rules.entries()) {
			const list = rules[i].match(/<ol\b[^>]*class="[^"]*dv-steps[^"]*"[^>]*>([\s\S]*?)<\/ol>/)[1];
			const steps = [...list.matchAll(/<li\b[^>]*>([\s\S]*?)<\/li>/g)].map((m) => visibleText(m[1]));
			assert.deepEqual(
				steps,
				rule.steps.map((step) => step[locale]),
				`rule ${i}: steps`,
			);
		}
	});
}
