// Single bundled client module for interactive YearsPicture, PlacesByParty,
// and PartyRows other-place comparison. The server draws every SVG, bar,
// reading table, end label, and formatted number; this script only toggles
// checked, selected, disabled, URL hash, and polite live-region announcements.
// Zero arithmetic, zero number formatting, zero fetches, zero dependencies.

import { classifyPointerMove } from "../lib/touch-drag.ts";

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

function announceLive(liveEl: HTMLElement | null, text: string | undefined): void {
	if (!liveEl || !text) return;
	liveEl.textContent = "";
	requestAnimationFrame(() => {
		liveEl.textContent = text;
	});
}

function replaceUrlHash(nextHash: string): void {
	if (nextHash) {
		const withHash = nextHash.startsWith("#") ? nextHash : `#${nextHash}`;
		if (location.hash !== withHash) {
			history.replaceState(null, "", withHash);
		}
	} else if (location.hash) {
		history.replaceState(null, "", `${location.pathname}${location.search}`);
	}
}

/** A jump within the page (`#main`, `#quelle`) names a part of it, no party and no place. */
function isPageAnchor(): boolean {
	return location.hash.length > 1 && document.getElementById(location.hash.slice(1)) !== null;
}

/** The party of a hash this page cannot show itself, to hand on: without year and without place. */
function carriedParty(): string {
	const cleaned = location.hash.slice(1).trim().toLowerCase();
	const token = cleaned.match(/^(.+?)-\d{4}(?:-.+)?$/)?.[1] ?? cleaned;
	return token === "alle" || token === "all" || /^\d{4}$/.test(token) ? "" : token;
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

interface OtherPlaceController {
	readonly slugs: readonly string[];
	getActiveSlug(): string;
	applySlug(slug: string | null): void;
}

interface YearsHashController {
	getHashBase(): string;
	getCarryParty(): string;
	applyYearsHash(rawYearsHash: string): void;
	canParsePrefix(prefix: string): boolean;
	isExactPartyOrYear(token: string): boolean;
}

function splitPlaceSuffix(
	rawHash: string,
	other: OtherPlaceController | null,
	years: YearsHashController | null,
): { otherSlug: string | null; yearsHash: string } {
	const cleaned = rawHash.replace(/^#/, "").trim().toLowerCase();
	if (!cleaned || !other || other.slugs.length === 0) {
		return { otherSlug: null, yearsHash: cleaned };
	}

	// 1. `<yearsPart>-<otherPlaceSlug>`: a part this picture knows wins, then the longer slug. A part it does
	//    not know is a party of another kind of election; the place counts all the same.
	let best: { otherSlug: string; yearsHash: string; known: boolean } | null = null;
	for (const slug of years?.isExactPartyOrYear(cleaned) ? [] : other.slugs) {
		const suffix = `-${slug}`;
		if (!cleaned.endsWith(suffix)) continue;
		const prefix = cleaned.slice(0, cleaned.lastIndexOf(suffix));
		if (!prefix) continue;
		const known = !years || years.canParsePrefix(prefix);
		if (!best || (known && !best.known) || (known === best.known && slug.length > best.otherSlug.length)) {
			best = { otherSlug: slug, yearsHash: prefix, known };
		}
	}
	if (best) return best;

	// 2. Exact `<otherPlaceSlug>` hash (when not colliding with an exact party or year token).
	const exactSlug = other.slugs.find((s) => s === cleaned) ?? null;
	if (exactSlug && !years?.isExactPartyOrYear(cleaned)) {
		return { otherSlug: exactSlug, yearsHash: "" };
	}

	return { otherSlug: null, yearsHash: cleaned };
}

function initOtherPlaceComparison(root: HTMLElement, onStateChange: () => void): OtherPlaceController | null {
	const select = root.querySelector<HTMLSelectElement>("[data-other-place-select]");
	if (!select) return null;
	const radios = [...root.querySelectorAll<HTMLInputElement>("[data-cmp-radio]")];
	const otherRadio = root.querySelector<HTMLInputElement>("[data-cmp-kind='other_place']");
	const liveEl = root.querySelector<HTMLElement>("[data-pr-live]");
	const options = [...select.options];
	const slugs = options.map((o) => o.value.toLowerCase()).filter((v) => v.length > 0);
	if (slugs.length === 0) return null;

	const selectedAnnounce = () => select.selectedOptions[0]?.dataset.otherAnnounce;

	const getActiveSlug = () => {
		if (otherRadio && !otherRadio.checked) return "";
		return select.value.toLowerCase();
	};

	const setSelectedSlug = (slug: string) => {
		const match = options.find((o) => o.value.toLowerCase() === slug);
		if (!match) return false;
		select.value = match.value;
		for (const opt of options) {
			opt.selected = opt === match;
		}
		return true;
	};

	const applySlug = (slug: string | null) => {
		if (slug && setSelectedSlug(slug)) {
			if (otherRadio) otherRadio.checked = true;
		} else if (!slug && otherRadio?.checked && radios[0] && radios[0] !== otherRadio) {
			radios[0].checked = true;
		}
	};

	select.addEventListener("change", () => {
		for (const opt of options) {
			opt.selected = opt.value === select.value;
		}
		if (otherRadio && !otherRadio.checked) {
			otherRadio.checked = true;
		}
		onStateChange();
		announceLive(liveEl, selectedAnnounce());
	});

	for (const radio of radios) {
		radio.addEventListener("change", () => {
			onStateChange();
			if (radio === otherRadio && otherRadio.checked) {
				announceLive(liveEl, selectedAnnounce());
			}
		});
	}

	return { slugs, getActiveSlug, applySlug };
}

function initYearsPicture(root: HTMLElement, onHashWrite: () => void): YearsHashController | null {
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
	let carriedPartyToken = "";

	const activeParty = () => partyInputs.find((i) => i.checked) ?? partyInputs[0];
	const activeYear = () => yearInputs.find((i) => i.checked) ?? yearInputs.at(-1);

	const getHashBase = () => {
		const currentParty = activeParty();
		const currentYear = activeYear();
		const pKey = currentParty?.dataset.ypPartyKey ?? allToken;
		const yTok = currentYear?.dataset.ypYearToken ?? "";
		return yTok ? `${pKey}-${yTok}` : "";
	};

	const getCarryParty = () => {
		const pKey = activeParty()?.dataset.ypPartyKey ?? allToken;
		return isTurnoutMode ? carriedPartyToken : pKey === allToken ? carriedPartyToken : pKey;
	};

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

		if (syncHash && currentParty && writeHash) {
			onHashWrite();
		}
	};

	prevBtn?.addEventListener("click", () => {
		const target = adjacentInput(yearInputs, activeYear(), "prev");
		if (!target) return;
		target.checked = true;
		syncButtonsAndLinks(true);
		announceLive(liveEl, target.dataset.ypAnnounce);
	});

	nextBtn?.addEventListener("click", () => {
		const target = adjacentInput(yearInputs, activeYear(), "next");
		if (!target) return;
		target.checked = true;
		syncButtonsAndLinks(true);
		announceLive(liveEl, target.dataset.ypAnnounce);
	});

	root.addEventListener("change", (ev) => {
		if (!isTurnoutMode && ev.target instanceof HTMLInputElement && ev.target.classList.contains("yp-p")) {
			carriedPartyToken = "";
		}
		syncButtonsAndLinks(true);
		if (ev.target instanceof HTMLInputElement) {
			announceLive(liveEl, ev.target.dataset.ypAnnounce);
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
			announceLive(liveEl, target.dataset.ypAnnounce);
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
				announceLive(liveEl, target.dataset.ypAnnounce);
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

	if (!syncHash) {
		syncButtonsAndLinks(false);
		return null;
	}

	const applyYearsHash = (rawYearsHash: string) => {
		const parsed = parseYearsHash(rawYearsHash, partyInputs, yearInputs, allToken);
		if (parsed.partyInput) {
			parsed.partyInput.checked = true;
			carriedPartyToken = "";
		} else if (parsed.unmatchedPartyToken) {
			carriedPartyToken = parsed.unmatchedPartyToken;
		} else if (!rawYearsHash) {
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

	const canParsePrefix = (prefix: string) => {
		const parsed = parseYearsHash(prefix, partyInputs, yearInputs, allToken);
		return Boolean(parsed.partyInput || parsed.yearInput);
	};

	const isExactPartyOrYear = (token: string) => {
		const norm = token === "alle" || token === "all" ? allToken : token;
		return (
			partyInputs.some((i) => (i.dataset.ypPartyKey ?? "").toLowerCase() === norm) ||
			yearInputs.some((i) => (i.dataset.ypYearToken ?? "").toLowerCase() === token)
		);
	};

	return { getHashBase, getCarryParty, applyYearsHash, canParsePrefix, isExactPartyOrYear };
}

function initPlacesByParty(root: HTMLElement): void {
	const radios = [...root.querySelectorAll<HTMLInputElement>("[data-pbp-radio]")];
	if (radios.length === 0) return;
	const liveEl = root.querySelector<HTMLElement>("[data-pbp-live]");
	const keepPartyLinks = [...document.querySelectorAll<HTMLAnchorElement>("[data-keep-party]")];
	const origYearByLink = new Map<HTMLAnchorElement, string>();
	for (const link of keepPartyLinks) {
		const m = link.hash.match(/^#(?:alle|all)-(\d{4}(?:-r\d+)?)$/i);
		if (m) origYearByLink.set(link, m[1]);
	}

	const matchPartyRadio = (rawHash: string): HTMLInputElement | null => {
		const cleaned = rawHash.replace(/^#/, "").trim().toLowerCase();
		if (!cleaned) return null;
		const exact = radios.find((r) => (r.dataset.pbpPartyKey ?? "").toLowerCase() === cleaned);
		if (exact) return exact;
		// Also accept `#<party>-<year>` links carried from a history page.
		const yearMatch = cleaned.match(/^(.+?)-\d{4}(?:-r\d+)?$/);
		if (yearMatch) {
			const prefix = yearMatch[1];
			return radios.find((r) => (r.dataset.pbpPartyKey ?? "").toLowerCase() === prefix) ?? null;
		}
		return null;
	};

	const syncKeepLinks = (partyKey: string) => {
		for (const link of keepPartyLinks) {
			const origYear = origYearByLink.get(link);
			if (partyKey) {
				link.hash = origYear ? `#${partyKey}-${origYear}` : `#${partyKey}`;
			} else {
				link.hash = origYear ? `#alle-${origYear}` : "";
			}
		}
	};

	const applyHash = () => {
		const matched = matchPartyRadio(location.hash);
		if (matched) {
			matched.checked = true;
			syncKeepLinks(matched.dataset.pbpPartyKey ?? "");
		} else if (!isPageAnchor() && carriedParty()) {
			syncKeepLinks(carriedParty());
		}
	};

	for (const radio of radios) {
		radio.addEventListener("change", () => {
			if (!radio.checked) return;
			const key = radio.dataset.pbpPartyKey ?? "";
			if (key) {
				replaceUrlHash(key);
				syncKeepLinks(key);
			}
			announceLive(liveEl, radio.dataset.pbpAnnounce);
		});
	}

	applyHash();
	addEventListener("hashchange", applyHash);
}

function initKeepPartyLinksOnly(): void {
	const links = [...document.querySelectorAll<HTMLAnchorElement>("[data-keep-party]")];
	if (links.length === 0) return;
	const sync = () => {
		if (isPageAnchor()) return;
		const token = carriedParty();
		for (const link of links) {
			link.hash = token ? `#${token}` : "";
		}
	};
	sync();
	addEventListener("hashchange", sync);
}

let yearsController: YearsHashController | null = null;
let otherPlaceController: OtherPlaceController | null = null;
let carriedNoYearsParty = "";

const syncCoordinatedKeepLinks = () => {
	const keepLinks = [...document.querySelectorAll<HTMLAnchorElement>("[data-keep-party], [data-keep-place]")];
	if (keepLinks.length === 0) return;
	const partyTok = yearsController ? yearsController.getCarryParty() : carriedNoYearsParty;
	const activeOther = otherPlaceController?.getActiveSlug() ?? "";
	for (const link of keepLinks) {
		const keepParty = link.hasAttribute("data-keep-party") ? partyTok : "";
		const keepPlace = link.hasAttribute("data-keep-place") ? activeOther : "";
		if (keepParty && keepPlace) {
			link.hash = `#${keepParty}-${keepPlace}`;
		} else if (keepParty) {
			link.hash = `#${keepParty}`;
		} else if (keepPlace) {
			link.hash = `#${keepPlace}`;
		} else {
			link.hash = "";
		}
	}
};

const writeCoordinatedHash = () => {
	const yearsBase = yearsController?.getHashBase() ?? "";
	const activeOther = otherPlaceController?.getActiveSlug() ?? "";
	if (yearsBase && activeOther) {
		replaceUrlHash(`${yearsBase}-${activeOther}`);
	} else if (yearsBase) {
		replaceUrlHash(yearsBase);
	} else if (activeOther) {
		replaceUrlHash(carriedNoYearsParty ? `${carriedNoYearsParty}-${activeOther}` : activeOther);
	} else {
		replaceUrlHash(carriedNoYearsParty);
	}
	syncCoordinatedKeepLinks();
};

const pictures = [...document.querySelectorAll<HTMLElement>("[data-years-picture]")];
for (const picture of pictures) {
	const ctrl = initYearsPicture(picture, writeCoordinatedHash);
	if (ctrl) yearsController = ctrl;
}

const partyRowsRoot = document.querySelector<HTMLElement>("[data-party-rows]");
if (partyRowsRoot) {
	otherPlaceController = initOtherPlaceComparison(partyRowsRoot, writeCoordinatedHash);
}

if (yearsController || otherPlaceController) {
	const applyCoordinatedHash = () => {
		if (isPageAnchor()) return;
		const { otherSlug, yearsHash } = splitPlaceSuffix(location.hash, otherPlaceController, yearsController);
		otherPlaceController?.applySlug(otherSlug);
		if (yearsController) {
			yearsController.applyYearsHash(yearsHash);
		} else {
			const cleanY =
				yearsHash && yearsHash !== "alle" && yearsHash !== "all" && !/^\d{4}$/.test(yearsHash) ? yearsHash : "";
			carriedNoYearsParty = cleanY;
		}
		syncCoordinatedKeepLinks();
	};
	applyCoordinatedHash();
	addEventListener("hashchange", applyCoordinatedHash);
}

const placesByPartyRoot = document.querySelector<HTMLElement>("[data-places-by-party]");
if (placesByPartyRoot) {
	initPlacesByParty(placesByPartyRoot);
} else if (!yearsController && !otherPlaceController) {
	initKeepPartyLinksOnly();
}
