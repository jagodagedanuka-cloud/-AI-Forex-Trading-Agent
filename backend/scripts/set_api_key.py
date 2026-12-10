"""Generate the API key + JWT secret and write backend/.env. Prints the API key ONCE (enter it in the app)."""
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from afa.security import hash_api_key, new_api_key  # noqa: E402

env = Path(__file__).resolve().parents[1] / ".env"
lines = {}
if env.exists():
    for ln in env.read_text().splitlines():
        if "=" in ln and not ln.startswith("#"):
            k, v = ln.split("=", 1)
            lines[k] = v
key = new_api_key()
lines["AFA_API_KEY_HASH"] = hash_api_key(key)
lines["JWT_SECRET"] = lines.get("JWT_SECRET") or secrets.token_urlsafe(48)
for k, v in {"DATABASE_URL": "sqlite:///afa.db", "NEWS_API_URL": "https://nfs.faireconomy.media/ff_calendar_thisweek.json",
             "MT5_PATH": "", "MT5_LOGIN": "", "MT5_PASSWORD": "", "MT5_SERVER": "", "ALLOW_ORIGINS": ""}.items():
    lines.setdefault(k, v)
env.write_text("\n".join(f"{k}={v}" for k, v in lines.items()) + "\n")
print("\n=== YOUR APP API KEY (shown once, store it safely) ===\n" + key + "\n")
print("Wrote", env, "- MT5 credentials are optional: if your terminal is already logged in to IC Markets leave them empty.")
