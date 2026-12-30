// Serves every build-generated English plain-text brief file at `/en/elections-<part>.txt`.

import type { APIRoute, GetStaticPaths } from "astro";
import { briefEndpointStaticPaths, respondBriefPart } from "../../lib/compact-brief.ts";
import { loadWahlenPortalConfigSync } from "../../lib/portal-config.ts";

export const getStaticPaths: GetStaticPaths = async () =>
	briefEndpointStaticPaths("en", new URL(loadWahlenPortalConfigSync().site));

export const GET: APIRoute = ({ props, params, site }) =>
	respondBriefPart({ locale: "en", part: params.part, props, site });
