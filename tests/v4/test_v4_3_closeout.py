"""V4-309: closeout note and authorization reset consistency."""

from __future__ import annotations

import json
from pathlib import Path

from inequality_mechanisms.audits.v4_3_artifact import verify_v4_3_artifact
from inequality_mechanisms.audits.v4_artifact_guard import (
    CANONICAL_REPO_ROOT,
    canonical_v4_3_retained_root,
)

CLOSEOUT = (
    CANONICAL_REPO_ROOT
    / "docs"
    / "software"
    / "architecture"
    / "notes"
    / "V4_3_INTRINSIC_STATIC_WRENCH_CLOSEOUT.md"
)
ACTIVE_SPRINT = (
    CANONICAL_REPO_ROOT / "docs" / "software" / "planning" / "ACTIVE_SPRINT.md"
)


def test_closeout_records_verified_package_identities() -> None:
    text = CLOSEOUT.read_text(encoding="utf-8")
    assert "**Code authorization: none.**" in text or "Code authorization: none" in text
    assert "d275b4f2" in text
    assert "f4807260" in text
    assert "a7abec714721afa2e4f6551990e3532e5ad9a6234f72f93b2480344fcc5d4218" in text
    assert "55539" in text
    assert "v4_3_intrinsic_static_wrench" in text
    assert "ADR-028" in text


def test_historical_closeout_does_not_reauthorize_original_work() -> None:
    active = ACTIVE_SPRINT.read_text(encoding="utf-8")
    auth = next(
        line
        for line in active.splitlines()
        if line.startswith("**Code authorization:**")
    )
    corrective = (
        ACTIVE_SPRINT.parent
        / "sprints"
        / "v4"
        / "SPRINT_V4_3A_INTRINSIC_STATIC_WRENCH_CORRECTIVE.md"
    ).read_text(encoding="utf-8")
    followup = (
        ACTIVE_SPRINT.parent
        / "sprints"
        / "v4"
        / "SPRINT_V4_3B_INTRINSIC_STATIC_WRENCH_FOLLOWUP.md"
    ).read_text(encoding="utf-8")
    assert "- **Status:** completed" in corrective
    for package_id in (f"V4-30{i}" for i in range(10)):
        assert package_id not in auth
    if "- **Status:** active;" in followup:
        assert auth == "**Code authorization:** V4-320–V4-323 only."
        assert "V4.3B" in active
    else:
        assert "- **Status:** completed" in followup
        # A historical closeout must stay closed when a later sprint is
        # separately authorized; it does not require all future work to stop.
        for package_id in (f"V4-32{i}" for i in range(4)):
            assert package_id not in auth
    assert "v4_3_intrinsic_static_wrench" in active
    # The owner's later V4.8 mission authorizes future stages without reopening
    # the historical force work or changing any frozen package identity.
    mission = json.loads(
        (ACTIVE_SPRINT.parent / "codex" / "V4_8_COMPLETION" / "mission.json").read_text(
            encoding="utf-8"
        )
    )
    assert mission["prepared_date"] == "2026-12-08"
    assert mission["authorization"]["historical_evidence_mutation"] is False
    assert mission["authorization"]["merge_to_main"] is False
    assert [stage["id"] for stage in mission["stages"]] == [
        "V4.4",
        "V4.5",
        "V4.6",
        "V4.7",
        "V4.8",
    ]
    assert "V4-500–V4-509" in auth or "**Code authorization:** none" in auth
    assert "2026-12-08" in active


def test_retained_package_still_verifies() -> None:
    root = canonical_v4_3_retained_root()
    summary = verify_v4_3_artifact(root)
    assert summary["n_rows"] == 55539
    assert summary["n_cases"] == 17
    assert summary["files_digest"] == (
        "a7abec714721afa2e4f6551990e3532e5ad9a6234f72f93b2480344fcc5d4218"
    )
    manifest = json.loads((Path(root) / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["n_silent_drops"] == 0
    assert manifest["n_typed_failures"] == 0


def test_corrective_package_and_closeout_identities() -> None:
    from inequality_mechanisms.audits.v4_artifact_guard import (
        canonical_v4_3_corrective_root,
    )

    closeout = (
        CANONICAL_REPO_ROOT
        / "docs"
        / "software"
        / "architecture"
        / "notes"
        / "V4_3A_INTRINSIC_STATIC_WRENCH_CORRECTIVE_CLOSEOUT.md"
    )
    text = closeout.read_text(encoding="utf-8")
    assert "89563499" in text
    assert "c30e9a8b" in text
    assert "711608264d0fe8391f789ffcf605428cef48c262a440cd180fffa4e5fec242f4" in text
    assert "**Code authorization: none.**" in text
    summary = verify_v4_3_artifact(canonical_v4_3_corrective_root())
    assert summary["verification_profile"] == "corrective_v2"
    assert summary["n_rows"] == 55539
    assert summary["files_digest"] == (
        "711608264d0fe8391f789ffcf605428cef48c262a440cd180fffa4e5fec242f4"
    )


def test_followup_package_and_closeout_identities() -> None:
    from inequality_mechanisms.audits.v4_artifact_guard import (
        canonical_v4_3_followup_root,
    )

    closeout = (
        CANONICAL_REPO_ROOT
        / "docs"
        / "software"
        / "architecture"
        / "notes"
        / "V4_3B_INTRINSIC_STATIC_WRENCH_FOLLOWUP_CLOSEOUT.md"
    )
    text = closeout.read_text(encoding="utf-8")
    assert "731ae301" in text
    assert "ddfb26d5" in text
    assert "124d6c7b5701129d2f91a25dae2b6beabd546ba2498d11577b9d424a2b6cb7d6" in text
    assert "**Code authorization: none.**" in text
    summary = verify_v4_3_artifact(canonical_v4_3_followup_root())
    assert summary["verification_profile"] == "followup_v3"
    assert summary["n_rows"] == 55539
    assert summary["files_digest"] == (
        "124d6c7b5701129d2f91a25dae2b6beabd546ba2498d11577b9d424a2b6cb7d6"
    )
