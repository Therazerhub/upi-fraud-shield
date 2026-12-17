import time
from pathlib import Path

from upi_sentinel.ml_engine import FraudMLEngine, generate_synthetic_upi_dataset
from upi_sentinel.signals import FEATURE_NAMES


def test_synthetic_dataset_shape_and_typologies():
    X, y = generate_synthetic_upi_dataset(n_samples=2000, seed=7)
    assert X.shape == (2000, len(FEATURE_NAMES))
    assert y.shape == (2000,)
    fraud_rate = float(y.mean())
    assert 0.10 <= fraud_rate <= 0.35


def test_ml_engine_train_save_load_and_fast_inference(tmp_path: Path):
    bundle_path = tmp_path / "model_bundle.joblib"
    engine = FraudMLEngine.load_or_train(bundle_path)
    assert bundle_path.exists()
    assert engine.metrics["roc_auc"] >= 0.95
    assert engine.metrics["f1"] >= 0.85

    # Reload from disk
    reloaded = FraudMLEngine.load_or_train(bundle_path)

    # Normal low-risk vector
    normal_vec = [
        5.5, 0.1, 0.0, 0.0, 0.0,
        0.0, 0.0, 0.0, 0.0, 0.0,
        0.0, 0.0, 1.0, 5.8, 0.0,
        0.0, 0.0, 1.0, 1.0,
        0.0, 0.0, 0.0,
    ]
    # High-risk ATO + Screen-Share + Impossible travel vector
    fraud_vec = [
        11.2, 7.5, 1.0, 1.0, 1.0,
        1.0, 1.0, 1.0, 1.0, 1.0,
        3.0, 5.0, 8.0, 11.8, 1.0,
        1.0, 1.0, 6.0, 4.0,
        2500.0, 1.0, 1.0,
    ]

    t0 = time.perf_counter()
    p_norm, a_norm, _ = reloaded.predict(normal_vec)
    p_fraud, a_fraud, attrs = reloaded.predict(fraud_vec)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    assert p_norm < 0.25
    assert p_fraud > 0.80
    assert a_fraud > a_norm
    assert len(attrs) > 0
    assert elapsed_ms < 50.0
