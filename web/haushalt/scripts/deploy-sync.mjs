// Content-based FTPS deploy planner for web/haushalt/dist/.
//
// Subcommands:
//   node web/haushalt/scripts/deploy-sync.mjs check-inputs
//   node web/haushalt/scripts/deploy-sync.mjs manifest <distDir> <outFile>
//   node web/haushalt/scripts/deploy-sync.mjs plan \
//     --dist <distDir> --local-manifest <file> [--remote-manifest <file>] \
//     [--full] --stage-dir <dir> --lftp-out <file> [--github-output <file>]

import { createHash } from "node:crypto";
import { realpathSync } from "node:fs";
import { copyFile, mkdir, readdir, readFile, rm, writeFile } from "node:fs/promises";
import path from "node:path";
import process from "node:process";
import { fileURLToPath } from "node:url";

export const MANIFEST_FILENAME = ".deploy-manifest.json";
export const HTACCESS_FILENAME = ".htaccess";
export const MANIFEST_VERSION = 1;
export const OPTIONAL_DATASET_PARTS = ["population", "finance_stats"];

const RELEASE_FOLDER_RE = /^daten\/[^/]+\//;
const ASTRO_PREFIX = "_astro/";
const SHA256_HEX_RE = /^[0-9a-f]{64}$/;
const UNSAFE_CONTROL_RE = /[\0\r\n]/;

/**
 * Deterministic code-point comparator for POSIX relative paths.
 * @param {string} a
 * @param {string} b
 * @returns {number}
 */
function comparePaths(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

/**
 * Return true when `value` is a plain JSON object (not null, not an array).
 * @param {unknown} value
 * @returns {value is Record<string, unknown>}
 */
function isPlainObject(value) {
	return typeof value === "object" && value !== null && !Array.isArray(value);
}

/**
 * Return true when `relPath` is a safe POSIX relative file path inside dist/.
 * Rejects empty paths, leading/trailing slashes, backslashes, control chars,
 * traversal segments, and the manifest filename itself.
 * @param {unknown} relPath
 * @returns {relPath is string}
 */
export function isSafeRelPath(relPath) {
	if (typeof relPath !== "string" || relPath.length === 0) return false;
	if (relPath === MANIFEST_FILENAME) return false;
	if (relPath.startsWith("/") || relPath.endsWith("/") || relPath.includes("\\")) return false;
	if (UNSAFE_CONTROL_RE.test(relPath)) return false;
	const segments = relPath.split("/");
	for (const seg of segments) {
		if (seg.length === 0 || seg === "." || seg === "..") return false;
	}
	return true;
}

/**
 * Return true when `relPath` lives inside a release folder under `daten/<dir>/`
 * (including `daten/<label>/...`, `daten/bevoelkerung/<label>/...`, and
 * `daten/finanzstatistik/<label>/...`), which are uploaded first and never deleted.
 * `daten/index.html` is NOT a release folder and returns false.
 * @param {string} relPath
 * @returns {boolean}
 */
export function isProtectedReleasePath(relPath) {
	return RELEASE_FOLDER_RE.test(relPath);
}

/**
 * Classify a dist/ relative path into its upload phase.
 * `.htaccess` is uploaded in its own phase strictly after pages so internal
 * `/daten/.../aktuell/` rewrites only switch once release folders and pages
 * are already in place.
 * @param {string} relPath
 * @returns {"release" | "asset" | "page" | "htaccess"}
 */
export function classifyPath(relPath) {
	if (isProtectedReleasePath(relPath)) return "release";
	if (relPath.startsWith(ASTRO_PREFIX)) return "asset";
	if (relPath === HTACCESS_FILENAME) return "htaccess";
	return "page";
}

/**
 * Validate a parsed manifest object.
 * @param {unknown} data
 * @returns {{ ok: true; manifest: { version: number; files: Record<string, string> } } | { ok: false; reason: "unreadable" | "version_mismatch"; foundVersion?: number }}
 */
function validateManifestObject(data) {
	if (!isPlainObject(data)) {
		return { ok: false, reason: "unreadable" };
	}
	if (typeof data.version !== "number" || !Number.isInteger(data.version)) {
		return { ok: false, reason: "unreadable" };
	}
	if (data.version !== MANIFEST_VERSION) {
		return { ok: false, reason: "version_mismatch", foundVersion: data.version };
	}
	if (!isPlainObject(data.files)) {
		return { ok: false, reason: "unreadable" };
	}
	/** @type {Record<string, string>} */
	const files = {};
	const keys = Object.keys(data.files).sort(comparePaths);
	for (const key of keys) {
		const hash = data.files[key];
		if (!isSafeRelPath(key) || typeof hash !== "string" || !SHA256_HEX_RE.test(hash)) {
			return { ok: false, reason: "unreadable" };
		}
		files[key] = hash;
	}
	return { ok: true, manifest: { version: MANIFEST_VERSION, files } };
}

/**
 * Parse and validate a raw manifest JSON string.
 * @param {string | null | undefined} rawText
 * @returns {{ ok: true; manifest: { version: number; files: Record<string, string> } } | { ok: false; reason: "missing" | "unreadable" | "version_mismatch"; foundVersion?: number }}
 */
export function parseManifest(rawText) {
	if (rawText === null || rawText === undefined) {
		return { ok: false, reason: "missing" };
	}
	if (typeof rawText !== "string" || rawText.trim().length === 0) {
		return { ok: false, reason: "unreadable" };
	}
	let parsed;
	try {
		parsed = JSON.parse(rawText);
	} catch {
		return { ok: false, reason: "unreadable" };
	}
	return validateManifestObject(parsed);
}

/**
 * Pure deploy selection: compare local manifest against remote manifest (or raw text / null)
 * and return ordered upload lists, deletions, empty directories, and counts.
 *
 * Order invariant:
 *   1. releaseUploads (`daten/<sub...>/...`, no deletions)
 *   2. assetUploads (`_astro/...`, no deletions)
 *   3. pageUploads (pages and root files including `daten/index.html`, excluding `.htaccess`)
 *   4. htaccessUploads (`.htaccess`, uploaded after release folders and pages)
 *   5. deletions (retired pages and obsolete `_astro/` assets; earlier `daten/<dir>/` never deleted)
 *
 * @param {{ version: number; files: Record<string, string> }} localManifest
 * @param {string | { version: number; files: Record<string, string> } | null | undefined} remoteInput
 * @param {{ forceFull?: boolean; remoteManifestExists?: boolean }} [options]
 */
export function selectDeployPlan(localManifest, remoteInput, options = {}) {
	const localCheck = validateManifestObject(localManifest);
	if (!localCheck.ok) {
		throw new Error(`Invalid local deploy manifest (${localCheck.reason})`);
	}
	const localFiles = localCheck.manifest.files;
	const localPaths = Object.keys(localFiles).sort(comparePaths);
	const remoteManifestExists = options.remoteManifestExists ?? (remoteInput !== null && remoteInput !== undefined);

	/** @type {"full" | "incremental"} */
	let mode = "incremental";
	/** @type {"manifest" | "forced" | "missing" | "unreadable" | "version_mismatch"} */
	let reason = "manifest";
	/** @type {Record<string, string> | null} */
	let remoteFiles = null;

	if (options.forceFull === true) {
		mode = "full";
		reason = "forced";
	} else if (remoteInput === null || remoteInput === undefined) {
		mode = "full";
		reason = remoteManifestExists ? "unreadable" : "missing";
	} else if (typeof remoteInput === "string") {
		const parsed = parseManifest(remoteInput);
		if (parsed.ok) {
			remoteFiles = parsed.manifest.files;
		} else {
			mode = "full";
			reason = parsed.reason;
		}
	} else {
		const parsed = validateManifestObject(remoteInput);
		if (parsed.ok) {
			remoteFiles = parsed.manifest.files;
		} else {
			mode = "full";
			reason = parsed.reason;
		}
	}

	/** @type {string[]} */
	const releaseUploads = [];
	/** @type {string[]} */
	const assetUploads = [];
	/** @type {string[]} */
	const pageUploads = [];
	/** @type {string[]} */
	const htaccessUploads = [];
	/** @type {string[]} */
	const kept = [];
	/** @type {string[]} */
	const deletions = [];
	/** @type {string[]} */
	const preservedReleases = [];
	/** @type {string[]} */
	const emptyDirs = [];

	/** @param {string} relPath */
	const addUpload = (relPath) => {
		const kind = classifyPath(relPath);
		if (kind === "release") releaseUploads.push(relPath);
		else if (kind === "asset") assetUploads.push(relPath);
		else if (kind === "htaccess") htaccessUploads.push(relPath);
		else pageUploads.push(relPath);
	};

	if (mode === "full" || remoteFiles === null) {
		for (const relPath of localPaths) {
			addUpload(relPath);
		}
		return {
			mode: /** @type {const} */ ("full"),
			reason,
			remoteManifestExists,
			overwritesExistingReleaseOrAsset: false,
			noOp: false,
			releaseUploads,
			assetUploads,
			pageUploads,
			htaccessUploads,
			kept,
			deletions,
			emptyDirs,
			preservedReleases,
			counts: {
				sent: localPaths.length,
				releaseSent: releaseUploads.length,
				assetSent: assetUploads.length,
				pageSent: pageUploads.length,
				htaccessSent: htaccessUploads.length,
				kept: 0,
				deleted: /** @type {number | null} */ (null),
				preservedReleases: 0,
			},
		};
	}

	let overwritesExistingReleaseOrAsset = false;
	for (const relPath of localPaths) {
		if (Object.hasOwn(remoteFiles, relPath) && remoteFiles[relPath] === localFiles[relPath]) {
			kept.push(relPath);
		} else {
			const kind = classifyPath(relPath);
			if (Object.hasOwn(remoteFiles, relPath) && (kind === "release" || kind === "asset")) {
				overwritesExistingReleaseOrAsset = true;
			}
			addUpload(relPath);
		}
	}

	const remotePaths = Object.keys(remoteFiles).sort(comparePaths);
	for (const relPath of remotePaths) {
		if (!Object.hasOwn(localFiles, relPath)) {
			if (isProtectedReleasePath(relPath)) {
				preservedReleases.push(relPath);
			} else {
				deletions.push(relPath);
			}
		}
	}

	if (deletions.length > 0) {
		/** @type {Set<string>} */
		const liveDirs = new Set();
		for (const relPath of localPaths) {
			let dir = path.posix.dirname(relPath);
			while (dir !== "." && dir !== "") {
				liveDirs.add(dir);
				dir = path.posix.dirname(dir);
			}
		}
		/** @type {Set<string>} */
		const candidateDirs = new Set();
		for (const relPath of deletions) {
			let dir = path.posix.dirname(relPath);
			while (dir !== "." && dir !== "") {
				if (dir !== "daten" && dir !== "_astro" && !liveDirs.has(dir) && !isProtectedReleasePath(`${dir}/`)) {
					candidateDirs.add(dir);
				}
				dir = path.posix.dirname(dir);
			}
		}
		emptyDirs.push(
			...[...candidateDirs].sort((a, b) => {
				const depthDiff = b.split("/").length - a.split("/").length;
				return depthDiff !== 0 ? depthDiff : comparePaths(a, b);
			}),
		);
	}

	const sent = releaseUploads.length + assetUploads.length + pageUploads.length + htaccessUploads.length;
	const noOp = sent === 0 && deletions.length === 0;

	return {
		mode: /** @type {const} */ ("incremental"),
		reason,
		remoteManifestExists: true,
		overwritesExistingReleaseOrAsset,
		noOp,
		releaseUploads,
		assetUploads,
		pageUploads,
		htaccessUploads,
		kept,
		deletions,
		emptyDirs,
		preservedReleases,
		counts: {
			sent,
			releaseSent: releaseUploads.length,
			assetSent: assetUploads.length,
			pageSent: pageUploads.length,
			htaccessSent: htaccessUploads.length,
			kept: kept.length,
			deleted: deletions.length,
			preservedReleases: preservedReleases.length,
		},
	};
}

/**
 * Quote a literal argument for an lftp command line using single quotes.
 * Rejects control characters (NUL, CR, LF) that cannot safely appear in a script line.
 * @param {string} value
 * @returns {string}
 */
export function quoteLftpArg(value) {
	if (UNSAFE_CONTROL_RE.test(value)) {
		throw new Error(`Refusing to quote path containing control characters: ${JSON.stringify(value)}`);
	}
	return `'${value.replaceAll("'", "'\\''")}'`;
}

/**
 * Render the ordered lftp script for a deploy plan.
 *
 * Remote manifest invariant:
 * - Removed before the first page (or deletion) goes up.
 * - Written again as the very last command, after all deletions succeed.
 *
 * @param {ReturnType<typeof selectDeployPlan>} plan
 * @param {{ distDir: string; stageDir: string; manifestPath: string }} paths
 * @returns {string}
 */
export function renderLftpScript(plan, { distDir, stageDir, manifestPath }) {
	const remoteManifestArg = quoteLftpArg(`./${MANIFEST_FILENAME}`);
	const localManifestArg = quoteLftpArg(manifestPath);

	if (plan.noOp) {
		return "# No files changed or retired; nothing to upload or delete.\n";
	}

	/** @type {string[]} */
	const lines = [];
	const removeRemoteManifestLines = () => {
		lines.push("# Remove remote file list before pages go up so an aborted run never lies");
		// Tolerate a missing-file error only when no remote list was found;
		// whenever a list is present (even if unreadable or forced full),
		// remove it strictly with plain `rm` (without `-f`) under cmd:fail-exit true.
		if (!plan.remoteManifestExists) {
			lines.push("set cmd:fail-exit false");
			lines.push(`rm -f ${remoteManifestArg}`);
			lines.push("set cmd:fail-exit true");
		} else {
			lines.push(`rm ${remoteManifestArg}`);
		}
	};

	if (plan.mode === "full") {
		const normDist = distDir.replace(/\/+$/, "");
		lines.push(`# Full upload (reason: ${plan.reason})`);
		// A full run overwrites every file, so the list goes before the first one.
		removeRemoteManifestLines();
		if (plan.releaseUploads.length > 0) {
			lines.push(
				"# 1. Release folders under daten/ first (unconditional transfer, no --delete; excludes daten/index.html)",
			);
			lines.push(
				`mirror --reverse --transfer-all --parallel=8 --verbose --exclude '^index\\.html$' ${quoteLftpArg(`${normDist}/daten/`)} ./daten/`,
			);
		}
		if (plan.assetUploads.length > 0) {
			lines.push("# 2. Hashed assets under _astro/ without deleting (unconditional transfer)");
			lines.push(
				`mirror --reverse --transfer-all --parallel=8 --verbose ${quoteLftpArg(`${normDist}/_astro/`)} ./_astro/`,
			);
		}
		lines.push(
			"# 3. Pages and root files including daten/index.html, excluding .htaccess (unconditional transfer, no --delete)",
		);
		lines.push(
			`mirror --reverse --transfer-all --parallel=8 --verbose --exclude '^daten/[^/]+/' --exclude '^_astro/' --exclude '^\\.htaccess$' ${quoteLftpArg(`${normDist}/`)} ./`,
		);
		if (plan.htaccessUploads.length > 0) {
			lines.push(
				"# 4. .htaccess after pages (switches /daten/.../aktuell/ rewrites only once release folders and pages are live)",
			);
			lines.push(
				`put ${quoteLftpArg(`${normDist}/${HTACCESS_FILENAME}`)} -o ${quoteLftpArg(`./${HTACCESS_FILENAME}`)}`,
			);
		}
		lines.push(`echo ${DELETION_MARKER}`);
		lines.push("# 5. Deletions last (removes retired pages and obsolete _astro/ assets; keeps daten/*/)");
		lines.push(
			`mirror --reverse --delete --ignore-time --ignore-size --parallel=8 --verbose --exclude '^daten/[^/]+/' ${quoteLftpArg(`${normDist}/`)} ./`,
		);
		lines.push("# Write the new file list last, after all deletions succeeded");
		lines.push(`put ${localManifestArg} -o ${remoteManifestArg}`);
		return `${lines.join("\n")}\n`;
	}

	const normStage = stageDir.replace(/\/+$/, "");
	lines.push(
		`# Incremental upload (${plan.counts.sent} sent, ${plan.counts.kept} kept, ${plan.counts.deleted} deleted)`,
	);
	if (plan.overwritesExistingReleaseOrAsset) {
		removeRemoteManifestLines();
	}
	if (plan.releaseUploads.length > 0) {
		lines.push("# 1. New or changed release files under daten/ first (unconditional transfer, no --delete)");
		lines.push(
			`mirror --reverse --transfer-all --parallel=8 --verbose ${quoteLftpArg(`${normStage}/daten/`)} ./daten/`,
		);
	}
	if (plan.assetUploads.length > 0) {
		lines.push("# 2. New or changed hashed assets under _astro/ without deleting (unconditional transfer)");
		lines.push(
			`mirror --reverse --transfer-all --parallel=8 --verbose ${quoteLftpArg(`${normStage}/astro/`)} ./_astro/`,
		);
	}
	if (!plan.overwritesExistingReleaseOrAsset) {
		removeRemoteManifestLines();
	}
	if (plan.pageUploads.length > 0) {
		lines.push(
			"# 3. New or changed pages and root files including daten/index.html, excluding .htaccess (unconditional transfer, no --delete)",
		);
		lines.push(`mirror --reverse --transfer-all --parallel=8 --verbose ${quoteLftpArg(`${normStage}/pages/`)} ./`);
	}
	if (plan.htaccessUploads.length > 0) {
		lines.push(
			"# 4. .htaccess after pages (switches /daten/.../aktuell/ rewrites only once release folders and pages are live)",
		);
		lines.push(
			`put ${quoteLftpArg(`${normStage}/htaccess/${HTACCESS_FILENAME}`)} -o ${quoteLftpArg(`./${HTACCESS_FILENAME}`)}`,
		);
	}
	if (plan.deletions.length > 0) {
		lines.push("# 5. Deletions last (retired pages and obsolete _astro/ assets; keeps daten/*/)");
		for (const relPath of plan.deletions) {
			lines.push(`rm ${quoteLftpArg(`./${relPath}`)}`);
		}
		if (plan.emptyDirs.length > 0) {
			lines.push("set cmd:fail-exit false");
			for (const dirPath of plan.emptyDirs) {
				lines.push(`rmdir -f ${quoteLftpArg(`./${dirPath}`)}`);
			}
			lines.push("set cmd:fail-exit true");
		}
	}
	lines.push("# Write the new file list last, after all deletions succeeded");
	lines.push(`put ${localManifestArg} -o ${remoteManifestArg}`);
	return `${lines.join("\n")}\n`;
}

/**
 * Format a human-readable summary of the deploy plan for workflow logs.
 * @param {ReturnType<typeof selectDeployPlan>} plan
 * @returns {string}
 */
export function formatDeploySummary(plan) {
	const reasonLabels = {
		manifest: "remote manifest v1",
		forced: "forced by input full",
		missing: "no remote manifest",
		unreadable: "unreadable remote manifest",
		version_mismatch: "unsupported remote manifest version",
	};
	const c = plan.counts;
	const breakdown = `${c.releaseSent} release, ${c.assetSent} _astro, ${c.pageSent} pages${c.htaccessSent > 0 ? `, ${c.htaccessSent} .htaccess` : ""}`;
	const deletedPart = c.deleted === null ? "deletions unknown until mirror --delete completes" : `${c.deleted} deleted`;
	const lines = [
		`Deploy plan: ${plan.mode} (${reasonLabels[plan.reason]})`,
		`Files: ${c.sent} sent (${breakdown}), ${c.kept} kept, ${deletedPart}`,
	];
	if (c.preservedReleases > 0) {
		lines.push(`Earlier releases preserved under daten/: ${c.preservedReleases} file(s)`);
	}
	return `${lines.join("\n")}\n`;
}

/** Printed by the lftp script right before the deletion step of a full upload. */
export const DELETION_MARKER = "deploy-sync:deletions";

/**
 * Count how many remote files and directories `lftp mirror --delete --verbose` deleted.
 * Only lines after {@link DELETION_MARKER} count: an upload prints `Removing old file`
 * too, for every file it replaces.
 * `lftp` removes missing directories recursively with one `Removing old directory` line
 * without listing inner files, so both kinds are counted separately.
 * @param {string} lftpLog
 * @returns {{ files: number; directories: number }}
 */
export function countLftpDeletions(lftpLog) {
	let files = 0;
	let directories = 0;
	const logLines = lftpLog.split(/\r?\n/).map((line) => line.trim());
	const start = logLines.indexOf(DELETION_MARKER);
	for (const trimmed of start < 0 ? [] : logLines.slice(start + 1)) {
		if (/^Removing old file\b/.test(trimmed)) {
			files += 1;
		} else if (/^Removing old directory\b/.test(trimmed)) {
			directories += 1;
		}
	}
	return { files, directories };
}

/**
 * Format measured lftp deletion counts honestly without inventing an inner-file total
 * for recursively removed directories.
 * @param {{ files: number; directories: number }} counts
 * @returns {string}
 */
export function formatLftpDeletionCount({ files, directories }) {
	if (directories === 0) {
		return `${files} deleted`;
	}
	const dirText = `${directories} ${directories === 1 ? "folder" : "folders"}`;
	if (files === 0) {
		return `${dirText} deleted`;
	}
	const fileText = `${files} ${files === 1 ? "file" : "files"}`;
	return `${fileText} and ${dirText} deleted`;
}

/**
 * Validate optional dataset workflow inputs against the explicit `without` list.
 * An empty `population` or `finance_stats` input fails with a sentence naming
 * that input unless `without` names it on purpose.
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

/**
 * Walk `distDir` recursively and compute the SHA-256 manifest of every regular file.
 * @param {string} distDir
 * @returns {Promise<{ version: number; files: Record<string, string> }>}
 */
export async function buildManifest(distDir) {
	const root = path.resolve(distDir);
	/** @type {Array<{ relPath: string; fullPath: string }>} */
	const entries = [];

	/**
	 * @param {string} currentDir
	 * @param {string[]} relParts
	 */
	async function walk(currentDir, relParts) {
		const dirEntries = await readdir(currentDir, { withFileTypes: true });
		for (const entry of dirEntries) {
			const nextParts = [...relParts, entry.name];
			const fullPath = path.join(currentDir, entry.name);
			if (entry.isDirectory()) {
				await walk(fullPath, nextParts);
			} else if (entry.isFile()) {
				const relPath = nextParts.join("/");
				if (!isSafeRelPath(relPath)) {
					throw new Error(`Unsafe file path in dist/: ${JSON.stringify(relPath)}`);
				}
				entries.push({ relPath, fullPath });
			} else {
				throw new Error(`Unsupported non-regular entry in dist/: ${nextParts.join("/")}`);
			}
		}
	}

	await walk(root, []);
	entries.sort((a, b) => comparePaths(a.relPath, b.relPath));

	/** @type {Record<string, string>} */
	const files = {};
	for (const { relPath, fullPath } of entries) {
		const buf = await readFile(fullPath);
		files[relPath] = createHash("sha256").update(buf).digest("hex");
	}
	return { version: MANIFEST_VERSION, files };
}

/**
 * Copy only the files selected for an incremental upload into `stageDir`,
 * separated by upload phase (`daten/`, `astro/`, `pages/`).
 * @param {ReturnType<typeof selectDeployPlan>} plan
 * @param {string} distDir
 * @param {string} stageDir
 */
export async function stageUploads(plan, distDir, stageDir) {
	await rm(stageDir, { recursive: true, force: true });
	if (plan.mode !== "incremental" || plan.noOp) {
		return;
	}
	await mkdir(stageDir, { recursive: true });

	/**
	 * @param {string} relPath
	 * @param {string} targetRelPath
	 */
	const copyOne = async (relPath, targetRelPath) => {
		const src = path.join(distDir, ...relPath.split("/"));
		const dst = path.join(stageDir, ...targetRelPath.split("/"));
		await mkdir(path.dirname(dst), { recursive: true });
		await copyFile(src, dst);
	};

	for (const relPath of plan.releaseUploads) {
		await copyOne(relPath, `daten/${relPath.slice("daten/".length)}`);
	}
	for (const relPath of plan.assetUploads) {
		await copyOne(relPath, `astro/${relPath.slice(ASTRO_PREFIX.length)}`);
	}
	for (const relPath of plan.pageUploads) {
		await copyOne(relPath, `pages/${relPath}`);
	}
	for (const relPath of plan.htaccessUploads) {
		await copyOne(relPath, `htaccess/${relPath}`);
	}
}

/**
 * Parse simple `--flag value` and `--flag` CLI arguments.
 * @param {string[]} args
 * @returns {Record<string, string | boolean>}
 */
function parseCliFlags(args) {
	/** @type {Record<string, string | boolean>} */
	const out = {};
	for (let i = 0; i < args.length; i += 1) {
		const arg = args[i];
		if (!arg.startsWith("--")) {
			throw new Error(`Unexpected positional argument: ${arg}`);
		}
		const key = arg.slice(2);
		if (key === "full" || key === "remote-manifest-exists") {
			out[key] = true;
		} else {
			const value = args[i + 1];
			if (value === undefined) {
				throw new Error(`Missing value for --${key}`);
			}
			out[key] = value;
			i += 1;
		}
	}
	return out;
}

/**
 * CLI entry point.
 * @param {string[]} argv
 */
async function main(argv) {
	const [cmd, ...rest] = argv;
	if (cmd === "check-inputs") {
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
		return;
	}

	if (cmd === "manifest") {
		const [distDir, outFile] = rest;
		if (!distDir || !outFile) {
			console.error("Usage: deploy-sync.mjs manifest <distDir> <outFile>");
			process.exit(2);
		}
		const manifest = await buildManifest(distDir);
		await mkdir(path.dirname(path.resolve(outFile)), { recursive: true });
		await writeFile(outFile, `${JSON.stringify(manifest, null, 2)}\n`, "utf8");
		console.log(`Wrote deploy manifest (${Object.keys(manifest.files).length} files) to ${outFile}`);
		return;
	}

	if (cmd === "plan") {
		const flags = parseCliFlags(rest);
		const distDir = typeof flags.dist === "string" ? flags.dist : "";
		const localManifestPath = typeof flags["local-manifest"] === "string" ? flags["local-manifest"] : "";
		const remoteManifestPath = typeof flags["remote-manifest"] === "string" ? flags["remote-manifest"] : "";
		const stageDir = typeof flags["stage-dir"] === "string" ? flags["stage-dir"] : "";
		const lftpOut = typeof flags["lftp-out"] === "string" ? flags["lftp-out"] : "";
		const githubOutput = typeof flags["github-output"] === "string" ? flags["github-output"] : "";
		const planEnv = typeof flags["plan-env"] === "string" ? flags["plan-env"] : "";
		const forceFull = flags.full === true;
		const remoteManifestExistsFlag = flags["remote-manifest-exists"] === true;

		if (!distDir || !localManifestPath || !stageDir || !lftpOut) {
			console.error(
				"Usage: deploy-sync.mjs plan --dist <dir> --local-manifest <file> [--remote-manifest <file>] [--remote-manifest-exists] [--full] --stage-dir <dir> --lftp-out <file> [--github-output <file>] [--plan-env <file>]",
			);
			process.exit(2);
		}

		const localRaw = await readFile(localManifestPath, "utf8");
		const localParsed = parseManifest(localRaw);
		if (!localParsed.ok) {
			console.error(`Local manifest ${localManifestPath} is invalid (${localParsed.reason}).`);
			process.exit(1);
		}

		/** @type {string | null} */
		let remoteRaw = null;
		if (remoteManifestPath) {
			try {
				remoteRaw = await readFile(remoteManifestPath, "utf8");
			} catch (err) {
				if (/** @type {NodeJS.ErrnoException} */ (err)?.code !== "ENOENT") {
					remoteRaw = "";
				}
			}
		}

		const plan = selectDeployPlan(localParsed.manifest, remoteRaw, {
			forceFull,
			remoteManifestExists: remoteManifestExistsFlag || remoteRaw !== null,
		});
		await stageUploads(plan, distDir, stageDir);
		const lftpScript = renderLftpScript(plan, {
			distDir: path.resolve(distDir),
			stageDir: path.resolve(stageDir),
			manifestPath: path.resolve(localManifestPath),
		});
		await mkdir(path.dirname(path.resolve(lftpOut)), { recursive: true });
		await writeFile(lftpOut, lftpScript, "utf8");
		process.stdout.write(formatDeploySummary(plan));

		if (planEnv) {
			await mkdir(path.dirname(path.resolve(planEnv)), { recursive: true });
			await writeFile(
				planEnv,
				`PLAN_MODE=${plan.mode}\nPLAN_SENT=${plan.counts.sent}\nPLAN_NO_OP=${plan.noOp ? "true" : "false"}\n`,
				"utf8",
			);
		}

		if (githubOutput) {
			const deletedOut = plan.counts.deleted === null ? "unknown" : String(plan.counts.deleted);
			const countsSummary =
				plan.counts.deleted === null
					? `${plan.counts.sent} sent, ${plan.counts.kept} kept, deletions via mirror --delete`
					: `${plan.counts.sent} sent, ${plan.counts.kept} kept, ${plan.counts.deleted} deleted`;
			const outputLines = [
				`mode=${plan.mode}`,
				`reason=${plan.reason}`,
				`no_op=${plan.noOp ? "true" : "false"}`,
				`sent=${plan.counts.sent}`,
				`kept=${plan.counts.kept}`,
				`deleted=${deletedOut}`,
				`counts=${countsSummary}`,
			];
			await writeFile(githubOutput, `${outputLines.join("\n")}\n`, { flag: "a", encoding: "utf8" });
		}
		return;
	}

	if (cmd === "finish-full") {
		const flags = parseCliFlags(rest);
		const sentStr = typeof flags.sent === "string" ? flags.sent : "";
		const lftpLogPath = typeof flags["lftp-log"] === "string" ? flags["lftp-log"] : "";
		const githubOutput = typeof flags["github-output"] === "string" ? flags["github-output"] : "";

		if (!/^\d+$/.test(sentStr) || !lftpLogPath) {
			console.error("Usage: deploy-sync.mjs finish-full --sent <N> --lftp-log <file> [--github-output <file>]");
			process.exit(2);
		}
		const sent = Number.parseInt(sentStr, 10);
		const logText = await readFile(lftpLogPath, "utf8");
		const deleted = countLftpDeletions(logText);
		const deletedLabel = formatLftpDeletionCount(deleted);
		const countsSummary = `${sent} sent, 0 kept, ${deletedLabel}`;
		console.log(`Full upload complete: ${countsSummary}`);
		if (githubOutput) {
			const deletedOut = deleted.directories === 0 ? String(deleted.files) : deletedLabel.replace(/ deleted$/, "");
			await writeFile(
				githubOutput,
				`deleted=${deletedOut}\ndeleted_files=${deleted.files}\ndeleted_dirs=${deleted.directories}\ncounts=${countsSummary}\n`,
				{
					flag: "a",
					encoding: "utf8",
				},
			);
		}
		return;
	}

	console.error("Usage: deploy-sync.mjs <check-inputs|manifest|plan|finish-full> ...");
	process.exit(2);
}

function isExecutedDirectly() {
	if (!process.argv[1]) return false;
	const selfPath = fileURLToPath(import.meta.url);
	try {
		return realpathSync(process.argv[1]) === realpathSync(selfPath);
	} catch {
		return path.resolve(process.argv[1]) === selfPath;
	}
}

if (isExecutedDirectly()) {
	main(process.argv.slice(2)).catch((err) => {
		console.error(err instanceof Error ? err.message : String(err));
		process.exit(1);
	});
}
