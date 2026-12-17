from __future__ import annotations

from pathlib import Path
from typing import Any

import joblib
import numpy as np
from sklearn.ensemble import HistGradientBoostingClassifier, IsolationForest
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import StandardScaler

from upi_sentinel.schemas import FeatureAttribution
from upi_sentinel.signals import FEATURE_NAMES


def generate_synthetic_upi_dataset(
    n_samples: int = 12000,
    seed: int = 42,
) -> tuple[np.ndarray, np.ndarray]:
    """Generate realistic UPI transactions covering normal behavior + 7 fraud typologies."""
    rng = np.random.default_rng(seed)
    n_fraud = int(n_samples * 0.22)
    n_legit = n_samples - n_fraud

    # Legitimate transactions
    legit = np.zeros((n_legit, len(FEATURE_NAMES)), dtype=np.float64)
    amt_legit = rng.lognormal(mean=6.0, sigma=1.1, size=n_legit).clip(10.0, 25000.0)
    legit[:, 0] = np.log1p(amt_legit)
    legit[:, 1] = rng.normal(0.0, 0.85, size=n_legit).clip(-2.5, 2.8)
    legit[:, 2] = (rng.random(n_legit) < 0.08).astype(float)
    legit[:, 3] = (rng.random(n_legit) < 0.05).astype(float)
    legit[:, 4] = (rng.random(n_legit) < 0.03).astype(float)
    legit[:, 5] = (rng.random(n_legit) < 0.04).astype(float)
    legit[:, 6] = (rng.random(n_legit) < 0.005).astype(float)
    legit[:, 7] = (rng.random(n_legit) < 0.004).astype(float)
    legit[:, 8] = 0.0
    legit[:, 9] = (rng.random(n_legit) < 0.08).astype(float)
    legit[:, 10] = rng.poisson(0.15, size=n_legit).clip(0, 2)
    legit[:, 11] = legit[:, 10] + rng.poisson(0.3, size=n_legit).clip(0, 3)
    legit[:, 12] = legit[:, 11] + rng.poisson(1.2, size=n_legit).clip(0, 6)
    legit[:, 13] = np.log1p(amt_legit * (1.0 + legit[:, 12] * 0.4))
    legit[:, 14] = 0.0
    legit[:, 15] = (rng.random(n_legit) < 0.18).astype(float)
    legit[:, 16] = 0.0
    legit[:, 17] = rng.integers(1, 3, size=n_legit).astype(float)
    legit[:, 18] = np.where(rng.random(n_legit) < 0.95, 1.0, 2.0)
    legit[:, 19] = rng.exponential(20.0, size=n_legit).clip(0.0, 180.0)
    legit[:, 20] = 0.0
    legit[:, 21] = (rng.random(n_legit) < 0.015).astype(float)

    # Fraud transactions across 7 typologies
    fraud = np.zeros((n_fraud, len(FEATURE_NAMES)), dtype=np.float64)
    typologies = rng.integers(0, 7, size=n_fraud)

    for i, t in enumerate(typologies):
        # Base elevated transaction
        amt = rng.uniform(12000, 95000)
        row = np.zeros(len(FEATURE_NAMES), dtype=np.float64)
        row[0] = np.log1p(amt)
        row[1] = rng.uniform(2.5, 9.0)
        row[2] = float(rng.random() < 0.55)
        row[13] = np.log1p(amt * rng.uniform(1.2, 3.0))
        row[15] = float(rng.random() < 0.88)
        row[17] = 1.0
        row[18] = 1.0

        if t == 0:  # SIM Swap + New Device ATO
            row[4] = float(rng.random() < 0.65)
            row[5] = 1.0
            row[7] = 1.0
            row[12] = rng.integers(2, 6)
        elif t == 1:  # Impossible Travel + VPN
            row[5] = float(rng.random() < 0.7)
            row[19] = rng.uniform(1100.0, 4800.0)
            row[20] = 1.0
            row[21] = float(rng.random() < 0.75)
        elif t == 2:  # Mule Ring Fan-In + Shared Device Farm
            row[16] = float(rng.random() < 0.65)
            row[17] = rng.integers(4, 15)
            row[18] = rng.integers(3, 8)
            row[6] = float(rng.random() < 0.7)
        elif t == 3:  # Micro-Probe + Rapid Drain
            row[10] = rng.integers(2, 5)
            row[11] = rng.integers(3, 8)
            row[14] = 1.0
        elif t == 4:  # Screen-Share / Active Call Social Engineering
            row[3] = float(rng.random() < 0.7)
            row[8] = 1.0
            row[9] = 1.0
            row[16] = float(rng.random() < 0.8)
        elif t == 5:  # Structuring / Smurfing Burst
            amt = rng.uniform(9500, 19900)
            row[0] = np.log1p(amt)
            row[1] = rng.uniform(1.8, 4.5)
            row[10] = rng.integers(3, 7)
            row[11] = rng.integers(5, 12)
            row[12] = rng.integers(8, 20)
            row[13] = np.log1p(amt * row[11])
        else:  # Compromised Emulator + Odd-Hour Drain
            row[4] = 1.0
            row[5] = 1.0
            row[6] = 1.0
            row[21] = 1.0
            row[18] = rng.integers(2, 6)

        fraud[i] = row

    X = np.vstack([legit, fraud])
    y = np.concatenate([np.zeros(n_legit, dtype=int), np.ones(n_fraud, dtype=int)])

    perm = rng.permutation(len(y))
    return X[perm], y[perm]


class FraudMLEngine:
    def __init__(
        self,
        classifier: HistGradientBoostingClassifier,
        anomaly_detector: IsolationForest,
        scaler: StandardScaler,
        feature_means: np.ndarray,
        feature_stds: np.ndarray,
        metrics: dict[str, Any],
    ) -> None:
        self.classifier = classifier
        self.anomaly_detector = anomaly_detector
        self.scaler = scaler
        self.feature_means = feature_means
        self.feature_stds = feature_stds
        self.metrics = metrics

    @classmethod
    def train_and_save(cls, bundle_path: Path) -> "FraudMLEngine":
        X, y = generate_synthetic_upi_dataset(n_samples=12000, seed=42)
        X_train, X_test, y_train, y_test = train_test_split(
            X, y, test_size=0.2, random_state=42, stratify=y
        )

        scaler = StandardScaler()
        X_train_scaled = scaler.fit_transform(X_train)
        X_test_scaled = scaler.transform(X_test)

        clf = HistGradientBoostingClassifier(
            max_iter=160,
            max_depth=6,
            learning_rate=0.08,
            l2_regularization=0.5,
            random_state=42,
        )
        clf.fit(X_train, y_train)

        # Fit IsolationForest strictly on legitimate samples for zero-day anomaly scoring
        legit_train_scaled = X_train_scaled[y_train == 0]
        iso = IsolationForest(
            n_estimators=120,
            contamination=0.03,
            random_state=42,
            n_jobs=-1,
        )
        iso.fit(legit_train_scaled)

        y_prob = clf.predict_proba(X_test)[:, 1]
        y_pred = (y_prob >= 0.5).astype(int)

        metrics = {
            "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 4),
            "precision": round(float(precision_score(y_test, y_pred)), 4),
            "recall": round(float(recall_score(y_test, y_pred)), 4),
            "f1": round(float(f1_score(y_test, y_pred)), 4),
            "dataset_size": int(len(y)),
            "fraud_rate": round(float(y.mean()), 4),
            "model_type": "HistGradientBoosting + IsolationForest Ensemble",
        }

        feature_means = X_train[y_train == 0].mean(axis=0)
        feature_stds = np.maximum(1e-3, X_train[y_train == 0].std(axis=0))

        bundle_path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "classifier": clf,
            "anomaly_detector": iso,
            "scaler": scaler,
            "feature_means": feature_means,
            "feature_stds": feature_stds,
            "metrics": metrics,
        }
        joblib.dump(payload, bundle_path)
        return cls(
            classifier=clf,
            anomaly_detector=iso,
            scaler=scaler,
            feature_means=feature_means,
            feature_stds=feature_stds,
            metrics=metrics,
        )

    @classmethod
    def load_or_train(cls, bundle_path: Path) -> "FraudMLEngine":
        if bundle_path.exists():
            payload = joblib.load(bundle_path)
            return cls(
                classifier=payload["classifier"],
                anomaly_detector=payload["anomaly_detector"],
                scaler=payload["scaler"],
                feature_means=payload["feature_means"],
                feature_stds=payload["feature_stds"],
                metrics=payload["metrics"],
            )
        return cls.train_and_save(bundle_path)

    def predict(
        self, feature_vector: list[float]
    ) -> tuple[float, float, list[FeatureAttribution]]:
        arr = np.asarray(feature_vector, dtype=np.float64).reshape(1, -1)
        prob = float(self.classifier.predict_proba(arr)[0, 1])

        arr_scaled = self.scaler.transform(arr)
        # decision_function > 0 means inlier, < 0 means outlier
        raw_df = float(self.anomaly_detector.decision_function(arr_scaled)[0])
        anomaly_score = float(np.clip(0.5 - raw_df * 1.8, 0.0, 1.0))

        # Fast z-deviation attribution against legitimate training distribution
        z_devs = np.abs((arr[0] - self.feature_means) / self.feature_stds)
        top_idx = np.argsort(z_devs)[::-1][:4]
        attributions: list[FeatureAttribution] = []
        for idx in top_idx:
            z = float(z_devs[idx])
            if z < 1.2:
                continue
            name = FEATURE_NAMES[idx]
            val = float(arr[0, idx])
            attributions.append(
                FeatureAttribution(
                    feature=name,
                    impact=round(min(1.0, z / 8.0), 3),
                    detail=f"ML deviation {z:.1f}σ (value={val:.2f})",
                )
            )

        return round(prob, 4), round(anomaly_score, 4), attributions
