# Start P05A.4

Extract the folder outside the repository. Give Codex the extracted folder and paste the prompt below.

> Implement P05A.4 from P05A_4_CODEX_PLAN.md on the existing codex/planar-load-paths worktree for draft PR #35. Read P05A_3_REVIEW_cbe52ac4.md and reproduce the pinned baseline first. Work through F0–F6 continuously with separate review of timing, memory and recovery. Preserve the existing solver, science contracts and historical evidence. Fix the eight rejection failures, measure independent verification work, implement the durable supervisor and meter, and demonstrate a complete reduced 30-row rehearsal with interruption, retry, separate replay and clone verification. Deliver resource estimates and a readiness decision for each proposed diagnostic. Document any unresolved bound and its exact reproducer. Keep the project software-only. Do not adopt the clock, fund, register or execute any scientific run, restart historical work, activate P06, merge or release.

## Reading order

1. The P05A.3 review explains what passed, the additional failure cases and the scope of the measurements.
2. The P05A.4 plan gives code targets, division of work, commands, gates and handoff.
3. The verifier, six test files, baseline JSON, scale calculator and expected scale JSON are reproducible inputs. The verification record distinguishes fresh runs from prior receipts.
4. SHA256SUMS covers every other package file. Verify before copying any inputs.

The baseline checker succeeds only on the reviewed clean revision with the eight expected failure signatures and thirteen passes. The seven timing characterization cases deliberately reproduce the old work limits. Keep those measurements as evidence when improving the algorithm. Never require an optimized candidate to exhaust a limit just because the previous code did.
