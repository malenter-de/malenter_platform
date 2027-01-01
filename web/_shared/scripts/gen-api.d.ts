export interface GenApiCliContract {
	spec: string;
	out: string;
}

export function runGenApiCli(scriptUrl: string, contracts: readonly GenApiCliContract[]): void;
