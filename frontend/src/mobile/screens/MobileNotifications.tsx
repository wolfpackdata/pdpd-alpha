import { useEffect, useState } from "react";

import { fetchNotifications, markNotificationRead, type Notification } from "../api";

interface Props {
  storeId: string;
  csrf: string;
}

/** Digest-shaped notification kinds carry a summary line in their payload. */
function notificationSummary(n: Notification): string {
  const p = n.payload as { checked?: number; detections?: number; trigger?: string };
  if (typeof p.detections === "number") {
    return `${p.detections} change${p.detections === 1 ? "" : "s"} found across ${p.checked ?? 0} checked`;
  }
  return n.kind.replace(/_/g, " ");
}

/**
 * Notifications (ADR 0005): the digest inbox for watch runs — list + mark read. Mark-read is a
 * mobile-scope write (a POST the scope admits); everything else on this screen is a read.
 */
export function MobileNotifications({ storeId, csrf }: Props) {
  const [items, setItems] = useState<Notification[] | null>(null);
  const [unread, setUnread] = useState(0);

  const reload = () =>
    fetchNotifications(storeId)
      .then((v) => {
        setItems(v.notifications);
        setUnread(v.unread);
      })
      .catch(() => setItems([]));

  useEffect(() => {
    void reload();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [storeId]);

  async function markRead(n: Notification) {
    await markNotificationRead(storeId, n.id, csrf).catch(() => undefined);
    await reload();
  }

  return (
    <div className="m-screen">
      <h2 className="m-h2">
        Alerts{unread > 0 ? <span className="m-badge">{unread}</span> : null}
      </h2>
      <ul className="m-list" aria-label="Notifications">
        {items?.map((n) => (
          <li key={n.id} className={`m-card${n.read_at ? "" : " m-card--unread"}`}>
            <div className="m-card__head m-card__head--static">
              <span className="m-card__title">{notificationSummary(n)}</span>
              <span className="m-tagline">{new Date(n.created_at).toLocaleString()}</span>
            </div>
            {!n.read_at && (
              <div className="m-actions">
                <button
                  type="button"
                  className="m-btn m-btn--secondary m-btn--sm"
                  onClick={() => void markRead(n)}
                >
                  Mark read
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {items?.length === 0 && <p className="m-muted m-pad">No alerts right now.</p>}
    </div>
  );
}
