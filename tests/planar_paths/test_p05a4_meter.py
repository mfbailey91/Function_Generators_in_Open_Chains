"""External accounting checks with real small subprocesses and custody."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace

import pytest
from p05a4_supervisor_case import run_supervisor_case

from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    DurableSupervisor,
)
from inequality_mechanisms.experiments.planar_paths.p05a_supervisor import (
    SupervisorEvent,
    SupervisorKey,
)

_SECRET = b"X" * 32


def _initial(key):
    a, cap = "attempt_0001", 1000000
    request = rec.AttemptRequest(
        a,
        rec._request_binding(key.contract_sha256, a, cap, "generation", "initial"),
        cap,
    )
    return SupervisorEvent("reserve", rec._bytes(asdict(request)))


def test_shared_external_authority(tmp_path):
    path = tmp_path / "accounting"
    store = DurableSupervisor(path, _SECRET)
    key = SupervisorKey("a" * 64, "b" * 64)
    assert store.history(key) is None
    assert not store.compare_and_append(key, (), _initial(key))
    assert not path.exists()
    DurableSupervisor.provision(path, _SECRET)
    assert store.history(key) == ()
    with pytest.raises(FileExistsError):
        DurableSupervisor.provision(path, _SECRET)
    other = replace(key, contract_sha256="c" * 64)
    assert not store.compare_and_append(key, (), SupervisorEvent("seal", b"{}"))
    altered = _initial(key).record.replace(b"1000000", b"1000000.0")
    assert not store.compare_and_append(key, (), SupervisorEvent("reserve", altered))

    def race(k):
        return DurableSupervisor(path, _SECRET).compare_and_append(k, (), _initial(k))

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(race, (key, other)))
    assert sorted(results) == [False, True]
    success, conflict = (key, other) if results[0] else (other, key)
    event = _initial(success)
    assert store.history(success) == (event,)
    assert store.history(conflict) is None
    assert DurableSupervisor(path, b"Y" * 32).history(success) is None
    assert not store.compare_and_append(success, (), event)
    assert not store.compare_and_append(success, (event,), event)
    assert not store.compare_and_append(
        success, (event,), SupervisorEvent("settle", b"{}")
    )
    assert store.history(success) == (event,)


@pytest.mark.parametrize("change", ["missing", "empty", "rollback", "modified"])
def test_unavailable_history_keeps_run_held(tmp_path, change):
    path = tmp_path / "authority"
    store = DurableSupervisor.provision(path, _SECRET)
    initial = path.read_bytes()
    key = SupervisorKey("a" * 64, "b" * 64)
    event = _initial(key)
    assert store.compare_and_append(key, (), event)
    if change == "missing":
        path.unlink()
    elif change == "rollback":
        path.write_bytes(initial)
    elif change == "empty":
        path.write_bytes(b"")
    else:
        path.write_bytes(path.read_bytes().replace(b"1000000", b"1000001"))
    assert store.history(key) is None
    assert not store.compare_and_append(key, (), event)


def test_worker_death_retry_meter_on_reopen(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")


def test_timeout_and_empty_custody(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")


def test_meter_death_keeps_unknown_spending_held(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")


def test_meter_requires_right_archive_before_spending(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")


def test_output_storage_watchdog_keeps_full_charge(request, tmp_path):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")


def test_authority_check_does_not_permit_overlapping_launch_or_finish(
    request, tmp_path
):
    run_supervisor_case(request, tmp_path, "p05a4_live_meter.py")
