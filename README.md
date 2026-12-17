# DeltaGuard — Pre-Trade Risk & Volatility Guard

Full-stack FastAPI + Vanilla JS hackathon prototype integrated with **Delta Exchange India** (`https://api.india.delta.exchange`) REST v2 APIs.

## Core Capabilities
- **Live Delta Market & L2 Depth:** Fetches `/v2/tickers/{symbol}`, `/v2/products/{symbol}`, `/v2/l2orderbook/{symbol}`, and optional authenticated `/v2/positions/margined`.
- **Quantitative Risk Engine (`model_engine.py`):**
  - Walks live Level-2 orderbook depth to compute VWAP fill price and slippage (bps).
  - Computes Parkinson 24h volatility / Options IV, 1-day 95% Parametric VaR, funding rate cost, and isolated liquidation distance.
  - Outputs a deterministic decision: **`PLACE` | `RESIZE` | `HEDGE` | `BLOCK`**.
  - Generates plain-language trader explanations (with optional OpenAI-compatible LLM enhancement and automatic deterministic fallback).
- **Safe Order Construction & HMAC-SHA256 Signing (`delta_client.py`):**
  - Implements Delta Exchange v2 HMAC-SHA256 signature (`method + timestamp + path + query_string + payload`).
  - Defaults to `DRY_RUN=true`: returns the exact `/v2/orders` payload + signed header preview without risking real funds.
  - When `DRY_RUN=false` and credentials are configured, submits the order to `POST /v2/orders`.
- **Interactive Judge Dashboard (`/`):** Real-time market strip, L2 depth ladder, stress-test presets, and copyable `/v2/orders` JSON output.

## Quick Start

1. Configure `.env` (already initialized with safe defaults from `.env.example`):
   ```env
   DELTA_BASE_URL=https://api.india.delta.exchange
   DELTA_API_KEY=
   DELTA_API_SECRET=
   DRY_RUN=true
   ```
2. Run tests:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
3. Start the web app:
   ```powershell
   .\.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000 --reload
   ```
4. Open `http://127.0.0.1:8000` for the web dashboard or `http://127.0.0.1:8000/docs` for Swagger UI.
