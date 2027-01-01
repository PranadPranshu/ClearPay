# ClearPay demo guide

## Start and reset

1. Open the deployed URL after completing [DEPLOYMENT.md](DEPLOYMENT.md). For a local rehearsal, run `.venv/bin/python -m streamlit run app.py`.
2. For a local rehearsal, open the URL printed by Streamlit. Set the selected provider’s key in the ignored `.streamlit/secrets.toml`. Check [PROVIDER_BENCHMARK.md](PROVIDER_BENCHMARK.md) for the live verification status before recording.
3. Click **New Demo Workspace** before recording. The new workspace starts with untouched PO capacity and no runs. Keep the previous workspace link if you need to reopen it. Anyone with that link can open its workspace.

## Five-minute recording plan

| Time | What to show |
| --- | --- |
| 0:00–0:35 | Open **Process Invoice**, show the sample descriptions and preview, then explicitly process **A · Exact match**. |
| 0:35–1:35 | Show the seven stage updates. For A, expect **Approved**, committed net INR 24,500 and zero remaining capacity on PO-1001. Show the decision reason and optional source evidence. |
| 1:35–2:30 | Process **B · Duplicate** in the same workspace. Expect **Blocked** with the duplicate rule and no additional ledger entry. |
| 2:30–3:40 | Open **Operations Dashboard**. For those two completed decisions, expect one approval, one block, a 50% straight-through approval rate and INR 24,500 approved net. Inspect the earlier A run and download its JSON report. |
| 3:40–4:30 | Open **Procurement Data**. Show PO-1001 as exhausted and the vendor master in the same workspace. |
| 4:30–5:00 | If time remains, explain the partial-billing sequence from the sample descriptions. Use C1, then C2, then C3 in a fresh practice run to demonstrate INR 60,000 approved, cumulative overbilling blocked, and INR 40,000 approved. |

## History and downloads

Use the decision, execution status, and vendor filters or search for an invoice number or run ID. Select a run under **Inspect a recorded run** to view the stored decision, reconciliation evidence, rule results and timings. **Download reconciliation JSON** is available on both the current and historical result.

## Live extraction limitations

Gemini availability has been intermittent. The flow can try an alternate provider once for eligible extraction errors. If extraction ultimately fails, the app records a technical failure, skips downstream stages and leaves the approval ledger untouched. A user retry creates a separate run, subject to the browser-session cooldown. Practise before recording and keep an already processed workspace link available to show stored history if a live request fails. [SCENARIO_RESULTS.md](SCENARIO_RESULTS.md) separates the Phase 3 live outcomes from controlled tests.

## Hosted submission check

Use a fresh workspace. Run A then B, then C1 and C2. Confirm the dashboard shows the four recorded decisions, inspect A and download its JSON, and confirm PO-1002 retains INR 40,000 capacity. Space submissions using the on-screen cooldown. Save the reports before a restart or redeploy. Phase 5 hosting is pending the public app URL.
