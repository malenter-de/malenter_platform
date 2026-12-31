// Single bundled client module for interactive YearsPicture and
// PlacesStripChart. The server draws every SVG, reading table, end label, and
// formatted number; this script only toggles checked, hidden, disabled, aria-*,
// tabindex, URL hash, CSS classes, and polite live-region announcements.
// Zero arithmetic, zero number formatting, zero fetches, zero dependencies.

import { classifyPointerMove, nearestDot } from "../lib/nearest-dot.ts";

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

function adjacentInput(
	inputs: readonly HTMLInputElement[],
	current: HTMLInputElement | undefined,
	direction: "prev" | "next",
): HTMLInputElement | null {
	if (!current) return null;
	let prev: HTMLInputElement | null = null;
	let returnNext = false;
	for (const input of inputs) {
		if (returnNext) return input;
		if (input === current) {
			if (direction === "prev") return prev;
			returnNext = true;
		}
		prev = input;
	}
	return null;
}

function findZoneInputAtClientX(zones: readonly HTMLElement[], clientX: number): HTMLInputElement | null {
	let firstInput: HTMLInputElement | null = null;
	let lastInput: HTMLInputElement | null = null;
	let firstLeft = 0;
	let lastRight = 0;
	for (const zone of zones) {
		const rect = zone.getBoundingClientRect();
		const input = zone.querySelector<HTMLInputElement>("input[type='radio']");
		if (!input) continue;
		if (firstInput === null) {
			firstInput = input;
			firstLeft = rect.left;
		}
		lastInput = input;
		lastRight = rect.right;
		if (clientX >= rect.left && clientX <= rect.right) {
			return input;
		}
	}
	if (firstInput && clientX < firstLeft) return firstInput;
	if (lastInput && clientX > lastRight) return lastInput;
	return null;
}

interface ParsedYearsHash {
	partyInput: HTMLInputElement | null;
	yearInput: HTMLInputElement | null;
	unknownYear: boolean;
	unmatchedPartyToken: string | null;
}

function parseYearsHash(
	rawHash: string,
	partyInputs: readonly HTMLInputElement[],
	yearInputs: readonly HTMLInputElement[],
	allToken: string,
): ParsedYearsHash {
	const cleaned = rawHash.replace(/^#/, "").trim().toLowerCase();
	if (!cleaned) return { partyInput: null, yearInput: null, unknownYear: false, unmatchedPartyToken: null };

	const resolveParty = (token: string): HTMLInputElement | null => {
		const normalized = token === "alle" || token === "all" ? allToken : token;
		return partyInputs.find((i) => (i.dataset.ypPartyKey ?? "").toLowerCase() === normalized) ?? null;
	};
	const resolveYear = (token: string): HTMLInputElement | null =>
		yearInputs.find((i) => (i.dataset.ypYearToken ?? "").toLowerCase() === token) ?? null;

	// 1. Exact party-only hash (e.g. `#cdu` when switching kinds)
	const exactParty = resolveParty(cleaned);
	if (exactParty) return { partyInput: exactParty, yearInput: null, unknownYear: false, unmatchedPartyToken: null };

	// 2. Exact year-only hash (e.g. `#1983`)
	const exactYear = resolveYear(cleaned);
	if (exactYear) return { partyInput: null, yearInput: exactYear, unknownYear: false, unmatchedPartyToken: null };

	// 3. Combined `<party>-<yearToken>` hash (handles hyphenated party keys like `die-linke-2025`)
	for (const yInput of yearInputs) {
		const yTok = (yInput.dataset.ypYearToken ?? "").toLowerCase();
		if (!yTok) continue;
		const suffix = `-${yTok}`;
		if (cleaned.endsWith(suffix)) {
			const pTok = cleaned.slice(0, cleaned.lastIndexOf(suffix));
			const pMatch = resolveParty(pTok);
			if (pMatch) return { partyInput: pMatch, yearInput: yInput, unknownYear: false, unmatchedPartyToken: null };
			if (pTok && pTok !== "alle" && pTok !== "all") {
				return { partyInput: null, yearInput: yInput, unknownYear: false, unmatchedPartyToken: pTok };
			}
		}
	}

	// 4. Known party with a year this kind lacks (e.g. `#cdu-1961`): keep the party, fall back to latest year.
	let longestParty: HTMLInputElement | null = null;
	let longestLen = 0;
	for (const pInput of partyInputs) {
		const pKey = (pInput.dataset.ypPartyKey ?? "").toLowerCase();
		if (!pKey || pKey === allToken.toLowerCase()) continue;
		const prefix = `${pKey}-`;
		if (cleaned.startsWith(prefix) && cleaned.length > prefix.length && pKey.length > longestLen) {
			longestParty = pInput;
			longestLen = pKey.length;
		}
	}
	if (longestParty) return { partyInput: longestParty, yearInput: null, unknownYear: true, unmatchedPartyToken: null };

	// 5. Unmatched token (e.g. party `#cdu` arriving on the Turnout page): preserve for onward kind links.
	const unmatched = cleaned !== "alle" && cleaned !== "all" ? cleaned : null;
	return { partyInput: null, yearInput: null, unknownYear: false, unmatchedPartyToken: unmatched };
}

function initYearsPicture(root: HTMLElement): void {
	const partyInputs = [...root.querySelectorAll<HTMLInputElement>("input.yp-p")];
	const yearInputs = [...root.querySelectorAll<HTMLInputElement>("input.yp-y")];
	const zones = [...root.querySelectorAll<HTMLElement>("[data-yp-zone]")];
	const canvas = root.querySelector<HTMLElement>("[data-yp-canvas]");
	const prevBtn = root.querySelector<HTMLButtonElement>("[data-yp-step='prev']");
	const nextBtn = root.querySelector<HTMLButtonElement>("[data-yp-step='next']");
	const liveEl = root.querySelector<HTMLElement>("[data-yp-live]");
	const syncHash = root.dataset.ypSyncHash === "true";
	const isTurnoutMode = root.dataset.yearsPicture === "turnout";
	const allToken = root.dataset.ypAllToken || "alle";
	const keepPartyLinks = syncHash ? [...document.querySelectorAll<HTMLAnchorElement>("[data-keep-party]")] : [];
	let carriedPartyToken = "";

	const announce = (text: string | undefined) => {
		if (!liveEl || !text) return;
		liveEl.textContent = "";
		requestAnimationFrame(() => {
			liveEl.textContent = text;
		});
	};

	const activeParty = () => partyInputs.find((i) => i.checked) ?? partyInputs[0];
	const activeYear = () => yearInputs.find((i) => i.checked) ?? yearInputs.at(-1);

	const syncButtonsAndLinks = (writeHash: boolean) => {
		const currentYear = activeYear();
		const currentParty = activeParty();
		const firstYear = yearInputs[0];
		const lastYear = yearInputs.at(-1);

		const prevWillDisable = !currentYear || currentYear === firstYear;
		const nextWillDisable = !currentYear || currentYear === lastYear;
		if (prevBtn && prevWillDisable && document.activeElement === prevBtn && nextBtn && !nextWillDisable) {
			nextBtn.focus();
		} else if (nextBtn && nextWillDisable && document.activeElement === nextBtn && prevBtn && !prevWillDisable) {
			prevBtn.focus();
		}
		if (prevBtn) prevBtn.disabled = prevWillDisable;
		if (nextBtn) nextBtn.disabled = nextWillDisable;

		if (syncHash && currentParty) {
			const pKey = currentParty.dataset.ypPartyKey ?? allToken;
			const yTok = currentYear?.dataset.ypYearToken ?? "";
			if (writeHash && yTok) {
				const nextHash = `#${pKey}-${yTok}`;
				if (location.hash !== nextHash) {
					history.replaceState(null, "", nextHash);
				}
			}
			const carry = isTurnoutMode ? carriedPartyToken : pKey === allToken ? carriedPartyToken : pKey;
			for (const link of keepPartyLinks) {
				link.hash = carry ? `#${carry}` : "";
			}
		}
	};

	prevBtn?.addEventListener("click", () => {
		const target = adjacentInput(yearInputs, activeYear(), "prev");
		if (!target) return;
		target.checked = true;
		syncButtonsAndLinks(true);
		announce(target.dataset.ypAnnounce);
	});

	nextBtn?.addEventListener("click", () => {
		const target = adjacentInput(yearInputs, activeYear(), "next");
		if (!target) return;
		target.checked = true;
		syncButtonsAndLinks(true);
		announce(target.dataset.ypAnnounce);
	});

	root.addEventListener("change", (ev) => {
		if (!isTurnoutMode && ev.target instanceof HTMLInputElement && ev.target.classList.contains("yp-p")) {
			carriedPartyToken = "";
		}
		syncButtonsAndLinks(true);
		if (ev.target instanceof HTMLInputElement) {
			announce(ev.target.dataset.ypAnnounce);
		}
	});

	for (const yInput of yearInputs) {
		yInput.addEventListener("keydown", (ev) => {
			if (ev.key !== "Home" && ev.key !== "End") return;
			ev.preventDefault();
			const target = ev.key === "Home" ? yearInputs[0] : yearInputs.at(-1);
			if (!target) return;
			target.checked = true;
			target.focus();
			syncButtonsAndLinks(true);
			announce(target.dataset.ypAnnounce);
		});
	}

	if (canvas && zones.length > 0) {
		let dragState: "idle" | "pending" | "active" = "idle";
		let startX = 0;
		let startY = 0;
		const pickAt = (clientX: number) => {
			const target = findZoneInputAtClientX(zones, clientX);
			if (target && !target.checked) {
				target.checked = true;
				syncButtonsAndLinks(true);
				announce(target.dataset.ypAnnounce);
			}
		};

		canvas.addEventListener("pointerdown", (ev) => {
			if (ev.button !== 0 && ev.pointerType === "mouse") return;
			startX = ev.clientX;
			startY = ev.clientY;
			if (ev.pointerType === "touch") {
				dragState = "pending";
				return;
			}
			dragState = "active";
			pickAt(ev.clientX);
		});
		canvas.addEventListener("pointermove", (ev) => {
			if (dragState === "idle") return;
			if (dragState === "pending") {
				const dir = classifyPointerMove(startX, startY, ev.clientX, ev.clientY);
				if (dir === "vertical") {
					dragState = "idle";
					return;
				}
				if (dir === "horizontal") {
					dragState = "active";
					pickAt(ev.clientX);
				}
				return;
			}
			pickAt(ev.clientX);
		});
		const stopDrag = (ev: PointerEvent) => {
			if (dragState === "pending") {
				pickAt(ev.clientX);
			}
			dragState = "idle";
		};
		addEventListener("pointerup", stopDrag);
		addEventListener("pointercancel", () => {
			dragState = "idle";
		});
	}

	if (syncHash) {
		const applyHash = () => {
			const parsed = parseYearsHash(location.hash, partyInputs, yearInputs, allToken);
			if (parsed.partyInput) {
				parsed.partyInput.checked = true;
				carriedPartyToken = "";
			} else if (parsed.unmatchedPartyToken) {
				carriedPartyToken = parsed.unmatchedPartyToken;
			} else if (!location.hash) {
				carriedPartyToken = "";
			}
			if (parsed.yearInput) {
				parsed.yearInput.checked = true;
			} else if (parsed.unknownYear) {
				const latest = yearInputs.at(-1);
				if (latest) latest.checked = true;
			}
			syncButtonsAndLinks(false);
		};
		applyHash();
		addEventListener("hashchange", applyHash);
	} else {
		syncButtonsAndLinks(false);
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

	const keepTabStop = (dot: SVGGElement) => {
		for (const other of dot.closest("svg")?.querySelectorAll("[data-strip-dot]") ?? []) {
			other.setAttribute("tabindex", other === dot ? "0" : "-1");
		}
	};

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

function initKeepPartyLinksOnly(): void {
	const links = [...document.querySelectorAll<HTMLAnchorElement>("[data-keep-party]")];
	if (links.length === 0) return;
	const sync = () => {
		const cleaned = location.hash.replace(/^#/, "").trim().toLowerCase();
		let token = "";
		if (cleaned && cleaned !== "alle" && cleaned !== "all" && !/^\d{4}$/.test(cleaned)) {
			const m = cleaned.match(/^(.+?)-\d{4}$/);
			const candidate = m ? m[1] : cleaned;
			if (candidate && candidate !== "alle" && candidate !== "all") token = candidate;
		}
		for (const link of links) {
			link.hash = token ? `#${token}` : "";
		}
	};
	sync();
	addEventListener("hashchange", sync);
}

const pictures = [...document.querySelectorAll<HTMLElement>("[data-years-picture]")];
for (const picture of pictures) {
	initYearsPicture(picture);
}
if (!pictures.some((p) => p.dataset.ypSyncHash === "true")) {
	initKeepPartyLinksOnly();
}

for (const strip of document.querySelectorAll<HTMLElement>("[data-places-strip]")) {
	initPlacesStrip(strip);
}
