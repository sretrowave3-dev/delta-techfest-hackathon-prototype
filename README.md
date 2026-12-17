# STRYKE ----delta-techfest-hackathon-prototype
Delta Exchange × Techfest hackathon prototype blueprint
# [Stryke] — Live AI Trading & Risk Co-Pilot for Delta Exchange

> **One-Line Pitch:** An interactive, real-time AI web app built on Delta Exchange's live APIs that analyzes live market conditions, explains risk in plain language, and dynamically places, resizes, hedges, or blocks orders—zero scripted outputs.

- **Live Web App:** `[https://your-live-app-url.vercel.app]`
- **Repository:** `[https://github.com/your-username/your-repo]`
- **Tech Stack:** Python (FastAPI, `httpx`, Pydantic) • React / Next.js • Delta Exchange REST API v2

---

## 1. The Problem & Core User Journey

Crypto derivatives traders on Delta Exchange face fast-moving volatility, thin order-book pockets, and sudden liquidation risks. Most tools only show raw charts and leave traders to calculate position sizing, skew, or hedge ratios manually under pressure.

**[Stryke]** runs one complete, end-to-end trader journey live on Delta Exchange's real APIs:

1. **Trader Action:** The trader selects a Delta Exchange contract (e.g., `BTCUSD` perpetual or a short-dated option), enters a position size, side, and personal risk limit on the web app.
2. **Live Market Ingestion:** The backend queries Delta Exchange's live REST APIs using HMAC-SHA256 authentication to pull real-time mark price, L2 order-book depth, funding/IV, and liquidity metrics.
3. **Real-Time AI Evaluation:** Our model engine processes the live market snapshot alongside the trader's parameters—detecting abnormal risk, slippage, or volatility regimes—and generates a plain-language explanation of *why* the setup is safe or risky.
4. **Actionable Order Decision:** The system outputs a concrete action—**`PLACE`**, **`RESIZE`**, **`HEDGE`**, or **`BLOCK`**—and builds a valid, signed Delta Exchange `/v2/orders` payload ready for one-click execution (running safely in `DRY_RUN=true` mode by default so no real funds are risked during demos).

---

## 2. Architecture & Delta API Integration

The prototype is built to be lightweight, modular, and directly shippable without heavy infrastructure.

### Delta Exchange Endpoints Used
- `GET /v2/tickers` & `GET /v2/products` — Fetches live mark price, spot price, contract specs, and implied volatility.
- `GET /v2/l2orderbook/{symbol}` — Reads real-time bid/ask depth to estimate slippage and liquidity health.
- `GET /v2/positions/margined` — Checks open exposure when evaluating hedge or resize actions.
- `POST /v2/orders` — Constructs and signs the exact order payload using HMAC-SHA256 (`api-key`, `timestamp`, `signature`). With `DRY_RUN=true`, the payload is validated and returned to the UI without submitting live funds; flipping `DRY_RUN=false` submits directly to Delta.

### Repository Structure
```text
.
├── backend/
│   ├── main.py            # FastAPI app, CORS, /health, and /api/evaluate routes
│   ├── delta_client.py    # Async httpx client with HMAC-SHA256 request signing
│   ├── model_engine.py    # Live AI/risk scoring & plain-language reasoning engine
│   ├── schemas.py         # Pydantic request/response contracts
│   └── requirements.txt   # Python dependencies
├── frontend/
│   ├── src/               # Interactive trader dashboard, controls, & live charts
│   └── package.json       # Frontend dependencies
├── .env.example           # Required environment variables template
└── README.md              # Project documentation & Delta value case

```

---

## 3. Quick Start (Runnable Prototype)

1. Copy `.env.example` to `.env` and configure your Delta Exchange credentials (`DRY_RUN=true` by default):
   ```env
   DELTA_BASE_URL=https://api.india.delta.exchange
   DELTA_API_KEY=
   DELTA_API_SECRET=
   DRY_RUN=true
   ```
2. Create a virtual environment and install dependencies:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\python.exe -m pip install -r requirements.txt
   ```
3. Run unit and FastAPI integration tests:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
4. Start the full-stack FastAPI server & interactive dashboard:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
   ```
5. Open `http://127.0.0.1:8000` for the web UI or `http://127.0.0.1:8000/docs` for Swagger API docs.
