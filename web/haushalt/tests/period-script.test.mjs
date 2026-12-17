// Verifies PeriodScript's runtime behaviour in a sandboxed vm context against
// a lightweight DOM stand-in: recomputing amounts, euro and percent changes,
// bar widths, sparkline lines and filled/open points, column headings, caption
// and missing-figure rows when the reader chooses another period.

import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import path from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";
import vm from "node:vm";

const pkgRoot = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const NBSP = "\u00A0";

class MiniElement {
	constructor(tag, { attrs = {}, dataset = {}, className = "" } = {}) {
		this.tagName = tag.toUpperCase();
		this.attributes = { ...attrs };
		if (className) this.attributes.class = className;
		this.dataset = { ...dataset };
		this.children = [];
		this.parentNode = null;
		this._text = "";
		this.value = attrs.value ?? "";
		const classes = new Set(className ? className.split(/\s+/).filter(Boolean) : []);
		this.classList = {
			add: (...names) => {
				for (const n of names) classes.add(n);
				this.attributes.class = [...classes].join(" ");
			},
			remove: (...names) => {
				for (const n of names) classes.delete(n);
				this.attributes.class = [...classes].join(" ");
			},
			contains: (n) => classes.has(n),
		};
	}

	get textContent() {
		if (this.children.length === 0) return this._text;
		return this.children.map((c) => c.textContent).join("");
	}

	set textContent(val) {
		this.children = [];
		this._text = String(val ?? "");
	}

	setAttribute(name, val) {
		const str = String(val);
		this.attributes[name] = str;
		if (name === "class") {
			for (const c of [...this.attributes.class.split(/\s+/)]) {
				if (c) this.classList.add(c);
			}
		}
		if (name.startsWith("data-")) {
			const camel = name.slice(5).replace(/-([a-z])/g, (_, ch) => ch.toUpperCase());
			this.dataset[camel] = str;
		}
	}

	getAttribute(name) {
		return name in this.attributes ? this.attributes[name] : null;
	}

	removeAttribute(name) {
		delete this.attributes[name];
	}

	appendChild(child) {
		child.parentNode = this;
		this.children.push(child);
		return child;
	}

	remove() {
		if (!this.parentNode) return;
		this.parentNode.children = this.parentNode.children.filter((c) => c !== this);
		this.parentNode = null;
	}

	matches(selector) {
		if (selector === "title") return this.tagName === "TITLE";
		const attrMatch = selector.match(/^\[([a-z0-9-]+)(?:="([^"]*)")?\]$/i);
		if (attrMatch) {
			const [, attr, expected] = attrMatch;
			if (!(attr in this.attributes)) return false;
			return expected === undefined ? true : this.attributes[attr] === expected;
		}
		return false;
	}

	closest(selector) {
		let cur = this;
		while (cur) {
			if (cur.matches(selector)) return cur;
			cur = cur.parentNode;
		}
		return null;
	}

	querySelectorAll(selector) {
		const out = [];
		const walk = (node) => {
			for (const child of node.children) {
				if (child.matches(selector)) out.push(child);
				walk(child);
			}
		};
		walk(this);
		return out;
	}

	querySelector(selector) {
		return this.querySelectorAll(selector)[0] ?? null;
	}
}

function buildExplorerDom(periodData) {
	const panel = new MiniElement("div", {
		attrs: { "data-change-panel": "", "data-period-data": JSON.stringify(periodData) },
		dataset: { changePanel: "", periodData: JSON.stringify(periodData) },
	});
	const fromSel = new MiniElement("select", {
		attrs: { "data-period-from": "", value: String(periodData.fromIdx) },
		dataset: { periodFrom: "" },
	});
	const toSel = new MiniElement("select", {
		attrs: { "data-period-to": "", value: String(periodData.toIdx) },
		dataset: { periodTo: "" },
	});
	const caption = new MiniElement("caption", { attrs: { "data-chg-caption": "" } });
	const headFrom = new MiniElement("th", { attrs: { "data-chg-head-from": "" } });
	const headTo = new MiniElement("th", { attrs: { "data-chg-head-to": "" } });
	panel.appendChild(fromSel);
	panel.appendChild(toSel);
	panel.appendChild(caption);
	panel.appendChild(headFrom);
	panel.appendChild(headTo);

	const rowsByKey = new Map();
	for (const row of periodData.rows) {
		const tr = new MiniElement("tr", {
			attrs: { "data-change-row": row.key },
			dataset: { changeRow: row.key },
		});
		const tdFrom = new MiniElement("td", { attrs: { "data-chg-from": "" } });
		const tdTo = new MiniElement("td", { attrs: { "data-chg-to": "" } });
		const tdDelta = new MiniElement("td", { attrs: { "data-chg-delta": "" } });
		const svgSpark = new MiniElement("svg", { attrs: { "data-chg-spark": "" } });
		const sparkTitle = new MiniElement("title");
		const sparkLines = new MiniElement("g", { attrs: { "data-spark-lines": "" } });
		const sparkPoints = new MiniElement("g", { attrs: { "data-spark-points": "" } });
		svgSpark.appendChild(sparkTitle);
		svgSpark.appendChild(sparkLines);
		svgSpark.appendChild(sparkPoints);
		const svgBar = new MiniElement("svg", { attrs: { "data-chg-bar": "" } });

		tr.appendChild(tdFrom);
		tr.appendChild(tdTo);
		tr.appendChild(tdDelta);
		tr.appendChild(svgSpark);
		tr.appendChild(svgBar);
		panel.appendChild(tr);
		rowsByKey.set(row.key, { tr, tdFrom, tdTo, tdDelta, svgSpark, sparkTitle, sparkLines, sparkPoints, svgBar });
	}

	return { panel, fromSel, toSel, caption, headFrom, headTo, rowsByKey };
}

test("PeriodScript recomputes amounts, changes, bars, sparkline points and missing figures without network", async () => {
	const astroSource = await readFile(path.join(pkgRoot, "src/components/PeriodScript.astro"), "utf8");
	const scriptMatch = astroSource.match(/<script\b[^>]*>([\s\S]*?)<\/script>/i);
	assert.ok(scriptMatch, "PeriodScript.astro must contain an inline <script>");
	const scriptCode = scriptMatch[1];

	const periodData = {
		intlLocale: "de-DE",
		units: { billion: "Mrd.", million: "Mio.", thousand: "Tsd." },
		fromIdx: 1,
		toIdx: 2,
		columns: [
			{ fiscalYear: 2024, role: "actual", heading: "Ist 2024", isActual: true },
			{ fiscalYear: 2025, role: "previous_plan", heading: "Plan 2025", isActual: false },
			{ fiscalYear: 2026, role: "plan", heading: "Plan 2026", isActual: false },
			{ fiscalYear: 2027, role: "planning", heading: "Planung 2027", isActual: false },
		],
		rows: [
			{ key: "0", label: "Schule und Kultur", values: [9_200_000, 9_600_000, 10_000_000, 10_400_000] },
			{ key: "1", label: "Innere Verwaltung", values: [6_400_000, 6_800_000, 7_000_000, 7_300_000] },
			{ key: "2", label: "Neuer Bereich", values: [null, null, 500_000, 600_000] },
		],
		text: {
			captionTemplate:
				"Veränderung von {from} bis {to}. Gefüllte Punkte zeigen Ist-Ergebnisse, offene Punkte geplante Werte.",
			noFigure: "kein Wert für diesen Zeitraum",
			notReported: "nicht ausgewiesen",
			sparkTemplate: "Verlauf für {label}: {points}.",
			sparkPointTemplate: "{col} {amount}",
			sparkMissingTemplate: "{col} {notReported}",
		},
	};

	const dom = buildExplorerDom(periodData);
	const listeners = new Map();
	const document = {
		addEventListener(type, fn) {
			const list = listeners.get(type) ?? [];
			list.push(fn);
			listeners.set(type, list);
		},
		createElement(tag) {
			return new MiniElement(tag);
		},
		createElementNS(_ns, tag) {
			return new MiniElement(tag);
		},
	};

	vm.runInNewContext(scriptCode, { document, Intl });
	const triggerChange = (target) => {
		for (const fn of listeners.get("change") ?? []) fn({ target });
	};

	// Choose period Ist 2024 (0) -> Planung 2027 (3): 4 points, first filled (actual), 3 open (planned/planning).
	dom.fromSel.value = "0";
	dom.toSel.value = "3";
	triggerChange(dom.fromSel);

	assert.equal(dom.headFrom.textContent, "Ist 2024");
	assert.equal(dom.headTo.textContent, "Planung 2027");
	assert.ok(dom.caption.textContent.includes("Ist 2024"));
	assert.ok(dom.caption.textContent.includes("Planung 2027"));

	// Row 0: 9.2 Mio -> 10.4 Mio = +1.2 Mio (+13 %)
	const r0 = dom.rowsByKey.get("0");
	assert.equal(r0.tdFrom.textContent, `9,2${NBSP}Mio.${NBSP}€`);
	assert.equal(r0.tdFrom.getAttribute("data-from-label"), "Ist 2024");
	assert.equal(r0.tdTo.textContent, `10,4${NBSP}Mio.${NBSP}€`);
	assert.ok(r0.tdDelta.textContent.includes(`+1,2${NBSP}Mio.${NBSP}€`));
	assert.ok(r0.tdDelta.textContent.includes(`+13${NBSP}%`));
	const r0Bar = r0.svgBar.querySelector("[data-chg-bar-rect]");
	assert.ok(r0Bar, "Row 0 must render a change bar");
	assert.equal(r0Bar.getAttribute("width"), "94");

	// Sparkline for Row 0 has 4 points: 2024 actual (filled), 2025/2026/2027 planned/planning (open).
	assert.equal(r0.sparkPoints.children.length, 4);
	assert.equal(r0.sparkPoints.children[0].classList.contains("is-actual"), true);
	assert.equal(r0.sparkPoints.children[0].getAttribute("data-point-year"), "2024");
	for (const idx of [1, 2, 3]) {
		assert.equal(r0.sparkPoints.children[idx].classList.contains("is-planned"), true);
	}
	assert.equal(r0.sparkLines.children.length, 1);
	assert.ok(r0.sparkTitle.textContent.includes("Ist 2024"));
	assert.ok(r0.sparkTitle.textContent.includes("Planung 2027"));

	// Row 2 has null in 2024 -> says so in words and has NO bar!
	const r2 = dom.rowsByKey.get("2");
	assert.equal(r2.tdFrom.textContent, "nicht ausgewiesen");
	assert.equal(r2.tdDelta.textContent, "kein Wert für diesen Zeitraum");
	assert.equal(r2.svgBar.querySelector("[data-chg-bar-rect]"), null, "Row missing first-year figure must have no bar");
	assert.equal(r2.sparkPoints.children.length, 2, "Row 2 only plots the 2 non-null years (2026, 2027)");

	// Reversed selection (from=3, to=0) swaps to 0 -> 3 cleanly.
	dom.fromSel.value = "3";
	dom.toSel.value = "0";
	triggerChange(dom.toSel);
	assert.equal(dom.fromSel.value, "0");
	assert.equal(dom.toSel.value, "3");
	assert.equal(dom.headFrom.textContent, "Ist 2024");
	assert.equal(dom.headTo.textContent, "Planung 2027");
});
