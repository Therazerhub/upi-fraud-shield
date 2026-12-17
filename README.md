# UPI Sentinel — Real-Time UPI Fraud Detection & Intervention System

Autonomous real-time fraud detection and pre/post-execution intervention engine built for UPI payments.

## 6-Dimension Signal Architecture
1. **Transaction Patterns**: Online Welford z-score vs. user history, odd-hour IST activity, round-amount structuring, `COLLECT`/`MANDATE` social-engineering risk.
2. **Device Information**: Unseen device fingerprint, rooted/emulator detection, recent SIM-swap (`<=48h`), active screen-sharing & concurrent call detection.
3. **Velocity**: 1m / 5m / 1h sliding-window burst counters + ₹1–₹15 micro-probe followed by rapid high-value drain.
4. **Beneficiary & Graph Behavior**: Real-time directed transaction graph detecting mule-ring fan-in, rapid pass-through chains, shared-device farms, and lure VPAs (`kyc`, `refund`, `support`).
5. **Location & Contextual Signals**: Haversine geo-velocity (`km/h`) impossible travel detection, VPN/proxy & foreign IP flags.
6. **Historical Behavior**: Per-user rolling Welford baseline (only updated on clean `ALLOW` transactions to prevent baseline poisoning).

## Hybrid ML + Rule + Graph Engine
- **Supervised Classifier**: `HistGradientBoostingClassifier` trained on 12,000 synthetic UPI transactions across 7 fraud typologies.
- **Zero-Day Anomaly Detector**: `IsolationForest` fitted strictly on legitimate traffic.
- **Sub-10ms Inference** with per-transaction feature attributions and reason codes.
- **Pre-Exec & Post-Exec Intervention**: `ALLOW`, `CHALLENGE`, `HOLD_AND_VERIFY`, `BLOCK_AND_FREEZE`, `POST_EXEC_ALERT`, `POST_EXEC_FREEZE_ALERT`, plus live analyst feedback & VPA blacklisting.

## Quickstart
```bash
cd /home/ubuntu/upi-fraud-shield
.venv/bin/uvicorn upi_sentinel.app:app --host 0.0.0.0 --port 8090
```
Open `http://127.0.0.1:8090` for the **UPI Sentinel Command Center**.

## Tests
```bash
.venv/bin/pytest tests/ -v
```
