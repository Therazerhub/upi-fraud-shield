from datetime import datetime, timedelta, timezone

from upi_sentinel.graph import TransactionGraph
from upi_sentinel.schemas import DeviceInfo, LocationContext, TransactionEvent, TxType
from upi_sentinel.signals import SignalExtractor, UserBaseline


def _make_tx(
    sender: str = "razer@okaxis",
    beneficiary: str = "chai@okicici",
    amount: float = 120.0,
    device_id: str = "dev-razer-1",
    lat: float = 19.0760,
    lon: float = 72.8777,
    city: str = "Mumbai",
    ts: datetime | None = None,
    **device_kwargs,
) -> TransactionEvent:
    loc_kwargs = {}
    for k in ("ip_country", "is_vpn_or_proxy", "network_type"):
        if k in device_kwargs:
            loc_kwargs[k] = device_kwargs.pop(k)
    return TransactionEvent(
        sender_vpa=sender,
        beneficiary_vpa=beneficiary,
        amount=amount,
        timestamp=ts or datetime.now(timezone.utc),
        device=DeviceInfo(device_id=device_id, **device_kwargs),
        location=LocationContext(lat=lat, lon=lon, city=city, **loc_kwargs),
    )


def test_impossible_travel_detected():
    extractor = SignalExtractor()
    graph = TransactionGraph()
    t0 = datetime(2026, 12, 17, 10, 0, 0, tzinfo=timezone.utc)
    baseline = UserBaseline(sender_vpa="razer@okaxis")

    tx1 = _make_tx(lat=19.0760, lon=72.8777, city="Mumbai", ts=t0)
    extractor.extract(tx1, baseline, graph)
    baseline.update(tx1)
    graph.record(tx1, risk_score=10.0)

    # 5 minutes later in Delhi (~1150 km away -> >13,000 km/h)
    tx2 = _make_tx(lat=28.6139, lon=77.2090, city="Delhi", ts=t0 + timedelta(minutes=5))
    res = extractor.extract(tx2, baseline, graph)

    assert res.geo_velocity_kmh > 900.0
    assert res.signals.location_context_risk >= 0.7
    assert "IMPOSSIBLE_TRAVEL" in res.reason_codes


def test_micro_probe_followed_by_large_drain():
    extractor = SignalExtractor()
    graph = TransactionGraph()
    t0 = datetime(2026, 12, 17, 14, 0, 0, tzinfo=timezone.utc)
    baseline = UserBaseline(sender_vpa="victim@oksbi")
    # Seed normal history around 500 INR
    for i in range(5):
        h = _make_tx(sender="victim@oksbi", amount=450.0 + i * 20, ts=t0 - timedelta(days=5 - i))
        baseline.update(h)

    # Micro probe of INR 1
    probe = _make_tx(
        sender="victim@oksbi",
        beneficiary="mule99@okaxis",
        amount=1.0,
        ts=t0,
    )
    extractor.extract(probe, baseline, graph)
    baseline.update(probe)
    graph.record(probe, risk_score=20.0)

    # 90 seconds later: 48,000 INR drain
    drain = _make_tx(
        sender="victim@oksbi",
        beneficiary="mule99@okaxis",
        amount=48000.0,
        ts=t0 + timedelta(seconds=90),
    )
    res = extractor.extract(drain, baseline, graph)

    assert res.signals.velocity_risk >= 0.5
    assert res.signals.transaction_pattern >= 0.4
    assert "MICRO_PROBE_THEN_DRAIN" in res.reason_codes


def test_mule_ring_fan_in_and_shared_device_farm():
    graph = TransactionGraph()
    t0 = datetime(2026, 12, 17, 15, 0, 0, tzinfo=timezone.utc)
    mule_vpa = "kyc.update.help@ybl"

    for idx in range(5):
        tx = _make_tx(
            sender=f"user{idx}@okaxis",
            beneficiary=mule_vpa,
            amount=15000.0,
            device_id="shared-emulator-01",
            is_emulator=True,
            ts=t0 + timedelta(minutes=idx),
        )
        graph.record(tx, risk_score=80.0)

    g_score, g_reasons = graph.evaluate_risk(
        sender_vpa="user5@okaxis",
        beneficiary_vpa=mule_vpa,
        device_id="shared-emulator-01",
        now=t0 + timedelta(minutes=6),
    )
    assert g_score >= 0.7
    assert "MULE_RING_FAN_IN" in g_reasons
    assert "DEVICE_FARM_SHARED" in g_reasons

    snap = graph.snapshot(limit=20)
    assert len(snap["nodes"]) >= 6
    assert len(snap["edges"]) >= 5


def test_device_and_social_engineering_signals():
    extractor = SignalExtractor()
    graph = TransactionGraph()
    baseline = UserBaseline(sender_vpa="razer@okaxis")
    baseline.known_devices.add("dev-razer-1")

    tx = _make_tx(
        device_id="dev-brand-new",
        is_rooted=True,
        sim_changed_hours_ago=2.0,
        screen_share_active=True,
        active_call_during_tx=True,
        amount=25000.0,
    )
    res = extractor.extract(tx, baseline, graph)
    assert res.signals.device_risk >= 0.85
    assert "SCREEN_SHARE_ACTIVE" in res.reason_codes
    assert "RECENT_SIM_SWAP" in res.reason_codes
    assert "NEW_UNSEEN_DEVICE" in res.reason_codes
