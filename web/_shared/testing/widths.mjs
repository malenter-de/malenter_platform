// Standard responsive viewport widths shared across portal browser tests.

export const PHONE_WIDTHS = Object.freeze([320, 375]);
export const STANDARD_WIDTHS = Object.freeze([320, 375, 1280]);
export const BREAKPOINT_WIDTHS = Object.freeze([320, 375, 768, 1024, 1280]);

export const VIEWPORTS = Object.freeze({
	narrowPhone: Object.freeze({ width: 320, height: 568 }),
	phone: Object.freeze({ width: 375, height: 812 }),
	tablet: Object.freeze({ width: 768, height: 1024 }),
	laptop: Object.freeze({ width: 1024, height: 900 }),
	desktop: Object.freeze({ width: 1280, height: 900 }),
	wide: Object.freeze({ width: 1440, height: 900 }),
});
