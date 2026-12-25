// Frozen read-API client for the elections portal.
// Reads answers from WAHLEN_API_DIR using the shared frozen-API boundary and
// validates every payload against spec/api/wahlen.openapi.yaml.

import path from "node:path";
import process from "node:process";
import {
	assertArs,
	formatAreaLabel,
	formatAvailableAreas,
	readFrozenJsonAt,
	resolveRequiredApiDir,
} from "../../shared/frozen.ts";
import { assertValidAnswer } from "../contract-validate.ts";
import type { components } from "./schema.d.ts";

export type Area = components["schemas"]["Area"];
export type AreaList = components["schemas"]["AreaList"];
export type Basis = components["schemas"]["Basis"];
export type Catalogue = components["schemas"]["Catalogue"];
export type Comparison = components["schemas"]["Comparison"];
export type ContestResult = components["schemas"]["ContestResult"];
export type ElectionDetail = components["schemas"]["ElectionDetail"];
export type ElectionKind = components["schemas"]["ElectionKind"];
export type ElectionRef = components["schemas"]["ElectionRef"];
export type Gap = components["schemas"]["Gap"];
export type OptionResult = components["schemas"]["OptionResult"];
export type Party = components["schemas"]["Party"];
export type PlaceResult = components["schemas"]["PlaceResult"];
export type Release = components["schemas"]["Release"];
export type Seats = components["schemas"]["Seats"];
export type Source = components["schemas"]["Source"];
export type Text = components["schemas"]["Text"];
export type Turnout = components["schemas"]["Turnout"];
export type UnitResult = components["schemas"]["UnitResult"];

const ENV_VAR = "WAHLEN_API_DIR";
const JSON_OPTS = { envVar: ENV_VAR, label: "wahlen" } as const;

export function resolveApiDir(): string {
	return resolveRequiredApiDir(ENV_VAR);
}

async function loadValidated<T>(operationPath: string, schemaName: string): Promise<{ data: T; filePath: string }> {
	const apiDir = resolveApiDir();
	const raw = await readFrozenJsonAt<unknown>(apiDir, operationPath, JSON_OPTS);
	const filePath = path.join(apiDir, `${operationPath.replace(/^\/+/, "")}.json`);
	return { data: assertValidAnswer<T>(schemaName, raw, filePath), filePath };
}

export async function listElectionAreas(): Promise<AreaList> {
	return (await loadValidated<AreaList>("v1/elections", "AreaList")).data;
}

export async function resolveMunicipality(): Promise<{ release: Release; area: Area }> {
	const list = await listElectionAreas();
	if (list.areas.length === 0) {
		throw new Error(`Elections release at "${resolveApiDir()}" holds no municipalities in v1/elections.json.`);
	}
	const explicitArs = process.env.WAHLEN_ARS?.trim();
	if (explicitArs) {
		assertArs(explicitArs);
		const found = list.areas.find((entry) => entry.ars === explicitArs);
		if (!found) {
			throw new Error(
				`Elections release at "${resolveApiDir()}" does not contain area ${formatAreaLabel(explicitArs)}. Available areas: ${formatAvailableAreas(list.areas)}.`,
			);
		}
		return { release: list.release, area: found };
	}
	if (list.areas.length > 1) {
		throw new Error(
			`Elections release at "${resolveApiDir()}" holds multiple municipalities (${formatAvailableAreas(list.areas)}); set WAHLEN_ARS to choose one.`,
		);
	}
	return { release: list.release, area: list.areas[0] };
}

export async function getElections(ars: string, expectedReleaseLabel?: string): Promise<Catalogue> {
	assertArs(ars);
	const { data, filePath } = await loadValidated<Catalogue>(`v1/elections/${ars}`, "Catalogue");
	if (data.area.ars !== ars) {
		throw new Error(`Frozen wahlen answer "${filePath}" carries area.ars="${data.area.ars}", expected "${ars}".`);
	}
	if (expectedReleaseLabel && data.release.label !== expectedReleaseLabel) {
		throw new Error(
			`Frozen wahlen answer "${filePath}" carries release.label="${data.release.label}", expected "${expectedReleaseLabel}".`,
		);
	}
	return data;
}

export async function getElection(ars: string, slug: string, expectedReleaseLabel?: string): Promise<ElectionDetail> {
	assertArs(ars);
	if (!/^[a-z0-9-]+$/.test(slug)) {
		throw new Error(`Invalid election slug "${slug}".`);
	}
	const { data, filePath } = await loadValidated<ElectionDetail>(
		`v1/elections/${ars}/elections/${slug}`,
		"ElectionDetail",
	);
	if (data.election.slug !== slug) {
		throw new Error(
			`Frozen wahlen answer "${filePath}" carries election.slug="${data.election.slug}", expected "${slug}".`,
		);
	}
	if (data.area.ars !== ars) {
		throw new Error(`Frozen wahlen answer "${filePath}" carries area.ars="${data.area.ars}", expected "${ars}".`);
	}
	if (expectedReleaseLabel && data.release.label !== expectedReleaseLabel) {
		throw new Error(
			`Frozen wahlen answer "${filePath}" carries release.label="${data.release.label}", expected "${expectedReleaseLabel}".`,
		);
	}
	return data;
}
