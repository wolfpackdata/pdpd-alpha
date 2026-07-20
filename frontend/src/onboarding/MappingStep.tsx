import { useEffect, useMemo, useState } from "react";

import {
  deleteMapping,
  fetchDiscovery,
  fetchMappings,
  putMapping,
  type Discovery,
  type MappingCollection,
} from "../api/onboarding";

interface Props {
  storeId: string;
  csrfToken: string;
  onFinish: () => void;
}

/**
 * The field-mapping step (spec 01 §1/§8). Presents each pdpd field slot with the store's
 * discovered fields *offered* as suggestions — never pre-selected. **No default, ever:** an
 * unmapped slot's input is empty. The required **Title** slot (read-only by construction) gates
 * completion — "Finish setup" stays disabled until it is mapped (the backend enforces the same).
 */
export function MappingStep({ storeId, csrfToken, onFinish }: Props) {
  const [collection, setCollection] = useState<MappingCollection | null>(null);
  const [discovery, setDiscovery] = useState<Discovery | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busyField, setBusyField] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const [coll, disc] = await Promise.all([
          fetchMappings(storeId),
          fetchDiscovery(storeId),
        ]);
        if (cancelled) return;
        setCollection(coll);
        setDiscovery(disc);
        // Seed the draft inputs from existing mappings — unmapped slots stay empty (no default).
        const seeded: Record<string, string> = {};
        for (const m of coll.mappings) seeded[m.pdp_field] = m.platform_address;
        setDrafts(seeded);
      } catch {
        if (!cancelled) setError("Could not load your store's fields. Try again.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeId]);

  const mappedByField = useMemo(() => {
    const map: Record<string, string> = {};
    for (const m of collection?.mappings ?? []) map[m.pdp_field] = m.platform_address;
    return map;
  }, [collection]);

  async function save(field: string) {
    const address = (drafts[field] ?? "").trim();
    if (!address) {
      setError("Enter a store field before saving.");
      return;
    }
    setError(null);
    setBusyField(field);
    try {
      setCollection(await putMapping(csrfToken, storeId, field, address));
    } catch {
      setError("Could not save that mapping. Try again.");
    } finally {
      setBusyField(null);
    }
  }

  async function clear(field: string) {
    setError(null);
    setBusyField(field);
    try {
      const next = await deleteMapping(csrfToken, storeId, field);
      setCollection(next);
      setDrafts((d) => ({ ...d, [field]: "" }));
    } catch {
      setError("Could not remove that mapping. Try again.");
    } finally {
      setBusyField(null);
    }
  }

  if (loading) {
    return <p className="wizard-loading">Reading your store's fields…</p>;
  }
  if (!collection || !discovery) {
    return (
      <div>
        <p className="wizard-error" role="alert">
          {error ?? "Could not load your store's fields."}
        </p>
      </div>
    );
  }

  const candidateListId = "pdpd-discovered-fields";

  return (
    <div className="mapping-step">
      <p className="wizard-lead">
        Tell pdpd which store field is which. pdpd detects your fields and offers them below —
        nothing is mapped until you choose it. Your <strong>Title</strong> is required (pdpd only
        reads it), and it may be a metafield.
      </p>

      <datalist id={candidateListId}>
        {discovery.candidates.map((c) => (
          <option key={c.address} value={c.address}>
            {c.name ? `${c.name} (${c.address})` : c.address}
          </option>
        ))}
      </datalist>

      <ul className="mapping-list">
        {collection.slots.map((slot) => {
          const mapped = mappedByField[slot.key];
          return (
            <li className="mapping-row" key={slot.key}>
              <div className="mapping-row-head">
                <span className="mapping-label">
                  {slot.label}
                  {slot.required && <span className="mapping-required"> · required</span>}
                  {!slot.writable && <span className="mapping-readonly"> · read-only</span>}
                </span>
                <span className="mapping-help">{slot.help}</span>
              </div>
              <div className="mapping-controls">
                <input
                  className="input mapping-input"
                  type="text"
                  list={candidateListId}
                  aria-label={`${slot.label} store field`}
                  placeholder="Choose or type a store field…"
                  value={drafts[slot.key] ?? ""}
                  onChange={(e) =>
                    setDrafts((d) => ({ ...d, [slot.key]: e.target.value }))
                  }
                />
                <button
                  type="button"
                  className="btn btn-secondary mapping-save"
                  disabled={busyField === slot.key}
                  onClick={() => save(slot.key)}
                >
                  {mapped ? "Update" : "Map"}
                </button>
                {mapped && (
                  <button
                    type="button"
                    className="btn btn-ghost mapping-clear"
                    disabled={busyField === slot.key}
                    onClick={() => clear(slot.key)}
                  >
                    Clear
                  </button>
                )}
              </div>
              {mapped && (
                <p className="mapping-current">
                  Mapped to <code>{mapped}</code>
                </p>
              )}
            </li>
          );
        })}
      </ul>

      {error && (
        <p className="wizard-error" role="alert">
          {error}
        </p>
      )}

      <div className="wizard-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!collection.can_finish}
          onClick={onFinish}
        >
          Finish setup
        </button>
        {!collection.title_mapped && (
          <span className="mapping-gate-note">Map your Title to finish.</span>
        )}
      </div>
    </div>
  );
}
