# P05 bounded evidence review

P04 passed its internal gate. P05 retains the two fine resource probes
and the paired P03–P04 smoke alongside the frozen P05 inventory.
The full scientific campaign remains at `incomplete_execution` and
owner review is pending.

[Interactive readout](../../../../../results/planar_paths/planar_2r_v1/p05_review_v1/index.html) ·
[Execution and resource status](../../../../../results/planar_paths/planar_2r_v1/p05_review_v1/status.json) ·
[All paired smoke rows](../../../../../results/planar_paths/planar_2r_v1/p05_review_v1/paired_smoke.json) ·
[Historical P05 audit](../PLANAR_P05/index.html)

## Findings at the frozen coarse smoke setting

The 12 shared tasks span 3 registered cases and 2 task banks. The review
reconstructs 216 primary attempts across the 3 arms and 2 domains,
including the identity arm, and 72 four-bar versus span-matched-gearbox
pairs across the 3 objectives. Each pair compares the same physical
reference. All 72 have feasible routes for both arms. Three loss pairs
in the expanded domain have a certified incumbent with unresolved
optimality, so 69 pairs have two finite objective values.

- **Travel.** In both domains, the four-bar has lower sampled actuator
  travel on all 6 application tasks and all 6 neutral tasks.
- **Sustained load.** In both domains, the four-bar has lower sampled
  capacity on all 6 application tasks and on 5 of the 6 neutral tasks.
  Its capacity is higher on the other neutral task.
- **Modeled loss.** In the historical domain, the four-bar has higher
  modeled loss on 6 of 6 application tasks and 5 of 6 neutral tasks.
  In the expanded domain it has higher modeled loss on all 4 common
  finite application pairs and 4 of 5 common finite neutral pairs.
  The remaining common finite neutral pair favors the four-bar in each
  domain. Two application and one neutral pair in the expanded domain
  have unresolved optima.

P04 independently reproduced 432 fixed-feed rows including sensitivities
and 144 exact-duration diagnostics. All nominal and timed cells include
a certified feasible route. Three of 72 nominal fixed-feed and six of
144 timed cells retain unresolved optimality, all in the expanded
domain. The normalized coefficients, force and feed define the
quasistatic loss model. They do not establish motor efficiency, hardware
performance or a population result. The U/Q/X readout labels sampled
static-ray capacity, modeled motor effort, actual tip speed, available
rate-box speed and modeled loss power separately. Example selection
follows the frozen load-contrast rules and includes an exploratory
145°/145° task.

## Fine diagnostic resource measurements

| Witness | Cold lattice CPU | One direction CPU | Attachments CPU | Travel and load CPU | Loss stage CPU observed | CPU through publication | Process-tree RSS bound |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 129/32/64 spatial | 412.980 s | 76.499 s | 0.866 s | 10.128 s | At least 96.398 s | 604.676 s | 1.754 GiB |
| 65/32/128 timing | 106.055 s | 18.722 s | 0.879 s | 2.483 s | At least 47.846 s | 183.327 s | 1.816 GiB |

Both probes hit the process-tree RSS watchdog inside the fixed and timed
loss stage. The watchdog stops early to preserve headroom under the
2 GiB ceiling. Independent readback authenticated both censored archives
and their journals. Each witness result shard is missing and zero of its
30 planned rows have fresh full replay. The timing supervisor killed the
worker after an interrupt failed to settle in time. Its sampled storage
high-water mark is a lower bound. The cold lattice and exact-direction
certificates have separate measured costs and potential reuse under their
exact keys. These observations supply neither a completion ceiling for
loss nor a full-campaign forecast.

## Admission decision

The complete calibration still requires 2,160 primary and 720 timed
attempts across the one-factor ladders. The deterministic matrix
requires 39,168 primary attempts at a qualified setting. Both remain
reserved. No full-campaign cost envelope can be closed until generation,
replay and retry are bounded for every required case, domain, objective
and setting, including aggregate CPU, storage and peak process-tree
RSS. The finite matrix also needs a registered budget and the passed
objective-by-domain numerical calibration. The two probes preserve
their own run identities and contribute zero campaign slots.

## Reproduction

Use the pinned one-worker environment recorded in each launch. At the
frozen evidence checkout, run the same read-only commands with
`PYTHONPATH=src` and the recorded dependencies available.

```sh
python scripts/check_planar_p04.py
python scripts/check_planar_p05_probe.py p05_probe_spatial_fine_v1
python scripts/check_planar_p05_probe.py p05_probe_timing_fine_v1
python scripts/check_planar_p05_review.py
```

Completed fine probes replay under their recorded CPU ceilings.
For a censored probe the checker authenticates the incomplete archive,
prints its typed status, and exits 1. The review checker verifies all
registered package inputs and reconstructs the four review shards.
See [the run log](RUN_LOG.md) for measurements and the exact handoff.

## Continuation checkpoints

1. Retain the spatial censor and isolate the fine loss memory high-water
   mark inside coefficient preparation, time-arc construction and search.
   Bind the next measurement to a distinct prospective diagnostic
   admission. Check any memory change against P04's complete replay and
   the frozen exhaustive timing controls before using it in the study.
2. Meter the case and exact-direction reuse prepared in the batch code.
   For calibration there are 150 resource keys and three chargeable
   phases per key. Verify all rosters or independently verify applicable
   same-key upper bounds. Include completed archive writing, readback
   and bounded retry. Single-task witness costs and hardware headroom
   alone cannot set a full-campaign ceiling.
3. Bind the independently verified receipts to the actual candidate
   execution identity, register the calibration budget and open the
   calibration runner only after qualification. Read back all 2,880
   attempts and apply the frozen 2%/95% objective-by-domain and
   absolute zero gates. A resource approval does not settle the
   numerical gate.
4. Qualify the deterministic workload and register its separate budget
   at a passed setting. Independently read back the complete 39,168
   primary-attempt matrix and file the finite comparison for owner
   review. A smaller study has its own prospectively adopted identity.
