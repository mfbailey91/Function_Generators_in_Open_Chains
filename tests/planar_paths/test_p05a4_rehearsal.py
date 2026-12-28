"""Run every rehearsal in a dedicated supervisor, including in a pooled suite."""

import pytest
from p05a4_supervisor_case import run_supervisor_case


@pytest.mark.parametrize("interrupt", [False, True], ids=["clean", "retry"])
def test_metered_rehearsal_survives_clone(request, tmp_path, interrupt):
    run_supervisor_case(request, tmp_path, "p05a4_live_rehearsal.py")


def test_rehearsal_exhaustion_keeps_all_rows_unverified(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_rehearsal.py")


def test_rehearsal_unauthenticated_spending_cannot_restart(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_rehearsal.py")
