import type { GoalSpec } from "../api/types";

const challenges = [
  {
    pattern: /权限|授权|越权|访问控制|租户隔离|仅作者可见|鉴权|\b(?:permissions?|access control|authorization|tenant isolation|rbac|unauthorized|forbidden)\b/i,
    label: "权限边界",
    prompt: "谁能访问？请补充越权请求被拒绝且数据不泄露的验收条件。",
  },
  {
    pattern: /并发|竞态|竞争条件|重复提交|幂等|\b(?:concurren\w*|race conditions?|idempoten\w*)\b/i,
    label: "并发冲突",
    prompt: "同时提交两次会怎样？请明确成功次数、冲突响应和最终状态。",
  },
  {
    pattern: /一致性|事务|回滚|原子性|重复扣款|\b(?:consistency|atomicity|transactions?|rollbacks?)\b/i,
    label: "数据一致性",
    prompt: "部分写入失败如何恢复？请明确回滚或补偿后各端可观察的状态。",
  },
];
const broad = /图文社区|跨模块|多模块|(?:开发|构建|搭建|实现|设计).{0,18}(?:社区|商城|平台)|多方案|多方论证|架构取舍|trade-?offs?|competing designs|cross.module|multi.module|community (?:app|site|platform)/i;
const cosmetic = /(?:按钮|文字|标题|图标|背景)(?:的)?(?:颜色|配色|字体|字号|文案)|(?:按钮|背景)改成.{0,4}色|(?:button|text|background) (?:colou?r|font|label)/i;
const features = [/搜索|search/i, /收藏|favorites?|bookmarks?/i, /发布|publish/i, /草稿|drafts?/i, /浏览|browse/i];

// Conservative escalation. A named risk wins even if it appears alongside a cosmetic change.
export function discussionDepth(input: string) {
  const risks = challenges.filter(item => item.pattern.test(input));
  if (risks.length) return {
    label: "风险挑战与复验", reason: "先讨论风险场景，修订后逐项复核验收条件。",
    debate: true, risks,
  };
  const count = features.filter(pattern => pattern.test(input)).length;
  if (broad.test(input) || count >= 3) return {
    label: "三视角评审与架构讨论", reason: "跨模块或方案取舍需要产品、工程、QA 共同评审，再确认架构方向。",
    debate: true, risks,
  };
  if (cosmetic.test(input) && count === 0 && !/流程|逻辑|接口|行为|workflow|logic|\bapi\b/i.test(input)) return {
    label: "快速需求确认", reason: "局部界面改动，核对显示效果与原有行为即可。",
    debate: false, risks,
  };
  return {
    label: "产品与 QA 针对性评审", reason: "先核对用户目标和异常路径，暂不增加架构讨论。",
    debate: false, risks,
  };
}

export function reviewPrompts(input: string, spec: GoalSpec) {
  const criteria = spec.requirements.flatMap(req => {
    const ears = req.ears_criteria ?? [];
    return ears.length
      ? ears.map(ac => ({ id: req.id + " / " + ac.id, text: [ac.condition, ac.outcome].filter(Boolean).join(" → ") }))
      : (req.acceptance_criteria ?? []).map(text => ({ id: req.id, text }));
  });
  const depth = discussionDepth([input, spec.goal, ...spec.requirements.map(req => req.description),
    ...criteria.map(ac => ac.text)].join("\n"));
  const prompts = depth.risks.map(({ label, prompt, pattern }) => ({
    label, prompt, matches: criteria.filter(ac => pattern.test(ac.text)),
  }));
  if (!prompts.length) {
    if (depth.label === "快速需求确认") {
      prompts.push({ label: "界面", prompt: "哪些状态需要变更外观？请确认交互行为保持不变。", matches: [] });
    } else {
      prompts.push(
        { label: "产品", prompt: "谁在什么场景使用？请明确操作完成后用户看到的结果。", matches: [] },
        { label: "QA", prompt: "请补充空输入、重复操作或失败后的预期结果和验收条件。", matches: [] },
      );
      if (depth.debate) prompts.push({
        label: "工程", prompt: "哪些模块共用数据？请明确接口边界与集成验收方式。", matches: [],
      });
    }
  }
  return { depth, prompts };
}
