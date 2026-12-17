// Unit tests for German euro, share, signed change and date formatting.

import assert from "node:assert/strict";
import { test } from "node:test";
import {
	formatDate,
	formatEuroExact,
	formatEuroShort,
	formatShare,
	formatSignedChange,
	formatSignedChangeExact,
	formatSignedShareChange,
} from "../src/lib/format.ts";

const NBSP = "\u00A0";

test("formatEuroExact formats positive, negative and zero amounts", () => {
	assert.equal(formatEuroExact(31_156_300), `31.156.300${NBSP}€`);
	assert.equal(formatEuroExact(9_999), `9.999${NBSP}€`);
	assert.equal(formatEuroExact(0), `0${NBSP}€`);
	assert.equal(formatEuroExact(-0), `0${NBSP}€`);
	assert.equal(formatEuroExact(-1_250), `-1.250${NBSP}€`);
	assert.equal(formatEuroExact(-31_156_300), `-31.156.300${NBSP}€`);
});

test("formatEuroShort uses Mio., Tsd., Mrd. and exact form below 10,000", () => {
	assert.equal(formatEuroShort(31_156_300), `31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(20_000_000), `20,0${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(845_000), `845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(10_000), `10${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(9_999), `9.999${NBSP}€`);
	assert.equal(formatEuroShort(0), `0${NBSP}€`);
	assert.equal(formatEuroShort(-0), `0${NBSP}€`);
	assert.equal(formatEuroShort(-9_999), `-9.999${NBSP}€`);
	assert.equal(formatEuroShort(-845_000), `-845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatEuroShort(-31_156_300), `-31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(999_600), `1,0${NBSP}Mio.${NBSP}€`);
	assert.equal(formatEuroShort(1_250_000_000), `1,3${NBSP}Mrd.${NBSP}€`);
});

test("formatShare formats fractions as German percentages", () => {
	assert.equal(formatShare(0.5), `50,0${NBSP}%`);
	assert.equal(formatShare(0.35), `35,0${NBSP}%`);
	assert.equal(formatShare(0), `0,0${NBSP}%`);
	assert.equal(formatShare(-0), `0,0${NBSP}%`);
	assert.equal(formatShare(-0.123), `-12,3${NBSP}%`);
});

test("formatSignedChange and exact/percent variants mark direction and leave zero unsigned", () => {
	assert.equal(formatSignedChange(500_000), `+500${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatSignedChange(31_156_300), `+31,2${NBSP}Mio.${NBSP}€`);
	assert.equal(formatSignedChange(500), `+500${NBSP}€`);
	assert.equal(formatSignedChange(0), `0${NBSP}€`);
	assert.equal(formatSignedChange(-0), `0${NBSP}€`);
	assert.equal(formatSignedChange(-500), `-500${NBSP}€`);
	assert.equal(formatSignedChange(-845_000), `-845${NBSP}Tsd.${NBSP}€`);
	assert.equal(formatSignedChange(-2_400_000), `-2,4${NBSP}Mio.${NBSP}€`);

	assert.equal(formatSignedChangeExact(500_000), `+500.000${NBSP}€`);
	assert.equal(formatSignedChangeExact(0), `0${NBSP}€`);
	assert.equal(formatSignedChangeExact(-500_000), `-500.000${NBSP}€`);

	assert.equal(formatSignedShareChange(0.042), `+4,2${NBSP}%`);
	assert.equal(formatSignedShareChange(0), `0,0${NBSP}%`);
	assert.equal(formatSignedShareChange(-0.042), `-4,2${NBSP}%`);
});

test("formatDate formats ISO dates in German and rejects invalid timestamps", () => {
	assert.equal(formatDate("2026-01-15T10:00:00Z"), "15. Januar 2026");
	assert.throws(() => formatDate("not-a-date"), /Invalid ISO timestamp/);
});
