# V4.8 Phase C partial campaign work

The partial work authenticated the existing calibration archive, rebuilt
the frozen fine workload, and exercised its production admission gate.
The current runtime remains at `insufficient_profile`. **All 15,360
fine-calibration cells remain outstanding.**

| Completed check | Result |
| --- | --- |
| Native coarse inventory | 21,504 sealed cells across eight pair ZIPs |
| Native middle inventory | 18,432 sealed cells across eight pair ZIPs |
| Raw campaign custody | All 28 files and 4,401,645,393 bytes matched their committed lengths and hashes |
| Fine roster rehearsal | All 15,360 ordered IDs matched the retained inventory, with eight cold pair-level setups and 1,024 pair-task preparations in one uninterrupted pass |
| Mixed production workload | 1,920 cells per pair archive. All five Phase B split-work keys differ from their production mixed-work counterparts under an identical execution digest |
| Production admission | `resource_projection_insufficient_profile` without qualified profiles |

The native check used the same inventory verifier as the production
campaign. It authenticated the frozen matrices, resource journal and
pair bytes without decoding scientific trajectories or rerunning a
solver. The fine rehearsal rebuilt its workload from the exact banks and
the recorded adjacent comparison. Both receipts name the clean source
revision. [Native custody](verification/phase_c_partial/native_prefix.json) ·
[Fine rehearsal](verification/phase_c_partial/fine_rehearsal.json)

## Profile entry

The production CLI accepts `--resource-profiles PATH` for generation or
resume. It reads a strict JSON object with schema version
`v4.8.population_resource_profiles.v1` and a `profiles` array. Each
entry uses the production work key, observation records, execution
identity and any separately justified bound and provenance. The
entry point checks the attached source, workload and runtime identity
before opening a writable campaign. Phase admission independently
rechecks live execution identity and matches the exact work key.

The Phase B timings remain diagnostic observations. The rehearsal found
that even the same host identity would give different work keys for the
split and mixed phase layouts. A qualified cost file remains outstanding.
[Production CLI](../../../../../scripts/generate_v4_7_paired_population.py) ·
[Profile input and projection](../../../../../src/inequality_mechanisms/experiments/v4/population_resource_projection.py)

## Accounting

Both read-only checks ran with 120 CPU-second per-process limits.
The ledger uses their measured aggregate CPU.
The native inventory charged eight CPU seconds. The fine rehearsal
charged six. These charges debit the existing closeout reserve.
They leave **27,225.314392 CPU seconds** before reserves, **986 CPU seconds**
in closeout, and **20,039.314392 CPU seconds** after both reserves.
The retained scientific artifact allowance is **4,185,603,402 bytes**.
The rehearsal receipt preserves the Phase B allowance as its pre-check
baseline. [Closeout ledger](verification/phase_c_partial/closeout_ledger.json)

## Continue from here

The sealed archive remains tied to source `3b18e0fd`, its historic
runtime identity, and its registered write path. Writable continuation
requires a registered derived destination and a verified way to consume
the original per-phase identities and adjacent comparison while charging
all settled work. The new profile entry leaves those custody constraints
in force.

The fixed next measurement candidate is Phase B's original mechanism
pair across all 128 frozen tasks in the mixed planning-and-flow archive.
It contains 1,920 cells before any replay or retry. Its prospective
resource envelope and fresh output root still need to be established.
The full scientific roster, historical failures and censored attempts
remain in the ledger. [Restart handoff](PHASE_C_HANDOFF.md) ·
[Phase C decision](CONTINUATION_DECISION.md)

## Reproduce the checks

The tools write their receipts to standard output. Run them from the
clean source checkout using the verified runtime in [REPRODUCE.md](REPRODUCE.md).
Set `phase_c_retained_checkout` to the checkout containing the authenticated
raw corrective calibration prefix. The numerical replay command is a
separate, previously measured scientific check.

```sh
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_prefix_inventory.py \
  --retained-checkout "$phase_c_retained_checkout"
python docs/software/planning/codex/V4_8_PHASE_B/verification/phase_c_fine_preflight.py
python -m pytest -q -p no:cacheprovider \
  tests/v4/test_v4_7_population_resource_projection.py \
  tests/v4/test_v4_7_population_campaign.py \
  tests/v4/test_v4_7_phase_b_launch.py
python scripts/check_v4_7_quality.py
python scripts/check_v4_8_quality.py
python scripts/check_v4_8_completion_package.py
```

The clean source candidate passed **91 focused tests**
and **2,386 repository tests** with zero skips.
[Validation receipts](verification/phase_c_partial/)
