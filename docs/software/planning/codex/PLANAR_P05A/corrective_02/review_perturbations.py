"""Run against the native small software fixture from the planar checkout."""
import json
import math
import sys
from pathlib import Path
from copy import deepcopy
from dataclasses import replace
from types import SimpleNamespace

import numpy as np

sys.path.insert(0, str(Path.cwd() / "tests/planar_paths"))

from test_p05a2_graph import graphs, REPO, CASE_095
from test_p05a1_stationary import _fixture
from inequality_mechanisms.experiments.planar_paths.acceptance import Attempt, AttemptKey, RefinementSetting
from inequality_mechanisms.experiments.planar_paths.calibration_batches import execution_for_row
from inequality_mechanisms.experiments.planar_paths.calibration_probe import _loss_observations
from inequality_mechanisms.experiments.planar_paths.loss_study import StreamedTiming, evaluate_loss_task, nominal_loss_model
from inequality_mechanisms.experiments.planar_paths.p05a_calibration import _read_attempt, bound_raw_attempt
from inequality_mechanisms.experiments.planar_paths.p05a_graph import ExpectedGraph, ExpectedGraphCache, GraphGeometry, graph_identity
from inequality_mechanisms.experiments.planar_paths.p05a_operands import canonical_bytes, digest_operands, execution_operand
from inequality_mechanisms.metrics.quasistatic_losses import prepare_loss_constraints

def raw_read(protocol, attempt, execution, resolve, phase):
    raw=bound_raw_attempt(attempt, execution=execution, binding_sha256="1"*64, phase=phase)
    return _read_attempt(json.loads(canonical_bytes(raw)), protocol=protocol,
            bound_sha256="1"*64, phase=phase, resolve_graph=resolve)

def moving():
    data=graphs.__wrapped__()
    observation=data.reference
    key=AttemptKey(CASE_095,"neutral","neutral_000","identity_on_shared_q","historical_b","timed_loss")
    setting=RefinementSetting(5,4,16)
    native=next(a for a in data.bind(observation) if a.key == key)
    resolve=ExpectedGraphCache(REPO,data.protocol)
    true_row=next(r for r in observation["timed_results"] if r["arm_id"]==key.arm_id and r["domain"]==key.domain_id and r["policy"]=="with_waits")
    good=raw_read(data.protocol, native, execution_for_row(observation,true_row,key), resolve,"generation")
    assert good == native
    bad=deepcopy(true_row)
    graph=resolve(key,setting)
    start=graph.identity["start"]
    q=graph.arrays["q"]
    load=prepare_loss_constraints(graph.arms[key.arm_id],q[[start]],q[[start]],graph.identity["direction"],
                                 nominal_loss_model(data.protocol.config),edge_n_samples=graph.identity["edge_samples"]).evaluate(bad["tick_duration"])
    copper=float(load.copper[0])
    index=next(i for i,s in enumerate(bad["steps"]) if s["edge_index"] is None)
    displaced=bad["steps"].pop(index)
    assert copper>0 and displaced["loss"]==0 and displaced["arrival_tick"] - displaced["depart_tick"] == 1
    for step in bad["steps"][:index]:
        step["depart_tick"] += 1
        step["arrival_tick"] += 1
    bad["steps"].insert(0, {"source":start,"target":start,"depart_tick":0,"arrival_tick":1,
                         "edge_index":None,"loss":copper,"power_terms":[copper,0.0,0.0,0.0],
                         "rate_upper":load.rate_upper[0].tolist(),"effort_upper":load.effort_upper[0].tolist()})
    bad["q_vertices"]=q[[start,*(s["target"] for s in bad["steps"])]].tolist()
    bad["loss"]=math.fsum(s["loss"] for s in bad["steps"])
    bad["copper"]=math.fsum(s["power_terms"][0] for s in bad["steps"])
    assert bad["loss"] > true_row["loss"]
    bad["optimistic_loss"]=bad["loss"]
    print("native timed optimum:", good.status, good.value)
    for phase in ("generation","independent_replay"):
        try:
            a=raw_read(data.protocol,replace(native,value=bad["loss"]),execution_for_row(observation,bad,key),resolve,phase)
            print("higher-cost path with claimed optimum:",phase,a.status,a.value)
        except ValueError as exc:
            print("higher-cost path rejected:",phase,exc)

    bad=deepcopy(true_row)
    bad.update(status="infeasible",loss=None,optimistic_loss=None,move_ticks=None,wait_ticks=None,steps=[],q_vertices=[])
    bad["reachability"].update(reason="structural_tick_shortage",certified_exact_horizon=False,optimistic_exact_horizon=False)
    claimed=replace(native,status="structural_resolution_failure",value=None,feasible=None,reason="structural_tick_shortage")
    for phase in ("generation","independent_replay"):
        try:
            a=raw_read(data.protocol,claimed,execution_for_row(observation,bad,key),resolve,phase)
            print("false structural failure:",phase,a.status,a.value,bad["reachability"]["optimistic_minimum_hops"])
        except ValueError as exc:
            print("false structural failure rejected:",phase,exc)

def stationary():
    q, arm, task, arrays, config=_fixture(0.25)
    arms={arm.mechanism_id:arm}
    arrays["axial_edges"]=np.ones(len(arrays["directed_edges"]),dtype=bool)
    case_id,bank_id="isolated_case","isolated_bank"
    frozen={"task_id":task.task_id,"q_start":list(q),"q_goal":list(q),"direction":list(task.direction)}
    bank={"banks":[{"bank_id":bank_id,"tasks":[frozen]}],"geometry_digest":"b"*64,"sha256":digest_operands(frozen)}
    protocol=SimpleNamespace(config=config,task_bank=bank,domain=lambda _c,_d:task.domain)
    geometry=GraphGeometry(case_id,"a"*64,bank["geometry_digest"],"c"*64,bank["sha256"],arms)
    graph=graph_identity(geometry,arrays,bank_id=bank_id,task=task,grid_n=5,edge_samples=16)
    expected=ExpectedGraph(graph,arrays,arms)
    measured=evaluate_loss_task(arrays,arms,task,config,edge_n=16,ticks=128,sensitivities=False,timelines=False,timing_engine=StreamedTiming())
    _,timed=_loss_observations(measured,tuple(arms),q=arrays["q"])
    row=next(item for item in timed if item["policy"]=="with_waits")
    key=AttemptKey(case_id,bank_id,task.task_id,row["arm_id"],row["domain"],"timed_loss")
    setting=RefinementSetting(5,16,128)
    claimed=Attempt(key,setting,"d"*64,"zero_motion",True,0.0, reason="certified_stationary")
    def read(candidate,phase):
        return raw_read(protocol,claimed,execution_operand(key,row=candidate,graph=graph,task=frozen),
                        lambda unused_key,unused_setting:expected,phase)
    assert read(row,"generation") == claimed
    bad=deepcopy(row)
    bad.update(copper=999.0,actuator_travel=123.0,shaft_work=-20.0,power_residual=50.0)
    for phase in ("generation","independent_replay"):
        try:
            a=read(bad,phase)
            print("zero-motion with contradictory components:",phase,a.status,a.value,bad["copper"])
        except ValueError as exc:
            print("zero-motion components rejected:",phase,exc)

moving()
stationary()
