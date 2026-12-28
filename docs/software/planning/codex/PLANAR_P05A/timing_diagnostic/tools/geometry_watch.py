"""Apply a conservative early stop to geometry-only preparation."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

base = Path(__file__).resolve().parent
tag, checkout, wall_limit_arg = sys.argv[1:]
wall_seconds = int(wall_limit_arg)
if wall_seconds <= 0 or Path(tag).name != tag:
    raise ValueError("Use a positive wall limit and an ordinary receipt name")
python = os.environ["P05A_TIMING_PYTHON"]
env = {**os.environ, **dict.fromkeys((
    "OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS",
    "NUMEXPR_NUM_THREADS", "BLIS_NUM_THREADS",
), "1")}
started = time.monotonic()
max_observed = 0
samples = 0
reason = None
with (base / f"{tag}.json").open("x") as out, (base / f"{tag}.stderr").open("x") as err:
    child = subprocess.Popen(
        [python, "-I", "-B", str(base / "observe_graph.py"), checkout],
        env=env, stdout=out, stderr=err, start_new_session=True,
    )
    try:
        while child.poll() is None:
            state = subprocess.run(["/bin/ps", "-axo", "pgid=,rss="], capture_output=True, text=True, check=True, timeout=2)
            values = [
                int(rss) * 1024 for pgid, rss in re.findall(r"(\d+)\s+(\d+)", state.stdout)
                if int(pgid) == child.pid
            ]
            max_observed = max(max_observed, sum(values))
            samples += 1
            if time.monotonic()-started >= wall_seconds or max_observed > 512 * 1024**2:
                reason = "wall_or_sampled_rss"
                break
            time.sleep(0.05)
    finally:
        if child.poll() is None:
            os.killpg(child.pid, signal.SIGKILL)
        status = child.wait(timeout=5)
(base / f"{tag}-watch.json").write_text(json.dumps({
    "status": status, "early_stop": reason, "max_observed_group_rss_bytes": max_observed,
    "samples": samples, "wall_seconds": time.monotonic()-started,
    "cpu_rlimit_soft_and_hard_seconds": [180, 181], "wall_limit_seconds": wall_seconds,
    "sampled_rss_stop_bytes": 512 * 1024**2,
}, indent=2) + "\n")
raise SystemExit(0 if status == 0 else 1)
