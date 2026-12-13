import { useEffect, useMemo, useRef, useState } from "react";

import type { RunProjection } from "../api/types";
import { useRunEventHistory } from "../api/useRunEventHistory";
import { useI18n, useT } from "../i18n";
import { collaborationEvent, collaborationMap, type Participant } from "../lib/collaboration";
import { publicEvidenceSummary } from "../lib/evidenceId";
import { formatDurationMs, statusMeta, type Variant } from "../lib/labels";
import type { Workbench } from "../state/workbench";
import { Olympian } from "./Olympian";
import { DecisionCenter, focusResolution } from "./DecisionCenter";
import { Badge, Notice } from "./ui";
import "../styles/collaboration.css";

type MapData = ReturnType<typeof collaborationMap>;
type Work = MapData["items"][number];
type Selection = { person: string } | { item: string };
const roles = new Map([
  ["Zeus", "全局协调"], ["Hermes", "项目调度"], ["Prometheus", "需求分析"], ["Athena", "架构与编排"],
  ["Hephaestus", "代码实现"], ["Argus", "独立审查"], ["Momus", "多维评审"], ["Chronos", "调度与验收"],
  ["intake", "输入分流"],
]);

function role(name: string) {
  return roles.get(name.replace(/^Hephaestus-\d+$/, "Hephaestus")) ?? "参与者";
}

function WorkButton({ item, selected, choose }: { item: Work; selected: boolean; choose: () => void }) {
  const t = useT();
  const meta = statusMeta(item.status, item.task?.accepted_risk_reason);
  const extra = new Map<string, [string, Variant]>([
    ["approved", ["已批准", "ok"]], ["pending", ["待确认", "warn"]], ["passed", ["通过", "ok"]],
    ["repairing", ["修复中", "live"]], ["idle", ["已有记录", "muted"]],
  ]);
  const [label, tone] = extra.get(item.status) ?? [meta.label, meta.variant];
  const title = item.task ? item.title : t(item.title);
  return <button type="button" className="coop-work" data-tone={tone} aria-pressed={selected}
    title={title} onClick={choose}>
    <span><strong>{title}</strong>
      <small>{item.task?.task_id ?? (item.version ? "v" + item.version : "post-dag")}
        {item.duration ? " · " + formatDurationMs(item.duration) : ""}</small>
    </span>
    <Badge variant={tone}>{t(label)}</Badge>
  </button>;
}

// Matching space-around columns keep curve endpoints centered without measuring the DOM on SSE updates.
function Links({ people, items, selected, previous, right }: {
  people: Participant[]; items: Work[]; selected: Selection; previous: number; right: boolean;
}) {
  return <svg className="coop-links" aria-hidden="true" viewBox="0 0 100 100" preserveAspectRatio="none">
    {people.map((person, i) => items.map((item, j) => {
      const evidence = person.links.get(item.id);
      if (!evidence) return null;
      const from = (i + .5) * 100 / people.length;
      const to = (j + .5) * 100 / items.length;
      const lit = "person" in selected ? person.name === selected.person : item.id === selected.item;
      const path = right ? `M100 ${from} C45 ${from} 55 ${to} 0 ${to}` : `M0 ${from} C55 ${from} 45 ${to} 100 ${to}`;
      return <path key={person.name + ":" + item.id + ":" + evidence.event_seq}
        d={path} data-lit={lit} data-flow={evidence.event_seq > previous} vectorEffect="non-scaling-stroke"/>;
    }))}
  </svg>;
}

function CollaborationMap({ data, selected, choose, previous }: {
  data: MapData; selected: Selection; choose: (selection: Selection) => void; previous: number;
}) {
  const t = useT();
  const { participants, items } = data;
  const left = participants.filter(p => !p.right);
  const right = participants.filter(p => p.right);
  function column(people: Participant[]) {
    return <div className="coop-column">{people.map(person =>
      <button key={person.name} type="button" className="coop-person"
        aria-pressed={"person" in selected && selected.person === person.name}
        data-busy={person.active.size > 0} onClick={() => choose({ person: person.name })}>
        <Olympian name={person.name} />
        <strong>{person.name}</strong>
        <small>{t(role(person.name))}{person.active.size > 0 && " · " + t("运行中")}</small>
      </button>)}</div>;
  }
  const height = Math.max(items.length * 59, left.length * 124, right.length * 124, 270);
  return <div className="coop-canvas">
    <div className="coop-grid coop-labels" aria-hidden="true">
      <span>{t("参与角色")}</span><span>{t("任务与产物")}</span><span>{t("审查与调度")}</span>
    </div>
    <div className="coop-grid" style={{ height }}>
      {column(left)}
      <Links people={left} items={items} selected={selected} previous={previous} right={false} />
      <div className="coop-column">{items.map(item => <WorkButton key={item.id} item={item}
        selected={"item" in selected && selected.item === item.id} choose={() => choose({ item: item.id })} />)}
        {!items.length && <p className="view-note">{t("尚无可关联的任务或产物。")}</p>}
      </div>
      <Links people={right} items={items} selected={selected} previous={previous} right />
      {column(right)}
    </div>
  </div>;
}

function Details({ data, person, item, run, workbench, choose }: {
  data: MapData; person?: Participant; item?: Work; run: RunProjection; workbench: Workbench;
  choose: (selection: Selection) => void;
}) {
  const { t, locale } = useI18n();
  const events = person?.events ?? item?.events ?? [];
  const tools = new Map<string, { count: number; seq: number }>();
  for (const event of events) {
    if (!event.tool) continue;
    const usage = tools.get(event.tool) ?? { count: 0, seq: event.event_seq };
    usage.count++;
    tools.set(event.tool, usage);
  }
  const openEvent = (eventSeq: number) => workbench.openOracleTab(run.run_id, { view: "events", eventSeq });
  const calls = events.filter(e => e.event_type === "budget.settled");
  const tokens = calls.length && calls.every(e => e.tokens !== undefined)
    ? calls.reduce((total, e) => total + (e.tokens ?? 0), 0).toLocaleString(locale) : "—";
  const important = events.filter(e => e.category || e.event_type === "turn.receipt" ||
    e.event_type === "post_dag.repair_applied" || e.event_type?.endsWith(".saved"));
  const evidence = important.length ? important : events;
  const [limit, setLimit] = useState(5);
  const task = item?.task;
  const current = item && run.key_outputs.find(output => output.current && output.kind === item.id);
  const related = data.items.filter(work => person?.links.has(work.id))
    .sort((a, b) => Number(person?.active.has(b.id)) - Number(person?.active.has(a.id)));
  const actors = data.participants.filter(p => item && p.links.has(item.id));
  return <aside className="coop-detail" aria-label={t("协作详情")}>
    <header>
      {person && <Olympian name={person.name} />}
      <div><h3>{person?.name ?? (task ? task.title : t(item?.title ?? ""))}</h3>
        <small>{person ? t(role(person.name)) : task?.task_id ?? (item?.version ? "v" + item.version : "post-dag")}</small>
      </div>
    </header>
    {task && <button type="button" className="btn" onClick={() => {
      workbench.selectTask(task.task_id);
      workbench.setTab("artifacts");
      document.getElementById("dock-title")?.focus();
    }}>{t("查看任务产物")} ↗</button>}
    {current && <button className="btn" type="button" onClick={() => void workbench.openOutput(current)}>
      {t("查看产物")} ↗</button>}
    {item?.id === "delivery" && run.delivery_acceptance?.product_verification &&
      <button type="button" className="btn" onClick={() => workbench.showProductEvidence()}>{t("查看实机验证")} ↗</button>}
    <dl>
      <div><dt>{t("已结算调用")}</dt><dd>{calls.length}</dd></div>
      <div><dt>Token</dt><dd>{tokens}</dd></div>
      <div><dt>{t("工具调用")}</dt><dd>{events.filter(e => e.event_type === "agent.tool_finished").length}</dd></div>
    </dl>
    {tools.size > 0 && <div className="coop-tags">{Array.from(tools, ([name, usage]) =>
      <button className="btn" key={name} type="button" title={t("查看事件 {n}", { n: usage.seq })}
        onClick={() => openEvent(usage.seq)}>{name} ×{usage.count} ↗</button>)}</div>}
    {related.length > 0 && <div className="coop-tags">{related.map(work =>
      <button type="button" className="btn" key={work.id} onClick={() => choose({ item: work.id })}>
        {person?.active.has(work.id) && "▶ "}{work.task?.task_id ?? t(work.title)}</button>)}</div>}
    {actors.length > 0 && <div className="coop-tags">{actors.map(actor =>
      <button type="button" className="btn" key={actor.name} onClick={() => choose({ person: actor.name })}>
        {actor.name}</button>)}</div>}
    {task?.blocker && <Notice level="warn">{publicEvidenceSummary(task.blocker.detail) ?? t("阻塞")}</Notice>}
    <h4>{t("协作记录")}</h4>
    {!evidence.length && <p className="view-note">{t("暂无相关记录。")}</p>}
    {evidence.slice(0, limit).map(e => {
      const rejected = e.passed === false || e.decision === "rejected" || e.category === "故障";
      const verdict = run.post_dag?.latest_argus_verdict;
      const sameReview = e.task_id === "post-dag" && e.event_type === "review.verdict_recorded" &&
        run.post_dag?.rounds?.filter(r => r.phase === "review").at(-1)?.event_seq === e.event_seq;
      const reason = e.reason ?? (sameReview && verdict?.passed === false ? publicEvidenceSummary(verdict.summary) : undefined);
      return <button className="coop-event" type="button" key={e.event_seq} data-rejected={rejected}
        onClick={() => openEvent(e.event_seq)}>
        <span><strong>{e.label ? t(e.label) : e.event_type === "turn.receipt" ? t("Turn receipt") : e.event_type}</strong>
          <small>{e.actor}{e.task_id && !e.actor?.endsWith(":" + e.task_id) ? " · " + e.task_id : ""}</small>
          {rejected && <small>{reason ?? (e.important ? t("{n} 项重要问题", { n: e.important }) : t("未记录具体原因"))}</small>}
        </span><code>#{e.event_seq} ↗</code>
      </button>;
    })}
    {limit < evidence.length && <button type="button" className="btn" onClick={() => setLimit(limit + 8)}>{t("更多记录")}</button>}
  </aside>;
}

export function CollaborationView({ projection: run, workbench }: { projection: RunProjection; workbench: Workbench }) {
  const t = useT();
  const { history, failed, loading, retry } = useRunEventHistory(run.run_id, run.latest_event_seq, true, collaborationEvent);
  const [selection, select] = useState<Selection | null>(null);
  const [decisions, setDecisions] = useState(false);
  const initial = useRef<number | null>(null);
  const last = useRef<MapData | null>(null);
  const ready = history?.through === run.latest_event_seq;
  // Keep the last coherent map while a newer projection's event prefix is still loading.
  const fresh = useMemo(() => ready && history ? collaborationMap(run, history.rows) : null, [run, history, ready]);
  useEffect(() => {
    if (fresh) {
      last.current = fresh;
      initial.current ??= run.latest_event_seq;
    }
  }, [fresh, run.latest_event_seq]);
  const data = fresh ?? last.current ?? { participants: [], items: [], peak: 0 };
  const previous = initial.current ?? Infinity;
  const { participants, items } = data;
  const missing = [...roles.keys()].filter(name => name !== "intake" &&
    !participants.some(p => p.name.replace(/^Hephaestus-\d+$/, "Hephaestus") === name));
  const quiet = selection && "person" in selection && missing.includes(selection.person) ? selection.person : undefined;
  const item = selection && "item" in selection ? items.find(i => i.id === selection.item) : undefined;
  const person = item ? undefined : (selection && "person" in selection
    ? participants.find(p => p.name === selection.person) : undefined) ??
    participants.find(p => p.active.size) ?? participants.find(p => p.events.some(e => e.passed === false)) ??
    participants.at(0);
  const chosen = item ?? (!person ? items[0] : undefined);
  const selected = quiet ? { person: quiet } : person ? { person: person.name } : { item: chosen?.id ?? "" };
  const detail = useRef<HTMLDivElement>(null);
  function choose(next: Selection) {
    select(next);
    const node = detail.current;
    if (node && node.getBoundingClientRect().top > (node.previousElementSibling?.getBoundingClientRect().top ?? Infinity)) {
      node.focus({ preventScroll: true });
      node.scrollIntoView({ block: "start" });
    }
  }
  const waiting = run.status === "awaiting_human" && (run.hitl_banner || Object.keys(run.approval_reviews ?? {}).length);
  return <section className="view coop" data-pane="collaboration" aria-labelledby="coop-title">
    <header className="view-head">
      <div className="coop-tags">
        <h2 className="view-title" id="coop-title">{t("智能体协作地图")}</h2>
        <div className="architecture-switch">
          <button type="button" className="btn" aria-pressed={!decisions}
            onClick={() => setDecisions(false)}>{t("协作关系")}</button>
          <button type="button" className="btn" aria-pressed={decisions}
            onClick={() => setDecisions(true)}>{t("升级与决策")}</button>
        </div>
      </div>
      <div className="view-head-meta">
        {!decisions && waiting ? <button type="button" className="btn coop-wait"
          onClick={focusResolution}>{t("待人工处理")} ↗</button> : null}
        {data.peak > 0 && <Badge>{t("已观测峰值并行")} {data.peak}</Badge>}
        {history && <Badge>{t("已读取至事件 #{n}", { n: history.through })}</Badge>}
      </div>
    </header>
    {loading && <p role="status">{t("正在读取完整历史…")}</p>}
    {failed && <Notice level="warn">{t("未能读取完整历史。")} <button type="button" className="btn" onClick={retry}>{t("重试")}</button></Notice>}
    {decisions ? <DecisionCenter run={run} workbench={workbench} rows={ready ? history?.rows : undefined} /> :
      (fresh || last.current) && (participants.length || items.length ? <>
      <p className="view-note">{t("点选角色或任务查看证据。连线表示事件记录中的参与关系，同一角色的调用合并统计。")}</p>
      {missing.length > 0 && <div className="coop-tags coop-quiet">
        <small>{t("本次未记录参与")}</small>
        {missing.map(name => <button key={name} type="button" className="btn" aria-pressed={quiet === name}
          onClick={() => choose({ person: name })}><Olympian name={name} />{name}</button>)}
      </div>}
      <div className="coop-layout">
        <CollaborationMap data={data} selected={selected} choose={choose} previous={previous} />
        <div ref={detail} tabIndex={-1} className="coop-info">
          {quiet ? <aside className="coop-detail" aria-label={t("协作详情")}>
            <header><Olympian name={quiet} /><div><h3>{quiet}</h3><small>{t(role(quiet))}</small></div></header>
            <p className="view-note">{t("本次运行未记录该角色的参与事件。")}</p>
          </aside> : <Details key={person ? "actor:" + person.name : chosen?.id} data={data}
            person={person} item={chosen} run={run} workbench={workbench} choose={choose} />}
        </div>
      </div>
    </> : <Notice>{t("尚无协作记录。")}</Notice>)}
  </section>;
}
