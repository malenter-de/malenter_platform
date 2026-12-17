// "/en/{plan}/unit/{slug}/{statement}-{part}.csv": static UTF-8 CSV for one unit table (English headers).
import type { APIRoute } from "astro";
import { getUnit, type Statement } from "../../../../../lib/api/index.ts";
import { serializeTableCsv } from "../../../../../lib/budget.ts";
import { getTableCsvPaths } from "../../../../../lib/static-paths.ts";
import { buildCsvHeaders } from "../../../../../lib/view-helpers.ts";

export const getStaticPaths = () => getTableCsvPaths();

export const GET: APIRoute = async ({ props }) => {
	const { ars, planYear, slug, statement, part } = props as {
		ars: string;
		planYear: number;
		slug: string;
		statement: Statement;
		part: number;
	};
	const detail = await getUnit(ars, planYear, slug);
	const table = detail.tables.find((t) => t.statement === statement && t.part === part);
	if (!table) {
		return new Response("Table not found", { status: 404 });
	}
	const csv = serializeTableCsv(table, buildCsvHeaders(table, "en"));
	return new Response(csv, {
		headers: {
			"Content-Type": "text/csv; charset=utf-8",
		},
	});
};
