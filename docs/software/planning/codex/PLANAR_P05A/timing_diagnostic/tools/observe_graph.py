"""Read-only graph reconstruction. No runtime scope, search, or archive methods."""
import json
from pathlib import Path
import resource
import subprocess
import sys
import time

resource.setrlimit(resource.RLIMIT_CPU, (180, 181))
resource.setrlimit(resource.RLIMIT_FSIZE, (1_048_576, 1_048_576))
repo = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(repo / "src"))
started = time.monotonic()

from inequality_mechanisms.audits.p05a_memory import verified_historical_dimensions
from inequality_mechanisms.experiments.planar_paths.acceptance import AttemptKey, RefinementSetting
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_protocol import load_p05a_protocol

run = "p05a_probe_timing_v1"
root = repo / "results/planar_paths/planar_2r_p05a_v1" / run
assert not root.exists()
revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=repo, text=True).strip()
dirty = bool(subprocess.check_output(["git", "--no-optional-locks", "status", "--porcelain"], cwd=repo))
protocol = load_p05a_protocol(repo)
history = verified_historical_dimensions(repo, run)
resolve = ExpectedGraphCache(repo, protocol)
shape = RefinementSetting(65, 32, 512)
key = AttemptKey(
    "span_j1_175_j2_175", "application", "application_000", "fourbar", "historical_b",
    "timed_loss",
)
before_build = time.monotonic()
graph = resolve(key, shape)
built = time.monotonic()
usage = resource.getrusage(resource.RUSAGE_SELF)
descendants = resource.getrusage(resource.RUSAGE_CHILDREN)
nodes = len(graph.arrays["q"])
edges = len(graph.arrays["directed_edges"])
assert (nodes, edges) == (history.nodes, history.directed_edges)
assert not root.exists()
print(json.dumps({
    "revision": revision, "dirty": dirty, "shape": [65, 32, 512],
    "graph_identity": graph.identity, "nodes": nodes, "directed_edges": edges,
    "historical_b_directed_edges": int(graph.arrays["b_edges"].sum()),
    "array_bytes": {name: int(value.nbytes) for name, value in graph.arrays.items()},
    "setup_wall_seconds": before_build-started, "graph_wall_seconds": built-before_build,
    "user_cpu_seconds": usage.ru_utime, "system_cpu_seconds": usage.ru_stime,
    "reaped_child_cpu_seconds": descendants.ru_utime + descendants.ru_stime,
    "self_peak_rss_bytes_darwin": usage.ru_maxrss,
}, indent=2, sort_keys=True))
