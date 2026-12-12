# Archived velocity evidence and the eight selected means

The original and corrective V4.4 atlases retain the four-bar row
`span_j1_095_j2_095__q_0000_0001`, grid `[0,1]`, with the positive-X
`exact` and `report_only` request at line 4. The gzip Git blobs are
`709db766a3cd175bdf488c54e933c7f23d31d935` and
`d9aa3c120b7ffbe606538eac272aa370068576dd`, respectively. Maximum
componentwise backward errors are `3.9063344942046905e-14` and
`7.25636840134995e-14` against the `1.4210854715202004e-14` certificate.
Both archived rows remain unresolved under the strict check. The corrected
producer's recomputation is an in-memory diagnostic.
[Original readback](../V4_8_REVIEW_FIXES/verification/atlas_requested_solve_followup.json)

The selected means are built from the V4.6 native trial shards. Its
`_native_case_evaluator` reconstructs physical arms and evaluates shared tasks.
`_joined_records_for_pair` uses case, task, arm, and policy identities.
`_aggregate_payloads` then constructs the bank summaries.
[V4.6 artifact path](../../../../../src/inequality_mechanisms/experiments/v4/integrated_application_artifact.py)

The operands are planning objective cost divided by the shared Q diagonal,
tracking Cartesian RMS divided by reach, positive finite directional force
capacity on a log scale, and convergence time divided by the fixed horizon
when both flow arms converge. The contrast is four-bar minus span-matched
gearbox. The archived requested rates are ancillary to this computation.
[Metric selection and bank summaries](../../../../../src/inequality_mechanisms/analysis/v4/integrated_application.py)

The archived case contributes 64 and 64 defined planning contrasts, 57 and 64
tracking contrasts, 64 and 64 force contrasts, and zero conditional flow
contrasts, in neutral and application order. An independent readback matched
the eight means, attempted and defined counts, and source identities across
34 joined V4.6 files, both bank summaries, the original claim-source catalog,
and the F5 readout. This checks retained-data arithmetic and provenance.
[Downstream readback](verification/downstream_recheck.json)

Shared numerical code and prerequisite provenance still matter. V4.6
`terminal_velocity` calls the same exact/report-only solver for a fresh task
witness. Tracking uses the independently computed identity-arm isotropic
speed and a damped, scaled tracking policy. V4.6 also binds the V4.5
predecessor and both rely on the frozen geometry chain. The V4.6 simulations and both complete atlases retain their previous
certification status.
[V4.6 motion adapters](../../../../../src/inequality_mechanisms/experiments/v4/integrated_motion.py)

## Tracking replay with the pinned historical inputs

The default audit reconstructs speed banks through the current conservative
inradius producer. Three of six sampled arm speeds differ from the
historical bank. All 19 sampled runs hit the exact bank check before live
geometry.

The separate frozen-scale audit verifies the committed `selection.json`
Git blob and its byte count and SHA-256 against the historical tracking
manifest. It verifies exact matching reconstructed start identities,
geometry, rank and provenance after substituting the selected historical
speed alone. It then uses the unchanged trajectory arithmetic and live
geometry verifier. All 19 runs passed both stages. This replay used the
independently archived selection speeds and never read speed inputs from
the trajectory rows. The full historical corpus remains outside this
bounded check. [Frozen-scale replay](verification/frozen_tracking_scale.json)
