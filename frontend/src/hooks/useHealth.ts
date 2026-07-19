import { useEffect, useState } from "react";

import { fetchHealth, type HealthResponse } from "../api/health";

export interface HealthState {
  data: HealthResponse | null;
  error: string | null;
  loading: boolean;
}

/** Fetch /health once on mount — the instance-identity surface every page reads (spec 07 §3). */
export function useHealth(): HealthState {
  const [state, setState] = useState<HealthState>({ data: null, error: null, loading: true });

  useEffect(() => {
    const controller = new AbortController();
    fetchHealth(controller.signal)
      .then((data) => setState({ data, error: null, loading: false }))
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setState({ data: null, error: err instanceof Error ? err.message : "unknown", loading: false });
      });
    return () => controller.abort();
  }, []);

  return state;
}
