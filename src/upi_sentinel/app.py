from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from pathlib import Path
import random
from typing import Any

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from upi_sentinel.engine import FraudDetectionEngine
from upi_sentinel.schemas import ExecutionMode, InterventionRequest, TransactionEvent
from upi_sentinel.simulator import (
    SCENARIO_CATALOG,
    build_scenario_events,
    generate_random_legit_event,
    seed_baseline_traffic,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
STATIC_DIR = PROJECT_ROOT / "static"


class ConnectionManager:
    def __init__(self) -> None:
        self.active: list[WebSocket] = []

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self.active.append(ws)

    def disconnect(self, ws: WebSocket) -> None:
        if ws in self.active:
            self.active.remove(ws)

    async def broadcast(self, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in self.active:
            try:
                await ws.send_json(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


def create_app(
    db_path: Path | None = None,
    model_path: Path | None = None,
    seed_on_start: bool = True,
    enable_background_stream: bool = False,
) -> FastAPI:
    resolved_db = db_path or (PROJECT_ROOT / "artifacts" / "sentinel.db")
    resolved_model = model_path or (PROJECT_ROOT / "artifacts" / "model_bundle.joblib")

    engine = FraudDetectionEngine(db_path=resolved_db, model_path=resolved_model)
    ws_manager = ConnectionManager()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if seed_on_start and engine.store.metrics_summary()["total_evaluated"] == 0:
            seed_baseline_traffic(engine)

        bg_task: asyncio.Task | None = None
        if enable_background_stream:
            async def _stream_loop():
                while True:
                    await asyncio.sleep(random.uniform(3.0, 5.5))
                    if ws_manager.active:
                        ev = generate_random_legit_event()
                        res = engine.evaluate(ev)
                        await ws_manager.broadcast(
                            {"type": "assessment", "data": res.model_dump(mode="json")}
                        )

            bg_task = asyncio.create_task(_stream_loop())

        yield
        if bg_task is not None:
            bg_task.cancel()

    app = FastAPI(
        title="UPI Sentinel — Real-Time Fraud Detection & Intervention",
        version="0.1.0",
        lifespan=lifespan,
    )
    app.state.engine = engine
    app.state.ws_manager = ws_manager

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "service": "upi-sentinel"}

    @app.get("/api/v1/scenarios")
    async def list_scenarios() -> list[dict[str, str]]:
        return SCENARIO_CATALOG

    @app.get("/api/v1/transactions")
    async def list_transactions(limit: int = Query(default=40, ge=1, le=200)):
        return [t.model_dump(mode="json") for t in engine.store.list_transactions(limit=limit)]

    @app.post("/api/v1/transactions/evaluate")
    async def evaluate_transaction(event: TransactionEvent):
        assessment = engine.evaluate(event)
        await ws_manager.broadcast(
            {"type": "assessment", "data": assessment.model_dump(mode="json")}
        )
        return assessment.model_dump(mode="json")

    @app.post("/api/v1/transactions/{transaction_id}/intervene")
    async def intervene_transaction(transaction_id: str, req: InterventionRequest):
        try:
            updated = engine.intervene(transaction_id, req)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        await ws_manager.broadcast(
            {"type": "intervention", "data": updated.model_dump(mode="json")}
        )
        return updated.model_dump(mode="json")

    @app.post("/api/v1/simulate/{scenario}")
    async def simulate_scenario(
        scenario: str,
        execution_mode: ExecutionMode = Query(default=ExecutionMode.PRE_EXEC),
    ):
        try:
            events = build_scenario_events(scenario, execution_mode=execution_mode)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        assessments = []
        for ev in events:
            res = engine.evaluate(ev)
            assessments.append(res.model_dump(mode="json"))
            await ws_manager.broadcast({"type": "assessment", "data": assessments[-1]})
        return {"scenario": scenario, "assessments": assessments}

    @app.get("/api/v1/graph")
    async def get_graph(limit: int = Query(default=35, ge=5, le=100)):
        return engine.get_graph_snapshot(limit=limit)

    @app.get("/api/v1/watchlist")
    async def get_watchlist():
        return engine.store.list_watchlist()

    @app.get("/api/v1/metrics")
    async def get_metrics():
        return engine.get_metrics()

    @app.websocket("/ws/stream")
    async def websocket_stream(ws: WebSocket):
        await ws_manager.connect(ws)
        try:
            recent = [t.model_dump(mode="json") for t in engine.store.list_transactions(limit=25)]
            await ws.send_json({"type": "snapshot", "data": recent})
            while True:
                # Keep connection alive; ignore client pings
                await ws.receive_text()
        except WebSocketDisconnect:
            ws_manager.disconnect(ws)
        except Exception:
            ws_manager.disconnect(ws)

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

        @app.get("/")
        async def index():
            return FileResponse(str(STATIC_DIR / "index.html"))

        @app.get("/deck")
        async def deck():
            return FileResponse(str(STATIC_DIR / "deck.html"))

    return app


app = create_app(enable_background_stream=True)
