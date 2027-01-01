export interface BuildRunResult {
	status: number;
	stdout: string;
	stderr: string;
	distDir?: string;
}

export function isPidAlive(pid: number): boolean;
export function copyTreeReflink(srcDir: string, dstDir: string): void;

export function runAstroBuildIsolated(opts: {
	pkgRoot: string;
	astroBin?: string;
	env: NodeJS.ProcessEnv;
	outDir?: string;
}): BuildRunResult;
