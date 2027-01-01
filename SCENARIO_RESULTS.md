# ClearPay Phase 3 scenario results

## Controlled SQLite replay

Command: `.venv/bin/python -m scripts.replay_scenarios`. All 12 PDFs ran in order in one new temporary SQLite workspace. Each extraction response was supplied from fixture definitions. The document ingestion, matching, decisions and ledger writes were real. Every run completed. Durations include commit and are elapsed milliseconds for this replay.

| Fixture | Expected | Observed | Ledger net posted (INR) | PO capacity before → after (INR) | Elapsed (ms) |
| --- | --- | --- | ---: | --- | ---: |
| A_happy_path.pdf | APPROVED | APPROVED | 24,500.00 | 24,500.00 → 0.00 | 6.959 |
| B_duplicate_new_layout.pdf | BLOCKED | BLOCKED | None | 0.00 → 0.00 | 3.048 |
| C1_partial_60000.pdf | APPROVED | APPROVED | 60,000.00 | 100,000.00 → 40,000.00 | 2.954 |
| C2_overbilling_50000.pdf | BLOCKED | BLOCKED | None | 40,000.00 → 40,000.00 | 2.621 |
| C3_partial_40000.pdf | APPROVED | APPROVED | 40,000.00 | 40,000.00 → 0.00 | 2.698 |
| D1_within_tolerance.pdf | APPROVED | APPROVED | 50,200.00 | 50,000.00 → 0.00 | 2.643 |
| D2_outside_tolerance.pdf | MANUAL_REVIEW | MANUAL_REVIEW | None | 50,000.00 → 50,000.00 | 2.570 |
| E_ambiguous_po.pdf | MANUAL_REVIEW | MANUAL_REVIEW | None | PO-1004 30,000.00, PO-1005 30,000.00 → PO-1004 30,000.00, PO-1005 30,000.00 | 2.852 |
| F_image_only_scan.pdf | APPROVED | APPROVED | 12,000.00 | 12,000.00 → 0.00 | 2.183 |
| G_alternative_vendor_format.pdf | APPROVED | APPROVED | 10,000.00 | 10,000.00 → 0.00 | 2.698 |
| H_missing_invoice_number.pdf | MANUAL_REVIEW | MANUAL_REVIEW | None | 5,000.00 → 5,000.00 | 2.579 |
| I_incorrect_arithmetic.pdf | MANUAL_REVIEW | MANUAL_REVIEW | None | 10,000.00 → 10,000.00 | 2.910 |

## Decision and rule trace

| Scenario | Recorded decision explanation | Relevant rule outcomes |
| --- | --- | --- |
| A | Invoice INV-1001 matches purchase order PO-1001. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. | `invoice_arithmetic` PASS, `po_amount` PASS |
| B | Invoice INV-1001 has already been approved for ABC Office Supplies. | `duplicate_invoice` FAIL |
| C1 | Invoice INV-2001 matches purchase order PO-1002. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. | `po_capacity` PASS, `po_amount` PASS |
| C2 | Projected billing of INR 110,000.00 exceeds the authorised INR 100,000.00 by INR 10,000.00. Previously approved billing remains INR 60,000.00. | `po_capacity` FAIL |
| C3 | Invoice INV-2003 matches purchase order PO-1002. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. | `po_capacity` PASS, `po_amount` PASS |
| D1 | Invoice INV-3001 matches purchase order PO-1003. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. The PO tolerance policy allows a variance of INR 200.00 (0.4000%, limit INR 500.00). | `po_amount` PASS |
| D2 | The variance of INR 2,500.00 (5.0000%) exceeds the PO tolerance of INR 500.00. | `po_amount` FAIL |
| E | The invoice has no explicit purchase order reference. 2 eligible candidate(s) found. Confirm the correct PO. | `po_match` FAIL |
| F | Invoice INV-5001 matches purchase order PO-1007. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. | `po_amount` PASS |
| G | Invoice BILL-M702 matches purchase order PO-1009. The vendor is active, the arithmetic and net amount reconcile, and no approved duplicate was found. | `line_item_arithmetic` PASS, `po_amount` PASS |
| H | Invoice number is missing. | `invoice_number` FAIL |
| I | Net plus tax differs from the grand total beyond the rounding tolerance. | `invoice_arithmetic` FAIL |

PO-1002 approved net progressed from INR 0 to INR 60,000 after C1, stayed at INR 60,000 after C2 and reached INR 100,000 after C3. C2 projected INR 110,000, which exceeded authorisation by INR 10,000. D1 stored the full INR 50,200, including INR 200 tolerated overage. D2 exceeded its INR 500 allowance by INR 2,000. E persisted PO-1004 and PO-1005 in that order and showed both in the result data. The controlled H response supplied a null invoice number. The controlled I response preserved the printed INR 12,500 total against expected INR 11,800.

## Live Gemini integration

The authenticated account returned `models/gemini-3.6-flash` from the model lookup. Benchmarks used the same synthetic A PDF in fresh SQLite workspaces. The benchmark and I checks each allowed one attempt. The Streamlit check used the application defaults, allowing one retry, and succeeded on its first attempt.

| Input and entry point | Route | Extraction elapsed (ms) | Observed |
| --- | --- | ---: | --- |
| A · workflow benchmark | Text | 29,371 | HTTP 504. Failed execution, no approval. |
| A · workflow benchmark | Multimodal PDF | 29,450 | HTTP 504. Failed execution, no approval. |
| F · workflow | Multimodal PDF | 29,815 | HTTP 504. Live scan extraction remains unverified. |
| A · live Streamlit button via AppTest | Text | 24,761 | Gemini reported `gemini-3.6-flash`. Completed and approved in SQLite. |
| I · workflow | Text | 29,814 | HTTP 504. No ledger entry. Live preservation of the incorrect total remains unverified. |

The successful Streamlit run extracted INV-1001, ABC Office Supplies and PO-1001. Net, tax and total were INR 24,500.00, INR 4,410.00 and INR 28,910.00, matching the PDF. The ledger contained INR 24,500 approved net for PO-1001. Failed requests returned no extraction fields or provider model version. H was covered by controlled and unit tests with no live request.

The paired A benchmark yielded no successful requests, so it cannot quantify a reliability improvement from text extraction. The lookup and successful Streamlit call establish account access and connectivity at those times. The 504 responses do not identify the root cause. PDF preprocessing alone does not explain both benchmark failures. Provider capacity, network path, quota, SDK configuration and schema complexity were not isolated. No alternate model was needed to obtain the successful Streamlit execution.

## Offline verification

`.venv/bin/python -m pytest -q` passed 81 cases with zero failures. `.venv/bin/python -m pip check` reported no broken requirements. Tests use controlled or mocked extraction, including both SQLite partial-billing races and both routing modes. PostgreSQL concurrency, public deployment and repeatable live Gemini success remain unverified.
