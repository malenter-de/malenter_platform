// Unit tests for web/wahlen/scripts/release-archive.mjs and `just wahlen-release`:
// - Deterministic byte-identical packing regardless of file mtimes
// - Interoperability with GNU tar and Python tarfile
// - Safe unpacking refuses non-empty target dir, absolute paths, `..`, symlinks,
//   hardlinks, char/block devices, FIFOs, checksum tampering, unlisted files,
//   mismatched release labels, and OpenAPI schema violations.

import assert from "node:assert/strict";
import { execFileSync, spawnSync } from "node:child_process";
import { cp, mkdtemp, readFile, rm, utimes, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import {
	CHECKSUM_FILENAME,
	createDeterministicTarGz,
	packReleaseArchive,
	unpackAndVerifyReleaseArchive,
} from "../scripts/release-archive.mjs";

const here = path.dirname(fileURLToPath(import.meta.url));
const pkgRoot = path.resolve(here, "..");
const repoRoot = path.resolve(pkgRoot, "../..");
const fixtureDir = path.join(here, "fixture");
const fixtureApiDir = path.join(fixtureDir, "api");
const specPath = path.join(repoRoot, "spec/api/wahlen.openapi.yaml");

function makeMaliciousTarWithPython(outPath, kind) {
	const py = `
import io, sys, tarfile
out_path, kind = sys.argv[1], sys.argv[2]
with tarfile.open(out_path, "w:gz") as tf:
    if kind == "absolute":
        info = tarfile.TarInfo("/etc/passwd")
        data = b"root:x:0:0::/:/bin/sh\\n"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    elif kind == "traversal":
        info = tarfile.TarInfo("api/v1/../../evil.json")
        data = b"{}"
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    elif kind == "symlink":
        info = tarfile.TarInfo("api/v1/link.json")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        tf.addfile(info)
    elif kind == "hardlink":
        info = tarfile.TarInfo("api/v1/hard.json")
        info.type = tarfile.LNKTYPE
        info.linkname = "api/v1/elections.json"
        tf.addfile(info)
    elif kind == "chrdev":
        info = tarfile.TarInfo("api/v1/null")
        info.type = tarfile.CHRTYPE
        info.devmajor, info.devminor = 1, 3
        tf.addfile(info)
    elif kind == "blkdev":
        info = tarfile.TarInfo("api/v1/sda")
        info.type = tarfile.BLKTYPE
        info.devmajor, info.devminor = 8, 0
        tf.addfile(info)
    elif kind == "fifo":
        info = tarfile.TarInfo("api/v1/pipe")
        info.type = tarfile.FIFOTYPE
        tf.addfile(info)
    elif kind == "duplicate":
        for payload in (b'{"first":true}', b'{"second":true}'):
            info = tarfile.TarInfo("api/v1/elections.json")
            info.size = len(payload)
            tf.addfile(info, io.BytesIO(payload))
`;
	execFileSync("python3", ["-c", py, outPath, kind], { stdio: "pipe" });
}

test("packReleaseArchive is byte-identical across runs and mtimes, interoperates with tar, and unpacks cleanly", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-rel-"));
	try {
		// Copy fixture v1/ directly (as `python -m wahlen freeze --out <folder>` writes it).
		const freezeDirA = path.join(work, "freeze-a");
		const freezeDirB = path.join(work, "freeze-b");
		await cp(fixtureApiDir, freezeDirA, { recursive: true });
		await cp(fixtureApiDir, freezeDirB, { recursive: true });

		// Shift file mtimes in copy B to prove determinism ignores filesystem timestamps.
		const oldTime = new Date("2020-01-01T00:00:00Z");
		await utimes(path.join(freezeDirB, "v1/elections.json"), oldTime, oldTime);

		const archiveA = path.join(work, "a.tar.gz");
		const archiveB = path.join(work, "b.tar.gz");
		const resA = await packReleaseArchive({ sourceDir: freezeDirA, outFile: archiveA, specPath });
		const resB = await packReleaseArchive({ sourceDir: freezeDirB, outFile: archiveB, specPath });

		assert.equal(resA.tag, "wahlen-data-2026-03-01.1");
		assert.equal(resA.archiveSha256, resB.archiveSha256);
		assert.deepEqual(await readFile(archiveA), await readFile(archiveB), "Archive bytes must be deterministic");

		// Standard GNU tar lists SHA256SUMS and api/v1/*.json cleanly.
		const tarList = execFileSync("tar", ["-tzf", archiveA], { encoding: "utf8" }).trim().split("\n");
		assert.ok(tarList.includes(CHECKSUM_FILENAME));
		assert.ok(tarList.includes("api/v1/elections.json"));

		// Safe unpack into a new folder verifies sums and every OpenAPI contract schema.
		const unpackedDir = path.join(work, "unpacked");
		const verified = await unpackAndVerifyReleaseArchive({
			archivePath: archiveA,
			outDir: unpackedDir,
			expectedLabel: "2026-03-01.1",
			specPath,
		});
		assert.equal(verified.releaseLabel, "2026-03-01.1");
		assert.equal(verified.fileCount, resA.fileCount);

		// Refuses unpacking into a non-empty folder.
		await assert.rejects(
			() =>
				unpackAndVerifyReleaseArchive({
					archivePath: archiveA,
					outDir: unpackedDir,
					expectedLabel: "2026-03-01.1",
					specPath,
				}),
			/must be a new or empty folder/i,
		);

		// Refuses mismatched expected release label.
		await assert.rejects(
			() =>
				unpackAndVerifyReleaseArchive({
					archivePath: archiveA,
					outDir: path.join(work, "wrong-label"),
					expectedLabel: "2026-03-02.1",
					specPath,
				}),
			/does not match expected/i,
		);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("just wahlen-release creates the deterministic archive and prints the tag without uploading", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-just-rel-"));
	try {
		const outArchive = path.join(work, "wahlen-release.tar.gz");
		const run = spawnSync("just", ["wahlen-release", fixtureDir, outArchive], {
			cwd: repoRoot,
			encoding: "utf8",
		});
		assert.equal(run.status, 0, `just wahlen-release failed:\n${run.stdout}\n${run.stderr}`);
		assert.match(run.stdout, /Tag:\s+wahlen-data-2026-03-01\.1/);
		const bytes1 = await readFile(outArchive);

		const outArchive2 = path.join(work, "wahlen-release-2.tar.gz");
		const run2 = spawnSync("just", ["wahlen-release", fixtureDir, outArchive2], {
			cwd: repoRoot,
			encoding: "utf8",
		});
		assert.equal(run2.status, 0);
		assert.deepEqual(bytes1, await readFile(outArchive2), "just wahlen-release must produce identical bytes");
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("unpackAndVerifyReleaseArchive refuses absolute paths, traversal, links, devices, and FIFOs", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-evil-tar-"));
	try {
		const cases = [
			["absolute", /absolute path/i],
			["traversal", /traversal/i],
			["symlink", /link member.*symlink/i],
			["hardlink", /link member.*hardlink/i],
			["chrdev", /device or FIFO/i],
			["blkdev", /device or FIFO/i],
			["fifo", /device or FIFO/i],
			["duplicate", /duplicate archive member path/i],
		];
		for (const [kind, pattern] of cases) {
			const tarPath = path.join(work, `${kind}.tar.gz`);
			makeMaliciousTarWithPython(tarPath, kind);
			const outDir = path.join(work, `out-${kind}`);
			await assert.rejects(
				() => unpackAndVerifyReleaseArchive({ archivePath: tarPath, outDir, specPath }),
				pattern,
				`Expected ${kind} archive to be rejected`,
			);
		}
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

async function loadCompleteArchiveEntries(cleanUnpack) {
	const sumsText = await readFile(path.join(cleanUnpack, CHECKSUM_FILENAME), "utf8");
	const entries = [{ name: CHECKSUM_FILENAME, data: Buffer.from(sumsText, "utf8") }];
	for (const line of sumsText.split(/\r?\n/)) {
		if (!line) continue;
		const relPath = line.slice(66);
		entries.push({ name: relPath, data: await readFile(path.join(cleanUnpack, ...relPath.split("/"))) });
	}
	return entries;
}

test("M2: tampered byte in an otherwise complete archive fails strictly with SHA-256 mismatch", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-m2-sum-"));
	try {
		const validArchive = path.join(work, "valid.tar.gz");
		await packReleaseArchive({ sourceDir: fixtureDir, outFile: validArchive, specPath });
		const cleanUnpack = path.join(work, "clean");
		await unpackAndVerifyReleaseArchive({ archivePath: validArchive, outDir: cleanUnpack, specPath });

		const entries = await loadCompleteArchiveEntries(cleanUnpack);
		const tamperedEntries = entries.map((e) =>
			e.name === "api/v1/elections.json"
				? { name: e.name, data: Buffer.from(e.data.toString("utf8").replace("Erlenhagen", "Tamperstadt"), "utf8") }
				: e,
		);
		const badSumTar = path.join(work, "bad-sum.tar.gz");
		await writeFile(badSumTar, createDeterministicTarGz(tamperedEntries));
		await assert.rejects(
			() => unpackAndVerifyReleaseArchive({ archivePath: badSumTar, outDir: path.join(work, "o1"), specPath }),
			/SHA-256 mismatch/,
		);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("M2: omitting one listed file from an otherwise complete archive fails strictly with missing from archive", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-m2-missing-"));
	try {
		const validArchive = path.join(work, "valid.tar.gz");
		await packReleaseArchive({ sourceDir: fixtureDir, outFile: validArchive, specPath });
		const cleanUnpack = path.join(work, "clean");
		await unpackAndVerifyReleaseArchive({ archivePath: validArchive, outDir: cleanUnpack, specPath });

		const entries = await loadCompleteArchiveEntries(cleanUnpack);
		const missingOneEntries = entries.filter((e) => e.name !== "api/v1/elections.json");
		const missingTar = path.join(work, "missing.tar.gz");
		await writeFile(missingTar, createDeterministicTarGz(missingOneEntries));
		await assert.rejects(
			() => unpackAndVerifyReleaseArchive({ archivePath: missingTar, outDir: path.join(work, "o1"), specPath }),
			/missing from archive/,
		);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});

test("unpackAndVerifyReleaseArchive refuses unlisted extra files and OpenAPI contract errors", async () => {
	const work = await mkdtemp(path.join(tmpdir(), "wahlen-tamper-"));
	try {
		const validArchive = path.join(work, "valid.tar.gz");
		await packReleaseArchive({ sourceDir: fixtureDir, outFile: validArchive, specPath });
		const cleanUnpack = path.join(work, "clean");
		await unpackAndVerifyReleaseArchive({ archivePath: validArchive, outDir: cleanUnpack, specPath });

		const entries = await loadCompleteArchiveEntries(cleanUnpack);

		// 1. Extra unlisted file smuggled into an otherwise complete archive.
		const extraTar = path.join(work, "extra.tar.gz");
		await writeFile(
			extraTar,
			createDeterministicTarGz([...entries, { name: "api/v1/smuggled.json", data: Buffer.from("{}", "utf8") }]),
		);
		await assert.rejects(
			() => unpackAndVerifyReleaseArchive({ archivePath: extraTar, outDir: path.join(work, "o2"), specPath }),
			/unlisted file/i,
		);

		// 2. Valid SHA256SUMS over an answer that violates spec/api/wahlen.openapi.yaml.
		const badPayload = Buffer.from(JSON.stringify({ broken: true }), "utf8");
		const { createHash } = await import("node:crypto");
		const badHex = createHash("sha256").update(badPayload).digest("hex");
		const badSchemaTar = path.join(work, "bad-schema.tar.gz");
		await writeFile(
			badSchemaTar,
			createDeterministicTarGz([
				{ name: CHECKSUM_FILENAME, data: Buffer.from(`${badHex}  api/v1/elections.json\n`, "utf8") },
				{ name: "api/v1/elections.json", data: badPayload },
			]),
		);
		await assert.rejects(
			() => unpackAndVerifyReleaseArchive({ archivePath: badSchemaTar, outDir: path.join(work, "o3"), specPath }),
			/Contract validation failed/i,
		);
	} finally {
		await rm(work, { recursive: true, force: true });
	}
});
