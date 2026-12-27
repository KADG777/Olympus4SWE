"""Rubric evidence for Stage 1. No judge calls, command execution or prompt changes."""

from __future__ import annotations

import re
from collections.abc import Sequence

from olympus.core.contracts import (
    CritiqueNote,
    CritiquePerspective,
    CritiqueSeverity,
    DeliberationSummary,
    DesignSpec,
    GoalSpec,
    RunEvent,
    TaskPlan,
)
from tests.evals.deliberative_schemas import (
    BlindSpotAnchor,
    DeliberativeEvalCase,
    DiscussionContribution,
    GapEvidence,
)

# Keep comma lists together: a single deferral can govern every item in the list.
_DEFERRED = re.compile(
    r"暂不|暂缓|不(?:考虑|支持|实现|处理|包含|涉及)|无需|不在.{0,8}范围|范围外|待定|未实现|"
    r"\b(?:out[- ]of[- ]scope|defer\w*|postpone\w*|exclude[ds]?|not (?:supported|implemented|"
    r"required|included|in scope)|(?:do|does|will) not (?:support|implement|handle)|"
    r"non-goal|tbd|todo)\b",
    re.I,
)
_ADOPT = re.compile(r"^(?:\[adopt\]|已采纳|采纳(?:$|[，。 ：:])|adopted\b)", re.I)


def _clauses(text: str) -> list[str]:
    return [
        part.strip().casefold()
        for part in re.split(r"[。；;!！\n]|\.(?=\s|$)", text)
        if part.strip() and not _DEFERRED.search(part)
    ]


def _mentions(text: str, anchor: BlindSpotAnchor) -> bool:
    for clause in _clauses(text):
        for keyword in anchor.keywords:
            word = keyword.strip().casefold()
            if not word:
                continue
            # English rubric terms include deliberate stems (e.g. isolat, idempot).
            # A substring like "rate" in "generate" is not a hit.
            if word.isascii():
                if re.search(r"(?<![a-z0-9])" + re.escape(word), clause):
                    return True
            elif word in clause:
                return True
    return False


def covered_requirements(spec: GoalSpec | None, anchor: BlindSpotAnchor) -> set[str]:
    if not spec:
        return set()
    return {
        req.id
        for req in spec.requirements
        if any(_mentions(text, anchor) for text in (req.description, *req.acceptance_criteria))
    }


def commitment_text(spec: GoalSpec | None) -> str:
    """Constraint retention may use declared constraints, never commentary or metadata."""
    if not spec:
        return ""
    fields = [spec.goal, *spec.constraints]
    for req in spec.requirements:
        fields.extend((req.description, *req.acceptance_criteria))
    return "\n".join(part for field in fields for part in _clauses(field))


_FOUR_AGENT_PERSPECTIVE = {
    "researcher": CritiquePerspective.ENGINEERING,
    "logician": CritiquePerspective.QA,
    "contrarian": CritiquePerspective.PRODUCT,
}


def review_notes(spec: GoalSpec | None, summary: DeliberationSummary | None) -> list[CritiqueNote]:
    notes = {note.id: note for note in spec.minority_notes} if spec else {}
    if summary:
        for note in (*summary.merged_notes, *summary.blocking_notes):
            notes.setdefault(note.id, note)
        if summary.four_agent is not None:
            for rnd in summary.four_agent.rounds:
                for report in rnd.reports:
                    perspective = _FOUR_AGENT_PERSPECTIVE.get(
                        report.role, CritiquePerspective.ENGINEERING
                    )
                    for finding in report.findings:
                        notes.setdefault(
                            finding.finding_id,
                            CritiqueNote(
                                id=finding.finding_id,
                                perspective=perspective,
                                severity=CritiqueSeverity.WARNING,
                                summary=f"{finding.title}: {finding.detail}".strip(": "),
                                evidence_refs=list(finding.evidence_refs),
                            ),
                        )
    return list(notes.values())


def _decisions(
    spec: GoalSpec,
    events: Sequence[RunEvent],
    align_summary: DeliberationSummary | None = None,
) -> tuple[list[str], list[str]]:
    # Follow explicit resynthesis links back to the decision. A generic approval
    # or the actor name "zeus" alone cannot establish a user vote.
    actors: dict[str, str] = {}
    current = spec.content_hash
    for index in reversed(range(len(events))):
        event = events[index]
        data = event.payload
        if data.get("spec_id") != spec.spec_id or data.get("spec_hash") != current:
            continue
        if event.event_type == "spec.resynthesized" and data.get("previous_spec_hash"):
            current = data["previous_spec_hash"]
        if event.event_type != "spec.clarified":
            continue
        # Ariadne writes a separate typed disposition directly after clarification.
        following = events[index + 1] if index + 1 < len(events) else None
        votes = set()
        if (
            following
            and following.event_type == "deliberation.dissent_disposed"
            and following.stage == "align_deliberation"
            and following.actor == event.actor
            and following.event_seq == event.event_seq + 1
            and following.run_id == event.run_id
        ):
            votes = {
                item.get("challenge_id")
                for item in following.payload.get("dispositions", [])
                if isinstance(item, dict) and item.get("disposition") == "adopt"
            }
        for note_id in data.get("resolved_note_ids") or []:
            via_ui = event.actor == "zeus" and note_id in votes
            actors.setdefault(note_id, "user" if via_ui else event.actor)
    adopted, automatic = set(), set()
    for note in spec.minority_notes:
        if not note.resolved:
            continue
        actor = actors.get(note.id)
        if actor == "eval-gate-controller":
            automatic.add(note.id)
        elif actor in {"human", "user"} and _ADOPT.match((note.resolution_note or "").strip()):
            adopted.add(note.id)
    if align_summary and align_summary.four_agent is not None:
        # Only record AI auto-converged conflicts here; human ruling/override attribution
        # rules stay untouched pending a dedicated judge-rule follow-up.
        for rnd in align_summary.four_agent.rounds:
            for conflict in rnd.resolved_conflicts:
                if not conflict.overridden_by_human:
                    automatic.add(conflict.conflict_id)
    return sorted(adopted), sorted(automatic)


def _links(
    spec: GoalSpec, notes: list[CritiqueNote], written: set[str], reviewers: dict[str, str]
) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    for note in notes:
        if note.id not in reviewers:
            continue
        refs = sorted(
            {
                req.id
                for req in spec.requirements
                if req.id in written
                and (
                    req.source_ref == note.id
                    or req.id in note.evidence_refs
                    or note.summary.startswith(f"[{req.id}]")
                )
            }
        )
        if refs:
            result[note.id] = refs
    return result


def _new_checks(
    before: GoalSpec, after: GoalSpec, plan: TaskPlan | None, design: DesignSpec | None
) -> tuple[list[str], dict[str, tuple[str, str]]]:
    def key(text: str) -> str:
        return " ".join(text.casefold().split()).rstrip(".。")

    seen = {key(ac) for req in before.requirements for ac in req.acceptance_criteria}
    commands: set[tuple[str, int]] = set()
    if plan:
        by_spec = (plan.spec_id, plan.spec_hash) == (after.spec_id, after.content_hash)
        by_design = bool(
            design and (plan.design_id, plan.design_hash) == (design.design_id, design.content_hash)
        )
        if (
            (by_spec or by_design)
            and (by_spec or not (plan.spec_id or plan.spec_hash))
            and (by_design or not (plan.design_id or plan.design_hash))
        ):
            commands = {
                (check.requirement_id, check.criterion_index) for check in plan.delivery_checks
            }
    added: list[str] = []
    executable: dict[str, tuple[str, str]] = {}
    for req in after.requirements:
        for index, text in enumerate(req.acceptance_criteria, 1):
            value = key(text)
            if not value or value in seen or not _clauses(text):
                continue
            seen.add(value)
            ref = f"{req.id}#{index}"
            added.append(ref)
            if (req.id, index) in commands:
                executable[ref] = (req.id, text)
    return added, executable


def score_contribution(
    case: DeliberativeEvalCase,
    *,
    initial: GoalSpec | None,
    spec: GoalSpec | None,
    align_summary: DeliberationSummary | None,
    design: DesignSpec | None,
    plan: TaskPlan | None,
    events: Sequence[RunEvent],
    completed_to_plan: bool,
    total_tokens: int,
) -> DiscussionContribution | None:
    """Match rubric topics, without attributing causality to a keyword coincidence."""
    if not initial or not spec or initial.spec_id != spec.spec_id or initial.version > spec.version:
        return None
    if design and (design.spec_id, design.spec_hash) != (spec.spec_id, spec.content_hash):
        design = None
    added, executable = _new_checks(initial, spec, plan, design)
    adopted, automatic = _decisions(spec, events, align_summary)
    notes = review_notes(spec, align_summary)
    gaps: list[GapEvidence] = []
    effective: set[str] = set()
    for anchor in case.rubric.stage1_blind_spot_anchors:
        if covered_requirements(initial, anchor):
            continue
        reviewers = {
            note.id: note.perspective.value for note in notes if _mentions(note.summary, anchor)
        }
        if not reviewers:
            continue
        written = covered_requirements(spec, anchor)
        links = _links(spec, notes, written, reviewers)
        modules = {
            module.id: written.intersection(module.requirement_refs)
            for module in (design.modules if design else [])
            if written.intersection(module.requirement_refs)
            and _mentions(module.responsibility, anchor)
        }
        linked = {
            ref: req_id
            for ref, (req_id, text) in executable.items()
            if req_id in written and _mentions(text, anchor)
        }
        gaps.append(
            GapEvidence(
                anchor_id=anchor.anchor_id,
                reviewers=reviewers,
                requirement_ids=sorted(written),
                linked_requirements=links,
                module_ids=sorted(modules),
                executable_criteria=sorted(linked),
            )
        )
        traced = {rid for ids in links.values() for rid in ids}
        if completed_to_plan and any(
            refs.intersection(linked.values(), traced) for refs in modules.values()
        ):
            effective.add(anchor.anchor_id)
    return DiscussionContribution(
        initial_hash=initial.content_hash,
        final_hash=spec.content_hash,
        gaps=gaps,
        human_adopted_note_ids=adopted,
        automatic_resolution_ids=automatic,
        added_criteria=added,
        added_executable_criteria=sorted(executable),
        effective_anchor_ids=sorted(effective),
        tokens_per_effective_gap=(
            round(total_tokens / len(effective), 2) if effective and total_tokens else None
        ),
    )
