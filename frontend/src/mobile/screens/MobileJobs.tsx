import { useEffect, useState } from "react";

import { fetchActivity, fetchJobs, type ActivityEntry, type JobRow } from "../api";
import { jobKindCopy, jobStateCopy } from "../copy";

interface Props {
  storeId: string;
}

/**
 * Jobs + activity log (ADR 0005): the background-job queue and the append-only activity log — a
 * debugging-and-security requirement, not a nicety, and the *same* endpoints that back the desktop
 * jobs view. Both are reads; the mobile scope admits them.
 */
export function MobileJobs({ storeId }: Props) {
  const [jobs, setJobs] = useState<JobRow[] | null>(null);
  const [activity, setActivity] = useState<ActivityEntry[] | null>(null);

  useEffect(() => {
    let live = true;
    fetchJobs(storeId)
      .then((j) => live && setJobs(j))
      .catch(() => live && setJobs([]));
    fetchActivity(storeId)
      .then((a) => live && setActivity(a))
      .catch(() => live && setActivity([]));
    return () => {
      live = false;
    };
  }, [storeId]);

  return (
    <div className="m-screen">
      <h2 className="m-h2">Background jobs</h2>
      <ul className="m-list" aria-label="Jobs">
        {jobs?.map((job) => (
          <li key={job.id} className="m-card">
            <div className="m-card__head m-card__head--static">
              <span className="m-card__title">{jobKindCopy(job.kind)}</span>
              <span className={`m-pill m-pill--${job.state}`}>{jobStateCopy(job.state)}</span>
            </div>
            {"pages" in job.progress && (
              <span className="m-tagline">
                {job.progress.reverted ?? job.progress.processed ?? 0} / {job.progress.pages}{" "}
                processed
              </span>
            )}
          </li>
        ))}
      </ul>
      {jobs?.length === 0 && <p className="m-muted m-pad">No jobs to show.</p>}

      <h2 className="m-h2">Activity log</h2>
      <ul className="m-list m-list--log" aria-label="Activity log">
        {activity?.map((e) => (
          <li key={e.id} className="m-logrow">
            <span className="m-logrow__action">{e.action}</span>
            <span className="m-logrow__meta">
              {e.subject_type ? `${e.subject_type} · ` : ""}
              {new Date(e.created_at).toLocaleString()}
            </span>
          </li>
        ))}
      </ul>
      {activity?.length === 0 && <p className="m-muted m-pad">No recorded activity yet.</p>}
    </div>
  );
}
