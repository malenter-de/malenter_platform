// Generate or verify src/lib/api/schema.d.ts from spec/api/termine.openapi.yaml.
import { runGenApiCli } from "web-shared/scripts/gen-api";

runGenApiCli(import.meta.url, [{ spec: "../../spec/api/termine.openapi.yaml", out: "src/lib/api/schema.d.ts" }]);
