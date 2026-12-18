import type { CritiqueNote, GoalSpec, RunEvent, RunProjection } from "../api/types";
import { publicActor, publicId } from "./evidenceId";

type Requirement = GoalSpec["requirements"][number];

// Only the live run holds these snapshots. A save event has a fingerprint, not a body.
export function priorGoals(run: RunProjection, previous: RunProjection | null, seen: GoalSpec[]) {
  const current = run.spec;
  if (!current) return [];
  const review = run.approval_reviews?.approve_spec;
  const approved = review?.target_hash === current.content_hash ? review.baseline : null;
  const byHash = new Map<string, GoalSpec>();
  if (approved && "requirements" in approved) byHash.set(approved.content_hash, approved);
  if (previous?.run_id === run.run_id && previous.spec && previous.spec.spec_id === current.spec_id) {
    for (const snapshot of [previous.spec, ...seen]) {
      if (snapshot.spec_id === current.spec_id && snapshot.version <= current.version) {
        byHash.set(snapshot.content_hash, snapshot);
      }
    }
  }
  byHash.delete(current.content_hash);
  return [...byHash.values()].slice(0, 8);
}

function criteria(req?: Requirement) {
  if (req?.ears_criteria?.length) {
    return req.ears_criteria.map(ac => ({
      id: ac.id, text: [ac.pattern, ac.condition, ac.outcome].filter(Boolean).join(" · "),
    }));
  }
  return (req?.acceptance_criteria ?? []).map(text => ({ id: "", text }));
}

type Check = ReturnType<typeof criteria>[number];

export function criterionCount(spec: GoalSpec) {
  return spec.requirements.reduce((sum, item) => sum + criteria(item).length, 0);
}

// Match stable EARS ids before reporting edits. Plain text has no stable identity.
function compareChecks(before?: Requirement, after?: Requirement) {
  const old = criteria(before);
  const added: Check[] = [];
  const edited: { from: Check; to: Check }[] = [];
  for (const item of criteria(after)) {
    const index = old.findIndex(c => c.id === item.id && c.text === item.text);
    if (index !== -1) old.splice(index, 1);
    else added.push(item);
  }
  const extra = added.filter(item => {
    if (!item.id) return true;
    const index = old.findIndex(c => c.id === item.id);
    if (index === -1) return true;
    edited.push({ from: old.splice(index, 1)[0], to: item });
    return false;
  });
  return { added: extra, removed: old, edited };
}

function indexRequirements(spec: GoalSpec) {
  const items = new Map<string, Requirement[]>();
  for (const req of spec.requirements) {
    const group = items.get(req.id) ?? [];
    group.push(req);
    items.set(req.id, group);
  }
  return items;
}

export function compareRequirements(before: GoalSpec, after: GoalSpec) {
  const left = indexRequirements(before);
  const right = indexRequirements(after);
  // A reference to an acceptance criterion is only useful when it has one owner.
  const owners = new Map<string, string | null>();
  for (const item of [...before.requirements, ...after.requirements]) {
    for (const ref of [item.id, ...(item.ears_criteria ?? []).map(c => c.id)]) {
      const key = ref.trim().toUpperCase();
      if (key) owners.set(key, owners.has(key) && owners.get(key) !== item.id ? null : item.id);
    }
  }
  return [...new Set([...right.keys(), ...left.keys()])].map(id => {
    const from = left.get(id) ?? [];
    const to = right.get(id) ?? [];
    const ambiguous = !id.trim() || from.length > 1 || to.length > 1;
    const checks = ambiguous ? compareChecks() : compareChecks(from[0], to[0]);
    const changed = from[0]?.description !== to[0]?.description ||
      from[0]?.actor !== to[0]?.actor || from[0]?.source_ref !== to[0]?.source_ref ||
      checks.added.length + checks.removed.length + checks.edited.length > 0;
    const kind = ambiguous ? "待核对" : !from.length ? "新增" : !to.length ? "移除" :
      changed ? "修改" : "未变";
    const notes = (after.minority_notes ?? []).filter(note => to[0]?.source_ref === note.id ||
      note.summary.startsWith(`[${id}]`) ||
      note.evidence_refs?.some(ref => owners.get(ref.trim().toUpperCase()) === id));
    return { id, from, to, kind, checks, notes } as const;
  });
}

export type RequirementChange = ReturnType<typeof compareRequirements>[number];

export function saveOf(run: RunProjection, spec: GoalSpec) {
  return run.key_outputs.find(item => item.kind === "spec" && item.artifact_id === spec.spec_id &&
    item.version === spec.version && item.content_hash === spec.content_hash)?.event_seq;
}

// Only keep explicit references, never display free-form event payloads as a rationale.
export function revisionEvidence(event: RunEvent) {
  const p = event.payload ?? {};
  const ids = new Set<string>();
  const audit = { seq: event.event_seq, revision: event.state_revision };
  if (event.event_type === "spec.resynthesized" && typeof p.spec_hash === "string") {
    return { ...audit, kind: "resynthesis", hash: p.spec_hash } as const;
  }
  const interjection = event.event_type === "deliberation.human_interjected" &&
    (event.stage === "align_deliberation" || p.stage === "align_deliberation");
  if (interjection && publicId(p.target_id)) ids.add(p.target_id);
  if ((event.event_type === "run.revision_requested" || event.event_type === "spec.clarification_note")
      && typeof p.feedback === "string") {
    for (const match of p.feedback.matchAll(/^\[([^\]\r\n]+)\]/gm)) {
      for (const ref of match[1].split(" / ")) {
        const id = ref.split(" · ")[0];
        if (publicId(id)) ids.add(id);
      }
    }
  }
  if (ids.size) return { ...audit, kind: "proposal", actor: publicActor(event.actor), ids, interjection } as const;
}

type Evidence = NonNullable<ReturnType<typeof revisionEvidence>>;
export function revisionProposals(rows: Evidence[], start: number, end: number, hash: string) {
  // Stage 1 appends the human intervention *after* saving and resynthesizing the spec.
  const synthesis = rows.find(r => r.kind === "resynthesis" && r.hash === hash && r.seq === end + 1);
  return rows.filter((r): r is Extract<Evidence, { kind: "proposal" }> =>
    r.kind === "proposal" && (r.interjection
      ? !!synthesis && r.revision === synthesis.revision && r.seq === synthesis.seq + 1
      : r.seq > start && r.seq < end));
}

export function resolutionOf(note: CritiqueNote) {
  const text = note.resolved ? note.resolution_note?.trim() : undefined;
  if (!text) return;
  const reason = text.replace(/^\[(adopt|accept_risk|defer_out_of_scope)\]\s*/, "");
  const label = /^(?:\[adopt\]|已?采纳|adopted\b|accepted\b(?! with risk))/i.test(text) ? "采纳理由"
    : text.startsWith("[accept_risk]") ? "已带风险放行"
    : text.startsWith("[defer_out_of_scope]") ? "已移出本期范围" : "处理说明";
  return { label, reason };
}

export function impactedModules(run: RunProjection, before: GoalSpec, after: GoalSpec, row: RequirementChange) {
  const design = run.design;
  if (!design) return;
  const bound = [after, before].find(s => s.spec_id === design.spec_id && s.content_hash === design.spec_hash);
  if (!bound) return;
  const modules = bound === after
    ? run.traceability_matrix.find(r => r.requirement_id === row.id)?.design_modules ?? []
    : design.modules.filter(m => m.requirement_refs.includes(row.id));
  return { version: bound.version, modules };
}
