"""Read-only planning checks. Execute from the clean planar repository with Python 3.11."""
import argparse
import hashlib
import importlib.metadata
import json
import os
from pathlib import Path
import platform
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

PACK = Path(__file__).resolve().parent
OLD = PACK / "P05A_4_REVIEW_6e459d35"
BASE = "6e459d35f7b8487be3e42544e1ce6c64c061abea"
PLAN = Path("docs/software/planning/codex/PLANAR_P05A")
ROOT = Path.cwd().resolve()


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def git(*args):
    return subprocess.check_output(["git", *args], text=True).strip()


def verify(folder):
    seen = set()
    for line in (folder / "SHA256SUMS").read_text().splitlines():
        sha, name = line.split(maxsplit=1)
        p = folder / name
        require(p.resolve().is_relative_to(folder) and not p.is_symlink(), name)
        require(p.is_file() and p.resolve() not in seen, "Missing or duplicate " + name)
        require(hashlib.sha256(p.read_bytes()).hexdigest() == sha, "Changed " + name)
        seen.add(p.resolve())
    return len(seen)


def cases(file):
    data = {}
    for case in ET.parse(file).iter("testcase"):
        name = case.attrib["name"]
        require(name not in data, "Repeated test " + name)
        require(case.find("error") is None and case.find("skipped") is None, name)
        failure = case.find("failure")
        data[name] = None if failure is None else failure.attrib["message"].splitlines()[0]
    return data


def signature(s):
    if s is None:
        return s
    # Only the retained-byte reading can vary with journal field widths.
    return re.sub(r"^AssertionError: assert [0-9]+ >= 100000$", "retained below 100000", s)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "baseline", "candidate"))
    mode = parser.parse_args().mode
    print("Verified packet files", verify(PACK), "and original checks", verify(OLD))
    require(Path(git("rev-parse", "--show-toplevel")).resolve() == ROOT, "Start at repository root")
    require(not PACK.is_relative_to(ROOT), "Extract the packet outside the checkout")
    require(not git("status", "--porcelain"), "Use a clean checkout")
    revision = git("rev-parse", "HEAD")
    if mode == "baseline":
        require(revision == BASE, "Use a separate clean copy of " + BASE)
    else:
        git("merge-base", "--is-ancestor", BASE, "HEAD")
        if mode == "candidate":
            require(revision != BASE, "Candidate must contain later commits")
    versions = {"numpy": "2.4.6", "scipy": "1.17.1", "threadpoolctl": "3.6.0", "pytest": "9.1.1"}
    require(platform.python_version() == "3.11.15", "Expected Python 3.11.15")
    for key, version in versions.items():
        require(importlib.metadata.version(key) == version, f"Expected {key} {version}")
    require(not Path(tempfile.gettempdir()).resolve().is_relative_to(ROOT), "Use external temporary storage")
    out = Path(tempfile.mkdtemp(prefix="p05a5-" + mode + "-"))
    print("Source", revision, "branch", git("branch", "--show-current"), "logs", out, flush=True)
    env = dict(os.environ)
    env.update({k + "_NUM_THREADS": "1" for k in ["OMP", "OPENBLAS", "MKL", "BLIS", "NUMEXPR"]})
    env.update(VECLIB_MAXIMUM_THREADS="1", PYTHONDONTWRITEBYTECODE="1",
               MPLBACKEND="Agg", MPLCONFIGDIR=str(out / "mpl"))
    env["PYTHONPATH"] = os.pathsep.join(filter(None, [
        str(ROOT / "tests/planar_paths"), str(ROOT / "src"), env.get("PYTHONPATH")]))
    log = {"revision": revision, "mode": mode, "versions": versions, "commands": []}

    def run(label, *args):
        cmd = [sys.executable, "-B", *map(str, args)]
        workdir = OLD / 'checks' if mode != 'status' else ROOT
        with (out / (label + ".log")).open("w") as standard, (out / (label + ".err")).open("w") as errors:
            status = subprocess.run(cmd, stdout=standard, stderr=errors, env=env, cwd=workdir).returncode
        log["commands"].append({"command": cmd, "exit_code": status})
        (out / "commands.json").write_text(json.dumps(log, indent=2) + "\n")
        return status

    if mode == "status":
        require(run("state", "scripts/check_planar_p05a_candidate.py") == 0, "Inspect state.err")
        require(run("bounds", PLAN / "qualification_04/verification/review_bounds.py") == 0,
                "Inspect bounds.err. Replace the historical worksheet when deployment inputs change.")
        state = json.loads((out / "state.log").read_text())
        bounds = json.loads((out / "bounds.log").read_text())
        print(state["runs"], state["scientific_status"], state["numerical_gate"])
        for key, row in bounds.items():
            print(key, row["execution_identity_issues"], row["review_status"],
                  "residual bytes", row["residual_capacity_bytes"])
        print("Diagnostic only. No launch authority. Exit zero indicates successful inspection.")
    else:
        roster = json.loads((OLD / "evidence/review_outcomes.json").read_text())
        require(sum(map(len, roster.values())) == 23, "Unexpected reference case count")
        changed = []
        for label in ("diagnostic", "custody", "limits"):
            xml = out / (label + ".xml")
            code = run(label, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider",
                       "--tb=short", "--junitxml", xml, f"test_review_{label}.py")
            require(code in (0, 1) and xml.exists(), "Infrastructure failure in " + label)
            actual = cases(xml)
            reference = cases(OLD / "evidence" / xml.name)
            require(set(actual) == set(reference) == set(roster[label]), "Changed test list " + label)
            failures = sum(s is not None for s in actual.values())
            require(code == int(failures > 0), "Unexpected pytest exit in " + label)
            print(label, len(actual) - failures, "passed", failures, "failed", flush=True)
            for key, observed in actual.items():
                expected = reference[key] if mode == "baseline" else None
                if signature(observed) == signature(expected):
                    continue
                if (mode == "baseline" and key == "test_exit_between_polls[0.006]"
                        and observed is None):
                    print("Scheduling-sensitive wall control passed early. Record separately.")
                else:
                    changed.append([key, expected, observed])
        require(not changed, "Unexpected results\n" + json.dumps(changed, indent=2))
        print("Matched", mode, "expectations. Inspect raw logs for the intended causes.")
    require(revision == git("rev-parse", "HEAD") and not git("status", "--porcelain"),
            "Repository changed during checks")


if __name__ == "__main__":
    main()
