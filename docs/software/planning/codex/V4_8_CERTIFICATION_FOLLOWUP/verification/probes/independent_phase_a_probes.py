"""Supplementary synthetic Phase A review controls. Run from the reviewed checkout."""
import copy
from dataclasses import replace
from fractions import Fraction
import json
import math
import runpy
import subprocess
import numpy as np

from inequality_mechanisms.audits import v4_4_artifact as audit
from inequality_mechanisms.experiments.v4.population_campaign_design import population_digest
from inequality_mechanisms.experiments.v4.population_execution_identity import capture_population_environment, execution_identity_issues

velocity = runpy.run_path("tests/v4/test_v4_4_artifact_f44_01.py")
out = {"source": subprocess.check_output(["git", "rev-parse", "HEAD"], text=True).strip(), "records": {}, "projection": {}}

def inspect(name, record):
    try:
        audit.verify_velocity_record(record)
        outcome, why = "certified", None
    except audit.V4_4VerificationUnresolved as exc:
        outcome, why = "unresolved", str(exc)
    except (audit.V4_4ArtifactError, ValueError) as exc:
        outcome, why = "rejected", str(exc)
    out["records"][name] = {"outcome": outcome, "diagnostic": why}

def staged(name, row, field, factor):
    trial = copy.deepcopy(row)
    claims = trial["capability"]
    if field == "ray":
        claims["directional_ray_speed"]["positive_y"] *= factor
    else:
        claims["isotropic_speed"] *= factor
    inspect(name, trial)

for name, matrix in {
    "unit": np.eye(2),
    "permuted": np.array([[0., -(2.0**-39)], [8., 0.]]),
    "cancellation": np.array([[-0.75, -0.5-2**-40], [0.75,0.5]]),
}.items():
    row = velocity["_analytic_row"](matrix)
    inspect(name, row)
    for claim in ("ray","radius"):
        for factor in (0.875, 1.125):
            staged(f"{name}_{claim}_{factor}", row, claim, factor)
for rank, matrix in enumerate((np.zeros((2,2)), np.diag([1.,0.]))):
    row = velocity["_analytic_row"](matrix)
    inspect(f"rank_{rank}_zero_disk",row)
    row["capability"]["isotropic_speed"] = math.ulp(0.0)
    inspect(f"rank_{rank}_invented_disk", row)


for rank,matrix in enumerate((np.zeros((2,2)), np.diag([1.,0.]))):
    row=velocity["_analytic_row"](matrix)
    row["capability"]["directional_ray_speed"]["positive_y"]=1e-12
    inspect(f"rank_{rank}_invented_out_of_range_ray",row)
one=velocity["_analytic_row"](np.eye(2))
for claim in ("ray","radius"):
    for n in (31,33,-63,-65):
        staged(f"binary64_{claim}_{n}_epsilon",one,claim,1+n*np.finfo(float).eps)
row = velocity["_analytic_row"](np.diag([1.,1e-12]))
support = copy.deepcopy(row)
support["capability"]["directional_support"]["positive_y"]=0.
inspect("ancillary_falsified_support",support)

for key in ("ray_jacobian","ray_velocity_corners","velocity_corners"):
    trial = copy.deepcopy(row)
    for point in trial["capability"][key]:
        point[1] = 0.
    inspect("dropped_weak_axis_"+key, trial)


from unittest.mock import patch
from inequality_mechanisms.metrics import velocity as velocity_module
fixture = velocity["_analytic_row"]
named = velocity_module.named_task_directions
epsilon = np.finfo(float).eps
for case, cross in (("underclaim", 0.), ("overclaim",7*epsilon)):
    matrix = np.array([[1.,0.],[cross,3*epsilon]])
    original = fixture(matrix)
    inspect("cardinal_"+case+"_control",original)
    with patch.object(velocity_module, "named_task_directions",lambda x:{**named(x),"positive_x":(1.,7*epsilon)}):
        altered = fixture(matrix)
    inspect("coordinated_cardinal_"+case,altered)
    out["records"]["coordinated_cardinal_"+case].update(true_positive_x_max=original["capability"]["directional_ray_speed"]["positive_x"],altered_max=altered["capability"]["directional_ray_speed"]["positive_x"])
matrix = np.array([[1.,0.],[1.+8*epsilon,5*epsilon]])
base=fixture(matrix)
inspect("canonical_radial_control",base)
with patch.object(velocity_module,"named_task_directions",lambda x:{**named(x),"radial":(1.,1.+8*epsilon)}):
    altered=fixture(matrix)
inspect("coordinated_radial_overclaim",altered)
out["records"]["coordinated_radial_overclaim"].update(true_radial_max=base["capability"]["directional_ray_speed"]["radial"],altered_max=altered["capability"]["directional_ray_speed"]["radial"])
project = runpy.run_path("tests/v4/test_v4_7_population_resource_projection.py")
phase = project["PHASE"]
profiles = project["_profiles"](phase, project["ResourceCosts"](1,0,0,0,1,1,1))
def probe_projection(name, measured, target):
    res=project["_project"]((phase,),measured,execution_identity=target,execution_digest=population_digest(target))
    out["projection"][name]={"status":res["resource_projection_status"],"gaps":sorted({str(cell["profile_gap"]) for cell in res["workload"]}),"cpu_total":res["projected_total_cpu_seconds"]}

identity = project["_identity"]()
probe_projection("synthetic_matching", profiles, identity)
for name, identity_mutation in (
    ("thread",lambda x: x["environment"]["numerical_runtime"]["pools"][0].update(num_threads=2)),
    ("concurrency",lambda x:x.update(workers=2)),
    ("revision",lambda x:x.update(source_revision="1"*40)),
    ("cache",lambda x:x.update(cache_regime="fresh_per_call")),
    ("design",lambda x:x.update(design_digest="4"*64)),
    ("model",lambda x:x["environment"]["processor"].update(model="other")),
):
    target=copy.deepcopy(identity)
    identity_mutation(target)
    probe_projection(name, profiles, target)

for dispatch in ("numpy_matmul","numpy_linalg","scipy_blas","scipy_lapack"):
    target=copy.deepcopy(identity)
    target["environment"]["numerical_runtime"]["dispatch"][dispatch]=[]
    digest=population_digest(target)
    missing=[replace(p,execution_identity=copy.deepcopy(target),work=replace(p.work, execution_digest=digest)) for p in profiles]
    probe_projection("shared_missing_"+dispatch,missing,target)

alternative = [replace(p, work=replace(p.work, representation="uncompressed_json")) for p in profiles]
probe_projection("different_representation",alternative,identity)
live = {**identity,"environment":capture_population_environment()}
out["live_identity_issues"]=execution_identity_issues(live,workers=1)
print(json.dumps(out,indent=2,allow_nan=False))
