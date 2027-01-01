// Generate or verify src/lib/api/schema.d.ts from spec/api/wahlen.openapi.yaml.
import { runGenApiCli } from "web-shared/scripts/gen-api";

runGenApiCli(import.meta.url, [{ spec: "../../spec/api/wahlen.openapi.yaml", out: "src/lib/api/schema.d.ts" }]);
