# ClearPay

ClearPay is an accounts-payable case study for Zamp AI. It is designed to turn a vendor invoice PDF into a traceable decision by validating the extracted fields and comparing them with the vendor master, purchase orders and prior approvals.

ClearPay runs locally as an accounts-payable console. It sends synthetic invoice text or images to the configured extraction provider, shows progress through seven stages, and records outcomes in SQLite. The local project brief describes the original scope. [ASSUMPTIONS.md](ASSUMPTIONS.md) records the accounting conventions.

## Deployment and local storage

The source is in the private [ClearPay GitHub repository](https://github.com/PranadPranshu/ClearPay). Follow [DEPLOYMENT.md](DEPLOYMENT.md) for Community Cloud. SQLite storage may be lost on a restart or redeploy. Download any reconciliation reports you plan to keep. [Streamlit storage guidance](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data#a-simple-starting-point---using-a-local-sqlite-database)

## Run locally

Use Python 3.11 or later. The commands below use the verified Python 3.12 environment.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
test -f .streamlit/secrets.toml || cp .streamlit/secrets.toml.example .streamlit/secrets.toml
python -m streamlit run app.py
```

Set `GROQ_API_KEY` in the ignored `.streamlit/secrets.toml` to select Groq automatically. You can also set `EXTRACTION_PROVIDER` explicitly. Keep the existing Gemini key and model available if you want Gemini as fallback. Open the local URL printed by Streamlit, select **A · Exact match**, and click **Process Invoice**. The first visit without a workspace link creates a seeded workspace in `data/clearpay.db`. Use the sidebar to review older runs and ledger-derived balances. [DEMO_GUIDE.md](DEMO_GUIDE.md) lists a short recording sequence.

| Command | Purpose |
| --- | --- |
| `python -m scripts.generate_sample_invoices` | Rebuild the bundled procurement CSVs and invoice PDFs. The bundled files are ready to use. |
| `python -m scripts.seed_data` | Initialise the local schema and seed a separate workspace. Prints its ID and record counts. |
| `python -m pytest -q` | Exercise extraction with mocked provider responses and verify accounting rules, SQLite transactions, and both Streamlit input paths. |
| `python -m scripts.replay_scenarios` | Replay all 12 bundled PDFs with controlled extraction in a temporary SQLite workspace. |
| `python -m scripts.verify_groq_access` | Check account model availability and make a minimal JSON request without sending an invoice. |
| `python -m scripts.benchmark_groq --priority` | Run live Groq-only checks on synthetic A, F, H and I in a fresh temporary workspace. Omit `--priority` for the additional scenarios and a repeat of A. |
| `python -m scripts.verify_live_gemini` | Extract the bundled happy-path invoice using the configured Gemini model. Compare extracted values against the PDF and verify the persisted approval in a fresh temporary SQLite workspace. |

## Configuration

| Setting | Use |
| --- | --- |
| `DATABASE_URL` | Overrides the local SQLite URL. For example, `sqlite:///data/clearpay.db`. |
| `GROQ_API_KEY` | Groq credential. The default provider is Groq when this is set and Gemini otherwise. |
| `GROQ_MODEL` | Defaults to `qwen/qwen3.8-27b`, the documented Groq preview vision model. |
| `EXTRACTION_PROVIDER` | Optional explicit primary selection, `groq` or `gemini`. |
| `FALLBACK_PROVIDER` | Optional other provider. Groq defaults to Gemini fallback. Use `none` to disable fallback. |
| `EXTRACTION_BUDGET_SECONDS` | Total extraction network budget, default 45 seconds. |
| `GROQ_TIMEOUT_SECONDS`, `GEMINI_TIMEOUT_SECONDS` | Per-attempt caps, default 15 and 30 seconds. |
| `GEMINI_API_KEY` | Server-side credential for document extraction. |
| `GEMINI_MODEL` | Gemini Flash model identifier. Use a model supporting PDF input and structured output. |
| `CLEARPAY_COOLDOWN_SECONDS` | Optional browser-session submission interval, configured as an environment variable. |

You can set values as environment variables or use `.streamlit/secrets.toml` for the app and live smoke test. [.streamlit/secrets.toml.example](.streamlit/secrets.toml.example) shows the keys. The local seed command uses environment variables. The mocked suite and PDF preview run without an API key.

## Architecture and workflow

```mermaid
flowchart LR
    Input[Streamlit PDF input] --> Ingest[1 Ingest and preview]
    Ingest --> Extract[2 Extract invoice fields]
    Extract --> Groq[Groq primary]
    Extract --> Gemini[Gemini fallback]
    Groq --> Validate[3 Validate fields]
    Gemini --> Validate
    Validate --> Match[4 Match vendor and PO]
    Match --> Recon[5 Reconcile in integer paise]
    Recon --> Decide[6 Apply decision rules]
    Decide --> Store[7 Write SQLite audit and approved ledger]
    Store --> Views[Result, dashboard, procurement and JSON]
```

- `app.py` and `views/process_invoice.py` provide the Streamlit interface. `core/documents.py` uses PyMuPDF to inspect the PDF and render the first-page preview.
- `core/providers.py` selects the configured provider. Both providers send PyMuPDF layout-sorted text with page boundaries for readable, image-free documents. Groq sends rendered inline JPEGs for mixed or scanned documents, and Gemini uses its multimodal PDF input. Groq uses the documented JSON object mode. Both responses are validated by Pydantic and numeric JSON is parsed with `Decimal`.
- The workflow permits at most one attempt per provider and two total. The optional fallback is for transient transport or HTTP failures, rate limits, invalid model responses and Groq document limits. Authentication or permanent configuration failures end extraction. A valid but incomplete invoice goes through business validation. Stage events preserve provider, model, route, attempt duration, fallback reason and a sanitised error category.
- `core/validation.py`, `core/matching.py`, `core/reconciliation.py`, and `core/decision.py` perform deterministic checks using integer paise.
- `core/workflow.py` orchestrates the seven stages and publishes real progress. `core/models.py` and `core/repository.py` scope the audit and ledger to a workspace. SQLite obtains a write reservation before checking duplicates and PO capacity. The approval and ledger entry commit together before the application shows an approval.
- `core/procurement.py` reads the Pandas-backed CSV seed data. The generator uses ReportLab for text invoices and embeds a rasterised page for the scan.

The seven stages measure elapsed time with a monotonic clock. The persisted write-stage duration includes flushing the audit and ledger changes, and the UI publishes persistence completion after commit. Partial invoices consume approved net up to the PO balance. Full-billing invoices can use the configured tolerance once. Missing PO references stay in manual review with ranked candidates where eligible. See [DEPLOYMENT.md](DEPLOYMENT.md) for the SQLite deployment settings.

## Operations console

- **Process Invoice** previews the selected PDF, streams the workflow stages, and shows decision reasons, reconciliation, rule checks and AI-reported evidence.
- **Operations Dashboard** uses persisted workspace runs. Total runs include all execution statuses. Straight-through approval divides completed approvals by all completed runs with a business decision. Average processing duration includes completed and failed runs with recorded durations. Stage averages use recorded event durations, including failed stages where measured. Total approved net comes from the approved ledger. History filters apply to the table and inspection selector.
- **Procurement Data** shows the workspace vendor master and PO balances. A used full-billing PO has zero remaining capacity even when tolerance applies. The authorised and actual approved amounts, and any overage, remain visible.

The browser URL preserves the active workspace on refresh. **New Demo Workspace** creates a separate seeded workspace with zero history and an empty ledger. Keep the older URL to resume it. Workspace URLs are bearer-style demo links. Anyone with a link can open its workspace. Run downloads include the stored decision, rules, evidence, and timings. Runtime settings, workspace access tokens, and PDF bytes are excluded.

`CLEARPAY_COOLDOWN_SECONDS` defaults to 3 seconds from the start of a submission. Set it to `0` to disable the interval for local testing. It applies to the browser session across demo workspace changes. The process control is removed during execution. Deployment can also set shared per-process minute and day submission limits.

## Demo inputs

Run A before B and run C1, C2, and C3 in order. [SCENARIO_RESULTS.md](SCENARIO_RESULTS.md) separates the controlled verification from real API results. The Phase 5 checks verified live Groq extraction and Gemini fallback. The hosted workflow awaits verification.

| Sample | Expected result |
| --- | --- |
| A · Happy path | Approve INR 24,500 net against PO-1001. |
| B · Duplicate in a different layout | Block the second submission of ABC's INV-1001. |
| C1–C3 · Partial billing | Approve INR 60,000, block INR 50,000 for projected billing of INR 110,000, then approve INR 40,000 and exhaust PO-1002. |
| D1–D2 · Tolerance | Approve the INR 200 variance on PO-1003 and review the INR 2,500 variance on the separate PO-1006. |
| E · Missing PO reference | Return PO-1004 and PO-1005 for analyst review. |
| F · Image-only scan | Extract INV-5001 from the image and reconcile it to PO-1007. |
| G · Alternative layout | Approve BILL-M702 on its fresh PO. |
| H · Missing invoice number | Review and preserve a null invoice number. |
| I · Incorrect printed arithmetic | Review when the printed total is INR 12,500 and net plus tax is INR 11,800. |

## Final verification

- `python -m pytest -q` passed **114 tests**. `python -m pip check` passed. The controlled SQLite replay matched **12 of 12** expected decisions.
- Local Streamlit with live Groq approved A and C1 and blocked C2. A separate live benchmark verified the duplicate block and then hit HTTP 429 at shorter request spacing. A synthetic four-page scan exercised a successful Gemini fallback. [Provider benchmark](PROVIDER_BENCHMARK.md)
- Provider quotas, intermittent failures, bearer-style workspace links, and non-guaranteed cloud SQLite persistence are demo limitations. Hosting and public verification await the Streamlit deployment.
