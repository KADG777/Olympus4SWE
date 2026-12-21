"""Run a real browser against the product rather than an agent's self-report."""

import json
from hashlib import sha256
from pathlib import Path

import pytest
from tests.unit.test_verify_product import _WEB_SERVER, _paths, _plan, _spec

from olympus.core.contracts import DeliverableKind
from olympus.stages.verify_product import verify_product_delivery

pytest.importorskip("playwright.sync_api")


@pytest.mark.parametrize("broken", [False, True])
def test_real_browser_rejects_noop_save(tmp_path: Path, monkeypatch, broken: bool):
    workspace, run_dir = _paths(tmp_path)
    html = "<html><body><button onclick=\"%s\">Save</button><div hidden>Saved</div></body></html>"
    code = "" if broken else "document.querySelector('div').hidden=false"
    source = _WEB_SERVER.format(
        body=repr((html % code).encode()), status=200, content_type="text/html",
    )
    (workspace / "app.py").write_text(source)
    spec = _spec(DeliverableKind.WEB_APP)
    suite = tmp_path / "suite.json"
    suite.write_text(json.dumps({
        "spec_hash": spec.content_hash,
        "before_restart": [
            {"expected": "Save is available",
             "actions": [{"op": "visible", "selector": "button"}]},
            {"expected": "Save is confirmed", "actions": [
                {"op": "click", "selector": "button"},
                {"op": "visible", "selector": "div"},
            ]},
        ],
        "after_restart": [
            {"expected": "Restart", "actions": [{"op": "visible", "selector": "button"}]},
        ],
    }))
    monkeypatch.setenv("OLYMPUS_BROWSER_SUITE", str(suite))
    product = verify_product_delivery(
        spec=spec, plan=_plan(spec), workspace_root=workspace, run_dir=run_dir,
        overlay_dir=run_dir / "accepted_overlay", sandbox_root=tmp_path / "sandboxes",
        boot_timeout_seconds=8,
    )
    assert product.passed is not broken, product.failures
    assert product.screenshot_sha256
    states = {c["name"]: c["status"] for c in product.checks}
    assert states["browser_step_1"] == "passed"
    assert states["browser_step_2"] == ("failed" if broken else "passed")
    assert states["browser_step_3"] == ("skipped" if broken else "passed")
    assert states["browser_suite"] == ("failed" if broken else "passed")


@pytest.mark.parametrize("missing", [False, True])
def test_business_failure_repairs_but_evidence_gap_pauses(tmp_path: Path, monkeypatch, missing):
    from tests.unit.test_orchestrate import (
        _PASSING_VERDICT,
        _WEB_APP_200,
        _approve_plan,
        _init_repo,
        _RepairAwareWorker,
        _scripted_reviewer,
        _seed_web_run,
        _web_plan,
    )

    from olympus.core.contracts import RunStatus
    from olympus.harness.driver import DriverRegistry, ExecutionDriversConfig
    from olympus.stages.orchestrate import OrchestrateStage

    repo = tmp_path / "product"
    repo.mkdir()
    _init_repo(repo)
    store, run_id, spec = _seed_web_run(repo)
    _approve_plan(store, run_id, _web_plan(spec))
    suite = tmp_path / "suite.json"
    if not missing:
        suite.write_text(json.dumps({
            "spec_hash": spec.content_hash,
            "before_restart": [
                {"expected": "Show the notes page title",
                 "actions": [{"op": "visible", "selector": "h1"}]},
            ],
        }))
    monkeypatch.setenv("OLYMPUS_BROWSER_SUITE", str(suite))
    prompts = []
    worker = _RepairAwareWorker(
        {"T1": {"app.py": _WEB_APP_200.replace("h1>", "p>")},
         "T2": {"notes.py": "NOTES = True\n"}},
        repairs=[{"app.py": _WEB_APP_200}],
    )
    stage = OrchestrateStage(
        store=store, workspace_root=repo,
        provider=_scripted_reviewer([_PASSING_VERDICT], prompts),
        execution_drivers=ExecutionDriversConfig(worker_driver="repair-aware"),
        driver_registry=DriverRegistry({"repair-aware": worker}),
    )
    result = stage.run_execution(run_id=run_id)
    events = [e.payload for e in store.list_events(run_id) if e.event_type == "product.verified"]
    if missing:
        assert result["status"] == RunStatus.AWAITING_HUMAN
        assert not worker.repair_prompts and not prompts
        assert len(events) == 1 and not events[0]["passed"]
    else:
        assert result["status"] == RunStatus.COMPLETED, result
        assert len(worker.repair_prompts) == len(prompts) == 1
        assert "browser_step_1" in worker.repair_prompts[0]
        assert [e["passed"] for e in events] == [False, True]
        assert events[0]["browser_suite_sha256"] == events[1]["browser_suite_sha256"]
        for event in events:
            root = Path(event["report_path"]).parent / "rounds" / event["evidence_hashes"]["report"]
            digest = sha256((root / "home.png").read_bytes()).hexdigest()
            assert digest == event["screenshot_sha256"]
