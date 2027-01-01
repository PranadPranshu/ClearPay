"""Check Groq account model access with a minimal non-document request."""
import json
import os
from tomllib import load

import httpx

from core.config import LOCAL_SECRETS_PATH


def main() -> None:
    settings = {}
    if LOCAL_SECRETS_PATH.exists():
        with LOCAL_SECRETS_PATH.open("rb") as file:
            settings = load(file)
    key = (os.environ.get("GROQ_API_KEY") or settings.get("GROQ_API_KEY") or "").strip()
    model = (os.environ.get("GROQ_MODEL") or settings.get("GROQ_MODEL") or "qwen/qwen3.8-27b").strip()
    if not key:
        raise SystemExit("Groq authentication check blocked: GROQ_API_KEY is unset.")
    try:
        with httpx.Client(
            base_url="https://api.groq.com/openai/v1", timeout=15,
            headers={"Authorization": f"Bearer {key}"}, follow_redirects=False,
        ) as client:
            listing = client.get("models")
            print("Catalogue HTTP status:", listing.status_code, flush=True)
            if listing.status_code != 200:
                raise SystemExit(1)
            models = sorted(item["id"] for item in listing.json()["data"])
            print("Models returned by account catalogue:", ", ".join(models), flush=True)
            if model not in models:
                raise SystemExit("Configured model is absent from this account catalogue.")
            reply = client.post("chat/completions", json={
                "model": model,
                "messages": [{"role": "user", "content": 'Return the JSON object {"probe":"ok"}.'}],
                "response_format": {"type": "json_object"},
                "max_completion_tokens": 64,
                **({"reasoning_effort": "none"} if model == "qwen/qwen3.8-27b" else {}),
            })
            print("JSON probe HTTP status:", reply.status_code, flush=True)
            print("Provider rate headers:", {
                name: value for name, value in reply.headers.items()
                if name.startswith("x-ratelimit-") or name == "retry-after"
            }, flush=True)
            if reply.status_code != 200:
                raise SystemExit(1)
            payload = reply.json()
            valid = json.loads(payload["choices"][0]["message"]["content"]) == {"probe": "ok"}
            print("Response model:", payload.get("model"), "Expected JSON received:", valid)
            if not valid:
                raise SystemExit(1)
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as error:
        raise SystemExit(f"Groq access check failed ({type(error).__name__}).") from None


if __name__ == "__main__":
    main()
