import { useEffect, useState } from "react";

import { fetchDiff, type VersionDiff } from "../api/versions";
import * as copy from "./copy";

interface Props {
  storeId: string;
  pdpId: string;
  fromVersionId: string;
  toVersionId: string;
}

/**
 * The filed diff between two versions — **on request only** (design 05 §2).
 *
 * The diff is never the default view of a change, and this component exists behind a toggle for
 * that reason: a merchant's question is "what did this do to my page", and a unified diff answers
 * it only for the merchant who asks. What it renders is not re-derived here — the backend produces
 * it with the same primitive the publish path files, so what is on screen is the stored artifact.
 */
export function VersionDiffView({ storeId, pdpId, fromVersionId, toVersionId }: Props) {
  const [diff, setDiff] = useState<VersionDiff | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError(null);
    void (async () => {
      try {
        const result = await fetchDiff(storeId, pdpId, fromVersionId, toVersionId);
        if (!cancelled) setDiff(result);
      } catch {
        if (!cancelled) setError("Couldn't compare those two versions just now.");
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [storeId, pdpId, fromVersionId, toVersionId]);

  if (loading) return <p className="vm-muted">{copy.DIFF_LOADING}</p>;
  if (error)
    return (
      <p className="vm-error" role="alert">
        {error}
      </p>
    );
  if (!diff) return null;
  if (diff.changed_fields.length === 0) return <p className="vm-muted">{copy.DIFF_EMPTY}</p>;

  return (
    <div className="vm-diff" data-testid="version-diff">
      {diff.fields
        .filter((f) => f.before !== f.after)
        .map((field) => (
          <section key={field.field} className="vm-diff-field">
            <h5 className="vm-diff-field-name">{fieldLabel(field.field)}</h5>
            <pre className="vm-diff-text">
              {field.unified.split("\n").map((line, i) => (
                <span key={i} className={`vm-diff-line ${lineClass(line)}`}>
                  {line}
                  {"\n"}
                </span>
              ))}
            </pre>
          </section>
        ))}
    </div>
  );
}

/** The mapped-field names as a merchant knows them — not pdpd's internal field keys. */
function fieldLabel(field: string): string {
  const labels: Record<string, string> = {
    description: "Description",
    bullets: "Bullet points",
    seo_description: "Search description",
    tags: "Tags",
    media: "Images and video",
    title_readonly: "Title",
  };
  return labels[field] ?? field;
}

function lineClass(line: string): string {
  if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@")) return "vm-diff-meta";
  if (line.startsWith("+")) return "vm-diff-add";
  if (line.startsWith("-")) return "vm-diff-del";
  return "";
}
