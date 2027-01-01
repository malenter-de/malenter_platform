// RFC 4180 CSV serialiser and inline data-URI builder for election tables.
// Pure string formatting: zero arithmetic, zero DOM dependencies.

import { csvDataHref } from "web-shared/csv";
import type { Locale } from "web-shared/locales";

export { csvDataHref };

export interface CsvTable {
	headers: readonly string[];
	rows: readonly (readonly (string | number | null | undefined)[])[];
}

function escapeCsvCell(value: string | number | null | undefined): string {
	if (value === null || value === undefined) return "";
	const str = String(value);
	if (/[",\r\n;]/.test(str)) {
		return `"${str.replaceAll('"', '""')}"`;
	}
	return str;
}

/** Serialise headers and rows to RFC 4180 CSV with CRLF line endings. */
export function serializeCsv(table: CsvTable): string {
	const lines = [
		table.headers.map(escapeCsvCell).join(","),
		...table.rows.map((row) => row.map(escapeCsvCell).join(",")),
	];
	return `${lines.join("\r\n")}\r\n`;
}

/** File name for an election page's table CSV download. */
export function electionCsvFileName(locale: Locale, slug: string, contestKind: string): string {
	const suffix = contestKind === "single" ? "" : `-${contestKind}`;
	return locale === "de" ? `wahl-${slug}${suffix}.csv` : `election-${slug}${suffix}.csv`;
}
