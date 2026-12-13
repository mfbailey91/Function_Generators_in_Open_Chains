# Approved profiling operation

The owner's approval covers the profiling-only allocation in
[the budget proposal](RESOURCE_BUDGET_PROPOSAL.md). The
[manifest](PROFILE_MANIFEST.json) fixes the slots, pair, task, policy
and replay order, and ordered cell hashes. The
[mission registry](PROFILE_MISSION.json) lists the only writable raw
destinations. Continue using the recorded one-thread numerical runtime
and profile host. The launch will check the live processor, BLAS
dispatchers and backing volume.

Run the next slot from a clean committed checkout on
`codex/v4.8-final-continuation`. Replace `a` below only with the next
slot in the frozen order. An occupied slot is never reopened by the CLI.
The restart inside D remains a controlled append within that slot's
original worker and allocation.

```sh
python scripts/generate_v4_7_budget_profile.py --run a
python scripts/generate_v4_7_budget_profile.py --verify a
```

The second command reads the raw archive without editing it and emits
a metered JSON receipt. Preserve the receipt at
`verification/approved_profile/a.json` in this packet, and commit
it with the independently verified raw slot root before advancing.
The six independent readbacks have 150 CPU seconds each within block E.
E's final reconciliation has the remaining 1,900 CPU seconds. Its
applicability matrix uses the exact frozen workload denominators.

Every settled raw slot and readback is charged to the profiling account.
A censored slot may retain scratch data. The effective per-slot
combined cap leaves enough room to retain all those bytes if interrupted.
Later slots verify earlier evidence and the same executable source.
There is no automatic retry of a failed or censored slot. A verified
censor may be followed by the next already-authorized slot. A resource
breach, missing settlement, or failed custody check stops advancement.
The numerical calibration and C4 approval gates remain in force.
