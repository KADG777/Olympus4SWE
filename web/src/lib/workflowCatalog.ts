import type { WorkflowSummary } from "../api/types";
import { tr } from "../i18n";
import { WORKFLOW_LABELS, WORKFLOW_SELECT_LABELS } from "./labels";

const OUTPUT_BY_NODE = new Map([
  ["align_goal", "需求规格（GoalSpec）"],
  ["design_spec", "架构规格（DesignSpec）"],
  ["pm_decompose", "任务计划（TaskPlan）"],
  ["explore_reproduce", "调查证据"],
  ["architect_sketch", "架构草图"],
  ["build_direct", "代码变更与执行记录"],
  ["execute_task_dag", "代码变更与执行记录"],
  ["arena_race", "候选方案与评审记录"],
  ["hillclimb_loop", "指标测量与保留记录"],
  ["verify_surface", "交付验证结果"],
]);

export function workflowOptionLabel(workflow: WorkflowSummary): string {
  return WORKFLOW_SELECT_LABELS[workflow.name] ||
    `${workflow.name} · ${WORKFLOW_LABELS[workflow.name] || workflow.topology}`;
}

export function workflowExpectedOutputs(workflow: WorkflowSummary): string[] {
  const outputs = new Set(workflow.graph.nodes.flatMap(node => OUTPUT_BY_NODE.get(node.kind) || []));
  return Array.from(outputs, key => tr(key));
}

/** A description of the catalog entry. Workspace permissions are enforced by the server. */
export function workflowExecutionNote(workflow: WorkflowSummary): string {
  if (workflow.autonomy === "read_only") return tr("只读运行");
  if (workflow.stop_after === "plan") return tr("仅规划，不改代码");
  if (workflow.stop_after === "report") return tr("止步于报告");
  if (workflow.stop_after === "execute" || workflow.stop_after === "verify") {
    return tr("包含代码执行阶段，可能修改代码");
  }
  return tr("写入影响以工作流定义为准");
}
