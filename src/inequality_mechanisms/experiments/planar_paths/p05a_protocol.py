"""Prospective clock amendment over the authenticated v1 protocol."""

from __future__ import annotations

import hashlib
from copy import deepcopy
from dataclasses import replace
from pathlib import Path

from inequality_mechanisms.audits.v4_4_artifact import read_json_text
from inequality_mechanisms.experiments.planar_paths.protocol import (
    _MAX_PROTOCOL_BYTES,
    _PROTOCOL_SHA256,
    PLANAR_PROTOCOL_REL,
    PlanarProtocol,
    PlanarProtocolError,
    _canonical_file,
    load_planar_protocol,
)

P05A_STUDY_ID = "planar_2r_p05a_v1"
P05A_SCHEMA = "planar.load_paths.protocol.p05a.v1"
P05A_PROTOCOL_REL = Path("configs/planar_paths_p05a") / f"{P05A_STUDY_ID}.json"
P05A_PROTOCOL_SHA256 = (
    "1fd14ffeec5bab5db2080033aeb1c4525280b1bbaaa4a6970b385c00464b9405"
)


def load_p05a_protocol(repo: Path) -> PlanarProtocol:
    """Bind exactly the candidate clock while inheriting the v1 physical contract."""
    base = load_planar_protocol(repo)
    path = _canonical_file(repo.absolute(), P05A_PROTOCOL_REL)
    with path.open("rb") as stream:
        raw = stream.read(_MAX_PROTOCOL_BYTES + 1)
    digest = hashlib.sha256(raw).hexdigest()
    if len(raw) > _MAX_PROTOCOL_BYTES or digest != P05A_PROTOCOL_SHA256:
        raise PlanarProtocolError("P05A amendment differs from the frozen candidate")
    amendment = read_json_text(raw.decode("utf-8"))
    if (
        amendment["schema_version"] != P05A_SCHEMA
        or amendment["study_id"] != P05A_STUDY_ID
        or amendment["design_status"] != "prospective_candidate"
        or amendment["predecessor"]
        != {"path": PLANAR_PROTOCOL_REL.as_posix(), "sha256": _PROTOCOL_SHA256}
    ):
        raise PlanarProtocolError("P05A protocol identity mismatch")

    clock = amendment["timing"]
    ladder = clock["candidate_clock_ticks"]
    minimum = clock["maximum_frozen_B_optimistic_hops"]
    first = 1 << (minimum - 1).bit_length()
    config = deepcopy(base.config)
    timed = config["p04_losses"]["timed_sensitivity"]
    if (
        ladder != [first, 2 * first, 4 * first]
        or clock["reference_ticks"] != ladder[1]
        or clock["duration_factor"] != timed["duration_factor"]
        or clock["fixed_feed"] != config["p04_losses"]["q_feed"]
    ):
        raise PlanarProtocolError("P05A clock changed the declared physical deadline")
    config["study_id"] = P05A_STUDY_ID
    config["schema_version"] = P05A_SCHEMA
    config["numerics"]["timed_ticks_ladder"] = list(ladder)
    config["numerics"]["calibration_reference"]["timed_ticks"] = ladder[1]
    timed["tick_ladder"] = list(ladder)
    config["deterministic_selection"] = amendment["deterministic_selection"]
    return replace(base, config=config, digest=digest)
