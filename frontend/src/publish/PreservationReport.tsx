import type { PreservationReport as Report } from "../api/publish";

interface Props {
  report: Report;
  /**
   * Free path: the same findings, presented as a warning. pdpd is not performing this publish,
   * so it has nothing to refuse — the merchant decides with the finding in front of them.
   */
  warningOnly?: boolean;
}

/**
 * The Preservation Report (spec 01 §6; judge research §7) — the one surface both publish paths
 * use to say what the safety check found.
 *
 * Two rules shape it. **Business consequence leads:** the merchant reads "your reviews widget
 * would disappear", never an entity taxonomy. **Grouped by cause:** the same cause across many
 * products is one fix, so the group is the unit, and its count is shown rather than a flat list
 * of every instance.
 *
 * Design principle 2 — safety is shown, never performed: findings are always visible here, never
 * behind a toggle, and there is no reassurance badge that links to nothing.
 */
export function PreservationReport({ report, warningOnly = false }: Props) {
  const blocking = report.outcome === "hard_fail" && !warningOnly;

  return (
    <section
      className={`preservation-report preservation-${report.outcome}`}
      aria-label="Safety check results"
    >
      <h3 className="preservation-headline">
        {warningOnly && report.outcome !== "pass" ? warningHeadline(report) : report.headline}
      </h3>

      {report.groups.length > 0 && (
        <ul className="preservation-groups">
          {report.groups.map((group) => (
            <li key={group.cause} className={`preservation-group severity-${group.severity}`}>
              <p className="preservation-consequence">{capitalize(group.consequence)}</p>
              {group.count > 1 && (
                <p className="preservation-count">
                  {group.count} places on this page — one fix covers all of them.
                </p>
              )}
              {group.details.length > 0 && (
                <p className="preservation-detail">{group.details.join(" · ")}</p>
              )}
            </li>
          ))}
        </ul>
      )}

      {blocking && (
        <p className="preservation-block-note">
          pdpd won't publish a page it can't prove came through intact.
        </p>
      )}
    </section>
  );
}

/** On free, a fail is information — the headline says so instead of announcing a block. */
function warningHeadline(report: Report): string {
  if (report.outcome === "hard_fail") {
    return "Before you paste — pdpd found something this version would break on your page.";
  }
  return "Before you paste — one thing worth a look.";
}

function capitalize(text: string): string {
  return text.length === 0 ? text : text[0].toUpperCase() + text.slice(1);
}
