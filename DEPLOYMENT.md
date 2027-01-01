# Deploy ClearPay on Streamlit Community Cloud

| Setting | Value |
| --- | --- |
| Repository | `PranadPranshu/ClearPay` |
| Branch | `main` |
| Main file path | `app.py` |
| Python version | `3.12` |
| Dependency file | `requirements.txt`, detected automatically |
| Database | SQLite at `data/clearpay.db`, created at startup |
| App URL | Choose an available Streamlit subdomain |

## Deploy

1. Sign in at [Streamlit Community Cloud](https://share.streamlit.io/) and connect the GitHub account with access to the private ClearPay repository. Authorize private-repository access in the workspace's GitHub settings if prompted. [Connect GitHub](https://docs.streamlit.io/deploy/streamlit-community-cloud/get-started/connect-your-github-account)
2. Choose **Create app**, then the GitHub deployment option. Enter the repository, branch and path above. Open **Advanced settings**, select Python **3.12**, and paste the TOML below into **Secrets**. Replace the two key placeholders inside Streamlit. [Deploy an app](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/deploy), [Secrets management](https://docs.streamlit.io/deploy/streamlit-community-cloud/deploy-your-app/secrets-management)
3. Click **Deploy**. Wait for the app to render. Under **App settings → Sharing**, choose **This app is public and searchable** for the submission. The source repository can stay private. Open the app in a signed-out window and send the base `.streamlit.app` URL without the `workspace` query parameter. [App sharing settings](https://docs.streamlit.io/deploy/streamlit-community-cloud/share-your-app)

```toml
EXTRACTION_PROVIDER = "groq"
FALLBACK_PROVIDER = "gemini"
GROQ_API_KEY = "REPLACE_WITH_GROQ_KEY"
GROQ_MODEL = "qwen/qwen3.8-27b"
GEMINI_API_KEY = "REPLACE_WITH_GEMINI_KEY"
GEMINI_MODEL = "gemini-3.6-flash"
EXTRACTION_BUDGET_SECONDS = "45"
GROQ_TIMEOUT_SECONDS = "15"
GEMINI_TIMEOUT_SECONDS = "30"
CLEARPAY_COOLDOWN_SECONDS = "35"
CLEARPAY_DEMO_REQUESTS_PER_MINUTE = "2"
CLEARPAY_DEMO_REQUESTS_PER_DAY = "60"
```

The hosted profile leaves `DATABASE_URL` unset so startup initialises the bundled app's SQLite schema. The 35-second browser-session cooldown limits consecutive demo submissions. The shared limits admit at most two runs per rolling minute and 60 per rolling day per process, including across workspaces. These counts reset when the process restarts. Provider limits also depend on token usage and requests from outside the app, so HTTP 429 remains possible.

## Storage and submission checks

Community Cloud does not guarantee persistence of local files across restarts or redeployments. A missing SQLite file is recreated, with fresh procurement data when a workspace is opened. Existing approvals and history may be lost. Download the reconciliation JSON for any demo run you need to retain. Use synthetic invoices and keep workspace URLs private. [Streamlit local SQLite persistence](https://docs.streamlit.io/develop/concepts/connections/connecting-to-data#a-simple-starting-point---using-a-local-sqlite-database)

For hosted verification use a fresh workspace. Run A and then B. Confirm one approval and one duplicate block. Run C1 and C2 in the same workspace. Confirm C1 approves INR 60,000 and C2 blocks overbilling without changing remaining capacity from INR 40,000. Inspect the original A result in the dashboard and download its JSON. Check procurement balances after both approvals.

## Troubleshooting

| Symptom | Action |
| --- | --- |
| Repository or branch absent | Check private GitHub access and enter `PranadPranshu/ClearPay`, `main` and `app.py` manually. |
| Build fails | Inspect the Community Cloud logs for the first dependency or import error. Verify Python 3.12 and repository-root `requirements.txt`. |
| Secrets missing or invalid | Check that keys are top-level TOML entries in Streamlit app secrets and that the placeholder values were replaced. |
| HTTP 429 | Pause submissions and check the Groq usage and limits page. Gemini fallback can handle an eligible Groq failure within the extraction budget. |
| HTTP 504 or timeout | Inspect the run’s provider attempts. A failed run creates no approval. Retry after the cooldown. |
| Public link redirects to sign-in | Check the app’s Sharing settings from the owner account and retest signed out. |
| Workspace link unavailable after restart | Start a fresh demo workspace. Hosting may have discarded the earlier local SQLite file. |
