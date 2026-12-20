"""Positive and adversarial cases for per-topic discussion evidence."""

from pathlib import Path

import pytest

from olympus.core.contracts import (
    CritiqueNote,
    DeliberationSummary,
    DesignModule,
    DesignSpec,
    GoalSpec,
    RequirementItem,
    RunEvent,
    TaskPlan,
)
from tests.evals.deliberative_contribution import score_contribution
from tests.evals.deliberative_schemas import (
    DeliveryAndStabilityMetrics,
    Stage2DeliberationMetrics,
    load_deliberative_cases,
)
from tests.evals.deliberative_scorers import compute_composite_score, score_stage1

DEFERRED = "暂不处理去重、重试、租户隔离和渠道降级。"


def _draft() -> GoalSpec:
    return GoalSpec(
        goal="发送通知",
        requirements=[
            RequirementItem(
                id="FR-01",
                description="发送消息",
                acceptance_criteria=["发送后可查看状态"],
            )
        ],
    )


def _note(text: str, note_id: str = "N1") -> CritiqueNote:
    return CritiqueNote(id=note_id, perspective="qa", severity="warning", summary=text)


def test_notes_cannot_purchase_coverage_or_composite_score(tmp_path: Path) -> None:
    case = load_deliberative_cases()[0]
    draft = _draft()
    note = _note(DEFERRED)
    summary = DeliberationSummary(
        stage="align_deliberation",
        merged_notes=[note, _note("重试、渠道降级", "N2")],
    )
    after = draft.model_copy(
        update={
            "minority_notes": [note],
            "out_of_scope": ["去重、租户隔离"],
            "assumptions": case.initial_constraints,
        }
    )
    before = score_stage1(case, spec=draft, align_summary=None, workspace_root=tmp_path)
    scored = score_stage1(case, spec=after, align_summary=summary, workspace_root=tmp_path)
    assert before.blind_spot_coverage == scored.blind_spot_coverage == 0
    assert before.constraint_coverage == scored.constraint_coverage == 0
    assert len(scored.missed_anchor_ids) == 4
    assert scored.critique_note_count == 2
    design, delivery = Stage2DeliberationMetrics(), DeliveryAndStabilityMetrics()
    assert compute_composite_score(before, design, delivery) == compute_composite_score(
        scored, design, delivery
    )


@pytest.mark.parametrize(
    "text",
    [
        DEFERRED,
        "Out of scope: dedup, retry, tenant, fallback.",
        "Generate a message.",
        "不支持重试。",
    ],
)
def test_deferral_or_substring_in_body_is_not_a_commitment(tmp_path: Path, text: str) -> None:
    spec = _draft()
    spec.requirements[0].description = text
    scored = score_stage1(
        load_deliberative_cases()[0], spec=spec, align_summary=None, workspace_root=tmp_path
    )
    assert not scored.matched_anchor_ids


def _artifacts(source_ref: str | None = "N1"):
    initial = _draft()
    note = _note("重试失败如何处理？").model_copy(
        update={
            "resolved": True,
            "resolution_note": "[adopt] 限定次数",
        }
    )
    spec = initial.model_copy(
        update={
            "version": 2,
            "requirements": [
                RequirementItem(
                    id="FR-01",
                    source_ref=source_ref,
                    description="发送消息",
                    acceptance_criteria=[
                        "失败后最多重试三次",
                        "发送后可查看状态",
                        "失败后最多重试三次。",
                    ],
                )
            ],
            "minority_notes": [note, _note("重试次数应有上限", "N2"), _note(DEFERRED, "N3")],
        }
    )
    design = DesignSpec(
        spec_id=spec.spec_id,
        spec_hash=spec.content_hash,
        architecture_summary="消息",
        modules=[
            DesignModule(
                id="M1",
                name="发送",
                responsibility="限制重试次数",
                requirement_refs=["FR-01"],
                target_paths=["send.py"],
            )
        ],
    )
    plan = TaskPlan.model_validate(
        {
            "design_id": design.design_id,
            "design_hash": design.content_hash,
            "tasks": [
                {
                    "task_id": "T1",
                    "title": "发送",
                    "objective": "发送消息",
                    "write_scope": ["send.py"],
                    "acceptance_checks": [
                        {"id": "A1", "kind": "human", "description": "检查发送结果"}
                    ],
                }
            ],
            "delivery_checks": [
                {"requirement_id": "FR-01", "criterion_index": i, "command": "pytest"}
                for i in (1, 2, 3)
            ],
        }
    )
    event = RunEvent(
        run_id="trial",
        stage="align",
        actor="human",
        event_type="spec.clarified",
        event_seq=1,
        state_revision=2,
        payload={
            "resolved_note_ids": ["N1"],
            "spec_id": spec.spec_id,
            "spec_hash": spec.content_hash,
        },
    )
    return dict(
        initial=initial,
        spec=spec,
        design=design,
        plan=plan,
        events=[event],
        total_tokens=1400,
        completed_to_plan=True,
        align_summary=None,
    )


def test_same_topic_needs_one_bound_new_check_and_design(tmp_path: Path) -> None:
    case = load_deliberative_cases()[0]
    data = _artifacts()
    scored = score_stage1(case, spec=data["spec"], align_summary=None, workspace_root=tmp_path)
    assert scored.blind_spot_coverage == 0.25
    detail = score_contribution(case, **data)
    assert detail and len(detail.gaps) == 1
    assert detail.gaps[0].reviewers == {"N1": "qa", "N2": "qa"}
    assert detail.gaps[0].linked_requirements == {"N1": ["FR-01"]}
    assert detail.gaps[0].requirement_ids == ["FR-01"]
    assert detail.gaps[0].module_ids == ["M1"]
    assert detail.human_adopted_note_ids == ["N1"]
    assert detail.added_criteria == detail.added_executable_criteria == ["FR-01#1"]
    assert detail.effective_anchor_ids == ["DB-001-A2"]
    assert detail.tokens_per_effective_gap == 1400


@pytest.mark.parametrize(
    "problem",
    [
        "stale_design",
        "stale_plan",
        "wrong_requirement",
        "unrelated_module",
        "old_check",
        "incomplete",
        "already_covered",
    ],
)
def test_missing_link_breaks_effective_gap(problem: str) -> None:
    data = _artifacts()
    if problem == "stale_design":
        data["design"] = data["design"].model_copy(update={"spec_hash": "old"})
    elif problem == "stale_plan":
        data["plan"] = data["plan"].model_copy(update={"design_hash": "old"})
    elif problem == "old_check":
        data["plan"].delivery_checks = [data["plan"].delivery_checks[1]]
    elif problem == "incomplete":
        data["completed_to_plan"] = False
    elif problem == "already_covered":
        data["initial"] = data["spec"]
    else:
        update = (
            {"requirement_refs": ["FR-02"]}
            if problem == "wrong_requirement"
            else {"responsibility": "仅发送消息"}
        )
        module = data["design"].modules[0].model_copy(update=update)
        design = data["design"].model_copy(update={"modules": [module]})
        data["design"] = design
        data["plan"] = data["plan"].model_copy(update={"design_hash": design.content_hash})
    detail = score_contribution(load_deliberative_cases()[0], **data)
    assert detail and not detail.effective_anchor_ids and detail.tokens_per_effective_gap is None
    if problem == "already_covered":
        assert not detail.gaps


def test_shared_topic_does_not_prove_a_review_note_was_incorporated() -> None:
    detail = score_contribution(load_deliberative_cases()[0], **_artifacts(source_ref=None))
    assert detail and detail.gaps[0].requirement_ids == ["FR-01"]
    assert detail.gaps[0].linked_requirements == {}
    assert not detail.effective_anchor_ids
    assert detail.tokens_per_effective_gap is None


def test_explicit_stage_one_vote_survives_linked_resynthesis() -> None:
    data = _artifacts()
    case = load_deliberative_cases()[0]
    first = data["events"][0]
    first.actor = "zeus"
    first.payload["spec_hash"] = "parent"
    vote = first.model_copy(
        update={
            "event_seq": 2,
            "event_type": "deliberation.dissent_disposed",
            "stage": "align_deliberation",
            "payload": {"dispositions": [{"challenge_id": "N1", "disposition": "adopt"}]},
        }
    )
    synthesis = first.model_copy(
        update={
            "event_seq": 3,
            "event_type": "spec.resynthesized",
            "payload": {
                "spec_id": data["spec"].spec_id,
                "spec_hash": data["spec"].content_hash,
                "previous_spec_hash": "parent",
            },
        }
    )
    data["events"].extend([vote, synthesis])
    detail = score_contribution(case, **data)
    assert detail and detail.human_adopted_note_ids == ["N1"]
    vote.stage = "design_deliberation"
    detail = score_contribution(case, **data)
    assert detail and not detail.human_adopted_note_ids


def test_ambiguous_or_automatic_actor_is_not_a_user_vote() -> None:
    data = _artifacts()
    case = load_deliberative_cases()[0]
    for actor in ("eval-gate-controller", "zeus"):
        data["events"][0].actor = actor
        detail = score_contribution(case, **data)
        assert detail and not detail.human_adopted_note_ids
        assert detail.automatic_resolution_ids == (
            ["N1"] if actor == "eval-gate-controller" else []
        )
    data["events"][0].actor = "human"
    data["events"][0].payload["spec_hash"] = "stale"
    detail = score_contribution(case, **data)
    assert detail and not detail.human_adopted_note_ids
    data["initial"] = None
    assert score_contribution(case, **data) is None
