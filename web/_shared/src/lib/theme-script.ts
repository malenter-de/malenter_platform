// Builds the inline <head> theme & disclosure-menu script rendered by ThemeScript.astro.
// Light is the default regardless of the device's colour scheme; dark is stored
// only when explicitly toggled. Open header <details> menus close on Escape
// (restoring focus to <summary> when focus was inside) and on outside click.
// When CSS ::details-content is unsupported, beforeprint/afterprint expand
// disclosure blocks containing tables or carrying [data-print-expand].

export const DEFAULT_MENU_SELECTORS = "details.phone-menu[open]";

/** Build the inline script source with the given open-menu CSS selector list and optional portal extension. */
export function buildThemeScript(menuSelectors: string = DEFAULT_MENU_SELECTORS, extraScript?: string): string {
	const selectorJson = JSON.stringify(menuSelectors);
	const core = `(() => {
	const STORAGE_KEY = "theme";
	const MENU_SELECTOR = ${selectorJson};
	const root = document.documentElement;
	const readStored = () => {
		try {
			return localStorage.getItem(STORAGE_KEY) === "dark" ? "dark" : "light";
		} catch {
			return "light";
		}
	};
	const syncButtons = (theme) => {
		const attr = theme === "dark" ? "labelLight" : "labelDark";
		for (const button of document.querySelectorAll(".theme-toggle")) {
			const nextLabel = button.dataset[attr];
			if (nextLabel) button.setAttribute("aria-label", nextLabel);
		}
	};
	root.dataset.theme = readStored();
	syncButtons(root.dataset.theme);
	document.addEventListener("DOMContentLoaded", () => {
		syncButtons(root.dataset.theme);
	});
	if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
		const supportsPrintDetailsCss = () => {
			try {
				return (
					typeof CSS !== "undefined" &&
					typeof CSS.supports === "function" &&
					CSS.supports("selector(::details-content)") &&
					CSS.supports("selector(:has(*))")
				);
			} catch {
				return false;
			}
		};
		let printOpenedDetails = [];
		window.addEventListener("beforeprint", () => {
			if (supportsPrintDetailsCss()) return;
			for (const details of document.querySelectorAll("main details:not([open])")) {
				if (details.hasAttribute("data-print-expand") || details.querySelector("table")) {
					details.open = true;
					printOpenedDetails.push(details);
				}
			}
		});
		window.addEventListener("afterprint", () => {
			for (const details of printOpenedDetails) {
				details.open = false;
			}
			printOpenedDetails = [];
		});
	}
	document.addEventListener("click", (event) => {
		const rawTarget = event.target;
		const element = rawTarget && rawTarget.nodeType === 3 ? rawTarget.parentElement : rawTarget;
		for (const menu of document.querySelectorAll(MENU_SELECTOR)) {
			if (!element || typeof element.closest !== "function" || element.closest("details") !== menu) {
				menu.open = false;
			}
		}
		if (!element || typeof element.closest !== "function") return;
		const moreLink = element.closest("[data-phone-menu-more]");
		if (moreLink) {
			const parentMenu = moreLink.closest("details.phone-menu");
			if (parentMenu) parentMenu.open = false;
			const footerNav = document.getElementById("footer-nav");
			if (footerNav && typeof footerNav.focus === "function") {
				footerNav.focus();
			}
			return;
		}
		if (!element.closest(".theme-toggle")) return;
		const next = root.dataset.theme === "dark" ? "light" : "dark";
		try {
			// Light is the default and needs no memory; only dark is stored.
			if (next === "light") {
				localStorage.removeItem(STORAGE_KEY);
			} else {
				localStorage.setItem(STORAGE_KEY, next);
			}
		} catch {}
		root.dataset.theme = next;
		syncButtons(next);
	});
	document.addEventListener("keydown", (event) => {
		if (event.key !== "Escape") return;
		for (const menu of document.querySelectorAll(MENU_SELECTOR)) {
			const hadFocus = typeof menu.contains === "function" && menu.contains(document.activeElement);
			menu.open = false;
			if (hadFocus && typeof menu.querySelector === "function") {
				const summary = menu.querySelector("summary");
				if (summary && typeof summary.focus === "function") summary.focus();
			}
		}
	});
})();`;
	return extraScript ? `${core}\n${extraScript}` : core;
}
