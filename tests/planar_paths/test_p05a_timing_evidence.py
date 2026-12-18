import copy
from dataclasses import asdict
from itertools import product
from pathlib import Path

import pytest
from scripts.check_planar_p05a_timing_evidence import _check_proof_keys, _check_readback

from inequality_mechanisms.audits.p05a_qualification import PHASES
from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import _check_roster
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_recovery import SealedPackage

REPO = Path(__file__).resolve().parents[2]


def _rows(protocol, field, choices):
    return [
        {"arm_id": arm, "domain": domain, field: choice}
        for arm, domain, choice in product(
            protocol.config["matrix"]["arm_ids"],
            protocol.config["matrix"]["domain_ids"],
            choices,
        )
    ]


def test_same_count_with_a_swapped_timing_key_is_not_a_complete_roster():
    protocol = load_p05a_protocol(REPO)
    observation = {
        "route_results": _rows(protocol, "objective", ("travel", "load", "loss")),
        "timed_results": _rows(protocol, "policy", ("with_waits", "no_waits")),
    }
    _check_roster(protocol, observation)
    observation["timed_results"][0]["arm_id"] = "unregistered_arm"
    with pytest.raises(ValueError, match="timed diagnostic roster"):
        _check_roster(protocol, observation)


def test_twelve_distinct_authenticated_timing_proof_keys_are_required():
    protocol = load_p05a_protocol(REPO)
    rows = _rows(protocol, "policy", ("with_waits", "no_waits"))
    proofs = [
        {
            "event": "p05a_timing_proof",
            "complete": True,
            "reused": False,
            "key": {
                "arm_id": row["arm_id"],
                "domain_id": row["domain"],
                "objective": "timed_loss"
                if row["policy"] == "with_waits"
                else "timed_loss_no_wait",
            },
        }
        for row in rows
    ]
    observation = {"timed_results": rows}
    _check_proof_keys(observation, proofs)
    with pytest.raises(ValueError, match="proof coverage"):
        _check_proof_keys(observation, proofs[:-1])
    with pytest.raises(ValueError, match="proof coverage"):
        _check_proof_keys(observation, [*proofs[:-1], proofs[0]])


def test_readback_receipt_rejects_truncation_fewer_proofs_and_wrong_seal(tmp_path):
    identity = ProductionIdentity(
        source_revision="a" * 40,
        config_digest="b" * 64,
        bank_digest="c" * 64,
        task_digest="d" * 64,
        campaign_id="planar_2r_p05a_v1/p05a_probe_timing_v1",
    )
    manifest = "e" * 64
    package = SealedPackage(
        tmp_path,
        identity,
        "completed",
        manifest,
        "f" * 64,
        (),
        (),
        0,
        36,
        0,
        False,
        (),
        (),
    )
    digests = dict.fromkeys(PHASES, "f" * 64)
    receipt = {
        "identity": asdict(identity),
        "science_sha256": "f" * 64,
        "manifest_sha256": manifest,
        "measurement": {
            "status": "completed",
            "verifier_revision": identity.source_revision,
            "proof_events_by_phase": dict.fromkeys(PHASES, 12),
        },
    }
    _check_readback(receipt, package, digests)
    fewer = copy.deepcopy(receipt)
    fewer["measurement"]["proof_events_by_phase"]["generation"] = 11
    for invalid in ({}, fewer, receipt | {"manifest_sha256": "0" * 64}):
        with pytest.raises(ValueError, match="reader receipt differs"):
            _check_readback(invalid, package, digests)
