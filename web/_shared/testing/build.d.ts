export interface BuildRunResult {
	status: number;
	stdout: string;
	stderr: string;
	distDir?: string;
}

export function runAstroBuildIsolated(opts: {
	pkgRoot: string;
	astroBin?: string;
	env: NodeJS.ProcessEnv;
	outDir?: string;
}): BuildRunResult;
