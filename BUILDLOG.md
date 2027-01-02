# Build Log

A record of development progress, technical decisions, AI assistance, corrections and verification for the Usage Metering & Billing Engine.

**AI disclosure:** this project is developed with Claude Code. In Phase 1:

- **Claude Code** drafted and revised all the documents, including this log and the diagrams. It proposed most of the technical decisions, explained the concepts and set the exercises.
- **I** worked through the exercises with its guidance, reviewed the documents, asked for corrections and approved the changes.

Phase 2 records who wrote each part separately.

## Phase 1: Design

**Dates:** 28–30 December 2026

**Status:** design drafted and reviewed, not implemented. The first commit is in a public GitHub repository

### Progress

| Work | Status |
|---|---|
| Review the capstone brief and available development tools (by Claude Code) | Done |
| Draft `DESIGN.md`, `.gitignore` and this log (by Claude Code) | Done |
| Apply design review changes to `DESIGN.md` (approved by me, written by Claude Code) | Done |
| Add diagrams to `DESIGN.md` and a one-page `DESIGN_OVERVIEW.md` (approved by me, written by Claude Code) | Done |
| Initialise the local Git repository | Done |
| Verify `.gitignore` | Done |
| Make the first local commit | Done |
| Create the public GitHub repository and make the initial push | Done |
| Approve Pro's limits and all prices (suggested by Claude Code, approved by me on 29 December 2026) | Done |
| Add the `small` scenario and place `GET /usage` in Phase 2 (suggested by Claude Code, approved by me on 29 December 2026) | Done |
| Approve the time limit and recovery design for `POST /generate` (proposed by Claude Code, approved by me on 29 December 2026) | Done |
| Choose the exact time limits, after measuring normal requests | Done in Phase 2, Stage 8 |
| Application implementation: code, migrations, tests and Stripe integration | Started in Phase 2, below |

### Technical decisions

These are design decisions. None had been implemented in Phase 1.

| Decision | Reason |
|---|---|
| Shared tables with a `tenant_id`; the tenant is identified by a hashed API key | Simple to operate, and intended to stop customers acting as another tenant |
| One usage event per request, with `UNIQUE (tenant_id, idempotency_key)` | Lets the database reject a retry that would be counted twice |
| Reject a reused key when the request contents differ | Avoids guessing which request the customer meant |
| Lock per tenant while checking quota and saving usage | Intended to stop simultaneous requests from exceeding a limit |
| Allow when `used + requested <= limit`, for both calls and tokens | Gives an exact, testable boundary |
| 429 for an exhausted quota; 402 for a payment problem | Tells the customer which action will fix the problem |
| Pro allows 50,000 calls and 5,000,000 tokens a month | The brief sets only Free's limits. Pro is 50 times larger, so upgrading makes a clear difference |
| Prices in nano-dollars: 1,000,000 per API call, 1,000 per input token, 100 per cached input token, and 4,000 per output or reasoning token | The brief sets pricing rules but no prices. Cached input is cheaper, reasoning costs the same as output, and the sums are easy to check by hand |
| Three scenarios: `small` (20 tokens), `standard` (1,350) and `large` (10,000) | Each Free limit can be reached separately: calls with `small`, tokens with `large` |
| Build `GET /usage` in Phase 2, alongside `POST /generate` | Quota checks need the same monthly totals, and Phase 3 uses it to show Pro's limits |
| PostgreSQL's `lock_timeout` and a longer `transaction_timeout` on the metering transaction only | Intended to stop a hung request from holding its tenant's lock. A timer in the API could report a failure that the database then commits |
| 503 means nothing was saved; 504 means the result is unknown. A connection lost during `COMMIT` is checked on a new connection, under the tenant's lock | Intended to avoid telling a customer that a request failed when it was saved. Retrying with the same key prevents a double charge |
| Money stored as whole nano-dollars | Token prices are far below one cent, and floats are not exact |
| Only signed Stripe events can change a plan | Visiting a success page does not prove payment |
| Background worker using a PostgreSQL table as its queue | Intended to meet the background job requirement without extra infrastructure |
| PostgreSQL 17 or later | The worker design relies on `transaction_timeout`, which version 16 does not have |

### AI assistance

- **Design:** Claude Code proposed the table structure and the decisions above. It also suggested Pro's limits and all prices. I approved both on 29 December 2026, without changes. Free's limits come from the capstone brief. It also proposed a five-second limit for `POST /generate`. I did not approve it and asked for a fuller design first. I approved the revised approach on 29 December 2026, with the exact limits left open.
- **Documentation:** Claude Code wrote `DESIGN.md`, `DESIGN_OVERVIEW.md`, `.gitignore` and this log.
- **Learning support:** Claude Code explained the concepts, set exercises and reviewed my answers.
- **Implementation and debugging:** none in Phase 1, as no application code existed.

### Concepts and exercises covered

I worked through guided exercises on:

- Relationships between tenants, plans, subscriptions and usage events
- Idempotency keys and their scope within a tenant
- Quota boundaries, request validation and status codes
- Integer money and pricing across the four token types
- Webhook signatures and duplicate events
- Race conditions and per-tenant locking
- Month boundaries in UTC
- Worker crashes and retries, using the worker design as it was before the corrections below

### Design omissions and corrections

| Type | Issue | Resolution |
|---|---|---|
| AI error | Claude Code's example request let the customer supply the token counts used for billing, so a customer could under-report usage | Design changed: the customer picks a named scenario and the server sets the counts |
| Omission | The initial design did not store each usage event's cost, so a later price change could alter the reply to a retry | Added `cost_nano_dollars` to the `usage_events` design |
| Omission | A design review found missing detail on the API contract, one-subscription model, row locking, background worker and raw-body signature checks | Added to `DESIGN.md` |
| Omission | The worker design saved an attempt only after an ordinary failure, so an event that repeatedly crashed the worker could be retried forever | Attempts are saved when an event is claimed, and claims expire |
| AI error | Claude Code's first version of that fix said events would be marked `failed` after a fifth crash, but no step could find them. I identified this in review | Added a separate step that closes out exhausted events |
| Omission | The worker design did not check claim expiry before processing, or limit how long a hung worker could hold locks | Added one definition of a valid claim, plus transaction and worker timeouts. This requires PostgreSQL 17 or later |
| Clarification | The worker design did not state plainly that alerts can repeat, or separate the internal watchdog, Docker Compose's restart policy and an external supervisor | The design now says that a running worker attempts each alert at least once, and that seeing it depends on worker recovery and log retention. A completely frozen worker is a documented limitation, as no external supervisor is included |
| Omission | Checking for an event ID before inserting it could allow simultaneous duplicate webhook deliveries to pass the check | The receiving flow was corrected using an atomic `INSERT ... ON CONFLICT (event_id) DO NOTHING` operation |
| AI error | Claude Code's two original scenarios used so many tokens that a Free tenant would always reach the token limit first, so the 1,000-call limit could not be reached through the API. Claude Code found this while preparing the Phase 2 plan | Added the `small` scenario. `standard` and `large` are unchanged |

### Verification

- **Checked:** Claude Code recalculated two pricing exercises with a short inline Python command. The totals matched: 900,000 nano-dollars of token cost for one request, and 5,700,000 for a month of three such requests including call charges. This checked the arithmetic only, not application code.
- **Checked:** Claude Code ran a pattern search for Stripe keys and email addresses in the first versions of `DESIGN.md`, `.gitignore` and this log, and repeated it on 29 December 2026 for the current versions and `DESIGN_OVERVIEW.md`. It found none. A pattern search can miss unusual formats.
- **Checked:** Claude Code tested `.gitignore` with `git check-ignore` and a dry-run `git add`. Git ignores `.env`, `.env.local` and the capstone PDF, and does not ignore `.env.example`. The `.env` names were tested as paths only; no such files or real secrets existed.
- **Checked:** Claude Code listed the settings of the PostgreSQL 16 and 17 Docker images. `transaction_timeout` exists in 17 and not in 16. Its behaviour was not tested.
- **Checked:** Claude Code rendered the five `DESIGN.md` diagrams with Mermaid 11 in a browser, in light and dark mode, without syntax errors.
- **Checked:** Claude Code viewed all five diagrams on GitHub after the initial push. All five displayed, but GitHub's automatic layout placed step 3 of the worker diagram above steps 1 and 2. Two layout settings were added so that it starts at step 1; its steps, arrows and wording are unchanged. The corrected diagram was checked in GitHub's preview before being committed.
- **Checked:** Claude Code recalculated the cost of all three scenarios, and the calls each allows on Free, with a short inline Python script. This checked the documents' arithmetic only, not application code.
- **Checked:** Claude Code read PostgreSQL 17's documentation and source code on timeouts while researching the time limit design. Nothing was run, so the timeout and recovery behaviour is untested.
- **Not tested in Phase 1:** any system behaviour. There was no application code and there were no automated tests, so the design's guarantees were unproven.

## Phase 2: Core billing logic

**Status:** done. The project setup, cost calculation, first four database tables, API key check, usage recording, monthly totals and limit check are done, and `POST /generate` and `GET /usage` use them. Automated tests cover simultaneous requests, the time limits and a connection that breaks during `COMMIT`. The proofs are in [EVIDENCE.md](EVIDENCE.md)

### Stage 0: Project setup

**Date:** 30 December 2026

| Work | Who | Status |
|---|---|---|
| Create the virtual environment and install the eight approved packages | Claude Code | Done |
| `requirements.txt`, `compose.yaml`, `.env.example`, `pytest.ini` | Claude Code | Done |
| `app/config.py` and its test, `tests/test_config.py` | Claude Code | Done |
| Run the automated test | Claude Code, then me | Done |
| Stop and restart the database to check that it works for me | Me | Done |
| Answer three questions on virtual environments, stored data and missing passwords | Me, reviewed by Claude Code | Done |

**Verification**

- **Tested:** one automated test passes. It checks that the database password reaches the connection address and is hidden when the settings are printed.
- **Checked:** Claude Code connected to PostgreSQL 17.12 using the project's settings, before and after a restart, and found no tables.
- **Checked:** loading the settings without a user, password or database name fails and names the missing values.
- **Checked:** Git ignores `.env` and `.venv`, and the real password is in no file that Git can see.
- **Not yet tested:** any billing behaviour.

### Stage 1: Cost calculation

**Date:** 30 December 2026

| Work | Who | Status |
|---|---|---|
| Exercise on layers, pure functions and cost calculation, including one cost worked out by hand | Me, reviewed by Claude Code | Done |
| Approved prices and scenarios in `app/config.py` | Claude Code | Done |
| 11 tests in `tests/test_pricing.py` | Claude Code | Done |
| Name, inputs and description of `calculate_cost` in `app/logic/pricing.py` | Claude Code | Done |
| The calculation inside `calculate_cost` | Me, with hints from Claude Code | Done |

**What I learned**

- My first version worked out the five costs but did not return a total, so the function gave back `None` and 11 tests failed. I added the `return` line and used clearer variable names, as Claude Code suggested.
- I needed more practice on side effects, on why a test should control its inputs, and on why expected values should not be calculated from the code's own prices.

**Verification**

- **Tested:** all 12 automated tests pass. They cover the three approved scenario totals, each category on its own, my hand-calculated example (3,300,000 nano-dollars), no usage, and a whole-number result.
- **Checked:** before I wrote the calculation, Claude Code ran the tests against one correct version and six deliberate mistakes in a temporary copy, since deleted. The correct version passed and every mistake was caught.
- **Not yet tested:** saving usage, retries, quotas and any endpoint, because none exists yet.

### Stage 2: Database models and migration

**Date:** 30 December 2026

| Work | Who | Status |
|---|---|---|
| Exercises on keys, database rules and migrations | Me, reviewed by Claude Code | Done |
| `app/data/database.py` and the `Tenant`, `Subscription` and `UsageEvent` models | Claude Code | Done |
| The `Plan` model in `app/data/models.py` | Me, with hints from Claude Code | Done |
| Alembic setup and the first migration, which also adds the Free and Pro plans | Claude Code, then read together | Done |
| Separate test database in `tests/conftest.py`, and 11 of the 12 test cases in `tests/test_schema.py` | Claude Code | Done |
| `test_second_plan_called_free_is_refused` | Me, with hints from Claude Code | Done |
| Run all the tests | Claude Code and me | Done |

**What I learned**

- In my first `Plan` model I used `Index()` instead of `Identity()`, and left out the rule that plan names must be unique. I also typed `= None` for the limits, because Claude Code's instructions were unclear. I fixed all three.
- My first test passed but proved nothing. It prepared the second Free plan but never sent it to PostgreSQL. Adding the `assert_refused` line fixed it.
- I needed more practice on choosing the right database rule, and on which table each foreign key points to.

**Verification**

- **Tested:** all 24 automated tests pass. The 12 new ones show that PostgreSQL refuses a repeated key for one tenant, negative amounts, a subscription for a missing tenant, an unknown status and a second Free plan. They also show that two tenants can use the same key, and that the approved plan limits are saved.
- **Checked:** Claude Code ran the migration on the empty project database, undid it and ran it again. Alembic then found no differences from the models.
- **Checked:** in temporary copies, since deleted, Claude Code broke the migration in six ways. Each time, only the matching test failed.
- **Not yet tested:** saving usage through the application, retries, quotas, simultaneous requests and any endpoint, because none of that code exists yet.

### Stage 3: API keys and tenant authentication

**Date:** 30 December 2026

| Work | Who | Status |
|---|---|---|
| Exercises on API keys, hashing, 401 replies and how FastAPI reads a header | Me, reviewed by Claude Code | Done |
| Choose SHA-256, as Claude Code suggested, and the `X-API-Key` header instead of the suggested `Authorization: Bearer` | Me | Approved |
| `generate_api_key` and 5 tests in `tests/test_api_keys.py` | Claude Code | Done |
| `hash_api_key` in `app/logic/api_keys.py` | Me, with hints and a fill-in-the-blanks outline from Claude Code | Done |
| Tenant lookup, 401 check and first version of the app (`app/data/queries.py`, `app/api/auth.py`, `app/main.py`) | Claude Code | Done |
| 4 tests in `tests/test_auth.py` | Claude Code | Done |
| `scripts/seed.py`, which creates one practice customer on Free and one on Pro | Claude Code | Done |
| Run the seed script on the project database | Me | Done |

**What I learned**

- My first two versions of `hash_api_key` failed because I called names that do not exist in Python's `hashlib` module. The error messages and hints helped me find `sha256`.
- I first thought that hashing a key was not a pure function, and that a request with a wrong key could still be charged. Both were wrong: the same key always gives the same hash, and a refused request never reaches the route.

**Verification**

- **Tested:** all 33 automated tests pass. The 9 new ones cover key generation, a known SHA-256 example made with a separate tool, a missing key, an unknown key, two tenants with their own keys, and a stolen hash sent as a key.
- **Checked:** in a temporary copy, since deleted, Claude Code made five deliberate mistakes in the lookup and the 401 check. At least one test caught each of them.
- **Checked:** Claude Code tried the seed script in a temporary database, since deleted. A crash halfway saved nothing, each printed key found its own tenant, and a second run changed nothing. The script has no automated test.
- **Checked:** after I ran the script, the project database had two tenants, one on Free and one on Pro, with only hashes stored.
- **Not yet tested:** the check on a real endpoint, because none exists yet. The tests use a small practice route.
- **Known issue:** the tests show a warning that FastAPI's test client now prefers the `httpx2` package. They still pass, and I have not changed any packages.

### Stage 4: Usage recording and idempotency

**Date:** 30 December 2026

| Work | Who | Status |
|---|---|---|
| Exercises on retries, reused keys, the tenant lock and the order of the steps | Me, reviewed by Claude Code | Done |
| Name, inputs and description of `classify_request` in `app/logic/metering.py`, and its 3 tests | Claude Code | Done |
| The decision inside `classify_request`: new, retry or conflict | Me, with hints and a similar example from Claude Code | Done |
| Lock, search and save steps in `app/data/queries.py` | Claude Code | Done |
| `record_usage` in `app/data/usage.py`, which runs the steps in order. This file was not in the original plan. It keeps database code out of `metering.py` | Claude Code | Done |
| 4 database tests in `tests/test_metering.py` | Claude Code | Done |

**What I learned**

- My first `classify_request` had the right logic but returned `"Conflict"` instead of `"conflict"`. A test caught it, and I fixed it.
- I first described the lock being released only when a request finishes normally. A crash also releases it, because the transaction ends.
- I could not explain why the tests still passed without the lock. They send one request at a time, so nothing ever has to wait. I need to revise this before the concurrency tests.

**Verification**

- **Tested:** all 40 automated tests pass. The 7 new ones cover the three decisions, one complete saved event, a retry after a price rise that keeps the original cost, a reused key with another scenario, and the same key used by two tenants.
- **Checked:** in a temporary copy, since deleted, Claude Code made six deliberate mistakes. The tests caught five. They did not catch the sixth, removing the lock.
- **Checked:** Claude Code then tried the lock by hand with two database connections. A second request for the same tenant had to wait, and another tenant's request did not. This check is not an automated test.
- **Not yet tested automatically:** the lock and simultaneous requests. These tests are planned for the end of Phase 2.
- **Not yet built:** quota and payment checks, the time limits, and any endpoint that records usage.

**Correction to Stage 3:** the `X-API-Key` header was already in the approved `DESIGN.md`. Claude Code missed this when it suggested `Authorization: Bearer`, so my choice matched the design.

### Stage 5: Monthly usage

**Date:** 31 December 2026

| Work | Who | Status |
|---|---|---|
| Exercises on month edges, UTC, adding up events and empty totals | Me, reviewed by Claude Code | Done |
| Name, inputs and description of `month_bounds` in `app/logic/months.py`, and its 5 tests | Claude Code | Done |
| The calculation inside `month_bounds` | Me, with hints, a similar example and an outline from Claude Code | Done |
| `sum_usage` in `app/data/queries.py`, which adds up one tenant's calls, tokens and cost | Claude Code | Done |
| 3 database tests in `tests/test_usage.py` | Claude Code | Done |

**What I learned**

- My `month_bounds` was right on the fourth try. I first left out the months other than December, then put the month in the year's place, then typed 12 as the year. The test messages and hints helped me find each mistake.
- I first thought that `<= 23:59:59` would still count an event half a second later. It would not, and that event would be in neither month, so it would never be billed.
- I needed more practice on what a missing total causes. Adding a number to `None` is a `TypeError`, not a `ValueError`.

**Verification**

- **Tested:** all 48 automated tests pass. The 8 new ones cover an ordinary month, December, both edges of a month, a time given in India's time zone, totals for one tenant and one month, and a tenant with no usage.
- **Checked:** in temporary copies, since deleted, Claude Code tried seven wrong versions of `month_bounds` and ten mistakes in `sum_usage`. At least one test caught each of them.
- **Checked:** Claude Code ran my `month_bounds` on 6,264 moments from 2024 to 2028. Each one was in exactly one month.
- **Not yet tested:** the speed of adding up many events.
- **Not yet built:** quota checks and `GET /usage`, which will use these totals.

### Stage 6: Limit check

**Dates:** 31 December 2026 – 1 January 2027

| Work | Who | Status |
|---|---|---|
| Exercises on the limit rule, requests exactly at a limit, and 402 or 429 | Me, reviewed by Claude Code | Done |
| Name, inputs and description of `is_within_limits` in `app/logic/quota.py`, and one example test | Claude Code | Done |
| The rule inside `is_within_limits` | Me, with a similar example from Claude Code. Right on the first try | Done |
| 2 tests at the call limit in `tests/test_quota.py` | Me, after Claude Code showed me the finished pair | Done |
| 2 tests at the token limit in `tests/test_quota.py` | Me, with hints from Claude Code | Done |
| Spacing tidied in both files, without changing the code | Claude Code | Done |

**What I learned**

- My first four tests passed but proved nothing. Their numbers were far from the limits, and two tests named "blocked" expected "allowed".
- I had carried the totals from one test into the next, because I thought each test continued from the one before. Each test is separate and sets its own starting numbers.
- A test right next to the limit is the strongest. A total of 110,000 tokens is blocked even by a rule that wrongly allows one token too many. A total of 100,001 catches that mistake.
- I once ran the tests before saving my change, so they checked the old file.

**Verification**

- **Tested:** all 53 automated tests pass. The 5 new ones cover a request well inside both limits, calls 1,000 and 1,001, and totals of 100,000 and 100,001 tokens.
- **Checked:** in temporary copies, since deleted, Claude Code ran my tests against wrong versions of the rule. My first tests caught none of them. The finished tests catch all nine that were tried.
- **Not yet built:** reading the customer's plan and usage for this check, the payment check, and the 402 and 429 replies.
- **Not yet tested:** two requests competing for the last call. This test is planned for the end of Phase 2.

### Stage 7: `POST /generate` and `GET /usage`

**Date:** 1 January 2027

| Work | Who | Status |
|---|---|---|
| Exercises on endpoints, schemas, status codes, the order of the checks and transactions | Me, reviewed by Claude Code | Done |
| `GET /usage`, its reply schema and the search for a tenant's plan | Claude Code | Done |
| The two rules in the `GenerateRequest` schema in `app/api/schemas.py`, which accept only known scenarios and no extra fields | Me, with a similar example from Claude Code | Done |
| Payment and limit checks in `record_usage`, and the `POST /generate` route | Claude Code | Done |
| 5 tests in `tests/test_usage_api.py` and 21 in `tests/test_generate_api.py` | Claude Code | Done |
| Shared practice customers in `tests/conftest.py`, and a plan for the customers in `tests/test_metering.py` | Claude Code | Done |

**What I learned**

- I first named the schema's field `scenarios`, so it refused every correct request. The test messages showed me the extra letter.
- I did not see at first why a customer must not send token counts. The server decides them, so customers cannot lower their own bill.
- I need to revise why the retry check comes before the limit check. Otherwise, a customer whose 1,000th reply was lost would get 429 for a request that already worked.
- I mixed up 402 and 429. 402 is a payment problem, and 429 is a used-up limit.

**Decisions**

- An `Idempotency-Key` must have 1 to 255 characters. Claude Code added this rule while writing the route, because a very long key could cause a database error.
- If the body is broken JSON and the API key is also wrong, the reply is 422 and not 401, because FastAPI reads the body first. This differs slightly from the order in `DESIGN.md`. Nothing is saved.

**Verification**

- **Tested:** all 79 automated tests pass. The 26 new ones cover a new request, a retry, a reused key, invalid requests, missing and wrong API keys, both limits, a failed payment, `Retry-After`, and monthly usage for two tenants.
- **Checked:** in temporary copies, since deleted, Claude Code made ten deliberate mistakes in `GET /usage`. One was missed at first, so Claude Code improved the test. All ten are now caught.
- **Checked:** Claude Code made 15 deliberate changes to `POST /generate`. The tests caught 14, and the other did not change what the code does.
- **Not yet tested:** simultaneous requests, and the app running as a real server. The tests call it directly.
- **Not yet built:** the time limits, and the 503 and 504 replies.

### Stage 8, part 1: Simultaneous requests

**Date:** 1 January 2027

| Work | Who | Status |
|---|---|---|
| Exercises on race conditions, threads and what a race test can check | Me, reviewed by Claude Code | Done |
| Predict the result without the lock: 1,009 calls on a limit of 1,000 | Me | Done |
| 2 tests in `tests/test_concurrency.py`. One was planned for me to write, but I asked Claude Code to write both | Claude Code | Done |
| `tests/helpers.py`, with three steps moved from `tests/test_generate_api.py` so that both files can use them | Claude Code | Done |

**What I learned**

- I can now explain what I could not in Stage 4: tests that send one request at a time never make the lock wait, so they cannot show that it works.
- A race test cannot say which request wins. It checks the totals instead.
- A request sent twice at the same moment gets 200 both times. I first thought that the second might get 422, but that is only for different contents.

**Verification**

- **Tested:** all 81 automated tests pass, in 11 full runs in a row. The 2 new ones send ten requests at once for the last call, and the same request twice at once.
- **Checked:** Claude Code's first version of the ten-request test was weak. Without the lock, it failed in only 1 of 20 runs. A pause of 0.05 seconds between counting and saving, used only in these tests, fixed that.
- **Checked:** in a temporary copy, since deleted, Claude Code broke the lock in five ways, such as removing it or releasing it too early. Both tests failed in all 20 runs each time.
- **Checked:** without the lock, all ten requests were allowed and the total became 1,009. For the repeated request, the database's unique rule refused the second save, so there was no double charge, but that request failed with an error.
- **Not yet built:** the time limits, and the 503 and 504 replies.

### Stage 8, part 2: Time limits

**Date:** 1 January 2027

| Work | Who | Status |
|---|---|---|
| Exercises on the two time limits, 503, 504 and a connection that breaks during `COMMIT` | Me, reviewed by Claude Code | Done |
| Measure normal requests and suggest the two limits | Claude Code | Done |
| Approve 2 seconds for the lock and 5 seconds for the transaction | Me | Done |
| The time limits, the check after `COMMIT`, and the 503 and 504 replies | Claude Code | Done |
| 4 tests in `tests/test_time_limits.py` and 6 in `tests/test_commit_failures.py` | Claude Code | Done |
| Settings that notice a silent network failure | Claude Code | Done in part 3 |

**How the limits were chosen**

Claude Code timed requests in a temporary database, since deleted. The slowest case was 15 requests at once for a customer with 45,000 events. The longest wait for the lock was 74 ms, and the slowest transaction took 107 ms. The limits are much longer than that, because a real server can be slower than my laptop.

**What I learned**

- The lock limit must be the shorter one, because waiting for the lock is part of the transaction. I first answered that it should be longer.
- 503 is a promise that nothing was saved. I first thought it meant that the request was not received.
- If the connection breaks during `COMMIT`, we have to look before we answer: found is 200, not there is 503, and could not look is 504. I asked for a second explanation with a smaller example before this was clear.
- The check takes the lock first, so that it waits for the first transaction to end. I mixed this up with the lock's other job, which is to stop two requests from counting the same total.

**Verification**

- **Tested:** all 91 automated tests pass. The 10 new ones cover a wait that is too long, a request that gets stuck, and a connection that breaks before and after the event is saved. They also cover a check that cannot finish, a safe retry after a 504, and a check that waits for the first transaction.
- **Checked:** Claude Code made deliberate mistakes in temporary copies, such as removing a limit, or looking before taking the lock. The final tests caught all of them.
- **Checked:** Claude Code's first versions of some tests were weak. One missed a limit that stayed on after its transaction, and with some mistakes the tests waited forever and did not fail. Both problems are fixed.
- **Checked by hand, no permanent test:** the test database refused new connections after an event was saved. The reply was 504, and the retry got 200 with no second charge.
- **Not yet built:** settings for a silent network failure. Until then, the API could wait much longer than 5 seconds if the network fails without telling it.

### Stage 8, part 3: Silent network failure

**Date:** 1 January 2027

| Work | Who | Status |
|---|---|---|
| Exercises on connect timeouts, keepalives and silence before or during `COMMIT` | Me, reviewed by Claude Code | Done |
| Suggest the values. They come from reasoning, not from measuring | Claude Code | Done |
| Approve 3 seconds to connect, a keepalive of about 11 seconds, and 11 seconds for `tcp_user_timeout` | Me | Done |
| The connection settings, and 3 tests in `tests/test_database.py` | Claude Code | Done |

**What I learned**

- PostgreSQL's time limits free the lock, but if the network dies silently, our API may never hear about it.
- A dead connection is not the same as an unsaved event. I first answered that silence during `COMMIT` means 503. We have to look first.
- The keepalive's quiet time counts too: 5 seconds, plus 3 questions 2 seconds apart, is 11 seconds. I first answered 6.

**What the first suggestion missed**

Claude Code first suggested only a connect timeout and a keepalive, and said that they would also notice silence during `COMMIT`. A real network cut showed that this was wrong: a client that had just sent a message was still waiting when the check was stopped, after 50 seconds. Keepalives work only while the connection is quiet. Adding `tcp_user_timeout` fixed it.

**Verification**

- **Tested:** all 94 automated tests pass. The 3 new ones show that connecting gives up after about 3 seconds when a server never answers, that the keepalive values are switched on, and that every connection asks for the 11-second `tcp_user_timeout`.
- **Checked:** Claude Code made deliberate mistakes in temporary copies, such as leaving out a setting or writing 11 milliseconds by mistake. None of them passed the tests.
- **Checked by hand, no permanent test:** Claude Code cut the network between two temporary Linux containers, since deleted. With the final settings, PostgreSQL's own client gave up after about 11 seconds, both while waiting and after sending a message. With the default settings, a waiting client was still waiting after 50 seconds.
- **Not tested:** the whole API during a real network cut. macOS ignores `tcp_user_timeout`, so on my laptop the test shows only that we ask for it.

### Stage 8, part 4: Evidence and the final check

**Date:** 2 January 2027

| Work | Who | Status |
|---|---|---|
| Compare the brief with the code, and run the app as a real server for the first time | Claude Code | Done |
| `EVIDENCE.md` | Claude Code | Done |
| Fix a bug in the reply to invalid requests, in `app/api/errors.py`, with 3 test cases | Claude Code | Done |

**The bug**

Some strange input, such as `{"scenario": NaN}` or a broken Unicode character, got a 500. The brief asks for a clean 4xx. All 94 tests passed at that time, because none of them sent such input.

The request was refused correctly. But FastAPI's own error reply repeats the customer's input, and these values cannot be written in a reply, so the reply itself crashed. Our reply now says what is wrong and where, without repeating the input. Nothing was charged in either case.

**Verification**

- **Tested:** all 97 automated tests pass. The 3 new cases failed before the fix.
- **Checked on the real server, with a temporary database:** the same request sent twice saved 1 event. Call 1,000 on Free got 200, and call 1,001 got 429. The costs in `GET /usage` matched the prices. 20 kinds of bad input all got a 4xx. API keys and the database password did not appear in the server's log.
- **Checked:** Claude Code made four deliberate mistakes in temporary copies, such as not connecting the fix. The tests caught all of them.
- **Known limit:** the connect timeout test failed a few times because the laptop went to sleep while it was running. It passes when the laptop stays awake.
