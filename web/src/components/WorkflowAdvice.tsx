import type { WorkflowSummary } from "../api/types";
import { useT } from "../i18n";
import { WORKFLOW_LABELS } from "../lib/labels";
import {
  type workflowAdvice, workflowApprovals, workflowExecutionNote, workflowScenario, workflowStages,
} from "../lib/workflowCatalog";
import { Olympian } from "./Olympian";
import { Badge } from "./ui";

export function WorkflowAdvice({ advice, current, choiceReason, manual, constraint, onPick, onBrowse }: {
  advice?: ReturnType<typeof workflowAdvice>;
  current?: WorkflowSummary;
  choiceReason: string;
  manual: boolean;
  constraint?: string;
  onPick: (name: string) => void;
  onBrowse: (compare: boolean) => void;
}) {
  const t = useT();
  const approvals = current ? workflowApprovals(current) : [];
  const depth = advice?.discussion;
  function candidate(flow: WorkflowSummary, primary: boolean) {
    const chosen = flow.name === current?.name;
    return <article className="workflow-choice" data-chosen={chosen}>
      <header>
        <strong>{t(primary ? "首选方案" : "备选方案")} · {WORKFLOW_LABELS[flow.name] || flow.name}</strong>
        {chosen ? <Badge variant="ok">{t("当前选择")}</Badge> :
          <button type="button" className="btn" onClick={() => onPick(flow.name)}>
            {t(primary ? "采用首选" : "采用备选")}
          </button>}
      </header>
      <code>{flow.name}</code>
      <p>{workflowScenario(flow)}</p>
    </article>;
  }
  return <div className="oracle-workflow-summary" id="new-run-workflow-meta" aria-live="polite">
    {advice?.primary && <>
      <div className="oracle-workflow-summary-head">
        <strong><Olympian name="Hermes" />{t("工作流推荐")}</strong>
        <Badge>{t("本地规则")}</Badge>
      </div>
      {depth && <section className="workflow-depth" aria-label={t("建议讨论深度")}>
        <strong>{t("建议讨论深度")} · {t(depth.label)}</strong>
        <p>{depth.risks.map(risk => t(risk.label)).join(" / ")} {t(depth.reason)}</p>
        <p>{current?.name === "deliberative_blueprint"
          ? t("当前为多体讨论蓝图，模型用量和耗时可能增加，仅生成计划。")
          : depth.debate ? t("当前流程未启用多体讨论蓝图。")
          : t("审批时提供人工核对问题，不额外调用模型。")}</p>
        {depth.debate && advice.debateFlow && current !== advice.debateFlow &&
          advice.primary !== advice.debateFlow && advice.alternate !== advice.debateFlow &&
          <button type="button" className="btn" onClick={() => onPick("deliberative_blueprint")}>
            {t("改用多体讨论蓝图（仅规划）")}
          </button>}
      </section>}
      {candidate(advice.primary, true)}
      {advice.alternate && candidate(advice.alternate, false)}
      <p className="workflow-reason"><strong>{t("推荐理由")}</strong> · {advice.reason ||
        t("根据工作区与任务类型匹配默认流程。")}</p>
      {advice.alternate && <button type="button" className="btn" onClick={() => onBrowse(true)}>
        {t("查看方案差异")}
      </button>}
    </>}
    <div className="oracle-workflow-summary-head">
      <strong>{t("执行预告")}</strong>
      <button type="button" className="btn btn-quiet" onClick={() => onBrowse(false)}>{t("打开工作流库")}</button>
    </div>
    {current ? <>
      <div className="oracle-workflow-name">
        {t("将执行的工作流")} <code>{current.name}</code>
        {manual && <button type="button" className="btn btn-quiet" onClick={() => onPick("")}>{t("恢复默认")}</button>}
      </div>
      <p className="card-note">{choiceReason}</p>
      {constraint && <p role="alert" className="workflow-warning">{constraint}</p>}
      <dl>
        <dt>{t("代码写入")}</dt><dd>{workflowExecutionNote(current)}</dd>
        <dt>{t("预计阶段")}</dt><dd>{workflowStages(current)}</dd>
        <dt>{t("人工审批")}</dt><dd>{approvals.length
          ? t("{n} 道关口", { n: approvals.length }) + " · " + approvals.join(" · ")
          : t("无已声明审批关口")}</dd>
      </dl>
    </> : <p>{t("由服务端按工作区与任务类型自动选择。")}</p>}
  </div>;
}
