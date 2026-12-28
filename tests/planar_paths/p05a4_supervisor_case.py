"""Run one real supervisor scenario with a fresh lifetime RSS high-water mark."""

import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import pytest


def run_supervisor_case(
    request: pytest.FixtureRequest, tmp_path: Path, module: str
) -> None:
    # The production meter must retain the OS process high-water mark.
    # A pooled test parent can have already exceeded the hard stop before
    # this scenario starts. Give each supervisor its own interpreter.
    scenario = Path(__file__).with_name(module)
    report = tmp_path / "supervisor.xml"
    name = request.node.name
    subprocess.run(
        [
            sys.executable,
            "-B",
            "-m",
            "pytest",
            "-q",
            "-s",
            "--tb=short",
            "-p",
            "no:cacheprovider",
            f"--basetemp={tmp_path / 'child'}",
            f"--junitxml={report}",
            f"{scenario}::{name}",
        ],
        cwd=scenario.parents[2],
        check=True,
    )
    # A skip, empty selection or a second scenario is never a pass.
    cases = list(ElementTree.parse(report).iter("testcase"))
    assert len(cases) == 1 and cases[0].get("name") == name
    assert all(x.tag not in {"skipped", "failure", "error"} for x in cases[0])
