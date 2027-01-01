# ClearPay independent technical review

## Phase 5 release verification

The final local suite passed **114 tests**, dependency checks passed, and all 12 controlled scenarios matched. Live Groq through Streamlit approved the exact-match and partial-billing invoices and blocked cumulative overbilling. A separate Groq run confirmed duplicate blocking and returned HTTP 429 at shorter request spacing. A synthetic four-page scan triggered a genuine Gemini fallback and committed the expected INR 12,000 approval. [Provider results](PROVIDER_BENCHMARK.md)

The source is hosted in the private [ClearPay repository](https://github.com/PranadPranshu/ClearPay). The release keeps SQLite and adds configurable per-process minute and day submission limits alongside the browser cooldown. Repository audits checked for configured credential values, token patterns, full workspace links, the local database and the candidate guide. Screenshot review found only shortened workspace identifiers and synthetic run data. The project planning brief is excluded from the deployment tree and retained locally. An earlier private commit still contains that brief.

The public app URL is pending. Create the Streamlit Community Cloud app using Python 3.12 and `main/app.py`, add the provider keys in Streamlit Secrets, enable public app sharing, and supply the base URL for hosted verification. SQLite is ephemeral on Community Cloud. [Deployment guide](DEPLOYMENT.md)

---

## Phase 4.5 update

[PROVIDER_BENCHMARK.md](PROVIDER_BENCHMARK.md) records the current results. The router adds Groq text and image extraction and preserves Gemini as an optional fallback. Both providers return the same invoice schema to the unchanged financial workflow. The route, provider, model, attempt durations, fallback reason and sanitised categories are available in the run details and JSON export.

The local Groq access and benchmark scripts found no `GROQ_API_KEY` and exited before a network request. Groq account authentication and live UI execution are blocked. A single real Streamlit request through the refactored Gemini route recorded HTTP 504 after 29.502 seconds and left the approval ledger empty. These results are separate from the controlled SQLite and mocked provider tests. Public deployment has not been verified.

---

## Phase 4 update

### Implemented

- Streamlit opens to **Process Invoice**. The sidebar connects it to **Operations Dashboard** and **Procurement Data**. The process view previews PDFs, explains each bundled scenario, streams stage and provider-attempt events, and presents the committed decision, reconciliation, rule results, ranked candidates, and AI-reported evidence.
- The dashboard uses workspace-scoped persisted runs and ledger sums. Approval rate covers completed runs with business decisions. Average processing duration includes completed and failed runs with measured durations. Per-stage latency averages include completed, warning, and failed stage events with a duration. Run duration is stamped as persistence begins. The persistence stage timer includes the initial flush. The final commit occurs after both recorded measurements.
- Historical inspection renders stored fields and rule details, including the PO balances as recorded for that decision. The JSON download is built from the persisted run and includes the hash, input name, timestamps, extracted data, rule results, decision, matching, reconciliation, timings and extraction metadata. It excludes PDF bytes, workspace access tokens, and runtime settings.
- Procurement reads the vendor master and ledger-derived PO balances. It distinguishes available, exhausted and closed orders and shows authorised net, approved net, remaining capacity, utilisation, and tolerance overage.
- UUID4 workspace links resume the same workspace after refresh. The app validates that the token is an existing workspace ID. A new demo workspace has new seed records and an empty ledger and history. It preserves earlier workspaces. The link grants bearer-style demo access without sign-in. A configurable 3-second default cooldown applies to a browser session, including when switching workspaces.

### Verified

- `.venv/bin/python -m pytest -q` returned **91 passed**, including 81 prior cases. The existing navigation-sensitive tests were adapted to the dedicated pages. `.venv/bin/python -m pip check` reported no broken requirements.
- A localhost server launched via `.venv/bin/python -m streamlit run app.py`. Headless Chrome observed the real extraction stage while processing fixture A on the text route. Gemini returned HTTP 504 after two attempts and 58,934 ms. The failed run recorded no business decision and no approved ledger rows. See [SCENARIO_RESULTS.md](SCENARIO_RESULTS.md) for the earlier successful Phase 3 live run.
- A separate localhost Streamlit process used a controlled extraction wrapper outside the application code. In Chrome, A was approved, B blocked, C1 approved, C2 blocked, D1 approved, and E sent to manual review with two candidates. Chrome exercised preview, sidebar navigation, workspace refresh and resume, a new workspace with untouched balances, prior-run inspection, and a JSON download that exactly matched the selected persisted run. The screenshot fixtures were generated through those controlled UI runs.
- Screenshots: [Process Invoice](artifacts/phase4/process-invoice.png), [Operations Dashboard](artifacts/phase4/operations-dashboard.png), and [Procurement Data](artifacts/phase4/procurement-data.png).

### Remaining for Phase 5

Public hosting, hosted database and backup strategy, production access controls and shared rate limits, repeatable Gemini availability, and PostgreSQL concurrency remain unverified. No hosted application or production provider change was made during this phase.

---

## Phase 3 update

[SCENARIO_RESULTS.md](SCENARIO_RESULTS.md) is the current evidence. The Phase 2 report below is retained as a historical snapshot.

- Adaptive extraction uses PyMuPDF layout-sorted text with page markers for readable, image-free PDFs. Mixed, sparse or image-based PDFs use the multimodal route. Both use the same Pydantic schema and emit route, configured model, reported model version, attempt count, duration and error category. The authenticated account looked up `gemini-3.6-flash`. The paired text and PDF smoke requests both returned HTTP 504. The live Streamlit button succeeded on the text route in 24,761 ms of extraction. The scan and incorrect-total fixture returned HTTP 504 in live attempts.
- Partial billing enforces actual remaining capacity under the SQLite write reservation. Full billing supports percentage and absolute tolerance with a whole-paise floor. Missing PO references remain in manual review and retain ranked candidate details. The current-run UI displays billing evidence, tolerance and candidates.
- The seed now contains 11 POs and the bundle contains 12 PDFs. The new fixtures cover alternative terminology, a missing invoice number, and a printed total inconsistent with net plus tax. `scripts/replay_scenarios.py` checked the entire sequence in a clean SQLite workspace. All 12 controlled decisions matched.
- Offline verification passed 81 cases. SQLite concurrent partial invoices and duplicate submissions produced one approval and one block in each test. PostgreSQL was not exercised. Existing Phase 2 tests were retained. Obsolete assertions for the Phase 2 policy were updated to assert the newly requested approvals, the seed count was updated, and the explicit PDF SDK test now selects that route.
- Phase 4 UI, hosting, production hardening, live scan and missing-number extraction, and repeatable provider availability remain open. The historical risks around process recovery, absent access controls, vendor evidence and hosted operation still apply.

---

**Review snapshot · 2027-01-01**

ClearPay has a working Phase 2 local pipeline for exact full-billing invoices. One bundled PDF passed through the real Gemini API, all seven workflow stages, and a committed SQLite approval. Follow-up live Streamlit attempts failed at the Gemini stage. The offline suite passes all 64 tests. The formal partial-billing and tolerance scenarios, candidate PO ranking, operations dashboard, and hosted deployment are incomplete.

Evidence in this report is labelled **live** for a real Gemini request, **controlled** for a real PDF or database run with a supplied extraction response, and **code inspection** for behaviour that was not exercised. The current evidence collection reran the offline suite and controlled replays. Live results come from the earlier Phase 2 executions.

## Repository structure

```text
app.py                              Streamlit entry point and procurement table
views/
  __init__.py
  process_invoice.py                PDF inputs, preview, progress and current-run result
core/
  __init__.py
  config.py                         Environment and local settings
  documents.py                      PyMuPDF inspection and preview
  schemas.py                        Extraction, rule and stage-event contracts
  extraction.py                     Google GenAI SDK integration
  money.py                          Exact conversion to paise
  procurement.py                    Pandas CSV seed loading
  matching.py                       Vendor and explicit PO matching
  validation.py                     Invoice field and arithmetic checks
  reconciliation.py                 Duplicate, capacity and exact net checks
  rules.py                          Structured rule builders
  decision.py                       Decision precedence and explanations
  workflow.py                       Stage execution, audit and failure handling
  models.py                         SQLAlchemy tables and constraints
  repository.py                     Workspace seeding, ledger reads and transactions
data/
  vendors.csv                       Four synthetic vendor master records
  purchase_orders.csv               Eight synthetic POs
  sample_invoices/                  Nine PDFs covering A, B, C1–C3, D1–D2, E and F
scripts/
  __init__.py
  generate_sample_invoices.py       ReportLab fixture generation and raster scan creation
  seed_data.py                      Local database/workspace seeding
  verify_live_gemini.py             Real Gemini happy-path smoke test
tests/
  conftest.py
  test_foundation.py
  test_extraction.py
  test_business_rules.py
  test_workflow.py
.streamlit/
  config.toml
  secrets.toml.example              Template for local settings
.gitignore
requirements.txt
SPEC.md
ASSUMPTIONS.md
README.md
REVIEW_REPORT.md
```

The private candidate guide is present locally. The guide, local secrets, SQLite databases, and virtual environment are excluded from Git. At review time Git was on `main` with no commits and no configured remote. The local `SPEC.md` matched the original supplied specification byte for byte.

## Implemented features and execution flow

| Stage | Implementation and design rationale |
| --- | --- |
| 1. Document ingestion | The sample selector and PDF uploader feed the same workflow. PyMuPDF checks the PDF signature, readability, password protection, the 10 MiB size limit, and the ten-page limit. It counts pages with text and detects predominantly image-only PDFs. The first page can be previewed. The audit record stores SHA-256 for nonempty inputs within the size limit as evidence of the submitted bytes. |
| 2. Intelligent extraction | Google GenAI receives the PDF bytes and a schema derived from the Pydantic invoice model. The prompt treats document text as untrusted and requests nulls for ambiguous or missing values. Pydantic checks the response, with optional line items and source evidence. The current implementation uses a 30-second per-attempt timeout and retries eligible failures at most once. Live PDF extraction was verified for the text-based happy path. |
| 3. Field validation | Python checks required fields, supported date range, INR, amount precision and sign, net plus tax, and available line-item arithmetic. Monetary comparisons use integer paise. The INR 1 arithmetic rounding allowance is separate from the planned PO variance policy. Unresolved tax amounts trigger review. |
| 4. Vendor and PO matching | Vendor matching uses normalised legal names or explicit aliases. Status and available tax IDs are checked. Explicit PO references are normalised and checked for ownership, status and currency. This keeps similarity or missing-reference cases from automatically authorising an invoice. |
| 5. Financial reconciliation | The approved ledger is searched by workspace, vendor and normalised invoice number. Full-billing orders require an exact match against authorised **net** amount and unused capacity. SQLite acquires a write reservation via `BEGIN IMMEDIATE` before reading the ledger so concurrent approvals cannot share the same capacity snapshot. |
| 6. Decision | Python prioritises blocking failures, then review outcomes, and approves only when all required checks pass. The result includes a reason and next action. The application makes no payment. |
| 7. Persistence and reporting | A workspace-scoped run starts as `RUNNING`. Final audit records store execution status, extracted fields, matched references, rules, reasons and stage events. An approval and its ledger entry commit together. Streamlit publishes persistence completion and shows the decision after commit. A failed stage records an error and skips downstream checks. |

The procurement table derives approved amounts and available capacity from the ledger. There is no separately maintained PO balance to synchronise. The ledger has a database uniqueness constraint on the workspace, vendor and normalised invoice number. That number preserves meaningful punctuation. A new Streamlit session receives a fresh UUID workspace and seeded procurement records. Prior audit data persists locally, and the page displays the current session's latest processed invoice.

Gemini performs extraction. The orchestration, validation, matching, accounting rules and decision stay in Python. This permits the same business logic to run with controlled extractions in automated tests.

## Commands executed and automated results

Commands below use the local virtual environment. The live checks used only the bundled synthetic invoice.

| Executed command or check | Observed result |
| --- | --- |
| `.venv/bin/python --version` | Python 3.12.16. |
| `.venv/bin/python -m pip install --disable-pip-version-check --no-cache-dir -r requirements.txt` | Installed the Phase 2 dependencies, including Google GenAI and HTTPX. |
| `.venv/bin/python -m scripts.generate_sample_invoices` | Phase 1 generated nine PDFs and two CSVs. A subsequent regeneration produced byte-for-byte matches. |
| `.venv/bin/python -m scripts.seed_data` | Phase 1 created a workspace with four vendors and eight POs. |
| `.venv/bin/python -m streamlit run app.py` with loopback and headless flags | Phase 1 HTTP smoke check returned 200 for the home page and Streamlit health endpoint. |
| `.venv/bin/python -m pytest -q` | Phase 2 and this review both returned **64 passed, 0 failed**. This review took 1.62 s and emitted five PyMuPDF/SWIG import deprecation warnings. |
| `.venv/bin/python -m pytest --collect-only -q` | 64 cases collected across four test modules. |
| `.venv/bin/python -m pip check` | No broken requirements. |
| `.venv/bin/python -m compileall -q app.py core views scripts tests` | Completed successfully. |
| `git status --short --branch --untracked-files=all`, `git remote`, `git check-ignore`, and `cmp` against the supplied specification | Confirmed working-tree status, no configured remote, ignored local artifacts, and identical specification bytes. Review output omits local secret values. |
| `GEMINI_MODEL=gemini-3.6-flash .venv/bin/python -m scripts.verify_live_gemini` | **Live success.** Right invoice, decision, SQLite audit, ledger and balance. |
| `.venv/bin/python -m scripts.verify_live_gemini` with the earlier Gemini 3.8 Flash configuration | Live extraction failed in both smoke-test runs. The second execution reported HTTP 504. |
| `.venv/bin/python -` with Streamlit `AppTest` and the real extractor | Follow-up live attempts with 3.6 Flash and 3.5 Flash-Lite recorded HTTP 504. A diagnostic 45-second timeout on 3.6 Flash also failed. |
| `.venv/bin/python -` with a single stateless Gemini Interactions request | Diagnostic read timeout. This separate request did not run the workflow or replace the application's integration. |
| `.venv/bin/python -` with temporary SQLite databases and controlled extractions | Captured the rule results below and replayed all nine fixture PDFs in order. These runs made no Gemini calls. |

| Suite | Cases passed | What was exercised |
| --- | ---: | --- |
| `test_foundation.py` | 17 | Schema precision and nulls, fixture contents and alternate layout, raster scan without text, PDF preview and limits, SQLite reopening, workspace isolation, ledger keys and basic Streamlit input. |
| `test_extraction.py` | 10 | Decimal-safe JSON parsing, nulls and evidence fields, invalid responses, PDF request construction, retry bounds, and sanitised SDK errors. Gemini is mocked. |
| `test_business_rules.py` | 28 | Required fields, plausible dates, currency, precision, signs, rounding boundary, item arithmetic, alias and PO matching, vendor status and tax ID outcomes, exact full-billing decisions and precedence. |
| `test_workflow.py` | 9 | Persisted happy path, duplicate across layouts, failed input and extraction, successful correction of a review, rollback, a two-thread SQLite full-PO race, and Streamlit sample and upload processing with a mocked extractor. |

## Live Gemini evidence

The successful smoke test used **`gemini-3.6-flash`** and [A_happy_path.pdf](data/sample_invoices/A_happy_path.pdf). It sent the real PDF bytes, compared the returned fields with the actual PDF, and queried a temporary SQLite workspace after commit.

| Field or outcome | Observed value |
| --- | --- |
| Extracted invoice number | `INV-1001` |
| Extracted supplier | ABC Office Supplies |
| Extracted PO reference | `PO-1001` |
| Extracted currency | INR |
| Extracted net, tax, grand total | INR 24,500.00 · INR 4,410.00 · INR 28,910.00 |
| Matched records | Vendor `V-001`, PO `PO-1001` |
| Execution and decision | `COMPLETED`, `APPROVED` |
| Ledger | One approval for the run, normalised invoice number `inv-1001`, with the expected net, tax and total |
| PO result | INR 24,500.00 approved net against INR 24,500.00 authorised net. INR 0.00 remaining. |
| Audit | Persisted decision and stage-event sequence matched the returned run. |

The successful terminal events all reported `COMPLETED`. Elapsed milliseconds came from a monotonic clock. A recorded zero represents a duration below the one-millisecond reporting resolution. The persistence timer covers the initial flush. The final audit event write and commit occur after that measurement.

| Stage | Recorded elapsed time |
| --- | ---: |
| Document ingestion | 1 ms |
| Intelligent extraction | 23,292 ms |
| Field validation | 0 ms |
| Vendor and PO matching | 4 ms |
| Financial reconciliation | 1 ms |
| Decision | 0 ms |
| Persistence | 5 ms |

The successful live smoke output did not capture the returned invoice date, tax ID, line items, evidence excerpts, or individual rule JSON. Its temporary database was disposed of after the check. The controlled rule trace in the next section supplies separate evidence for the rule engine.

| Live follow-up | Observed failure | Effect |
| --- | --- | --- |
| Gemini 3.8 Flash workflow smoke tests | Extraction failed at 58,313 ms and 58,748 ms. The second run reported HTTP 504. | Failed-run audit persisted. Downstream checks were skipped. |
| Streamlit with Gemini 3.6 Flash | HTTP 504 after 59,166 ms of extraction. | Failed execution with no decision. |
| Streamlit with Gemini 3.5 Flash-Lite | HTTP 504 after 58,239 ms of extraction. | Failed execution with no decision. |
| Streamlit with Gemini 3.6 Flash and a diagnostic 45-second per-attempt timeout | HTTP 504 after 88,815 ms of extraction. | Audit query verified no approval and no approved ledger entry. |
| Stateless Interactions API diagnostic | Client-side read timeout. | No workflow or purchase order update was attempted. |

The successful live result establishes that the Gemini-to-SQLite workflow can approve the bundled invoice. The follow-up checks establish graceful failure handling. Successful live operation through the Streamlit button remains unverified. Both button input paths pass with a mocked extractor.

## Observed rules from a controlled happy-path replay

The replay supplied the known happy-path amounts, synthetic tax ID and fixture date to the real workflow, with line items omitted. It returned `COMPLETED / APPROVED`. The recorded reason was “Invoice INV-1001 matches purchase order PO-1001. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found.” The next action was “Send the invoice for downstream payment approval.”

| Rule ID | Outcome | Expected | Observed |
| --- | --- | --- | --- |
| `invoice_number` | PASS | Present | INV-1001 |
| `invoice_date` | PASS | 2025-01-01 to 2027-01-01 for this replay | 2026-12-15 |
| `vendor_name` | PASS | Present | ABC Office Supplies |
| `currency` | PASS | INR | INR |
| `net_amount` | PASS | At least INR 0.01, whole-paise precision | INR 24,500.00 |
| `tax_amount` | PASS | At least INR 0.00, whole-paise precision | INR 4,410.00 |
| `total_amount` | PASS | At least INR 0.01, whole-paise precision | INR 28,910.00 |
| `invoice_arithmetic` | PASS | INR 28,910.00 | INR 28,910.00 |
| `line_item_arithmetic` | SKIPPED | Complete line totals agree with net | Line items omitted in this replay |
| `vendor_match` | PASS | One registered vendor or alias | ABC Office Supplies |
| `vendor_status` | PASS | ACTIVE | ACTIVE |
| `vendor_tax_id` | PASS | Seeded synthetic tax ID | Same synthetic ID |
| `po_match` | PASS | One PO matching the invoice reference | PO-1001 |
| `po_ownership` | PASS | V-001 | V-001 |
| `po_status` | PASS | OPEN | OPEN |
| `po_currency` | PASS | INR | INR |
| `duplicate_invoice` | PASS | No approved invoice with the same ID | No prior approval |
| `po_capacity` | PASS | INR 24,500.00 unused | INR 24,500.00 unused before approval |
| `po_amount` | PASS | INR 24,500.00 | INR 24,500.00 |

All rows in this replay had INFO severity. A second controlled replay supplied complete line items from the fixture definitions. It produced the scenario outcomes below.

## Expected versus observed scenarios

All nine rows were run through real ingestion, rules, and SQLite persistence in one fresh workspace in the listed order. The extractor returned controlled fixture fields. Only A also has successful live Gemini evidence.

| Scenario | Expected under SPEC.md | Observed, including ledger effect |
| --- | --- | --- |
| A · Exact full-billing match | Approve INR 24,500 net and exhaust PO-1001. | `APPROVED`. Posted INR 24,500 to PO-1001. Also observed in the live smoke test. |
| B · Duplicate in a different layout | Block after A. | `BLOCKED`. `duplicate_invoice` and `po_capacity` failed at BLOCKING severity. The decision cited the duplicate and the ledger was unchanged. |
| C1 · INR 60,000 partial invoice | Approve against PO-1002 and leave INR 40,000. | `MANUAL_REVIEW`. `po_capacity` flagged partial billing. No ledger entry. |
| C2 · INR 50,000 after C1 | Block at INR 110,000 projected cumulative billing. | `MANUAL_REVIEW` for partial billing. C1 had not posted, so the planned overbilling path did not run. No ledger entry. |
| C3 · INR 40,000 after C2 | Approve and leave INR 0. | `MANUAL_REVIEW` for partial billing. PO-1002 remained at zero approved net throughout the replay. |
| D1 · INR 50,200 on PO-1003 | Approve with INR 200 tolerance explanation. | `MANUAL_REVIEW`. `po_amount` showed INR 50,000 expected and INR 50,200 observed. No ledger entry. |
| D2 · INR 52,500 on PO-1006 | Review because INR 2,500 exceeds tolerance. | `MANUAL_REVIEW`. `po_amount` showed INR 50,000 expected and INR 52,500 observed. The exact-match rule flagged the variance. A tolerance threshold remains unimplemented. No ledger entry. |
| E · Missing PO for XYZ Industrial Services | Review and show PO-1004 and PO-1005 as candidates. | `MANUAL_REVIEW`. `po_match` failed at REVIEW severity and candidate IDs remained empty. No ledger entry. |
| F · Image-only scan | Ingest and extract the fresh invoice, then reconcile to PO-1007. | Ingestion saw one page, zero text pages, and marked the document predominantly scanned. Supplied extraction fields yielded `APPROVED` and INR 12,000 posted. Live scan extraction is unverified. |

| Additional tested behaviour | Expected | Observed in offline tests |
| --- | --- | --- |
| Required fields, unsupported currency, invalid/future dates, amount sign or precision | Fail the relevant validation check for review. | Missing invoice number or tax, USD, invalid/future dates, sub-paise net, negative tax and an excessive arithmetic difference failed their asserted rules. |
| Arithmetic and item detail | Exact totals or up to INR 1 rounding pass. Inconsistent complete item arithmetic requires review. | INR 1 boundary passed, incomplete-only line data was skipped, and incorrect subtotal or quantity arithmetic failed. |
| Vendor and PO eligibility | Match exact names or aliases, review unresolved matches, block definitive ownership/status/ID conflicts. | Alias and normalised PO references matched. Unknown vendor, unknown/missing PO, and currency mismatch flagged review. Inactive vendor, conflicting tax ID, mismatched PO ownership, and closed PO triggered blocking rules. An ambiguous tax ID triggered review. |
| PDF and extraction errors | Reject invalid input or fail extraction cleanly. | Plain text, damaged PDF, oversized byte payload, password protection and excess pages were rejected in preview tests. Malformed/empty Gemini data and retryable/non-retryable failures passed mocked SDK tests. Workflow ingestion and extraction failures skipped downstream stages and persisted without ledger entries. |
| Retry after manual review | A corrected invoice may be submitted again. | Incomplete invoice yielded `MANUAL_REVIEW` with no ledger entry. Correcting the same invoice resulted in one approval. |
| Reopened database and workspace isolation | Retain saved records and scope history and invoice uniqueness by workspace. | SQLite reopening recovered a saved review audit. Duplicate ledger identity within a workspace failed the database constraint. The same identity in a separate workspace succeeded. |
| Exhausted full-billing PO and overlapping approvals | At most one approval consumes capacity. | Two concurrent SQLite runs with different invoice numbers for one full-billing PO completed with one approval and one block. Only one ledger entry existed. |
| Forced rollback and UI result | A failed write must never display or persist approval. | Injected transaction failure yielded `FAILED`, no decision, no ledger row and a failed persistence event. Streamlit AppTest with mocked extraction displayed an approved procurement update for both input paths when the commit succeeded. |

## Known limitations and remaining SPEC.md requirements

| SPEC.md area | Remaining work or verification |
| --- | --- |
| §§8.4–8.5 and §9 · Matching and policy | Retrieve eligible PO candidates by vendor, currency, open status and available balance, rank them, explain each suggestion, and support analyst confirmation. Add cumulative partial billing and overbilling. Apply the full-billing tolerance cap and display the amount and percentage of variance and the tolerance outcome. Verify the formal scenarios under those policies. |
| §§8.7 and 10 · Reporting and UI | Add structured reconciliation report downloads, a dedicated reconciliation view with projected billing and balance visualisation, candidate review and source-evidence presentation, a separate procurement page, and an operations dashboard with real history, filters, charts and specified metrics. The existing app provides a current-run result and procurement table. |
| §11 · Demo isolation | Add a `New demo workspace` action and a way to resume an existing demo workspace across sessions. Current UUID scoping is exercised with SQLite and does not provide user authentication. |
| §§12–15 · Reliability and deployment | Establish repeatable live Gemini success, including a successful run through Streamlit and real extraction of the image-only fixture. Verify hosted PostgreSQL transactions and same-identity and capacity races there. Provide deployment instructions and a public Streamlit URL, and verify the hosted workflows. No hosted database, deployment, or public Git remote is demonstrated. The requirements file does not include a PostgreSQL driver or Plotly. |
| §9 and §14 · Additional verification | Extend automated accounting coverage as partial billing and tolerance are implemented. Live Gemini verification is limited to one successful text invoice. The scan and formal edges have controlled evidence. PostgreSQL and higher-concurrency load tests were not run. |
| §10 and §18 · Optional work | Procurement CSV import, history CSV export, manual correction, advanced matching and additional analytics have not been implemented. |

The saved run duration is stamped before the final flush and commit. Progress events are stored together at the end. A process crash after the initial `RUNNING` insert can leave that status without a recovery mechanism. The happy-path automation also uses a fixed synthetic invoice date against the current UTC date window, so running it outside that window can produce a review without a code change.

## Security and reliability concerns for the reviewer

- **Data handling.** Uploaded PDF bytes are not persisted by the application. The original filename, hash, extracted data, and optional source excerpts can be recorded in SQLite. The complete document is sent to Gemini. The UI requests synthetic inputs, and there is no content gate, retention schedule, or redaction layer for confidential submissions.
- **Model trust and parser limits.** The prompt instructs Gemini to ignore instructions inside PDFs, and structured responses are type-checked before use. These controls do not establish that reported values or evidence are authentic. Source locations and excerpts are not independently compared with the PDF. The 10 MiB and ten-page limits do not cap all decoding or rendering work on complex files.
- **Access and cost controls.** The repository uses workspace IDs and local session state. There is no application authentication, upload rate limiter, or per-session Gemini spending cap. A public demo would share its server-side provider quota. An eligible retry can make a second provider request, and repeated real HTTP 504 responses were observed.
- **Audit and diagnostics.** The UI reports sanitised provider and database errors. Terminal writes are transactional. Interrupted runs can remain `RUNNING`, and callback exceptions are suppressed. A recovery sweep and durable progress checkpoints remain unimplemented. The suite covers simulated pre-commit rollback. Process termination and a database connection loss during commit are untested.
- **Transaction scope.** SQLite serialises writers across the database. Its two-thread local result is evidence for that case. The repository contains a PO row-lock path for other databases, but PostgreSQL transaction semantics and cross-PO duplicate races are unverified. The ledger uniqueness constraint is important even when PO locks are available.
- **Operations.** The current local database and secrets files are Git-ignored. No migration tooling, hosted backup plan, or deployment monitoring is in the repository. Dependency ranges are bounded, and there is no lockfile for exact cross-environment reproduction.
