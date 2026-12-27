import type { RunProjection, TaskType, WorkflowSummary, WorkspaceMode } from "../api/types";
import { tr } from "../i18n";
import { discussionDepth } from "./discussionDepth";
import { NODE_LABELS, WORKFLOW_LABELS, WORKFLOW_SELECT_LABELS } from "./labels";

export const REVIEW_WORKFLOW = "full_sdlc_tdd_review";

// An alignment draft can exist before the reviewer starts or after a failed round.
export function waitingForFullReview(run?: RunProjection | null): boolean {
  if (run?.workflow_name !== REVIEW_WORKFLOW) return false;
  const review = run.deliberation?.stage1?.four_agent;
  return run.workflow.node_statuses.critic !== "completed" ||
    review?.active_phase !== "ready" || !review.rounds?.length;
}

const SCENARIOS = new Map([
  ["product_blueprint", "确认需求与架构，生成任务计划后停止，不编写代码"],
  ["deliberative_blueprint", "比较多条架构路线，由人选定方向后规划"],
  ["full_sdlc_tdd", "从产品需求出发，完成开发、集成与验收"],
  [REVIEW_WORKFLOW, "先对齐需求并完成四智能体评审，人工确认后继续开发与验收"],
  ["investigate", "调查已有仓库中的故障，保留定位证据"],
  ["repo_fast_patch", "修正已定位的小范围错误或配置"],
  ["direct_agent", "交给外部智能体处理一次性脚本或杂项"],
  ["pstack_bugfix", "复现原因不明的缺陷，修复并回归验证"],
  ["pstack_craft", "在现有仓库跨模块开发或重构"],
  ["pstack_arena", "并行实现多种方案，独立评审后择优"],
  ["pstack_hillclimb", "用固定基准反复优化可量化的指标"],
]);

const APPROVAL_LABELS = new Map([
  ["approve_spec", "需求确认"], ["approve_direction", "架构方向确认"],
  ["approve_design", "架构确认"], ["approve_plan", "计划确认"],
]);
const STOP_LABELS = new Map([
  ["plan", "任务计划"], ["execute", "执行"], ["report", "调查报告"], ["verify", "验证交付"],
]);

export function workflowApprovals(workflow: WorkflowSummary): string[] {
  return Object.keys(workflow.gates).filter(name => workflow.gates[name])
    .map(name => tr(APPROVAL_LABELS.get(name) ?? name));
}

export function workflowStages(workflow: WorkflowSummary): string {
  return workflow.graph.nodes.filter(node =>
    !["human_gate", "direction_gate", "validate_design", "validate_plan", "intake_triage"].includes(node.kind))
    .map(node => NODE_LABELS[node.name] || node.name).join(" → ");
}

export function workflowScenario(workflow: WorkflowSummary) {
  return tr(SCENARIOS.get(workflow.name) ?? workflow.applicable_scenarios?.[0] ?? workflow.description);
}

export function workflowProfile(workflow: WorkflowSummary) {
  const kinds = new Set(workflow.graph.nodes.map(node => node.kind));
  const design = kinds.has("design_spec") ? tr("架构规格（DesignSpec）")
    : kinds.has("architect_sketch") ? tr("架构草图") : tr("无独立设计节点");
  const planning = kinds.has("execute_task_dag") ? tr("生成并执行任务 DAG")
    : kinds.has("pm_decompose") ? tr("生成任务 DAG") : tr("无任务 DAG");
  return {
    "适用场景": workflowScenario(workflow),
    "代码写入": workflowExecutionNote(workflow),
    "预计阶段": workflowStages(workflow),
    "架构设计": design,
    "任务编排": planning,
    "人工审批": workflowApprovals(workflow).join(" · ") || tr("无已声明审批关口"),
    "停止阶段": tr(STOP_LABELS.get(workflow.stop_after) ?? workflow.stop_after),
    "预期产物": workflowExpectedOutputs(workflow).join(" · ") || tr("按流程定义产出"),
  };
}

export function workflowConstraint(flow: WorkflowSummary, specOnly: boolean, noEdits: boolean) {
  if (flow.graph.nodes.some(node => node.kind === "hillclimb_loop")) return tr("需另行提供基准配置。");
  if (["execute", "verify"].includes(flow.stop_after)) {
    if (specOnly) return tr("请先选择执行工作区。");
    if (noEdits) return tr("需求限制了代码写入，请选用只读或规划方案。");
  }
  return "";
}

// Match explicit intent locally. Neither typing nor comparing may dispatch a run.
export function workflowAdvice(input: string, mode: WorkspaceMode, task: TaskType,
  defaultName: string, catalog: WorkflowSummary[], fullReview = false) {
  const planning = /(?:仅|只)(?:做|需|要|需要|生成|输出)?(?:规划|方案|设计|蓝图)|plan only|blueprint only/i.test(input);
  const investigate = /只(?:查(?!询)|调查|排查|分析|定位)|只读(?:调查|分析|排查)|investigate only/i.test(input);
  const noEdits = planning || investigate ||
    /不(?:要|允许)?(?:改|修改|写|编写)(?:动)?(?:任何)?(?:代码|文件)|禁止写入|read[- ]only (?:investigation|analysis)|no (?:edits|code changes)/i.test(input);
  const specOnly = mode === "spec_only";
  const repo = mode === "brownfield";
  const plan = specOnly || task === "blueprint" || planning ||
    (noEdits && /规划|架构|方案|设计|蓝图|blueprint|architecture/i.test(input));
  const eligible = catalog.filter(flow => !workflowConstraint(flow, specOnly, noEdits));
  const byName = (name: string) => eligible.find(flow => flow.name === name);
  const depth = discussionDepth(input);
  let first = defaultName;
  let second = "product_blueprint";
  let reason = "";
  if (plan || noEdits) {
    const skipDebate = /普通蓝图|不(?:要|需要|用|做)?(?:多体|多方案|架构)?讨论|no debate|product_blueprint/i.test(input);
    const debate = depth.debate && !skipDebate && !!byName("deliberative_blueprint");
    if (repo && !planning && (investigate || (!plan && noEdits))) {
      first = "investigate";
      reason = "需求限定只读调查，先定位问题并保留证据，不改动仓库。";
    } else {
      first = debate ? "deliberative_blueprint" : "product_blueprint";
      second = debate ? "product_blueprint" : "deliberative_blueprint";
      reason = debate ? "多体讨论蓝图会在设计前增加架构方向确认。"
        : "当前范围仅做规划，确认架构和任务计划后即可停止。";
    }
  } else if (repo && /竞赛|并行实现多种方案|方案竞标|competitive bake-off/i.test(input)) {
    first = "pstack_arena";
    second = "pstack_craft";
    reason = "需求明确要求多方案竞赛，可并行实现并独立评审。";
  } else if (repo && (task === "fix" || /修复|修好|fix (?:a |the )?(?:bug|regression)/i.test(input))) {
    const localized = /拼写|错别字|已定位|单文件|typo|single.file/i.test(input);
    first = localized ? "repo_fast_patch" : "pstack_bugfix";
    second = localized ? "pstack_bugfix" : "investigate";
    reason = localized ? "修改范围明确，适合用小补丁直接验证。"
      : "先复现缺陷，再修复并回归验证。若只需定位原因，可选只读调查。";
  } else if (repo && (task === "refactor" || /重构|改造现有|refactor/i.test(input))) {
    first = "pstack_craft";
    reason = "改动涉及已有模块，先调查调用关系，再实施并验证变更。";
  } else if (defaultName === "full_sdlc_tdd" &&
      /社区|平台|商城|网站|跨模块|多模块|community|platform|website/i.test(input)) {
    reason = "这类产品涉及多个业务模块，需要先确认架构，再按依赖并行开发，最后集成验收。";
  }
  if (fullReview && first === "full_sdlc_tdd" && byName(REVIEW_WORKFLOW)) {
    first = REVIEW_WORKFLOW;
    reason = "已选择完整需求评审，详细需求也会先对齐并接受多维评审。";
  }
  const primary = byName(first) ?? byName(defaultName) ?? byName("product_blueprint");
  const alternate = [second, defaultName, "product_blueprint", "deliberative_blueprint"]
    .map(byName).find(flow => flow && flow !== primary);
  const discussion = !fullReview && primary && ["product_blueprint", "deliberative_blueprint", "full_sdlc_tdd"]
    .includes(primary.name) ? depth : undefined;
  // Never substitute a planning-only workflow for an execution default.
  const adaptive = defaultName === "product_blueprint" && primary?.name === "deliberative_blueprint"
    ? primary.name : "";
  return { primary, alternate, noEdits, discussion, adaptive, debateFlow: byName("deliberative_blueprint"),
    reason: primary && first === primary.name ? tr(reason) : "" };
}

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
