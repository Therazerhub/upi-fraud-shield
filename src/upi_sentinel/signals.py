from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import math
import re

from upi_sentinel.graph import TransactionGraph
from upi_sentinel.schemas import FeatureAttribution, SignalBreakdown, TransactionEvent, TxType

FEATURE_NAMES: list[str] = [
    "amount_log",
    "amount_zscore",
    "is_round_large_amount",
    "is_collect_or_mandate",
    "is_odd_hour",
    "is_new_device",
    "is_rooted_or_emulator",
    "sim_swap_recent",
    "screen_share_active",
    "active_call_during_tx",
    "tx_count_1m",
    "tx_count_5m",
    "tx_count_1h",
    "amount_sum_1h_log",
    "micro_probe_then_drain",
    "is_new_beneficiary",
    "beneficiary_suspicious_handle",
    "beneficiary_fan_in_15m",
    "device_shared_accounts",
    "geo_velocity_kmh_capped",
    "is_impossible_travel",
    "is_vpn_or_foreign_ip",
]

SUSPICIOUS_VPA_PATTERN = re.compile(
    r"(kyc|refund|support|verify|care|helpdesk|claim|prize|cashback|reward|lottery|mule|update)",
    re.IGNORECASE,
)


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


@dataclass
class UserBaseline:
    sender_vpa: str
    tx_count: int = 0
    amount_mean: float = 1200.0
    amount_m2: float = 0.0
    known_devices: set[str] = field(default_factory=set)
    known_beneficiaries: set[str] = field(default_factory=set)
    last_lat: float | None = None
    last_lon: float | None = None
    last_ts: datetime | None = None
    recent_txs: deque[tuple[datetime, float, str]] = field(default_factory=lambda: deque(maxlen=200))

    @property
    def amount_std(self) -> float:
        if self.tx_count < 2:
            return max(800.0, self.amount_mean * 0.6)
        return max(250.0, math.sqrt(self.amount_m2 / (self.tx_count - 1)))

    def update(self, event: TransactionEvent) -> None:
        ts = event.timestamp if event.timestamp.tzinfo else event.timestamp.replace(tzinfo=timezone.utc)
        if self.tx_count == 0:
            self.amount_mean = event.amount
            self.amount_m2 = 0.0
            self.tx_count = 1
        else:
            self.tx_count += 1
            delta = event.amount - self.amount_mean
            self.amount_mean += delta / self.tx_count
            delta2 = event.amount - self.amount_mean
            self.amount_m2 += delta * delta2

        self.known_devices.add(event.device.device_id)
        self.known_beneficiaries.add(event.beneficiary_vpa)
        self.last_lat = event.location.lat
        self.last_lon = event.location.lon
        self.last_ts = ts
        self.recent_txs.append((ts, event.amount, event.beneficiary_vpa))


@dataclass
class ExtractedSignals:
    signals: SignalBreakdown
    feature_vector: list[float]
    feature_map: dict[str, float]
    reason_codes: list[str]
    attributions: list[FeatureAttribution]
    geo_velocity_kmh: float
    graph_risk_score: float


class SignalExtractor:
    """Computes all 6 fraud signal dimensions + 22-feature ML vector."""

    @staticmethod
    def _ensure_utc(ts: datetime) -> datetime:
        if ts.tzinfo is None:
            return ts.replace(tzinfo=timezone.utc)
        return ts.astimezone(timezone.utc)

    def extract(
        self,
        event: TransactionEvent,
        baseline: UserBaseline,
        graph: TransactionGraph,
    ) -> ExtractedSignals:
        now = self._ensure_utc(event.timestamp)
        reasons: list[str] = []
        attrs: list[FeatureAttribution] = []

        # 1. Transaction Pattern Signals
        amt_log = math.log1p(event.amount)
        zscore = (event.amount - baseline.amount_mean) / baseline.amount_std
        zscore_clipped = max(-3.0, min(15.0, zscore))
        is_round_large = 1.0 if (event.amount >= 5000 and event.amount % 500 == 0) else 0.0
        is_collect_mandate = 1.0 if event.tx_type in (TxType.COLLECT, TxType.MANDATE) else 0.0

        # IST is UTC+5:30; approximate local hour in India
        ist_hour = (now.hour + 5 + (1 if now.minute >= 30 else 0)) % 24
        is_odd_hour = 1.0 if (1 <= ist_hour <= 4) else 0.0

        tx_pattern_score = 0.0
        if zscore > 3.0:
            tx_pattern_score += min(0.55, (zscore - 2.0) * 0.12)
            reasons.append("AMOUNT_ANOMALY_ZSCORE")
            attrs.append(FeatureAttribution(
                feature="amount_zscore",
                impact=round(min(0.55, (zscore - 2.0) * 0.12), 3),
                detail=f"Amount ₹{event.amount:,.0f} is {zscore:.1f}σ above user mean ₹{baseline.amount_mean:,.0f}",
            ))
        if event.amount >= 40000:
            tx_pattern_score += 0.25
        if is_round_large:
            tx_pattern_score += 0.12
        if is_collect_mandate:
            tx_pattern_score += 0.22
            reasons.append("COLLECT_OR_MANDATE_RISK")
            attrs.append(FeatureAttribution(
                feature="tx_type",
                impact=0.22,
                detail=f"Inbound {event.tx_type.value} request carries elevated social-engineering risk",
            ))

        # 2. Device Information Signals
        is_new_device = 1.0 if (len(baseline.known_devices) > 0 and event.device.device_id not in baseline.known_devices) else 0.0
        is_rooted_emu = 1.0 if (event.device.is_rooted or event.device.is_emulator) else 0.0
        sim_swap_recent = 1.0 if (
            event.device.sim_changed_hours_ago is not None and event.device.sim_changed_hours_ago <= 48.0
        ) else 0.0
        screen_share = 1.0 if event.device.screen_share_active else 0.0
        active_call = 1.0 if event.device.active_call_during_tx else 0.0

        device_score = 0.0
        if is_new_device:
            device_score += 0.30
            reasons.append("NEW_UNSEEN_DEVICE")
            attrs.append(FeatureAttribution(
                feature="is_new_device",
                impact=0.30,
                detail=f"Unseen device fingerprint {event.device.device_id}",
            ))
        if is_rooted_emu:
            device_score += 0.35
            reasons.append("COMPROMISED_OR_EMULATED_DEVICE")
            attrs.append(FeatureAttribution(
                feature="is_rooted_or_emulator",
                impact=0.35,
                detail="Device reports rooted OS or emulator environment",
            ))
        if sim_swap_recent:
            device_score += 0.45
            reasons.append("RECENT_SIM_SWAP")
            attrs.append(FeatureAttribution(
                feature="sim_swap_recent",
                impact=0.45,
                detail=f"SIM changed {event.device.sim_changed_hours_ago:.1f}h ago",
            ))
        if screen_share:
            device_score += 0.45
            reasons.append("SCREEN_SHARE_ACTIVE")
            attrs.append(FeatureAttribution(
                feature="screen_share_active",
                impact=0.45,
                detail="Active screen-sharing session detected during payment",
            ))
        if active_call:
            device_score += 0.20
            reasons.append("ACTIVE_CALL_DURING_TX")

        # 3. Velocity Signals
        c_1m = 0
        c_5m = 0
        c_1h = 0
        sum_1h = 0.0
        has_recent_micro_probe = False
        for prev_ts, prev_amt, _ in baseline.recent_txs:
            pts = self._ensure_utc(prev_ts)
            diff_s = (now - pts).total_seconds()
            if 0 <= diff_s <= 60:
                c_1m += 1
            if 0 <= diff_s <= 300:
                c_5m += 1
                if prev_amt <= 15.0:
                    has_recent_micro_probe = True
            if 0 <= diff_s <= 3600:
                c_1h += 1
                sum_1h += prev_amt

        micro_probe_drain = 1.0 if (has_recent_micro_probe and event.amount >= 5000.0) else 0.0
        velocity_score = 0.0
        if c_1m >= 3:
            velocity_score += 0.45
            reasons.append("BURST_VELOCITY_1M")
        elif c_5m >= 5:
            velocity_score += 0.35
            reasons.append("HIGH_VELOCITY_5M")
        if c_1h >= 10 or (sum_1h + event.amount) >= 100000:
            velocity_score += 0.25
        if micro_probe_drain:
            velocity_score += 0.55
            tx_pattern_score += 0.30
            reasons.append("MICRO_PROBE_THEN_DRAIN")
            attrs.append(FeatureAttribution(
                feature="micro_probe_then_drain",
                impact=0.55,
                detail=f"₹1-₹15 probe within 5m followed by ₹{event.amount:,.0f} transfer",
            ))

        # 4. Beneficiary & Graph Behavior Signals
        is_new_ben = 1.0 if (baseline.tx_count > 0 and event.beneficiary_vpa not in baseline.known_beneficiaries) else 0.0
        suspicious_handle = 1.0 if SUSPICIOUS_VPA_PATTERN.search(event.beneficiary_vpa) else 0.0
        fan_in_15m, _ = graph.fan_in_metrics(event.beneficiary_vpa, now)
        shared_accts = len(graph.device_accounts.get(event.device.device_id, set()) | {event.sender_vpa})
        graph_risk_score, graph_reasons = graph.evaluate_risk(
            event.sender_vpa, event.beneficiary_vpa, event.device.device_id, now
        )
        reasons.extend(graph_reasons)

        beneficiary_score = graph_risk_score
        if is_new_ben and event.amount >= 10000:
            beneficiary_score += 0.20
            reasons.append("NEW_BENEFICIARY_HIGH_VALUE")
        if suspicious_handle:
            beneficiary_score += 0.40
            reasons.append("SUSPICIOUS_BENEFICIARY_HANDLE")
            attrs.append(FeatureAttribution(
                feature="beneficiary_suspicious_handle",
                impact=0.40,
                detail=f"Beneficiary VPA '{event.beneficiary_vpa}' matches social-engineering lure pattern",
            ))

        # 5. Location & Contextual Signals
        geo_vel = 0.0
        is_impossible = 0.0
        if baseline.last_lat is not None and baseline.last_lon is not None and baseline.last_ts is not None:
            dist_km = haversine_km(baseline.last_lat, baseline.last_lon, event.location.lat, event.location.lon)
            dt_hours = max(1 / 3600.0, (now - self._ensure_utc(baseline.last_ts)).total_seconds() / 3600.0)
            geo_vel = dist_km / dt_hours
            if dist_km > 50.0 and geo_vel > 900.0:
                is_impossible = 1.0

        is_vpn_foreign = 1.0 if (event.location.is_vpn_or_proxy or event.location.ip_country.upper() != "IN") else 0.0
        location_score = 0.0
        if is_impossible:
            location_score += 0.75
            reasons.append("IMPOSSIBLE_TRAVEL")
            attrs.append(FeatureAttribution(
                feature="geo_velocity_kmh",
                impact=0.75,
                detail=f"Geo-jump velocity {geo_vel:,.0f} km/h ({event.location.city})",
            ))
        if is_vpn_foreign:
            location_score += 0.35
            reasons.append("VPN_OR_FOREIGN_IP")
        if is_odd_hour and event.amount >= 10000:
            location_score += 0.20
            reasons.append("ODD_HOUR_HIGH_VALUE")

        # 6. Historical Behavior Signals
        hist_score = 0.0
        if baseline.tx_count == 0 and event.amount >= 15000:
            hist_score += 0.35
            reasons.append("COLD_START_HIGH_VALUE")
        elif baseline.tx_count > 0:
            if zscore > 2.5 and is_new_ben:
                hist_score += 0.45
                reasons.append("BEHAVIORAL_DRIFT_NEW_PAYEE")
            if is_new_device and is_new_ben and event.amount > baseline.amount_mean * 2:
                hist_score += 0.40

        signals = SignalBreakdown(
            transaction_pattern=round(min(1.0, tx_pattern_score), 4),
            device_risk=round(min(1.0, device_score), 4),
            velocity_risk=round(min(1.0, velocity_score), 4),
            beneficiary_risk=round(min(1.0, beneficiary_score), 4),
            location_context_risk=round(min(1.0, location_score), 4),
            historical_behavior_risk=round(min(1.0, hist_score), 4),
        )

        feature_map = {
            "amount_log": amt_log,
            "amount_zscore": zscore_clipped,
            "is_round_large_amount": is_round_large,
            "is_collect_or_mandate": is_collect_mandate,
            "is_odd_hour": is_odd_hour,
            "is_new_device": is_new_device,
            "is_rooted_or_emulator": is_rooted_emu,
            "sim_swap_recent": sim_swap_recent,
            "screen_share_active": screen_share,
            "active_call_during_tx": active_call,
            "tx_count_1m": float(c_1m),
            "tx_count_5m": float(c_5m),
            "tx_count_1h": float(c_1h),
            "amount_sum_1h_log": math.log1p(sum_1h + event.amount),
            "micro_probe_then_drain": micro_probe_drain,
            "is_new_beneficiary": is_new_ben,
            "beneficiary_suspicious_handle": suspicious_handle,
            "beneficiary_fan_in_15m": float(fan_in_15m),
            "device_shared_accounts": float(shared_accts),
            "geo_velocity_kmh_capped": min(5000.0, geo_vel),
            "is_impossible_travel": is_impossible,
            "is_vpn_or_foreign_ip": is_vpn_foreign,
        }
        feature_vector = [feature_map[name] for name in FEATURE_NAMES]

        # Deduplicate reason codes preserving order
        seen: set[str] = set()
        unique_reasons: list[str] = []
        for r in reasons:
            if r not in seen:
                seen.add(r)
                unique_reasons.append(r)

        attrs.sort(key=lambda a: a.impact, reverse=True)
        return ExtractedSignals(
            signals=signals,
            feature_vector=feature_vector,
            feature_map=feature_map,
            reason_codes=unique_reasons,
            attributions=attrs[:6],
            geo_velocity_kmh=round(geo_vel, 1),
            graph_risk_score=graph_risk_score,
        )
