export interface GenApiContractPath {
	readonly specPath: string;
	readonly outPath: string;
}

export interface GenApiRelativeContract {
	readonly spec: string;
	readonly out: string;
}

export interface RunGenApiOptions {
	readonly pkgRoot: string;
	readonly contracts: readonly GenApiContractPath[];
	readonly checkOnly?: boolean;
	readonly maxBuffer?: number;
}

export const DEFAULT_MAX_BUFFER: number;

export function runGenApi(options: RunGenApiOptions): boolean;
export function runGenApiCli(scriptUrl: string, contracts: readonly GenApiRelativeContract[]): void;
