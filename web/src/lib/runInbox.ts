import type { RunSummary } from "../api/types";

type GateSummary = Pick<RunSummary, "run_id" | "status" | "is_archived" | "ball_holder">;

/** A pending conversation ruling owns its run. Keep its existing decision UI. */
export function standaloneGates<T extends GateSummary>(
  runs: readonly T[],
  escalations: readonly { run_id?: string | null }[],
): T[] {
  const seen = new Set(escalations.map((item) => item.run_id));
  return runs.filter((run) => {
    if (run.status !== "awaiting_human" || run.ball_holder !== "human" ||
        run.is_archived || seen.has(run.run_id)) return false;
    seen.add(run.run_id);
    return true;
  });
}
