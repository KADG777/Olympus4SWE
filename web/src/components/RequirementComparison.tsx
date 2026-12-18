import { GitCompareArrows } from "lucide-react";
import { useMemo, useState } from "react";

import type { GoalSpec, RunProjection } from "../api/types";
import { useRunEventHistory } from "../api/useRunEventHistory";
import { useT } from "../i18n";
import {
  compareRequirements, criterionCount, impactedModules, resolutionOf, revisionEvidence, revisionProposals, saveOf,
  type RequirementChange,
} from "../lib/requirementComparison";
import { inspectRequirements } from "../lib/requirementQuality";
import type { Workbench } from "../state/workbench";
import { Badge } from "./ui";
import "../styles/requirement-comparison.css";

const perspectives = { product: "产品视角", engineering: "工程视角", qa: "QA 视角" };
const filters = ["有变化", "修改", "新增", "移除", "待核对", "未变"] as const;
const shortHash = (spec: GoalSpec) => spec.content_hash.replace(/^sha256:/, "").slice(0, 8);

function Clause({ items, label, row }: {
  items: RequirementChange["from"]; label: string; row: RequirementChange;
}) {
  const t = useT();
  return <div className="req-diff-clause">
    <small>{label}</small>
    {!items.length && <p className="card-note">{t("此版本无此条款")}</p>}
    {items.map((item, i) => <div key={i}>
      <p>{item.description}</p>
      {(row.from[0]?.actor !== row.to[0]?.actor || row.kind === "待核对") &&
        <small>{t("参与者")} · {item.actor || "—"}</small>}
      {item.source_ref && <small>{t("规格引用 · {source}", { source: item.source_ref })}</small>}
      {row.kind === "待核对" && item.acceptance_criteria?.map((text, index) => <p key={index}>{text}</p>)}
    </div>)}
  </div>;
}

function CheckChanges({ row }: { row: RequirementChange }) {
  const t = useT();
  const { added, removed, edited } = row.checks;
  if (!added.length && !removed.length && !edited.length) return null;
  return <div className="req-diff-checks">
    {added.map((c, i) => <p key={i}><strong>{t("新增验收")}</strong>{c.id} {c.text}</p>)}
    {edited.map(({ from, to }, i) => <p key={i} data-kind="edited">
      <strong>{t("修改验收")}</strong>{to.id} <del>{from.text}</del> → {to.text}
    </p>)}
    {removed.map((c, i) => <p key={i} data-kind="removed"><strong>{t("移除验收")}</strong><del>{c.id} {c.text}</del></p>)}
  </div>;
}

type Jump = (seq: number) => void;

function ChangeEvidence({ row, before, after, run, proposals, jump, workbench }: {
  row: RequirementChange; before: GoalSpec; after: GoalSpec; run: RunProjection;
  proposals: ReturnType<typeof revisionProposals>; jump: Jump; workbench: Workbench;
}) {
  const t = useT();
  const sources = proposals.filter(p => p.ids.has(row.id) || row.notes.some(n => p.ids.has(n.id)));
  const notes = row.notes.filter(n => sources.some(p => p.ids.has(n.id)) ||
    !before.minority_notes?.some(old => old.id === n.id && old.summary === n.summary &&
      old.resolved === n.resolved && old.resolution_note === n.resolution_note));
  const impact = impactedModules(run, before, after, row);
  const unknown = t("未记录");
  return <dl className="req-diff-evidence">
    <div><dt>{t("提出者")}</dt><dd>
      {!sources.length && unknown}
      {sources.map(p => <button type="button" className="approval-ref" key={p.seq}
        onClick={() => jump(p.seq)}>{p.actor ?? unknown} · #{p.seq} ↗</button>)}
    </dd></div>
    <div>
      {!notes.length && <><dt>{t("采纳理由")}</dt><dd>{unknown}</dd></>}
      {notes.map((n, i) => {
        const resolution = resolutionOf(n);
        return <div key={i}>
          <dt>{t(resolution?.label ?? "评审意见")} · {t(perspectives[n.perspective])}</dt>
          <dd>{resolution ? resolution.reason || unknown : n.summary}</dd>
          {!resolution && <><dt>{t("采纳理由")}</dt><dd>{unknown}</dd></>}
        </div>;
      })}
    </div>
    <div><dt>{t("影响模块")}{impact && ` · ${t("依据需求 v{v}", { v: impact.version })}`}</dt>
      <dd>{!impact ? t(run.design ? "设计版本未匹配" : "尚无设计规格") :
        impact.modules.length ? impact.modules.map(m => <button className="lane-chip" key={m.id} type="button"
          onClick={() => workbench.openDesignModule(m.id)}>{m.name || m.id} ↗</button>) : t("未关联模块")}</dd>
    </div>
  </dl>;
}

function Changes({ before, after, run, workbench, jump }: {
  before: GoalSpec; after: GoalSpec; run: RunProjection; workbench: Workbench; jump: Jump;
}) {
  const t = useT();
  const rows = useMemo(() => compareRequirements(before, after), [before, after]);
  const kinds = new Set(rows.map(row => row.kind).filter(kind => kind !== "未变"));
  const [filter, setFilter] = useState<typeof filters[number]>(() =>
    kinds.size > 1 ? "有变化" : [...kinds][0] ?? "未变");
  const match = (row: RequirementChange, key: string) => key === "有变化" ? row.kind !== "未变" : row.kind === key;
  const pendingBefore = useMemo(() => inspectRequirements(before).length, [before]);
  const pendingAfter = useMemo(() => inspectRequirements(after).length, [after]);
  const start = saveOf(run, before);
  const end = saveOf(run, after);
  const through = end ? Math.min(end + 2, run.latest_event_seq) : 0;
  const { history, loading, failed, retry } = useRunEventHistory(run.run_id, through,
    !!start && !!end && start < end, revisionEvidence);
  const proposals = start && end && start < end
    ? revisionProposals(history?.rows ?? [], start, end, after.content_hash) : [];
  return <>
    <div className="req-diff-toolbar">
      <div role="group" aria-label={t("筛选需求变更")}>
        {filters.map(f => {
          if (f === "有变化" && kinds.size < 2) return null;
          const count = rows.filter(row => match(row, f)).length;
          return count > 0 && <button className="lane-chip" type="button"
            key={f} aria-pressed={filter === f} onClick={() => setFilter(f)}>{t(f)} {count}</button>;
        })}
      </div>
      <span>{t("验收条件")} <b>{criterionCount(before)} → {criterionCount(after)}</b></span>
      {([["added", "新增验收"], ["edited", "修改验收"], ["removed", "移除验收"]] as const).map(([key, label]) => {
        const count = rows.reduce((n, r) => n + r.checks[key].length, 0);
        return count > 0 && <span key={key}>{t(label)} <b>{count}</b></span>;
      })}
      <span>{t("规则待核对")} <b>{pendingBefore} → {pendingAfter}</b></span>
      <div>{[before, after].map((spec, i) => {
        const seq = i ? end : start;
        return seq && <button className="approval-ref" type="button" key={seq}
          onClick={() => jump(seq)}>{t("保存版本 v{v}", { v: spec.version })} · #{seq} ↗</button>;
      })}</div>
    </div>
    {failed && <p>{t("修订事件读取失败，仍可对照规格原文。")} <button type="button" className="btn" onClick={retry}>{t("重试")}</button></p>}
    {!failed && loading && start && end && start < end && <p>{t("正在核对修订事件…")}</p>}
    {rows.filter(row => match(row, filter)).map(row => (
      <article className="req-diff-row" key={row.id} aria-label={row.id}>
        <div className="req-diff-id"><code>{row.id || "—"}</code>
          <Badge variant={row.kind === "新增" ? "ok" : row.kind === "修改" ? "live" :
            row.kind === "未变" ? "muted" : "warn"}>{t(row.kind)}</Badge>
        </div>
        <div className="req-diff-pair">
          <Clause items={row.from} label={t("修改前 · v{v}", { v: before.version })} row={row} />
          <Clause items={row.to} label={t("修改后 · v{v}", { v: after.version })} row={row} />
        </div>
        {row.kind === "待核对" ? <p>{t("编号缺失或重复，无法逐条匹配。")}</p> : row.kind !== "未变" && <>
          <CheckChanges row={row} />
          <ChangeEvidence {...{ row, before, after, run, proposals, workbench, jump }} />
        </>}
      </article>
    ))}
  </>;
}

export function RequirementComparison({ workbench, run, spec }: {
  workbench: Workbench; run: RunProjection; spec: GoalSpec;
}) {
  const t = useT();
  const [open, setOpen] = useState(false);
  const [hash, setHash] = useState("");
  const snapshots = workbench.state.priorGoals;
  const before = snapshots.find(candidate => candidate.content_hash === hash) ?? snapshots[0];
  const older = run.key_outputs.filter(item => item.kind === "spec" && !item.current);
  if (run.run_id !== workbench.state.runId || (!before && !older.length && spec.version <= 1)) return null;
  const approved = run.approval_reviews?.approve_spec?.baseline?.content_hash;
  const label = (s: GoalSpec) => `v${s.version} · ${t(s.content_hash === approved ? "上次批准" : "本页记录")} · ${shortHash(s)}`;
  const jump = (eventSeq: number) => {
    workbench.openOracleTab(run.run_id, { view: "events", eventSeq });
    requestAnimationFrame(() => document.getElementById("view-events")?.scrollIntoView({ block: "start" }));
  };
  return <details className="req-diff" aria-label={t("需求版本对照")} onToggle={event => setOpen(event.currentTarget.open)}>
    <summary>
      <span><GitCompareArrows size={16} aria-hidden="true" />{t("需求版本对照")}</span>
      {before ? <Badge variant="live">v{before.version} → v{spec.version}</Badge> : t("缺少旧版原文")}
    </summary>
    {open && (before ? <>
      <div className="req-diff-options">
        <label>{t("对照版本")} {snapshots.length === 1 ? label(before) :
          <select className="field" value={before.content_hash} onChange={e => setHash(e.target.value)}>
            {snapshots.map(s => <option key={s.content_hash} value={s.content_hash}>{label(s)}</option>)}
          </select>}
        </label>
        <span>→ {t("当前版本")} v{spec.version} · {shortHash(spec)}</span>
      </div>
      <Changes key={`${run.run_id}:${before.content_hash}:${spec.content_hash}`} after={spec} {...{ before, run, workbench, jump }} />
    </> : <div className="req-diff-options">
      <span>{t("当前仅有新版原文，保存事件无法还原旧条款。")}</span>
      {older.map(item => <button className="approval-ref" type="button" key={item.event_seq}
        onClick={() => jump(item.event_seq)}>{t("保存版本 v{v}", { v: item.version })} · #{item.event_seq} ↗</button>)}
    </div>)}
  </details>;
}
