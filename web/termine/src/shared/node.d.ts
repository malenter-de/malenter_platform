// Reference shared ambient Node built-in declarations via src/shared/ (no copy),
// plus minimal extra declarations for `node:crypto` and `mkdir` used by the hashed dates snapshot.
/// <reference path="../../../haushalt/src/lib/api/node.d.ts" />

declare module "node:crypto" {
	export interface Hash {
		update(data: string): Hash;
		digest(encoding: "hex"): string;
	}
	export function createHash(algorithm: string): Hash;
}

declare module "node:fs/promises" {
	export function mkdir(path: string, options?: { recursive?: boolean }): Promise<string | undefined>;
}
