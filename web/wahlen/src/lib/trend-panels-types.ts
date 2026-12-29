// Shared TypeScript interfaces for TrendPanels models, captions, legend items,
// and folded tables (Concept 3.2, 3.3, 3.4, 3.9).

import type { ElectionKind, PartySeries } from "./api/client.ts";
import type { ChartSeriesInput, MarkerShape } from "./chart-types.ts";
import type { CountingBasisModel } from "./counting-basis.ts";
import type { SentenceModel } from "./sentence-format.ts";
import type { SeriesFindingSentences } from "./series-finding-sentences.ts";
import type { TermTextSegment } from "./terms.ts";
import type {
	TrendChangePanelGeometryInput,
	TrendSharePanelGeometryInput,
	TrendTimelineSlotInput,
} from "./trend-panels-layout.ts";
import type { TrendBreakReasonItem, TrendFewElectionReason, TrendTableModel } from "./trend-table-models.ts";

export type {
	TrendBreakReasonItem,
	TrendFewElectionReason,
	TrendTableCell,
	TrendTableColumn,
	TrendTableModel,
	TrendTableRow,
} from "./trend-table-models.ts";

export type TrendMode = "history" | "place" | "start" | "turnout" | "postal";

export interface TrendCaptionRefItem {
	readonly kind: "municipality" | "reference";
	readonly text: string;
}

export interface TrendYearCaption {
	readonly key: string;
	readonly shareText: string;
	readonly isAbsent: boolean;
	readonly refs: readonly TrendCaptionRefItem[];
	readonly changeText: string;
	readonly changeIsWord: boolean;
	readonly changeHasSrUnit: boolean;
}

export interface TrendPanelItem {
	readonly id: string;
	readonly partyKey: string;
	readonly shortName: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly markerShape: MarkerShape;
	readonly styleIndex: number;
	readonly captions: readonly TrendYearCaption[];
	readonly latestPointKey?: string;
	readonly shareGeometry: TrendSharePanelGeometryInput;
	readonly changeGeometry: TrendChangePanelGeometryInput;
}

export interface TrendLegendRef {
	readonly areaKey: string;
	readonly areaName: string;
	readonly style: "dotted" | "dotted-wide";
	readonly text: string;
}

export interface TrendChangeReasonItem {
	readonly key: string;
	readonly year: string;
	readonly partyLabels: readonly string[];
	readonly isShared: boolean;
	readonly reason: string;
	readonly reasonSegments?: readonly TermTextSegment[];
}

export interface TrendElectionStep {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly label: string;
	readonly announceShare: string;
	readonly announceChange: string;
}

export interface TrendAllInOneChip {
	readonly key: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly markerShape: MarkerShape;
}

export interface TrendPanelsModel {
	readonly mode: TrendMode;
	readonly kind: ElectionKind;
	readonly contest: PartySeries["contest"];
	readonly firstYear: string | null;
	readonly lastYear: string | null;
	readonly isFewElections: boolean;
	readonly fewElectionsSentence: SentenceModel | null;
	readonly fewElectionReasons: readonly TrendFewElectionReason[];
	readonly findingsSentences: SeriesFindingSentences;
	readonly countingBasis: CountingBasisModel;
	readonly showControls: boolean;
	readonly forceScaleMax?: number;
	readonly hasChangeView: boolean;
	readonly hasAllInOneView: boolean;
	readonly defaultKey: string;
	readonly timeline: readonly TrendTimelineSlotInput[];
	readonly steps: readonly TrendElectionStep[];
	readonly panels: readonly TrendPanelItem[];
	readonly ownLegendText: string;
	readonly hasMunicipalityLine: boolean;
	readonly municipalityLegendText: string | null;
	readonly referenceLegendItems: readonly TrendLegendRef[];
	readonly breaksLeadSegments?: readonly TermTextSegment[];
	readonly breakReasons: readonly TrendBreakReasonItem[];
	readonly changeKeyLineSegments?: readonly TermTextSegment[];
	readonly changeReasons: readonly TrendChangeReasonItem[];
	readonly tableNote: string | null;
	readonly allInOneSeries: readonly ChartSeriesInput[];
	readonly allInOneChips: readonly TrendAllInOneChip[];
	readonly allInOneTimelineDates: readonly string[];
	readonly table: TrendTableModel;
}
