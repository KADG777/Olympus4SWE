import { ClipboardCheck, FilePlus2 } from "lucide-react";
import { useMemo, useState } from "react";

import type { GoalSpec } from "../api/types";
import { useT } from "../i18n";
import { inspectRequirements, QUALITY_DIMENSIONS, type QualityDimension } from "../lib/requirementQuality";
import { Badge } from "./ui";
import "../styles/requirement-quality.css";

export function RequirementQuality({ spec, onAdd, draft = "", disabled }: {
  spec: GoalSpec;
  onAdd?: (text: string) => void;
  draft?: string;
  disabled?: boolean;
}) {
  const t = useT();
  const items = useMemo(() => inspectRequirements(spec), [spec]);
  const [filter, setFilter] = useState<QualityDimension | null>(null);
  const [limit, setLimit] = useState(4);
  const matches = items.filter(item => !filter || item.dimension === filter);
  return (
    <details className="req-quality" aria-label={t("需求质量检查")}>
      <summary>
        <span className="req-quality-title">
          <ClipboardCheck size={16} aria-hidden="true" />
          {t("需求质量检查")}
        </span>
        <span>{t("{count} 条需求", { count: spec.requirements.length })}</span>
        <Badge variant={items.length ? "warn" : "muted"}>
          {items.length ? t("{count} 项待核对", { count: items.length }) : t("未发现规则提示")}
        </Badge>
      </summary>
      <p className="card-note">{t("按当前版本的字段和措辞检查，提示供人工复核，不改变审批结果。")}</p>
      <div className="req-quality-filters" role="group" aria-label={t("按检查维度筛选")}>
        {[null, ...QUALITY_DIMENSIONS].map(dimension => {
          const count = dimension ? items.filter(item => item.dimension === dimension).length : items.length;
          return (
            <button key={dimension ?? "all"} type="button" className="lane-chip"
              aria-pressed={filter === dimension} disabled={!count}
              onClick={() => { setFilter(dimension); setLimit(4); }}>
              {t(dimension ?? "全部")} <span>{count}</span>
            </button>
          );
        })}
      </div>
      {matches.slice(0, limit).map(({ dimension, title, suggestion, clauses }, index) => {
        const ids = clauses.map(c => c.id).join(" / ");
        const text = `[${ids}] ${t(title)} · ${t(suggestion)}`;
        const added = draft.includes(text);
        return (
          <div className="req-quality-item" key={`${filter}:${index}`}>
            <div>
              <span className="req-quality-label">{t(dimension)}</span>
              <strong>{t(title)}</strong>
              <p>{t(suggestion)}</p>
              <details>
                <summary>{t("查看原文")} · {ids}</summary>
                {clauses.map((c, i) => (
                  <p key={i} className="req-quality-source">
                    <code>{c.id}</code> {c.text}
                    {c.source && <small>{t("规格引用 · {source}", { source: c.source })}</small>}
                  </p>
                ))}
              </details>
            </div>
            {onAdd && (
              <button className="btn" type="button" disabled={disabled || added} onClick={() => onAdd(text)}>
                <FilePlus2 size={14} aria-hidden="true" />
                {added ? t("已加入修订意见") : t("加入修订意见")}
              </button>
            )}
          </div>
        );
      })}
      {matches.length > limit &&
        <button className="approval-ref" type="button" onClick={() => setLimit(limit + 4)}>
          {t("显示更多（剩余 {count} 项）", { count: matches.length - limit })}
        </button>}
    </details>
  );
}
