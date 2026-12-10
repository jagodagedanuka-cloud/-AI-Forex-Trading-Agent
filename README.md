# AI Forex Trading Agent

Android app + Python/FastAPI backend that analyses XAUUSD, GBPUSD, EURUSD and AUDUSD live from your **IC Markets MetaTrader 5**
terminal, finds liquidity-sweep → displacement → FVG setups, computes structure-based SL / TP1-3 and position size, and lets you
**approve each trade manually**. Nothing is ever sent to MT5 without your tap on *APPROVE TRADE*.

```
Android app ──HTTPS/WSS──► FastAPI backend ──MetaTrader5 pkg──► MT5 terminal (Windows VPS) ──► IC Markets
```

## HONEST STATUS (read first)

| Item | Status |
|---|---|
| Strategy engine, risk, execution flow, news filter, analytics, backtester, auth utils | Implemented, **84 automated tests pass** (`cd backend && python -m pytest tests -q`) |
| FastAPI app (`afa/main.py`), SQLAlchemy store (`afa/db.py`), `tests/test_api.py` | Implemented, **not executed** in the authoring sandbox (packages unavailable). Run in CI / after install. |
| MT5 client (`afa/mt5_client.py`) | Implemented against the official MetaTrader5 API, **never run against a real terminal** (Windows-only). Test on a DEMO account first. |
| Android app (10 screens) | Source complete (Kotlin/Compose/Material 3/MVVM/Retrofit/OkHttp WS/Room/EncryptedSharedPreferences). **Never compiled** – the authoring sandbox had no Android SDK or Maven access. Expect to fix small compile errors on first build. |
| `app-debug.apk` / `app-release.apk` | **Do not exist yet.** Build them with the GitHub Actions workflow below. |
| Profitability | **Unknown.** No backtest on real broker data has been run. Do not trade live on the strength of this project; forward-test on demo. |

## 1. Build the APK (no Android Studio needed)
1. Create a GitHub repository and push this folder (the workflow is `.github/workflows/build-apk.yml`).
2. Actions tab → *Build Android APK* → run. It runs backend tests, Android unit tests, `assembleDebug`, `assembleRelease`, and uploads
   `app-debug.apk` and `app-release.apk` as the **apks** artifact.
3. If it reports Kotlin/Gradle errors, paste them back to me and I will fix them.
Signing: a throw-away key is generated per run. For updatable releases add repo secrets `KEYSTORE_BASE64`, `KEYSTORE_PASSWORD`,
`KEY_ALIAS`, `KEY_PASSWORD`. Locally: install Gradle 8.11+, JDK 17, Android SDK 35, then `cd android && gradle assembleDebug`.

**Install on phone:** copy the APK to the phone, open it, allow "Install unknown apps" for your file manager/browser, install.
Package: `com.smarttrading.aiforexagent`, minSdk 26.

## 2. Deploy the backend (Windows VPS or PC)
1. Install MetaTrader 5 from IC Markets, log in to your **demo** account first, enable *Tools ▸ Options ▸ Expert Advisors ▸ Allow algorithmic trading*.
   Add the four symbols to Market Watch (suffixes such as `.a`/`m` are auto-detected).
2. Install Python 3.11+ (64-bit). In elevated PowerShell: `deploy\windows\install.ps1` (venv, dependencies, tests, creates `.env`, scheduled task).
   It prints your **API key once** – enter it in the app. Only a PBKDF2 hash is stored.
3. HTTPS is mandatory (the app refuses `http://`): either put `fullchain.pem`/`privkey.pem` into `backend\certs\` (served on 8443), or run Caddy
   (`deploy\windows\Caddyfile`, automatic Let's Encrypt) / a Cloudflare Tunnel in front of `127.0.0.1:8000`.
4. Economic calendar: `NEWS_API_URL` in `.env` (default: a free public weekly JSON feed; set `NEWS_API_KEY` for keyed providers). If the feed is down the app
   shows *calendar disconnected – news protection NOT active*.
5. In the app: Settings ▸ Backend URL + API key ▸ *Save & connect*.

MT5 login/password are optional `.env` values (`MT5_LOGIN`, `MT5_PASSWORD`, `MT5_SERVER`); leave empty to use the terminal's saved login.

## 3. Strategy as implemented
- **Structure** (D1…M5): fractal swings confirmed after `swing_n` closed candles, HH/HL/LH/LL, BOS/CHoCH on candle *closes*, MSS = CHoCH with an ATR-sized body.
  Bias BULLISH/BEARISH/NEUTRAL; conflicting D1/H4 ⇒ NEUTRAL (never forced). Non-repainting is covered by a test.
- **Liquidity**: swing highs/lows, equal highs/lows, PDH/PDL, PWH/PWL, Asia/London/NY session H/L; internal vs external. A **sweep** needs penetration > 0.05 ATR
  and a candle close back through the level within 3 bars; closing beyond without reclaim is classified as a **breakout**, not a sweep.
- **Workflow**: D1/H4 bias → H1/M30 structure & liquidity → M15 sweep monitor → M5 displacement (3 same-direction candles, ATR-normalised bodies, progressive closes,
  FVG) → FVG validity (fully mitigated = rejected) → BOS/MSS confirmation → retrace into FVG + confirming M5 close → setup. Stage/timeframe is shown in the app.
- **SL**: beyond the sweep extreme + max(0.25×ATR(M5), 2×spread). Rejected if wider than 3.5×ATR(M15), if spread > 15 % of SL, or if min-lot would exceed the risk.
- **TP**: TP1 nearest opposing M15/M30/H1 swing offering ≥ 1R; TP2 next same-side liquidity beyond TP1; TP3 H4/D1/PDH/PWH-type liquidity. If none exists it is shown as "none found" – never invented.
- **Risk**: 0.5 % default, hard cap `max_risk_pct`, lot from MT5 tick size/value, floored to volume step, commission included, never exceeds the configured risk.
- **Execution** (manual approval): validates signal → expiry → live/demo guard → fresh price & market open → price drift → SL/TP/stops level → RR → spread → lot recalculation → duplicate position →
  margin → atomic claim (idempotency) → one order per available TP (50/30/20 split) → real MT5 retcodes returned → journal. An unknown MT5 outcome is **never re-sent**.
- **Data health** blocks signals on: MT5 disconnected, no/stale tick, weekend/market closed, missing candles, abnormal spread, news window.
- **Backtest** (`POST /api/v1/backtest`): closed-candle replay, entry at next M5 open, spread + commission + slippage, SL-first on ambiguous candles, chronological in/out-of-sample split.
  Candle data only (no tick replay). Results are history, not a forecast.

## 4. Security
HTTPS-only client, API key → 12 h JWT, PBKDF2 key hash, rate limiting (global + 5/min login), validated inputs, no unauthenticated trade endpoints, OpenAPI docs disabled,
credentials in Android Keystore-backed EncryptedSharedPreferences, no secrets in source (checked by a test), live-account execution OFF by default.

## 5. Layout
`backend/afa` engine+API · `backend/tests` · `backend/scripts/set_api_key.py` · `deploy/windows` · `android` (Gradle project) · `.github/workflows/build-apk.yml`.
