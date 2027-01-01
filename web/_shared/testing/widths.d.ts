export interface ViewportSize {
	readonly width: number;
	readonly height: number;
}

export const PHONE_WIDTHS: readonly [320, 375];
export const STANDARD_WIDTHS: readonly [320, 375, 1280];
export const BREAKPOINT_WIDTHS: readonly [320, 375, 768, 1024, 1280];
export const VIEWPORTS: {
	readonly narrowPhone: ViewportSize;
	readonly phone: ViewportSize;
	readonly tablet: ViewportSize;
	readonly laptop: ViewportSize;
	readonly desktop: ViewportSize;
	readonly wide: ViewportSize;
};
