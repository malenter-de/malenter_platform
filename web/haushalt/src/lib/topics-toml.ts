// Pure TOML 1.0 parser for curated everyday topics (`topics.toml`) and
// `[area].ars` extraction from `instance.toml`. Performs no filesystem or
// environment access so it stays outside `src/lib/api/` and keeps
// `web/pnpm-lock.yaml` untouched.

export interface TopicConfig {
	id: string;
	nameDe: string;
	nameEn: string;
	descriptionDe: string;
	descriptionEn: string;
	synonymsDe: string[];
	synonymsEn: string[];
	codes: string[];
	unitNames: string[];
}

type TomlValue = string | number | boolean | TomlValue[] | TomlTable;
interface TomlTable {
	[key: string]: TomlValue;
}

class TomlParser {
	private readonly src: string;
	private pos = 0;
	private line = 1;

	constructor(src: string) {
		this.src = src.replace(/^\uFEFF/, "").replaceAll("\r\n", "\n");
	}

	private fail(message: string): never {
		throw new Error(`${message} (line ${this.line}).`);
	}

	private peek(offset = 0): string {
		return this.src[this.pos + offset] ?? "";
	}

	private startsWith(token: string): boolean {
		return this.src.startsWith(token, this.pos);
	}

	private advance(count = 1): string {
		let out = "";
		for (let i = 0; i < count; i++) {
			const ch = this.src[this.pos];
			if (ch === undefined) break;
			if (ch === "\n") this.line += 1;
			out += ch;
			this.pos += 1;
		}
		return out;
	}

	private skipInlineWs(): void {
		while (this.pos < this.src.length) {
			const ch = this.peek();
			if (ch === " " || ch === "\t") {
				this.advance();
			} else {
				break;
			}
		}
	}

	private skipComment(): void {
		if (this.peek() === "#") {
			while (this.pos < this.src.length && this.peek() !== "\n") {
				this.advance();
			}
		}
	}

	private skipWsAndComments(): void {
		while (this.pos < this.src.length) {
			const ch = this.peek();
			if (ch === " " || ch === "\t" || ch === "\n") {
				this.advance();
			} else if (ch === "#") {
				this.skipComment();
			} else {
				break;
			}
		}
	}

	private expectEndOfLineOrEof(): void {
		this.skipInlineWs();
		this.skipComment();
		if (this.pos < this.src.length && this.peek() !== "\n") {
			this.fail(`Unexpected trailing token "${this.peek()}"`);
		}
		if (this.peek() === "\n") this.advance();
	}

	private parseEscape(): string {
		const ch = this.advance();
		switch (ch) {
			case "b":
				return "\b";
			case "t":
				return "\t";
			case "n":
				return "\n";
			case "f":
				return "\f";
			case "r":
				return "\r";
			case '"':
				return '"';
			case "\\":
				return "\\";
			case "u":
			case "U": {
				const len = ch === "u" ? 4 : 8;
				const hex = this.advance(len);
				if (hex.length !== len || !/^[0-9A-Fa-f]+$/.test(hex)) {
					this.fail(`Invalid Unicode escape "\\${ch}${hex}"`);
				}
				const cp = Number.parseInt(hex, 16);
				if (cp > 0x10ffff || (cp >= 0xd800 && cp <= 0xdfff)) {
					this.fail(`Out-of-range Unicode scalar "\\${ch}${hex}"`);
				}
				return String.fromCodePoint(cp);
			}
			default:
				this.fail(`Unsupported TOML escape "\\${ch}"`);
		}
	}

	private parseBasicString(): string {
		this.advance(); // opening "
		let out = "";
		while (this.pos < this.src.length) {
			const ch = this.peek();
			if (ch === '"') {
				this.advance();
				return out;
			}
			if (ch === "\n") {
				this.fail("Unterminated basic string before newline");
			}
			if (ch === "\\") {
				this.advance();
				out += this.parseEscape();
			} else {
				out += this.advance();
			}
		}
		this.fail("Unterminated basic string");
	}

	private parseMultilineBasicString(): string {
		this.advance(3); // opening """
		if (this.peek() === "\n") this.advance(); // TOML 1.0: trim immediate newline after delimiter
		let out = "";
		while (this.pos < this.src.length) {
			if (this.startsWith('"""')) {
				// Up to two extra quotes immediately before the closing """ belong to the string.
				let quoteRun = 0;
				while (this.peek(quoteRun) === '"') quoteRun += 1;
				if (quoteRun > 5) {
					this.fail("Too many consecutive quotes in multiline basic string");
				}
				const extra = quoteRun - 3;
				if (extra > 0) out += '"'.repeat(extra);
				this.advance(quoteRun);
				return out;
			}
			const ch = this.peek();
			if (ch === "\\") {
				this.advance();
				// Line-ending backslash trims trailing horizontal whitespace + newline + leading whitespace/newlines.
				let look = 0;
				while (this.peek(look) === " " || this.peek(look) === "\t") look += 1;
				if (this.peek(look) === "\n") {
					this.advance(look + 1);
					while (this.peek() === " " || this.peek() === "\t" || this.peek() === "\n") {
						this.advance();
					}
					continue;
				}
				out += this.parseEscape();
			} else {
				out += this.advance();
			}
		}
		this.fail("Unterminated multiline basic string");
	}

	private parseLiteralString(): string {
		this.advance(); // opening '
		let out = "";
		while (this.pos < this.src.length) {
			const ch = this.peek();
			if (ch === "'") {
				this.advance();
				return out;
			}
			if (ch === "\n") {
				this.fail("Unterminated literal string before newline");
			}
			out += this.advance();
		}
		this.fail("Unterminated literal string");
	}

	private parseMultilineLiteralString(): string {
		this.advance(3); // opening '''
		if (this.peek() === "\n") this.advance(); // TOML 1.0: trim immediate newline after delimiter
		let out = "";
		while (this.pos < this.src.length) {
			if (this.startsWith("'''")) {
				let quoteRun = 0;
				while (this.peek(quoteRun) === "'") quoteRun += 1;
				if (quoteRun > 5) {
					this.fail("Too many consecutive quotes in multiline literal string");
				}
				const extra = quoteRun - 3;
				if (extra > 0) out += "'".repeat(extra);
				this.advance(quoteRun);
				return out;
			}
			out += this.advance();
		}
		this.fail("Unterminated multiline literal string");
	}

	private parseKeySegment(): string {
		this.skipInlineWs();
		const ch = this.peek();
		if (ch === '"') return this.parseBasicString();
		if (ch === "'") return this.parseLiteralString();
		let key = "";
		while (this.pos < this.src.length && /[A-Za-z0-9_-]/.test(this.peek())) {
			key += this.advance();
		}
		if (!key) this.fail(`Expected TOML key at "${ch || "<eof>"}"`);
		return key;
	}

	private parseDottedKey(): string[] {
		const parts = [this.parseKeySegment()];
		while (true) {
			this.skipInlineWs();
			if (this.peek() !== ".") break;
			this.advance();
			parts.push(this.parseKeySegment());
		}
		return parts;
	}

	private parseArray(): TomlValue[] {
		this.advance(); // opening [
		const items: TomlValue[] = [];
		while (true) {
			this.skipWsAndComments();
			if (this.pos >= this.src.length) this.fail("Unterminated TOML array");
			if (this.peek() === "]") {
				this.advance();
				return items;
			}
			items.push(this.parseValue());
			this.skipWsAndComments();
			if (this.peek() === ",") {
				this.advance();
				continue;
			}
			if (this.peek() === "]") {
				this.advance();
				return items;
			}
			this.fail(`Expected "," or "]" in TOML array, got "${this.peek()}"`);
		}
	}

	private parseInlineTable(): TomlTable {
		this.advance(); // opening {
		const table: TomlTable = {};
		this.skipInlineWs();
		if (this.peek() === "}") {
			this.advance();
			return table;
		}
		while (true) {
			this.skipInlineWs();
			const keys = this.parseDottedKey();
			this.skipInlineWs();
			if (this.peek() !== "=") this.fail(`Expected "=" in inline table, got "${this.peek()}"`);
			this.advance();
			this.skipInlineWs();
			const value = this.parseValue();
			this.assignDotted(table, keys, value);
			this.skipInlineWs();
			if (this.peek() === ",") {
				this.advance();
				continue;
			}
			if (this.peek() === "}") {
				this.advance();
				return table;
			}
			this.fail(`Expected "," or "}" in inline table, got "${this.peek()}"`);
		}
	}

	private parseScalar(): string | number | boolean {
		let raw = "";
		while (this.pos < this.src.length) {
			const ch = this.peek();
			if (ch === "\n" || ch === "#" || ch === "," || ch === "]" || ch === "}") break;
			raw += this.advance();
		}
		const trimmed = raw.trim();
		if (!trimmed) this.fail("Expected TOML value");
		if (trimmed === "true") return true;
		if (trimmed === "false") return false;
		if (/^[+-]?(?:inf|nan)$/.test(trimmed)) {
			return trimmed.endsWith("nan") ? Number.NaN : trimmed.startsWith("-") ? -Infinity : Infinity;
		}
		// Valid TOML 1.0 integers (dec, hex, oct, bin) and floats (underscores only between digits).
		if (
			/^(?:0x[0-9a-fA-F](?:_?[0-9a-fA-F])*|0o[0-7](?:_?[0-7])*|0b[01](?:_?[01])*|[+-]?(?:0|[1-9](?:_?\d)*)(?:\.\d(?:_?\d)*)?(?:[eE][+-]?\d(?:_?\d)*)?)$/.test(
				trimmed,
			)
		) {
			return Number(trimmed.replaceAll("_", ""));
		}
		// Valid TOML 1.0 RFC 3339 offset/local date-time, local date, or local time.
		if (
			/^\d{4}-\d{2}-\d{2}(?:[Tt ]\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:[Zz]|[+-]\d{2}:\d{2})?)?$/.test(trimmed) ||
			/^\d{2}:\d{2}:\d{2}(?:\.\d+)?$/.test(trimmed)
		) {
			return trimmed;
		}
		this.fail(`Invalid TOML value "${trimmed}"`);
	}

	private parseValue(): TomlValue {
		this.skipInlineWs();
		if (this.startsWith('"""')) return this.parseMultilineBasicString();
		if (this.startsWith("'''")) return this.parseMultilineLiteralString();
		const ch = this.peek();
		if (ch === '"') return this.parseBasicString();
		if (ch === "'") return this.parseLiteralString();
		if (ch === "[") return this.parseArray();
		if (ch === "{") return this.parseInlineTable();
		return this.parseScalar();
	}

	private assignDotted(target: TomlTable, keys: string[], value: TomlValue): void {
		let curr = target;
		for (let i = 0; i < keys.length - 1; i++) {
			const k = keys[i];
			const existing = curr[k];
			if (existing === undefined) {
				const next: TomlTable = {};
				curr[k] = next;
				curr = next;
			} else if (typeof existing === "object" && existing !== null && !Array.isArray(existing)) {
				curr = existing;
			} else {
				this.fail(`Cannot descend into non-table key "${k}"`);
			}
		}
		const last = keys[keys.length - 1];
		if (last in curr) {
			this.fail(`Duplicate TOML key "${keys.join(".")}"`);
		}
		curr[last] = value;
	}

	private navigateTable(root: TomlTable, keys: string[], isArrayTable: boolean): TomlTable {
		let curr: TomlTable = root;
		for (let i = 0; i < keys.length; i++) {
			const k = keys[i];
			const isLast = i === keys.length - 1;
			if (isLast && isArrayTable) {
				const existing = curr[k];
				if (existing === undefined) {
					const fresh: TomlTable = {};
					curr[k] = [fresh];
					return fresh;
				}
				if (!Array.isArray(existing)) {
					this.fail(`Key "${k}" is not an array of tables`);
				}
				const fresh: TomlTable = {};
				existing.push(fresh);
				return fresh;
			}
			const existing = curr[k];
			if (existing === undefined) {
				const next: TomlTable = {};
				curr[k] = next;
				curr = next;
			} else if (Array.isArray(existing)) {
				const tail = existing[existing.length - 1];
				if (typeof tail !== "object" || tail === null || Array.isArray(tail)) {
					this.fail(`Key "${k}" is not a table array`);
				}
				curr = tail;
			} else if (typeof existing === "object" && existing !== null) {
				curr = existing;
			} else {
				this.fail(`Cannot reopen non-table key "${k}"`);
			}
		}
		return curr;
	}

	parse(): TomlTable {
		const root: TomlTable = {};
		let current: TomlTable = root;
		while (true) {
			this.skipWsAndComments();
			if (this.pos >= this.src.length) break;

			if (this.startsWith("[[")) {
				this.advance(2);
				const keys = this.parseDottedKey();
				this.skipInlineWs();
				if (!this.startsWith("]]")) this.fail('Expected "]]" to close array-of-tables header');
				this.advance(2);
				this.expectEndOfLineOrEof();
				current = this.navigateTable(root, keys, true);
				continue;
			}
			if (this.peek() === "[") {
				this.advance();
				const keys = this.parseDottedKey();
				this.skipInlineWs();
				if (this.peek() !== "]") this.fail('Expected "]" to close table header');
				this.advance();
				this.expectEndOfLineOrEof();
				current = this.navigateTable(root, keys, false);
				continue;
			}

			const keys = this.parseDottedKey();
			this.skipInlineWs();
			if (this.peek() !== "=") this.fail(`Expected "=" after key "${keys.join(".")}"`);
			this.advance();
			const value = this.parseValue();
			this.assignDotted(current, keys, value);
			this.expectEndOfLineOrEof();
		}
		return root;
	}
}

function parseTomlDocument(raw: string): TomlTable {
	return new TomlParser(raw).parse();
}

function asString(value: TomlValue | undefined, field: string, topicId: string): string {
	if (value === undefined) return "";
	if (typeof value !== "string") {
		throw new Error(`Expected string for "${field}" in topic "${topicId}".`);
	}
	return value.trim();
}

function asStringList(value: TomlValue | undefined, field: string, topicId: string): string[] {
	if (value === undefined) return [];
	if (!Array.isArray(value) || value.some((item) => typeof item !== "string")) {
		throw new Error(`Expected array of strings for "${field}" in topic "${topicId}".`);
	}
	return (value as string[]).map((s) => s.trim()).filter(Boolean);
}

/**
 * Parse a `topics.toml` file containing `[[topics]]` entries.
 */
export function parseTopicsToml(raw: string): TopicConfig[] {
	const doc = parseTomlDocument(raw);
	const rawTopics = doc.topics;
	if (rawTopics === undefined) return [];
	if (!Array.isArray(rawTopics)) {
		throw new Error('Expected "topics" to be an array of tables ([[topics]]) in topics.toml.');
	}

	const topics: TopicConfig[] = [];
	const seenIds = new Set<string>();
	for (const entry of rawTopics) {
		if (typeof entry !== "object" || entry === null || Array.isArray(entry)) {
			throw new Error("Each [[topics]] entry must be a TOML table.");
		}
		const id = asString(entry.id, "id", "<unnamed>");
		if (!id || !/^[a-z0-9]+(?:-[a-z0-9]+)*$/.test(id)) {
			throw new Error(`Invalid or missing topic id "${id}" in topics.toml (expected lowercase kebab-case).`);
		}
		if (seenIds.has(id)) {
			throw new Error(`Duplicate topic id "${id}" in topics.toml.`);
		}
		seenIds.add(id);

		const nameDe = asString(entry.name_de, "name_de", id);
		const nameEn = asString(entry.name_en, "name_en", id);
		if (!nameDe || !nameEn) {
			throw new Error(`Topic "${id}" in topics.toml requires both name_de and name_en.`);
		}

		const codes = asStringList(entry.codes, "codes", id);
		const unitNames = asStringList(entry.unit_names, "unit_names", id);
		if (codes.length === 0 && unitNames.length === 0) {
			throw new Error(`Topic "${id}" in topics.toml must specify at least one code or unit_name.`);
		}

		topics.push({
			id,
			nameDe,
			nameEn,
			descriptionDe: asString(entry.description_de, "description_de", id),
			descriptionEn: asString(entry.description_en, "description_en", id),
			synonymsDe: asStringList(entry.synonyms_de, "synonyms_de", id),
			synonymsEn: asStringList(entry.synonyms_en, "synonyms_en", id),
			codes,
			unitNames,
		});
	}
	return topics;
}

/** Extract `[area].ars` from an `instance.toml` file (supports table, dotted key and inline table forms). */
export function extractInstanceArs(raw: string): string | null {
	const doc = parseTomlDocument(raw);
	const area = doc.area;
	if (typeof area !== "object" || area === null || Array.isArray(area)) {
		return null;
	}
	const ars = area.ars;
	return typeof ars === "string" && ars.trim() ? ars.trim() : null;
}
