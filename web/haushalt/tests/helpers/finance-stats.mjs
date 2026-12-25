// Shared test helper that invokes the real Python backends (`finanzstatistik`
// and `bevoelkerung`) for synthetic in-memory web unit tests without duplicating
// history selection, summary, break, exact decimal, or census logic in JS.

import { execFileSync } from "node:child_process";
import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const HELPER_DIR = path.dirname(fileURLToPath(import.meta.url));
function findUp(startDirs, relPath) {
	for (const start of startDirs) {
		let cur = path.resolve(start);
		while (true) {
			const candidate = path.join(cur, relPath);
			if (existsSync(candidate)) return candidate;
			const parent = path.dirname(cur);
			if (parent === cur) break;
			cur = parent;
		}
	}
	return undefined;
}
const REPO_ROOT = path.resolve(HELPER_DIR, "../../../..");
const VENV_PYTHON = findUp([HELPER_DIR, process.cwd()], ".venv/bin/python") ?? "python3";

const PYTHON_RUNNER = `
import json, sys
from datetime import date, datetime, timezone
from decimal import Decimal

inp = json.loads(sys.stdin.read())
op = inp["op"]

if op == "finance_stats":
    from finanzstatistik.answers import (
        IndicatorRow,
        PublishedFinanceStatsRelease,
        SeriesBreakRow,
        get_finance_stats,
    )
    from finanzstatistik.release import SourceInfo
    from malenter.freeze import ReleaseRow

    raw = inp["stats"]
    rel_raw = raw["release"]
    released_at = rel_raw.get("released_at") or "2026-01-25T10:00:00Z"
    if isinstance(released_at, str) and released_at.endswith("Z"):
        released_at = released_at[:-1] + "+00:00"
    ars = raw["area"]["ars"]
    area_name = raw["area"]["name"]
    release_row = ReleaseRow(
        release_id=1,
        dataset_id="finanzstatistik",
        label=rel_raw["label"],
        released_at=datetime.fromisoformat(released_at) if isinstance(released_at, str) else datetime(2026, 1, 25, tzinfo=timezone.utc),
        licence=rel_raw.get("licence") or "DL-DE-BY-2.0",
        ars=ars,
        area_name=area_name,
    )
    sources_by_key = {}
    sources = []
    for src in raw.get("sources") or []:
        si = SourceInfo(
            key=src["key"],
            title=src["title"],
            publisher=src["publisher"],
            address=src["address"],
            licence=src.get("licence") or "",
        )
        sources_by_key[si.key] = si
        sources.append(si)

    rows = []
    breaks = []
    custom_labels = {}
    custom_wordings = {}
    for ind in raw.get("indicators") or []:
        code = ind["code"]
        src_key = ind["source_key"]
        si = sources_by_key[src_key]
        if ind.get("label_de") is not None or ind.get("label_en") is not None:
            custom_labels[code] = (ind.get("label_de"), ind.get("label_en"))
        if ind.get("source_wording") is not None:
            custom_wordings[code] = ind.get("source_wording")
        src_raw = next((s for s in (raw.get("sources") or []) if s["key"] == src_key), {})
        files_list = src_raw.get("files") or []
        default_url = files_list[0]["official_url"] if files_list else f"{si.address.rstrip('/')}/{code}.csv"
        for pt in ind.get("values") or []:
            val_str = pt.get("value_exact") if pt.get("value_exact") is not None else str(pt["value"])
            fy = int(pt["fiscal_year"])
            matching_url = default_url
            for f in files_list:
                f_first = f.get("first_year")
                f_last = f.get("last_year")
                if f_first is not None and f_last is not None and f_first <= fy <= f_last:
                    matching_url = f["official_url"]
                    break
            rows.append(
                IndicatorRow(
                    ars=ars,
                    area_name=area_name,
                    fiscal_year=fy,
                    indicator=code,
                    value=Decimal(str(val_str)),
                    unit=ind["unit"],
                    source_key=src_key,
                    source_title=si.title,
                    publisher=si.publisher,
                    licence=si.licence,
                    official_url=matching_url,
                    sha256="0" * 64,
                    page=pt.get("page"),
                )
            )
        for brk in ind.get("breaks") or []:
            breaks.append(
                SeriesBreakRow(
                    ars=ars,
                    indicator=code,
                    source_key=src_key,
                    fiscal_year=int(brk["fiscal_year"]),
                    kind=brk["kind"],
                    text_de=brk["text_de"],
                    text_en=brk["text_en"],
                )
            )

    if not rows:
        from finanzstatistik.history import build_area_history

        empty_history, _, _ = build_area_history(ars, ())
        ans = {
            **raw,
            "indicators": [],
            "history": empty_history,
        }
    else:
        pub = PublishedFinanceStatsRelease(
            release=release_row,
            sources=tuple(sources),
            rows=tuple(rows),
            breaks=tuple(breaks),
            history_checks=(),
        )
        ans = get_finance_stats(pub, ars=ars, require_stored_checks=False)
        # Preserve any test-overridden source_wording or labels where explicitly mutated.
        for ind in ans["indicators"]:
            code = ind["code"]
            if code in custom_labels:
                l_de, l_en = custom_labels[code]
                if l_de is not None:
                    ind["label_de"] = l_de
                if l_en is not None:
                    ind["label_en"] = l_en
            if code in custom_wordings:
                ind["source_wording"] = custom_wordings[code]
        # Preserve explicit source.files entries from raw input when present.
        raw_src_by_key = {s["key"]: s for s in (raw.get("sources") or [])}
        for src in ans["sources"]:
            rsrc = raw_src_by_key.get(src["key"])
            if rsrc and isinstance(rsrc.get("files"), list) and len(rsrc["files"]) > 0:
                src["files"] = rsrc["files"]
    sys.stdout.write(json.dumps(ans, ensure_ascii=False))

elif op == "population":
    from bevoelkerung.answers import PopulationRow, _build_censuses

    raw = inp["population"]
    ars = raw["area"]["ars"]
    area_name = raw["area"]["name"]
    rows = [
        PopulationRow(
            ars=ars,
            area_name=area_name,
            reference_date=date.fromisoformat(f["reference_date"]),
            residents=int(f["residents"]),
            male=f.get("male"),
            female=f.get("female"),
            basis=f.get("basis"),
            official_url=f.get("official_url") or "https://example.invalid/pop.xlsx",
            sha256=f.get("sha256") or ("0" * 64),
            source_id=f.get("source_id"),
        )
        for f in sorted(raw.get("figures") or [], key=lambda x: x["reference_date"])
    ]
    censuses, census_years = _build_censuses(rows)
    ans = {**raw, "censuses": censuses, "census_years": census_years}
    sys.stdout.write(json.dumps(ans, ensure_ascii=False))
else:
    raise ValueError(f"Unknown op: {op}")
`;

function runPython(payload) {
	const out = execFileSync(VENV_PYTHON, ["-c", PYTHON_RUNNER], {
		cwd: REPO_ROOT,
		input: JSON.stringify(payload),
		encoding: "utf8",
		maxBuffer: 32 * 1024 * 1024,
	});
	return JSON.parse(out);
}

/** Recompute full `FinanceStats` answer (exact decimals, summaries, history, check) via Python backend. */
export function buildSyntheticFinanceStats(rawStats) {
	return runPython({ op: "finance_stats", stats: rawStats });
}

/** Populate `censuses` and `census_years` on a synthetic `Population` object via Python backend. */
export function buildSyntheticPopulation(rawPopulation) {
	return runPython({ op: "population", population: rawPopulation });
}
