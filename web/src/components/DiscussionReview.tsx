import { useState } from "react";
import type { GoalSpec } from "../api/types";
import { useT } from "../i18n";
import { reviewPrompts } from "../lib/discussionDepth";

export function DiscussionReview({ input, spec, draft, disabled, onAdd }: {
  input: string;
  spec: GoalSpec;
  draft: string;
  disabled: boolean;
  onAdd: (text: string) => void;
}) {
  const t = useT();
  const [checked, setChecked] = useState<string[]>([]);
  const { depth, prompts } = reviewPrompts(input, spec);
  return <details className="discussion-review" aria-label={t("讨论复核")}>
    <summary>
      <strong>{t("讨论复核")} · {t(depth.label)}</strong>
      <span>v{spec.version} · {t("已核对")} {checked.length}/{prompts.length}</span>
    </summary>
    <p className="card-note">{t("按输入和本版规格重新匹配。勾选只在本次查看有效，不代表通过验收。")}</p>
    {prompts.map(({ label, prompt, matches }) => {
      const text = "[" + t(label) + "] " + t(prompt);
      const added = draft.includes(text);
      return <div key={label} className="req-quality-item">
        <div>
          <label>
            <input type="checkbox" checked={checked.includes(label)}
              onChange={event => setChecked(event.target.checked
                ? [...checked, label] : checked.filter(item => item !== label))} />
            <strong>{t(label)}</strong>
          </label>
          <p>{t(prompt)}</p>
          {depth.risks.length > 0 && (matches.length
            ? <details>
              <summary>{t("相关验收原文")} · {matches.length}</summary>
              {matches.map((match, index) => <p key={index} className="req-quality-source">
                <code>{match.id}</code>{match.text}
              </p>)}
            </details>
            : <p>{t("未匹配到相关验收条件，请人工确认。")}</p>)}
        </div>
        <button type="button" className="btn" disabled={disabled || added} onClick={() => onAdd(text)}>
          {t(added ? "已加入修订意见" : "加入修订意见")}
        </button>
      </div>;
    })}
  </details>;
}
