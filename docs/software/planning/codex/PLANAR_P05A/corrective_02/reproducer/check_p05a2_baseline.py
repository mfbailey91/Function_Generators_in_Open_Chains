"""Verify the pre-fix baseline on the reviewed revision. No campaign commands."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

PACKET = Path(__file__).resolve().parent
BASE = json.loads((PACKET / "P05A_2_BASELINE.json").read_text(encoding="utf-8"))


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise SystemExit(reason)


def compare(xml: Path, code: int) -> None:
    require(code == BASE["pytest_exit_code"], f"Unexpected pytest exit {code}")
    require(xml.is_file(), "Missing pytest XML")
    expected = BASE["cases"]
    seen: set[str] = set()
    for case in ET.parse(xml).iter("testcase"):
        name = case.attrib["name"]
        require(name in expected and name not in seen, f"Unexpected case {name}")
        seen.add(name)
        require(
            case.find("error") is None and case.find("skipped") is None,
            f"Error or skip in {name}",
        )
        failures = case.findall("failure")
        row = expected[name]
        require(
            len(failures) == int(row["result"] == "failure"),
            f"Outcome changed for {name}",
        )
        if failures:
            msg = failures[0].get("message", "")
            require(
                msg.startswith(row["message_prefix"]),
                f"Different failure in {name}: {msg}",
            )
    require(seen == set(expected), f"Missing tests {set(expected) - seen}")


def main() -> None:
    root = Path(git("rev-parse", "--show-toplevel")).resolve()
    require(root == Path.cwd().resolve(), "Run from the planar repository root")
    require(
        git("rev-parse", "HEAD") == BASE["source_revision"],
        "Use the pinned baseline checkout only. Do not reset newer work.",
    )
    require(
        not git("status", "--porcelain"),
        "Use a clean baseline checkout. Keep this packet outside it.",
    )
    test = PACKET / BASE["test_file"]
    require(
        hashlib.sha256(test.read_bytes()).hexdigest() == BASE["test_sha256"],
        "Test hash mismatch",
    )
    env = os.environ.copy()
    env["PYTHONPATH"] = os.pathsep.join(
        filter(
            None,
            [
                str(root / "tests/planar_paths"),
                str(root / "src"),
                env.get("PYTHONPATH"),
            ],
        )
    )
    for key in (
        "OMP_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "BLIS_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "MKL_NUM_THREADS",
    ):
        env[key] = "1"
    with tempfile.TemporaryDirectory(prefix="p05a2-baseline-") as tmp:
        xml = Path(tmp) / "pytest.xml"
        env.update(PYTHONDONTWRITEBYTECODE="1", MPLBACKEND="Agg", MPLCONFIGDIR=tmp)
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-p",
            "no:cacheprovider",
            "--tb=short",
            f"--junitxml={xml}",
            str(test),
        ]
        print(" ".join(cmd), flush=True)
        result = subprocess.run(cmd, env=env, check=False)
        print(f"pytest exit {result.returncode}", flush=True)
        compare(xml, result.returncode)
    require(not git("status", "--porcelain"), "Checkout changed during baseline")
    print("BASELINE MATCH | 11 expected failures, 5 controls. Pre-fix only.")


if __name__ == "__main__":
    main()
