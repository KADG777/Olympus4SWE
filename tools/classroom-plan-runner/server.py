import argparse
import ast
import json
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
from time import perf_counter
from typing import Annotated
from uuid import uuid4

import uvicorn
from fastapi import HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import FileResponse, JSONResponse

from olympus.core.contracts import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTarget,
    DesignSpec,
    GoalSpec,
    RunMode,
    RunStatus,
    TaskPlan,
    TaskStatus,
)
from olympus.core.dag import compute_dispatchable_tasks, validate_plan
from olympus.core.fingerprint import content_hash
from olympus.core.store import NotFoundError, RunStore
from olympus.harness.delivery import DELIVERY_EVENT
from olympus.web.server import AriadneApp, create_fastapi_app

TOOL = Path(__file__).resolve().parent
ROOT = Path(
    os.environ.get(
        "OLYMPUS_CLASSROOM_STATE_DIR",
        TOOL.parents[1] / ".olympus" / "classroom-plan-runner",
    )
).resolve()
ROOT.mkdir(parents=True, exist_ok=True)
FIXTURES = TOOL / "fixture"
RUN = "run-campus-plan-editor-preview"
store = RunStore(ROOT / "runs.db")


def seed_sample():
    try:
        store.get_run(RUN)
        return
    except NotFoundError:
        pass
    fixture = json.loads((FIXTURES / "sample.json").read_text(encoding="utf-8"))
    spec = GoalSpec.model_validate(fixture["spec"])
    design = DesignSpec.model_validate(fixture["design"])
    plan = TaskPlan.model_validate(fixture["plan"])
    if issues := validate_plan(plan, spec, design=design, topology="modular_product"):
        raise ValueError("The bundled sample is invalid: " + " ".join(issues))
    store.create_run(
        run_id=RUN,
        title="校园候补 · 手动计划演示",
        mode=RunMode.SIMULATION,
        workflow_name="product_blueprint",
        workspace_mode="spec_only",
        actor="classroom_seed",
    )
    store.save_spec(RUN, spec, actor="classroom_seed")
    store.save_design(RUN, design, actor="classroom_seed")
    store.save_plan(RUN, plan, actor="classroom_seed")
    for artifact, artifact_id, target in (
        (spec, spec.spec_id, ApprovalTarget.GOAL_SPEC),
        (design, design.design_id, ApprovalTarget.DESIGN_SPEC),
        (plan, plan.plan_id, ApprovalTarget.TASK_PLAN),
    ):
        store.record_approval(
            ApprovalRecord(
                run_id=RUN,
                target=target,
                target_id=artifact_id,
                target_hash=artifact.content_hash,
                approver="classroom_seed",
                decision=ApprovalDecision.APPROVED,
                reason="固定课程示例。",
            )
        )
    store.set_run_status(RUN, RunStatus.COMPLETED, stage="plan", actor="classroom_seed")


seed_sample()
ariadne = AriadneApp(store=store, workspace_root=ROOT)
app = create_fastapi_app(ariadne)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])
EXECUTION_LOCK = Lock()
RECEIPTS = ROOT / "preview-receipts"
WORKSPACES = ROOT / "applied-workspaces"
APPLIED_RUN_PREFIX = "run-campus-applied-"
TASKS = {
    "T01": ("contracts", "contracts", "ContractCheck", ()),
    "T02": ("models", "store", "StoreCheck", ("T01",)),
    "T03": ("promotion", "promotion", "PromotionCheck", ("T02",)),
    "T04": ("query", "query", "QueryCheck", ("T02",)),
    "T05": ("registration", "registration", "RegistrationCheck", ("T03",)),
    "T06": ("api", "api", "ApiCheck", ("T04", "T05")),
    "T07": (None, "acceptance", "Acceptance", ("T06",)),
}
APPLIED_RUN = re.compile(r"^run-campus-applied-[0-9a-f]{16}$")
DELIVERY_CASES = {
    "FR-001": "test_capacity_is_not_oversold",
    "FR-002": "test_repeat_signup_is_idempotent",
    "FR-003": "test_cancel_promotes_oldest_active_waiter",
    "FR-004": "test_cancelled_waiter_is_not_promoted",
    "FR-005": "test_status_reports_queue_and_no_push_notice",
}
TEST_SOURCE = (FIXTURES / "checks.py").read_text(encoding="utf-8")
TEST_CLASSES = {
    node.name: (ast.get_source_segment(TEST_SOURCE, node) or "", node.lineno)
    for node in ast.parse(TEST_SOURCE).body
    if isinstance(node, ast.ClassDef)
}

TaskId = Annotated[str, StringConstraints(pattern=r"^T0[1-7]$")]


class TaskEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    depends_on: list[TaskId] | None = Field(default=None, max_length=6)
    objective: str | None = Field(default=None, min_length=1, max_length=4000)
    max_cycles: int | None = Field(default=None, ge=1, le=5)


class PlanEdit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    schema_version: int = Field(ge=1, le=1)
    plan_id: str = Field(max_length=128)
    base_version: int
    base_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    task_overrides: dict[TaskId, TaskEdit] = Field(max_length=7)


class ApplyPlan(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    receipt: str = Field(pattern=r"^[0-9a-f]{32}$")


class ApproveApplied(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    plan_hash: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")


@app.middleware("http")
async def isolate_showcase(request: Request, call_next):
    allowed = request.method in ("GET", "HEAD", "OPTIONS") or (
        request.method == "POST"
        and (
            request.url.path
            in ("/showcase/plan/check", "/showcase/plan/execute", "/showcase/plan/apply")
            or re.fullmatch(
                r"/showcase/runs/run-campus-applied-[0-9a-f]{16}/execute", request.url.path
            )
        )
    )
    if not allowed:
        return JSONResponse(
            {"detail": "展示原件只读。可在校园候补草稿内运行本地沙盒。"}, status_code=405
        )
    return await call_next(request)


@app.get("/showcase", include_in_schema=False)
def showcase():
    return FileResponse(TOOL / "index.html", headers={"Cache-Control": "no-store"})


@app.get("/showcase/ping", include_in_schema=False)
def health():
    return {"ready": True, "run": RUN}


@app.get("/showcase/plan/sample", include_in_schema=False)
def sample():
    plan = store.get_run(RUN)["plan"]
    return {
        "draft": {
            "schema_version": 1,
            "plan_id": plan.plan_id,
            "base_version": plan.version,
            "base_hash": plan.content_hash,
            "task_overrides": {"T04": {"depends_on": ["T02", "T03"]}},
        },
        "url": f"/?lang=zh&run={RUN}#topology",
    }


def check_plan(edit: PlanEdit):
    snapshot = store.get_run(RUN)
    base = snapshot["plan"]
    if (edit.plan_id, edit.base_version, edit.base_hash) != (
        base.plan_id,
        base.version,
        base.content_hash,
    ):
        raise HTTPException(status_code=409, detail="演示计划的版本已更新，请重新打开编辑器。")
    raw = base.model_dump(exclude={"content_hash"})
    raw["version"] = base.version + 1
    for task in raw["tasks"]:
        override = edit.task_overrides.get(task["task_id"])
        if override:
            task.update(override.model_dump(exclude_none=True))
    try:
        plan = TaskPlan.model_validate(raw)
    except ValidationError:
        return {"issues": ["草稿字段不符合任务计划的约束。"], "waves": []}, None
    issues = validate_plan(
        plan, snapshot["spec"], design=snapshot["design"], topology="modular_product"
    )
    if set(TASKS) != {task.task_id for task in plan.tasks}:
        issues.append("此固定示例需要 T01 至 T07。")
    for task in plan.tasks:
        if len(set(task.depends_on)) != len(task.depends_on):
            issues.append(f"{task.task_id} 包含重复的前置任务。")
    if issues:
        return {"issues": issues, "waves": []}, None
    completed = set()
    pending = {task.task_id: task for task in plan.tasks}
    ancestors = {}
    waves = []
    while pending:
        wave = [task for task in pending.values() if set(task.depends_on) <= completed]
        if not wave:
            return {"issues": ["任务依赖无法排序。"], "waves": []}, None
        waves.append(
            [
                {
                    "id": task.task_id,
                    "title": task.title,
                    "needs": task.depends_on,
                    "objective": task.objective,
                    "max_cycles": task.max_cycles,
                }
                for task in wave
            ]
        )
        for task in wave:
            inherited = {ancestor for dep in task.depends_on for ancestor in ancestors[dep]}
            ancestors[task.task_id] = set(task.depends_on) | inherited
            missing = set(TASKS[task.task_id][3]) - ancestors[task.task_id]
            if missing:
                needed = "、".join(sorted(missing))
                issues.append(
                    f"{task.task_id}「{task.title}」需要 {needed} 的产物，请恢复相应依赖路径。"
                )
            completed.add(task.task_id)
            pending.pop(task.task_id)
    return {
        "issues": issues,
        "waves": waves,
        "hash": plan.content_hash,
        "version": plan.version,
    }, plan


def materialize_test(path, suite):
    imports = "\n".join(TEST_SOURCE.splitlines()[: TEST_CLASSES["StoreCase"][1] - 1])
    store_case = TEST_CLASSES["StoreCase"][0] if suite != "ContractCheck" else ""
    source = [imports, store_case, TEST_CLASSES[suite][0]]
    if suite == "Acceptance":
        source.append("Acceptance.__test__ = False")
        for check in DELIVERY_CASES.values():
            source.append(f"def {check}():\n    Acceptance({check!r}).debug()")
    source.append(
        'if __name__ == "__main__":\n'
        '    sys.path.insert(0, str(Path.cwd() / "src"))\n'
        "    unittest.main(verbosity=2)"
    )
    path.write_text("\n\n".join(item for item in source if item) + "\n", encoding="utf-8")


def workspace_layout(workspace):
    (workspace / "src/waitlist").mkdir(parents=True, exist_ok=True)
    (workspace / "tests").mkdir(exist_ok=True)
    (workspace / "pyproject.toml").write_text(
        '[tool.pytest.ini_options]\npythonpath = ["src"]\n',
        encoding="utf-8",
    )


@dataclass(frozen=True)
class TestProcess:
    exit: int | None
    log: str


def run_test(workspace, args):
    env = {
        name: os.environ[name]
        for name in ("SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP")
        if name in os.environ
    }
    env["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    try:
        result = subprocess.run(
            (sys.executable, "-I", "-B", "-X", "utf8", *args),
            cwd=workspace,
            env=env,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
            check=False,
        )
        return TestProcess(result.returncode, result.stdout + result.stderr)
    except subprocess.TimeoutExpired:
        return TestProcess(None, "Task check timed out.")


def run_task(workspace, task_id):
    start = perf_counter()
    files = []
    module, test, suite, _ = TASKS[task_id]
    if module:
        relative = f"src/waitlist/{module}.py"
        shutil.copyfile(FIXTURES / f"{module}.py", workspace / relative)
        files.append(relative)
    test_path = f"tests/test_waitlist_{test}.py"
    materialize_test(workspace / test_path, suite)
    files.append(test_path)
    result = run_test(workspace, (test_path, suite))
    count = re.search(r"Ran (\d+) tests?", result.log)
    cases = re.findall(r"^(test_\w+) \(.+\) \.\.\. (.+)$", result.log, re.MULTILINE)
    return {
        "id": task_id,
        "passed": result.exit == 0,
        "exit": result.exit,
        "files": files,
        "duration_ms": round((perf_counter() - start) * 1000),
        "total": int(count[1]) if count else 0,
        "cases": [{"name": name, "passed": status == "ok"} for name, status in cases],
        "log": result.log[-6500:],
    }


@app.post("/showcase/plan/check", include_in_schema=False)
def check(edit: PlanEdit):
    return check_plan(edit)[0]


@app.post("/showcase/plan/execute", include_in_schema=False)
def execute(edit: PlanEdit):
    preview, plan = check_plan(edit)
    if preview["issues"] or plan is None:
        return {**preview, "results": []}
    if not EXECUTION_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="有一次本地演示正在执行。")
    try:
        results = []
        with TemporaryDirectory(prefix="campus-run-", dir=ROOT) as directory:
            workspace = Path(directory)
            workspace_layout(workspace)
            with ThreadPoolExecutor(max_workers=3) as pool:
                for wave in preview["waves"]:
                    executed = list(
                        pool.map(lambda task: run_task(workspace, task["id"]), wave)
                    )
                    results.extend(executed)
                    if not all(item["passed"] for item in executed):
                        break
        passed = (
            len(results) == len(TASKS)
            and all(item["passed"] for item in results)
            and sum(item["total"] for item in results) == 11
        )
        receipt = None
        if passed:
            receipt = uuid4().hex
            RECEIPTS.mkdir(exist_ok=True)
            path = RECEIPTS / (receipt + ".json")
            temporary = path.with_suffix(".tmp")
            temporary.write_text(
                json.dumps(
                    {
                        "draft": edit.model_dump(mode="json", exclude_none=True),
                        "hash": plan.content_hash,
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            temporary.replace(path)
        return {**preview, "results": results, "receipt": receipt}
    finally:
        EXECUTION_LOCK.release()


def applied_response(snapshot):
    plan = snapshot["plan"]
    return {
        "run_id": snapshot["run_id"],
        "plan_hash": plan.content_hash,
        "version": plan.version,
        "status": snapshot["status"].value,
        "url": f"/?lang=zh&run={snapshot['run_id']}#topology",
        "tasks": [{"id": task.task_id, "status": task.status.value} for task in plan.tasks],
    }


def saved_plan(run_id, expected_hash):
    if not APPLIED_RUN.fullmatch(run_id):
        raise HTTPException(404, "找不到应用后的计划。")
    try:
        snapshot = store.get_run(run_id)
    except NotFoundError:
        raise HTTPException(404, "找不到应用后的计划。") from None
    plan = snapshot["plan"]
    if plan is None or expected_hash != plan.content_hash:
        raise HTTPException(409, "当前计划与测试通过的版本不一致。")
    return snapshot


@app.post("/showcase/plan/apply", include_in_schema=False)
def apply(approval: ApplyPlan):
    """Apply an exact passing plan as a new Ariadne run awaiting human approval."""
    try:
        raw = json.loads((RECEIPTS / (approval.receipt + ".json")).read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise HTTPException(409, "请先运行并通过该草稿的测试。") from None
    edit = PlanEdit.model_validate(raw["draft"])
    preview, plan = check_plan(edit)
    if preview["issues"] or plan is None or raw["hash"] != plan.content_hash:
        raise HTTPException(409, "计划已经变化，请重新测试。")
    source = store.get_run(RUN)
    run_id = APPLIED_RUN_PREFIX + plan.content_hash.split(":", 1)[1][:16]
    workspace = WORKSPACES / run_id
    with EXECUTION_LOCK:
        try:
            existing = store.get_run(run_id)
        except NotFoundError:
            workspace_layout(workspace)
            store.create_run(
                run_id=run_id,
                title=f"校园候补 · 人工计划 v{plan.version}（本地执行）",
                mode=RunMode.EXECUTION,
                workflow_name="product_blueprint",
                workspace_mode="greenfield",
                workspace_root=workspace,
                actor="classroom_human",
            )
            existing = store.get_run(run_id)
        if existing["plan"] is not None and existing["plan"].content_hash != plan.content_hash:
            raise HTTPException(409, "已有运行的计划与通过测试的计划不一致。")
        if existing["status"] != RunStatus.CREATED:
            return applied_response(existing)
        for key, id_name, target, save in (
            ("spec", "spec_id", ApprovalTarget.GOAL_SPEC, store.save_spec),
            ("design", "design_id", ApprovalTarget.DESIGN_SPEC, store.save_design),
        ):
            artifact = source[key]
            artifact_id = getattr(artifact, id_name)
            if not store.is_approved(
                run_id=RUN,
                target=target,
                target_id=artifact_id,
                target_hash=artifact.content_hash,
            ):
                raise HTTPException(409, "需求或设计的批准版本已变化。")
            if existing[key] is None:
                save(run_id, artifact, actor="classroom_human")
            if not store.is_approved(
                run_id=run_id,
                target=target,
                target_id=artifact_id,
                target_hash=artifact.content_hash,
            ):
                store.record_approval(
                    ApprovalRecord(
                        run_id=run_id,
                        target=target,
                        target_id=artifact_id,
                        target_hash=artifact.content_hash,
                        approver="classroom_human",
                        decision=ApprovalDecision.APPROVED,
                        reason="沿用源运行已批准的同指纹需求和架构。",
                    )
                )
        if existing["plan"] is None:
            store.save_plan(run_id, plan, actor="classroom_human")
        store.append_event(
            run_id=run_id,
            stage="plan",
            actor="classroom_human",
            event_type="plan.editor_applied",
            payload={
                "source_run": RUN,
                "base_hash": edit.base_hash,
                "plan_hash": plan.content_hash,
                "preview_receipt": approval.receipt,
                "execution_adapter": "classroom_fixed_fixture",
            },
        )
        store.set_run_status(
            run_id, RunStatus.AWAITING_HUMAN, stage="plan", actor="classroom_human"
        )
        return applied_response(store.get_run(run_id))


def verify_workspace_delivery(run_id, plan, workspace):
    relative_files = sorted(path for path in workspace.rglob("*") if path.is_file())
    version = content_hash(
        {
            "files": {
                path.relative_to(workspace).as_posix(): sha256(path.read_bytes()).hexdigest()
                for path in relative_files
            },
        }
    )
    receipt_id = "delivery-" + uuid4().hex[:12]
    receipt_dir = ariadne.artifacts_root / run_id / "artifacts" / receipt_id
    receipt_dir.mkdir(parents=True)
    results = []
    for position, check in enumerate(plan.delivery_checks, start=1):
        test = "tests/test_waitlist_acceptance.py::" + DELIVERY_CASES[check.requirement_id]
        command = ("-m", "pytest", "-q", "-p", "no:cacheprovider", test)
        actual = run_test(workspace, command)
        log = (
            f"command: python {' '.join(command)}\nexit_code: {actual.exit}\n{actual.log}"
        ).encode()
        (receipt_dir / f"check-{position}.log").write_bytes(log)
        results.append(
            {
                "requirement_id": check.requirement_id,
                "criterion_index": check.criterion_index,
                "delivery_version": version,
                "exit_code": actual.exit,
                "log_hash": sha256(log).hexdigest(),
            }
        )
    store.append_event(
        run_id=run_id,
        stage="verify",
        actor="chronos",
        event_type=DELIVERY_EVENT,
        payload={
            "receipt_id": receipt_id,
            "plan_hash": plan.content_hash,
            "spec_hash": plan.spec_hash,
            "delivery_version": version,
            "results": results,
        },
    )
    return bool(results) and all(item["exit_code"] == 0 for item in results)


def execute_saved_plan(run_id, workspace):
    """Lease runnable tasks from the persisted plan, then keep their actual outputs."""
    evidence_root = ariadne.artifacts_root / run_id / "classroom"
    evidence_root.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as executor:
        while True:
            plan = store.get_run(run_id)["plan"]
            if all(task.status == TaskStatus.ACCEPTED for task in plan.tasks):
                return verify_workspace_delivery(run_id, plan, workspace)
            ready = compute_dispatchable_tasks(plan)
            if not ready:
                return False
            leased = [store.acquire_task_lease(run_id, task.task_id) for task in ready]
            results = executor.map(lambda task: run_task(workspace, task.task_id), leased)
            any_failed = False
            for task, result in zip(leased, results, strict=True):
                log_path = evidence_root / f"{task.task_id}-{task.attempt}.json"
                log_path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
                store.update_task_with_lease(
                    run_id,
                    task.task_id,
                    expected_lease_generation=task.lease_generation,
                    mutator=lambda current: current.model_copy(
                        update={"status": TaskStatus.VERIFYING}
                    ),
                    actor="chronos",
                    event_type="task.verifying",
                )
                passed = result["passed"]
                store.update_task_with_lease(
                    run_id,
                    task.task_id,
                    expected_lease_generation=task.lease_generation,
                    mutator=lambda current, passed=passed: current.model_copy(
                        update={
                            "status": TaskStatus.ACCEPTED if passed else TaskStatus.BLOCKED,
                            "last_error": None if passed else "本地任务测试失败。",
                        }
                    ),
                    actor="chronos",
                    event_type="task.accepted" if passed else "task.blocked",
                )
                store.append_event(
                    run_id=run_id,
                    stage="execute",
                    actor="classroom_runner",
                    event_type="classroom.task_check_completed",
                    payload={
                        "task_id": task.task_id,
                        "attempt": task.attempt,
                        "plan_hash": plan.content_hash,
                        "written_paths": result["files"],
                        "exit_code": result["exit"],
                        "tests": result["total"],
                        "duration_ms": result["duration_ms"],
                    },
                )
                any_failed = any_failed or not passed
            if any_failed:
                return False


@app.post("/showcase/runs/{run_id}/execute", include_in_schema=False)
def apply_and_start(run_id: str, approval: ApproveApplied):
    with EXECUTION_LOCK:
        snapshot = saved_plan(run_id, approval.plan_hash)
        if snapshot["status"] == RunStatus.COMPLETED:
            return applied_response(snapshot)
        if snapshot["status"] != RunStatus.AWAITING_HUMAN:
            raise HTTPException(409, "本次运行已经开始或已结束，请查看工作台结果。")
        actor = "classroom_human"
        plan = snapshot["plan"]
        if not store.is_approved(
            run_id=run_id,
            target=ApprovalTarget.TASK_PLAN,
            target_id=plan.plan_id,
            target_hash=plan.content_hash,
        ):
            ariadne.control.approve_plan(
                run_id,
                approver=actor,
                expected_target_hash=plan.content_hash,
                expected_revision=snapshot["state_revision"],
                reason="批准执行通过预跑测试的人工计划。",
            )
        snapshot = store.get_run(run_id)
        if snapshot["workflow_name"] != "full_sdlc_tdd":
            ariadne.control.promote_to_execute(
                run_id,
                target_workflow="full_sdlc_tdd",
                current_stop_after="plan",
                operation_id=uuid4().hex,
                expected_state_revision=snapshot["state_revision"],
                auto_advance=False,
                actor=actor,
            )
        store.set_run_status(
            run_id, RunStatus.RUNNING, stage="execute", actor="classroom_runner"
        )
        try:
            passed = execute_saved_plan(run_id, WORKSPACES / run_id)
        except Exception:
            store.set_run_status(
                run_id, RunStatus.FAILED, stage="execute", actor="classroom_runner"
            )
            raise
        status = RunStatus.COMPLETED if passed else RunStatus.FAILED
        store.set_run_status(run_id, status, stage="verify", actor="classroom_runner")
        return applied_response(store.get_run(run_id))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Run the standalone classroom plan workflow on loopback."
    )
    parser.add_argument("--port", type=int, default=8776)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=parser.parse_args().port,
        log_level="warning",
        access_log=False,
    )
