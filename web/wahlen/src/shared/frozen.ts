// Single boundary re-exporting shared frozen-API file mechanics from web/haushalt.
export {
	type AreaListEntry,
	type AreaListResponse,
	assertArs,
	type BasicReleaseManifest,
	formatAreaLabel,
	formatAvailableAreas,
	orderReleaseFileList,
	type ReleaseManifestFile,
	readFrozenJsonAt,
	readOptionalReleaseManifest,
	resolveOptionalApiDir,
	resolveRequiredApiDir,
} from "../../../haushalt/src/lib/api/frozen.ts";
