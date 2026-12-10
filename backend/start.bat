@echo off
cd /d %~dp0
if exist certs\fullchain.pem (
  .venv\Scripts\python.exe -m uvicorn afa.main:app --host 0.0.0.0 --port 8443 --ssl-keyfile certs\privkey.pem --ssl-certfile certs\fullchain.pem
) else (
  echo No certs\ folder: serving on 127.0.0.1 only - put Caddy/Cloudflare Tunnel in front for HTTPS.
  .venv\Scripts\python.exe -m uvicorn afa.main:app --host 127.0.0.1 --port 8000
)
