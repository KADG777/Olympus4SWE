import { useEffect, useState, type MouseEvent } from "react";

import { fetchWorkflowCatalog } from "../api/client";
import type { WorkflowSummary } from "../api/types";
import { useT } from "../i18n";
import { WORKFLOW_LABELS, WORKFLOW_SUMMARY } from "../lib/labels";
import {
  workflowApprovals, workflowConstraint, workflowExecutionNote, workflowExpectedOutputs, workflowOptionLabel, workflowProfile,
} from "../lib/workflowCatalog";
import { NativeDialog } from "./Dialogs";
import { WorkflowTopology } from "./WorkflowTopology";
import { Badge, Notice } from "./ui";

export type LibraryOptions = {
  initialName?: string;
  currentName?: string;
  noEdits?: boolean;
  compareWith?: string;
  specOnly?: boolean;
  onPick?: (name: string) => void;
};

export function WorkflowLibrary({ initialName = "", currentName, compareWith, specOnly, noEdits, onPick, onClose }:
  LibraryOptions & { onClose: () => void }) {
  const t = useT();
  const [catalog, setCatalog] = useState<WorkflowSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [selectedName, setSelectedName] = useState(initialName);
  const [otherName, setOtherName] = useState(compareWith ?? "");
  const [compare, setCompare] = useState(compareWith !== undefined);
  const [differences, setDifferences] = useState(false);
  const workflow = catalog?.find(item => item.name === selectedName) ?? catalog?.[0];
  const alternatives = catalog?.filter(item => item !== workflow) ?? [];
  const other = alternatives.find(item => item.name === otherName)
    ?? alternatives.find(item => item.name === "product_blueprint")
    ?? alternatives.find(item => item.name === "full_sdlc_tdd") ?? alternatives[0];
  const approvals = workflow && workflowApprovals(workflow);
  const outputs = workflow ? workflowExpectedOutputs(workflow) : [];

  useEffect(() => {
    const controller = new AbortController();
    void fetchWorkflowCatalog(controller.signal).then(
      result => { if (!controller.signal.aborted) setCatalog(result.workflows); },
      () => { if (!controller.signal.aborted) setFailed(true); },
    );
    return () => controller.abort();
  }, []);

  function closeDialog(event: MouseEvent<HTMLButtonElement>) {
    event.currentTarget.closest("dialog")?.close();
  }

  function comparison(left: WorkflowSummary, right: WorkflowSummary) {
    const a = workflowProfile(left);
    const b = workflowProfile(right);
    const fields = Object.keys(a) as (keyof typeof a)[];
    const different = fields.filter(field => a[field] !== b[field]);
    const pair = [left, right];
    function preview(item: WorkflowSummary) {
      setSelectedName(item.name);
      setOtherName(item === left ? right.name : left.name);
      setCompare(false);
    }
    return <>
      <div className="workflow-compare-bar">
        <label><input type="checkbox" checked={differences} onChange={e => setDifferences(e.target.checked)} />
          {t("只看差异")} <span aria-live="polite">{different.length} / {fields.length}</span></label>
        <button className="btn btn-quiet" type="button" onClick={() => {
          setSelectedName(right.name);
          setOtherName(left.name);
        }}>{t("交换两侧")}</button>
      </div>
      <div className="table-wrapper">
        <table className="workflow-compare" aria-label={t("工作流对照")}>
          <thead><tr>
            <th scope="col">{t("对比项")}</th>
            {pair.map((item, i) => <th scope="col" key={i}>
              <select className="field" aria-label={t(i ? "右侧工作流" : "左侧工作流")} value={item.name}
                onChange={e => {
                  if (i) setOtherName(e.target.value);
                  else { setSelectedName(e.target.value); setOtherName(right.name); }
                }}>
                {catalog?.map(flow => <option key={flow.name} value={flow.name} disabled={flow === pair[1-i]}>
                  {WORKFLOW_LABELS[flow.name] || flow.name}
                </option>)}
              </select>
              <code>{item.name}</code>
            </th>)}
          </tr></thead>
          <tbody>
            {(differences ? different : fields).map(field =>
              <tr key={field} data-different={a[field] !== b[field]}>
                <th scope="row">{t(field)}</th><td>{a[field]}</td><td>{b[field]}</td>
              </tr>)}
            {differences && !different.length && <tr><td colSpan={3}>{t("所列项目均相同。")}</td></tr>}
          </tbody>
          <tfoot><tr><th scope="row">{t("操作")}</th>
            {pair.map(item => {
              const constraint = workflowConstraint(item, !!specOnly, !!noEdits);
              return <td key={item.name}>
                <button type="button" className="btn" onClick={() => preview(item)}>{t("预览拓扑")}</button>
                {onPick && (item.name === currentName ? <Badge>{t("当前选择")}</Badge> : constraint ?
                  <small>{constraint}</small> : <button type="button" className="btn"
                    onClick={e => { onPick(item.name); closeDialog(e); }}>{t("用于本次任务")}</button>)}
              </td>;
            })}
          </tr></tfoot>
        </table>
      </div>
      <p className="workflow-library-description">{t("阶段按定义列出，实际路径取决于运行时分支。")}
        {onPick && " " + t("选用后返回表单，确认启动前不会创建运行。")}</p>
    </>;
  }

  return (
    <NativeDialog id="workflow-library-dialog" labelledBy="workflow-library-title" onClose={onClose} autoOpen>
      <header className="oracle-modal-head">
        <h2 id="workflow-library-title" className="dialog-title">{t("工作流库")}</h2>
        <button type="button" className="btn btn-quiet" onClick={closeDialog}>{t("关闭工作流库")}</button>
      </header>
      {failed ? <Notice level="bad">{t("加载工作流库失败")}</Notice> : !workflow ? (
        <p className="dialog-desc" role="status">{t(catalog ? "当前没有可查看的工作流。" : "正在加载工作流库…")}</p>
      ) : (
        <div className="workflow-library-body">
          {other && <div className="architecture-switch" role="group" aria-label={t("工作流库视图")}>
            <button type="button" className="btn" aria-pressed={!compare}
              onClick={() => setCompare(false)}>{t("拓扑预览")}</button>
            <button type="button" className="btn" aria-pressed={compare}
              onClick={() => setCompare(true)}>{t("工作流对照")}</button>
          </div>}
          {compare && other ? comparison(workflow, other) : <>
          <label className="architecture-picker">
            {t("预览工作流")}
            <select className="field" value={workflow.name} onChange={event => setSelectedName(event.currentTarget.value)}>
              {catalog?.map(item => <option key={item.name} value={item.name}>{workflowOptionLabel(item)}</option>)}
            </select>
          </label>
          <p className="workflow-library-description">{WORKFLOW_SUMMARY[workflow.name] || workflow.description}</p>
          <dl className="workflow-library-meta">
            <div>
              <dt>{t("执行影响")}</dt>
              <dd>{workflowExecutionNote(workflow)}</dd>
            </div>
            <div>
              <dt>{t("预期产物")}</dt>
              <dd>{outputs.join(" · ") || t("按流程定义产出")}</dd>
            </div>
            <div>
              <dt>{t("人工审批")}</dt>
              <dd>{approvals?.length ? approvals.map(name => (
                <Badge key={name}>{name}</Badge>
              )) : t("无已声明审批关口")}</dd>
            </div>
          </dl>
          <WorkflowTopology key={workflow.name} graph={workflow.graph} graphKey={`library:${workflow.name}`} />
          </>}
        </div>
      )}
    </NativeDialog>
  );
}
