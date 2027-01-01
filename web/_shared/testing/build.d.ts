export interface AstroBuildResult {
	status: number;
	stdout: string;
	stderr: string;
	distDir?: string | null;
}

export interface CachedBuildResult extends AstroBuildResult {
	key: string;
	cached: boolean;
}

export function copyTreeReflink(srcDir: string, dstDir: string): void;
export function resolvePathWithRealAncestor(targetPath: string): string;
export function defaultSharedSourcePaths(repoRoot: string): string[];

export function runAstroBuildIsolated(options: {
	pkgRoot: string;
	astroBin?: string;
	env: Record<string, string | undefined>;
	outDir?: string;
}): AstroBuildResult;

export interface BuildCacheConfig {
	pkgRoot: string;
	repoRoot: string;
	astroBin?: string;
	primaryApiEnvVar?: string;
	controlledEnvKeys: readonly string[];
	dirEnvKeys?: readonly string[];
	fileEnvKeys?: readonly string[];
	siblingFilesByDirKey?: Record<string, readonly string[]>;
	getDefaultSourcePaths: (pkgRoot: string, repoRoot: string) => readonly string[];
	cacheDirEnvVar?: string;
	buildLogEnvVar?: string;
	prepareEnv?: (env: Record<string, string | undefined>) => void;
	stageEnv?: (env: Record<string, string | undefined>) => {
		env: Record<string, string | undefined>;
		cleanup: (() => void) | null;
		error: AstroBuildResult | null;
	};
}

export interface BuildCache {
	computeBuildCacheKey(
		apiDir: string | null | undefined,
		extraEnv?: Record<string, unknown>,
		opts?: { sourcePaths?: readonly string[]; pkgRoot?: string; repoRoot?: string },
	): string;
	runAstroBuildRaw(
		apiDir: string | null | undefined,
		outDir?: string,
		extraEnv?: Record<string, unknown>,
	): AstroBuildResult;
	buildSiteCached(
		apiDir: string | null | undefined,
		extraEnv?: Record<string, unknown>,
		opts?: {
			cacheDir?: string;
			sourcePaths?: readonly string[];
			buildRunner?: (env: Record<string, string | undefined>, outDir: string) => AstroBuildResult;
			allowFailure?: boolean;
		},
	): CachedBuildResult;
	buildSiteToOutDir(
		apiDir: string | null | undefined,
		outDir?: string,
		extraEnv?: Record<string, unknown>,
		opts?: {
			cacheDir?: string;
			sourcePaths?: readonly string[];
			buildRunner?: (env: Record<string, string | undefined>, outDir: string) => AstroBuildResult;
			allowFailure?: boolean;
		},
	): AstroBuildResult | CachedBuildResult;
}

export function createBuildCache(config: BuildCacheConfig): BuildCache;
