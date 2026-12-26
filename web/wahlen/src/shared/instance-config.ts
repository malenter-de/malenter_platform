// Single boundary re-exporting pure TOML portal-config parsing from web/haushalt.
export {
	type PortalConfig,
	type PortalLocalizedLinks,
	parseInstanceArs,
	parsePortalConfig,
} from "../../../haushalt/src/lib/instance-config.ts";
