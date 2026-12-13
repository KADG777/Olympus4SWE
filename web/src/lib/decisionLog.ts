import type { collaborationEvent } from "./collaboration";
import { publicEvidenceSummary, publicId } from "./evidenceId";

type Evidence = ReturnType<typeof collaborationEvent>;
const extra = new Map([
  ["spec.clarified", "已记录澄清回答"], ["spec.clarification_note", "已补充澄清说明"],
  ["deliberation.human_interjected", "人工补充评审意见"], ["craft.clarification_recorded", "已记录澄清回答"],
  ["graph.node_paused", "工作流节点暂停"],
  ["run.paused", "运行已暂停"], ["run.resumed", "运行已恢复"], ["graph.failed", "工作流执行中断"],
  ["post_dag.repair_applied", "交付修复已应用"], ["task.requeued", "任务重新入队"],
  ["task.provider_timeout_retry", "调用超时，准备重试"], ["task.budget_paused", "预算不足，任务暂停"],
  ["task.turn_cancelled", "本轮执行已取消"],
]);

// The event feed is newest first. Never attach a later task outcome to a different plan.
export function decisionLog(rows: Evidence[]) {
  const touched = new Set<string>();
  const records = [];
  const boundary = rows.find(row => ["plan.saved", "run.reopened", "run.revision_requested"].includes(row.event_type ?? ""));
  for (let i = rows.length - 1; i >= 0; i--) {
    const row = rows[i];
    const type = row.event_type ?? "";
    if (["plan.saved", "run.reopened", "run.revision_requested"].includes(type)) {
      touched.clear();
    }
    const label = extra.get(type) ?? (row.category ? row.label : undefined);
    if (!label) continue;
    const task = row.task_id;
    const delivery = type.startsWith("post_dag.") || task === "post-dag" ||
      type === "product.verified" || type === "delivery.checks_completed";
    const topic = row.category === "审批" ? "审批" : delivery ? "交付复核" : task ? "任务处置" : "运行控制";
    const failure = row.category === "故障" || row.decision === "rejected" || type === "graph.failed";
    if (!delivery && task) {
      if (row.category === "审查与验收" && !touched.has(task)) continue;
      if (failure || row.category === "人工干预" || row.category === "重试" || extra.has(type)) touched.add(task);
    }
    records.push({ row, topic, label, failure, current: row.event_seq > (boundary?.event_seq ?? 0) });
  }
  return records.reverse();
}

// Surface the latest exception and what followed in the same scope. A swimlane
// report (possibly from a previous attempt) is not a task acceptance.
export function recoveryTrail(records: ReturnType<typeof decisionLog>, task?: string, attempt?: number) {
  const failure = records.find(item => item.current && item.row.category === "故障" &&
    (task ? item.row.task_id === task && (!attempt || !item.row.attempt || item.row.attempt === attempt) :
      item.topic === "交付复核" || item.topic === "任务处置"));
  if (!failure) return [];
  const trail = [failure];
  const delivery = failure.topic === "交付复核";
  const steps = delivery ? ["post_dag.repair_applied", "product.verified", "post_dag.repro_rechecked", "review.verdict_recorded"]
    : ["task.retried_by_human", "task.reassigned_human", "task.requeued", "task.leased",
      "task.accepted_with_risk", "task.accepted"];
  const seen = new Set<string>();
  for (let i = records.indexOf(failure) - 1; i >= 0; i--) {
    const next = records[i];
    const row = next.row;
    const type = row.event_type ?? "";
    if (next.topic !== failure.topic || (!delivery && row.task_id !== failure.row.task_id) ||
        (row.attempt && failure.row.attempt && row.attempt < failure.row.attempt) ||
        !steps.includes(type) || seen.has(type)) continue;
    seen.add(type);
    trail.push(next);
    if (type === "task.accepted" || type === "task.accepted_with_risk") break;
  }
  return trail;
}

const statuses = new Map([
  ["open", "等待 Zeus 裁决"], ["bounced_hermes", "退回 Hermes 补充证据"],
  ["awaiting_user", "等待人工裁决"], ["zeus_resolved", "Zeus 已裁决，待应用"],
  ["user_resolved", "人工已裁决，待应用"], ["applied", "裁决已应用"],
  ["fenced", "裁决未应用，需核对状态"], ["superseded", "已被新工单取代"],
]);
const risks = new Map([["low", "低风险"], ["medium", "中风险"], ["high", "高风险"]]);
const categories = new Map([
  ["decision", "决策请求"], ["clarification", "待澄清"], ["approval", "审批"],
  ["blocked", "执行受阻"], ["failed", "执行失败"], ["gate_timeout", "审批超时"], ["emergency", "紧急事项"],
]);

// GlobalStore tickets are separate from run events. Project only bounded, public fields
// from a user-selected EscalationPacket export. Never read ruling payloads or option text.
export function readTickets(json: string, runId: string) {
  const input: unknown = JSON.parse(json);
  const entries: unknown[] = Array.isArray(input) ? input : [input];
  if (!entries.length || entries.length > 100) throw Error();
  const ids = new Set<string>();
  return entries.map(value => {
    if (!value || typeof value !== "object" || Array.isArray(value)) throw Error();
    const p = value as Record<string, unknown>;
    const id = p.escalation_id;
    const status = p.status;
    const source = p.resolution_source ?? null;
    const user = p.scope === "user_inbox";
    const date = p.updated_at;
    const round = p.round_index;
    if (p.run_id !== runId || typeof id !== "string" || !/^esc-[a-f0-9]{12}$/.test(id) || ids.has(id) ||
        typeof status !== "string" || !statuses.has(status) ||
        typeof p.category !== "string" || !categories.has(p.category) ||
        typeof p.risk_tier !== "string" || !risks.has(p.risk_tier) ||
        typeof round !== "number" || !Number.isSafeInteger(round + 1) || round < 0 ||
        typeof date !== "string" || !/^\d{4}-\d\d-\d\dT/.test(date) || !Number.isFinite(Date.parse(date)) ||
        (!user && p.scope !== "zeus_internal") ||
        (!user && (p.risk_tier === "high" || p.category === "emergency" || round >= 2)) ||
        (source !== null && source !== (user ? "user" : "zeus_auto")) ||
        (["open", "bounced_hermes"].includes(status) && (user || source)) ||
        (status === "awaiting_user" && (!user || source)) ||
        (status === "zeus_resolved" && source !== "zeus_auto") ||
        (status === "user_resolved" && source !== "user")) throw Error();
    ids.add(id);
    return {
      id, status, label: statuses.get(status)!, risk: risks.get(p.risk_tier)!, high: p.risk_tier === "high",
      category: categories.get(p.category)!, round, updated: Date.parse(date),
      gate: publicId(p.gate) ? p.gate : undefined, question: publicEvidenceSummary(p.question_summary),
      source: source === "zeus_auto" ? "Zeus 自动裁决" : source === "user" ? "人工裁决" : undefined,
    };
  }).sort((a, b) => b.updated - a.updated);
}
