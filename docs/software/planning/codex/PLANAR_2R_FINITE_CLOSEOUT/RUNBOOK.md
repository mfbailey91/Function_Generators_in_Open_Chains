# Reduced planar 2R continuation

Read [progress](progress.json), [the log](RUN_LOG.md) and the
[adopted design](inputs/PLANAR_2R_CLOSEOUT.md) before dispatch. The
[proposal](inputs/design.json) alone authorizes no starts. Stay on
`codex/planar-2r-finite-closeout`. Keep both historical checkouts intact.
**Both starts are spent. Do not run the registration or launch steps again.**
Use [these reproduction commands](REPRODUCE.md) for the final report.
The rest of this file preserves the original operator procedures.

## Read-only checks

Use a clean clone with complete history at the recorded candidate.
Use the qualified Python 3.11.15 environment for the CLI. Set Y to its
absolute executable path. The software suite uses the project QA environment
with OMPL, Ruff and mypy on PATH. Run from the checkout root in Bash.

```bash
set -eu
export REPO="$PWD"
D=docs/software/planning/codex/PLANAR_2R_FINITE_CLOSEOUT
G=docs/software/planning/codex/PLANAR_P05A
F=results/planar_paths/planar_2r_finite_closeout_v1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1
finite2r() {
    "$Y" -IB -c 'import sys,runpy;sys.path[:0]=["src","scripts"];runpy.run_path("scripts/planar_2r_closeout.py",run_name="__main__")' "$@"
}

git merge-base --is-ancestor 4db19c047a865e576579a757fe8a2b372bc8c6a3 HEAD
(cd "$D/inputs" && shasum -a 256 -c SHA256SUMS &&
 "$Y" -IB check_scope.py --repo "$REPO" && "$Y" -IB test_scope.py --repo "$REPO")
(cd "$G/timing_v6/verification" && "$Y" -IB procedures/reconcile.py.txt)
(cd "$G/spatial_v1/verification" && "$Y" -IB procedures/reconcile.py.txt &&
 "$Y" -IB procedures/compare.py.txt | cmp - comparison.json)
for s in B R; do finite2r status "$s"; finite2r plan "$s"; done
```

Status only reads private custody on the launch host. An absent ledger on
another machine cannot establish that a start is unused. Check the branch,
receipts and original host together. For the historical-only preview run
`finite2r atlas-references atlas` to stdout. This diagnostic view is distinct from the two-study atlas.

## Qualification

Use a new directory outside the repository. Do not run competing tests while
a scientific study is active. The archived regression driver partitions
every collected test and verifies the checkout stays clean. Inspect each
partition XML and receipt. The two historical probe checks must still
report censored. The direct V4.7 test needs two records from the archived
side commit. Keep its direct outcome and the separate six-hash check.

```bash
scratch=$(mktemp -d)
bash "$D/gates.sh.txt" "$scratch/software"
for s in B R; do
    finite2r qualify "$s" > "$scratch/qualification-$s.json"
    finite2r rehearse "$s" > "$scratch/disposable-$s.json"
done
for role in generation independent_replay verify offline; do
    code=0
    finite2r rehearse R --fixture-stop "$role" > "$scratch/stop-$role.json" || code=$?
    test "$code" = 1
done
```

Verify zero production credit on every disposable receipt and an exact
phase match on each forced stop. Qualification measures environment,
storage and prospective work. Projection uses conditional scenarios.
The full-size controls, pruning and readback costs remain uncertain.
Use 8 GiB free space minimum and the recorded batch and file caps.
Generation, independent replay and sealed verification each have
10 CPU / 14 elapsed hours for B and 7 / 10 for R. The remainder has
2 / 6 and 3 / 6 respectively. No transfers, restarts or retries.
Use AC power and one numerical thread. Sample the process tree every
200 ms against 4 GiB with a 3.5 GiB early stop. Charge gaps over two
seconds, stop above five individually or ten accumulated in a phase.
Sampling can miss transient peaks.

## Single-use admission and launch

Only after explicit owner approval, commit the grant in `owner.json`
next to this file. Bind the canonical design hash, approved per-study
limits, decision provenance and sampled memory risk acceptance. Recheck
the actual source S. In the private mode-0700 directory
`~/Library/Application Support/Function Generators in Open Chains/P05A/Finite 2R`
store the reviewed, source-specific `qualification-<study>-<S>.json`
attestation as validated by `registration` in `audits/finite_admission.py`.
Bind counts and evidence hashes. Never copy a grant, key or receipt
between studies. Approval and qualification are separate checks.

1. From clean S, run `finite2r register B` exactly once. Commit only
   `admissions/p05b_timed_01.json` as S's single-parent child. Publish
   that admission. Use a new full clone of that revision on the registered
   branch under the private directory as `B`.
2. From that checkout run `finite2r preflight B`. With a passing result
   start `finite2r run B` once in a durable session. Keep sleep prevention
   in a sibling process. Do not wrap the worker or change the checkout.
   Inspect `finite2r status B` from a separate clone. A claim with a stale
   status is spent. Preserve evidence of any interrupted or failed phase.
3. After a verified settlement run `finite2r offline B` on the host.
   Publish that exact archive separately at `$F/p05b_timed_01` (Study B).
   Never export the private custody directory. Use `finite2r report B` for
   portable readback and compare the manifest digest to the host receipt.
4. Repeat the independent source, qualification, registration, preflight,
   run, status, offline and report sequence for R using `R` and
   `p05r_primary_01` (Study R). An adverse numerical result from B does
   not disqualify R. A failed B requires review of shared dependencies and
   a documented `B-stop.json` before R. Preserve every unattempted key.

## Readback and atlas

After both evidence commits run these additional inventory checks.

```bash
finite2r report B
finite2r report R
"$Y" -IB "$D/inputs/check_scope.py" --repo "$REPO" --stage B \
    --fresh "$F/p05b_timed_01/report/fresh.csv"
"$Y" -IB "$D/inputs/check_scope.py" --repo "$REPO" --stage R \
    --fresh "$F/p05r_primary_01/report/fresh.csv" \
    --controls "$F/p05r_primary_01/report/controls.csv"
```

Render `render(settled(Path.cwd()))` from `finite_atlas` to a disposable
file using UTF-8 without adding a newline. Test with Playwright and local
Chrome via `python "$D/browser_check.py.txt" "$page"`. Commit its JSON
as `browser.json` after checking all 24 blocks and downloads. Run
`finite2r atlas-register atlas`, commit only the atlas admission, clone
into `atlas-source` in private storage and run `finite2r atlas atlas`.
Commit the derived packet separately. Check the page hash and run
`(cd "$F/atlas/review" && shasum -a 256 -c SHA256SUMS)`.
Record identities in the next log commit. Keep human review pending.
No historical calibration, deterministic matrix or population credit.
