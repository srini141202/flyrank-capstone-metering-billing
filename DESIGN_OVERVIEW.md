# Design Overview: Usage Metering & Billing Engine

**Status:** design approved, implementation in progress. Details, diagrams and open questions are in [DESIGN.md](DESIGN.md).

## Problem

A SaaS company needs to know how much each customer has used, what it costs, and whether they have reached their plan's limit. The answers must stay correct when requests are retried or arrive together, and when a payment message is repeated or forged.

## Data model

| Table | Purpose |
|---|---|
| `plans` | Monthly call and token limits for Free and Pro |
| `tenants` | Customers, identified by a hashed API key |
| `subscriptions` | Each tenant's one current plan and payment status |
| `usage_events` | One row per billable request, with its tokens and cost |
| `stripe_events` | Verified Stripe events waiting for the background worker |

Free allows 1,000 calls and 100,000 tokens a month (set by the brief). Pro allows 50,000 calls and 5,000,000 tokens (an approved design decision). Money is stored as whole nano-dollars.

## API

| Endpoint | Purpose |
|---|---|
| `POST /generate` | The one billable action. The customer picks `small`, `standard` or `large`, and the server sets the simulated token counts |
| `GET /usage` | This month's usage, limits and cost |
| `POST /checkout` | A Stripe Checkout link for Pro (test mode) |
| `POST /webhooks/stripe` | Signed Stripe events, the only way a plan changes |

- **Idempotency:** `UNIQUE (tenant_id, idempotency_key)` allows one usage event per key. A retry gets the original reply; the same key with different contents gets 422.
- **Quota:** a request is allowed if `used + requested <= limit`. The tenant's row is locked before counting, so simultaneous requests cannot share the last call. A used-up quota returns 429, and a payment problem returns 402.

## Layers

```text
HTTP    routes, validation, status codes
Logic   metering, quotas, pricing, subscription changes   <- background worker
Data    database models and queries                       -> PostgreSQL
```

The background worker runs separately from the API and processes verified Stripe events asynchronously.

## Non-goal

**No overage billing.** Usage beyond a limit is blocked, not charged.
