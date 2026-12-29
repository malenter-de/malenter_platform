"""Re-exports of state workbook and portal CSV area-totals entry points."""

from __future__ import annotations

from election_files.state_workbook_totals import total_state_workbook
from election_files.wahlen_sh_totals import total_wahlen_sh_csv

__all__ = ["total_state_workbook", "total_wahlen_sh_csv"]
