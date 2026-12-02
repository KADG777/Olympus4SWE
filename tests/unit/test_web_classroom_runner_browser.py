"""Exercise the standalone classroom runner from a fresh local state directory."""

import json
import os
import runpy
import threading
import time
from pathlib import Path
from uuid import uuid4

import uvicorn
from playwright.sync_api import expect
from tests.unit.test_web_run_progress_browser import browser as chrome_browser

browser = chrome_browser


def test_classroom_runner_applies_the_exact_passing_plan(monkeypatch, tmp_path, browser):
    source = (
        Path(__file__).resolve().parents[2] / "tools" / "classroom-plan-runner" / "server.py"
    )
    state = tmp_path / "state"
    monkeypatch.setenv("OLYMPUS_CLASSROOM_STATE_DIR", str(state))
    module = runpy.run_path(str(source))
    server = uvicorn.Server(
        uvicorn.Config(module["app"], host="127.0.0.1", port=0, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started:
            assert time.monotonic() < deadline, "Classroom runner did not bind"
            time.sleep(0.05)
        port = server.servers[0].sockets[0].getsockname()[1]
        url = f"http://127.0.0.1:{port}"
        page = browser.new_page(viewport={"width": 1310, "height": 825})
        page.goto(url + "/showcase")
        status = page.get_by_role("status")
        expect(status).to_contain_text("已载入示例")
        draft = page.get_by_label("任务计划草稿 JSON")
        sample = json.loads(draft.input_value())
        assert (
            page.request.post(
                url + "/showcase/plan/apply",
                data={"receipt": uuid4().hex},
            ).status
            == 409
        )

        invalid = {**sample, "task_overrides": {"T06": {"depends_on": ["T05"]}}}
        draft.fill(json.dumps(invalid))
        page.get_by_role("button", name="检查计划", exact=True).click()
        expect(status).to_contain_text("需要 T04 的产物")
        expect(page.get_by_role("button", name="应用到任务计划")).to_be_hidden()

        draft.fill(json.dumps(sample, ensure_ascii=False, indent=2))
        with page.expect_response(
            lambda reply: reply.url.endswith("/plan/execute")
        ) as preview_event:
            page.get_by_role("button", name="运行预跑测试", exact=True).click()
        preview = preview_event.value.json()
        assert len(preview["results"]) == 7 and preview["receipt"]

        with page.expect_response(
            lambda reply: reply.url.endswith("/plan/apply")
        ) as apply_event:
            page.get_by_role("button", name="应用到任务计划", exact=True).click()
        result = apply_event.value.json()
        assert result["plan_hash"] == preview["hash"] and result["version"] == 2
        run_id = result["run_id"]
        snapshot = f"{url}/api/runs/{run_id}"
        saved = page.request.get(snapshot).json()["projection"]
        assert not saved["plan_approved"]
        target = next(t for t in saved["plan"]["tasks"] if t["task_id"] == "T04")
        assert target["depends_on"] == ["T02", "T03"]

        again = page.request.post(
            url + "/showcase/plan/apply", data={"receipt": preview["receipt"]}
        )
        assert again.ok and again.json()["run_id"] == run_id
        execute_url = f"{url}/showcase/runs/{run_id}/execute"
        with page.expect_response(execute_url, timeout=60000) as response:
            page.get_by_role("button", name="批准并执行新版计划").click()
        assert response.value.ok and response.value.json()["status"] == "completed"
        expect(status).to_have_text("新版计划已执行并通过交付验收")

        summary = page.request.get(snapshot).json()["projection"]
        assert summary["plan"]["content_hash"] == preview["hash"] and summary["plan_approved"]
        assert summary["delivery_acceptance"]["counts"] == {
            "passed": 5,
            "failed": 0,
            "unverified": 0,
        }
        events = page.request.get(snapshot + "/events?after_seq=0").json()["events"]

        def seq(kind, task):
            return next(
                e["event_seq"]
                for e in events
                if e["event_type"] == kind and e["payload"].get("task_id") == task
            )

        assert seq("task.accepted", "T03") < seq("task.leased", "T04")
        assert (state / "applied-workspaces" / run_id / "src/waitlist/api.py").is_file()
        if screenshot := os.environ.get("OLYMPUS_CLASSROOM_SCREENSHOT"):
            page.screenshot(path=screenshot, animations="disabled")
    finally:
        server.should_exit = True
        thread.join(timeout=10)
