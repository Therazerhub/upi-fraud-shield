from __future__ import annotations

import json
from pathlib import Path
import sqlite3
from typing import Any

from upi_sentinel.schemas import RiskAssessment


class SentinelStore:
    """SQLite WAL-mode persistence for evaluated transactions, watchlists, and audit logs."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL;")
        self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS transactions (
                transaction_id TEXT PRIMARY KEY,
                sender_vpa TEXT NOT NULL,
                beneficiary_vpa TEXT NOT NULL,
                amount REAL NOT NULL,
                execution_mode TEXT NOT NULL,
                risk_score REAL NOT NULL,
                decision TEXT NOT NULL,
                intervention_status TEXT NOT NULL,
                timestamp TEXT NOT NULL,
                payload_json TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_tx_timestamp ON transactions(timestamp DESC);

            CREATE TABLE IF NOT EXISTS watchlist (
                entity_id TEXT PRIMARY KEY,
                entity_type TEXT NOT NULL,
                reason TEXT NOT NULL,
                added_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS intervention_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                transaction_id TEXT NOT NULL,
                action TEXT NOT NULL,
                analyst_id TEXT NOT NULL,
                notes TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            """
        )
        self._conn.commit()

    def get_transaction(self, transaction_id: str) -> RiskAssessment | None:
        row = self._conn.execute(
            "SELECT payload_json FROM transactions WHERE transaction_id = ?",
            (transaction_id,),
        ).fetchone()
        if not row:
            return None
        return RiskAssessment.model_validate_json(row["payload_json"])

    def save_transaction(self, assessment: RiskAssessment) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO transactions (
                transaction_id, sender_vpa, beneficiary_vpa, amount,
                execution_mode, risk_score, decision, intervention_status,
                timestamp, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                assessment.transaction_id,
                assessment.sender_vpa,
                assessment.beneficiary_vpa,
                assessment.amount,
                assessment.execution_mode.value,
                assessment.risk_score,
                assessment.decision.value,
                assessment.intervention_status,
                assessment.timestamp.isoformat(),
                assessment.model_dump_json(),
            ),
        )
        self._conn.commit()

    def list_transactions(self, limit: int = 50) -> list[RiskAssessment]:
        rows = self._conn.execute(
            "SELECT payload_json FROM transactions ORDER BY rowid DESC LIMIT ?",
            (limit,),
        ).fetchall()
        return [RiskAssessment.model_validate_json(r["payload_json"]) for r in rows]

    def add_watchlist(self, entity_id: str, entity_type: str, reason: str, added_at: str) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO watchlist (entity_id, entity_type, reason, added_at)
            VALUES (?, ?, ?, ?)
            """,
            (entity_id, entity_type, reason, added_at),
        )
        self._conn.commit()

    def is_watchlisted(self, *entity_ids: str) -> bool:
        if not entity_ids:
            return False
        placeholders = ",".join("?" for _ in entity_ids)
        row = self._conn.execute(
            f"SELECT 1 FROM watchlist WHERE entity_id IN ({placeholders}) LIMIT 1",
            tuple(entity_ids),
        ).fetchone()
        return row is not None

    def list_watchlist(self) -> list[dict[str, Any]]:
        rows = self._conn.execute(
            "SELECT entity_id, entity_type, reason, added_at FROM watchlist ORDER BY added_at DESC"
        ).fetchall()
        return [dict(r) for r in rows]

    def record_audit(
        self,
        transaction_id: str,
        action: str,
        analyst_id: str,
        notes: str,
        created_at: str,
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO intervention_audit (transaction_id, action, analyst_id, notes, created_at)
            VALUES (?, ?, ?, ?, ?)
            """,
            (transaction_id, action, analyst_id, notes, created_at),
        )
        self._conn.commit()

    def metrics_summary(self) -> dict[str, Any]:
        row = self._conn.execute(
            """
            SELECT
                COUNT(*) AS total,
                SUM(CASE WHEN decision IN ('BLOCK_AND_FREEZE', 'POST_EXEC_FREEZE_ALERT') THEN 1 ELSE 0 END) AS blocked_count,
                SUM(CASE WHEN decision IN ('CHALLENGE', 'HOLD_AND_VERIFY', 'POST_EXEC_ALERT') THEN 1 ELSE 0 END) AS challenged_count,
                SUM(CASE WHEN decision = 'ALLOW' THEN 1 ELSE 0 END) AS allowed_count,
                SUM(CASE WHEN decision IN ('BLOCK_AND_FREEZE', 'POST_EXEC_FREEZE_ALERT', 'HOLD_AND_VERIFY') THEN amount ELSE 0 END) AS prevented_inr,
                AVG(latency_ms) AS avg_latency_ms
            FROM (
                SELECT
                    decision,
                    amount,
                    json_extract(payload_json, '$.latency_ms') AS latency_ms
                FROM transactions
            )
            """
        ).fetchone()
        wl_count = self._conn.execute("SELECT COUNT(*) AS c FROM watchlist").fetchone()["c"]
        return {
            "total_evaluated": int(row["total"] or 0),
            "blocked_count": int(row["blocked_count"] or 0),
            "challenged_count": int(row["challenged_count"] or 0),
            "allowed_count": int(row["allowed_count"] or 0),
            "prevented_inr": round(float(row["prevented_inr"] or 0.0), 2),
            "avg_latency_ms": round(float(row["avg_latency_ms"] or 0.0), 2),
            "watchlist_count": int(wl_count or 0),
        }
