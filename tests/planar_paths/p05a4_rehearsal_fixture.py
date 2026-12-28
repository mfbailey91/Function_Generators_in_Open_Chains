"""One isolated solver worker. It has no meter key and cannot settle spending."""

from __future__ import annotations

import json
import os
import signal
import sys
import time
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from typing import Any

from inequality_mechanisms.experiments.planar_paths.p05a_diagnostic import (
    rehearsal_contract,
    run_diagnostic,
)
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import (
    load_p05a_protocol,
)
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import (
    TimingVerificationIncomplete,
)
from inequality_mechanisms.experiments.planar_paths.protocol import PlanarProtocol

REPO = Path(__file__).resolve().parents[2]


def reduced_protocol() -> PlanarProtocol:
    """Keep the original physical inputs and use only the isolated test resolution."""
    base = load_p05a_protocol(REPO)
    config = deepcopy(base.config)
    config["numerics"].update(
        grid_ladder=[5, 9, 17],
        edge_samples_ladder=[2, 4, 8],
        timed_ticks_ladder=[8, 16, 32],
        calibration_reference={"grid_n": 5, "edge_samples": 4, "timed_ticks": 16},
    )
    return replace(base, config=config)


def _worker(phase: str, revision: str, mode: str, marker: str) -> int:
    protocol = reduced_protocol()
    contract = rehearsal_contract(REPO, protocol, phase, source_revision=revision)
    if mode == "exhaust":
        contract = replace(
            contract, verifier=replace(contract.verifier, max_transition_cells=0)
        )
    events: list[dict[str, Any]] = []
    body: dict[str, Any] = {"events": events, "contract": contract.digest}
    try:
        shards = run_diagnostic(REPO, protocol, contract, emit=events.append)
    except TimingVerificationIncomplete as error:
        if mode != "exhaust":
            raise
        body["incomplete"] = str(error)
        print(json.dumps(body, allow_nan=False), flush=True)
        return 7
    body["shards"] = {key: data.decode("utf-8") for key, data in shards.items()}
    print(json.dumps(body, allow_nan=False), flush=True)
    if mode == "interrupt":
        # The parent has to finish the first durable publication before death.
        deadline = time.monotonic() + 30
        while not Path(marker).exists():
            if time.monotonic() > deadline:
                raise TimeoutError("missing first publication confirmation")
            time.sleep(0.01)
        os.kill(os.getpid(), signal.SIGKILL)
    return 0


if __name__ == "__main__":
    raise SystemExit(_worker(*sys.argv[1:]))
