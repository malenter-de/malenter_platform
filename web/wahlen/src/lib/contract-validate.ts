// Runtime validation of frozen read-API answers against spec/api/wahlen.openapi.yaml.
// Ensures any missing required field, wrong type, or unexpected property stops
// the static build with the exact file path and schema error.

import { readFileSync, statSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";
import Ajv2020 from "ajv/dist/2020.js";
import addFormats from "ajv-formats";
import YAML from "yaml";

const SPEC_DOC_ID = "https://wahlen.malenter.local/spec/wahlen.openapi.json";
const SPEC_REL_PATH = "spec/api/wahlen.openapi.yaml";

let cachedAjv: Ajv2020 | null = null;

function hasFile(filePath: string): boolean {
	try {
		return statSync(filePath).isFile();
	} catch {
		return false;
	}
}

function walkUpFor(startDir: string, relTarget: string): string | null {
	for (let cur = path.resolve(startDir); ; cur = path.dirname(cur)) {
		const hit = path.join(cur, relTarget);
		if (hasFile(hit)) return hit;
		if (path.dirname(cur) === cur) return null;
	}
}

function resolveSpecPath(): string {
	const here = path.dirname(fileURLToPath(import.meta.url));
	const found = walkUpFor(process.cwd(), SPEC_REL_PATH) ?? walkUpFor(here, SPEC_REL_PATH);
	if (!found) {
		throw new Error(`Could not locate ${SPEC_REL_PATH} above "${process.cwd()}" or "${here}".`);
	}
	return found;
}

function getValidator(schemaName: string) {
	if (!cachedAjv) {
		const specPath = resolveSpecPath();
		const spec = YAML.parse(readFileSync(specPath, "utf8")) as {
			components: { schemas: Record<string, unknown> };
		};
		const ajv = new Ajv2020({ allErrors: true, strict: true });
		addFormats(ajv);
		ajv.addKeyword("components");
		ajv.addSchema({
			$id: SPEC_DOC_ID,
			components: { schemas: spec.components.schemas },
		});
		cachedAjv = ajv;
	}
	const validate = cachedAjv.getSchema(`${SPEC_DOC_ID}#/components/schemas/${schemaName}`);
	if (!validate) {
		throw new Error(`Unknown OpenAPI schema "${schemaName}" in spec/api/wahlen.openapi.yaml.`);
	}
	return validate;
}

/**
 * Validate `payload` against the named OpenAPI schema; throw naming `filePath`
 * when the frozen answer violates the contract.
 */
export function assertValidAnswer<T>(schemaName: string, payload: unknown, filePath: string): T {
	const validate = getValidator(schemaName);
	if (!validate(payload)) {
		const details = (validate.errors ?? [])
			.map((err) => `${err.instancePath || "/"} ${err.message ?? "invalid"}`)
			.join("; ");
		throw new Error(`Invalid frozen wahlen API answer at "${filePath}" (${schemaName}): ${details}`);
	}
	return payload as T;
}
