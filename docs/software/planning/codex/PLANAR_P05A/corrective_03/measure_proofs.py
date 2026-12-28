"""Log software-only verification counters for the maintained native miniature."""
import json
import subprocess

from test_p05a2_graph import REPO, graphs
from inequality_mechanisms.experiments.planar_paths.acceptance import AttemptKey, RefinementSetting
from inequality_mechanisms.experiments.planar_paths.loss_study import nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraphCache
from inequality_mechanisms.experiments.planar_paths.p05a_timing_proof import TimingVerifier, timing_proof_event

native=graphs.__wrapped__()
output=[]
resolver=ExpectedGraphCache(REPO,native.protocol)
timing=TimingVerifier()
setting=RefinementSetting(5,4,16)
for obs in (native.reference,native.other_case):
    for row in obs["timed_results"]:
        name="timed_loss" if row["policy"]=="with_waits" else "timed_loss_no_wait"
        key=AttemptKey(obs["case_id"],obs["bank_id"],obs["task_id"],row["arm_id"],row["domain"],name)
        graph=resolver(key,setting)
        proof=timing.prove(graph,key,horizon=16,tick_duration=row["tick_duration"],model=nominal_loss_model(native.protocol.config))
        assert proof.complete and row["loss"]==proof.certified and row["optimistic_loss"]==proof.optimistic
        output.append(timing_proof_event(graph,key,16,proof)|{
            "certified":proof.certified,"optimistic":proof.optimistic,
            "minimum_hops":proof.minimum_hops,"eligible_edges":proof.eligible_edges,
            "edge_samples":4,"grid_n":5,"node_count":graph.identity["node_count"],
        })
assert len(output)==24
print(json.dumps({
    "source_revision":subprocess.check_output(["git","rev-parse","HEAD"],text=True).strip(),
    "scope":"isolated_native_software_controls",
    "command":"python -B measure_proofs.py",
    "examples":output,
},indent=2))
