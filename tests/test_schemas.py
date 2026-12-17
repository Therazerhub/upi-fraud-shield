import pytest
from pydantic import ValidationError

from upi_sentinel.schemas import (
    DecisionType,
    DeviceInfo,
    ExecutionMode,
    InterventionAction,
    LocationContext,
    SignalBreakdown,
    TransactionEvent,
)


def test_transaction_event_valid_defaults():
    event = TransactionEvent(
        sender_vpa="razer@okaxis",
        beneficiary_vpa="merchant@okhdfcbank",
        amount=1250.0,
        device=DeviceInfo(device_id="dev-01"),
        location=LocationContext(lat=19.0760, lon=72.8777, city="Mumbai"),
    )
    assert event.transaction_id.startswith("TXN-")
    assert event.execution_mode == ExecutionMode.PRE_EXEC
    assert event.currency == "INR"
    assert event.timestamp is not None


def test_transaction_event_rejects_non_positive_amount():
    with pytest.raises(ValidationError):
        TransactionEvent(
            sender_vpa="razer@okaxis",
            beneficiary_vpa="merchant@okhdfcbank",
            amount=0.0,
            device=DeviceInfo(device_id="dev-01"),
            location=LocationContext(lat=19.0760, lon=72.8777),
        )


def test_location_bounds_validated():
    with pytest.raises(ValidationError):
        LocationContext(lat=95.0, lon=72.87)
    with pytest.raises(ValidationError):
        LocationContext(lat=19.0, lon=190.0)


def test_signal_breakdown_bounds():
    sb = SignalBreakdown(
        transaction_pattern=0.2,
        device_risk=0.1,
        velocity_risk=0.05,
        beneficiary_risk=0.3,
        location_context_risk=0.0,
        historical_behavior_risk=0.15,
    )
    assert sb.composite_rule_score() >= 0.0
    assert DecisionType.ALLOW.value == "ALLOW"
    assert InterventionAction.HOLD_AND_VERIFY.value == "HOLD_AND_VERIFY"
