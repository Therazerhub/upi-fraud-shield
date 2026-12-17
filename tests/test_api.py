from pathlib import Path

from fastapi.testclient import TestClient

from upi_sentinel.app import create_app


def test_api_evaluate_intervene_simulate_and_websocket(tmp_path: Path):
    app = create_app(
        db_path=tmp_path / "api_test.db",
        model_path=tmp_path / "api_model.joblib",
        seed_on_start=True,
        enable_background_stream=False,
    )

    with TestClient(app) as client:
        # Health
        h = client.get("/health")
        assert h.status_code == 200
        assert h.json()["status"] == "ok"

        # Metrics & Model telemetry
        m = client.get("/api/v1/metrics")
        assert m.status_code == 200
        data = m.json()
        assert data["model"]["roc_auc"] >= 0.95
        assert data["total_evaluated"] >= 4

        # Simulate screen-share scam in pre_exec
        sim = client.post("/api/v1/simulate/screen_share_scam?execution_mode=pre_exec")
        assert sim.status_code == 200
        sim_data = sim.json()
        assert len(sim_data["assessments"]) >= 1
        last = sim_data["assessments"][-1]
        assert last["decision"] == "BLOCK_AND_FREEZE"
        assert "SCREEN_SHARE_ACTIVE" in last["reason_codes"]

        # Evaluate custom transaction
        eval_resp = client.post(
            "/api/v1/transactions/evaluate",
            json={
                "sender_vpa": "razer@okaxis",
                "beneficiary_vpa": "zomato@okicici",
                "amount": 480.0,
                "device": {"device_id": "dev-razer-01"},
                "location": {"lat": 19.076, "lon": 72.8777, "city": "Mumbai"},
            },
        )
        assert eval_resp.status_code == 200
        tx_id = eval_resp.json()["transaction_id"]

        # Intervene on evaluated transaction
        int_resp = client.post(
            f"/api/v1/transactions/{tx_id}/intervene",
            json={"action": "MARK_FALSE_POSITIVE", "notes": "Verified user"},
        )
        assert int_resp.status_code == 200
        assert int_resp.json()["intervention_status"] == "CLEARED_FALSE_POSITIVE"

        # Graph endpoint
        g = client.get("/api/v1/graph")
        assert g.status_code == 200
        assert "nodes" in g.json() and "edges" in g.json()

        # WebSocket receives live assessment on simulate
        with client.websocket_connect("/ws/stream") as ws:
            hello = ws.receive_json()
            assert hello["type"] == "snapshot"
            client.post("/api/v1/simulate/impossible_travel")
            msg1 = ws.receive_json()
            msg2 = ws.receive_json()
            assert msg1["type"] == "assessment"
            assert msg2["type"] == "assessment"
            assert msg2["data"]["risk_score"] >= 70.0
