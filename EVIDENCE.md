# Evidence: Usage Metering & Billing Engine

**Last checked:** 2 January 2027, at the end of Phase 2 (core billing logic).

Each section is one requirement from the capstone brief, with its proof. Only results that were really seen are listed here. [BUILDLOG.md](BUILDLOG.md) tells the story of the work and says who did what.

## Summary

| Requirement | Status |
|---|---|
| One usage event per request, even under retries | Proven |
| Proof that double counting cannot happen | Proven |
| Usage is checked against the plan, and requests over the limit are rejected | Proven |
| 429 and 402, with a message that explains why | Proven. The failed payment was set by hand, because Stripe is not connected yet |
| Monthly usage adds up to a cost for each tenant | Proven |
| Cached input, reasoning and output tokens are priced correctly | Proven |
| Prices are fixed in the config, with proof of correct totals | Proven |
| Subscription checkout in Stripe test mode | Not started (Phase 3) |
| Webhooks: signatures, duplicates and plan updates | Not started (Phase 3) |
| Four tables, with each tenant's data kept separate | Proven |
| README, diagram, setup steps and the other required files | Not finished (Phase 4) |

**Phase 2 gate:** "the same request sent twice creates one event; boundary returns 429/402". Both parts are proven below.

## How the proofs were made

**Automated tests.** They use a real PostgreSQL 17 database, which is created for each run and then deleted:

```bash
.venv/bin/python -m pytest
```

```text
97 passed, 1 warning
```

The warning is about a library that the test client uses, not about this project.

**Real server.** The app was started with `uvicorn app.main:app` on a temporary database, which was built by the migrations and filled by `scripts/seed.py`. A script then sent it real HTTP requests. The replies below are copied from that run. API keys are not shown.

## Metering

### One usage event per request, even under retries

On the real server, the same request was sent twice with the same key:

```text
POST /generate   Idempotency-Key: order-1   {"scenario": "standard"}
200 {"calls":1,"total_tokens":1350,"cost_nano_dollars":1900000}

POST /generate   Idempotency-Key: order-1   {"scenario": "standard"}
200 {"calls":1,"total_tokens":1350,"cost_nano_dollars":1900000}

GET /usage
200 {"plan":"Pro","calls":{"used":1,"limit":50000},"tokens":{"used":1350,"limit":5000000},"cost_nano_dollars":1900000}
```

The database held **1** row for that key. The same key with different contents was refused:

```text
POST /generate   Idempotency-Key: order-1   {"scenario": "large"}
422 {"detail":"This Idempotency-Key was already used for a different request"}
```

### Double counting cannot happen

The tests also cover the harder cases: two copies at the same moment, a connection that breaks while saving, and a retry after an unknown result.

```text
tests/test_schema.py::test_same_tenant_cannot_use_a_key_twice PASSED
tests/test_generate_api.py::test_retry_gets_the_same_reply_and_is_not_charged_again PASSED
tests/test_concurrency.py::test_same_request_sent_twice_together_is_charged_once PASSED
tests/test_commit_failures.py::test_event_that_was_saved_gets_its_original_reply PASSED
tests/test_commit_failures.py::test_check_that_cannot_finish_gets_504_and_a_retry_is_safe PASSED
```

## Quotas

### Requests over the limit are rejected

**The rule:** a request is allowed if `used + requested <= limit`. So call 1,000 is allowed on Free, and call 1,001 is refused.

On the real server, a Free customer really made 1,000 calls:

```text
GET /usage                                       after 999 calls
200 {"plan":"Free","calls":{"used":999,"limit":1000},"tokens":{"used":19980,"limit":100000},"cost_nano_dollars":1048950000}

POST /generate   Idempotency-Key: call-1000      {"scenario": "small"}
200 {"calls":1,"total_tokens":20,"cost_nano_dollars":1050000}

POST /generate   Idempotency-Key: call-1001      {"scenario": "small"}
429 {"detail":"Monthly limit reached on the Free plan. Used: 1000 of 1000 calls and 20000 of 100000 tokens. This request needs 1 call and 20 tokens."}
Retry-After: 2554591

GET /usage
200 {"plan":"Free","calls":{"used":1000,"limit":1000},"tokens":{"used":20000,"limit":100000},"cost_nano_dollars":1050000000}
```

The refused call was not counted. `Retry-After` is the number of seconds until the next month starts.

Ten requests sent at the same moment cannot share the last call either. Without the lock, all ten were allowed and the total became 1,009:

```text
tests/test_concurrency.py::test_ten_requests_for_the_last_call_allow_exactly_one PASSED
tests/test_quota.py::test_call_1000_is_allowed PASSED
tests/test_quota.py::test_call_1001_is_blocked PASSED
tests/test_quota.py::test_reaching_the_token_limit_exactly_is_allowed PASSED
tests/test_quota.py::test_one_token_over_the_limit_is_blocked PASSED
```

### Correct status codes, with a reason

**429** means that the month's limit is used up, as shown above. The token limit works in the same way. After 10 `large` requests, this customer had used exactly 100,000 tokens:

```text
POST /generate   {"scenario": "small"}
429 {"detail":"Monthly limit reached on the Free plan. Used: 10 of 1000 calls and 100000 of 100000 tokens. This request needs 1 call and 20 tokens."}
```

**402** means that the subscription payment has failed. Stripe is not connected yet, so the status was set to `past_due` by hand:

```text
POST /generate   {"scenario": "small"}
402 {"detail":"Your last payment failed. Please pay to continue."}
```

```text
tests/test_generate_api.py::test_free_plan_allows_call_1000_and_refuses_call_1001 PASSED
tests/test_generate_api.py::test_token_limit_gets_429_while_calls_are_left PASSED
tests/test_generate_api.py::test_429_says_how_many_seconds_until_next_month PASSED
tests/test_generate_api.py::test_failed_payment_gets_402_even_when_the_limit_is_used_up PASSED
```

## Cost calculation

Money is stored in whole nano-dollars, never in decimals. 1 dollar is 1,000,000,000 nano-dollars.

### Prices

They are fixed in [app/config.py](app/config.py):

| What | Nano-dollars each |
|---|---:|
| API call | 1,000,000 |
| Input token | 1,000 |
| Cached input token | 100 |
| Output token | 4,000 |
| Reasoning token | 4,000, the same as output |

### Token rules and correct totals

| Scenario | Call | Input | Cached input | Output | Reasoning | Total |
|---|---:|---:|---:|---:|---:|---:|
| `small` | 1,000,000 | 10 × 1,000 | 0 | 10 × 4,000 | 0 | **1,050,000** |
| `standard` | 1,000,000 | 200 × 1,000 | 1,000 × 100 | 100 × 4,000 | 50 × 4,000 | **1,900,000** |
| `large` | 1,000,000 | 4,000 × 1,000 | 3,000 × 100 | 2,000 × 4,000 | 1,000 × 4,000 | **17,300,000** |

The expected totals in the tests are written by hand, not calculated from the same prices:

```text
tests/test_pricing.py::test_one_call_of_each_scenario_costs_the_approved_amount[small-1050000] PASSED
tests/test_pricing.py::test_one_call_of_each_scenario_costs_the_approved_amount[standard-1900000] PASSED
tests/test_pricing.py::test_one_call_of_each_scenario_costs_the_approved_amount[large-17300000] PASSED
tests/test_pricing.py::test_three_units_of_one_category_use_only_its_own_price[calls-3000000] PASSED
tests/test_pricing.py::test_three_units_of_one_category_use_only_its_own_price[input_tokens-3000] PASSED
tests/test_pricing.py::test_three_units_of_one_category_use_only_its_own_price[cached_input_tokens-300] PASSED
tests/test_pricing.py::test_three_units_of_one_category_use_only_its_own_price[output_tokens-12000] PASSED
tests/test_pricing.py::test_three_units_of_one_category_use_only_its_own_price[reasoning_tokens-12000] PASSED
tests/test_pricing.py::test_hand_calculated_example PASSED
```

### Monthly usage adds up to a cost for each tenant

On the real server, one customer made one `standard`, one `small` and one `large` request. 1,900,000 + 1,050,000 + 17,300,000 = **20,250,000**, and `GET /usage` agrees:

```text
GET /usage
200 {"plan":"Pro","calls":{"used":3,"limit":50000},"tokens":{"used":11370,"limit":5000000},"cost_nano_dollars":20250000}
```

```text
tests/test_usage_api.py::test_adds_up_this_months_requests PASSED
tests/test_usage.py::test_adds_up_only_this_tenant_and_this_month PASSED
tests/test_usage.py::test_every_event_on_the_edge_is_in_exactly_one_month PASSED
```

## Data model

`tenants`, `plans`, `subscriptions` and `usage_events` are created by the [first migration](migrations/versions/0001_create_core_tables.py).

**Separate tenants:** on the real server, two customers used the same key, `order-1`. Each got their own event, and each sees only their own usage:

```text
GET /usage   (Acme)
200 {"plan":"Free","calls":{"used":1,"limit":1000},"tokens":{"used":20,"limit":100000},"cost_nano_dollars":1050000}

GET /usage   (Globex)
200 {"plan":"Pro","calls":{"used":1,"limit":50000},"tokens":{"used":1350,"limit":5000000},"cost_nano_dollars":1900000}
```

```text
tests/test_schema.py::test_two_tenants_can_use_the_same_key PASSED
tests/test_auth.py::test_each_key_finds_its_own_tenant PASSED
tests/test_auth.py::test_stolen_hash_does_not_work_as_a_key PASSED
tests/test_usage_api.py::test_last_month_and_other_customers_are_not_included PASSED
```

## Invalid input

The brief asks for "bad input → clean 4xx, never a 500". On the real server, 20 kinds of bad input were sent, and every reply was a 400, 401 or 422. Nothing was charged. Some examples:

```text
POST /generate   no API key
401 {"detail":"API key missing"}

POST /generate   {"scenario": "huge"}
422 {"detail":[{"type":"literal_error","loc":["body","scenario"],"msg":"Input should be 'small', 'standard' or 'large'"}]}

POST /generate   {"scenario": "small", "input_tokens": 1}
422 {"detail":[{"type":"extra_forbidden","loc":["body","input_tokens"],"msg":"Extra inputs are not permitted"}]}

POST /generate   {"scenario": NaN}
422 {"detail":[{"type":"literal_error","loc":["body","scenario"],"msg":"Input should be 'small', 'standard' or 'large'"}]}
```

The last one got a 500 when it was first tried. [BUILDLOG.md](BUILDLOG.md) explains the cause and the fix.

```text
tests/test_generate_api.py::test_input_that_cannot_be_repeated_gets_a_clean_422[not a number] PASSED
tests/test_generate_api.py::test_input_that_cannot_be_repeated_gets_a_clean_422[broken character] PASSED
tests/test_generate_api.py::test_input_that_cannot_be_repeated_gets_a_clean_422[broken field name] PASSED
```

## Failures and recovery

This is not a separate box in the brief. It shows that the proofs above also hold when something breaks:

```text
tests/test_time_limits.py::test_waiting_too_long_for_the_lock_gets_503 PASSED
tests/test_time_limits.py::test_stuck_request_is_ended_and_the_lock_is_released PASSED
tests/test_time_limits.py::test_request_that_gets_stuck_gets_503 PASSED
tests/test_commit_failures.py::test_event_that_was_not_saved_gets_503 PASSED
tests/test_commit_failures.py::test_check_waits_until_the_first_transaction_ends PASSED
```

## Known limits

- **Broken JSON with a wrong API key** gets 422 and not 401, because the JSON is read first.
- **The whole app was not tested during a real network cut.** The connection settings were checked with PostgreSQL's own client.
- **Not built yet:** everything for Stripe, the background worker, `README.md` and `capstone.yaml`.
