# Reproduce the finite 2R review

Both grants are spent. Verification is read-only. The packet alone
supports playback, the comparison tables and checksum verification.
From its directory run `shasum -a 256 -c SHA256SUMS`. Open
`index.html` in a recent browser with gzip DecompressionStream support.

## Source and evidence

Use full Git history from
[the continuation](https://github.com/mfbailey91/Function_Generators_in_Open_Chains/tree/codex/planar-2r-finite-closeout).
The atlas admission records its direct source parent. Use the tip
containing the review packet for the following checks.

| Study | Solver source | Admission | Evidence |
| --- | --- | --- | --- |
| B | 6a9f650c41a7755498901f21d3d76ddab53d7175 | 7b6483e7ac7a10a5bc99acca05696889d39897a1 | 44cdd4b9cc5b8417b2832f18e10dfe1f86da2650 |
| R | 14cf9bb369b14ce8b20aa25b7fb3895480a02902 | 7bb623ea3f32d9a7b1aadb1f4847bf531cb86efa | 8606df7c2aaa06333351809987b89577bb94332d |

Use Bash at the repository root. Set Y to the absolute path to Python
3.11.15 with NumPy 2.4.6, SciPy 1.17.1 and threadpoolctl 3.6.0. The
browser check uses a separate Python on PATH with Playwright and local
Chrome. The private host keys are excluded. The portable checks inspect
public archives and recalculate the reports. Only the launch host can
authenticate the original terminal records.

```bash
set -euo pipefail
D=docs/software/planning/codex/PLANAR_2R_FINITE_CLOSEOUT
F=results/planar_paths/planar_2r_finite_closeout_v1
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 VECLIB_MAXIMUM_THREADS=1
export MKL_NUM_THREADS=1 NUMEXPR_NUM_THREADS=1 BLIS_NUM_THREADS=1
git merge-base --is-ancestor 4db19c047a865e576579a757fe8a2b372bc8c6a3 HEAD
(cd "$D/inputs" && shasum -a 256 -c SHA256SUMS)
"$Y" -IB "$D/inputs/check_scope.py" --repo "$PWD" --stage B \
  --fresh "$F/p05b_timed_01/report/fresh.csv"
"$Y" -IB "$D/inputs/check_scope.py" --repo "$PWD" --stage R \
  --fresh "$F/p05r_primary_01/report/fresh.csv" \
  --controls "$F/p05r_primary_01/report/controls.csv"
for study in B R; do
  "$Y" -IB -c 'import sys,runpy;sys.path[:0]=["src","scripts"];runpy.run_path("scripts/planar_2r_closeout.py",run_name="__main__")' report "$study" \
    | cmp - "$D/verification/study_$(echo "$study" | tr BR br)/portable.json"
done
"$Y" -IB "$D/check_readback.py.txt" | cmp - "$F/atlas/review/arithmetic.json"
"$Y" -IB -c 'import sys;sys.path.insert(0,"src");from pathlib import Path;from inequality_mechanisms.experiments.planar_paths.finite_atlas import render,settled;sys.stdout.buffer.write(render(settled(Path.cwd())).encode())' \
    | cmp - "$F/atlas/review/index.html"
python "$D/browser_check.py.txt" "$F/atlas/review/index.html"
(cd "$F/atlas/review" && shasum -a 256 -c SHA256SUMS)
```

Compare the page digest, 24 block choices, 144 arm/domain endpoint
checks and 48 schedule checks to `browser.json`. The operator runbook
and test archives are under the planning directory. Source, admissions,
archives and atlas use separate commits. Human review remains pending.
