import { useState } from "react";

import { useT } from "../i18n";
import type { Workbench, WorkbenchState } from "../state/workbench";
import { Stage1DeliberationPanel } from "./Stage1DeliberationPanel";
import { Stage2DeliberationPanel } from "./Stage2DeliberationPanel";

export function DeliberationPanel({ workbench, state }: { workbench: Workbench; state: WorkbenchState }) {
  const t = useT();
  const [busy, setBusy] = useState(false);
  const projection = state.projection;
  const deliberation = projection?.deliberation;
  const stage1 = deliberation?.stage1 ?? null;
  const stage2 = deliberation?.stage2 ?? null;
  if (!projection || (!stage1 && !stage2)) return null;
  const runAction = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    try { await fn(); } finally { setBusy(false); }
  };
  return (
    <div className="delib-shell" id="deliberation-panel" aria-label={t("多体讨论工作台")}>
      {stage1 ? (
        <Stage1DeliberationPanel
          runId={projection.run_id}
          stage1={stage1}
          spec={projection.spec}
          specApproved={Boolean(projection.spec_approved)}
          hasStage2={Boolean(stage2)}
          busy={busy}
          runAction={runAction}
          workbench={workbench}
        />
      ) : null}
      {stage2 ? (
        <Stage2DeliberationPanel
          stage2={stage2}
          pausedNode={projection.workflow?.current_node || null}
          busy={busy}
          runAction={runAction}
          workbench={workbench}
        />
      ) : null}
    </div>
  );
}
