# 0006 — Azure is the cloud; Claude runs on Azure AI Foundry

| | |
|---|---|
| **Status** | **accepted** |
| **Date** | 2026-07-15 (ruled) · recorded 2026-07-16 |
| **Deciders** | Ry |
| **Source** | [summary 01, R7 Q30](../pre-planning/summaries/01-vision-and-core-concept.md#round-7--2026-07-15--the-editing-loop-the-free-tier-hand-off-explicit-field-mapping-version-control-and-the-retention-answer) |

## Context

pdpd needs a cloud for its production deployment and for hosted model inference. The choice
was explicitly *not* pre-decided by the CCA-F certification (R1 established that CCA-F is
Anthropic's *Claude Certified Architect – Foundations* and constrains no part of the stack).
It was an open v1.0.0 architecture call, brought to Ry with the tech-stack work as promised
in Q30.

The relevant forces: pdpd is Claude-powered end to end (the editing agent, the judges'
escalation tier, the catalog-dimensions agent), so first-class access to Anthropic models
from the chosen cloud matters; Ry's operational context and account situation weigh in; and
the app itself is a Python + Postgres system with no exotic infrastructure demands, so all
three major clouds could technically host it — the decision is about model access, friction,
and preference, not capability.

## Decision

**Azure is pdpd's cloud.** Claude runs on **Azure AI Foundry**; where a needed model version
lags Foundry's availability, the fallback is the **Anthropic API called from Azure-hosted
compute**. Ry confirmed Azure directly (R7, 2026-07-15): AWS is ruled out, and Google
carried red tape.

Deployment-shape consequences are specced in
[`spec/02-technical-architecture.md`](../spec/02-technical-architecture.md) (managed Postgres,
container hosting, Key Vault for platform credentials). The full stack must also run
**locally, self-contained**, beside the Azure deployment — the test-instance seam
([`spec/07`](../spec/07-test-instance.md), summary 06 C1) — so no Azure-only service may sit
on a code path that cannot be substituted locally.

## Alternatives considered

| Option | Why not |
|---|---|
| AWS | Ruled out by Ry (R7). Bedrock carries Claude, but no countervailing pull existed. |
| Google Cloud | *"Carried red tape"* (R7) — account/operational friction outweighed Vertex AI's Claude access. |
| No cloud — local/self-hosted only | The local run remains a requirement (test instance, single-tenant option), but production needs managed Postgres, backup, and uptime that a dev box shouldn't carry. |

## Consequences

**What this buys us.** One vendor for compute, managed Postgres, storage, and Claude
inference; a single billing and IAM story; the Foundry fallback rule means a lagging model
version never blocks a release.

**What it costs us.** Foundry's Claude availability can trail the Anthropic API — hence the
explicit fallback path, which means two inference clients to maintain behind one interface.

**What it makes harder to change later.** Little, *provided* the local-run requirement is
honored: an app that runs self-contained on a laptop is an app that can move clouds. The
things that would actually bind us — proprietary queues, serverless-only designs,
Azure-specific data services — are all avoided by the Postgres-only ruling (summary 06 C3)
and the test-instance seam.

## Revisit when

Foundry's model lag becomes chronic rather than occasional (the fallback stops being an
exception); Azure pricing or reliability materially shifts; or a multi-tenant SaaS build-out
(post-v1.0.0) re-opens the deployment architecture anyway.
