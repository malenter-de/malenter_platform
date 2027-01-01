// Unit tests for seriesContestNotes: continuation notes stay on the continued
// contest only (hiding from first_vote), while unjoined ballot-structure break
// notes stay visible across every contest of that election kind.

import assert from "node:assert/strict";
import { test } from "node:test";
import { seriesContestNotes } from "../src/lib/routes.ts";

const NOTE = {
	de: "Bis 1994 hatte man eine Stimme, seit 1998 zwei. Beide Stimmtypen werden nicht miteinander verglichen.",
	en: "Until 1994 voters had one vote, since 1998 two. The two vote types are not compared with each other.",
};

function makeSeries(contest, points) {
	return {
		party: { key: "alp", short_name: "ALP", name: "Alpha Partei", kind: "party" },
		contest,
		folded: false,
		latest_presence: "stood",
		points,
	};
}

test("seriesContestNotes shows break notes on every contest when no continuation remapped a line", () => {
	const series = [
		makeSeries("single", [{ election: "landtagswahl-1994", date: "1994-03-20", share_percent: 60.0 }]),
		makeSeries("second_vote", [{ election: "landtagswahl-1998", date: "1998-03-20", share_percent: 55.0 }]),
		makeSeries("first_vote", [{ election: "landtagswahl-1998", date: "1998-03-20", share_percent: 55.0 }]),
	];
	assert.deepEqual(seriesContestNotes([NOTE], series, "single"), [NOTE]);
	assert.deepEqual(seriesContestNotes([NOTE], series, "second_vote"), [NOTE]);
	assert.deepEqual(seriesContestNotes([NOTE], series, "first_vote"), [NOTE]);
});

test("seriesContestNotes keeps continuation notes on second_vote and hides them from first_vote", () => {
	const series = [
		makeSeries("second_vote", [
			{ election: "landtagswahl-1994", date: "1994-03-20", share_percent: 60.0, source_contest: "single" },
			{ election: "landtagswahl-1998", date: "1998-03-20", share_percent: 55.0 },
		]),
		makeSeries("first_vote", [{ election: "landtagswahl-1998", date: "1998-03-20", share_percent: 55.0 }]),
	];
	assert.deepEqual(seriesContestNotes([NOTE], series, "second_vote"), [NOTE]);
	assert.deepEqual(seriesContestNotes([NOTE], series, "first_vote"), []);
});

test("seriesContestNotes shows the notes on first_vote when a one-vote election lies between its figures", () => {
	const series = [
		makeSeries("second_vote", [
			{ election: "landtagswahl-1990", date: "1990-03-20", share_percent: 50.0, source_contest: "single" },
			{ election: "landtagswahl-1994", date: "1994-03-20", share_percent: 60.0 },
			{ election: "landtagswahl-1998", date: "1998-03-20", share_percent: 55.0, source_contest: "single" },
			{ election: "landtagswahl-2002", date: "2002-03-20", share_percent: 45.0 },
		]),
		makeSeries("first_vote", [
			{ election: "landtagswahl-1994", date: "1994-03-20", share_percent: 60.0 },
			{ election: "landtagswahl-2002", date: "2002-03-20", share_percent: 45.0 },
		]),
	];
	assert.deepEqual(seriesContestNotes([NOTE], series, "first_vote"), [NOTE]);
});
