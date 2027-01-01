// Budget portal inline script snippet appended to ThemeScript in <head> so the
// reader's picture-view choice (ring vs. bars) applies before the first paint
// and stays in sync across back/forward cache restores while keeping one single
// executable inline <script> tag in <head>.

export const PICTURE_SCRIPT = `(() => {
	const PICTURE_KEY = "picture";
	const root = document.documentElement;
	const readStoredPicture = () => {
		try {
			return localStorage.getItem(PICTURE_KEY) === "bars" ? "bars" : "ring";
		} catch {
			return "ring";
		}
	};
	const syncPicture = (mode) => {
		if (mode === "bars") {
			root.dataset.picture = "bars";
		} else {
			delete root.dataset.picture;
		}
		for (const input of document.querySelectorAll('input[type="radio"][data-picture-choice]')) {
			input.checked = input.value === mode;
		}
	};
	syncPicture(readStoredPicture());
	document.addEventListener("DOMContentLoaded", () => {
		syncPicture(readStoredPicture());
	});
	if (typeof window !== "undefined" && typeof window.addEventListener === "function") {
		window.addEventListener("pageshow", () => syncPicture(readStoredPicture()));
	}
	document.addEventListener("change", (event) => {
		const target = event.target;
		if (
			!target ||
			typeof target.matches !== "function" ||
			!target.matches('input[type="radio"][data-picture-choice]')
		) {
			return;
		}
		const next = target.value === "bars" ? "bars" : "ring";
		try {
			// Ring is the default and needs no memory; only bars is stored.
			if (next === "ring") {
				localStorage.removeItem(PICTURE_KEY);
			} else {
				localStorage.setItem(PICTURE_KEY, next);
			}
		} catch {}
		syncPicture(next);
	});
})();`;
