// Serves every build-generated German plain-text brief file at `/wahlen-<part>.txt`.

import type { APIRoute, GetStaticPaths } from "astro";
import { briefEndpointStaticPaths, respondBriefPart } from "../lib/compact-brief.ts";
import { loadWahlenPortalConfigSync } from "../lib/portal-config.ts";

export const getStaticPaths: GetStaticPaths = async () =>
	briefEndpointStaticPaths("de", new URL(loadWahlenPortalConfigSync().site));

export const GET: APIRoute = ({ props, params, site }) =>
	respondBriefPart({ locale: "de", part: params.part, props, site });
