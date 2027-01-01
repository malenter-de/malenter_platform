// Breadcrumb trail step shape shared by all portals using Trail.astro.

export interface TrailStep {
	label: string;
	labelLang?: string;
	printedLabel?: string;
	printedLabelLang?: string;
	ariaLabel?: string;
	href: string;
}
