from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any
import uuid

from pydantic import BaseModel, Field


class ExecutionMode(str, Enum):
    PRE_EXEC = "pre_exec"
    POST_EXEC = "post_exec"


class TxType(str, Enum):
    P2P = "P2P"
    P2M = "P2M"
    COLLECT = "COLLECT"
    MANDATE = "MANDATE"


class DecisionType(str, Enum):
    ALLOW = "ALLOW"
    CHALLENGE = "CHALLENGE"
    HOLD_AND_VERIFY = "HOLD_AND_VERIFY"
    BLOCK_AND_FREEZE = "BLOCK_AND_FREEZE"
    POST_EXEC_ALERT = "POST_EXEC_ALERT"
    POST_EXEC_FREEZE_ALERT = "POST_EXEC_FREEZE_ALERT"


class InterventionAction(str, Enum):
    APPROVE_STEP_UP = "APPROVE_STEP_UP"
    HOLD_AND_VERIFY = "HOLD_AND_VERIFY"
    BLOCK_AND_BLACKLIST = "BLOCK_AND_BLACKLIST"
    MARK_FALSE_POSITIVE = "MARK_FALSE_POSITIVE"
    CONFIRM_FRAUD = "CONFIRM_FRAUD"


class DeviceInfo(BaseModel):
    device_id: str = Field(..., min_length=1)
    os_name: str = "Android 15"
    app_version: str = "4.18.2"
    is_rooted: bool = False
    is_emulator: bool = False
    sim_changed_hours_ago: float | None = Field(default=None, ge=0.0)
    screen_share_active: bool = False
    active_call_during_tx: bool = False


class LocationContext(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    city: str = "Unknown"
    ip_country: str = "IN"
    is_vpn_or_proxy: bool = False
    network_type: str = "5G"


class TransactionEvent(BaseModel):
    transaction_id: str = Field(
        default_factory=lambda: f"TXN-{uuid.uuid4().hex[:12].upper()}"
    )
    sender_vpa: str = Field(..., min_length=3)
    beneficiary_vpa: str = Field(..., min_length=3)
    amount: float = Field(..., gt=0.0)
    currency: str = "INR"
    tx_type: TxType = TxType.P2P
    merchant_category: str = "GENERAL"
    execution_mode: ExecutionMode = ExecutionMode.PRE_EXEC
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    device: DeviceInfo
    location: LocationContext
    note: str = ""


class SignalBreakdown(BaseModel):
    transaction_pattern: float = Field(..., ge=0.0, le=1.0)
    device_risk: float = Field(..., ge=0.0, le=1.0)
    velocity_risk: float = Field(..., ge=0.0, le=1.0)
    beneficiary_risk: float = Field(..., ge=0.0, le=1.0)
    location_context_risk: float = Field(..., ge=0.0, le=1.0)
    historical_behavior_risk: float = Field(..., ge=0.0, le=1.0)

    def composite_rule_score(self) -> float:
        weights = {
            "transaction_pattern": 0.16,
            "device_risk": 0.20,
            "velocity_risk": 0.18,
            "beneficiary_risk": 0.18,
            "location_context_risk": 0.15,
            "historical_behavior_risk": 0.13,
        }
        total = (
            self.transaction_pattern * weights["transaction_pattern"]
            + self.device_risk * weights["device_risk"]
            + self.velocity_risk * weights["velocity_risk"]
            + self.beneficiary_risk * weights["beneficiary_risk"]
            + self.location_context_risk * weights["location_context_risk"]
            + self.historical_behavior_risk * weights["historical_behavior_risk"]
        )
        return round(min(1.0, max(0.0, total)), 4)


class FeatureAttribution(BaseModel):
    feature: str
    impact: float
    detail: str


class RiskAssessment(BaseModel):
    transaction_id: str
    sender_vpa: str
    beneficiary_vpa: str
    amount: float
    tx_type: TxType
    execution_mode: ExecutionMode
    timestamp: datetime
    risk_score: float = Field(..., ge=0.0, le=100.0)
    ml_probability: float = Field(..., ge=0.0, le=1.0)
    anomaly_score: float = Field(..., ge=0.0, le=1.0)
    graph_risk_score: float = Field(..., ge=0.0, le=1.0)
    decision: DecisionType
    intervention_status: str
    signals: SignalBreakdown
    reason_codes: list[str] = Field(default_factory=list)
    attributions: list[FeatureAttribution] = Field(default_factory=list)
    geo_velocity_kmh: float = 0.0
    latency_ms: float = 0.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class InterventionRequest(BaseModel):
    action: InterventionAction
    analyst_id: str = "kara-operator"
    notes: str = ""
