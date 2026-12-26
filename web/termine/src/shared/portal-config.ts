// Gateway re-export for shared portal-config TOML parsing from web/haushalt/src/lib/.
export {
	type PortalConfig,
	type PortalLocalizedLinks,
	parsePortalConfig,
} from "../../../haushalt/src/lib/instance-config.ts";
