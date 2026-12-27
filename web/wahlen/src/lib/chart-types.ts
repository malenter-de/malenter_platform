// Pure TypeScript types for the LineChart geometry engine (chart-layout.ts).

export type MarkerShape =
	| "circle"
	| "square"
	| "diamond"
	| "triangle-up"
	| "hollow-circle"
	| "triangle-down"
	| "hollow-square"
	| "hollow-diamond";

export interface ChartPointInput {
	readonly election: string;
	readonly date: string;
	readonly value: number | null;
	readonly valueText: string;
	readonly joined: boolean;
	readonly breakReason: string | null;
}

export interface ChartSeriesInput {
	readonly id: string;
	readonly partyKey?: string;
	readonly label: string;
	readonly fullName?: string;
	readonly colourClass: string;
	readonly styleIndex?: number;
	/** Only true for the municipality reference line beside a place; all other lines are drawn solid. */
	readonly dashed?: boolean;
	readonly points: readonly ChartPointInput[];
}

export interface ChartYearTargetInput {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly ariaLabel: string;
}

export interface ChartLayoutOptions {
	readonly width: number;
	readonly height: number;
	readonly padLeft: number;
	readonly padRight: number;
	readonly padTop: number;
	readonly padBottom: number;
	readonly minLabelGap: number;
	readonly wrapExtraY?: number;
	readonly fitPadRight?: boolean;
	readonly endLabelCharWidth?: number;
	readonly yTickCharWidth?: number;
	readonly compactEndLabelGap?: boolean;
	readonly minPadRight?: number;
	readonly maxPadRight?: number;
	readonly minTickGap: number;
	readonly maxLabelChars?: number;
	readonly maxLabelSecondLineChars?: number;
	readonly wrapLabels?: boolean;
	readonly hideEndLabelValues?: boolean;
	readonly yScaleMode?: "percent" | "count";
	readonly formatYTick?: (value: number) => string;
	readonly yMaxFloor?: number;
	readonly forceYMax?: number;
	readonly timelineDates?: readonly string[];
	readonly yearTargets?: readonly ChartYearTargetInput[];
	readonly minHitWidth?: number;
	readonly styleOffset?: number;
	readonly canonicalBreaks?: readonly LayoutBreak[];
}

export interface LayoutPoint {
	readonly election: string;
	readonly date: string;
	readonly year: string;
	readonly x: number;
	readonly y: number;
	readonly value: number;
	readonly valueText: string;
	readonly joined: boolean;
	readonly breakReason: string | null;
}

export interface LayoutEndLabel {
	readonly name: string;
	readonly nameLines: readonly string[];
	readonly valueText: string;
	readonly yearSuffix: string | null;
	readonly yearOnNewLine: boolean;
	readonly anchorX: number;
	readonly anchorY: number;
	readonly swatchX: number;
	readonly labelX: number;
	readonly labelY: number;
	readonly needsLeader: boolean;
	readonly leaderPath: string;
}

export interface LayoutSeries {
	readonly id: string;
	readonly partyKey: string | null;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly styleIndex: number;
	readonly dashArray: string | null;
	readonly markerShape: MarkerShape;
	readonly segments: readonly string[];
	readonly points: readonly LayoutPoint[];
	readonly endLabel: LayoutEndLabel | null;
}

export interface LayoutBreak {
	readonly number: number;
	readonly x: number;
	readonly badgeX: number;
	readonly badgeRectX: number;
	readonly badgeRectY: number;
	readonly badgeTextY: number;
	readonly fromDate: string;
	readonly toDate: string;
	readonly fromYear: string;
	readonly toYear: string;
	readonly reason: string;
	readonly seriesLabels: readonly string[];
	readonly isShared: boolean;
}

export interface LayoutYearTarget {
	readonly key: string;
	readonly date: string;
	readonly year: string;
	readonly x: number;
	readonly hitX: number;
	readonly hitWidth: number;
	readonly ariaLabel: string;
}

export interface FoldedTableRow {
	readonly id: string;
	readonly label: string;
	readonly fullName: string;
	readonly colourClass: string;
	readonly cells: readonly { readonly shareText: string; readonly votesText: string }[];
}

export interface ChartLayout {
	readonly width: number;
	readonly height: number;
	readonly plotLeft: number;
	readonly plotRight: number;
	readonly plotTop: number;
	readonly plotBottom: number;
	readonly yTickLabelX: number;
	readonly xTickLabelY: number;
	readonly yUnitY: number;
	readonly yMax: number;
	readonly yTicks: readonly { readonly value: number; readonly y: number; readonly label: string }[];
	readonly xTicks: readonly { readonly date: string; readonly year: string; readonly x: number }[];
	readonly yearTargets: readonly LayoutYearTarget[];
	readonly series: readonly LayoutSeries[];
	readonly breaks: readonly LayoutBreak[];
}
