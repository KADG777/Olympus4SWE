import { useMemo, useState } from "react";

import type { RunProjection, RunSummary } from "../api/types";
import { useRunEventHistory } from "../api/useRunEventHistory";
import { useI18n, useT } from "../i18n";
import { analysisEvent, executionAnalysis } from "../lib/executionAnalysis";
import { formatDurationMs, WORKFLOW_LABELS } from "../lib/labels";
import type { RunEvidence } from "../lib/runComparison";
import { summarizeTools } from "../lib/toolUsage";
import type { Workbench } from "../state/workbench";
import { RunComparison } from "./RunComparison";
import { Badge, Card, Notice } from "./ui";
import "../styles/analysis.css";

type Props = {
  run: RunProjection; runs: readonly RunSummary[]; workbench: Workbench;
  onEvidence: (id: string, evidence: RunEvidence) => void;
};

type Analysis = ReturnType<typeof executionAnalysis>;
type Task = Analysis["tasks"][number];
const duration = (us?: number) => us ? formatDurationMs(us / 1000) : "—";
const keyOf = (task: Task) => task.version + ":" + task.id;

function Compare({ run, runs, onEvidence }: Props) {
  const t = useT();
  const [other, setOther] = useState("");
  const [pair, setPair] = useState<RunSummary[]>();
  const self = runs.find(r => r.run_id === run.run_id);
  const candidate = runs.find(r => r.run_id === other && r !== self);
  return <div className="analysis-compare">
    <select aria-label={t("选择对照运行")} value={candidate?.run_id ?? ""}
      onChange={e => setOther(e.target.value)}>
      <option value="">{t("选择相似需求的运行")}</option>
      {runs.filter(r => r !== self).map(r => <option key={r.run_id} value={r.run_id}>
        {r.title} · {WORKFLOW_LABELS[r.workflow_name] || r.workflow_name} · {r.run_id}
      </option>)}
    </select>
    <button type="button" className="btn" disabled={!self || !candidate}
      onClick={() => self && candidate && setPair([self, candidate])}>{t("运行对比")}</button>
    {pair && <RunComparison runs={pair} onClose={() => setPair(undefined)}
      returnLabel={t("返回执行分析")} onEvidence={onEvidence} />}
  </div>;
}

export function ExecutionAnalysis(props: Props) {
  const { run } = props;
  const t = useT();
  const { history, failed, loading, retry } = useRunEventHistory(run.run_id, run.latest_event_seq, true, analysisEvent);
  const data = useMemo(() => history && executionAnalysis(run, history.rows), [run, history]);
  return <section className="view analysis" data-pane="analysis" aria-labelledby="analysis-title">
    <header className="view-head">
      <div className="view-head-meta">
        <h2 id="analysis-title" className="view-title">{t("执行分析")}</h2>
        {history && <Badge>{t("已读取至事件 #{n}", { n: history.through })}</Badge>}
      </div>
      <Compare {...props} />
    </header>
    {loading && <p role="status">{t("正在读取完整历史…")}</p>}
    {failed && <Notice level="warn">{t("未能读取完整历史。")} <button type="button" className="btn"
      onClick={retry}>{t("重试")}</button></Notice>}
    {data && <Report {...props} data={data} current={history?.through === run.latest_event_seq} />}
  </section>;
}

function Report({ data, run, workbench, onEvidence, current }: Props & { data: Analysis; current: boolean }) {
  const { locale, t } = useI18n();
  const [chosen, select] = useState("");
  const [byTime, sortTime] = useState(true);
  const number = (n: number) => n.toLocaleString(locale);
  const percent = (value: number) => value.toLocaleString(locale, { style: "percent", maximumFractionDigits: 2 });
  const { tasks, stages, totals, anomalies, timeline, overlap, waves } = data;
  const budget = run.budget;
  const known = totals.count - totals.unknown;
  const ranked = tasks.slice().sort((a, b) => byTime
    ? b.duration - a.duration || b.completed - a.completed
    : b.tokens - a.tokens || b.calls - a.calls);
  const task = tasks.find(r => keyOf(r) === chosen) ?? ranked[0];
  const node = current && task && task.version === data.version && run.dag.nodes.find(n => n.task_id === task.id);
  const retries = tasks.flatMap(r => r.attempts.filter(a => a.human || (a.row.attempt ?? 0) > 1));
  const pending = data.humanRequests.filter(r => !r.attempt);
  const samples = timeline.rows.filter(r => r.end && r.end.us > r.start.us);
  const origin = samples[0]?.start.us ?? 0;
  const span = samples.reduce((max, r) => Math.max(max, r.end!.us - origin), 0);
  const tracked = stages.reduce((total, [, s]) => total + s.tokens, 0);
  const metrics = [
    [t("已结算调用"), current ? number(budget.calls_used) : "—"],
    [t("总 Token"), current ? number(budget.total_tokens) : "—"],
    [t("缓存命中率"), current && budget.input_tokens + budget.cache_read_tokens > 0 ? percent(budget.cache_hit_rate) : "—"],
    [t("工具成功率"), known ? percent(totals.ok / known) : "—", known ? totals.ok + " / " + known : ""],
    [t("已确认执行区间"), timeline.complete || "—"],
    [t("已观测峰值并行"), timeline.peak || "—"],
  ];
  function evidence(seq?: number) {
    return seq && <button type="button" className="analysis-seq"
      onClick={() => onEvidence(run.run_id, { view: "events", seq })}>#{seq} ↗</button>;
  }
  function amount(group: { calls: number; tokens: number; missing: number }) {
    return (group.calls ? number(group.tokens) : "—") + (group.missing ? "*" : "");
  }
  function bar(value: number, max: number, offset = 0) {
    return <span className="analysis-track" aria-hidden="true"><i style={{
      width: max ? value / max * 100 + "%" : 0, marginInlineStart: max ? offset / max * 100 + "%" : 0,
    }} /></span>;
  }
  return <>
    <dl className="analysis-stats">{metrics.map(([label, value, note]) =>
      <div key={label}><dt>{label}</dt><dd>{value} <small>{note}</small></dd></div>)}</dl>
    <div className="analysis-grid">
      <Card>
        <header className="card-head">
          <h3 className="card-title">{t("任务排行")}</h3>
          <div className="analysis-switch">
            <button className="btn" aria-pressed={byTime} onClick={() => sortTime(true)}>{t("累计耗时")}</button>
            <button className="btn" aria-pressed={!byTime} onClick={() => sortTime(false)}>Token</button>
          </div>
        </header>
        {!task && <p>{t("暂无可归属到任务的记录。")}</p>}
        <div className="analysis-list analysis-ranking">{ranked.map(r =>
          <button type="button" key={keyOf(r)} className="analysis-row" aria-pressed={r === task}
            onClick={() => select(keyOf(r))}>
            <span>{r.id}{r.version !== data.version && <small> · {t("历史计划")} #{r.version}</small>}</span>
            {byTime ? bar(r.duration, ranked[0].duration) : bar(r.tokens, ranked[0].tokens)}
            <b>{byTime ? duration(r.duration) : amount(r)}</b>
          </button>)}</div>
        {byTime && data.median && task?.duration && task.completed === task.attempts.length ? (
          <p className="analysis-insight">{t("{task} 耗时为任务中位数（{median}）的 {factor} 倍。", {
            task: task.id, median: duration(data.median), factor: (task.duration / data.median).toFixed(2),
          })}</p>
        ) : null}
        <p className="card-note">{t("耗时只累加有起止记录的执行区间，包含重试。点击任务查看证据。")}</p>
      </Card>
      {task && <Card>
        <header className="card-head"><h3 className="card-title">{task.id}</h3>
          {node && <button className="btn" onClick={() => workbench.selectTask(task.id)}>{t("查看任务")} ↗</button>}
        </header>
        {node && <p>{node.title}</p>}
        <div className="analysis-line"><Badge>{duration(task.duration)}</Badge>
          <Badge>{amount(task)} Token</Badge><Badge>{t("工具调用")} {task.tools.length}</Badge>{evidence(task.seq)}</div>
        <div className="analysis-list">
          {task.attempts.map(a => <div key={a.row.start.seq} className="analysis-line">
            <strong>{t("第 {n} 次尝试", { n: a.row.attempt! })}</strong>
            {duration(a.duration)} {evidence(a.row.start.seq)} → {evidence(a.row.end?.seq) ?? t("结束时间未记录")}
          </div>)}
          {summarizeTools(task.tools).rows.map(tool => <details key={tool.tool ?? ""}>
            <summary>{tool.tool ?? t("未知工具")} × {tool.count} · {t("异常")} {tool.error + tool.denied}</summary>
            <div className="analysis-line">{task.tools.filter(c => c.tool === tool.tool).map(c =>
              <span key={c.seq} data-outcome={c.outcome}>{c.outcome} {evidence(c.seq)}</span>)}</div>
          </details>)}
        </div>
      </Card>}
    </div>
    <div className="analysis-grid">
      <Card title={t("并行利用情况")}>
        {current && waves.map(([wave, ids]) => <p key={wave}>{t("同波候选")} · Wave {wave}　{ids.join(" / ")}</p>)}
        {span > 0 ? <>
          <div className="analysis-line">
            <Badge variant="live">{t("并行时间占比")} {percent(overlap.parallel / overlap.busy)}</Badge>
            {overlap.first !== undefined && <span>{t("首次并行")} +{overlap.first === origin ? "0 s" : duration(overlap.first - origin)}</span>}
          </div>
          <div className="analysis-list">{samples.map(r => <div key={r.start.seq} className="analysis-row">
            <span>{r.task} · {r.attempt}</span>
            {bar(r.end!.us - r.start.us, span, r.start.us - origin)}
            {evidence(r.start.seq)}
          </div>)}</div>
          <p className="card-note">{t("从首个完整区间起算。并行占比为至少两个任务同时执行的时间除以有任务执行的时间。同波不保证同时启动。")}</p>
        </> : <p>{t("暂无完整执行区间，无法判断并行情况。")}</p>}
      </Card>
      <Card title={t("阶段 Token 分布")} note={t("按调用角色归类")}>
        {!stages.length && <p>{t("尚无模型结算记录。")}</p>}
        {stages.map(([stage, group]) => <div className="analysis-row" key={stage}>
          <span>{t(stage)} · {group.calls}</span>{bar(group.tokens, stages[0][1].tokens)}
          <b>{amount(group)} {evidence(group.seq)}</b>
        </div>)}
        <p className="card-note">{t("阶段旁为已知调用数，编号指向最近一笔结算。* 表示用量不完整。跨运行以 Token 和调用量比较资源消耗。")}</p>
        {current && budget.total_tokens !== tracked && <Notice level="warn">{t("可核对的事件合计 {n} Token，与运行账本不一致。", { n: number(tracked) })}</Notice>}
      </Card>
      <Card title={t("工具异常分布")}>
        <p>{t("工具调用")} {totals.count} · {t("工具错误")} {totals.error} · {t("工具拒绝")} {totals.denied} · {t("结果未知")} {totals.unknown}</p>
        {!totals.count && <p>{t("这次运行没有记录工具完成事件。")}</p>}
        {anomalies.map(([tool, calls]) => <details key={tool ?? ""}>
          <summary>{tool ?? t("未知工具")} × {calls.length}　{t("查看异常事件")}</summary>
          <div className="analysis-list">{calls.map(c => <div className="analysis-line" key={c.seq}>
            {c.task ?? "—"} <span data-outcome={c.outcome}>{c.outcome}</span> {evidence(c.seq)}
          </div>)}</div>
        </details>)}
      </Card>
      <Card title={t("人工干预与重试")}>
        {!(retries.length || pending.length || data.interventions.length) && <p>{t("未记录人工重试请求或新的重试区间。")}</p>}
        {data.interventions.map(r => <p key={r.seq}>{r.id} · {t(r.label)} {evidence(r.seq)}</p>)}
        {pending.map(r => <p key={r.seq}>{r.id} · {t("人工已请求重试")} {evidence(r.seq)} · {t("未观测到后续执行")}</p>)}
        {retries.map(a => <div key={a.row.start.seq} className="analysis-attempt">
          <div className="analysis-line"><strong>{a.row.task} · {t("第 {n} 次尝试", { n: a.row.attempt! })}</strong>
            <Badge>{a.human ? t("人工重试") : t("未记录人工请求")}</Badge>{evidence(a.human)}
          </div>
          <p>{duration(a.duration)} · {amount(a)} Token · {t("工具调用")} {a.tools.length} {evidence(a.row.start.seq)}</p>
          <p>{a.result ? t(a.result.label) : t("暂无验收结果")} {evidence(a.result?.seq)}</p>
        </div>)}
        <p className="card-note">{t("仅统计重试区间内可归属的额外消耗。后续验收结果不能单独证明干预有效。")}</p>
      </Card>
    </div>
    <p className="card-note">{t("— 表示没有可核实的数据。工具成功率不计结果未知的调用。")}</p>
  </>;
}
