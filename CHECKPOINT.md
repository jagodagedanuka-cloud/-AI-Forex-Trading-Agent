# CHECKPOINT (saved 2026-12-04)

Project root: /home/claude/build/AI_Forex_Trading_Agent
(NOT /home/claude/AI_Forex_Trading_Agent - that is an older, inconsistent backend from earlier sessions; left untouched
except that its tests/helpers.py was accidentally overwritten and could not be restored.)

## DONE and verified (84 pytest tests pass: `cd backend && python3 -m pytest tests -q`)
- backend/afa: config, models, structure (HH/HL/LH/LL/BOS/CHoCH/MSS, non-repainting), liquidity (levels, sweep vs breakout),
  displacement (3-candle ATR), fvg, engine (8-stage multi-TF workflow, structure SL, TP1-3, RR), risk (lot size, split),
  health (stale/spread/closed), news (configurable API, honest disconnected state), execution (manual approval,
  idempotency, 11 steps, demo/live guard), analytics, backtest (no look-ahead, costs, OOS), security (PBKDF2 key + JWT,
  rate limiter), broker abstraction + real MT5 client.
- Written but NOT runnable here (packages missing in sandbox): afa/db.py (SQLAlchemy), afa/main.py (FastAPI), afa/mt5_client.py
  (needs Windows+MT5). Only syntax-checked (py_compile).
- scripts/set_api_key.py, requirements.txt.

## ALSO DONE (second session)
- deploy/windows (install.ps1, Caddyfile), backend/start.bat, .github/workflows/build-apk.yml, android/ project (10 screens, ~985 lines Kotlin,
  uncompiled), backend/tests/test_api.py (skipped locally), README.md, .gitignore, final zip.

## REMAINING (needs a machine with network/Android SDK)
1. Run the GitHub Actions workflow -> fix any Kotlin/Gradle compile errors -> obtain app-debug.apk / app-release.apk.
2. Run backend on Windows with real MT5 DEMO account; exercise mt5_client.py; run tests/test_api.py in an env with fastapi/sqlalchemy.
3. Backtest on real IC Markets history before any live use.
