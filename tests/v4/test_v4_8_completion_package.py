"""The handoff must reject false completion and mutation of frozen evidence."""

from __future__ import annotations

import copy
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from scripts.check_v4_8_completion_package import (
    MISSION_STATES,
    PACKAGE,
    ROOT,
    check_frozen_paths,
    check_package,
    check_progress,
    git,
)


class CompletionPackageTests(unittest.TestCase):
    def pending_fixture(self) -> tuple[dict, dict]:
        mission = json.loads((ROOT / PACKAGE / "mission.json").read_text())
        progress = {
            "mission_id": mission["mission_id"],
            "mission_state": "package_ready",
            "owner_review": "pending",
            "current_stage": "V4.4",
            "stages": {
                stage["id"]: {
                    "state": "not_started",
                    "completed_work_packages": [],
                    "evidence": [],
                    "gate_records": [],
                    "blockers": [],
                }
                for stage in mission["stages"]
            },
        }
        return mission, progress

    def test_current_package_state_is_consistent(self) -> None:
        self.assertIn(check_package(ROOT), MISSION_STATES)

    def test_review_ready_cannot_hide_unfinished_stages(self) -> None:
        mission, progress = self.pending_fixture()
        progress["mission_state"] = "ready_for_review"
        with self.assertRaisesRegex(ValueError, "requires every stage"):
            check_progress(ROOT, mission, progress)

    def test_stage_cannot_complete_without_prerequisite(self) -> None:
        mission, progress = self.pending_fixture()
        progress["stages"]["V4.5"]["state"] = "internally_complete"
        with self.assertRaisesRegex(ValueError, "Incomplete prerequisite"):
            check_progress(ROOT, mission, progress)

    def test_frozen_descendants_reject_working_and_committed_mutations(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v48-package-test-") as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            git(root, "config", "user.email", "test@example.invalid")
            git(root, "config", "user.name", "Package test")
            git(root, "config", "commit.gpgsign", "false")
            result = root / "results/frozen/nested/record.json"
            result.parent.mkdir(parents=True)
            result.write_text('{"value": 1}\n')
            git(root, "add", "results")
            git(root, "commit", "-qm", "fixture")
            mission = {
                "base_commit": git(root, "rev-parse", "HEAD"),
                "protected_roots": [
                    {
                        "path": "results/frozen",
                        "baseline_git_tree": git(
                            root, "rev-parse", "HEAD:results/frozen"
                        ),
                    }
                ],
                "frozen_contracts": [],
            }
            check_frozen_paths(root, mission)
            result.write_text('{"value": 2}\n')
            with self.assertRaisesRegex(ValueError, "Working/index"):
                check_frozen_paths(root, mission)
            git(root, "add", "results")
            git(root, "commit", "-qm", "forbidden mutation")
            with self.assertRaisesRegex(ValueError, "Committed frozen"):
                check_frozen_paths(root, mission)

    def test_frozen_roots_reject_extra_files_but_allow_new_siblings(self) -> None:
        with tempfile.TemporaryDirectory(prefix="v48-package-test-") as directory:
            root = Path(directory)
            subprocess.run(["git", "init", "-q", str(root)], check=True)
            git(root, "config", "user.email", "test@example.invalid")
            git(root, "config", "user.name", "Package test")
            git(root, "config", "commit.gpgsign", "false")
            frozen = root / "results/frozen"
            frozen.mkdir(parents=True)
            (frozen / "record.json").write_text("{}\n")
            git(root, "add", "results")
            git(root, "commit", "-qm", "fixture")
            mission = {
                "base_commit": git(root, "rev-parse", "HEAD"),
                "protected_roots": [
                    {
                        "path": "results/frozen",
                        "baseline_git_tree": git(
                            root, "rev-parse", "HEAD:results/frozen"
                        ),
                    }
                ],
                "frozen_contracts": [],
            }
            sibling = root / "results/new_run"
            sibling.mkdir()
            (sibling / "record.json").write_text("{}\n")
            check_frozen_paths(root, mission)
            (frozen / "new.json").write_text("{}\n")
            with self.assertRaisesRegex(ValueError, "New files inside frozen"):
                check_frozen_paths(root, mission)
            tampered = copy.deepcopy(mission)
            tampered["protected_roots"][0]["baseline_git_tree"] = "0" * 40
            with self.assertRaisesRegex(ValueError, "Baseline inventory"):
                check_frozen_paths(root, tampered)


if __name__ == "__main__":
    unittest.main()
