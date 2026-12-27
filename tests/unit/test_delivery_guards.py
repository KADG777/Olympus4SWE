"""Regression coverage for the R02 preflight and default Node dependency drift."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from olympus.core.contracts import (
    ApprovalDecision,
    ApprovalRecord,
    ApprovalTarget,
    DeliverableKind,
    DeliveryCheck,
    DesignSpec,
    GoalSpec,
    RequirementItem,
    TaskPlan,
)
from olympus.core.control import RunControl
from olympus.core.dag import PlanValidationError, delivery_coverage_issues, validate_plan
from olympus.core.store import RunStore
from olympus.graph.engine import GraphPaused
from olympus.graph.loader import WorkflowRuntime, _node_execute
from olympus.providers.base import LLMResponse, MockLLMProvider
from olympus.stages.align import AlignStage
from olympus.stages.orchestrate import OrchestrateStage
from olympus.stages.technology_stack import technology_stack_check


def _product() -> tuple[GoalSpec, DesignSpec, TaskPlan]:
    spec = GoalSpec(
        goal="小黑书", deliverable_kind=DeliverableKind.WEB_APP,
        requirements=[
            RequirementItem(
                id=f"R{i:02}", description=f"Feature {i}",
                acceptance_criteria=[f"Journey {n}" for n in range(1, count + 1)],
            )
            for i, count in enumerate([4, 4, 4, 3, 3, 3, 3], 1)
        ],
    )
    design = DesignSpec.model_validate({
        "spec_id": spec.spec_id, "spec_hash": spec.content_hash,
        "architecture_summary": "一个 Node.js 24 进程通过 Express 提供 Vue 3 响应式中文界面。",
        "modules": [{"id": "web", "name": "社区", "responsibility": "渲染页面",
                     "requirement_refs": ["R01"], "target_paths": ["src/"]}],
    })
    plan = TaskPlan.model_validate({
        "spec_id": spec.spec_id, "spec_hash": spec.content_hash,
        "design_id": design.design_id, "design_hash": design.content_hash,
        "tasks": [{
            "task_id": "T1", "title": "社区", "objective": "使用 Vue 3、TypeScript、Vite 和 SQLite",
            "requirement_refs": [r.id for r in spec.requirements], "write_scope": ["src/"],
            "acceptance_checks": [
                {"id": "C1", "kind": "command", "command": "npm test", "description": "unit"}
            ],
        }],
        "delivery_checks": [
            DeliveryCheck(requirement_id=r.id, criterion_index=i, command=f"npm run {r.id}-{i}")
            for r in spec.requirements for i in range(1, len(r.acceptance_criteria) + 1)
        ],
    })
    return spec, design, plan


def test_missing_criterion_cannot_be_hidden_by_equal_totals() -> None:
    spec, _, plan = _product()
    assert not validate_plan(plan, spec)
    assert not delivery_coverage_issues(plan, spec)
    for replacement, problem in [
        (plan.delivery_checks[0], "Duplicate"),
        (plan.delivery_checks[-1].model_copy(update={"criterion_index": 4}), "unknown"),
    ]:
        broken = plan.model_copy(update={"delivery_checks": [
            *plan.delivery_checks[:-1], replacement,
        ]})
        errors = validate_plan(broken, spec)
        assert any(problem in e for e in errors)
        assert any("23/24" in e and "R07#3" in e for e in errors)


@pytest.mark.parametrize("workflow", ["full_sdlc_tdd", "full_sdlc_tdd_review"])
@pytest.mark.parametrize("covered", [0, 23])
def test_preflight_blocks_approval_and_legacy_resume_before_leasing(
    tmp_path: Path, workflow: str, covered: int,
) -> None:
    spec, _, plan = _product()
    plan = plan.model_copy(update={
        "design_id": None, "design_hash": None, "delivery_checks": plan.delivery_checks[:covered],
    })
    store = RunStore(tmp_path / "test.db")
    rid = store.create_run(title="R02", workflow_name=workflow)
    store.save_spec(rid, spec)
    provider = MockLLMProvider()
    AlignStage(store=store, provider=provider, workspace_root=tmp_path).confirm_spec(run_id=rid)
    store.save_plan(rid, plan)
    control = RunControl(store)
    for op in (None, "approve"):
        with pytest.raises(PlanValidationError, match=rf"{covered}/24.*R07#3"):
            control.approve_plan(rid, operation_id=op)
    assert not store.is_approved(
        run_id=rid, target=ApprovalTarget.TASK_PLAN,
        target_id=plan.plan_id, target_hash=plan.content_hash,
    )
    store.record_approval(ApprovalRecord(
        run_id=rid, target=ApprovalTarget.TASK_PLAN, target_id=plan.plan_id,
        target_hash=plan.content_hash, approver="legacy", decision=ApprovalDecision.APPROVED,
    ))
    before = store.get_run(rid)
    stage = OrchestrateStage(store=store, provider=provider, workspace_root=tmp_path)
    with pytest.raises(PlanValidationError, match="R07#3"):
        stage.run_execution(run_id=rid)
    runtime = WorkflowRuntime(
        store=store, workspace_root=tmp_path, artifacts_root=tmp_path, provider=provider,
    )
    with pytest.raises(GraphPaused, match="R07#3") as blocked:
        _node_execute({"run_id": rid, "_runtime": runtime}, {})
    assert blocked.value.state_updates["pause_kind"] == "blocked"
    assert store.get_run(rid)["state_revision"] == before["state_revision"]
    assert not any(e.event_type == "task.leased" for e in store.list_events(rid))


def test_planner_can_correct_missing_key_before_approval(tmp_path: Path) -> None:
    spec, _, plan = _product()
    store = RunStore(tmp_path / "test.db")
    rid = store.create_run(title="R02", workflow_name="full_sdlc_tdd")
    store.save_spec(rid, spec)
    prompts: list[str] = []

    def respond(messages, tools):
        prompts.append("\n".join(m.content for m in messages))
        candidate = plan.model_dump(mode="json")
        if len(prompts) == 1:
            candidate["delivery_checks"].pop()
        return LLMResponse(content=json.dumps(candidate))

    provider = MockLLMProvider(responder=respond)
    AlignStage(store=store, provider=provider, workspace_root=tmp_path).confirm_spec(run_id=rid)
    stage = OrchestrateStage(store=store, provider=provider, workspace_root=tmp_path)
    corrected = stage.propose_plan(run_id=rid, auto_approve=True)
    assert len(prompts) == 2 and "24 delivery_checks" in prompts[0]
    assert "23/24" in prompts[1] and "Missing: R07#3" in prompts[1]
    assert len(corrected.delivery_checks) == 24
    assert sum(e.event_type == "plan.saved" for e in store.list_events(rid)) == 1


def _node_app(root: Path) -> dict:
    (root / "index.html").write_text('<script type="module" src="/main.ts"></script>')
    (root / "main.ts").write_text("import {createApp} from 'vue'\ncreateApp({})")
    (root / "server.js").write_text("const express = require('express')\nexpress().listen(80)")
    return {
        "engines": {"node": "24.x"},
        "scripts": {"start": "node server.js", "build": "vite build"},
        "dependencies": {"express": "^5.1.0", "vue": "^3.5.22"},
        "devDependencies": {"vite": "^7.1.7"},
    }


def test_only_explicit_default_dependencies_and_entries_count(tmp_path: Path) -> None:
    _, design, plan = _product()
    pkg = _node_app(tmp_path)

    def check():
        (tmp_path / "package.json").write_text(json.dumps(pkg))
        return technology_stack_check(tmp_path, design, plan, entrypoint="npm start")

    assert check()["status"] == "passed"
    (tmp_path / "server.js").write_text("import type { Express } from 'express'")
    assert check()["status"] == "unverified"
    (tmp_path / "server.js").write_text("import express from 'express'\nexpress().listen(80)")
    pkg["engines"]["node"] = "20.x"
    assert "expected Node.js 24" in check()["detail"]
    pkg["engines"]["node"] = "24.x"
    pkg["dependencies"]["vue"] = "^2.7.0"
    assert "found major 2" in check()["detail"]
    pkg["dependencies"]["vue"] = "^3.5.22"
    pkg["scripts"]["build"] = "node fallback.js"
    (tmp_path / "fallback.js").write_text("// import vite from 'vite'\nimport('vite')")
    assert check()["status"] == "unverified"
    pkg["scripts"]["install:frameworks"] = "npm install --no-save express vue vite"
    del pkg["dependencies"], pkg["devDependencies"]
    result = check()
    assert result["status"] == "failed"
    assert all(f"{name} missing" in result["detail"] for name in ("vue", "express", "vite"))


def test_lockfile_and_unsafe_or_stale_evidence(tmp_path: Path) -> None:
    _, design, plan = _product()
    (tmp_path / "package.json").write_text(json.dumps(_node_app(tmp_path)))

    def check():
        return technology_stack_check(tmp_path, design, plan, entrypoint="npm start")

    lock = tmp_path / "package-lock.json"
    lock.write_text(json.dumps({"packages": {"": {}}}))
    assert check()["status"] == "failed"
    lock.write_text("{")
    assert check()["status"] == "unverified"
    lock.unlink()
    lock.symlink_to(tmp_path / "package.json")
    assert check()["status"] == "unverified"
    plan = plan.model_copy(update={"design_hash": "stale"})
    assert "binding mismatch" in check()["detail"]


def test_do_not_enforce_optional_or_rejected_frameworks(tmp_path: Path) -> None:
    _, design, plan = _product()
    design = design.model_copy(update={
        "architecture_summary": "可选 Vue 3 或 React。无需 Express。使用原生 JS。"
    })
    plan = plan.model_copy(update={
        "design_hash": design.content_hash,
        "tasks": [plan.tasks[0].model_copy(update={"objective": "不使用 Vite"})],
    })
    check = technology_stack_check(tmp_path, design, plan, entrypoint=None)
    assert check["status"] == "skipped"


def test_runtime_requires_a_direct_dependency_and_checks_locked_major(tmp_path: Path) -> None:
    _, design, plan = _product()
    pkg = _node_app(tmp_path)
    pkg["devDependencies"]["express"] = pkg["dependencies"].pop("express")
    (tmp_path / "package.json").write_text(json.dumps(pkg))
    result = technology_stack_check(tmp_path, design, plan, entrypoint="npm start")
    assert result["status"] == "failed" and "express missing" in result["detail"]

    (tmp_path / "package.json").write_text(json.dumps(_node_app(tmp_path)))
    (tmp_path / "package-lock.json").write_text(json.dumps({"packages": {
        "node_modules/express": {"version": "5.1.0"},
        "node_modules/vue": {"version": "2.7.0"},
        "node_modules/vite": {"version": "7.1.7"},
    }}))
    result = technology_stack_check(tmp_path, design, plan, entrypoint="npm start")
    assert result["status"] == "failed" and "expected vue 3" in result["detail"]
