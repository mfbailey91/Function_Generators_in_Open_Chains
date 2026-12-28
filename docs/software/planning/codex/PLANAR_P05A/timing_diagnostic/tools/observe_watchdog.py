"""Fixed local process-lifetime and watchdog exercises. Does not import numerical models."""
from __future__ import annotations

import json
import os
import signal
import sys
import tempfile
import time
from pathlib import Path

repo = Path(sys.argv[1]).resolve(strict=True)
sys.path[:0] = [str(repo), str(repo / "src")]
from scripts import profile_planar_p05a_execution as profile

allocation = r"""
import mmap
import os
import sys
import time

def allocate(mib):
    size = mib * 2**20
    region = mmap.mmap(-1, size)
    for offset in range(0, size, mmap.PAGESIZE):
        region[offset] = 1
    return region
"""

lifetime = allocation + r"""
import json
import resource
known = allocate(24)
started = time.monotonic_ns()
brief = os.fork()
if brief == 0:
    burst = allocate(4)
    os._exit(0)
_, _, brief_usage = os.wait4(brief, 0)
brief_ns = time.monotonic_ns() - started
longer = os.fork()
if longer == 0:
    burst = allocate(8)
    time.sleep(.25)
    os._exit(0)
os.waitpid(longer, 0)
print("P05A_EXECUTION " + json.dumps({
    "root_pid": os.getpid(),
    "root_payload_bytes": 24 * 2**20,
    "brief_child_pid": brief,
    "brief_child_payload_bytes": 4 * 2**20,
    "brief_child_kernel_rss": brief_usage.ru_maxrss,
    "brief_child_spawn_to_reap_ns": brief_ns,
    "longer_child_pid": longer,
    "longer_child_payload_bytes": 8 * 2**20,
}))
"""

force = allocation + r"""
import json
child = os.fork()
if child == 0:
    time.sleep(.12)
    burst = allocate(40)
    time.sleep(4)
    os._exit(0)
print("P05A_EXECUTION " + json.dumps({
    "root_pid": os.getpid(),
    "child_pid": child,
    "child_payload_bytes": 40 * 2**20,
}), flush=True)
os.waitpid(child, 0)
"""

ps = "/bin/ps"
with tempfile.TemporaryDirectory(prefix="p05a-bounded-watchdog-", dir="/private/tmp") as dirname:
    scratch = Path(dirname)
    for sub in ("lifetime", "force"):
        (scratch / sub).mkdir()
    live = profile._profile(["-c", lifetime], scratch, os.environ, scratch / "lifetime", 5, ps)
    full_threshold = profile._EARLY_RSS_BYTES
    profile._EARLY_RSS_BYTES = 48 * 2**20
    stopped = profile._profile(["-c", force], scratch, os.environ, scratch / "force", 3, ps)

life_note = live["capture"]["stdout"]["fixture_receipts"][0]
stop_note = stopped["capture"]["stdout"]["fixture_receipts"][0]
brief_observed = life_note["brief_child_pid"] in live["observed_pids"]
longer_observed = life_note["longer_child_pid"] in live["observed_pids"]
child_observed = stop_note["child_pid"] in stopped["observed_pids"]
# Only evidence about these known PIDs is claimed. Reap confirms the fixture;
# the separate process table checks the requested child PID after fixture reap.
deadline = time.monotonic() + 2
remaining = [stop_note["root_pid"], stop_note["child_pid"]]
while remaining and time.monotonic() < deadline:
    table = profile._process_table(ps)
    remaining = [pid for pid in remaining if pid in table]
    if remaining:
        time.sleep(.02)

passed = (
    live["case_status"] == "passed" and longer_observed and child_observed
    and stopped["returncode"] == -signal.SIGKILL
    and "sampled_rss" in stopped["stop_reasons"] and not remaining
)
print(json.dumps({
    "purpose": "bounded_nonscientific_local_watchdog_exercises",
    "criterion_met": passed,
    "wrapper_rss_threshold_bytes_for_forced_stop": profile._EARLY_RSS_BYTES,
    "normal_profiler_rss_threshold_bytes": full_threshold,
    "quick_child_seen_by_poll": brief_observed,
    "longer_child_seen_by_poll": longer_observed,
    "forced_child_seen_by_poll": child_observed,
    "known_pids_remaining_after_force": remaining,
    "cases": {"bounded_bursts": live, "force_stop": stopped},
    "hard_whole_tree_rss_bound": None,
}, indent=2, sort_keys=True, allow_nan=False))
raise SystemExit(0 if passed else 1)
