#!/usr/bin/env python3
"""Run or read one exact, explicitly admitted P05A diagnostic."""

import argparse
import json
import os
import stat
from dataclasses import asdict
from pathlib import Path

from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.planar_paths.p05a_execution import (
    execute_diagnostic_phase,
    readback_diagnostic_seal,
    recover_diagnostic_receipt,
    saved_diagnostic_identity,
)
from inequality_mechanisms.experiments.planar_paths.p05a_meter import DurableSupervisor


def _secret(path: Path) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != os.getuid()
            or info.st_mode & 0o077
            or not 32 <= info.st_size <= 128
        ):
            raise ValueError("Use a private supervisor key file outside the checkout")
        return stream.read(129)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "operation", choices=("generation", "independent_replay", "verify", "recover")
    )
    parser.add_argument("run_id")
    parser.add_argument("--authority", type=Path, required=True)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--identity-receipt", type=Path)
    parser.add_argument(
        "--receipt-for",
        choices=("identity", "generation", "independent_replay", "verify"),
        default="identity",
        help="External record to retrieve with recover",
    )
    args = parser.parse_args()
    repo = Path.cwd().resolve(strict=True)
    if args.key_file.resolve().is_relative_to(repo):
        parser.error("The supervisor key file must be outside the checkout")
    authority = DurableSupervisor(args.authority, _secret(args.key_file))
    identity = None
    if args.identity_receipt is not None:
        raw = json.loads(args.identity_receipt.read_bytes())
        identity = ProductionIdentity(**raw["identity"])
    elif args.operation != "recover":
        identity = saved_diagnostic_identity(repo, args.run_id, authority)
    exit_code = 0
    if args.operation == "recover":
        body = dict(
            recover_diagnostic_receipt(repo, args.run_id, authority, args.receipt_for)
        )
        receipt = body.get("measurement", body.get("meter"))
        if receipt is not None:
            exit_code = 0 if receipt["status"] == "completed" else 1
    elif args.operation == "verify":
        if identity is None:
            parser.error(
                "Sealed verification requires the exact generation identity receipt"
            )
        result = readback_diagnostic_seal(repo, args.run_id, authority, identity)
        body = {
            "identity": asdict(result.package.identity),
            "accounting_key": result.accounting_key,
            "manifest_sha256": result.package.manifest_sha256,
            "science_sha256": result.science_sha256,
            "measurement": dict(result.measurement),
        }
    else:
        result_phase = execute_diagnostic_phase(
            repo, args.run_id, authority, args.operation, expected_identity=identity
        )
        body = asdict(result_phase)
        exit_code = 0 if result_phase.meter.status == "completed" else 1
    print(json.dumps(body, indent=2, allow_nan=False))
    if exit_code:
        raise SystemExit(exit_code)


if __name__ == "__main__":
    main()
