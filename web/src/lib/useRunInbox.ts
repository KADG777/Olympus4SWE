import { useCallback, useEffect, useRef, useState } from "react";

import { listRuns } from "../api/client";
import type { RunSummary } from "../api/types";

/** Independent runs have no Zeus thread. Read summaries only, without opening L2 streams. */
export function useRunInbox(live: boolean) {
  const [runs, setRuns] = useState<RunSummary[]>([]);
  const [status, setStatus] = useState<"loading" | "ready" | "error">("loading");
  const generation = useRef(0);
  const refresh = useCallback(async () => {
    const request = ++generation.current;
    try {
      // The unfiltered board preserves all active rows, even beyond the history limit.
      const result = await listRuns();
      if (request !== generation.current) return;
      if (!result.ok || !Array.isArray(result.runs)) throw new Error("Run list unavailable");
      setRuns(result.runs.filter((run) => run.status === "awaiting_human"));
      setStatus("ready");
    } catch {
      if (request === generation.current) setStatus("error");
    }
  }, []);

  useEffect(() => {
    void refresh();
    const refreshVisible = () => {
      if (!document.hidden) void refresh();
    };
    window.addEventListener("focus", refreshVisible);
    const timer = live ? window.setInterval(refreshVisible, 30_000) : undefined;
    return () => {
      generation.current++;
      window.removeEventListener("focus", refreshVisible);
      window.clearInterval(timer);
    };
  }, [live, refresh]);

  return { runs, status, refresh };
}
