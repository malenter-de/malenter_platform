// Generate or verify TypeScript types from the budget, population and finance-statistics contracts.
import { runGenApiCli } from "web-shared/scripts/gen-api";

export const CONTRACTS = [
	{ spec: "../../spec/api/haushalt.openapi.yaml", out: "src/lib/api/schema.d.ts" },
	{ spec: "../../spec/api/bevoelkerung.openapi.yaml", out: "src/lib/api/population-schema.d.ts" },
	{ spec: "../../spec/api/finanzstatistik.openapi.yaml", out: "src/lib/api/finance-stats-schema.d.ts" },
];

runGenApiCli(import.meta.url, CONTRACTS);
