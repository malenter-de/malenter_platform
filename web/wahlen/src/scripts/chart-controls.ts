// Single bundled client module for interactive TrendPanels, LineChart, and
// PlacesStripChart. The server draws every SVG, caption, readout, and formatted
// number; this script only toggles hidden, disabled, aria-*, tabindex, inert,
// open (extra-party fold), CSS classes, and polite live-region announcements
// from server-rendered data-announce* attributes. Zero arithmetic, zero number
// formatting, zero fetches, zero dependencies.

import { nearestDot } from "../lib/nearest-dot.ts";

function adjacentKey(keys: readonly string[], current: string, direction: "prev" | "next"): string | null {
	let prev: string | null = null;
	let returnNext = false;
	for (const key of keys) {
		if (returnNext) return key;
		if (key === current) {
			if (direction === "prev") return prev;
			returnNext = true;
		}
		prev = key;
	}
	return null;
}

function initChartScope(scope: HTMLElement): void {
	const liveEl = scope.querySelector<HTMLElement>("[data-chart-live]");
	const readoutPanels = [...scope.querySelectorAll<HTMLElement>("[data-chart-readout]")];
	const firstSvgTargets = [
		...scope.querySelectorAll<SVGGElement>("[data-chart-unit-panel='share'] .chart-svg-wide [data-chart-year-target]"),
	];
	const fallbackTargets = [...scope.querySelectorAll<SVGGElement>(".chart-svg-wide [data-chart-year-target]")];
	const targetSource = firstSvgTargets.length > 0 ? firstSvgTargets : fallbackTargets;
	const yearKeys = targetSource.map((el) => el.dataset.chartYearTarget ?? "").filter((k) => k.length > 0);
	const dateByKey = new Map<string, string>(
		targetSource.map((el) => [el.dataset.chartYearTarget ?? "", el.dataset.chartYearDate ?? ""]),
	);

	let activeYear =
		readoutPanels.find((p) => p.classList.contains("is-active"))?.dataset.chartReadout ?? yearKeys.at(-1) ?? "";
	let committedYear = activeYear;
	let activeParty: string | null = null;
	let lineUnit: "share" | "votes" = "share";

	const announce = (text: string | undefined) => {
		if (!liveEl || !text) return;
		liveEl.textContent = "";
		requestAnimationFrame(() => {
			liveEl.textContent = text;
		});
	};

	const selectYear = (key: string, shouldAnnounce: boolean, focusInSvg?: Element | null, commit = true) => {
		if (!key || !yearKeys.includes(key)) return;
		activeYear = key;
		if (commit) committedYear = key;
		const activeDate = dateByKey.get(key) ?? "";

		for (const el of scope.querySelectorAll<SVGElement>("[data-chart-cursor]")) {
			el.classList.toggle("is-selected-year", el.dataset.chartCursor === key);
		}
		for (const el of scope.querySelectorAll<SVGElement>("[data-chart-pt-key]")) {
			el.classList.toggle("is-selected-year", el.dataset.chartPtKey === key);
		}
		for (const el of scope.querySelectorAll<SVGElement>("[data-chart-xtick]")) {
			el.classList.toggle("is-selected-year", Boolean(activeDate && el.dataset.chartXtick === activeDate));
		}
		for (const el of scope.querySelectorAll<SVGElement>("[data-chart-year-target]")) {
			const isMatch = el.dataset.chartYearTarget === key;
			el.classList.toggle("is-selected-year", isMatch);
			el.setAttribute("aria-pressed", isMatch ? "true" : "false");
			el.setAttribute("tabindex", isMatch ? "0" : "-1");
			if (isMatch && focusInSvg?.contains(el)) {
				el.focus();
			}
		}

		let activePanel: HTMLElement | null = null;
		for (const panel of readoutPanels) {
			const isMatch = panel.dataset.chartReadout === key;
			panel.classList.toggle("is-active", isMatch);
			if (isMatch) {
				panel.removeAttribute("aria-hidden");
				panel.inert = false;
				activePanel = panel;
			} else {
				panel.setAttribute("aria-hidden", "true");
				panel.inert = true;
			}
		}

		const prevBtn = scope.querySelector<HTMLButtonElement>("[data-chart-step='prev']");
		const nextBtn = scope.querySelector<HTMLButtonElement>("[data-chart-step='next']");
		const prevWillDisable = key === yearKeys[0];
		const nextWillDisable = key === yearKeys.at(-1);
		if (prevBtn && prevWillDisable && document.activeElement === prevBtn && nextBtn && !nextWillDisable) {
			nextBtn.focus();
		} else if (nextBtn && nextWillDisable && document.activeElement === nextBtn && prevBtn && !prevWillDisable) {
			prevBtn.focus();
		}
		if (prevBtn) prevBtn.disabled = prevWillDisable;
		if (nextBtn) nextBtn.disabled = nextWillDisable;

		if (shouldAnnounce && activePanel) {
			announce(lineUnit === "votes" ? activePanel.dataset.announceVotes : activePanel.dataset.announceShare);
		}
	};

	const setParty = (partyKey: string | null, announceText?: string) => {
		activeParty = partyKey;

		for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-chart-party-btn]")) {
			btn.setAttribute("aria-pressed", btn.dataset.chartPartyBtn === partyKey ? "true" : "false");
		}
		for (const el of scope.querySelectorAll<Element>("[data-series-party], [data-readout-party], [data-gl-party]")) {
			const htmlEl = el as HTMLElement | SVGElement;
			const own = htmlEl.dataset.seriesParty ?? htmlEl.dataset.readoutParty ?? htmlEl.dataset.glParty ?? "";
			const dimmed = Boolean(partyKey && own !== partyKey);
			const highlighted = Boolean(partyKey && own === partyKey);
			htmlEl.classList.toggle("is-dimmed", dimmed);
			htmlEl.classList.toggle("is-highlighted", highlighted);
			if (highlighted) {
				const extraFold = htmlEl.closest<HTMLDetailsElement>("details[data-narrow-extra-series]");
				if (extraFold) extraFold.open = true;
			}
		}
		announce(announceText);
	};

	const setLineUnit = (unit: "share" | "votes", announceText?: string) => {
		lineUnit = unit;
		for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-chart-unit-btn]")) {
			btn.setAttribute("aria-pressed", btn.dataset.chartUnitBtn === unit ? "true" : "false");
		}
		for (const panel of scope.querySelectorAll<HTMLElement>("[data-chart-unit-panel]")) {
			panel.hidden = panel.dataset.chartUnitPanel !== unit;
		}
		for (const el of scope.querySelectorAll<HTMLElement>("[data-chart-unit-el]")) {
			el.hidden = el.dataset.chartUnitEl !== unit;
		}
		announce(announceText);
	};

	for (const svg of scope.querySelectorAll<SVGSVGElement>("svg.line-chart-svg")) {
		svg.addEventListener("pointerleave", (ev) => {
			if (ev.pointerType === "mouse" && activeYear !== committedYear) {
				selectYear(committedYear, false, null, false);
			}
		});
	}

	for (const target of scope.querySelectorAll<SVGGElement>("[data-chart-year-target]")) {
		const key = target.dataset.chartYearTarget ?? "";
		target.addEventListener("pointerenter", (ev) => {
			if (ev.pointerType === "mouse" && key !== activeYear) {
				selectYear(key, false, null, false);
			}
		});
		target.addEventListener("click", () => {
			selectYear(key, true, null, true);
		});
		target.addEventListener("keydown", (ev) => {
			const svg = target.closest("svg");
			if (ev.key === "ArrowLeft") {
				ev.preventDefault();
				const nextKey = adjacentKey(yearKeys, activeYear, "prev");
				if (nextKey) selectYear(nextKey, true, svg);
			} else if (ev.key === "ArrowRight") {
				ev.preventDefault();
				const nextKey = adjacentKey(yearKeys, activeYear, "next");
				if (nextKey) selectYear(nextKey, true, svg);
			} else if (ev.key === "Home") {
				ev.preventDefault();
				if (yearKeys[0]) selectYear(yearKeys[0], true, svg);
			} else if (ev.key === "End") {
				ev.preventDefault();
				const last = yearKeys.at(-1);
				if (last) selectYear(last, true, svg);
			} else if (ev.key === "Enter" || ev.key === " ") {
				ev.preventDefault();
				selectYear(key, true);
			}
		});
	}

	for (const stepBtn of scope.querySelectorAll<HTMLButtonElement>("[data-chart-step]")) {
		const dir = stepBtn.dataset.chartStep === "prev" ? "prev" : "next";
		stepBtn.addEventListener("click", () => {
			const targetKey = adjacentKey(yearKeys, activeYear, dir);
			if (targetKey) selectYear(targetKey, true);
		});
	}

	const chipsWrap = scope.querySelector<HTMLElement>("[data-chart-party-chips]");
	for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-chart-party-btn]")) {
		const key = btn.dataset.chartPartyBtn ?? "";
		btn.addEventListener("click", () => {
			if (activeParty === key) setParty(null, chipsWrap?.dataset.announceClear);
			else setParty(key, btn.dataset.announceSelect);
		});
	}

	for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-chart-unit-btn]")) {
		const unit = btn.dataset.chartUnitBtn === "votes" ? "votes" : "share";
		btn.addEventListener("click", () => setLineUnit(unit, btn.dataset.announce));
	}
}

function initTrendScope(scope: HTMLElement): void {
	const liveEl = scope.querySelector<HTMLElement>("[data-trend-live]");
	const select = scope.querySelector<HTMLSelectElement>("[data-trend-select]");
	const stepper = scope.querySelector<HTMLElement>("[data-trend-stepper]");
	const prevBtn = scope.querySelector<HTMLButtonElement>("[data-trend-step='prev']");
	const nextBtn = scope.querySelector<HTMLButtonElement>("[data-trend-step='next']");
	const optionEls = select ? [...select.options] : [];
	const yearKeys = optionEls.map((opt) => opt.value);

	let activeView: "share" | "change" | "all" = "share";
	let activeYear = select?.value || yearKeys.at(-1) || "";
	let focusedParty: string | null = null;

	const announce = (text: string | undefined) => {
		if (!liveEl || !text) return;
		liveEl.textContent = "";
		requestAnimationFrame(() => {
			liveEl.textContent = text;
		});
	};

	const setView = (view: "share" | "change" | "all", announceText?: string) => {
		activeView = view;
		for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-trend-view-btn]")) {
			btn.setAttribute("aria-pressed", btn.dataset.trendViewBtn === view ? "true" : "false");
		}
		for (const panel of scope.querySelectorAll<HTMLElement>("[data-trend-view]")) {
			panel.hidden = panel.dataset.trendView !== view;
		}
		if (stepper) stepper.hidden = view === "all";
		announce(announceText);
	};

	const setYear = (key: string, shouldAnnounce: boolean) => {
		if (!key || !yearKeys.includes(key)) return;
		activeYear = key;
		if (select && select.value !== key) select.value = key;

		for (const el of scope.querySelectorAll<HTMLElement>("[data-trend-year]")) {
			el.hidden = el.dataset.trendYear !== key;
		}
		for (const el of scope.querySelectorAll<SVGElement>("[data-trend-svg-year]")) {
			el.classList.toggle("is-selected-year", el.dataset.trendSvgYear === key);
		}
		for (const el of scope.querySelectorAll<HTMLElement>("[data-trend-bar-year]")) {
			el.classList.toggle("is-selected-year", el.dataset.trendBarYear === key);
		}

		const prevWillDisable = key === yearKeys[0];
		const nextWillDisable = key === yearKeys.at(-1);
		if (prevBtn && prevWillDisable && document.activeElement === prevBtn && nextBtn && !nextWillDisable) {
			nextBtn.focus();
		} else if (nextBtn && nextWillDisable && document.activeElement === nextBtn && prevBtn && !prevWillDisable) {
			prevBtn.focus();
		}
		if (prevBtn) prevBtn.disabled = prevWillDisable;
		if (nextBtn) nextBtn.disabled = nextWillDisable;

		if (shouldAnnounce) {
			const opt = optionEls.find((o) => o.value === key);
			announce(activeView === "change" ? opt?.dataset.announceChange : opt?.dataset.announceShare);
		}
	};

	const setFocusParty = (partyKey: string | null, announceText?: string) => {
		focusedParty = partyKey;
		for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-trend-focus-btn]")) {
			btn.setAttribute("aria-pressed", btn.dataset.trendFocusBtn === partyKey ? "true" : "false");
		}
		for (const el of scope.querySelectorAll<SVGElement>("[data-trend-all-in-one] [data-series-party]")) {
			const own = el.dataset.seriesParty ?? "";
			el.classList.toggle("is-dimmed", Boolean(partyKey && own !== partyKey));
			el.classList.toggle("is-highlighted", Boolean(partyKey && own === partyKey));
		}
		announce(announceText);
	};

	for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-trend-view-btn]")) {
		const raw = btn.dataset.trendViewBtn;
		const view = raw === "change" || raw === "all" ? raw : "share";
		btn.addEventListener("click", () => setView(view, btn.dataset.announce));
	}

	prevBtn?.addEventListener("click", () => {
		const targetKey = adjacentKey(yearKeys, activeYear, "prev");
		if (targetKey) setYear(targetKey, true);
	});
	nextBtn?.addEventListener("click", () => {
		const targetKey = adjacentKey(yearKeys, activeYear, "next");
		if (targetKey) setYear(targetKey, true);
	});
	select?.addEventListener("change", () => setYear(select.value, true));

	const focusWrap = scope.querySelector<HTMLElement>("[data-trend-focus-chips]");
	for (const btn of scope.querySelectorAll<HTMLButtonElement>("[data-trend-focus-btn]")) {
		const key = btn.dataset.trendFocusBtn ?? "";
		btn.addEventListener("click", () => {
			if (focusedParty === key) setFocusParty(null, focusWrap?.dataset.announceClear);
			else setFocusParty(key, btn.dataset.announceSelect);
		});
	}
}

function initPlacesStrip(root: HTMLElement): void {
	const select = root.querySelector<HTMLSelectElement>("[data-strip-select]");
	const liveEl = root.querySelector<HTMLElement>("[data-strip-live]");
	const summaries = [...root.querySelectorAll<HTMLElement>("[data-strip-summary]")];
	const placeSlugs = summaries.map((el) => el.dataset.stripSummary ?? "").filter((s) => s.length > 0);
	let activeSlug = "";

	const announce = (text: string | undefined) => {
		if (!liveEl || !text) return;
		liveEl.textContent = "";
		requestAnimationFrame(() => {
			liveEl.textContent = text;
		});
	};

	const selectPlace = (slug: string, shouldAnnounce: boolean, focusInSvg?: Element | null, preferredRowId?: string) => {
		const nextSlug = slug && placeSlugs.includes(slug) ? slug : "";
		activeSlug = nextSlug;
		if (select && select.value !== nextSlug) select.value = nextSlug;

		for (const overlay of root.querySelectorAll<SVGElement>("[data-strip-overlay]")) {
			const isMatch = Boolean(nextSlug && overlay.dataset.stripOverlay === nextSlug);
			overlay.classList.toggle("is-selected", isMatch);
		}

		let activeSummary: HTMLElement | null = null;
		for (const summary of summaries) {
			const isMatch = Boolean(nextSlug && summary.dataset.stripSummary === nextSlug);
			summary.hidden = !isMatch;
			if (isMatch) activeSummary = summary;
		}

		for (const valEl of root.querySelectorAll<HTMLElement>("[data-strip-row-val]")) {
			valEl.hidden = !nextSlug || valEl.dataset.stripRowVal !== nextSlug;
		}

		const tabTargetSlug = nextSlug || placeSlugs[0] || "";
		for (const svg of root.querySelectorAll<SVGSVGElement>("svg.strip-svg")) {
			const dots = [...svg.querySelectorAll<SVGGElement>("[data-strip-dot]")];
			const preferredMatch = preferredRowId
				? dots.find((d) => d.dataset.stripRow === preferredRowId && d.dataset.stripDot === tabTargetSlug)
				: undefined;
			const tabDot = preferredMatch ?? dots.find((d) => d.dataset.stripDot === tabTargetSlug) ?? dots[0];
			for (const dot of dots) {
				const isMatch = Boolean(nextSlug && dot.dataset.stripDot === nextSlug);
				dot.setAttribute("aria-pressed", isMatch ? "true" : "false");
				dot.setAttribute("tabindex", dot === tabDot ? "0" : "-1");
			}
			if (tabDot && focusInSvg === svg) tabDot.focus();
		}

		if (shouldAnnounce) {
			announce(activeSummary ? activeSummary.dataset.announce : root.dataset.announceClear);
		}
	};

	select?.addEventListener("change", () => {
		selectPlace(select.value, true);
	});

	// Clearing the choice must not move the keyboard to another place's dot.
	const keepTabStop = (dot: SVGGElement) => {
		for (const other of dot.closest("svg")?.querySelectorAll("[data-strip-dot]") ?? []) {
			other.setAttribute("tabindex", other === dot ? "0" : "-1");
		}
	};

	// The dots of a row lie closer together than a finger is wide, so no dot has an
	// area of its own: a tap chooses the nearest one within 24 px.
	for (const svg of root.querySelectorAll<SVGSVGElement>("svg.strip-svg")) {
		svg.classList.add("is-live");
		svg.addEventListener("click", (ev) => {
			const direct = ev.detail === 0 && ev.target instanceof Element ? ev.target.closest("[data-strip-dot]") : null;
			const dot = direct instanceof SVGGElement ? direct : nearestDot(svg, ev.clientX, ev.clientY);
			if (!dot) return;
			const slug = dot.dataset.stripDot ?? "";
			selectPlace(activeSlug === slug ? "" : slug, true, null, dot.dataset.stripRow);
		});
	}

	for (const dot of root.querySelectorAll<SVGGElement>("[data-strip-dot]")) {
		const slug = dot.dataset.stripDot ?? "";
		const rowId = dot.dataset.stripRow;
		dot.addEventListener("keydown", (ev) => {
			const svg = dot.closest("svg");
			if (ev.key === "ArrowLeft" || ev.key === "ArrowUp") {
				ev.preventDefault();
				const prev = adjacentKey(placeSlugs, activeSlug || slug, "prev") ?? placeSlugs.at(-1) ?? "";
				if (prev) selectPlace(prev, true, svg, rowId);
			} else if (ev.key === "ArrowRight" || ev.key === "ArrowDown") {
				ev.preventDefault();
				const next = adjacentKey(placeSlugs, activeSlug || slug, "next") ?? placeSlugs[0] ?? "";
				if (next) selectPlace(next, true, svg, rowId);
			} else if (ev.key === "Home") {
				ev.preventDefault();
				if (placeSlugs[0]) selectPlace(placeSlugs[0], true, svg, rowId);
			} else if (ev.key === "End") {
				ev.preventDefault();
				const last = placeSlugs.at(-1);
				if (last) selectPlace(last, true, svg, rowId);
			} else if (ev.key === "Escape") {
				ev.preventDefault();
				selectPlace("", true, null, rowId);
				keepTabStop(dot);
			} else if (ev.key === "Enter" || ev.key === " ") {
				ev.preventDefault();
				selectPlace(activeSlug === slug ? "" : slug, true, null, rowId);
				keepTabStop(dot);
			}
		});
	}
}

for (const scope of document.querySelectorAll<HTMLElement>("[data-trend-scope]")) {
	initTrendScope(scope);
}

for (const scope of document.querySelectorAll<HTMLElement>("[data-chart-scope]")) {
	initChartScope(scope);
}

for (const strip of document.querySelectorAll<HTMLElement>("[data-places-strip]")) {
	initPlacesStrip(strip);
}
