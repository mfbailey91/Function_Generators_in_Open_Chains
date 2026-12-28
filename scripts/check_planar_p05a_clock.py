#!/usr/bin/env python3
"""Reproduce the prospective P05A clock and small signed-loss controls."""

import json
from pathlib import Path

from inequality_mechanisms.experiments.planar_paths.p05a_clock import check_clock_design

if __name__ == "__main__":
    print(
        json.dumps(
            check_clock_design(Path(__file__).resolve().parents[1]), sort_keys=True
        )
    )
