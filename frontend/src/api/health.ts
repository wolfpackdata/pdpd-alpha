// The /health surface (spec 07 §3) and the instance-identity logic derived from it. The
// backend's health.py returns instance identity plus DB/seam status; the SPA echoes "which
// instance is this?" on every page and shows a visible badge on the test instance.

import { HEALTH_PATH } from "./routes";

export interface InstanceIdentity {
  data_dir: string;
  host: string;
  app_port: number;
  db_port: number;
  is_production_default: boolean;
}

export interface HealthResponse {
  status: string;
  instance: InstanceIdentity;
  database: { connected: boolean; detail: string | null };
  seams: { blobs: string | null; model: string | null; secrets: string | null };
}

/**
 * Is this the test instance? An instance is its (data dir, port set) pair (spec 07 §3).
 * The load-bearing signal is the backend's own resolution: is_production_default is false
 * for anything that is NOT the platform production default directory — exactly the instances
 * the reset rails treat as test (spec 07 §5). A data dir ending in "-test" is a corroborating
 * hint (the test launcher's `<default>-test` dir, spec 07 §4) but never overrides the flag.
 */
export function isTestInstance(instance: InstanceIdentity): boolean {
  return !instance.is_production_default;
}

/** The human-facing address of an instance — shown on every page (spec 07 §3, §6 caution). */
export function instanceAddress(instance: InstanceIdentity): string {
  return `${instance.host}:${instance.app_port}`;
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  const res = await fetch(HEALTH_PATH, { signal, headers: { Accept: "application/json" } });
  if (!res.ok) {
    throw new Error(`health check failed: ${res.status}`);
  }
  return (await res.json()) as HealthResponse;
}
