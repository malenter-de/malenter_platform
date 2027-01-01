export interface DeployManifest {
	version: number;
	files: Record<string, string>;
}

export interface DeployPlanCounts {
	sent: number;
	releaseSent: number;
	assetSent: number;
	pageSent: number;
	htaccessSent: number;
	kept: number;
	deleted: number;
	preservedReleases: number;
}

export interface DeployPlan {
	mode: "full" | "incremental";
	reason: string;
	remoteManifestExists: boolean;
	overwritesExistingReleaseOrAsset: boolean;
	noOp: boolean;
	foreignPatterns: string[];
	missingForeignAncestorDirs: string[];
	releaseUploads: string[];
	assetUploads: string[];
	pageUploads: string[];
	htaccessUploads: string[];
	kept: string[];
	deletions: string[];
	emptyDirs: string[];
	preservedReleases: string[];
	counts: DeployPlanCounts;
}

export function buildManifest(distDir: string, opts?: { foreign?: readonly string[] }): Promise<DeployManifest>;

export function selectDeployPlan(
	localManifest: DeployManifest,
	remoteManifest: DeployManifest | null,
	opts?: { forceFull?: boolean; remoteManifestExists?: boolean; foreign?: readonly string[] },
): DeployPlan;

export function renderLftpScript(
	plan: DeployPlan,
	paths: { distDir: string; stageDir: string; manifestPath: string },
): string;
