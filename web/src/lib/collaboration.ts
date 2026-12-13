import type { DagNode, RunEvent, RunProjection } from "../api/types";
import { publicEvidenceSummary, publicId } from "./evidenceId";
import { eventEvidence } from "./eventEvidence";
import { buildExecutionTimeline, timelineEvent } from "./executionTimeline";
import { LIVE_TASK_STATUSES, taskDisplayStatus } from "./labels";

const gods = new Map([
  ["align", "Prometheus"], ["prometheus", "Prometheus"], ["design", "Athena"],
  ["orchestrate", "Athena"], ["athena", "Athena"], ["hephaestus", "Hephaestus"],
  ["momus", "Momus"], ["argus", "Argus"], ["zeus", "Zeus"], ["hermes", "Hermes"],
  ["chronos", "Chronos"],
]);

function count(value: unknown) {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0 ? value : undefined;
}

export function settledTokens(event: RunEvent) {
  const p = event.payload ?? {};
  if (event.event_type !== "budget.settled" || p.unknown === true) return;
  const amounts = [p.input_tokens, p.output_tokens, p.cache_read_tokens ?? 0, p.cache_write_tokens ?? 0].map(count);
  // Reasoning is already part of output.
  if (amounts.every(n => n !== undefined)) return amounts.reduce((sum, n) => sum + n, 0);
}

// Retain only public identifiers, typed measures and the reference needed for version matching.
export function collaborationEvent(event: RunEvent) {
  const { record, label, category } = eventEvidence(event);
  const p = event.payload ?? {};
  const type = record.event_type;
  const hash = type === "approval.recorded" ? p.target_hash : p.content_hash;
  const tokens = settledTokens(event);
  return {
    ...record, label, category, tokens, time: timelineEvent(event),
    hash: typeof hash === "string" ? hash : undefined,
    important: type === "review.verdict_recorded" ? count(p.important_count) : undefined,
    reason: type === "review.verdict_recorded" && record.passed === false
      ? publicEvidenceSummary(p.summary) : undefined,
  };
}

type Evidence = ReturnType<typeof collaborationEvent>;
type Item = {
  id: string; title: string; status: string; task?: DagNode; duration?: number;
  events: Evidence[]; version?: number;
};
export type Participant = {
  name: string; events: Evidence[]; links: Map<string, Evidence>; active: Set<string>; right: boolean;
};

const shifts = new Set(["task.leased", "task.verifying", "task.blocked", "task.accepted",
  "approval.recorded", "review.verdict_recorded", "turn.receipt", "product.verified",
  "spec.saved", "plan.saved", "design.saved", "post_dag.repair_applied"]);

export function collaborationMap(run: RunProjection, rows: Evidence[]) {
  const people = new Map<string, Participant>();
  const items = new Map<string, Item>();
  const versions = new Map<string, string>();
  for (const [id, title, doc, approved] of [
    ["spec", "需求规格", run.spec, run.spec_approved],
    ["design", "架构规格", run.design, run.design_approved],
    ["plan", "任务计划", run.plan, run.plan_approved],
  ] as const) {
    if (!doc) continue;
    items.set(id, { id, title, status: approved ? "approved" : "pending", version: doc.version, events: [] });
    if (doc.content_hash) versions.set(doc.content_hash, id);
  }
  // Task IDs can be reused across plans. Never join older evidence onto a revised graph.
  const boundary = rows.find(row => ["plan.saved", "run.reopened", "run.revision_requested"].includes(row.event_type ?? ""));
  const timeline = buildExecutionTimeline(rows.flatMap(row => row.time ? [row.time] : []));
  const intervals = new Map(timeline.rows.filter(row => row.task && row.start.seq > (boundary?.event_seq ?? 0))
    .map(row => [row.task, row]));
  for (const task of run.dag.nodes) {
    if (!publicId(task.task_id)) continue;
    const id = "task:" + task.task_id;
    const span = intervals.get(task.task_id);
    const duration = span?.end && span.attempt === task.attempt ? (span.end.us - span.start.us) / 1000 : undefined;
    items.set(id, { id, task, title: task.title, status: taskDisplayStatus(task, run), events: [], duration });
  }
  const delivery: Item = { id: "delivery", title: "交付复核", status: run.post_dag?.status ?? "idle", events: [] };
  const actors = new Map<Evidence, Participant>();
  for (const row of rows) {
    const type = row.event_type;
    if (!type || !row.actor) continue;
    const [prefix, suffix, extra] = row.actor.split(":");
    const name = gods.get(prefix.toLowerCase()) ?? row.actor;
    const current = row.event_seq > (boundary?.event_seq ?? 0);
    let item: Item | undefined;
    if (row.hash && (type === "approval.recorded" || /^(plan|design|spec)\.saved$/.test(type))) {
      item = items.get(versions.get(row.hash) ?? "");
    } else if (current && (row.task_id === "post-dag" || type.startsWith("post_dag.") ||
        type === "product.verified" || type === "delivery.checks_completed")) {
      item = delivery;
    } else if (current && row.task_id) {
      item = items.get("task:" + row.task_id);
    } else if (current && type === "budget.settled" && name === "Hephaestus" && suffix && !extra) {
      item = items.get("task:" + suffix);
    }
    if (!item && !gods.has(prefix.toLowerCase()) && !row.tool &&
        type !== "budget.settled" && type !== "agent.swimlane" && type !== "approval.recorded" &&
        type !== "turn.receipt" && type !== "review.verdict_recorded") continue;
    let person = people.get(name);
    if (!person) {
      person = { name, events: [], links: new Map(), active: new Set(),
        right: ["Momus", "Argus", "Chronos"].includes(name) };
      people.set(name, person);
    }
    person.events.push(row);
    actors.set(row, person);
    if (!item) continue;
    item.events.push(row);
    // A line denotes recorded participation, never a guessed agent-to-agent message.
    const prior = person.links.get(item.id);
    if (!prior || (!shifts.has(prior.event_type ?? "") && shifts.has(type))) person.links.set(item.id, row);
  }
  if (delivery.events.length) items.set(delivery.id, delivery);
  for (const item of items.values()) {
    const task = item.task;
    if (!task || !LIVE_TASK_STATUSES.has(task.status) || ["failed", "completed", "cancelled", "paused"].includes(run.status)) continue;
    const lease = item.events.find(row => row.event_type === "task.leased");
    const last = item.events.find(row => row.event_seq >= (lease?.event_seq ?? 0) &&
      (row.attempt === undefined || row.attempt === task.attempt) &&
      (task.status === "verifying" ? row.event_type === "task.verifying" :
        row.event_type?.startsWith("agent.") || row.event_type === "budget.settled"));
    const person = last && actors.get(last);
    if (person) person.active.add(item.id);
  }
  // Position each role near its associated tasks to reduce crossing lines.
  const order = new Map(Array.from(items.keys(), (id, index) => [id, index]));
  const center = (p: Participant) => p.links.size
    ? Array.from(p.links.keys()).reduce((sum, id) => sum + (order.get(id) ?? 0), 0) / p.links.size : -1;
  const participants = Array.from(people.values()).sort((a, b) => center(a) - center(b) ||
    a.events[a.events.length - 1].event_seq - b.events[b.events.length - 1].event_seq);
  return { participants, items: Array.from(items.values()), peak: timeline.peak };
}
