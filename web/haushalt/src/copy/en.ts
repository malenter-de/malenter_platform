// English interface text of the budget portal (British English).
// Must fill the exact shape of de.ts: a missing key fails the type check.

import type { Copy } from "./de.ts";

export const en: Copy = {
	portalName: "Open budget",
	ui: {
		skip: "Skip to content",
		mainNav: "Main navigation",
		languageNav: "Language",
		themeToggle: "Switch between light and dark view",
		themeToggleToDark: "Switch to dark view",
		themeToggleToLight: "Switch to light view",
	},
	nav: {
		home: "Home",
		data: "Data",
		method: "Method",
		glossary: "Glossary",
	},
	format: {
		billion: "billion",
		million: "million",
		thousand: "thousand",
	},
	meta: {
		homeTitle: "{portalName} – {municipality}",
		pageTitle: "{title} – {portalName} {municipality}",
		homeDescription:
			"{portalName} {municipality}: planned income, planned expenses ({totalExpenses}) and task areas for {planYear}.",
		dataDescription: "Open budget data for {municipality} – this page is under construction.",
		methodDescription: "Methodology behind the open budget of {municipality} – this page is under construction.",
		glossaryDescription: "Glossary for the open budget of {municipality} – this page is under construction.",
	},
	footer: {
		independence: "Independent project – this is not an official site of {municipality}.",
		germanDataNote:
			"Names of municipalities, budget units, row labels and official documents are shown in German as the official document prints them.",
		meta: "As of {releaseDate} (release {releaseLabel}) · Data licence: {licence}",
		imprint: "Legal notice (malenter.de)",
		privacy: "Privacy statement (malenter.de)",
	},
	home: {
		eyebrow: "Result plan {planYear} · planned",
		heading: "What is {municipality} planning to spend in {planYear}?",
		lead: "In the {planYear} budget year, {municipality} plans operating spending (planned expenses) of {amount}.",
		overviewHeading: "Result plan {planYear} at a glance (planned)",
		overviewExplainer: "Result plan: what running the municipality costs and brings in over a year.",
		plannedIncome: "Planned income ({planYear})",
		plannedExpenses: "Planned expenses ({planYear})",
		plannedResult: "Planned result ({planYear})",
		resultSurplus: "planned surplus",
		resultDeficit: "planned deficit",
		resultBalanced: "planned balanced",
		areasHeading: "Planned expenses by task area ({planYear})",
		areasExplainer: "Ranked by planned expenses in the {planYear} result plan.",
		sourceNote:
			"Note: The totals shown are the sum of the released partial plans (not the printed overall budget). Source: {documentTitle} – {sourceLink}.",
		sourceLink: "Official document at the publisher (leaves malenter.de)",
	},
	pages: {
		data: {
			heading: "Data",
			placeholder: "This page is under construction.",
		},
		method: {
			heading: "Method",
			placeholder: "This page is under construction.",
		},
		glossary: {
			heading: "Glossary",
			placeholder: "This page is under construction.",
		},
	},
};
