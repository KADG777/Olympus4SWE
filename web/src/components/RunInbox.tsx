import { ArrowRight, Inbox, X } from "lucide-react";

import type { RunSummary } from "../api/types";
import { useT } from "../i18n";
import { STATUS_BADGE_LABELS } from "../lib/labels";
import { NativeDialog } from "./Dialogs";
import { Button } from "./ui/button";

interface Props {
  runs: RunSummary[];
  status: "loading" | "ready" | "error";
  escalationCount: number;
  onRetry: () => void;
  onOpenDock: () => void;
  onOpenRun: (id: string) => void;
  onClose: () => void;
}

export function RunInbox({
  runs, status, escalationCount, onRetry, onOpenDock, onOpenRun, onClose,
}: Props) {
  const t = useT();
  return (
    <NativeDialog id="zeus-run-inbox" labelledBy="run-inbox-title" autoOpen lightDismissFallback onClose={onClose}>
      <div className="flex items-center gap-2">
        <Inbox className="size-4 text-muted-foreground" />
        <h2 className="flex-1 text-base font-medium" id="run-inbox-title">{t("待我拍板")}</h2>
        <form method="dialog">
          <Button type="submit" variant="ghost" size="icon-sm" aria-label={t("关闭")}><X /></Button>
        </form>
      </div>
      <div className="mt-3 divide-y divide-border">
        {escalationCount > 0 && (
          <button type="button" onClick={onOpenDock}
            className="flex w-full items-center justify-between gap-2 px-2 py-3 text-left text-sm hover:bg-accent">
            {t("对话裁决 · {count} 项", { count: escalationCount })}
            <ArrowRight className="size-4 shrink-0" />
          </button>
        )}
        {status === "error" && (
          <div role="alert" className="flex items-center justify-between gap-2 py-3 text-sm">
            {t("运行待办更新失败，列表可能已过期。")}
            <Button size="sm" variant="outline" onClick={onRetry}>{t("重试")}</Button>
          </div>
        )}
        {runs.map((run) => (
          <button key={run.run_id} type="button" onClick={() => onOpenRun(run.run_id)}
            className="flex w-full items-center gap-3 px-2 py-3 text-left hover:bg-accent focus-visible:bg-accent">
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-medium [overflow-wrap:anywhere]">{run.title || run.run_id}</span>
              <span className="mt-1 block text-xs text-muted-foreground [overflow-wrap:anywhere]">
                <span className="text-warning-foreground">{STATUS_BADGE_LABELS[run.status_badge] ?? t("待人工确认")}</span>
                {run.workspace_id && run.workspace_name && <> · {run.workspace_name}</>}
                {run.title && run.title !== run.run_id && <> · {run.run_id}</>}
              </span>
            </span>
            <ArrowRight className="size-4 shrink-0 text-muted-foreground" />
          </button>
        ))}
        {status !== "error" && !runs.length && !escalationCount && (
          <p role="status" className="py-3 text-sm text-muted-foreground">
            {status === "loading" ? t("正在读取运行待办…") : t("暂无待处理的审批或裁决。")}
          </p>
        )}
      </div>
    </NativeDialog>
  );
}
