// Minimal ambient types for the Node built-ins used by build-time portal
// data clients (@types/node is not in devDependencies).

declare module "node:crypto" {
	export interface Hash {
		update(data: string): Hash;
		digest(encoding: "hex"): string;
	}
	export function createHash(algorithm: string): Hash;
}

declare module "node:fs" {
	export interface Dirent {
		readonly name: string;
		isDirectory(): boolean;
		isFile(): boolean;
	}
	export function readdirSync(path: string, options: { withFileTypes: true }): Dirent[];
	export function readFileSync(path: string, encoding: "utf8"): string;
	export function writeFileSync(path: string, data: string, encoding: "utf8"): void;
	export function statSync(path: string): {
		mtimeMs: number;
		size: number;
		isDirectory(): boolean;
		isFile(): boolean;
	};
}

declare module "node:fs/promises" {
	export interface Dirent {
		readonly name: string;
		isDirectory(): boolean;
		isFile(): boolean;
	}
	export function mkdir(path: string, options?: { recursive?: boolean }): Promise<string | undefined>;
	export function readdir(path: string, options: { withFileTypes: true }): Promise<Dirent[]>;
	export function readFile(path: string, encoding: "utf8"): Promise<string>;
	export function writeFile(path: string, data: string, encoding: "utf8"): Promise<void>;
	export function stat(
		path: string,
	): Promise<{ mtimeMs: number; size: number; isDirectory(): boolean; isFile(): boolean }>;
}

declare module "node:path" {
	const path: {
		dirname(p: string): string;
		join(...paths: string[]): string;
		resolve(...paths: string[]): string;
	};
	export default path;
}

declare module "node:process" {
	const process: {
		readonly env: Record<string, string | undefined>;
		cwd(): string;
	};
	export default process;
}

declare module "node:url" {
	export function fileURLToPath(url: string | URL): string;
}
