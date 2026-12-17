from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from typing import Any

from upi_sentinel.schemas import TransactionEvent


class TransactionGraph:
    """In-memory real-time bipartite & flow graph for mule-ring and device-farm detection."""

    def __init__(self, window_minutes: int = 60) -> None:
        self.window = timedelta(minutes=window_minutes)
        self.beneficiary_senders: dict[str, deque[tuple[datetime, str, float]]] = defaultdict(deque)
        self.sender_outflow: dict[str, deque[tuple[datetime, str, float]]] = defaultdict(deque)
        self.device_accounts: dict[str, set[str]] = defaultdict(set)
        self.edge_history: deque[dict[str, Any]] = deque(maxlen=150)

    @staticmethod
    def _ensure_utc(ts: datetime) -> datetime:
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)

    def _prune(self, dq: deque[tuple[datetime, str, float]], now: datetime) -> None:
        cutoff = now - self.window
        while dq and dq[0][0] < cutoff:
            dq.popleft()

    def record(self, event: TransactionEvent, risk_score: float = 0.0) -> None:
        now = self._ensure_utc(event.timestamp)
        b_dq = self.beneficiary_senders[event.beneficiary_vpa]
        b_dq.append((now, event.sender_vpa, event.amount))
        self._prune(b_dq, now)

        s_dq = self.sender_outflow[event.sender_vpa]
        s_dq.append((now, event.beneficiary_vpa, event.amount))
        self._prune(s_dq, now)

        self.device_accounts[event.device.device_id].add(event.sender_vpa)

        self.edge_history.append(
            {
                "transaction_id": event.transaction_id,
                "source": event.sender_vpa,
                "target": event.beneficiary_vpa,
                "device_id": event.device.device_id,
                "amount": event.amount,
                "risk_score": round(risk_score, 2),
                "timestamp": now.isoformat(),
            }
        )

    def fan_in_metrics(self, beneficiary_vpa: str, now: datetime) -> tuple[int, float]:
        now = self._ensure_utc(now)
        dq = self.beneficiary_senders.get(beneficiary_vpa)
        if not dq:
            return 0, 0.0
        self._prune(dq, now)
        cutoff_15m = now - timedelta(minutes=15)
        recent = [item for item in dq if item[0] >= cutoff_15m]
        unique_senders = len({item[1] for item in recent})
        total_amt = sum(item[2] for item in recent)
        return unique_senders, total_amt

    def pass_through_detected(self, sender_vpa: str, now: datetime) -> bool:
        """Detects rapid A -> B -> C pass-through where sender recently received funds and immediately forwards."""
        now = self._ensure_utc(now)
        inflow = self.beneficiary_senders.get(sender_vpa)
        if not inflow:
            return False
        self._prune(inflow, now)
        cutoff_10m = now - timedelta(minutes=10)
        recent_in = sum(amt for ts, _, amt in inflow if ts >= cutoff_10m)
        return recent_in >= 5000.0

    def evaluate_risk(
        self,
        sender_vpa: str,
        beneficiary_vpa: str,
        device_id: str,
        now: datetime,
    ) -> tuple[float, list[str]]:
        now = self._ensure_utc(now)
        reasons: list[str] = []
        score = 0.0

        fan_in_senders, fan_in_amt = self.fan_in_metrics(beneficiary_vpa, now)
        if fan_in_senders >= 4:
            score += 0.55
            reasons.append("MULE_RING_FAN_IN")
        elif fan_in_senders >= 2 and fan_in_amt >= 20000:
            score += 0.30
            reasons.append("ELEVATED_BENEFICIARY_FAN_IN")

        shared_accounts = len(self.device_accounts.get(device_id, set()) | {sender_vpa})
        if shared_accounts >= 3:
            score += 0.35
            reasons.append("DEVICE_FARM_SHARED")
        elif shared_accounts == 2:
            score += 0.12

        if self.pass_through_detected(sender_vpa, now):
            score += 0.25
            reasons.append("RAPID_MULE_PASS_THROUGH")

        return round(min(1.0, score), 4), reasons

    def snapshot(self, limit: int = 35) -> dict[str, Any]:
        edges = list(self.edge_history)[-limit:]
        nodes_map: dict[str, dict[str, Any]] = {}
        for edge in edges:
            src = edge["source"]
            tgt = edge["target"]
            risk = edge["risk_score"]
            if src not in nodes_map:
                nodes_map[src] = {
                    "id": src,
                    "role": "sender",
                    "max_risk": risk,
                    "tx_count": 0,
                }
            nodes_map[src]["tx_count"] += 1
            nodes_map[src]["max_risk"] = max(nodes_map[src]["max_risk"], risk)

            fan_in = len({item[1] for item in self.beneficiary_senders.get(tgt, [])})
            if tgt not in nodes_map:
                nodes_map[tgt] = {
                    "id": tgt,
                    "role": "mule_hub" if fan_in >= 3 else "beneficiary",
                    "max_risk": risk,
                    "tx_count": 0,
                }
            nodes_map[tgt]["tx_count"] += 1
            nodes_map[tgt]["max_risk"] = max(nodes_map[tgt]["max_risk"], risk)
            if fan_in >= 3:
                nodes_map[tgt]["role"] = "mule_hub"

        return {
            "nodes": list(nodes_map.values()),
            "edges": edges,
            "shared_device_clusters": {
                dev: sorted(accts)
                for dev, accts in self.device_accounts.items()
                if len(accts) >= 2
            },
        }
