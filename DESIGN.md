# Design: Usage Metering & Billing Engine

**Status:** design approved, implementation in progress. Only the parts recorded as done in [BUILDLOG.md](BUILDLOG.md) exist so far. For a one-page summary, see [DESIGN_OVERVIEW.md](DESIGN_OVERVIEW.md).

## Problem

A SaaS company must know how much each customer has used, what that usage costs, and whether the customer has reached their plan's limit. This service answers all three, and stays correct when requests are retried, arrive together, or are faked.

**Stack:** Python, FastAPI, PostgreSQL 17 or later (Docker Compose), SQLAlchemy with Alembic migrations, Stripe test mode, pytest.

## System architecture

The API and the background worker are separate processes that share one PostgreSQL database. The webhook endpoint saves a verified event **before** it replies 200; the worker applies the event later.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#64748B", "textColor": "#1F2937", "edgeLabelBackground": "#F1F5F9"}, "flowchart": {"subGraphTitleMargin": {"top": 6, "bottom": 22}}}}%%
flowchart TB
    client["SaaS client"]:::ext

    subgraph api["API process (FastAPI)"]
        auth["HTTP layer<br/>API key authentication<br/>and request validation"]:::http
        hook["HTTP layer<br/>POST /webhooks/stripe"]:::http
        verify["Verify Stripe signature<br/>against the raw body"]:::pay
        meter["Business logic<br/>metering, quotas, pricing"]:::logic
        rules["Business logic<br/>checkout rules"]:::logic
    end

    subgraph stripe["Stripe (test mode)"]
        checkout["Stripe Checkout<br/>payment page"]:::pay
        sender["Stripe webhooks"]:::pay
    end

    subgraph db["PostgreSQL"]
        usage[("usage_events")]:::db
        tenants[("tenants")]:::db
        plans[("plans")]:::db
        subs[("subscriptions")]:::db
        queue[("stripe_events<br/>queue table")]:::db
    end

    subgraph proc["Worker process (separate)"]
        worker["Background worker<br/>claim, process, retry"]:::logic
    end

    client -->|"POST /generate<br/>GET /usage<br/>POST /checkout"| auth
    auth --> meter
    auth --> rules
    meter --> usage
    meter --> tenants
    meter --> plans
    meter --> subs
    rules --> subs
    rules -->|"create or reuse page"| checkout
    client -->|"pays"| checkout
    checkout --> sender
    sender -->|"signed event"| hook
    hook --> verify
    verify -->|"1. save as pending"| queue
    hook -.->|"2. reply 200 once saved"| sender
    queue -->|"claim event"| worker
    worker -->|"update plan or status"| subs

    classDef ext fill:#F3F4F6,stroke:#6B7280,color:#1F2937
    classDef http fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef logic fill:#EDE9FE,stroke:#7C3AED,color:#4C1D95
    classDef db fill:#CCFBF1,stroke:#0D9488,color:#134E4A
    classDef pay fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef bad fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    style api fill:#F8FAFC,stroke:#2563EB,color:#1E3A8A
    style stripe fill:#FFFBF5,stroke:#EA580C,color:#7C2D12
    style db fill:#F5FFFD,stroke:#0D9488,color:#134E4A
    style proc fill:#FBFAFF,stroke:#7C3AED,color:#4C1D95
```

**Colours in all diagrams:** blue is HTTP, purple is business logic, teal is the database, orange is Stripe, green is success, red is a rejection or failure, and grey is an external or supporting part.

## Data model

```mermaid
%%{init: {"theme": "base", "themeVariables": {"primaryColor": "#CCFBF1", "primaryTextColor": "#134E4A", "primaryBorderColor": "#0D9488", "lineColor": "#64748B", "textColor": "#1F2937", "edgeLabelBackground": "#F1F5F9", "tertiaryColor": "#F0FDFA", "attributeBackgroundColorOdd": "#FFFFFF", "attributeBackgroundColorEven": "#F0FDFA"}}}%%
erDiagram
    tenants ||--|| subscriptions : "has one current"
    plans ||--o{ subscriptions : "is used by"
    tenants ||--o{ usage_events : "records"

    tenants {
        key id PK
        text name
        text api_key_hash UK
    }
    plans {
        key id PK
        text name UK
        number call_limit
        number token_limit
    }
    subscriptions {
        key id PK
        key tenant_id FK, UK "one row per tenant"
        key plan_id FK
        text status "active or past_due"
        text stripe_customer_id
        text stripe_subscription_id
        text stripe_checkout_session_id
    }
    usage_events {
        key id PK
        key tenant_id FK "unique with idempotency_key"
        text idempotency_key "unique with tenant_id"
        text request_hash
        number calls
        number input_tokens
        number cached_input_tokens
        number output_tokens
        number reasoning_tokens
        number cost_nano_dollars
        time created_at
    }
    stripe_events {
        text event_id UK
        text type
        text payload
        text status "pending, processing, processed, failed"
        number attempts
        time next_attempt_at
        time claimed_until
        time created_at
    }
```

The words `key`, `text`, `number` and `time` only describe the kind of value; the final PostgreSQL types are chosen with the migrations. `stripe_events` has no line to another table because how an event is linked to a tenant is still an open question.

- One tenant has one current subscription, and each subscription belongs to one tenant.
- Each subscription is for one plan. Many subscriptions, and so many tenants, can use the same plan.
- One tenant has many usage events, and each event belongs to one tenant.

| Table | Columns | Key rules |
|---|---|---|
| `plans` | id, name, call_limit, token_limit | name is unique |
| `tenants` | id, name, api_key_hash | api_key_hash is unique; the real key is never stored |
| `subscriptions` | id, tenant_id, plan_id, status, stripe_customer_id, stripe_subscription_id, stripe_checkout_session_id | tenant_id is unique (one subscription each, including Free); status is `active` or `past_due` |
| `usage_events` | id, tenant_id, idempotency_key, request_hash, calls, input_tokens, cached_input_tokens, output_tokens, reasoning_tokens, cost_nano_dollars, created_at | **UNIQUE (tenant_id, idempotency_key)**; amounts cannot be negative; index on (tenant_id, created_at) |
| `stripe_events` | event_id, type, payload, status, attempts, next_attempt_at, claimed_until, created_at | event_id is unique; status is `pending`, `processing`, `processed` or `failed` |

**Tenant isolation:** the API key decides who the tenant is. A tenant ID in a request body is never trusted, and every query on customer data filters by `tenant_id`.

**One current subscription per tenant:** a plan change updates the tenant's single row, so there is only ever one answer to "which limit applies?". The trade-off is that no plan history is kept, and a second Stripe subscription could not be tracked. The checkout rules below are there to prevent one.

## Plans, quotas and prices

| Plan | API calls / month | AI tokens / month | Source |
|---|---|---|---|
| Free | 1,000 | 100,000 | Set by the capstone brief |
| Pro | 50,000 | 5,000,000 | Approved design decision |

- **Boundary:** allow if `used + requested <= limit`, for calls **and** tokens. On Free, a tenant that makes only `small` requests succeeds on call 1,000 and is rejected on call 1,001.
- **Tokens used** is the total billable token count, defined below.
- **Month:** calendar month in UTC. Upgrading raises the limit but does not reset usage.

**Token categories:** the four categories are mutually exclusive, so every token is counted and priced exactly once.

| Category | Contains only | Excluded from |
|---|---|---|
| `input_tokens` | Ordinary, non-cached input tokens | |
| `cached_input_tokens` | Cached input tokens | `input_tokens` |
| `output_tokens` | Ordinary, non-reasoning output tokens | |
| `reasoning_tokens` | Reasoning tokens | `output_tokens` |

The total billable token count is the sum of these four non-overlapping categories. Some providers report totals that include cached or reasoning tokens, and those must be separated first. For example, 1,200 total input tokens including 1,000 cached, and 150 total output tokens including 50 reasoning, become 200 input, 1,000 cached input, 100 output and 50 reasoning tokens: 1,350 in total.

**Approved prices.** The brief sets the pricing rules but not the prices. These constants will be pinned in config, and the examples below use them.

| Item | API call | Input token | Cached input token | Output token | Reasoning token |
|---|---|---|---|---|---|
| Price (nano-dollars) | 1,000,000 | 1,000 | 100 | 4,000 | 4,000 (same as output) |

Money is stored as whole nano-dollars ($1 = 1,000,000,000), never as floats. Cost is the value of metered usage and excludes Pro's subscription fee.

### Simulated usage

No AI model is called. The customer chooses a scenario by name, and the **server** looks up its fixed token counts in config. Customers never supply billable amounts.

| Scenario | Input | Cached input | Output | Reasoning | Total tokens | Cost with one call (nano-dollars) |
|---|---|---|---|---|---|---|
| `small` | 10 | 0 | 10 | 0 | 20 | 1,050,000 |
| `standard` | 200 | 1,000 | 100 | 50 | 1,350 | 1,900,000 |
| `large` | 4,000 | 3,000 | 2,000 | 1,000 | 10,000 | 17,300,000 |

The scenarios let each limit be reached separately. On Free, 1,000 `small` requests reach the call limit with only 20,000 tokens used, and 10 `large` requests reach exactly 100,000 tokens with only 10 calls used.

## API

| Endpoint | Purpose | Error replies |
|---|---|---|
| `POST /generate` | Dummy billable action: 1 call plus the scenario's tokens | 401, 402, 422, 429, 503, 504 |
| `GET /usage` | This month's `used`, `limit` and cost | 401 |
| `POST /checkout` | Returns a Stripe Checkout link for Pro | 401, 409 |
| `POST /webhooks/stripe` | Receives signed Stripe events | 400 |

`POST /generate` and `GET /usage` are built in Phase 2, and the two Stripe-related endpoints in Phase 3.

Customer endpoints need an `X-API-Key` header. `POST /generate` also needs `Idempotency-Key`. Every error explains its reason; 429 and 503 also send `Retry-After`.

**429 or 402:** a used-up quota returns 429, and a failed subscription payment returns 402. The brief describes 402 as "upgrade/payment required", so using it only for payment problems is this design's interpretation.

```text
POST /generate                         200 OK
X-API-Key: <tenant's key>              {
Idempotency-Key: abc                     "calls": 1,
                                         "total_tokens": 1350,
{ "scenario": "standard" }               "cost_nano_dollars": 1900000
                                       }
```

An unknown scenario or any extra field, such as `input_tokens`, gets **422**. After that one request, `GET /usage` on Free returns:

```json
{
  "plan": "Free",
  "calls":  { "used": 1, "limit": 1000 },
  "tokens": { "used": 1350, "limit": 100000 },
  "cost_nano_dollars": 1900000
}
```

**Checkout rules:** if the tenant is already on Pro, or has paid and is waiting for confirmation, return **409**. If the tenant's payment page is still open, return the same page; Stripe lets each page be paid only once.

## Metering and idempotency

`POST /generate` runs in this order. Steps 3 to 7 are one database transaction.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#64748B", "textColor": "#1F2937", "edgeLabelBackground": "#F1F5F9"}, "flowchart": {"subGraphTitleMargin": {"top": 6, "bottom": 22}}}}%%
flowchart TB
    req["POST /generate"]:::ext --> auth{"1. API key valid?"}:::http
    auth -->|"no"| r401["401"]:::bad
    auth -->|"yes"| valid{"2. Request valid?"}:::http
    valid -->|"no"| r422a["422<br/>invalid request"]:::bad
    valid -->|"yes"| lock

    subgraph tx["One database transaction"]
        lock["3. Lock the tenant row,<br/>then read the clock once"]:::db
        lock --> seen{"4. Key already used<br/>by this tenant?"}:::logic
        seen -->|"yes"| same{"Same contents?"}:::logic
        seen -->|"no"| paid{"5. Subscription<br/>past_due?"}:::logic
        paid -->|"no"| quota{"6. Within call and<br/>token limits?"}:::logic
        quota -->|"yes"| cost["7. Calculate the cost<br/>from pinned prices"]:::logic
        cost --> save["Save one usage event<br/>and commit"]:::db
    end

    same -->|"yes"| orig["200<br/>original reply,<br/>no new event"]:::ok
    same -->|"no"| r422b["422<br/>key conflict"]:::bad
    paid -->|"yes"| r402["402"]:::bad
    quota -->|"no"| r429["429"]:::bad
    save --> done["200<br/>new reply"]:::ok

    classDef ext fill:#F3F4F6,stroke:#6B7280,color:#1F2937
    classDef http fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef logic fill:#EDE9FE,stroke:#7C3AED,color:#4C1D95
    classDef db fill:#CCFBF1,stroke:#0D9488,color:#134E4A
    classDef pay fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef bad fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    style tx fill:#F5FFFD,stroke:#0D9488,color:#134E4A
```

Every red box ends the request **without** saving a usage event. A rejection inside the transaction also ends it, which releases the lock.

1. API key missing or wrong: **401**.
2. Request missing something or invalid: **422**.
3. Lock this tenant's row in `tenants`, then read the clock once. That one time chooses the month to count and is saved as `created_at`.
4. Key already used by this tenant? Same contents: return the original reply, add nothing. Different contents: **422**.
5. Subscription is `past_due`: **402**.
6. Over either limit: **429**.
7. Calculate the cost from the pinned prices, save one usage event, commit (which releases the lock), reply **200**.

A rejected request saves no event, so the same key can be tried again later. The retry check comes before the limit check, so a retry of the 1,000th call still gets its original reply.

**How the lock prevents overuse:** the lock is `SELECT ... FOR UPDATE`. A second request for the same tenant waits until the first commits; other tenants do not wait. The plan, status and usage are read only **after** the lock is held. Under PostgreSQL's default `READ COMMITTED` level, each query sees everything committed before it started, so the second request counts the first one's event. Counting before locking would use an out-of-date total. All code that saves usage must follow this path.

### Time limits and recovery

The diagram above shows the normal flow. A request could also hang while holding its tenant's lock, so PostgreSQL applies two time limits to the metering transaction only (steps 3 to 7):

| PostgreSQL setting | What it limits | When it expires |
|---|---|---|
| `lock_timeout` | Each wait for a lock | Only the waiting statement fails. The session stays open, and the transaction keeps any locks it already holds until the API sends `ROLLBACK` |
| `transaction_timeout` | The whole transaction | PostgreSQL terminates the session. Ending the session undoes the transaction and releases its locks, so the API sends nothing and discards the connection |

`lock_timeout` is **2 seconds** and `transaction_timeout` is **5 seconds**. `lock_timeout` must be the shorter one, because waiting for the lock is part of the transaction.

**Other PostgreSQL timeouts:** if `transaction_timeout` is shorter than or equal to `statement_timeout` or `idle_in_transaction_session_timeout`, PostgreSQL ignores that other, longer timeout. If the other one is shorter, it still applies and can expire first: `statement_timeout` fails only the statement, so the API must send `ROLLBACK`, and `idle_in_transaction_session_timeout` terminates the session. Both are off by default but can be set for a server, database or user, so the final configuration must check the values that apply to the metering session.

**PostgreSQL owns the timer.** A timer in the API would stop only the waiting, and the database could still commit after the customer had been told that the request failed. The reply depends on whether `COMMIT` may already have been sent.

**Failure before `COMMIT` is sent:** nothing can be saved, because PostgreSQL commits only when it is told to. The API makes sure that it never sends `COMMIT` for this attempt, then replies 503:

- After `lock_timeout`, it sends `ROLLBACK` and waits for confirmation first. If `ROLLBACK` fails, it discards the connection.
- After `transaction_timeout` or a lost connection, the session has ended or can no longer be used. PostgreSQL may finish the rollback and release the lock slightly after the API notices. A retry that arrives in between waits for the lock.

**Connection or session failure once `COMMIT` may have been sent:** the API cannot assume either result, whatever caused the failure, so it never replies 503 straight away. It uses this reconciliation flow instead: it opens a new connection, starts a new transaction with the same two limits, locks the tenant's row and looks up the idempotency key. The original transaction holds that lock until it ends, so once the new transaction has the lock, the answer is final.

| What is known | Reply |
|---|---|
| The attempt failed before `COMMIT` was sent, including through a time limit | **503**: nothing was saved |
| `COMMIT` was sent, and PostgreSQL replied with an error while the session stayed open | **503**: nothing was saved |
| Reconciliation finds the original event | **200**: the original reply |
| Reconciliation holds the lock and does not find the key | **503**: nothing was saved |
| Reconciliation cannot be completed | **504**: the result is unknown |

So 503 always means that this attempt saved nothing, and 504 is the only reply that means "unknown".

If reconciliation finds the key saved with different contents, another request has used it, and step 4 applies: **422**.

**Silent network failure:** the network between the API and PostgreSQL can fail without either side being told. PostgreSQL's time limits run on the database server, so they can still end the transaction there, but they do not necessarily tell the API that the connection has failed. The API could then wait for a reply much longer than intended.

So every connection, including the one used by reconciliation, has its own settings:

| Setting | What it covers | The API gives up after |
|---|---|---|
| `connect_timeout` | Opening a connection | 3 seconds |
| TCP keepalive: 5 seconds of quiet, then 3 questions, 2 seconds apart | Waiting quietly for an answer | About 11 seconds |
| `tcp_user_timeout` | A message that was sent and never confirmed, such as `COMMIT`. Keepalives do not cover this. Linux only; macOS ignores it | About 11 seconds |

They detect a failed connection; they do not show whether a transaction was committed. The rules above still decide the reply: if `COMMIT` may have been sent, the API uses reconciliation and never assumes that the transaction failed.

**Retries:** after a 503 or 504, the customer must retry with the **same** idempotency key. If the event was saved, the retry gets the original reply. If not, it is processed as a new request, so it can still get 402 or 429. A new key could charge the customer twice.

## Stripe sync and background job

Only a verified Stripe event can change a plan; the payment success page changes nothing.

**Receiving an event** (`POST /webhooks/stripe`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"lineColor": "#64748B", "textColor": "#1F2937", "edgeLabelBackground": "#F1F5F9"}, "flowchart": {"subGraphTitleMargin": {"top": 6, "bottom": 22}}}}%%
flowchart LR
    send["Stripe sends<br/>an event"]:::pay --> hook["POST<br/>/webhooks/stripe"]:::http
    hook --> sig{"Signature valid<br/>for the raw body?"}:::pay
    sig -->|"no"| r400["400<br/>nothing changes"]:::bad
    sig -->|"yes"| insert["Insert as pending,<br/>ON CONFLICT<br/>DO NOTHING"]:::db
    insert --> added{"Row<br/>inserted?"}:::logic
    added -->|"yes"| save["Commit the<br/>pending event"]:::db
    save --> ack["200<br/>acknowledged"]:::ok
    added -->|"no, event ID<br/>already exists"| ignore["200<br/>duplicate,<br/>nothing added"]:::ok

    classDef ext fill:#F3F4F6,stroke:#6B7280,color:#1F2937
    classDef http fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef logic fill:#EDE9FE,stroke:#7C3AED,color:#4C1D95
    classDef db fill:#CCFBF1,stroke:#0D9488,color:#134E4A
    classDef pay fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef bad fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
```

1. Verify the `Stripe-Signature` header against the **raw request body**, before parsing the JSON. Parsing and rewriting it can change spacing, which breaks a genuine signature. Missing or wrong: **400**, nothing changes.
2. Insert the event as `pending` with one atomic statement: `INSERT ... ON CONFLICT (event_id) DO NOTHING`. There is no separate check beforehand.
3. One row inserted: the event is new. Commit, and only then reply **200**.
4. No row inserted: the event ID already exists. Add nothing to the queue and reply **200**. A duplicate delivery is normal, so it never causes a uniqueness error or a 500.

**Two identical deliveries at the same moment:** checking first and inserting second would leave a gap in which both requests find nothing. Here, the unique `event_id` lets only one insert succeed, and the other waits for the first transaction to finish. If the first commits, the second inserts nothing and replies 200, knowing the event is already saved. If the first is undone, the second inserts the event itself.

**Processing an event** (background worker, a separate process)

```mermaid
%%{init: {"layout": "dagre", "theme": "base", "themeVariables": {"lineColor": "#64748B", "textColor": "#1F2937", "edgeLabelBackground": "#F1F5F9"}, "flowchart": {"diagramPadding": 80, "subGraphTitleMargin": {"top": 6, "bottom": 22}}}}%%
flowchart TB
    loop["Worker loop"]:::ext --> out{"1. Any processing event<br/>with 5 attempts and<br/>an expired claim?"}:::logic
    out -->|"yes"| close["Close-out transaction<br/>write ERROR alert,<br/>mark failed, commit"]:::bad
    close --> find
    out -->|"no"| find{"2. Any eligible event<br/>with fewer than<br/>5 attempts?"}:::logic
    find -->|"no"| loop
    find -->|"yes"| claim

    subgraph t1["Claim transaction"]
        claim["Set processing,<br/>add 1 to attempts,<br/>set claimed_until,<br/>commit"]:::db
    end

    claim --> check

    subgraph t2["Processing transaction"]
        check{"3. Lock the event.<br/>Claim still valid?"}:::logic
        check -->|"yes"| work["Lock the tenant,<br/>update the subscription"]:::logic
        work --> commit["Mark processed and<br/>commit both together"]:::db
    end

    check -->|"no"| stop["Stop,<br/>change nothing"]:::ext
    commit --> done["processed"]:::ok
    work -.->|"normal failure or<br/>transaction timeout:<br/>work undone"| mine

    subgraph t3["Failure transaction"]
        mine{"Lock the event.<br/>Claim still valid?"}:::logic
        mine -->|"yes"| fifth{"Attempt 5?"}:::logic
        fifth -->|"no"| retry["Set pending, due in<br/>10 s, 30 s, 2 min<br/>or 10 min"]:::db
        fifth -->|"yes"| dead["Write ERROR alert,<br/>mark failed"]:::bad
    end

    mine -->|"no"| stop
    claim -.->|"crash after claiming"| wait
    work -.->|"crash or watchdog:<br/>work undone"| wait
    wait["Event stays processing<br/>until claimed_until passes"]:::bad
    wait -.->|"5 attempts"| out
    wait -.->|"fewer than 5"| find

    classDef ext fill:#F3F4F6,stroke:#6B7280,color:#1F2937
    classDef http fill:#DBEAFE,stroke:#2563EB,color:#1E3A8A
    classDef logic fill:#EDE9FE,stroke:#7C3AED,color:#4C1D95
    classDef db fill:#CCFBF1,stroke:#0D9488,color:#134E4A
    classDef pay fill:#FFEDD5,stroke:#EA580C,color:#7C2D12
    classDef ok fill:#DCFCE7,stroke:#16A34A,color:#14532D
    classDef bad fill:#FEE2E2,stroke:#DC2626,color:#7F1D1D
    style t1 fill:#F5FFFD,stroke:#0D9488,color:#134E4A
    style t2 fill:#F5FFFD,stroke:#0D9488,color:#134E4A
    style t3 fill:#FFF9F9,stroke:#DC2626,color:#7F1D1D
```

An eligible event is `pending` and due, or `processing` with an expired claim. Dotted arrows are failures and recovery. Recovery needs a running worker: Docker Compose restarts a worker that has exited, but it does not detect one that is completely frozen.

Claiming and processing are **separate transactions**, so an attempt is saved before the work starts and a crash cannot erase it.

**Valid claim:** a worker's claim is valid only while the event is `processing`, `attempts` still equals the number from its own claim, and `claimed_until` is later than the database's `clock_timestamp()`. (`now()` is not used, because it stays fixed for a whole transaction and would miss time spent waiting for a lock.)

The worker repeats steps 1 to 3:

1. **Close out exhausted events.** Find a `processing` event with 5 attempts and an expired claim, using `FOR UPDATE SKIP LOCKED`. Write the `ERROR` alert, mark it `failed`, and commit. The claim query below never selects these events, so this step is what stops them staying in `processing` forever.
2. **Claim.** Pick one event with fewer than 5 attempts that is either `pending` and due, or `processing` with an expired claim, using `FOR UPDATE SKIP LOCKED`. Set it to `processing`, add 1 to `attempts`, set `claimed_until` to 2 minutes from now, and commit.
3. **Process.** In a new transaction, lock the event row and check that the claim is valid. If not, stop and change nothing. Otherwise lock the tenant, update the subscription, mark the event `processed`, and commit. Holding the event's row lock prevents any other worker from claiming it, even if the claim expires during this step.

| If step 3... | What happens |
|---|---|
| fails normally on attempts 1 to 4 | Undo it. In a new transaction, lock the event and check that the claim is valid, then set it to `pending`, due in 10 seconds, 30 seconds, 2 minutes or 10 minutes |
| fails normally on attempt 5 | Undo it. In a new transaction, lock the event and check that the claim is valid, then write the `ERROR` alert and mark it `failed` |
| crashes, or finds that its claim has expired | Uncommitted work is undone and the event stays `processing`. Once the claim has expired, step 2 retries it, or step 1 closes it after attempt 5 |
| finds that another worker has taken over | This worker changes nothing. The other worker decides the outcome |

**Alerts:** When a running worker closes an event as failed, it attempts to write an alert at least once. Duplicate ERROR log lines are possible if the worker crashes between writing the alert and committing the failed status. Actual alert availability depends on worker recovery and log retention.

An alert is an `ERROR` log line with the event ID and attempt count, so repeated lines with the same event ID mean one failed event. It is written before `failed` is committed, because the opposite order could lose the alert completely.

Failed events are kept and are not retried automatically.

**Hung workers:** a hung worker has not crashed, so two limits apply, where transaction timeout < worker timeout < claim length.

- **Transaction timeout** (PostgreSQL's `transaction_timeout`, new in version 17): PostgreSQL ends the worker's connection, undoes the transaction and releases its locks. If the worker is still responsive, it reconnects and treats this as a normal failure.
- **Worker timeout:** a watchdog inside the worker ends the whole process if one event takes too long. The event is recovered once its claim expires.

**Worker supervision:** three different mechanisms are involved, and this project includes only the first two.

| Mechanism | What it handles | What it cannot do |
|---|---|---|
| Internal watchdog | Work that takes too long, while the process can still run code: it ends the process | Act when the whole process is frozen, because the watchdog is frozen too |
| Docker Compose restart policy | A worker process that has **exited**, through a crash or the watchdog: it starts the container again | Detect a process that is frozen but still running. A health check can mark the container unhealthy, but Compose does not restart it for that reason |
| External supervisor (not included) | Would detect an unresponsive worker from outside and restart it | |

No external call, such as to Stripe, is made while a transaction is open.

**What this does and does not guarantee**

- An event may be *attempted* more than once, but its database changes are applied at most once, because they commit together with `processed`.
- That covers our database only. A transaction cannot undo a log line or a call to Stripe, which is why alerts can repeat.
- Recovery needs a running worker. If none runs, events wait safely, but nothing is retried and no alert is raised. If the only worker is completely frozen, the transaction timeout still releases its locks, but recovery waits for a manual restart or a second worker.

| Event | Action |
|---|---|
| `checkout.session.completed` | Move to Pro and save the Stripe IDs |
| `customer.subscription.updated` | Update status, only if its subscription ID matches the saved one |
| `customer.subscription.deleted` | Return to Free, only if its subscription ID matches the saved one |

## Layers

```text
HTTP    routes, validation, status codes
Logic   metering, quotas, pricing, subscription changes   <- background worker
Data    database models and queries                       -> PostgreSQL
```

## Secrets and configuration

- Stripe's API key, the webhook signing secret and the database password come only from environment variables. Locally they are kept in `.env`, which Git ignores, and they are never logged.
- `.env.example` will list every variable with a safe placeholder value.
- Prices, plan limits and scenario token counts are not secret. Prices and scenarios are pinned in config, and plan limits are stored in `plans`.

## Non-goal

**No overage billing.** Usage beyond a limit is blocked, not charged.

## To decide in Phase 2

**Decided on 1 January 2027:** for `POST /generate`, `lock_timeout` is 2 seconds and `transaction_timeout` is 5 seconds. They were chosen after measuring on a laptop: with 15 requests at once for a customer with 45,000 events, the longest lock wait was 74 ms and the slowest transaction 107 ms. `statement_timeout` and `idle_in_transaction_session_timeout` are off in the project database, so they cannot expire first. A different server must be measured and checked again.

**Decided on 1 January 2027:** the connection settings for a silent network failure, listed in "Time limits and recovery". They were checked by cutting the network between two Linux containers, with PostgreSQL's own client. The whole API has not been tested during a real network cut.

## To decide in Phase 3

- Stripe can deliver events out of order. How do we stop an old event overwriting newer information?
- How does each Stripe subscription status map to our `active` and `past_due`?
- How is a Stripe event linked to the right tenant?
- How do we handle two upgrade requests at the same moment, before either payment page is saved?
- What are the exact transaction and worker timeout values? They must stay below the 2-minute claim.
- How does a person safely retry a `failed` event after fixing the cause?
