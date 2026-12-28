"""Check pre-fix behavior on a clean cbe52ac4 checkout with no campaign writes."""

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
BASE = json.loads((PACKET / "P05A_4_BASELINE.json").read_text(encoding="utf-8"))


def require(ok: bool, reason: str) -> None:
    if not ok:
        raise SystemExit(reason)


def git(*args: str) -> str:
    return subprocess.check_output(["git", *args], text=True).strip()


def compare(xml: Path, code: int) -> None:
    require(code == BASE["expected_pytest_exit"], f"Unexpected pytest exit {code}")
    require(xml.is_file(), "Missing pytest XML")
    expected = BASE["expected_failure_message_or_null_for_pass"]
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
        require(
            len(failures) == int(expected[name] is not None),
            f"Outcome changed for {name}",
        )
        if failures:
            lines = failures[0].get("message", "").splitlines()
            require(
                bool(lines) and lines[0] == expected[name],
                f"Different failure in {name}",
            )
    require(seen == set(expected), f"Missing tests {set(expected) - seen}")


def main() -> None:
    root = Path(git("rev-parse", "--show-toplevel")).resolve()
    require(root == Path.cwd().resolve(), "Run from the planar repository root")
    require(
        git("rev-parse", "HEAD") == BASE["source_revision"],
        "Use a separate clean checkout of the review revision. Never reset newer work.",
    )
    require(not git("status", "--porcelain"), "Use a clean baseline checkout")
    require(
        not PACKET.is_relative_to(root), "Keep the external packet outside the repo"
    )
    files = sorted(PACKET.glob("test_*.py"))
    require(
        {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
        == BASE["test_sha256"],
        "Review suite changed",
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
    for k in ("OMP", "MKL", "OPENBLAS", "BLIS", "NUMEXPR"):
        env[k + "_NUM_THREADS"] = "1"
    with tempfile.TemporaryDirectory(prefix="p05a4-check-") as tmp:
        xml = Path(tmp) / "results.xml"
        env.update(
            PYTHONDONTWRITEBYTECODE="1",
            MPLBACKEND="Agg",
            MPLCONFIGDIR=tmp,
            VECLIB_MAXIMUM_THREADS="1",
        )
        cmd = [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-s",
            "-p",
            "no:cacheprovider",
            "--tb=short",
            f"--junitxml={xml}",
            *map(str, files),
        ]
        print(" ".join(cmd), flush=True)
        code = subprocess.run(cmd, env=env, check=False).returncode
        print(f"pytest exit {code}", flush=True)
        compare(xml, code)
    require(not git("status", "--porcelain"), "Checkout changed during baseline")
    print(
        "PRE-FIX BASELINE MATCH | 8 expected failures, 13 passes. No launch decision."
    )


if __name__ == "__main__":
    main()
