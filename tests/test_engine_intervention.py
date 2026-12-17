from pathlib import Path

from upi_sentinel.engine import FraudDetectionEngine
from upi_sentinel.schemas import (
    DecisionType,
    DeviceInfo,
    ExecutionMode,
    InterventionAction,
    InterventionRequest,
    LocationContext,
    TransactionEvent,
)


def _engine(tmp_path: Path) -> FraudDetectionEngine:
    return FraudDetectionEngine(
        db_path=tmp_path / "sentinel.db",
        model_path=tmp_path / "model.joblib",
    )


def test_legit_transaction_allowed_and_idempotent(tmp_path: Path):
    eng = _engine(tmp_path)
    # Seed normal history
    for idx in range(3):
        seed = TransactionEvent(
            transaction_id=f"TXN-SEED-{idx}",
            sender_vpa="razer@okaxis",
            beneficiary_vpa="swiggy@okicici",
            amount=350.0 + idx * 50,
            device=DeviceInfo(device_id="dev-razer-main"),
            location=LocationContext(lat=19.0760, lon=72.8777, city="Mumbai"),
        )
        res = eng.evaluate(seed)
        assert res.decision == DecisionType.ALLOW

    tx = TransactionEvent(
        transaction_id="TXN-LEGIT-1",
        sender_vpa="razer@okaxis",
        beneficiary_vpa="swiggy@okicici",
        amount=420.0,
        device=DeviceInfo(device_id="dev-razer-main"),
        location=LocationContext(lat=19.0760, lon=72.8777, city="Mumbai"),
    )
    first = eng.evaluate(tx)
    second = eng.evaluate(tx)
    assert first.decision == DecisionType.ALLOW
    assert first.risk_score < 38.0
    assert second.transaction_id == first.transaction_id
    assert second.risk_score == first.risk_score


def test_pre_exec_block_and_post_exec_freeze_alert(tmp_path: Path):
    eng = _engine(tmp_path)
    # Seed user baseline
    eng.evaluate(
        TransactionEvent(
            sender_vpa="alice@oksbi",
            beneficiary_vpa="grocer@okaxis",
            amount=600.0,
            device=DeviceInfo(device_id="dev-alice-1"),
            location=LocationContext(lat=12.9716, lon=77.5946, city="Bengaluru"),
        )
    )

    attack_pre = TransactionEvent(
        transaction_id="TXN-ATK-PRE",
        sender_vpa="alice@oksbi",
        beneficiary_vpa="kyc.refund.verify@ybl",
        amount=65000.0,
        execution_mode=ExecutionMode.PRE_EXEC,
        device=DeviceInfo(
            device_id="dev-attacker-emu",
            is_emulator=True,
            sim_changed_hours_ago=1.5,
            screen_share_active=True,
            active_call_during_tx=True,
        ),
        location=LocationContext(
            lat=28.6139, lon=77.2090, city="Delhi", is_vpn_or_proxy=True
        ),
    )
    res_pre = eng.evaluate(attack_pre)
    assert res_pre.decision == DecisionType.BLOCK_AND_FREEZE
    assert res_pre.risk_score >= 82.0

    attack_post = TransactionEvent(
        transaction_id="TXN-ATK-POST",
        sender_vpa="alice@oksbi",
        beneficiary_vpa="kyc.refund.verify@ybl",
        amount=55000.0,
        execution_mode=ExecutionMode.POST_EXEC,
        device=DeviceInfo(
            device_id="dev-attacker-emu",
            is_emulator=True,
            screen_share_active=True,
        ),
        location=LocationContext(lat=28.6139, lon=77.2090, city="Delhi"),
    )
    res_post = eng.evaluate(attack_post)
    assert res_post.decision == DecisionType.POST_EXEC_FREEZE_ALERT


def test_intervention_watchlist_and_false_positive_override(tmp_path: Path):
    eng = _engine(tmp_path)
    tx = TransactionEvent(
        transaction_id="TXN-INT-1",
        sender_vpa="bob@okhdfcbank",
        beneficiary_vpa="suspect@ybl",
        amount=25000.0,
        device=DeviceInfo(device_id="dev-bob-new", sim_changed_hours_ago=3.0),
        location=LocationContext(lat=19.076, lon=72.877, city="Mumbai"),
    )
    res = eng.evaluate(tx)
    assert res.risk_score >= 38.0

    # Confirm fraud & blacklist beneficiary
    updated = eng.intervene(
        "TXN-INT-1",
        InterventionRequest(
            action=InterventionAction.BLOCK_AND_BLACKLIST,
            notes="Confirmed mule VPA",
        ),
    )
    assert updated.intervention_status == "CONFIRMED_FRAUD_BLOCKED"

    # Subsequent txn to blacklisted VPA must be blocked immediately
    followup = TransactionEvent(
        transaction_id="TXN-INT-2",
        sender_vpa="charlie@okaxis",
        beneficiary_vpa="suspect@ybl",
        amount=500.0,
        device=DeviceInfo(device_id="dev-charlie"),
        location=LocationContext(lat=19.076, lon=72.877, city="Mumbai"),
    )
    res2 = eng.evaluate(followup)
    assert res2.decision == DecisionType.BLOCK_AND_FREEZE
    assert "WATCHLIST_BLACKLISTED" in res2.reason_codes
