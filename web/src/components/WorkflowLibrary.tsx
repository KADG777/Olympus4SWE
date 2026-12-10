import { useEffect, useState, type MouseEvent } from "react";

import { fetchWorkflowCatalog } from "../api/client";
import type { WorkflowSummary } from "../api/types";
import { useT } from "../i18n";
import { WORKFLOW_SUMMARY } from "../lib/labels";
import { workflowExecutionNote, workflowExpectedOutputs, workflowOptionLabel } from "../lib/workflowCatalog";
import { NativeDialog } from "./Dialogs";
import { WorkflowTopology } from "./WorkflowTopology";
import { Badge, Notice } from "./ui";

const APPROVAL_LABELS = new Map([
  ["approve_spec", "需求确认"],
  ["approve_direction", "架构方向确认"],
  ["approve_design", "架构确认"],
  ["approve_plan", "计划确认"],
]);

export function WorkflowLibrary({ initialName = "", onClose }: { initialName?: string; onClose: () => void }) {
  const t = useT();
  const [catalog, setCatalog] = useState<WorkflowSummary[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [selectedName, setSelectedName] = useState(initialName);
  const workflow = catalog?.find(item => item.name === selectedName) ?? catalog?.[0];
  const approvals = workflow && Object.keys(workflow.gates).filter(name => workflow.gates[name]);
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
                <Badge key={name}>{t(APPROVAL_LABELS.get(name) || name)}</Badge>
              )) : t("无已声明审批关口")}</dd>
            </div>
          </dl>
          <WorkflowTopology key={workflow.name} graph={workflow.graph} graphKey={`library:${workflow.name}`} />
        </div>
      )}
    </NativeDialog>
  );
}
