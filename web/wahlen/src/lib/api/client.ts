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
} from "web-shared/frozen";
import { assertValidAnswer } from "../contract-validate.ts";
import { adaptPackageTexts } from "../package-text-words.ts";
import { loadOptionalWahlenWordsSync } from "../portal-config.ts";
import type { components } from "./schema.d.ts";

export type Area = components["schemas"]["Area"];
export type AreaList = components["schemas"]["AreaList"];
export type Basis = components["schemas"]["Basis"];
export type Catalogue = components["schemas"]["Catalogue"];
export type CodeTexts = components["schemas"]["CodeTexts"];
export type ComingList = components["schemas"]["ComingList"];
export type Comparison = components["schemas"]["Comparison"];
export type ContestFindings = components["schemas"]["ContestFindings"];
export type ContestResult = components["schemas"]["ContestResult"];
export type Council = components["schemas"]["Council"];
export type DirectVote = components["schemas"]["DirectVote"];
export type DirectVoteOption = components["schemas"]["DirectVoteOption"];
export type DirectVoteOptionResult = components["schemas"]["DirectVoteOptionResult"];
export type DirectVotePetition = components["schemas"]["DirectVotePetition"];
export type DirectVoteResult = components["schemas"]["DirectVoteResult"];
export type DirectVoteRule = components["schemas"]["DirectVoteRule"];
export type DirectVotes = components["schemas"]["DirectVotes"];
export type ElectionDetail = components["schemas"]["ElectionDetail"];
export type ElectionKind = components["schemas"]["ElectionKind"];
export type ElectionNote = components["schemas"]["ElectionNote"];
export type ElectionNoteKind = components["schemas"]["ElectionNoteKind"];
export type ElectionRef = components["schemas"]["ElectionRef"];
export type ElectionReference = components["schemas"]["ElectionReference"];
export type FindingAgainstArea = components["schemas"]["FindingAgainstArea"];
export type FindingChange = components["schemas"]["FindingChange"];
export type FindingOption = components["schemas"]["FindingOption"];
export type FoldedRest = components["schemas"]["FoldedRest"];
export type Gap = components["schemas"]["Gap"];
export type History = components["schemas"]["History"];
export type OptionAgainst = components["schemas"]["OptionAgainst"];
export type OptionResult = components["schemas"]["OptionResult"];
export type Party = components["schemas"]["Party"];
export type PartySeries = components["schemas"]["PartySeries"];
export type PlaceDetail = components["schemas"]["PlaceDetail"];
export type PlaceList = components["schemas"]["PlaceList"];
export type PlaceMembership = components["schemas"]["PlaceMembership"];
export type PlaceResult = components["schemas"]["PlaceResult"];
export type PlacesContestFindings = components["schemas"]["PlacesContestFindings"];
export type PlacesPartySpread = components["schemas"]["PlacesPartySpread"];
export type ReferenceContestResult = components["schemas"]["ReferenceContestResult"];
export type ReferenceSeries = components["schemas"]["ReferenceSeries"];
export type Release = components["schemas"]["Release"];
export type Seats = components["schemas"]["Seats"];
export type SeriesBasis = components["schemas"]["SeriesBasis"];
export type SeriesContestFindings = components["schemas"]["SeriesContestFindings"];
export type SeriesElectionSnapshot = components["schemas"]["SeriesElectionSnapshot"];
export type SeriesLeader = components["schemas"]["SeriesLeader"];
export type SeriesPoint = components["schemas"]["SeriesPoint"];
export type SeriesSnapshotOption = components["schemas"]["SeriesSnapshotOption"];
export type Source = components["schemas"]["Source"];
export type Text = components["schemas"]["Text"];
export type Turnout = components["schemas"]["Turnout"];
export type TurnoutHistory = components["schemas"]["TurnoutHistory"];
export type TurnoutSeries = components["schemas"]["TurnoutSeries"];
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
	const validated = assertValidAnswer<T>(schemaName, raw, filePath);
	return { data: adaptPackageTexts(validated, loadOptionalWahlenWordsSync()), filePath };
}

function assertAreaAndRelease(
	data: { area: Area; release: Release },
	filePath: string,
	ars: string,
	expectedReleaseLabel?: string,
): void {
	if (data.area.ars !== ars) {
		throw new Error(`Frozen wahlen answer "${filePath}" carries area.ars="${data.area.ars}", expected "${ars}".`);
	}
	if (expectedReleaseLabel && data.release.label !== expectedReleaseLabel) {
		throw new Error(
			`Frozen wahlen answer "${filePath}" carries release.label="${data.release.label}", expected "${expectedReleaseLabel}".`,
		);
	}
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
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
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
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
	return data;
}

export async function listPlaces(ars: string, expectedReleaseLabel?: string): Promise<PlaceList> {
	assertArs(ars);
	const { data, filePath } = await loadValidated<PlaceList>(`v1/elections/${ars}/places`, "PlaceList");
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
	return data;
}

export async function getPlace(ars: string, slug: string, expectedReleaseLabel?: string): Promise<PlaceDetail> {
	assertArs(ars);
	if (!/^[a-z0-9-]+$/.test(slug)) {
		throw new Error(`Invalid place slug "${slug}".`);
	}
	const { data, filePath } = await loadValidated<PlaceDetail>(`v1/elections/${ars}/places/${slug}`, "PlaceDetail");
	if (data.slug !== slug) {
		throw new Error(`Frozen wahlen answer "${filePath}" carries slug="${data.slug}", expected "${slug}".`);
	}
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
	return data;
}

export async function getHistory(ars: string, kind: ElectionKind, expectedReleaseLabel?: string): Promise<History> {
	assertArs(ars);
	if (!/^[a-z_]+$/.test(kind)) {
		throw new Error(`Invalid election kind "${kind}".`);
	}
	const { data, filePath } = await loadValidated<History>(`v1/elections/${ars}/history/${kind}`, "History");
	if (data.kind !== kind) {
		throw new Error(`Frozen wahlen answer "${filePath}" carries kind="${data.kind}", expected "${kind}".`);
	}
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
	return data;
}

export async function getTurnoutHistory(ars: string, expectedReleaseLabel?: string): Promise<TurnoutHistory> {
	assertArs(ars);
	const { data, filePath } = await loadValidated<TurnoutHistory>(`v1/elections/${ars}/turnout`, "TurnoutHistory");
	assertAreaAndRelease(data, filePath, ars, expectedReleaseLabel);
	return data;
}

function isMissingFileError(error: unknown): boolean {
	if (!(error instanceof Error)) return false;
	const cause = (error as { cause?: unknown }).cause as { code?: unknown } | undefined;
	return cause?.code === "ENOENT";
}

async function loadOptionalValidated<T>(
	operationPath: string,
	schemaName: string,
): Promise<{ data: T; filePath: string } | null> {
	const apiDir = resolveApiDir();
	let raw: unknown;
	try {
		raw = await readFrozenJsonAt<unknown>(apiDir, operationPath, JSON_OPTS);
	} catch (error) {
		if (isMissingFileError(error)) return null;
		throw error;
	}
	const filePath = path.join(apiDir, `${operationPath.replace(/^\/+/, "")}.json`);
	return { data: assertValidAnswer<T>(schemaName, raw, filePath), filePath };
}

export async function getOptionalCouncil(ars: string, expectedReleaseLabel?: string): Promise<Council | null> {
	assertArs(ars);
	const loaded = await loadOptionalValidated<Council>(`v1/elections/${ars}/council`, "Council");
	if (!loaded) return null;
	const { data, filePath } = loaded;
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

export async function getOptionalComingElections(
	ars: string,
	expectedReleaseLabel?: string,
): Promise<ComingList | null> {
	assertArs(ars);
	const loaded = await loadOptionalValidated<ComingList>(`v1/elections/${ars}/coming`, "ComingList");
	if (!loaded) return null;
	assertAreaAndRelease(loaded.data, loaded.filePath, ars, expectedReleaseLabel);
	return loaded.data;
}

export async function getOptionalDirectVotes(ars: string, expectedReleaseLabel?: string): Promise<DirectVotes | null> {
	assertArs(ars);
	const loaded = await loadOptionalValidated<DirectVotes>(`v1/elections/${ars}/direct-votes`, "DirectVotes");
	if (!loaded) return null;
	assertAreaAndRelease(loaded.data, loaded.filePath, ars, expectedReleaseLabel);
	return loaded.data;
}

export async function getOptionalPlaces(ars: string, expectedReleaseLabel?: string): Promise<PlaceList | null> {
	assertArs(ars);
	const loaded = await loadOptionalValidated<PlaceList>(`v1/elections/${ars}/places`, "PlaceList");
	if (!loaded) return null;
	assertAreaAndRelease(loaded.data, loaded.filePath, ars, expectedReleaseLabel);
	return loaded.data;
}
