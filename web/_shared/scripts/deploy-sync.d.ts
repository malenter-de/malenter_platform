export const MANIFEST_FILENAME: string;
export const HTACCESS_FILENAME: string;
export const MANIFEST_VERSION: number;
export const DELETION_MARKER: string;

export interface DeployManifest {
	version: number;
	files: Record<string, string>;
}

export interface CompiledForeignPattern {
	raw: string;
	regex: RegExp;
	ancestorDirs: string[];
}

export function compileForeignPatterns(rawPatterns?: readonly string[]): CompiledForeignPattern[];
export function isForeignPath(relPath: string, foreign: ReadonlyArray<{ regex: RegExp }>): boolean;
export function isSafeRelPath(relPath: unknown): relPath is string;
export function isProtectedReleasePath(relPath: string): boolean;
export function classifyPath(relPath: string): "release" | "asset" | "page" | "htaccess";
export function parseManifest(
	rawText: string | null | undefined,
):
	| { ok: true; manifest: DeployManifest }
	| { ok: false; reason: "missing" | "unreadable" | "version_mismatch"; foundVersion?: number };

export function selectDeployPlan(
	localManifest: DeployManifest,
	remoteInput: string | DeployManifest | null | undefined,
	options?: { forceFull?: boolean; remoteManifestExists?: boolean; foreignPatterns?: readonly string[] },
): {
	mode: "full" | "incremental";
	reason: "manifest" | "forced" | "missing" | "unreadable" | "version_mismatch";
	remoteManifestExists: boolean;
	overwritesExistingReleaseOrAsset: boolean;
	noOp: boolean;
	foreignPatterns?: string[];
	missingForeignAncestorDirs?: string[];
	releaseUploads: string[];
	assetUploads: string[];
	pageUploads: string[];
	htaccessUploads: string[];
	kept: string[];
	deletions: string[];
	emptyDirs: string[];
	preservedReleases: string[];
	counts: {
		sent: number;
		releaseSent: number;
		assetSent: number;
		pageSent: number;
		htaccessSent: number;
		kept: number;
		deleted: number | null;
		preservedReleases: number;
	};
};

export function quoteLftpArg(value: string): string;
export function renderLftpScript(
	plan: ReturnType<typeof selectDeployPlan>,
	paths: { distDir: string; stageDir: string; manifestPath: string },
): string;
export function formatDeploySummary(plan: ReturnType<typeof selectDeployPlan>): string;
export function countLftpDeletions(lftpLog: string): { files: number; directories: number };
export function formatLftpDeletionCount(counts: { files: number; directories: number }): string;
export function buildManifest(
	distDir: string,
	options?: { foreignPatterns?: readonly string[] },
): Promise<DeployManifest>;
export function stageUploads(
	plan: ReturnType<typeof selectDeployPlan>,
	distDir: string,
	stageDir: string,
): Promise<void>;
