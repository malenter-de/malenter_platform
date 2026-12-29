"""Structure and security posture tests for .github/workflows/termine-sources.yml."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

pytestmark = [pytest.mark.unit, pytest.mark.timeout(30)]

REPO_ROOT = Path(__file__).resolve().parents[4]
WF_PATH = REPO_ROOT / ".github" / "workflows" / "termine-sources.yml"
SOURCES_WF_PATH = REPO_ROOT / ".github" / "workflows" / "sources.yml"
TERMINE_WF_PATH = REPO_ROOT / ".github" / "workflows" / "termine.yml"

_SHA_RE = re.compile(r"^[0-9a-f]{40}$")


def _collect_action_pins(doc: dict[str, Any]) -> dict[str, str]:
    pins: dict[str, str] = {}
    for job in (doc.get("jobs") or {}).values():
        for step in job.get("steps") or []:
            uses = step.get("uses")
            if not isinstance(uses, str):
                continue
            assert "@" in uses, f"Unpinned action: {uses}"
            name, ref = uses.split("@", 1)
            assert _SHA_RE.fullmatch(ref), f"Action {name} must be pinned to 40-char SHA: {ref}"
            if name in pins:
                assert pins[name] == ref, f"Inconsistent pins for {name}"
            pins[name] = ref
    return pins


def test_termine_sources_workflow_structure_permissions_pins_and_no_originals() -> None:
    """Req 1, 2, 3, 4, 6: verify schedule, main-only, permissions, SHA pins, no secrets, no fetched upload."""
    raw_text = WF_PATH.read_text(encoding="utf-8")
    doc = yaml.safe_load(raw_text)
    sources_doc = yaml.safe_load(SOURCES_WF_PATH.read_text(encoding="utf-8"))
    termine_doc = yaml.safe_load(TERMINE_WF_PATH.read_text(encoding="utf-8"))

    # Head comment warns about GitHub's 60-day schedule auto-disable.
    head_lines = "\n".join(line for line in raw_text.splitlines()[:15] if line.startswith("#"))
    assert "60 days" in head_lines

    # Triggers: schedule (odd minute, every 3h, round the clock) + workflow_dispatch only.
    triggers = doc.get("on") if "on" in doc else doc.get(True)
    assert isinstance(triggers, dict)
    assert sorted(triggers.keys()) == ["schedule", "workflow_dispatch"]
    schedules = triggers["schedule"]
    assert len(schedules) == 1
    cron = schedules[0]["cron"]
    minute_s, hours_s, dom, month, dow = cron.split()
    assert dom == "*" and month == "*" and dow == "*"
    minute = int(minute_s)
    assert 0 <= minute <= 59 and minute % 2 == 1, f"Minute must be odd, got {minute}"
    hours = [int(h) for h in hours_s.split(",")]
    assert hours == list(range(1, 24, 3))

    # Top-level permissions and non-cancelling concurrency group.
    assert doc["permissions"] == {"contents": "read"}
    assert doc["concurrency"]["group"] == "termine-sources"
    assert doc["concurrency"]["cancel-in-progress"] is False
    assert doc["concurrency"]["group"] != termine_doc["concurrency"]["group"]

    # Three jobs: daytime (no permission), read (contents: read), store (contents: write).
    jobs = doc["jobs"]
    assert list(jobs.keys()) == ["daytime", "read", "store"]
    assert jobs["daytime"]["permissions"] == {}
    read_job = jobs["read"]
    store_job = jobs["store"]
    assert read_job["needs"] == "daytime"
    assert read_job["if"] == (
        "github.ref == 'refs/heads/main' && needs.daytime.outputs.ask == 'true'"
    )
    assert store_job["if"] == "github.ref == 'refs/heads/main'"
    assert read_job["permissions"] == {"contents": "read"}
    assert store_job["permissions"] == {"contents": "write"}
    assert store_job["needs"] == "read"

    # No repository secrets referenced anywhere; no cache enabled.
    assert "secrets." not in raw_text
    for job in (read_job, store_job):
        for step in job["steps"]:
            uses = step.get("uses", "")
            if uses.startswith("actions/checkout@"):
                assert step.get("with", {}).get("persist-credentials") is False
            if uses.startswith("astral-sh/setup-uv@"):
                assert step.get("with", {}).get("enable-cache") is False

    # Action SHA pins match the commits named by sibling workflows.
    pins = _collect_action_pins(doc)
    sources_pins = _collect_action_pins(sources_doc)
    for shared_action in ("actions/checkout", "astral-sh/setup-uv"):
        assert pins[shared_action] == sources_pins[shared_action]
    assert "actions/upload-artifact" in pins
    assert "actions/download-artifact" in pins

    # Sandbox setup present in job read, and handover artifact keeps 1 day and NEVER uploads fetched/work.
    read_runs = "\n".join(s.get("run", "") for s in read_job["steps"])
    assert "bwrap --unshare-all --ro-bind / / true" in read_runs
    assert "termine.collect_job read" in read_runs
    # Only a run of the schedule may ask a little before the three hours are over.
    assert '[ "$EVENT_NAME" != "schedule" ] || options+=(--scheduled)' in read_runs

    upload_steps = [
        s
        for s in read_job["steps"]
        if str(s.get("uses", "")).startswith("actions/upload-artifact@")
    ]
    assert len(upload_steps) == 1
    upload_with = upload_steps[0]["with"]
    assert upload_with["retention-days"] == 1
    upload_path = str(upload_with["path"])
    assert "termine-handover" in upload_path
    assert "fetched" not in upload_path
    assert "termine-work" not in upload_path

    download_steps = [
        s
        for s in store_job["steps"]
        if str(s.get("uses", "")).startswith("actions/download-artifact@")
    ]
    assert len(download_steps) == 1
    assert download_steps[0]["with"]["name"] == upload_with["name"]
    assert "termine-handover" in str(download_steps[0]["with"]["path"])
    store_runs = "\n".join(s.get("run", "") for s in store_job["steps"])
    assert "termine.collect_job store" in store_runs


@pytest.mark.parametrize(
    ("event", "hour", "ask"),
    [
        ("schedule", 2, "false"),
        ("schedule", 3, "false"),
        ("schedule", 4, "true"),
        ("schedule", 8, "true"),
        ("schedule", 19, "true"),
        ("schedule", 20, "false"),
        ("workflow_dispatch", 2, "true"),
    ],
)
def test_a_scheduled_run_at_night_asks_nobody(
    tmp_path: Path, event: str, hour: int, ask: str
) -> None:
    """GitHub starts a schedule hours late: the clock at the start decides, not the cron line."""
    doc = yaml.safe_load(WF_PATH.read_text(encoding="utf-8"))
    (step,) = doc["jobs"]["daytime"]["steps"]
    clock = tmp_path / "date"
    clock.write_text(f"#!/bin/sh\necho {hour}\n", encoding="utf-8")
    clock.chmod(0o755)
    output = tmp_path / "output"
    subprocess.run(
        ["bash", "-c", step["run"]],
        check=True,
        env={
            "PATH": f"{tmp_path}:/usr/bin:/bin",
            "EVENT_NAME": event,
            "GITHUB_OUTPUT": str(output),
        },
    )
    assert output.read_text(encoding="utf-8") == f"ask={ask}\n"


def test_termine_sources_workflow_passes_actionlint() -> None:
    """Req 6 & L5: termine-sources.yml passes actionlint, skipping explicitly when absent."""
    if shutil.which("actionlint") is None:
        pytest.skip("actionlint not on PATH")
    al = subprocess.run(
        ["actionlint", str(WF_PATH)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert al.returncode == 0, f"actionlint failed:\n{al.stdout}\n{al.stderr}"


def test_termine_sources_workflow_passes_zizmor() -> None:
    """Req 6 & L5: termine-sources.yml passes zizmor --offline, skipping explicitly when absent."""
    if shutil.which("zizmor") is None:
        pytest.skip("zizmor not on PATH")
    zz = subprocess.run(
        ["zizmor", "--offline", "--quiet", str(WF_PATH)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert zz.returncode == 0, f"zizmor failed:\n{zz.stdout}\n{zz.stderr}"
