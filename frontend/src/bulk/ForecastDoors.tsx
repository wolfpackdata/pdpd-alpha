import type { Door, RunForecast } from "../api/bulk";
import * as copy from "./copy";
import "./bulk.css";

interface Props {
  forecast: RunForecast;
  onStart: () => void;
  /** The pre-buy door: hands the merchant off to the payment provider. Admin-only server-side. */
  onPreBuy?: (creditMicros: number) => void;
  onSaveForLater?: () => void;
  busy?: boolean;
}

/**
 * The pre-run cost screen and, when a breach is predicted, the three doors of spec 01 §12.4.
 *
 * Three properties of this screen are the milestone's, not this component's:
 *
 * * **The number is the meter's number.** `forecast_display` is `charge_micros(tier, pages)` — the
 *   same call the meter makes once per published page. Nothing here multiplies a price by a count.
 * * **The doors appear only when a breach is actually predicted.** Three choices offered against a
 *   limit that is not going to break would be an invented problem, so `breach_predicted` gates the
 *   whole section rather than the copy softening.
 * * **The forecast is an upper bound and says so.** pdpd cannot know which pages it will leave
 *   alone until it reads them, so the headline is "at most" and the reason is stated rather than
 *   buried — a forecast that guessed a skip rate would be a number pdpd did not measure.
 */
function DoorCard({
  door,
  onStart,
  onPreBuy,
  onSaveForLater,
  busy,
}: {
  door: Door;
  onStart: () => void;
  onPreBuy?: (creditMicros: number) => void;
  onSaveForLater?: () => void;
  busy: boolean;
}) {
  const label = copy.DOOR_LABELS[door.kind] ?? door.kind;
  const act = () => {
    if (door.kind === "pre_buy" && onPreBuy && door.credit_needed_micros != null) {
      onPreBuy(door.credit_needed_micros);
    } else if (door.kind === "save_for_approval" && onSaveForLater) {
      onSaveForLater();
    } else if (door.kind === "run_to_cap") {
      onStart();
    }
  };
  return (
    <li className={door.available ? "door" : "door door-unavailable"}>
      <h4 className="door-label">{label}</h4>
      {/* The server's own headline: it carries the measured numbers, and re-writing it here would
          be a second place those numbers could be wrong. */}
      <p className="door-headline">{door.headline}</p>
      {door.available ? (
        <button type="button" className="btn btn-primary" onClick={act} disabled={busy}>
          {label}
        </button>
      ) : (
        <p className="door-unavailable-note">
          <strong>{copy.DOOR_UNAVAILABLE}</strong> {copy.DOOR_UNAVAILABLE_HELP}
        </p>
      )}
    </li>
  );
}

export function ForecastDoors({ forecast, onStart, onPreBuy, onSaveForLater, busy = false }: Props) {
  return (
    <section className="bulk-step" aria-labelledby="forecast-title">
      <h3 id="forecast-title">{copy.FORECAST_TITLE}</h3>

      <p className="forecast-headline">
        {copy.FORECAST_AT_MOST(forecast.forecast_display, forecast.billable_pages)}
      </p>
      <p className="bulk-help">{copy.FORECAST_UPPER_BOUND}</p>
      {forecast.evidence_page_excluded && (
        <p className="bulk-help">{copy.FORECAST_EVIDENCE_EXCLUDED}</p>
      )}
      {forecast.already_settled_pages > 0 && (
        <p className="bulk-help">{copy.FORECAST_ALREADY_DONE(forecast.already_settled_pages)}</p>
      )}

      {/* Spend against the limit, with the funded part named when there is one. Same sentence the
          Usage section shows, from the same measured fields — so the two screens cannot tell a
          merchant different stories about the same window (D-022). */}
      {!forecast.caps_removed && (
        <p className="forecast-limit">
          {copy.spendAgainstLimit({
            window: "daily",
            cap_micros: forecast.daily_cap_micros,
            cap_display: copy.formatMicros(forecast.daily_cap_micros),
            spent_micros: forecast.daily_spent_micros,
            spent_display: copy.formatMicros(forecast.daily_spent_micros),
            funded_micros: forecast.daily_funded_micros,
            funded_display: copy.formatMicros(forecast.daily_funded_micros),
            headroom_micros: 0,
          })}
        </p>
      )}

      {forecast.breach_predicted ? (
        <div className="forecast-breach">
          <h4>{copy.BREACH_TITLE}</h4>
          <p>{copy.BREACH_BODY(forecast.binding_cap, forecast.pages_before_cap)}</p>
          <h4 className="doors-title">{copy.DOORS_TITLE}</h4>
          <ul className="doors">
            {forecast.doors.map((door) => (
              <DoorCard
                key={door.kind}
                door={door}
                onStart={onStart}
                onPreBuy={onPreBuy}
                onSaveForLater={onSaveForLater}
                busy={busy}
              />
            ))}
          </ul>
        </div>
      ) : (
        <>
          <p className="forecast-fits" role="status">
            {copy.FORECAST_FITS}
          </p>
          <button type="button" className="btn btn-primary" onClick={onStart} disabled={busy}>
            {copy.RUN_START}
          </button>
        </>
      )}
    </section>
  );
}
