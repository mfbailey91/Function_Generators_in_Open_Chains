# V4.4 correction register

**Status at package preparation:** these five findings were reproduced in the earlier review, and their affected source modules are unchanged between `dc115e2` and the mission baseline `64cdc0822b4775368f530955dc146e1ec2a29ef6`. The preparation task has not rerun the scientific reproduction suite. Codex must reproduce each finding in isolated fixtures, then retain the corrected tests and evidence. This register is not a claim that authentic retained scientific values were fabricated.

The separate reference-task ambiguity has been addressed by the V4-406 convention overlay/helper in `e4249777cc2ec51c340c5b381e6885455e4a065c`. The actual tracking runner, physical integration, and tracking evidence still remain to be implemented.

## F44-01 — Near-singular verifier allows physically invalid bounded quantities

**Location:** `src/inequality_mechanisms/audits/v4_4_artifact.py`, `_close_near_singular` and its callers.

**Failure:** one condition-number multiplier is applied broadly to quantities with different error behavior. A large uncertainty in an inverse demand does not permit a negative directional speed, an invalid scale, or a commanded rate thousands of times above the normalized box.

**Earlier counterexamples to reproduce:** a retained near-singular directional ray of approximately `3.77e-12` accepted a fabricated `-0.001`; an isolated rehashed 60-row smoke accepted a bounded command `[1000,1000]` under unit budgets while declaring zero exceedances. These values describe verifier mutation tests, not reported experimental outcomes.

**Required correction:** separate exact domain/sign/box checks from operation-specific algebra checks. For uniform scaling, enforce scale in `[0,1]`, the declared componentwise rate box, and consistency with requested rates. Recompute achieved velocity and residual from the raw stored Jacobian. Verify ray quantities using directional equations/feasibility or justified numerical bounds; do not apply a blanket inverse-condition allowance to every derived bounded output. Keep inherited physical rank/tolerances unchanged. A genuine numerically indeterminate comparison must have an explicit constrained status, not universal acceptance.

**Acceptance:** reject each mutation after rebuilding a valid inventory/digest, including coordinated falsification of the reported utilization and aggregate. Also accept unchanged authentic regular and near-singular records across the supported numerical environment. Add independent sign, scale, feasibility, residual, and ray tests; passing only a recomputed hash check is insufficient.

## F44-02 — Grid identity can be permuted while source snapshots remain valid

**Location:** `src/inequality_mechanisms/audits/v4_4_atlas_artifact.py`, per-row source join in `verify_v4_4_atlas_artifact`.

**Failure:** `q_sample_id`, mechanism and source snapshot are joined, but the declared `grid_index` is not compared with that joined frozen identity. A coordinated swap of all three arms' `[0,0]` and `[0,1]` cells preserves grid coverage and physical pairing but misplaces the scientific values.

**Reproducer:** copy a small authentic case package to an isolated test root; swap these two grid indices across all arms, leave source sample IDs and snapshots intact, update any inventory and counts needed to remain structurally valid, and run independent verification.

**Required correction and acceptance:** require exact agreement of case/sample/mechanism/grid/source-path identity with the frozen joined source. Reject booleans/nonintegers, out-of-range indices, duplicates, permutations, and orphan records. The rehashed coordinated swap must fail; the authentic source ordering and a valid order-independent transport, where allowed by schema, must still verify.

## F44-03 — Inspector transport is not verified against canonical rows

**Location:** `src/inequality_mechanisms/audits/v4_4_atlas_artifact.py`; case `inspector.json` and the inline `atlas-data` JSON in HTML.

**Failure:** an inventory authenticates only the package's self-declared bytes. Empty or fabricated inspector data can be consistently rehashed and still pass, even though the viewer is broken or shows values unrelated to the canonical scientific rows.

**Reproducer:** set both external and inline inspector rows to `[]` in an isolated package and recompute its inventory/digest. Also test one-sided alteration, removal of one arm/sample, a plausible numerical mutation, and an altered selected-direction field.

**Required correction:** independently derive the allowed presentation projection from the canonical records. Parse inline JSON as data. Compare the full key coverage, identities, statuses, units, policies, directions and numerical values in both transports against that projection. Do not trust producer-generated duplicate data or call the rendering implementation to establish its own correctness.

**Acceptance:** every mutation above fails; external/inline/canonical values agree for every case. Empty/nonfinite/duplicate data is rejected. The schema explicitly records any allowed projection/omission; scientific information required for the inspector remains available.

## F44-04 — Status maps transpose the i/j coordinates

**Location:** `src/inequality_mechanisms/visualization/v4/intrinsic_velocity_atlas.py`, `write_status_heatmap`.

**Failure:** the array is indexed as `[i,j]`, but a 1-D-coordinate `pcolormesh` uses matrix rows for its vertical coordinate. A condition at fixed `j` is displayed along the wrong direction.

**Required correction:** define one consistent `(i,j) -> (x,y)` contract for numerical, status, and paired-cell views. Pass matching mesh coordinates or transpose the array deliberately, and label the axes.

**Acceptance:** use an asymmetric fixture with a marked cell such as `(i=2,j=7)` and a nonsquare grid; assert its rendered location is `x=2,y=7`. Include a fixed-j stripe and compare the plotted status with the selected canonical cell. Inspect a real retained case; symmetric images and source-string assertions alone cannot detect the bug.

## F44-05 — Paired inspector only exposes a subset of the comparison

**Location:** `src/inequality_mechanisms/visualization/v4/intrinsic_velocity_atlas.py`, generated `atlas.js` and inspector record projection.

**Failure:** the viewer hardcodes the four-bar as the selected scientific row, peers contribute mainly status, and the IK projection exposes only +X. The interface cannot inspect the actual three-arm directional/policy comparison promised by the atlas.

**Required correction:** at the selected physical sample, expose four-bar, span-matched gearbox, and identity values side by side. All declared directions (+X, +Y, radial, tangential), inverse policies, and rate policies must select their matching canonical record. Show requested/commanded rates, achieved velocity, residual, scale, utilization and typed status. Keep support and ray speed separately labeled and preserve raw values. Handle undefined directions and unavailable exact inversion explicitly. Never silently fall back to an arbitrary first row.

**Acceptance:** execute the generated view controls against a fixture with deliberately distinct values across arm, direction and policy; compare displayed outputs with canonical expectations. Check paired plot axes/scales and identity values. Use a real browser for any claimed layout/keyboard interaction check; otherwise report the actual JavaScript/DOM test performed and leave browser acceptance pending.

## Cross-cutting acceptance

All mutation copies and fixture cleanup must remain outside every canonical tree. New derived evidence goes to the registered corrective root, never into the frozen smoke/atlas. Preserve all attempted rows and inherited scientific classifications. A compatible reader for an exact pinned historical package must remain restricted to that identity and digest, not a user-selectable downgrade switch. Record focused tests, independent artifact verification, and visual evidence in the V4.4 readout before advancing to V4.5.
