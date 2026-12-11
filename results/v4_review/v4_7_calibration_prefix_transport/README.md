# V4.7 stopped corrective calibration archive

This transport preserves the exact bytes from the stopped corrective V4.7
campaign at `results/v4_review/v4_7_paired_population_corrective`. It
contains eight coarse pairs and eight middle pairs with 39,936 verified
calibration cells in total. The writer exited before the adjacent comparison.
Pilot, production, and confirmation outcomes are absent.

The canonical files remain in their original local directory. The local
byte custody commit is `91bcca7eb18b56a64862750d27ad5474f0e7cf93` with tree
`a2b7f0b2a77bb3ea027ac327c2228e030c0dc877`. The transport is an ordinary
Git archive of that tree at the registered path, split into ordered parts
of at most 40 MiB for publication. `custody.json` records each raw member's
size, SHA-256, and original Git blob. `transport.json` records the exact
part order, digests, and whole tar digest. A streaming readback checked
all 28 original files and all transport parts.

To reconstruct the bytes, use a fresh directory and the complete part set.
Run these commands from the directory containing this README.

```sh
v47_replay_dir=$(mktemp -d)
LC_ALL=C cat calibration.tar.part-* > "$v47_replay_dir/calibration.tar"
shasum -a 256 "$v47_replay_dir/calibration.tar"
```

The tar must be 4,401,684,480 bytes with SHA-256
`baef53866d00c6254ed87c5c866aadc261e931b9ae2dc59d7ea75ca13ccef29d`.
After checking that digest, extract it into the fresh directory using
`tar -xf "$v47_replay_dir/calibration.tar" -C "$v47_replay_dir"`.
The resulting registered-path subtree can be checked against
`custody.json`. Keep this transport distinct from the campaign manifest
and the separately derived calibration comparison.
