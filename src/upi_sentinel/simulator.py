from __future__ import annotations

from datetime import datetime, timedelta, timezone
import random
from typing import Callable

from upi_sentinel.engine import FraudDetectionEngine
from upi_sentinel.schemas import (
    DeviceInfo,
    ExecutionMode,
    LocationContext,
    RiskAssessment,
    TransactionEvent,
    TxType,
)

CITIES = [
    ("Mumbai", 19.0760, 72.8777),
    ("Bengaluru", 12.9716, 77.5946),
    ("Delhi", 28.6139, 77.2090),
    ("Pune", 18.5204, 73.8567),
    ("Hyderabad", 17.3850, 78.4867),
]

LEGIT_MERCHANTS = [
    ("bluetokai@okicici", "FOOD_BEV", 240.0),
    ("zepto.pay@okhdfcbank", "GROCERY", 590.0),
    ("uber.india@okaxis", "TRANSIT", 320.0),
    ("jio.recharge@ybl", "UTILITY", 299.0),
    ("apollo.pharma@oksbi", "HEALTH", 740.0),
]


def seed_baseline_traffic(engine: FraudDetectionEngine) -> list[RiskAssessment]:
    """Seed realistic initial user baselines and clean transactions."""
    now = datetime.now(timezone.utc)
    users = [
        ("razer@okaxis", "dev-razer-01", "Mumbai", 19.0760, 72.8777),
        ("ananya@okhdfcbank", "dev-ananya-14", "Bengaluru", 12.9716, 77.5946),
        ("vikram@oksbi", "dev-vikram-09", "Pune", 18.5204, 73.8567),
        ("meera@ybl", "dev-meera-22", "Hyderabad", 17.3850, 78.4867),
    ]
    results: list[RiskAssessment] = []
    for idx, (vpa, dev, city, lat, lon) in enumerate(users):
        merch, cat, amt = LEGIT_MERCHANTS[idx % len(LEGIT_MERCHANTS)]
        ev = TransactionEvent(
            sender_vpa=vpa,
            beneficiary_vpa=merch,
            amount=amt,
            tx_type=TxType.P2M,
            merchant_category=cat,
            timestamp=now - timedelta(minutes=25 - idx * 3),
            device=DeviceInfo(device_id=dev),
            location=LocationContext(lat=lat, lon=lon, city=city),
            note="Routine merchant payment",
        )
        results.append(engine.evaluate(ev))
    return results


def generate_random_legit_event() -> TransactionEvent:
    users = [
        ("razer@okaxis", "dev-razer-01", "Mumbai", 19.0760, 72.8777),
        ("ananya@okhdfcbank", "dev-ananya-14", "Bengaluru", 12.9716, 77.5946),
        ("vikram@oksbi", "dev-vikram-09", "Pune", 18.5204, 73.8567),
        ("meera@ybl", "dev-meera-22", "Hyderabad", 17.3850, 78.4867),
    ]
    vpa, dev, city, lat, lon = random.choice(users)
    merch, cat, base_amt = random.choice(LEGIT_MERCHANTS)
    amt = round(base_amt * random.uniform(0.7, 1.45), 2)
    return TransactionEvent(
        sender_vpa=vpa,
        beneficiary_vpa=merch,
        amount=amt,
        tx_type=TxType.P2M,
        merchant_category=cat,
        device=DeviceInfo(device_id=dev),
        location=LocationContext(lat=lat, lon=lon, city=city),
        note="Live UPI stream payment",
    )


def build_scenario_events(
    scenario: str, execution_mode: ExecutionMode = ExecutionMode.PRE_EXEC
) -> list[TransactionEvent]:
    now = datetime.now(timezone.utc)

    if scenario == "legit_coffee":
        return [
            TransactionEvent(
                sender_vpa="razer@okaxis",
                beneficiary_vpa="bluetokai@okicici",
                amount=260.0,
                tx_type=TxType.P2M,
                merchant_category="FOOD_BEV",
                execution_mode=execution_mode,
                timestamp=now,
                device=DeviceInfo(device_id="dev-razer-01"),
                location=LocationContext(lat=19.0760, lon=72.8777, city="Mumbai"),
                note="Morning pour-over",
            )
        ]

    if scenario == "sim_swap_ato":
        return [
            TransactionEvent(
                sender_vpa="ananya@okhdfcbank",
                beneficiary_vpa="unknown.receiver88@ybl",
                amount=48500.0,
                tx_type=TxType.P2P,
                execution_mode=execution_mode,
                timestamp=now.replace(hour=22, minute=45),  # ~04:15 IST
                device=DeviceInfo(
                    device_id="dev-rogue-x99",
                    os_name="Android 11",
                    is_rooted=True,
                    sim_changed_hours_ago=2.5,
                ),
                location=LocationContext(
                    lat=26.9124, lon=75.7873, city="Jaipur", is_vpn_or_proxy=True
                ),
                note="Urgent transfer",
            )
        ]

    if scenario == "impossible_travel":
        return [
            TransactionEvent(
                sender_vpa="vikram@oksbi",
                beneficiary_vpa="zepto.pay@okhdfcbank",
                amount=420.0,
                tx_type=TxType.P2M,
                execution_mode=execution_mode,
                timestamp=now - timedelta(minutes=4),
                device=DeviceInfo(device_id="dev-vikram-09"),
                location=LocationContext(lat=18.5204, lon=73.8567, city="Pune"),
                note="Pune local grocery",
            ),
            TransactionEvent(
                sender_vpa="vikram@oksbi",
                beneficiary_vpa="fastcash.exchange@okaxis",
                amount=36000.0,
                tx_type=TxType.P2P,
                execution_mode=execution_mode,
                timestamp=now,
                device=DeviceInfo(device_id="dev-rogue-del-7", is_emulator=False),
                location=LocationContext(
                    lat=28.6139, lon=77.2090, city="Delhi", is_vpn_or_proxy=True
                ),
                note="4-minute 1,170km geo-jump",
            ),
        ]

    if scenario == "mule_ring_fan_in":
        mule_vpa = "kyc.rewards.claim@ybl"
        events = []
        for idx in range(5):
            events.append(
                TransactionEvent(
                    sender_vpa=f"victim{idx+1}@okaxis",
                    beneficiary_vpa=mule_vpa,
                    amount=18500.0 + idx * 500,
                    tx_type=TxType.P2P,
                    execution_mode=execution_mode,
                    timestamp=now - timedelta(minutes=5 - idx),
                    device=DeviceInfo(
                        device_id="shared-emu-farm-04",
                        is_emulator=True,
                    ),
                    location=LocationContext(
                        lat=22.5726, lon=88.3639, city="Kolkata", is_vpn_or_proxy=True
                    ),
                    note=f"Mule ring hop #{idx+1}",
                )
            )
        return events

    if scenario == "micro_probe_drain":
        return [
            TransactionEvent(
                sender_vpa="meera@ybl",
                beneficiary_vpa="collector91@okicici",
                amount=1.0,
                tx_type=TxType.P2P,
                execution_mode=execution_mode,
                timestamp=now - timedelta(seconds=75),
                device=DeviceInfo(device_id="dev-meera-22"),
                location=LocationContext(lat=17.3850, lon=78.4867, city="Hyderabad"),
                note="Account validation ₹1 probe",
            ),
            TransactionEvent(
                sender_vpa="meera@ybl",
                beneficiary_vpa="collector91@okicici",
                amount=64000.0,
                tx_type=TxType.P2P,
                execution_mode=execution_mode,
                timestamp=now,
                device=DeviceInfo(device_id="dev-meera-22"),
                location=LocationContext(lat=17.3850, lon=78.4867, city="Hyderabad"),
                note="Rapid post-probe drain",
            ),
        ]

    if scenario == "screen_share_scam":
        return [
            TransactionEvent(
                sender_vpa="razer@okaxis",
                beneficiary_vpa="bank.kyc.support@ybl",
                amount=39900.0,
                tx_type=TxType.COLLECT,
                execution_mode=execution_mode,
                timestamp=now,
                device=DeviceInfo(
                    device_id="dev-razer-01",
                    screen_share_active=True,
                    active_call_during_tx=True,
                ),
                location=LocationContext(lat=19.0760, lon=72.8777, city="Mumbai"),
                note="KYC Update Refund Collect",
            )
        ]

    if scenario == "structuring_burst":
        return [
            TransactionEvent(
                sender_vpa="ananya@okhdfcbank",
                beneficiary_vpa=f"split.mule{i}@okaxis",
                amount=19500.0,
                tx_type=TxType.P2P,
                execution_mode=execution_mode,
                timestamp=now - timedelta(seconds=45 - i * 12),
                device=DeviceInfo(device_id="dev-ananya-14"),
                location=LocationContext(lat=12.9716, lon=77.5946, city="Bengaluru"),
                note=f"Structured split {i+1}/4",
            )
            for i in range(4)
        ]

    raise ValueError(f"Unknown scenario: {scenario}")


SCENARIO_CATALOG = [
    {"id": "legit_coffee", "label": "Legit Merchant (₹260)", "tier": "SAFE"},
    {"id": "sim_swap_ato", "label": "SIM Swap + New Device ATO", "tier": "CRITICAL"},
    {"id": "impossible_travel", "label": "Impossible Travel (Pune→Delhi 4m)", "tier": "CRITICAL"},
    {"id": "mule_ring_fan_in", "label": "Mule Ring Fan-In (5→1 VPA)", "tier": "CRITICAL"},
    {"id": "micro_probe_drain", "label": "₹1 Micro-Probe → ₹64k Drain", "tier": "CRITICAL"},
    {"id": "screen_share_scam", "label": "Screen-Share + KYC Collect", "tier": "CRITICAL"},
    {"id": "structuring_burst", "label": "Structuring Burst (4×₹19.5k)", "tier": "HIGH"},
]
