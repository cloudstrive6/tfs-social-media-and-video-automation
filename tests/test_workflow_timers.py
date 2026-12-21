"""Every workflow with a GitHub `cron:` must name the outside timer that really starts it.

GitHub's own schedule has never started a run in this repo (publish-due fired 0 times in its first 8 hours,
2026-12-21), so a timed workflow needs an outside tick (cron-job.org) that POSTs workflow_dispatch.
Each such workflow carries a comment line `# outside timer: <job name>`, or `# outside timer: none (<why>)`
when being late or skipped does no harm. The workflow also needs workflow_dispatch, or the tick cannot start it.
"""
from __future__ import annotations

import re
from pathlib import Path

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
CRON = re.compile(r"^\s*-\s*cron:", re.M)
NAMED = re.compile(r"^#\s*outside timer:\s*\S", re.M | re.I)


def timed_workflows() -> list[Path]:
    return [p for p in sorted(WORKFLOWS.glob("*.y*ml")) if CRON.search(p.read_text(encoding="utf-8"))]


def test_some_timed_workflows_exist():
    assert timed_workflows(), "expected at least publish-due.yml to have a cron"


def test_every_cron_names_its_outside_timer():
    missing = [p.name for p in timed_workflows() if not NAMED.search(p.read_text(encoding="utf-8"))]
    assert not missing, f"add '# outside timer: <cron-job.org job>' (or 'none (why)') to: {missing}"


def test_every_cron_workflow_can_be_dispatched():
    missing = [p.name for p in timed_workflows() if "workflow_dispatch" not in p.read_text(encoding="utf-8")]
    assert not missing, f"an outside timer needs workflow_dispatch in: {missing}"
