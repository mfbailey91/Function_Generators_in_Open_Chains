"""Verify Block E against retained evidence and reject altered qualification rows."""

from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from runpy import run_path
from tempfile import TemporaryDirectory
from typing import Any


def altered_columns(report: dict[str, Any]) -> None:
    report["workload_applicability"][0]["work"]["phase_columns"].reverse()


def missing_observation(report: dict[str, Any]) -> None:
    report["workload_applicability"][0]["observations"].pop()


def changed_denominator(report: dict[str, Any]) -> None:
    report["workload_applicability"][0]["planned_attempts"] -= 1


def unearned_bound(report: dict[str, Any]) -> None:
    report["workload_applicability"][0]["qualified_completion_bound"] = 1


def main() -> None:
    repo = Path.cwd()
    script = run_path(str(repo / "scripts/generate_v4_7_budget_profile.py"))
    root = repo / "results/v4_review/v4_7_fine_budget_profile_e"
    launch = script["read_population_json"](root / "launch.json")
    auditor = script["_load_auditor"](repo)
    inspect = script["_inspect_e"]
    report = inspect(repo, root, launch, auditor)
    assert len(report["workload_applicability"]) == 39
    print("Retained qualification matched all 39 recomputed rows.")

    mutations: tuple[Callable[[dict[str, Any]], None], ...] = (
        altered_columns,
        missing_observation,
        changed_denominator,
        unearned_bound,
    )
    with TemporaryDirectory(prefix="v48_qualification_regression_") as scratch:
        copy_root = Path(scratch).resolve()
        for mutate in mutations:
            changed = deepcopy(report)
            mutate(changed)
            (copy_root / "qualification.json").write_text(script["strict_json"](changed))
            try:
                inspect(repo, copy_root, launch, auditor)
            except script["ProfileBudgetError"] as error:
                assert str(error) == (
                    "qualification changed the workload applicability matrix"
                )
                print(f"Rejected {mutate.__name__}.")
            else:
                raise AssertionError(f"Readback accepted {mutate.__name__}.")


if __name__ == "__main__":
    main()
