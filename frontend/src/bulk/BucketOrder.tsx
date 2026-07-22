import { useEffect, useState } from "react";

import type { Bucket, BucketPlan } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  plan: BucketPlan;
  /** Absent (or undefined) once the run is in flight: the order is then the work queue. */
  onReorder?: (bucketIds: string[]) => Promise<void>;
}

function move(list: Bucket[], from: number, to: number): Bucket[] {
  if (to < 0 || to >= list.length) return list;
  const next = [...list];
  const [item] = next.splice(from, 1);
  next.splice(to, 0, item);
  return next;
}

/**
 * The ranges pdpd derived, in the order it will work through them — **ordering only** (§12.5).
 *
 * There is no control on this screen that creates, merges, splits, renames or empties a range, and
 * there is no API call that would let one exist. What a merchant sees is what their own catalog
 * says: the grouping pdpd found, how big each group is, and how much each group resembles the page
 * they checked. What they get to decide is which one pdpd does first.
 *
 * Two things this component is careful to render as *absences*:
 *
 * * a range whose resemblance pdpd could not measure says so, rather than showing 0%
 *   ({@link copy.bucketConfidence});
 * * a plan that fell back to size batches is **announced** as batches, in its own banner, because
 *   presenting a tranche as a natural grouping is the failure §12.5 names explicitly.
 */
export function BucketOrder({ plan, onReorder }: Props) {
  const [order, setOrder] = useState<Bucket[]>(plan.buckets);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setOrder(plan.buckets);
  }, [plan]);

  async function shift(index: number, delta: number) {
    if (!onReorder) return;
    const next = move(order, index, index + delta);
    if (next === order) return;
    const previous = order;
    setOrder(next);
    setError(null);
    try {
      await onReorder(next.map((b) => b.id));
    } catch (err) {
      // The server refused. Put the merchant's list back the way the server still has it rather
      // than leaving the screen showing an order that is not the one the run will walk.
      setOrder(previous);
      setError(err instanceof Error ? err.message : copy.LOAD_ERROR);
    }
  }

  return (
    <section className="bulk-step" aria-labelledby="order-title">
      <h3 id="order-title">{copy.BUCKETS_TITLE}</h3>
      <p className="bulk-step-body">{copy.BUCKETS_BODY}</p>

      {plan.size_fallback && (
        <div className="bulk-warning" role="status">
          <h4>{copy.SIZE_FALLBACK_TITLE}</h4>
          <p>{copy.SIZE_FALLBACK_BODY}</p>
        </div>
      )}

      {/* pdpd's own account of how it grouped them, in its words — never paraphrased here. */}
      <p className="bucket-announcement">{copy.planAnnouncement(plan)}</p>
      {plan.notes.map((note) => (
        <p className="bucket-note" key={note}>
          {note}
        </p>
      ))}

      {/* The two dimension lists answer different questions, so they are labelled as different
          questions (issue #82, NB-4). Side by side under one heading they read as a contradiction;
          under "pdpd looked at" and "pdpd stopped before" they read as what they are. */}
      <dl className="bucket-dimensions">
        {plan.dimensions_considered.length > 0 && (
          <>
            <dt>{copy.DIMENSIONS_CONSIDERED}</dt>
            <dd>
              {plan.dimensions_considered
                .map((d) => copy.COVERAGE(d, plan.coverage[d] ?? 0, plan.coverage_of))
                .join(" · ")}
            </dd>
          </>
        )}
        {plan.dimensions_not_considered.length > 0 && (
          <>
            <dt>{copy.DIMENSIONS_NOT_CONSIDERED}</dt>
            <dd>
              {plan.dimensions_not_considered.map(copy.dimensionLabel).join(", ")}
              <span className="bucket-dimension-help">
                {" "}
                {copy.DIMENSIONS_NOT_CONSIDERED_HELP}
              </span>
            </dd>
          </>
        )}
        {plan.dimensions_without_data.length > 0 && (
          <>
            <dt>{copy.DIMENSIONS_WITHOUT_DATA}</dt>
            <dd>
              {plan.dimensions_without_data.map(copy.dimensionLabel).join(", ")}
              <span className="bucket-dimension-help"> {copy.DIMENSIONS_WITHOUT_DATA_HELP}</span>
            </dd>
          </>
        )}
      </dl>

      {onReorder && <p className="bulk-help">{copy.BUCKETS_ORDER_HINT}</p>}

      <ol className="bucket-list">
        {order.map((bucket, index) => (
          <li className="bucket-row" key={bucket.id}>
            <div className="bucket-main">
              <span className="bucket-heading">{copy.bucketHeading(bucket)}</span>
              {index === 0 && <span className="bucket-first">{copy.BUCKET_FIRST_BADGE}</span>}
              <span className="bucket-size">{copy.pages(bucket.size)}</span>
              <span className="bucket-confidence">{copy.bucketConfidence(bucket)}</span>
            </div>
            {onReorder && (
              <div className="bucket-controls">
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-label={`${copy.MOVE_UP}: ${copy.bucketHeading(bucket)}`}
                  disabled={index === 0}
                  onClick={() => void shift(index, -1)}
                >
                  ↑
                </button>
                <button
                  type="button"
                  className="btn btn-secondary"
                  aria-label={`${copy.MOVE_DOWN}: ${copy.bucketHeading(bucket)}`}
                  disabled={index === order.length - 1}
                  onClick={() => void shift(index, 1)}
                >
                  ↓
                </button>
              </div>
            )}
          </li>
        ))}
      </ol>

      {error && (
        <p className="bulk-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
