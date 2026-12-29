"""Test only the read-only handoff checker. No project code, workers or experiments."""
import argparse
import copy
import csv
import json
from pathlib import Path
import runpy
import tempfile

HERE = Path(__file__).resolve().parent
c = runpy.run_path(str(HERE / "check_scope.py"))
check = c["require"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--repo", required=True, type=Path)
    repo = ap.parse_args().repo
    spec = json.loads(c["pin"](HERE / "design.json", c["SPEC"]))
    plans = c["build"](repo, spec)
    for fn,(head,data) in plans.items():
        check(c["render"](head,data)==(HERE/fn).read_bytes(), f"roster mismatch {fn}")
    head,data = plans["fresh_keys.csv"]
    b,r = data[:24],data[24:]
    check([k[-1] for k in b] == [256]*12 + [128]*12, "dispatch order changed")
    check(all(k[-1]=="" for k in r), "primary clock present")
    check(len({tuple(x[2:5]) for x in r})==24 and len({tuple(x[3:5]) for x in r})==8, "replication")
    check(len({tuple(x[2:5]) for x in b})==1, "B task scope grew")
    limits=spec["proposed_limits"]
    for stage in ("B","R"):
        lim=limits[stage]
        for unit in ("cpu_h","wall_h"):
            check(lim["total_"+unit]==3*lim["each_of_three_phases_"+unit]+lim["other_"+unit],"bad resource sum")
    for name, v in spec["published"].items():
        check(v["member_count"]=={"v6":104,"study_a":68}[name],"reference inventory")
    def reject(test, why):
        try:
            test()
        except ValueError:
            print("REJECTED",why)
            return
        raise RuntimeError(f"unexpected acceptance: {why}")
    with tempfile.TemporaryDirectory() as tmp:
        folder=Path(tmp)
        def probe(header, rows, expected, fields=head, filename="test.csv"):
            file=folder/filename
            file.write_bytes(c["render"](header,rows))
            c["coverage"](file,fields,expected)
        for label,group in (("B",b),("R",r),("both",data)):
            probe(head,list(reversed(group)),group,filename="fixture_"+label+".csv")
        cc,ctrl=plans["control_keys.csv"]
        probe(cc,ctrl,ctrl,cc,"fixture_controls.csv")
        reject(lambda:probe(head,b[1:],b),"missing timed result")
        reject(lambda:probe(head,b[:-1]+[b[0]],b),"duplicate timed result")
        reject(lambda:probe(head,b+[tuple(plans["timed_references.csv"][1][0][:len(head)])],b),"reference as fresh")
        reject(lambda:probe(head,[b[0][:-1]+(512,)]+b[1:],b),"fresh 512")
        reject(lambda:probe(head,[b[0][:4]+("application_001",)+b[0][5:]]+b[1:],b),"wrong task")
        reject(lambda:probe(head,[r[0][:-1]+(256,)]+r[1:],r),"clock in R")
        reject(lambda:probe(head,[r[0][:-3]+(129,32,"")]+r[1:],r),"extra 129 grid")
        reject(lambda:probe(head,[b[0]+("extra",)]+b[1:],b),"surplus cell")
        reject(lambda:probe(head,[b[0][:-1]]+b[1:],b),"missing cell")
        reject(lambda:probe(head+["arm_id"],b,b),"duplicate header")
        reject(lambda:probe(cc,ctrl[:-1],ctrl,cc),"missing control bundle")
        file=folder/"copy"
        file.write_bytes((HERE/"design.json").read_bytes()+b" ")
        reject(lambda:c["pin"](file,c["SPEC"]),"altered proposal")
        for which in ["v6","study_a"]:
            bad=copy.deepcopy(spec)
            bad["published"][which]["index_sha256"]="0"*64
            reject(lambda:c["build"](repo,bad),"wrong archive index "+which)
    print("PASS: design, baseline keys, four valid synthetic inventories and 14 negative controls. No scientific credit.")


if __name__=="__main__":
    main()
