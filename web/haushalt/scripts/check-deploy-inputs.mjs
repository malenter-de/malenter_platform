// Validate optional dataset workflow inputs for .github/workflows/haushalt.yml.
// An empty `population` or `finance_stats` input fails with a sentence naming
// that input unless `without` lists it on purpose.

import { realpathSync } from "node:fs";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

export const OPTIONAL_DATASET_PARTS = ["population", "finance_stats"];

function comparePaths(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Validate optional dataset workflow inputs against the explicit `without` list.
 *
 * @param {{ population?: string; financeStats?: string; without?: string }} inputs
 * @returns {{ ok: boolean; errors: string[]; omitted: string[] }}
 */
export function validateDatasetInputs({ population = "", financeStats = "", without = "" }) {
	const pop = population.trim();
	const fsTag = financeStats.trim();
	const withoutRaw = without.trim();
	const tokens = withoutRaw.length === 0 ? [] : withoutRaw.split(/[\s,]+/).filter((t) => t.length > 0);
	const allowed = new Set(OPTIONAL_DATASET_PARTS);
	/** @type {Set<string>} */
	const withoutSet = new Set();
	/** @type {string[]} */
	const errors = [];

	for (const token of tokens) {
		if (!allowed.has(token)) {
			errors.push(`Unknown part in input 'without': '${token}'. Allowed values: ${OPTIONAL_DATASET_PARTS.join(", ")}.`);
		} else {
			withoutSet.add(token);
		}
	}

	if (pop.length === 0 && !withoutSet.has("population")) {
		errors.push(
			"Input 'population' is empty; pass a bevoelkerung-data-<label> release tag, or list 'population' in 'without' to omit it on purpose.",
		);
	} else if (pop.length > 0 && withoutSet.has("population")) {
		errors.push("Input 'population' is set, so 'population' cannot also be listed in 'without'.");
	}

	if (fsTag.length === 0 && !withoutSet.has("finance_stats")) {
		errors.push(
			"Input 'finance_stats' is empty; pass a finanzstatistik-data-<label> release tag, or list 'finance_stats' in 'without' to omit it on purpose.",
		);
	} else if (fsTag.length > 0 && withoutSet.has("finance_stats")) {
		errors.push("Input 'finance_stats' is set, so 'finance_stats' cannot also be listed in 'without'.");
	}

	return {
		ok: errors.length === 0,
		errors,
		omitted: [...withoutSet].sort(comparePaths),
	};
}

function isCliEntrypoint(argvEntry) {
	if (!argvEntry) return false;
	const scriptFile = fileURLToPath(import.meta.url);
	try {
		return realpathSync(argvEntry) === realpathSync(scriptFile);
	} catch {
		return path.resolve(argvEntry) === scriptFile;
	}
}

if (isCliEntrypoint(process.argv[1])) {
	const result = validateDatasetInputs({
		population: process.env.INPUT_POPULATION ?? "",
		financeStats: process.env.INPUT_FINANCE_STATS ?? "",
		without: process.env.INPUT_WITHOUT ?? "",
	});
	if (!result.ok) {
		for (const err of result.errors) {
			console.error(err);
		}
		process.exit(1);
	}
	for (const part of result.omitted) {
		console.log(`Omitting optional dataset '${part}' as requested by input 'without'.`);
	}
}
