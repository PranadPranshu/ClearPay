# ClearPay extraction provider benchmark

## Groq model and access

`qwen/qwen3.8-27b` is the configured candidate. Groq documents text and image inputs, JSON object mode with images, and a non-reasoning setting for this preview model. The implementation uses JSON object mode, validates with the existing Pydantic schema, and parses numeric JSON using Decimal. [Model card](https://console.groq.com/docs/model/qwen/qwen3.8-27b), [vision and JSON mode](https://console.groq.com/docs/vision)

The local access probe exited before making an HTTP request because `GROQ_API_KEY` was unset in the environment and local Streamlit secrets. Account authentication, the authenticated model catalogue, effective account quotas and actual model responses remain unverified. Groq publishes Free Plan limits of 10 requests per minute, 100 requests per day, 8K tokens per minute and 200K tokens per day for this model. Those published limits do not establish this account’s entitlements. The probe reports rate-limit headers once it can authenticate. [Groq rate limits](https://console.groq.com/docs/rate-limits)

### Supported application routes

- **Text** uses layout-aware PyMuPDF text with page boundaries. Groq payloads are capped at 32 KiB of document text.
- **Scanned or mixed** uses inline JPEGs for every page. Groq documents a three-image limit for this model. ClearPay applies a 2,000-pixel limit on the longest side and a conservative 4 MiB aggregate base64 cap. Oversize documents take an eligible fallback or fail safely. Pages are never dropped to fit the request.
- **Gemini fallback** retains the existing text and full-PDF routes. The workflow permits one attempt per provider within the configured total budget. Authentication and permanent configuration failures end the run. A valid extraction with missing fields or inconsistent arithmetic goes to deterministic validation.

## Live results

| Check | Provider and model | Route | Result | Extraction time | Ledger effect |
| --- | --- | --- | --- | ---: | --- |
| Phase 4.5 authenticated Groq catalogue and minimal JSON probe | Groq, requested `qwen/qwen3.8-27b` | Minimal text | Blocked locally before network access by missing key | — | None |
| Phase 4.5 invoice benchmark and repeat A | Groq | Text and image routes planned | Blocked locally before network access by missing key | — | None |
| Phase 4.5 real Streamlit Groq execution | Groq | Text planned | Blocked locally by missing key | — | None |
| Phase 4.5 real Streamlit Gemini compatibility check, A | Gemini, configured `gemini-3.6-flash` | Text | HTTP 504, one attempt, FAILED execution, no decision | 29.502 s | No approval |
| Phase 3 successful real Streamlit execution, A | Gemini, reported `gemini-3.6-flash` | Text | APPROVED | 24.761 s | INR 24,500 net approved |
| Phase 3 paired A workflow benchmark | Gemini, configured `gemini-3.6-flash` | Text / multimodal PDF | Both HTTP 504 | 29.371 s / 29.450 s | No approvals |
| Phase 3 scanned F workflow | Gemini, configured `gemini-3.6-flash` | Multimodal PDF | HTTP 504 | 29.815 s | No approval |
| Phase 4 real browser Streamlit execution, A | Gemini, configured `gemini-3.6-flash` | Text | HTTP 504 after two attempts | 58.934 s | No approval |

Phase 4.5 issued one live Gemini invoice request, which failed. It issued zero live Groq requests. There is no Groq average latency or measured Groq-to-Gemini comparison. See [historical scenarios](SCENARIO_RESULTS.md) for the earlier Gemini extraction and verified field values. Neither Groq repeatability nor live scan extraction has been established.

| Bundled case | Expected Groq benchmark decision | Observed live with Groq |
| --- | --- | --- |
| A · Exact match, including repeat in a fresh workspace | APPROVED | Not run · key unavailable |
| B · Duplicate after A | BLOCKED | Not run · key unavailable |
| C1 · Partial billing | APPROVED | Not run · key unavailable |
| C2 · Cumulative overbilling after C1 | BLOCKED | Not run · key unavailable |
| F · Scanned invoice | APPROVED | Not run · key unavailable |
| H · No printed invoice identifier | MANUAL_REVIEW with null invoice number | Not run · key unavailable |
| I · Incorrect printed arithmetic | MANUAL_REVIEW with printed total INR 12,500 | Not run · key unavailable |

## Offline evidence and reproduction

- Controlled SQLite business replay verifies the invoice outcomes independently of extraction. Mocked provider tests cover layouts, image pages, exact amount parsing, nulls, attempt deadlines and fallback decisions. A mocked Groq HTTP response also exercises the real Streamlit process and history views and verifies stored model and attempt metadata. These tests do not establish live provider output accuracy.
- `.venv/bin/python -m scripts.verify_groq_access` checks catalogue and account access with a minimal JSON request. `.venv/bin/python -m scripts.benchmark_groq --priority` benchmarks A, F, H and I. The full benchmark also runs B, C1, C2 and A again in a new workspace. Requests are spaced and the benchmark exits after a quota or configuration error. Both scripts failed closed before sending data while the key was unset.
- Provider release status, response quality, account quotas, live scan accuracy and repeatability remain deployment risks. Production-wide rate limiting and provider quota monitoring are outside this phase.
