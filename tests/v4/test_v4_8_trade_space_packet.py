"""Check exact packet topology and failure-safe publication in isolated roots."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from inequality_mechanisms.audits.v4_production_guard import ProductionIdentity
from inequality_mechanisms.experiments.v4 import trade_space_closeout as closeout


def test_packet_inventory_rejects_added_and_missing_members(tmp_path: Path) -> None:
    report = tmp_path / "report.md"
    report.write_text("review fixture\n")
    assert [
        row["path"]
        for row in closeout._file_inventory(tmp_path, required={"report.md"})
    ] == ["report.md"]
    extra = tmp_path / "extra.json"
    extra.write_text("{}\n")
    with pytest.raises(
        closeout.TradeSpaceCloseoutArtifactError, match="unexpected.*extra.json"
    ):
        closeout._file_inventory(tmp_path, required={"report.md"})
    with pytest.raises(
        closeout.TradeSpaceCloseoutArtifactError, match="missing.*data.json"
    ):
        closeout._file_inventory(
            tmp_path, required={"report.md", "extra.json", "data.json"}
        )


def test_packet_publication_only_exposes_a_completed_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    destination = tmp_path / "review"
    identity = ProductionIdentity("a" * 40, "b" * 64, "c" * 64, "d" * 64, "fixture")

    def interrupted(pending: Path, **_kwargs: Any) -> dict[str, Any]:
        pending.mkdir()
        (pending / "partial.json").write_text("{}\n")
        assert not destination.exists()
        raise RuntimeError("render interrupted")

    arguments: dict[str, Any] = {
        "mission": {},
        "progress": {},
        "identity": identity,
        "records": [],
        "inventory": {},
        "sources": {},
        "scope": "isolated_derived_view",
    }
    monkeypatch.setattr(closeout, "_write_packet", interrupted)
    with pytest.raises(RuntimeError, match="render interrupted"):
        closeout._publish_packet(destination, **arguments)
    assert list(tmp_path.iterdir()) == []

    def complete(pending: Path, **kwargs: Any) -> dict[str, Any]:
        pending.mkdir()
        (pending / "manifest.json").write_text("{}\n")
        assert kwargs["identity"] is identity
        assert not destination.exists()
        return {"package_status": "complete"}

    monkeypatch.setattr(closeout, "_write_packet", complete)
    assert closeout._publish_packet(destination, **arguments) == {
        "package_status": "complete"
    }
    assert (destination / "manifest.json").read_text() == "{}\n"
    assert list(tmp_path.iterdir()) == [destination]
    with pytest.raises(closeout.TradeSpaceCloseoutArtifactError, match="unoccupied"):
        closeout._publish_packet(destination, **arguments)


def test_packet_environment_is_bound_and_typed(tmp_path: Path) -> None:
    environment = closeout._environment()
    retained = tmp_path / "environment.json"
    closeout.publish_population_json(retained, environment)
    closeout._verify_environment(tmp_path, closeout.canonical_digest(environment))
    with pytest.raises(closeout.TradeSpaceCloseoutArtifactError, match="environment"):
        closeout._verify_environment(tmp_path, "f" * 64)
    environment["packages"]["numpy"] = ""
    retained.write_text(closeout.strict_json(environment))
    with pytest.raises(closeout.TradeSpaceCloseoutArtifactError, match="environment"):
        closeout._verify_environment(tmp_path, closeout.canonical_digest(environment))
