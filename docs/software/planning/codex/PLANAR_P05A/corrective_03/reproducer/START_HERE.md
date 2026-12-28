# P05A.3 | Start here

Extract this package outside the repository. Give Codex the extracted directory and the following instruction.

> Implement P05A.3 from P05A_3_CODEX_PLAN.md in this directory on the existing codex/planar-load-paths worktree for draft PR #35. Verify the checksums and pinned baseline before edits. Work continuously through E0–E6 with independent timing and recovery review. Repair the synthetic positive controls before relying on negative tests. Prove timed feasibility and optimality, enforce one admitted run history, and preserve publication ownership across rollback. Keep the original reproducers unchanged and record exact test results and remaining holds. Finish with the review packet and a readiness decision. Keep all five scientific runs reserved. P05A_NEXT_STEPS.md is a roadmap only. Do not start campaigns, adopt clocks, merge or release.

## Contents

| File | Use |
|---|---|
| `P05A_3_CODEX_PLAN.md` | Implementation order, code targets and acceptance rules |
| `P05A_NEXT_STEPS.md` | Subsequent owner decisions and the scientific comparison |
| `P05A_2_Implementation_Review_588d253a.md` | Prior findings, source links and reproduction notes |
| `test_p05a2_review.py` | Frozen 19-case review file with the small backward timing reference |
| `P05A_3_BASELINE.json` | Expected baseline case names, failure signatures and ticket mapping |
| `check_p05a3_baseline.py` | Checks the unchanged review file at the pinned starting commit |
| `test_p05a3_fixture_control.py` | Two extra cases checking the synthetic single-edge fixture |
| `SHA256SUMS` | Hashes of every other file |

The baseline checker intentionally accepts the original 11 failures and eight controls only on the pinned revision. The separate fixture test should initially report one failure and one pass. A candidate needs all 21 behaviors verified, plus the integration gates in E6.
