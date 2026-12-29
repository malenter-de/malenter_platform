"""Unit tests for date-scoped KPD identity separation (1954 pre-ban vs post-1956 KPD)."""

from __future__ import annotations

from datetime import date

import pytest

from wahlen.model import OptionRow
from wahlen.parties import load_party_registry

pytestmark = pytest.mark.unit


def test_kpd_1954_and_1976_resolve_to_distinct_party_keys() -> None:
    """Historical KPD (banned 1956) and later KPD (1976/1983/1990) never share one key."""
    reg = load_party_registry()
    opt = OptionRow(1, "list", "KPD", "KPD", "KPD")
    k1954 = reg.for_election(election_kind="state", election_date=date(1954, 9, 12)).lookup(opt)
    k1976 = reg.for_election(election_kind="federal", election_date=date(1976, 10, 3)).lookup(opt)
    k1983 = reg.for_election(election_kind="federal", election_date=date(1983, 3, 6)).lookup(opt)
    assert k1954 is not None
    assert k1976 is not None
    assert k1954 != k1976
    assert k1976 == k1983
