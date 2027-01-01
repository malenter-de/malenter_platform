// Pure TypeScript types for the unified YearsPicture component used across
// History (/verlauf/<kind>/), Place (/ort/<slug>/), Turnout (/verlauf/wahlbeteiligung/),
// and Start (compact form without year reading).

import type { ElectionKind, PartySeries } from "./api/client.ts";
import type { MarkerShape } from "./chart-types.ts";
import type { SentenceModel } from "./sentence-format.ts";
import type { TermTextSegment } from "./terms.ts";
import type { TrendTableModel } from "./trend-table-models.ts";

export type YearsPictureMode = "history" | "place" | "turnout" | "start";

export interface YearsPointInput {
	readonly slotKey: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly joined: boolean;
}

export interface YearsReferenceLineInput {
	readonly areaKey: string;
	readonly areaName: string;
	readonly style: "dotted" | "dotted-wide";
	readonly points: readonly YearsPointInput[];
}

export interface YearsSeriesModel {
	readonly id: string;
	readonly key: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly markerShape: MarkerShape;
	readonly isEnded: boolean;
	readonly ownPoints: readonly YearsPointInput[];
	readonly municipalityPoints?: readonly YearsPointInput[];
	readonly referenceLines: readonly YearsReferenceLineInput[];
}

export interface YearsReadingRow {
	readonly id: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly markerShape: MarkerShape;
	readonly href?: string | null;
	readonly shareText: string;
	readonly changeText: string | null;
	readonly secondaryText: string | null;
	readonly referenceText: string | null;
	readonly referenceAlias: string | null;
	readonly rawShare: number | null;
}

export interface YearsReadingModel {
	readonly slotKey: string;
	readonly yearToken: string;
	readonly yearLabel: string;
	readonly title: string;
	readonly subtitle: string;
	readonly colOwn: string;
	readonly colChange: string | null;
	readonly colSecondary: string | null;
	readonly colReference: string | null;
	readonly rows: readonly YearsReadingRow[];
	readonly foldedRows?: readonly YearsReadingRow[];
	readonly detailHref: string | null;
	readonly detailLabel: string | null;
	readonly ariaLabel: string;
}

export interface YearsSlotInput {
	readonly key: string;
	readonly yearToken: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
}

export interface YearsGapExplanation {
	readonly key: string;
	readonly period: string | null;
	readonly labels: readonly string[];
	readonly isShared: boolean;
	readonly text: string;
	readonly segments?: readonly TermTextSegment[];
}

export interface YearsPictureModel {
	readonly idPrefix: string;
	readonly mode: YearsPictureMode;
	readonly compact: boolean;
	readonly syncHash: boolean;
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly firstYear: string | null;
	readonly lastYear: string | null;
	readonly isSingleElection: boolean;
	readonly singleElectionSentence: string | null;
	readonly singleReading: YearsReadingModel | null;
	readonly chipsLegend: string;
	readonly allLabel: string;
	readonly allHashToken: string;
	readonly plotLegend: string;
	readonly forceScaleMax?: number;
	readonly slots: readonly YearsSlotInput[];
	readonly defaultSlotIndex: number;
	readonly series: readonly YearsSeriesModel[];
	readonly readings: readonly YearsReadingModel[];
	readonly ownLegendText: string;
	readonly municipalityLegendText: string | null;
	readonly referenceLegendItems: readonly {
		readonly areaKey: string;
		readonly areaName: string;
		readonly style: "dotted" | "dotted-wide";
	}[];
	readonly hintAllText: string | null;
	readonly breakExplanations: readonly YearsGapExplanation[];
	readonly contestNotes: readonly { readonly text: string; readonly segments?: readonly TermTextSegment[] }[];
	readonly findingsLed: SentenceModel | null;
	readonly table: TrendTableModel;
}
