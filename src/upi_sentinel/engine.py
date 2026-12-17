from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any

from upi_sentinel.db import SentinelStore
from upi_sentinel.graph import TransactionGraph
from upi_sentinel.ml_engine import FraudMLEngine
from upi_sentinel.schemas import (
    DecisionType,
    ExecutionMode,
    InterventionAction,
    InterventionRequest,
    RiskAssessment,
    TransactionEvent,
)
from upi_sentinel.signals import SignalExtractor, UserBaseline


class FraudDetectionEngine:
    """Hybrid ML + 6-Dimension Signal + Graph Mule-Ring Real-Time Risk & Intervention Engine."""

    def __init__(self, db_path: Path, model_path: Path) -> None:
        self.store = SentinelStore(db_path)
        self.ml = FraudMLEngine.load_or_train(model_path)
        self.extractor = SignalExtractor()
        self.graph = TransactionGraph(window_minutes=60)
        self.baselines: dict[str, UserBaseline] = {}

    def _get_baseline(self, sender_vpa: str) -> UserBaseline:
        if sender_vpa not in self.baselines:
            self.baselines[sender_vpa] = UserBaseline(sender_vpa=sender_vpa)
        return self.baselines[sender_vpa]

    def evaluate(self, event: TransactionEvent) -> RiskAssessment:
        # Idempotency check on transaction_id
        existing = self.store.get_transaction(event.transaction_id)
        if existing is not None:
            return existing

        t0 = time.perf_counter()
        baseline = self._get_baseline(event.sender_vpa)
        extracted = self.extractor.extract(event, baseline, self.graph)

        ml_prob, anomaly_score, ml_attrs = self.ml.predict(extracted.feature_vector)
        rule_score = extracted.signals.composite_rule_score()

        # Check watchlists (beneficiary VPA or device)
        blacklisted = self.store.is_watchlisted(
            event.beneficiary_vpa, event.device.device_id
        )

        # Hybrid risk fusion (0 - 100)
        fused = (
            ml_prob * 0.48
            + rule_score * 0.30
            + anomaly_score * 0.12
            + extracted.graph_risk_score * 0.10
        ) * 100.0

        # Hard-signal floor boosts for unmistakable fraud combinations
        if "SCREEN_SHARE_ACTIVE" in extracted.reason_codes and event.amount >= 5000:
            fused = max(fused, 84.0)
        if "IMPOSSIBLE_TRAVEL" in extracted.reason_codes and (
            "NEW_UNSEEN_DEVICE" in extracted.reason_codes or event.amount >= 10000
        ):
            fused = max(fused, 83.0)
        if "MICRO_PROBE_THEN_DRAIN" in extracted.reason_codes:
            fused = max(fused, 80.0)
        if "MULE_RING_FAN_IN" in extracted.reason_codes:
            fused = max(fused, 85.0)
        if blacklisted:
            fused = max(fused, 96.0)
            if "WATCHLIST_BLACKLISTED" not in extracted.reason_codes:
                extracted.reason_codes.insert(0, "WATCHLIST_BLACKLISTED")

        risk_score = round(min(99.9, max(1.0, fused)), 2)

        # Decision & Intervention Mapping
        if event.execution_mode == ExecutionMode.PRE_EXEC:
            if risk_score >= 82.0:
                decision = DecisionType.BLOCK_AND_FREEZE
                status = "AUTO_BLOCKED_PRE_EXEC"
            elif risk_score >= 62.0:
                decision = DecisionType.HOLD_AND_VERIFY
                status = "HELD_PENDING_REVIEW"
            elif risk_score >= 38.0:
                decision = DecisionType.CHALLENGE
                status = "STEP_UP_OTP_BIOMETRIC"
            else:
                decision = DecisionType.ALLOW
                status = "CLEARED"
        else:
            if risk_score >= 80.0:
                decision = DecisionType.POST_EXEC_FREEZE_ALERT
                status = "LIEN_FREEZE_TRIGGERED"
            elif risk_score >= 45.0:
                decision = DecisionType.POST_EXEC_ALERT
                status = "SOC_ALERT_OPEN"
            else:
                decision = DecisionType.ALLOW
                status = "SETTLED_VERIFIED"

        # Combine rule + ML attributions, dedupe by feature name
        merged_attrs = list(extracted.attributions)
        seen_f = {a.feature for a in merged_attrs}
        for a in ml_attrs:
            if a.feature not in seen_f:
                seen_f.add(a.feature)
                merged_attrs.append(a)

        latency_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        assessment = RiskAssessment(
            transaction_id=event.transaction_id,
            sender_vpa=event.sender_vpa,
            beneficiary_vpa=event.beneficiary_vpa,
            amount=event.amount,
            tx_type=event.tx_type,
            execution_mode=event.execution_mode,
            timestamp=event.timestamp,
            risk_score=risk_score,
            ml_probability=ml_prob,
            anomaly_score=anomaly_score,
            graph_risk_score=extracted.graph_risk_score,
            decision=decision,
            intervention_status=status,
            signals=extracted.signals,
            reason_codes=extracted.reason_codes,
            attributions=merged_attrs[:6],
            geo_velocity_kmh=extracted.geo_velocity_kmh,
            latency_ms=latency_ms,
            metadata={
                "city": event.location.city,
                "device_id": event.device.device_id,
                "is_rooted": event.device.is_rooted,
                "is_emulator": event.device.is_emulator,
                "sim_changed_hours_ago": event.device.sim_changed_hours_ago,
                "screen_share_active": event.device.screen_share_active,
                "is_vpn_or_proxy": event.location.is_vpn_or_proxy,
                "note": event.note,
            },
        )

        self.store.save_transaction(assessment)
        self.graph.record(event, risk_score=risk_score)
        # Only update clean behavioral baseline when not blocked
        if decision == DecisionType.ALLOW:
            baseline.update(event)
        else:
            # Still track recent velocity timestamps so bursts are caught
            ts = event.timestamp if event.timestamp.tzinfo else event.timestamp.replace(tzinfo=timezone.utc)
            baseline.recent_txs.append((ts, event.amount, event.beneficiary_vpa))

        return assessment

    def intervene(
        self, transaction_id: str, req: InterventionRequest
    ) -> RiskAssessment:
        assessment = self.store.get_transaction(transaction_id)
        if assessment is None:
            raise KeyError(f"Transaction {transaction_id} not found")

        now_iso = datetime.now(timezone.utc).isoformat()
        if req.action == InterventionAction.APPROVE_STEP_UP:
            assessment.decision = DecisionType.ALLOW
            assessment.intervention_status = "APPROVED_AFTER_CHALLENGE"
        elif req.action == InterventionAction.HOLD_AND_VERIFY:
            assessment.decision = DecisionType.HOLD_AND_VERIFY
            assessment.intervention_status = "HELD_BY_ANALYST"
        elif req.action in (
            InterventionAction.BLOCK_AND_BLACKLIST,
            InterventionAction.CONFIRM_FRAUD,
        ):
            assessment.decision = (
                DecisionType.POST_EXEC_FREEZE_ALERT
                if assessment.execution_mode == ExecutionMode.POST_EXEC
                else DecisionType.BLOCK_AND_FREEZE
            )
            assessment.intervention_status = "CONFIRMED_FRAUD_BLOCKED"
            self.store.add_watchlist(
                entity_id=assessment.beneficiary_vpa,
                entity_type="VPA",
                reason=req.notes or f"Confirmed fraud on {transaction_id}",
                added_at=now_iso,
            )
        elif req.action == InterventionAction.MARK_FALSE_POSITIVE:
            assessment.decision = DecisionType.ALLOW
            assessment.intervention_status = "CLEARED_FALSE_POSITIVE"

        self.store.save_transaction(assessment)
        self.store.record_audit(
            transaction_id=transaction_id,
            action=req.action.value,
            analyst_id=req.analyst_id,
            notes=req.notes,
            created_at=now_iso,
        )
        return assessment

    def get_metrics(self) -> dict[str, Any]:
        summary = self.store.metrics_summary()
        summary["model"] = self.ml.metrics
        return summary

    def get_graph_snapshot(self, limit: int = 35) -> dict[str, Any]:
        return self.graph.snapshot(limit=limit)
