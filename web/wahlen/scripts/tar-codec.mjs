// Deterministic tar.gz writer and strict safe tar.gz reader (pure Node stdlib).
// Refuses absolute paths, traversal segments, links, devices, FIFOs, duplicate
// member paths, unknown tar member types, and archive bombs.

import { createHash } from "node:crypto";
import { gunzipSync, gzipSync } from "node:zlib";

const MAX_TAR_FILES = 10_000;
const MAX_TAR_TOTAL_BYTES = 256 * 1024 * 1024;
const TAR_BLOCK = 512;
const UNSAFE_CTRL_RE = /[\0\r\n]/;

function byCodePoint(a, b) {
	return a < b ? -1 : a > b ? 1 : 0;
}

/** Validate and normalize a POSIX relative path inside an archive. */
export function normalizeSafeArchivePath(rawName) {
	if (typeof rawName !== "string" || rawName.length === 0) {
		throw new Error("Tar archive contains an entry with an empty path.");
	}
	if (UNSAFE_CTRL_RE.test(rawName) || rawName.includes("\\")) {
		throw new Error(`Refusing unsafe archive member path: ${JSON.stringify(rawName)}`);
	}
	if (rawName.startsWith("/") || /^[A-Za-z]:/.test(rawName)) {
		throw new Error(`Refusing archive member with absolute path: ${JSON.stringify(rawName)}`);
	}
	let cleaned = rawName.replace(/\/+$/, "");
	if (cleaned.startsWith("./")) cleaned = cleaned.slice(2);
	if (cleaned === "" || cleaned === ".") return "";
	const parts = cleaned.split("/");
	for (const part of parts) {
		if (part === "" || part === "." || part === "..") {
			throw new Error(`Refusing archive member with traversal or invalid segment: ${JSON.stringify(rawName)}`);
		}
	}
	return parts.join("/");
}

function encodeOctal(value, width) {
	const oct = value.toString(8).padStart(width - 1, "0");
	if (oct.length >= width) throw new Error(`Value ${value} overflows ${width}-byte octal tar field.`);
	return Buffer.from(`${oct}\0`, "ascii");
}

function buildPaxRecord(key, value) {
	const body = ` ${key}=${value}\n`;
	let len = Buffer.byteLength(body, "utf8") + 1;
	while (true) {
		const candidate = `${len}${body}`;
		const actual = Buffer.byteLength(candidate, "utf8");
		if (actual === len) return Buffer.from(candidate, "utf8");
		len = actual;
	}
}

function buildHeaderBlock({ name, size, mode = 0o644, typeflag = "0" }) {
	const header = Buffer.alloc(TAR_BLOCK, 0);
	const nameBytes = Buffer.from(name, "utf8");
	if (nameBytes.length > 100) throw new Error(`Tar header name exceeds 100 bytes without PAX header: ${name}`);
	nameBytes.copy(header, 0);
	encodeOctal(mode, 8).copy(header, 100);
	encodeOctal(0, 8).copy(header, 108);
	encodeOctal(0, 8).copy(header, 116);
	encodeOctal(size, 12).copy(header, 124);
	encodeOctal(0, 12).copy(header, 136);
	header.fill(0x20, 148, 156);
	header.write(typeflag, 156, 1, "ascii");
	header.write("ustar\0", 257, 6, "ascii");
	header.write("00", 263, 2, "ascii");
	encodeOctal(0, 8).copy(header, 329);
	encodeOctal(0, 8).copy(header, 337);
	let sum = 0;
	for (let i = 0; i < TAR_BLOCK; i += 1) sum += header[i];
	header.write(`${sum.toString(8).padStart(6, "0")}\0 `, 148, 8, "ascii");
	return header;
}

function padBlock(buf) {
	const rem = buf.length % TAR_BLOCK;
	return rem === 0 ? buf : Buffer.concat([buf, Buffer.alloc(TAR_BLOCK - rem, 0)]);
}

/**
 * Create a byte-deterministic `.tar.gz` buffer from `{ name, data }[]` entries.
 * All timestamps, uids, gids, modes, and gzip header mtime/OS bytes are fixed.
 * @param {ReadonlyArray<{ name: string; data: Buffer }>} entries
 * @returns {Buffer}
 */
export function createDeterministicTarGz(entries) {
	const sorted = [...entries].sort((a, b) => byCodePoint(a.name, b.name));
	const chunks = [];
	for (const { name, data } of sorted) {
		const safeName = normalizeSafeArchivePath(name);
		if (!safeName) throw new Error(`Invalid archive entry name: ${JSON.stringify(name)}`);
		if (Buffer.byteLength(safeName, "utf8") > 100) {
			const paxData = buildPaxRecord("path", safeName);
			const shortId = createHash("sha256").update(safeName).digest("hex").slice(0, 32);
			chunks.push(buildHeaderBlock({ name: `PaxHeader/${shortId}`, size: paxData.length, typeflag: "x" }));
			chunks.push(padBlock(paxData));
			chunks.push(buildHeaderBlock({ name: safeName.slice(-100), size: data.length, typeflag: "0" }));
		} else {
			chunks.push(buildHeaderBlock({ name: safeName, size: data.length, typeflag: "0" }));
		}
		chunks.push(padBlock(data));
	}
	chunks.push(Buffer.alloc(TAR_BLOCK * 2, 0));
	const gz = gzipSync(Buffer.concat(chunks), { level: 9 });
	gz[4] = 0;
	gz[5] = 0;
	gz[6] = 0;
	gz[7] = 0;
	gz[9] = 3;
	return gz;
}

function parseOctal(buf, start, length) {
	const raw = buf
		.subarray(start, start + length)
		.toString("ascii")
		.replace(/\0.*$/, "")
		.trim();
	if (!raw) return 0;
	if (!/^[0-7]+$/.test(raw)) throw new Error(`Invalid octal tar header field: ${JSON.stringify(raw)}`);
	return Number.parseInt(raw, 8);
}

function verifyChecksum(block) {
	const recorded = parseOctal(block, 148, 8);
	let sum = 0;
	for (let i = 0; i < TAR_BLOCK; i += 1) sum += i >= 148 && i < 156 ? 0x20 : block[i];
	if (recorded !== sum) throw new Error(`Corrupt tar header checksum (expected ${recorded}, computed ${sum}).`);
}

function parsePaxRecords(buf) {
	const text = buf.toString("utf8");
	const out = Object.create(null);
	let offset = 0;
	while (offset < text.length) {
		const sp = text.indexOf(" ", offset);
		if (sp < 0) break;
		const len = Number.parseInt(text.slice(offset, sp), 10);
		if (!Number.isFinite(len) || len <= 0) break;
		const rec = text.slice(sp + 1, offset + len);
		const eq = rec.indexOf("=");
		if (eq > 0) out[rec.slice(0, eq)] = rec.slice(eq + 1).replace(/\n$/, "");
		offset += len;
	}
	return out;
}

/**
 * Inspect and extract regular files from a `.tar.gz` buffer strictly in memory.
 * Refuses absolute paths, `..`, symlinks, hardlinks, devices, FIFOs, duplicate paths,
 * unknown tar member types, and archive bombs.
 * @param {Buffer} gzBuf
 * @returns {Array<{ name: string; data: Buffer }>}
 */
export function parseSafeTarGz(gzBuf) {
	const tarBuf = gunzipSync(gzBuf, { maxOutputLength: MAX_TAR_TOTAL_BYTES + 16 * 1024 * 1024 });
	if (tarBuf.length % TAR_BLOCK !== 0) throw new Error("Tar archive length is not a multiple of 512 bytes.");

	const files = [];
	const seen = new Set();
	let totalBytes = 0;
	let offset = 0;
	let pendingPax = null;
	let pendingGnuName = null;

	while (offset + TAR_BLOCK <= tarBuf.length) {
		const block = tarBuf.subarray(offset, offset + TAR_BLOCK);
		offset += TAR_BLOCK;
		if (block.every((byte) => byte === 0)) break;
		verifyChecksum(block);

		const typeflag = block[156] === 0 ? "0" : String.fromCharCode(block[156]);
		const rawName = block.subarray(0, 100).toString("utf8").replace(/\0.*$/, "");
		const rawPrefix = block.subarray(345, 500).toString("utf8").replace(/\0.*$/, "");
		let memberName = rawPrefix ? `${rawPrefix}/${rawName}` : rawName;
		let size = parseOctal(block, 124, 12);
		if (pendingPax) {
			if (typeof pendingPax.path === "string") memberName = pendingPax.path;
			if (typeof pendingPax.size === "string" && /^\d+$/.test(pendingPax.size)) {
				size = Number.parseInt(pendingPax.size, 10);
			}
		}
		if (pendingGnuName !== null) memberName = pendingGnuName;

		const paddedSize = Math.ceil(size / TAR_BLOCK) * TAR_BLOCK;
		if (offset + paddedSize > tarBuf.length) {
			throw new Error(`Truncated tar entry payload for ${JSON.stringify(memberName)}.`);
		}
		const payload = tarBuf.subarray(offset, offset + size);
		offset += paddedSize;

		if (typeflag === "x") {
			pendingPax = parsePaxRecords(payload);
			continue;
		}
		if (typeflag === "g") continue;
		if (typeflag === "L") {
			pendingGnuName = payload.toString("utf8").replace(/\0+$/, "");
			continue;
		}
		pendingPax = null;
		pendingGnuName = null;

		if (typeflag === "1" || typeflag === "2") {
			throw new Error(`Refusing link member in archive (${typeflag === "2" ? "symlink" : "hardlink"}): ${memberName}`);
		}
		if (typeflag === "3" || typeflag === "4" || typeflag === "6") {
			throw new Error(`Refusing device or FIFO member in archive (type ${typeflag}): ${memberName}`);
		}
		if (typeflag !== "0" && typeflag !== "5") {
			throw new Error(`Refusing unsupported tar member type ${JSON.stringify(typeflag)}: ${memberName}`);
		}
		const safeName = normalizeSafeArchivePath(memberName);
		if (typeflag === "5") continue;
		if (!safeName) throw new Error(`Refusing empty regular file path: ${JSON.stringify(memberName)}`);
		if (seen.has(safeName)) throw new Error(`Refusing duplicate archive member path: ${safeName}`);
		seen.add(safeName);

		totalBytes += size;
		if (files.length + 1 > MAX_TAR_FILES) throw new Error(`Archive exceeds max member count (${MAX_TAR_FILES}).`);
		if (totalBytes > MAX_TAR_TOTAL_BYTES) {
			throw new Error(`Archive exceeds max decompressed size (${MAX_TAR_TOTAL_BYTES} bytes).`);
		}
		files.push({ name: safeName, data: Buffer.from(payload) });
	}
	return files;
}
