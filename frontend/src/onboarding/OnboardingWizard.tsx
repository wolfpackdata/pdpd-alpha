import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

import {
  connectRead,
  denyConnect,
  fetchAuthSession,
  fetchIngestion,
  fetchWizardState,
  startConnect,
  type ConnectionProof,
  type IngestionStatus,
  type Platform,
} from "../api/onboarding";
import { MappingStep } from "./MappingStep";
import "./OnboardingWizard.css";

type Step = "boot" | "welcome" | "platform" | "authorize" | "proof" | "mapping" | "done";

interface Props {
  /** Called when the wizard finishes — the parent re-checks stores and lands in the editor. */
  onComplete: () => void;
}

const PLATFORM_LABELS: Record<Platform, string> = {
  shopify: "Shopify",
  bigcommerce: "BigCommerce",
};

/** F2-honest proof copy — says which rung of the ladder produced it (spec 01 §1, summary 06). */
function proofHeadline(proof: ConnectionProof): string {
  if (!proof.available) return "We're connected — your catalog is coming in now.";
  switch (proof.kind) {
    case "revenue_best_seller":
      return "Here's a best seller to show you we're connected";
    case "units_best_seller":
      return "Here's a best seller by units to show you we're connected";
    default:
      return "We can see your catalog — here's one of your products";
  }
}

function proofDetail(proof: ConnectionProof): string {
  if (proof.kind === "revenue_best_seller" && proof.revenue) {
    return `Your #1 by revenue over the last 90 days — ${proof.revenue.amount} ${proof.revenue.currency_code}.`;
  }
  if (proof.kind === "units_best_seller" && proof.units != null) {
    return `Your top seller by units over the last 90 days — ${proof.units} sold.`;
  }
  if (proof.kind === "catalog_signal" && proof.catalog_count != null) {
    return `We can read your catalog (${proof.catalog_count} products indexed so far).`;
  }
  return "Your connection is live and read-only until your first publish.";
}

/**
 * The blocking onboarding wizard (spec 01 §1, design 04 §A). The app does nothing until an
 * authorized store connection exists. Steps: why-connect → pick platform → authorize (read) →
 * connection proof → field mapping → land in the editor. Resumable: a denied OAuth or a failed
 * identity check keeps the wizard open with the reason shown; ingestion progress is polled from
 * unit 3's status endpoint.
 */
export function OnboardingWizard({ onComplete }: Props) {
  const [step, setStep] = useState<Step>("boot");
  const [csrfToken, setCsrfToken] = useState<string>("");
  const [platform, setPlatform] = useState<Platform>("shopify");
  const [email, setEmail] = useState("");
  const [shopDomain, setShopDomain] = useState("");
  const [storeId, setStoreId] = useState<string | null>(null);
  const [proof, setProof] = useState<ConnectionProof | null>(null);
  const [ingestion, setIngestion] = useState<IngestionStatus | null>(null);
  const [reason, setReason] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  // --- bootstrap: fetch the CSRF token and resume any in-flight wizard --------------------
  useEffect(() => {
    let cancelled = false;
    (async () => {
      try {
        const session = await fetchAuthSession();
        if (cancelled) return;
        setCsrfToken(session.csrf_token);
      } catch {
        if (!cancelled) setError("Your session expired. Sign in again.");
        return;
      }
      try {
        const wiz = await fetchWizardState();
        if (cancelled) return;
        if (wiz.platform === "shopify" || wiz.platform === "bigcommerce") {
          setPlatform(wiz.platform);
        }
        if (wiz.shop_domain) setShopDomain(wiz.shop_domain);
        if (wiz.status === "connected" && wiz.store_id) {
          // Already connected on a prior visit — jump straight to mapping.
          setStoreId(wiz.store_id);
          setStep("mapping");
        } else if (wiz.status === "oauth_denied" || wiz.status === "identity_failed") {
          setReason(wiz.reason);
          setStep("authorize");
        } else {
          setStep("welcome");
        }
      } catch {
        if (!cancelled) setStep("welcome");
      }
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // --- ingestion polling while the proof step is up ---------------------------------------
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  useEffect(() => {
    if (step !== "proof" || !storeId) return;
    let cancelled = false;
    async function poll() {
      try {
        const status = await fetchIngestion(storeId as string);
        if (cancelled) return;
        setIngestion(status);
        if (status.state === "succeeded" || status.state === "failed") {
          if (pollRef.current) clearInterval(pollRef.current);
        }
      } catch {
        /* transient — keep polling */
      }
    }
    void poll();
    pollRef.current = setInterval(poll, 1200);
    return () => {
      cancelled = true;
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [step, storeId]);

  const goPlatform = useCallback(() => {
    setError(null);
    setStep("platform");
  }, []);

  async function choosePlatform() {
    setError(null);
    setBusy(true);
    try {
      await startConnect(csrfToken, platform, shopDomain || undefined);
      setStep("authorize");
    } catch {
      // start is best-effort; proceed to authorize regardless (the wizard is resumable).
      setStep("authorize");
    } finally {
      setBusy(false);
    }
  }

  async function authorize() {
    setError(null);
    setReason(null);
    setBusy(true);
    try {
      const result = await connectRead(csrfToken, {
        platform,
        consentingEmail: email.trim(),
        shopDomain: shopDomain || undefined,
      });
      if (result.ok) {
        setStoreId(result.connection.store_id);
        setProof(result.connection.proof);
        setStep("proof");
      } else {
        setReason(result.detail);
      }
    } finally {
      setBusy(false);
    }
  }

  async function simulateDenied() {
    setBusy(true);
    try {
      const wiz = await denyConnect(csrfToken, platform, undefined, shopDomain || undefined);
      setReason(wiz.reason);
    } catch {
      setReason("Authorization was denied. Your progress is saved — try again.");
    } finally {
      setBusy(false);
    }
  }

  // --- render ------------------------------------------------------------------------------
  if (step === "boot") {
    return (
      <WizardFrame stepIndex={0}>
        <p className="wizard-loading">Getting set up…</p>
      </WizardFrame>
    );
  }

  return (
    <WizardFrame stepIndex={STEP_INDEX[step]}>
      {step === "welcome" && (
        <section>
          <h2 className="wizard-title">Connect your store to get started</h2>
          <p className="wizard-lead">
            pdpd works on product pages from a store you can prove is yours — so we ask you to
            connect it first.
          </p>
          <ul className="wizard-points">
            <li>
              <strong>We only work on stores you can prove are yours.</strong> Connecting is how
              you prove it.
            </li>
            <li>
              <strong>Read-only until your first publish.</strong> We never change your live store
              until you tell us to.
            </li>
            <li>
              <strong>Reporting access powers the ROI.</strong> SKU-level trends and the return on
              every change you publish — data is power.
            </li>
          </ul>
          <p className="wizard-note">You can start on the free plan — we recommend it.</p>
          <div className="wizard-actions">
            <button type="button" className="btn btn-primary" onClick={goPlatform}>
              Get started
            </button>
          </div>
        </section>
      )}

      {step === "platform" && (
        <section>
          <h2 className="wizard-title">Which platform is your store on?</h2>
          <div className="platform-choices" role="radiogroup" aria-label="Store platform">
            {(["shopify", "bigcommerce"] as Platform[]).map((p) => (
              <button
                key={p}
                type="button"
                role="radio"
                aria-checked={platform === p}
                className={`platform-choice${platform === p ? " is-selected" : ""}`}
                onClick={() => setPlatform(p)}
              >
                <span className="platform-name">{PLATFORM_LABELS[p]}</span>
                {p === "shopify" && <span className="platform-tag">Recommended</span>}
              </button>
            ))}
          </div>
          <div className="field">
            <label htmlFor="shop-domain">Store domain (optional)</label>
            <input
              id="shop-domain"
              className="input"
              type="text"
              placeholder="your-store.myshopify.com"
              value={shopDomain}
              onChange={(e) => setShopDomain(e.target.value)}
            />
          </div>
          {error && (
            <p className="wizard-error" role="alert">
              {error}
            </p>
          )}
          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy}
              onClick={choosePlatform}
            >
              Continue
            </button>
          </div>
        </section>
      )}

      {step === "authorize" && (
        <section>
          <h2 className="wizard-title">Authorize {PLATFORM_LABELS[platform]} (read access)</h2>
          <p className="wizard-lead">
            Sign in as the store owner. pdpd checks the sign-in is an email associated with the
            store account, then reads your catalog — read-only, until your first publish.
          </p>
          <div className="field">
            <label htmlFor="consent-email">Store account email</label>
            <input
              id="consent-email"
              className="input"
              type="email"
              autoComplete="email"
              placeholder="owner@your-store.com"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
            />
          </div>
          {reason && (
            <p className="wizard-error" role="alert">
              {reason}
            </p>
          )}
          <div className="wizard-actions">
            <button
              type="button"
              className="btn btn-primary"
              disabled={busy || !email.trim()}
              onClick={authorize}
            >
              Authorize read access
            </button>
            <button
              type="button"
              className="btn btn-ghost"
              disabled={busy}
              onClick={simulateDenied}
            >
              Authorization was denied
            </button>
          </div>
        </section>
      )}

      {step === "proof" && proof && (
        <section>
          <h2 className="wizard-title">{proofHeadline(proof)}</h2>
          {proof.product_title && (
            <div className="proof-card">
              <span className="proof-product">{proof.product_title}</span>
              {proof.sku && <span className="proof-sku">SKU {proof.sku}</span>}
            </div>
          )}
          <p className="wizard-lead">{proofDetail(proof)}</p>

          <div className="ingest-status">
            <h3 className="ingest-title">Learning your store</h3>
            <p className="ingest-line">
              {ingestion?.state === "succeeded"
                ? `Indexed ${ingestion.items_upserted} products — ready.`
                : ingestion && ingestion.state !== "none"
                  ? `Reading your catalog… ${ingestion.items_upserted} products so far.`
                  : "Starting to read your catalog…"}
            </p>
            <p className="wizard-note">You can start as soon as the first pages are in.</p>
          </div>

          <div className="wizard-actions">
            <button type="button" className="btn btn-primary" onClick={() => setStep("mapping")}>
              Continue
            </button>
          </div>
        </section>
      )}

      {step === "mapping" && storeId && (
        <section>
          <h2 className="wizard-title">Map your store's fields</h2>
          <MappingStep
            storeId={storeId}
            csrfToken={csrfToken}
            onFinish={() => setStep("done")}
          />
        </section>
      )}

      {step === "done" && (
        <section>
          <h2 className="wizard-title">You're all set</h2>
          <p className="wizard-lead">
            Your store is connected and your fields are mapped. Paste any product's URL from your
            site to start working on it.
          </p>
          <div className="wizard-actions">
            <button type="button" className="btn btn-primary" onClick={onComplete}>
              Go to the editor
            </button>
          </div>
        </section>
      )}
    </WizardFrame>
  );
}

const STEP_INDEX: Record<Step, number> = {
  boot: 0,
  welcome: 0,
  platform: 1,
  authorize: 2,
  proof: 3,
  mapping: 4,
  done: 5,
};

const STEP_TITLES = ["Welcome", "Platform", "Authorize", "Proof", "Mapping", "Done"];

function WizardFrame({ stepIndex, children }: { stepIndex: number; children: ReactNode }) {
  return (
    <div className="onboarding-wizard">
      <div className="wizard-panel panel">
        <ol className="wizard-steps" aria-label="Onboarding steps">
          {STEP_TITLES.map((title, i) => (
            <li
              key={title}
              className={`wizard-step${i === stepIndex ? " is-current" : ""}${
                i < stepIndex ? " is-done" : ""
              }`}
              aria-current={i === stepIndex ? "step" : undefined}
            >
              {title}
            </li>
          ))}
        </ol>
        <div className="wizard-body">{children}</div>
      </div>
    </div>
  );
}
