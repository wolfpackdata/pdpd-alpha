// The mobile view's API layer. Every call here rides the surface interceptor (surface.ts), so it
// is a mobile-scoped request server-side. This module names only the mobile-scope endpoints:
// session, the store switcher, jobs + activity, notifications, team read, and revert (single +
// whole run). Editing endpoints are deliberately absent — the mobile view cannot author them.

import {
  ACCOUNT_STORES_PATH,
  activityPath,
  jobsPath,
  notificationReadPath,
  notificationsPath,
  sessionInfoPath,
  teamMetricsVisibilityPath,
  teamPath,
  teamRolePath,
} from "../api/routes";
import { MOBILE_SCOPE_FORBIDDEN } from "./copy";

const CSRF_HEADER = "X-CSRF-Token";

/** A server refusal from the mobile scope (D-023): the code, surfaced so a screen can explain it. */
export class MobileScopeError extends Error {
  constructor() {
    super(MOBILE_SCOPE_FORBIDDEN);
    this.name = "MobileScopeError";
  }
}

/** A permission refusal that is *not* the scope (membership/admin/metrics-visibility). */
export class ForbiddenError extends Error {
  constructor(message = "forbidden") {
    super(message);
    this.name = "ForbiddenError";
  }
}

function isScopeRefusal(detail: unknown): boolean {
  return (
    typeof detail === "object" &&
    detail !== null &&
    (detail as { reason?: string }).reason === MOBILE_SCOPE_FORBIDDEN
  );
}

async function getJson<T>(path: string): Promise<T> {
  const res = await fetch(path, { headers: { Accept: "application/json" } });
  if (res.status === 403) {
    const body = await res.json().catch(() => ({}));
    if (isScopeRefusal((body as { detail?: unknown }).detail)) throw new MobileScopeError();
    throw new ForbiddenError();
  }
  if (!res.ok) throw new Error(`GET ${path} failed (${res.status})`);
  return (await res.json()) as T;
}

// --- session (returning login only) -------------------------------------------------------------
export interface SessionInfo {
  user_id: string;
  email: string;
  csrf_token: string;
}

/** The current session, or null if not signed in (401). The mobile view has no signup path. */
export async function fetchSession(): Promise<SessionInfo | null> {
  const res = await fetch(sessionInfoPath, { headers: { Accept: "application/json" } });
  if (res.status === 401) return null;
  if (!res.ok) throw new Error(`session check failed (${res.status})`);
  return (await res.json()) as SessionInfo;
}

// --- store switcher -----------------------------------------------------------------------------
export interface StoreListing {
  store_id: string;
  name: string;
  platform: string;
  role: string;
}

export function fetchStores(): Promise<StoreListing[]> {
  return getJson<StoreListing[]>(ACCOUNT_STORES_PATH);
}

// --- jobs + activity ----------------------------------------------------------------------------
export interface JobRow {
  id: string;
  kind: string;
  state: string;
  progress: Record<string, number>;
  created_at: string;
  updated_at: string;
}

export function fetchJobs(
  storeId: string,
  opts: { state?: string; kind?: string } = {},
): Promise<JobRow[]> {
  return getJson<{ jobs: JobRow[] }>(jobsPath(storeId, opts)).then((r) => r.jobs);
}

export interface ActivityEntry {
  id: string;
  action: string;
  subject_type: string | null;
  subject_id: string | null;
  user_id: string | null;
  prompt_text: string | null;
  created_at: string;
}

export function fetchActivity(storeId: string): Promise<ActivityEntry[]> {
  return getJson<{ entries: ActivityEntry[] }>(activityPath(storeId)).then((r) => r.entries);
}

// --- notifications ------------------------------------------------------------------------------
export interface Notification {
  id: string;
  kind: string;
  /** The digest payload (watch-run detections, counts) — shape varies by kind. */
  payload: Record<string, unknown>;
  read_at: string | null;
  created_at: string;
}

export interface NotificationsView {
  unread: number;
  notifications: Notification[];
}

export function fetchNotifications(storeId: string): Promise<NotificationsView> {
  return getJson<NotificationsView>(notificationsPath(storeId));
}

export async function markNotificationRead(
  storeId: string,
  notificationId: string,
  csrf: string,
): Promise<void> {
  const res = await fetch(notificationReadPath(storeId, notificationId), {
    method: "POST",
    headers: { [CSRF_HEADER]: csrf },
  });
  if (!res.ok) throw new Error(`mark-read failed (${res.status})`);
}

// --- team (read; the writes are admin-only and refused server-side for a regular member) --------
export interface TeamSeat {
  user_id: string;
  email: string;
  role: string;
  metrics_visibility: boolean;
}

export interface TeamView {
  store_id: string;
  seat_count: number;
  seats: TeamSeat[];
}

/** The seats on a store. (Whether *you* may edit them is your seat's role — the store switcher's
 *  `role`; the writes are refused server-side for a non-admin regardless of what the UI shows.)
 *
 *  Revert — the sole mobile write — reuses the shared version-manager client (`../api/versions`):
 *  `revertPdp` and `revertBulkRun` there are the same functions the desktop uses, and under the
 *  mobile surface interceptor they become mobile-scoped requests. There is no mobile-only revert. */
export async function fetchTeam(storeId: string): Promise<TeamView> {
  return getJson<TeamView>(teamPath(storeId));
}

async function teamWrite<T>(path: string, body: unknown, csrf: string): Promise<T> {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", [CSRF_HEADER]: csrf },
    body: JSON.stringify(body),
  });
  if (res.status === 403) {
    const detail = await res.json().catch(() => ({}));
    if (isScopeRefusal((detail as { detail?: unknown }).detail)) throw new MobileScopeError();
    // The admin gate: the server refuses a non-admin here regardless of the UI (spec 06 §1).
    throw new ForbiddenError("admin role required");
  }
  if (!res.ok) throw new Error(`team update failed (${res.status})`);
  return (await res.json()) as T;
}

/** Admin-only: change a seat's role. Refused server-side for a non-admin. */
export function setSeatRole(
  storeId: string,
  userId: string,
  role: string,
  csrf: string,
): Promise<TeamSeat> {
  return teamWrite<TeamSeat>(teamRolePath(storeId, userId), { role }, csrf);
}

/** Admin-only: grant/revoke a regular member's metrics visibility (spec 08 §6). */
export function setSeatMetricsVisibility(
  storeId: string,
  userId: string,
  metricsVisibility: boolean,
  csrf: string,
): Promise<TeamSeat> {
  return teamWrite<TeamSeat>(
    teamMetricsVisibilityPath(storeId, userId),
    { metrics_visibility: metricsVisibility },
    csrf,
  );
}
