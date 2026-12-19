// Pure strict TOML parser for curated everyday topics (`topics.toml`) and
// `[area].ars` extraction from `instance.toml`. Performs no filesystem or
// environment I/O; loading lives in `src/lib/api/topics.ts`.

export interface TopicConfig {
	id: string;
	nameDe: string;
	nameEn: string;
	descriptionDe?: string;
	descriptionEn?: string;
	synonymsDe: string[];
	synonymsEn: string[];
	codes: string[];
	unitNames: string[];
}

const TOPIC_ID_PATTERN = /^[a-z0-9]+(-[a-z0-9]+)*$/;

/** Strip an unquoted TOML `#` comment from a line while preserving `#` inside quotes. */
function stripTomlComment(line: string): string {
	let inDouble = false;
	let inSingle = false;
	let escaped = false;
	for (let i = 0; i < line.length; i++) {
		const ch = line[i];
		if (inDouble) {
			if (escaped) {
				escaped = false;
			} else if (ch === "\\") {
				escaped = true;
			} else if (ch === '"') {
				inDouble = false;
			}
		} else if (inSingle) {
			if (ch === "'") inSingle = false;
		} else if (ch === '"') {
			inDouble = true;
		} else if (ch === "'") {
			inSingle = true;
		} else if (ch === "#") {
			return line.slice(0, i);
		}
	}
	return line;
}

/** Parse a single TOML basic ("...") or literal ('...') string token at index `pos`. */
function parseTomlStringToken(src: string, pos: number): { value: string; nextPos: number } {
	const quote = src[pos];
	if (quote !== '"' && quote !== "'") {
		throw new Error(`Expected TOML string at offset ${pos}`);
	}
	if (quote === "'") {
		const end = src.indexOf("'", pos + 1);
		if (end === -1) throw new Error(`Unterminated TOML literal string at offset ${pos}`);
		return { value: src.slice(pos + 1, end), nextPos: end + 1 };
	}
	let out = "";
	let i = pos + 1;
	while (i < src.length) {
		const ch = src[i];
		if (ch === '"') {
			return { value: out, nextPos: i + 1 };
		}
		if (ch === "\\") {
			const next = src[i + 1];
			if (next === undefined) throw new Error(`Unterminated escape in TOML string at offset ${i}`);
			switch (next) {
				case '"':
					out += '"';
					i += 2;
					break;
				case "\\":
					out += "\\";
					i += 2;
					break;
				case "n":
					out += "\n";
					i += 2;
					break;
				case "t":
					out += "\t";
					i += 2;
					break;
				case "r":
					out += "\r";
					i += 2;
					break;
				case "u": {
					const hex = src.slice(i + 2, i + 6);
					if (!/^[0-9a-fA-F]{4}$/.test(hex)) {
						throw new Error(`Invalid \\u escape in TOML string at offset ${i}`);
					}
					out += String.fromCodePoint(Number.parseInt(hex, 16));
					i += 6;
					break;
				}
				default:
					throw new Error(`Unsupported escape \\${next} in TOML string at offset ${i}`);
			}
			continue;
		}
		out += ch;
		i += 1;
	}
	throw new Error(`Unterminated TOML basic string at offset ${pos}`);
}

/** Parse a TOML string array (`["a", "b"]`, supporting trailing commas and whitespace/newlines). */
function parseTomlStringArray(raw: string): string[] {
	const trimmed = raw.trim();
	if (!trimmed.startsWith("[") || !trimmed.endsWith("]")) {
		throw new Error(`Expected TOML array, got: ${trimmed.slice(0, 40)}`);
	}
	const inner = trimmed.slice(1, -1);
	const items: string[] = [];
	let i = 0;
	const skipWs = () => {
		while (i < inner.length && /\s/.test(inner[i])) i += 1;
	};
	skipWs();
	while (i < inner.length) {
		const parsed = parseTomlStringToken(inner, i);
		items.push(parsed.value);
		i = parsed.nextPos;
		skipWs();
		if (i >= inner.length) break;
		if (inner[i] !== ",") {
			throw new Error(`Expected ',' in TOML array at offset ${i}`);
		}
		i += 1;
		skipWs();
	}
	return items;
}

/** Parse a TOML string value (`"..."` or `'...'`). */
function parseTomlStringValue(raw: string): string {
	const trimmed = raw.trim();
	const parsed = parseTomlStringToken(trimmed, 0);
	if (trimmed.slice(parsed.nextPos).trim() !== "") {
		throw new Error(`Unexpected trailing characters after TOML string: ${trimmed.slice(parsed.nextPos)}`);
	}
	return parsed.value;
}

/**
 * Parse a `topics.toml` file containing `[[topics]]` entries.
 * Validates required fields, unique slugs, and array types.
 */
export function parseTopicsToml(content: string): TopicConfig[] {
	const rawEntries: Record<string, string | string[]>[] = [];
	let current: Record<string, string | string[]> | null = null;

	const lines = content.split(/\r?\n/);
	for (let idx = 0; idx < lines.length; idx++) {
		const cleaned = stripTomlComment(lines[idx]).trim();
		if (!cleaned) continue;

		if (cleaned === "[[topics]]") {
			current = {};
			rawEntries.push(current);
			continue;
		}
		if (cleaned.startsWith("[")) {
			throw new Error(`Unsupported TOML section "${cleaned}" in topics.toml (line ${idx + 1}).`);
		}
		if (!current) {
			throw new Error(`Key-value pair outside [[topics]] in topics.toml (line ${idx + 1}).`);
		}

		const eq = cleaned.indexOf("=");
		if (eq <= 0) {
			throw new Error(`Malformed assignment in topics.toml (line ${idx + 1}): ${cleaned}`);
		}
		const key = cleaned.slice(0, eq).trim();
		let valueRaw = cleaned.slice(eq + 1).trim();

		if (valueRaw.startsWith("[")) {
			// Accumulate multiline arrays until the closing `]` outside quotes.
			const isClosed = (s: string) => {
				let inD = false;
				let inS = false;
				let esc = false;
				let depth = 0;
				for (let j = 0; j < s.length; j++) {
					const c = s[j];
					if (inD) {
						if (esc) esc = false;
						else if (c === "\\") esc = true;
						else if (c === '"') inD = false;
					} else if (inS) {
						if (c === "'") inS = false;
					} else if (c === '"') inD = true;
					else if (c === "'") inS = true;
					else if (c === "[") depth += 1;
					else if (c === "]") depth -= 1;
				}
				return !inD && !inS && depth === 0;
			};
			while (!isClosed(valueRaw)) {
				idx += 1;
				if (idx >= lines.length) {
					throw new Error(`Unterminated TOML array for "${key}" in topics.toml.`);
				}
				const nextPart = stripTomlComment(lines[idx]).trim();
				if (nextPart) valueRaw += `\n${nextPart}`;
			}
			current[key] = parseTomlStringArray(valueRaw);
		} else {
			current[key] = parseTomlStringValue(valueRaw);
		}
	}

	const seenIds = new Set<string>();
	const topics: TopicConfig[] = [];
	for (const entry of rawEntries) {
		const id = typeof entry.id === "string" ? entry.id.trim() : "";
		if (!TOPIC_ID_PATTERN.test(id)) {
			throw new Error(`Invalid topic id "${id}": expected lowercase ASCII slug (a-z, 0-9, hyphen).`);
		}
		if (seenIds.has(id)) {
			throw new Error(`Duplicate topic id "${id}" in topics.toml.`);
		}
		seenIds.add(id);

		const nameDe = typeof entry.name_de === "string" ? entry.name_de.trim() : "";
		const nameEn = typeof entry.name_en === "string" ? entry.name_en.trim() : "";
		if (!nameDe || !nameEn) {
			throw new Error(`Topic "${id}" must define non-empty name_de and name_en.`);
		}
		const descriptionDe = typeof entry.description_de === "string" ? entry.description_de.trim() : undefined;
		const descriptionEn = typeof entry.description_en === "string" ? entry.description_en.trim() : undefined;

		const asArray = (field: string): string[] => {
			const val = entry[field];
			if (val === undefined) return [];
			if (!Array.isArray(val)) {
				throw new Error(`Topic "${id}" field "${field}" must be a TOML string array.`);
			}
			return val.map((item) => item.trim()).filter(Boolean);
		};

		const synonymsDe = asArray("synonyms_de");
		const synonymsEn = asArray("synonyms_en");
		const codes = asArray("codes");
		const unitNames = asArray("unit_names");
		if (codes.length === 0 && unitNames.length === 0) {
			throw new Error(`Topic "${id}" must list at least one code or unit_name.`);
		}

		topics.push({
			id,
			nameDe,
			nameEn,
			descriptionDe: descriptionDe || undefined,
			descriptionEn: descriptionEn || undefined,
			synonymsDe,
			synonymsEn,
			codes,
			unitNames,
		});
	}

	return topics;
}

/** Extract `[area].ars` from an `instance.toml` file without parsing unrelated tables. */
export function extractInstanceArs(instanceTomlContent: string): string | null {
	let inArea = false;
	for (const line of instanceTomlContent.split(/\r?\n/)) {
		const cleaned = stripTomlComment(line).trim();
		if (!cleaned) continue;
		if (cleaned.startsWith("[")) {
			inArea = cleaned === "[area]";
			continue;
		}
		if (!inArea) continue;
		const match = cleaned.match(/^ars\s*=\s*(.+)$/);
		if (match) {
			try {
				return parseTomlStringValue(match[1]);
			} catch {
				return null;
			}
		}
	}
	return null;
}
