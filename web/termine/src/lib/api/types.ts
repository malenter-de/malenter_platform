// Domain types derived strictly from the generated OpenAPI contract
// (`spec/api/termine.openapi.yaml` -> `schema.d.ts`).

import type { components } from "./schema.d.ts";

export type Text = components["schemas"]["Text"];
export type Place = components["schemas"]["Place"];
export type SourceRef = components["schemas"]["SourceRef"];
export type Change = components["schemas"]["Change"];
export type CouncilMeeting = components["schemas"]["CouncilMeeting"];
export type CalendarDate = components["schemas"]["CalendarDate"];
export type EventText = components["schemas"]["EventText"];
export type Tag = components["schemas"]["Tag"];
export type DateList = components["schemas"]["DateList"];
export type Feed = components["schemas"]["Feed"];
export type FeedList = components["schemas"]["FeedList"];
export type Source = components["schemas"]["Source"];
export type SourceList = components["schemas"]["SourceList"];

export type DateStatus = CalendarDate["status"];
export type FeedGroup = Feed["group"];
export type SourceKind = Source["kind"];
