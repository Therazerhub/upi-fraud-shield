# UPI Sentinel — Real-Time UPI Fraud Detection & Intervention System

> **For agentic workers:** Implementing autonomously per user authorization (`superpowers:test-driven-development`).

**Goal:** Build an advanced, real-time UPI fraud detection and pre/post-execution intervention system analyzing all 6 signal dimensions (transaction patterns, device info, velocity, beneficiary behavior, location/contextual signals, and historical behavior) backed by a trained ML ensemble, real-time graph mule-ring detector, SQLite persistence, FastAPI + WebSocket API, and a monochrome tactical Command Center UI.

**Architecture:**
- `schemas.py`: Strict Pydantic v2 contracts for incoming UPI transaction events (`pre_exec` and `post_exec` modes), 6-dimension signal scores, ML attribution, intervention decisions (`ALLOW`, `CHALLENGE`, `HOLD_AND_VERIFY`, `BLOCK_AND_FREEZE`), and analyst feedback.
- `db.py`: SQLite WAL-mode store persisting transactions, per-user Welford behavioral baselines, VPA/device watchlists, and intervention audit logs.
- `graph.py`: In-memory directed/bipartite transaction graph tracking `sender -> beneficiary` and `device -> sender` edges in sliding windows to detect mule-ring fan-in, rapid pass-through chains, and device farms.
- `signals.py`: 6-dimension feature & heuristic signal extractor computing 20+ normalized features (amount z-score, structuring/micro-probe detection, geo-velocity km/h, impossible travel, VPN/emulator/screen-share flags, SIM-swap recency, velocity 1m/5m/1h/24h, beneficiary novelty & risk).
- `ml_engine.py`: Generates a realistic 12,000-row labeled UPI dataset covering 7 fraud typologies + normal traffic, trains a calibrated `HistGradientBoostingClassifier` + `IsolationForest` anomaly ensemble, persists to `artifacts/model_bundle.joblib`, and provides sub-10ms inference + top feature attributions.
- `engine.py`: Hybrid Risk Orchestrator fusing ML probability, IsolationForest anomaly score, 6-dimension signal scores, graph mule-ring score, and watchlist overrides into deterministic pre/post-execution decisions and reason codes.
- `app.py` + `static/`: FastAPI server with REST endpoints (`/api/v1/transactions/evaluate`, `/api/v1/transactions/{id}/intervene`, `/api/v1/graph`, `/api/v1/metrics`, `/api/v1/simulate/{scenario}`), WebSocket `/ws/stream`, and an interactive monochrome Command Center UI.

**Tech Stack:** Python 3.14, FastAPI, Uvicorn, Pydantic v2, scikit-learn, NumPy, Pandas, SQLite (WAL), WebSockets, Vanilla HTML/CSS/JS (monochrome tactical UI).

---

### Task 1: Project Scaffolding & Schemas (`pyproject.toml`, `schemas.py`)
- Write `tests/test_schemas.py` validating `TransactionEvent`, `ExecutionMode`, `Decision`, and `SignalBreakdown` validation rules (positive amounts, valid lat/lon bounds, default timestamps).
- Verify failure, implement `src/upi_sentinel/schemas.py` and `pyproject.toml`, verify pass.

### Task 2: Real-Time Transaction Graph & 6-Dimension Signal Extractor (`graph.py`, `signals.py`)
- Write `tests/test_signals_and_graph.py` testing:
  - Impossible travel geo-velocity calculation (>900 km/h between consecutive txns).
  - Micro-probe + large drain velocity pattern (₹1–₹10 probe followed within 5m by ≥₹10,000).
  - Mule-ring fan-in detection (≥4 distinct senders to 1 VPA in 15m) & shared-device farm detection.
  - Device risk (new device + rooted/emulator + SIM swap + active screen-share/call).
  - Structuring / round-amount & odd-hour deviation vs user baseline.
- Verify failure, implement `graph.py` and `signals.py`, verify pass.

### Task 3: ML Ensemble Trainer & Explainability (`ml_engine.py`)
- Write `tests/test_ml_engine.py` testing synthetic dataset generation (7 fraud typologies), model training & persistence, evaluation metrics (ROC-AUC ≥ 0.95), sub-20ms single-sample inference, and feature attribution output.
- Verify failure, implement `ml_engine.py`, train & save `artifacts/model_bundle.joblib`, verify pass.

### Task 4: SQLite Store & Hybrid Risk/Intervention Engine (`db.py`, `engine.py`)
- Write `tests/test_engine_intervention.py` testing:
  - Legitimate baseline transaction → `ALLOW`.
  - Suspicious medium-risk transaction → `CHALLENGE` (pre-exec) → step-up approval transitions to `APPROVED_AFTER_CHALLENGE`.
  - High-risk social engineering / SIM-swap drain → `BLOCK_AND_FREEZE` (pre-exec blocks; post-exec triggers `POST_EXEC_FREEZE_ALERT`).
  - Analyst feedback (`CONFIRMED_FRAUD`) adds beneficiary VPA to watchlist and subsequent txns to that VPA are blocked.
  - Idempotency on `transaction_id`.
- Verify failure, implement `db.py` and `engine.py`, verify pass.

### Task 5: Simulator, FastAPI Backend & WebSocket Stream (`simulator.py`, `app.py`)
- Write `tests/test_api.py` using `httpx` / `TestClient` testing health, `/api/v1/transactions/evaluate`, `/api/v1/transactions/{id}/intervene`, `/api/v1/simulate/{scenario}`, `/api/v1/graph`, `/api/v1/metrics`, and WebSocket `/ws/stream`.
- Verify failure, implement `simulator.py` and `app.py`, verify pass.

### Task 6: Monochrome Tactical Command Center UI (`static/`) & Live Browser Verification
- Build `static/index.html`, `static/styles.css`, `static/app.js` with:
  - Live WebSocket stream with risk tier badges, latency in ms, and 6-signal mini-bars.
  - Attack Studio (7 one-click fraud scenarios + custom transaction form + Pre-Exec / Post-Exec toggle).
  - Deep-Dive Inspector (6-dimension breakdown, ML + rule attributions, geo-jump, device diff, and live Intervention buttons).
  - Interactive Mule Network Graph (SVG) & Model Telemetry bar.
- Start live Uvicorn server on port `8090`, verify with `curl`, run full `pytest`, and capture desktop screenshots via `browser_exec` to visually verify the rendered UI.
