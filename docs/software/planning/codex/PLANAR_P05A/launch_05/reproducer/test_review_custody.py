"""Exercise publication, recovery, and finalization using a local durable authority."""

import json
import shutil
import sys

import pytest
from test_p05a_recovery import _RUN, isolated as isolated
from inequality_mechanisms.audits.v4_production_guard import ProductionResumeError
from inequality_mechanisms.experiments.planar_paths import p05a_recovery as rec
from inequality_mechanisms.experiments.planar_paths.p05a_meter import (
    AttemptMeter,
    DurableSupervisor,
    MeterUnavailable,
)


def accounting(repo):
    store = DurableSupervisor.provision(repo.parent / "authority", b"Q" * 32)
    return store, dict(supervisor=store, read_meter=store.read_meter)


def binding(root):
    return rec._supervisor_key(json.loads((root / "resume.json").read_bytes()))


@pytest.mark.parametrize("slack", [5000, 200])
def test_capacity_refusal_precedes_publication(isolated, slack):
    repo, root, identity = isolated
    store, kwargs = accounting(repo)
    with rec.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        key = binding(root)
        size = (
            (1 << 20)
            - sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
            - slack
        )
        try:
            writer.publish("first", b"a" * size)
        except ProductionResumeError as e:
            print("size", size, "publish error", str(e))
            assert slack == 200
            receipt = meter.finish(interrupted=True)
            print(
                "custody",
                receipt.custody_event_count,
                "last",
                store.history(key)[-1].kind,
            )
            try:
                writer.settle_attempt()
            except ProductionResumeError as settle_error:
                print("settlement", str(settle_error))
        else:
            receipt = meter.finish()
            assert writer.settle_attempt() == receipt
            print("size", size, "settled", receipt.status)
    for attempt in range(2):
        try:
            with rec.open_p05a_writer(
                repo, _RUN, expected_identity=identity, **kwargs
            ) as writer:
                print("reopen", attempt, writer.missing_shards)
                assert ("first" in writer.missing_shards) == (
                    receipt.custody_event_count == 0
                )
        except ProductionResumeError as failure:
            print("reopen", attempt, str(failure))
            if attempt == 1:
                raise


@pytest.mark.parametrize("other", [False, True])
def test_meter_belongs_to_writer_root(isolated, other):
    repo, root, identity = isolated
    store, kwargs = accounting(repo)
    with rec.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        req = writer.begin_attempt(2_000_000)
        copy = repo.parent / "second_checkout" / root.relative_to(repo)
        shutil.copytree(root, copy)
        try:
            meter = AttemptMeter(store, req, copy if other else root)
            assert meter.run([sys.executable, "-c", "pass"], cwd=repo) == 0
            writer.publish("first", b"a" * 50000)
            writer.publish("second", b"b" * 50000)
            receipt = meter.finish()
            assert writer.settle_attempt() == receipt
            print(
                "alternate",
                other,
                "metered",
                receipt.retained_bytes,
                receipt.combined_bytes,
            )
            writer.seal("completed", "two complete shards")
        except (MeterUnavailable, ProductionResumeError):
            if other:
                return
            raise
    package = rec.verify_sealed_p05a(repo, _RUN, expected_identity=identity, **kwargs)
    size = sum(len(package.read_shard(k)) for k in ("first", "second"))
    print(
        "verified payload", size, "charged", package.metered_attempts[0].retained_bytes
    )
    assert receipt.retained_bytes >= size


@pytest.mark.parametrize("extra", ["none", "stray_log", "folder", "ledger", "journal"])
def test_finalize_requires_readable_package(isolated, monkeypatch, extra):
    repo, root, identity = isolated
    store, kwargs = accounting(repo)
    publish = rec._publish_without_replace

    def after_link(src, dst):
        publish(src, dst)
        if dst.name == "manifest.json" and extra in ("ledger", "journal"):
            member = root / (rec._LEDGER if extra == "ledger" else rec._JOURNAL)
            member.write_bytes(member.read_bytes() + b" ")

    with rec.open_p05a_writer(repo, _RUN, **kwargs) as writer:
        req = writer.begin_attempt(2_000_000)
        meter = AttemptMeter(store, req, root)
        key = binding(root)
        writer.publish("first", b"first")
        writer.publish("second", b"other")
        receipt = meter.finish()
        assert writer.settle_attempt() == receipt
        if extra == "stray_log":
            (root / "debug.log").write_text("extra")
        if extra == "folder":
            (root / "unexpected").mkdir()
        if extra in ("ledger", "journal"):
            monkeypatch.setattr(rec, "_publish_without_replace", after_link)
        try:
            writer.seal("completed", "all present")
        except ProductionResumeError:
            assert extra != "none" and store.history(key)[-1].kind != "finalize"
            return
    print(extra, "authority", store.history(key)[-1].kind)
    assert store.history(key)[-1].kind == "finalize"
    package = rec.verify_sealed_p05a(repo, _RUN, expected_identity=identity, **kwargs)
    assert package.read_shard("first") == b"first"
    assert extra == "none"
