# ClearPay extraction provider benchmark

## Phase 5 live results

Groq authentication and a JSON probe succeeded with `qwen/qwen3.8-27b`. The account response reported request and token limits of 100 and 8,000 respectively. Groq documents the model as a preview vision model supporting JSON object output with images. The application validates the output against the invoice schema and parses monetary values using Decimal. [Groq model documentation](https://console.groq.com/docs/model/qwen/qwen3.8-27b), [vision and JSON mode](https://console.groq.com/docs/vision), [rate limits](https://console.groq.com/docs/rate-limits)

| Run | Live provider and route | Extraction | Outcome and ledger |
| --- | --- | ---: | --- |
| A, command-line benchmark | Groq text | 1.290 s | Approved. PO-1001 approved net reached INR 24,500.00. |
| B, same workspace | Groq text | 1.643 s | Duplicate blocked. Ledger unchanged. |
| C1, same command-line benchmark | Groq text | 0.132 s | HTTP 429. Extraction failed and the ledger was unchanged. Benchmark stopped. |
| A, local Streamlit button | Groq text | 1.649 s | Approved in a fresh workspace. PO-1001 approved net reached INR 24,500.00. |
| C1, local Streamlit button | Groq text | 1.690 s | Approved. PO-1002 approved net reached INR 60,000.00. |
| C2, local Streamlit button | Groq text | 1.659 s | Overbilling blocked. PO-1002 approved net stayed INR 60,000.00. |
| F with three appended blank pages, synthetic fallback check | Gemini multimodal PDF | 6.046 s total | Groq rejected the four-page image input locally. Gemini returned an approved invoice for INR 12,000.00 on PO-1007. |

The five successful Groq text extractions averaged 1.586 seconds in these local runs. The command-line run was paced at 12 seconds and hit HTTP 429. The Streamlit run spaced requests by 39 seconds and completed all three. The A and B command-line fields matched the fixture values. In the Streamlit run the extracted net, tax and total were INR 24,500 / 4,410 / 28,910 for A, INR 60,000 / 10,800 / 70,800 for C1, and INR 50,000 / 9,000 / 59,000 for C2. The successful fallback used `gemini-3.6-flash`. The Phase 5 check exercised the Groq document-limit trigger. Eligibility for HTTP 429 fallback was tested offline.

## Routes and limits

- **Text** uses layout-aware PyMuPDF text with page boundaries. Groq payloads are capped at 32 KiB of document text.
- **Scanned or mixed** uses inline JPEGs for every page. ClearPay caps the payload at three images, 2,000 pixels per longest edge and 4 MiB total base64. Over-limit documents take an eligible fallback or fail visibly.
- **Gemini fallback** accepts text or PDFs. The workflow permits one attempt per provider. The fallback may also experience upstream errors. The earlier Phase 4.5 Gemini Streamlit check returned HTTP 504 after 29.502 seconds.

The current local final suite passed 114 tests. All 12 controlled SQLite decisions matched expectations. Standalone live Groq image extraction, live H and I, and hosted runs are unverified by this benchmark. [Controlled scenario results](SCENARIO_RESULTS.md)

Run `python -m scripts.verify_groq_access` to verify the model and credentials. Run `python -m scripts.benchmark_groq --pause 40` for a paced synthetic benchmark. Each process uses the same provider account quota as the deployed app.
