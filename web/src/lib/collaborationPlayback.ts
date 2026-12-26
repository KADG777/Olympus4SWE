import type { RunProjection } from "../api/types";
import type { Evidence } from "./collaboration";
import { buildExecutionTimeline, type TimelineRow } from "./executionTimeline";

export type Attempt = TimelineRow & { task: string; attempt: number };
export type Playback = NonNullable<ReturnType<typeof buildPlayback>>;

export function midpoint(row: TimelineRow) {
  return row.start.us + Math.floor(((row.end?.us ?? row.start.us) - row.start.us) / 2);
}

// Only the current plan can be joined to the DAG. Earlier versions may reuse task IDs.
export function buildPlayback(run: RunProjection, rows: Evidence[]) {
  const boundary = rows.findIndex(row => row.time?.kind === "plan");
  const current = rows.slice(0, boundary < 0 ? rows.length : boundary);
  const ids = new Set(run.dag.nodes.map(task => task.task_id));
  const timeline = buildExecutionTimeline(current.flatMap(({ time }) =>
    time && "task" in time && ids.has(time.task) ? [time] : []));
  if (!timeline.complete) return;
  const attempts = timeline.rows.filter((row): row is Attempt => !!row.task && !!row.attempt);
  const first = timeline.first;
  const last = current[0].us;
  if (last === undefined || last <= first) return;
  const lifecycle = new Map<string, Evidence[]>();
  const byStart = new Map(attempts.map(row => [row.start.seq, row]));
  // A time cursor must correspond to one causal event prefix, even across retries.
  let previous = last;
  for (const row of current) {
    if (row.event_seq < attempts[0].start.seq) break;
    if (row.us === undefined || row.us > previous) return;
    previous = row.us;
    if (row.task_id && ids.has(row.task_id) && handoffs.has(row.event_type ?? "")) {
      const events = lifecycle.get(row.task_id) ?? [];
      events.push(row);
      lifecycle.set(row.task_id, events);
      continue;
    }
    const event = row.time;
    if (!event || !("task" in event) || !ids.has(event.task)) continue;
    if (event.kind === "lease" && !byStart.has(row.event_seq)) continue;
    const events = lifecycle.get(event.task) ?? [];
    events.push(row);
    lifecycle.set(event.task, events);
  }

  const jumps: { label: string; at: number; item?: string }[] = [{ label: "执行开始", at: first }];
  const retry = attempts.find(row => row.attempt > 1 && row.end);
  if (retry) jumps.push({ label: "首次重试", at: midpoint(retry), item: "task:" + retry.task });
  const edges = new Map<number, number>();
  for (const row of attempts) {
    if (!row.end || row.end.us <= row.start.us) continue;
    edges.set(row.start.us, (edges.get(row.start.us) ?? 0) + 1);
    edges.set(row.end.us, (edges.get(row.end.us) ?? 0) - 1);
  }
  let count = 0;
  let peakAt: number | undefined;
  const times = Array.from(edges.keys()).sort((a, b) => a - b);
  for (const [index, start] of times.entries()) {
    count += edges.get(start) ?? 0;
    if (count === timeline.peak && count > 1 && peakAt === undefined) {
      peakAt = start + Math.floor((times[index + 1] - start) / 2);
      jumps.push({ label: "峰值并行", at: peakAt });
    }
  }
  const peak = peakAt;
  if (peak !== undefined) {
    const next = attempts.find(row => row.start.us > peak && row.end && row.end.us > row.start.us);
    if (next) {
      // Stop inside the new overlap, before another task finishes and hides the handoff.
      const until = times.find(us => us > next.start.us) ?? last;
      const at = next.start.us + Math.floor((until - next.start.us) / 2);
      jumps.push({ label: "下一项接入", at, item: "task:" + next.task });
    }
  }
  for (const [label, event] of [
    ["审查未通过", current.find(e => e.task_id === "post-dag" && e.event_type === "review.verdict_recorded" && e.passed === false)],
    ["应用修复", current.find(e => e.event_type === "post_dag.repair_applied")],
    ["复核通过", current.find(e => e.task_id === "post-dag" && e.event_type === "review.verdict_recorded" && e.passed === true)],
  ] as const) {
    if (event?.us !== undefined && event.us >= first) jumps.push({ label, at: event.us, item: "delivery" });
  }
  jumps.sort((a, b) => a.at - b.at);
  return { first, last, attempts, byStart, lifecycle, jumps, peak: timeline.peak, peakAt };
}

const handoffs = new Map([
  ["task.retried_by_human", "ready"], ["task.reassigned_human", "ready"],
  ["task.accepted_with_risk", "risk"],
]);
const states = new Map([
  ["task.verifying", "checking"], ["task.accepted", "accepted"], ["task.requeued", "ready"],
  ["task.failed", "failed"], ["task.blocked", "blocked"], ["task.budget_paused", "paused"],
  ["task.cancelled", "cancelled"], ["task.turn_cancelled", "cancelled"],
]);

export function replayTask(replay: Playback, id: string, through: number) {
  const events = replay.lifecycle.get(id);
  const latest = events?.find(e => e.event_seq <= through);
  const intervention = handoffs.get(latest?.event_type ?? "");
  if (intervention) return { status: intervention };
  const lease = events?.find(e => e.event_seq <= through && e.time?.kind === "lease");
  if (!lease) return { status: "waiting" };
  const row = replay.byStart.get(lease.event_seq);
  if (!row?.end) return { status: "unconfirmed" };
  const finish = row.end;
  if (finish.seq > through) return { status: "running" };
  const end = events?.find(e => e.event_seq <= through && e.event_seq >= finish.seq &&
    e.lease_generation === lease.lease_generation);
  return { status: states.get(end?.event_type ?? "") ?? "idle", duration: (row.end.us - row.start.us) / 1000 };
}
