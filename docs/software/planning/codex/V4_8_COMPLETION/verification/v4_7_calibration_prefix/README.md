# V4.7 calibration prefix checks

The two inventory receipts authenticate all sealed pair hashes and ordered
result records. The transport receipt authenticates every committed part
and the full tar digest. These records cover calibration custody.

The preliminary resource check uses the original
`population_campaign._design_projection` with the authenticated coarse
and middle phase manifests, 50,428.820480 settled CPU seconds, and
4,401,645,393 retained bytes. Its cohort counts are independent of the
unselected production resolution. The original projection formula
uses maximum measured per-column means and reserves an independent
verification pass.

| Frozen prospective matrix | Total projected CPU seconds | Total projected bytes |
| --- | ---: | ---: |
| Pilot and intentional replay | 311,655.845904 | 15,625,594,051 |
| All remaining cohorts | 1,683,095.990272 | 74,514,572,427 |

Both forecasts exceed the 86,400 CPU-second and 8 GiB ceilings. The
CPU and disk figures are projections. They include the settled usage
and precede the numerical comparison, any finer calibration, and the
native pilot resource gate. Neither production nor confirmation ran.
