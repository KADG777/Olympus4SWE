import type { GoalSpec } from "../api/types";

export const QUALITY_DIMENSIONS = ["完整性", "一致性", "可验证性", "异常处理", "权限边界", "范围控制"] as const;
export type QualityDimension = typeof QUALITY_DIMENSIONS[number];

interface Clause {
  id: string;
  text: string;
  source?: string | null;
}

export interface QualityFinding {
  dimension: QualityDimension;
  title: string;
  suggestion: string;
  clauses: Clause[];
}

const vague = /尽快|迅速|快速|响应快|速度快|及时|高效|流畅|低延迟|很快|较快|高性能|\b(?:quickly|quick|fast|efficient(?:ly)?|promptly|responsive|low latency)\b/i;
const timed = /\d\s*(?:毫秒|秒|分钟|小时|ms\b|s\b|sec(?:onds?)?\b|min(?:utes?)?\b|hours?\b|rps\b|qps\b)/i;
// A read of "已发布笔记" or "published notes" does not publish anything.
const mutation = /(?<![已未])(?:上传|发布|付款|支付|提交|删除|导入|转账|下单|预约)(?!过的)|\b(?:upload|publish|pay|payment|submit|delete|import|reserve)(?:s|es|ing)?\b/i;
const failure = /失败|异常|错误|超时|冲突|重试|回滚|拒绝|重复|无效|不足|不可用|中断|\b(?:fail\w*|error|timeout|invalid|reject\w*|retry|rollback|duplicate|conflict|unavailable)\b/i;
const sensitive = /私有|私人|隐私|草稿|管理员|个人资料|\b(?:private|drafts?|admin(?:istrator)?s?|personal data)\b/i;
const restricted = /无权|越权|未授权|未登录|拒绝|不可见|禁止|不允许|不能|仅限|仅.{0,12}(?:可|能)|403|401|\b(?:only|deny|denied|unauth\w*|forbidden|cannot|must not)\b/i;
const pending = /^(?:待定|待补充|待确认|未定义|tbd|todo|n\/a)[。.!]?$/i;
const normalize = (value: string) => value.trim().toLowerCase().replace(/[。.]$/, "").trim();
const present = (values?: string[]) => values?.some(value => value.trim());

// Compare explicit visibility statements about the same resource. Mere mentions of
// a private object and a public search elsewhere are not evidence of a conflict.
const ownerOnly = /^(?:私有|私人|私密)?([\p{Script=Han}]{2,12}?)仅(?:限)?(?:作者|本人|所有者|创建者)(?:可|能)(?:见|查看|访问)|^(?:private )?([a-z-]+) (?:are |is )?(?:visible|accessible) only to (?:the |their )?(?:author|owner|creator)s?\b/iu;
const exposed = /^(?:公开搜索(?:结果)?|公共列表|所有用户)(?:均可|可以|可|应|将)?(?:返回|包含|展示|查看|访问|搜到)(?:全部|所有)([\p{Script=Han}]{2,12})$|^public (?:search(?: results)?|list) (?:returns?|includes?|shows?) all ([a-z-]+)$/iu;

function visibilityClaims(clauses: Clause[], privateByName: Map<string, Clause>, publicByName: Map<string, Clause>) {
  for (const clause of clauses) {
    for (const part of clause.text.split(/[，,。.;；\n→]/)) {
      const statement = part.trim();
      const owner = ownerOnly.exec(statement);
      const everyone = exposed.exec(statement);
      if (owner) privateByName.set(normalize(owner[1] || owner[2]), clause);
      if (everyone) publicByName.set(normalize(everyone[1] || everyone[2]), clause);
    }
  }
}

/** Advisory checks of this exact snapshot. Never derive approval or agent verdicts here. */
export function inspectRequirements(spec: GoalSpec): QualityFinding[] {
  const findings: QualityFinding[] = [];
  const add = (dimension: QualityDimension, title: string, suggestion: string, ...clauses: Clause[]) =>
    findings.push({ dimension, title, suggestion, clauses });
  const goal = { id: "GoalSpec", text: spec.goal };
  if (!spec.deliverable_kind) add("完整性", "缺少交付形态", "请明确要交付网页、接口、命令行工具还是其他产品。", goal);
  if (!present(spec.observable_surfaces)) add("完整性", "缺少可观察面", "请说明用户在哪个页面、接口或输出中看到结果。", goal);
  if (!present(spec.test_seams)) add("完整性", "缺少验证入口", "请指定能复核交付结果的页面、接口或命令。", goal);
  if (!present(spec.out_of_scope)) {
    add("范围控制", "尚未声明范围外事项", "请说明本期明确不做的内容，避免实施时扩大范围。", goal);
  }
  const actors = new Set((spec.actors ?? []).map(normalize).filter(Boolean));
  const first = new Map<string, Clause>();
  const privateByName = new Map<string, Clause>();
  const publicByName = new Map<string, Clause>();
  const excluded = new Map((spec.out_of_scope ?? []).map(text => [normalize(text), text]));
  for (const [i, req] of spec.requirements.entries()) {
    const id = req.id.trim() || `#${i + 1}`;
    const clause = { id, text: req.description, source: req.source_ref };
    const existing = first.get(normalize(id));
    if (existing) {
      add("一致性", "需求编号重复", "请为不同条款分配独立编号，避免任务和验收记录关联到错误的需求。", existing, clause);
    } else {
      first.set(normalize(id), clause);
    }
    if (!req.actor?.trim()) {
      add("完整性", "需求缺少参与者", "请说明由谁触发操作、谁能看到结果。", clause);
    } else if (!actors.has(normalize(req.actor))) {
      add("一致性", "参与者未在规格中声明", "请核对需求中的角色与参与者清单，统一角色名称。",
        { ...clause, text: `${req.actor} · ${req.description}` }, { id: "actors", text: (spec.actors ?? []).join(", ") || "—" });
    }
    const boundary = excluded.get(normalize(req.description));
    if (boundary) {
      add("范围控制", "同一条款也列在范围外", "请确认本期是否交付这项功能，并同步更新范围与验收条件。",
        clause, { id: "out_of_scope", text: boundary });
    }

    // The backend materializes EARS as legacy strings too. Inspect each criterion only once.
    const ears = req.ears_criteria ?? [];
    const checks = ears.length
      ? ears.map(ac => ({ id: ac.id, outcome: ac.outcome, text: [ac.condition, ac.outcome].filter(Boolean).join(" → ") }))
      : (req.acceptance_criteria ?? []).map((text, index) => ({ id: `#${index + 1}`, outcome: text, text }));
    if (!checks.length || checks.some(ac => !ac.outcome.trim() || pending.test(ac.outcome.trim()))) {
      add("完整性", "验收结果缺失或待定", "请补充操作的前置条件和可以观察到的预期结果。", clause);
    }
    for (const ac of checks) {
      if (vague.test(ac.outcome) && !timed.test(ac.outcome)) {
        add("可验证性", "性能表述缺少量化标准", "请给出测试负载、响应时间上限或吞吐量目标。", clause, ac);
      }
    }
    const evidence = checks.map(ac => ac.text).join(" ");
    visibilityClaims([clause, ...checks.map(ac => ({ ...ac, id: id + " · " + ac.id }))], privateByName, publicByName);
    if (vague.test(req.description) && !timed.test(req.description) && !timed.test(evidence)
        && !checks.some(ac => vague.test(ac.outcome))) {
      add("可验证性", "性能表述缺少量化标准", "请给出测试负载、响应时间上限或吞吐量目标。", clause, ...checks);
    }
    if (checks.length && mutation.test(req.description) && !failure.test(evidence)
        && !ears.some(ac => ac.pattern === "unwanted_behavior")) {
      add("异常处理", "请核对操作失败时的行为", "请补充失败时的用户提示、数据状态及能否重试。", clause, ...checks);
    }
    if (sensitive.test(`${req.actor ?? ""} ${req.description}`) && !restricted.test(evidence)) {
      add("权限边界", "请核对访问限制", "请明确谁有权访问，并补充未授权用户尝试访问时的预期结果。", clause, ...checks);
    }
  }
  for (const [name, owner] of privateByName) {
    const everyone = publicByName.get(name);
    if (everyone) {
      findings.unshift({
        dimension: "一致性", title: "公开访问与仅本人可见可能冲突",
        suggestion: "请区分公开查询与个人入口，分别写明作者和其他用户能看到哪些内容。",
        clauses: [owner, everyone],
      });
    }
  }
  return findings;
}
