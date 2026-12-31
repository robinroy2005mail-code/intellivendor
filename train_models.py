"""Reproducible ML training & evaluation pipeline for IntelliVendor.

Generates a documented synthetic historical vendor/order/delivery dataset
(data/vendor_history.csv), trains a Random Forest classifier using a
chronological (time-aware) 80/20 train/test split, computes real evaluation
metrics (accuracy, precision, recall, F1, confusion matrix, feature
importances), and persists the pipeline + metrics under models/.

Academic honesty note: Synthetic data is used for demonstration and pipeline
validation. Replace data/vendor_history.csv with real historical records
before claiming real-world predictive accuracy.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import (
    accuracy_score,
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
MODELS_DIR = BASE_DIR / "models"
DATASET_PATH = DATA_DIR / "vendor_history.csv"
MODEL_PATH = MODELS_DIR / "rf_delay_risk.joblib"
METRICS_PATH = MODELS_DIR / "rf_metrics.json"
MODEL_VERSION = "RF-v1.0"

CATEGORIES = [
    "Electronics",
    "Office Supplies",
    "Logistics",
    "Packaging",
    "Raw Materials",
    "IT Equipment",
]


def generate_dataset(n_records: int = 600, seed: int = 42) -> pd.DataFrame:
    """Create a realistic, time-ordered synthetic procurement history dataset."""
    rng = np.random.default_rng(seed)
    start_date = date(2024, 1, 5)

    # Simulate 24 recurring vendors with distinct baseline reliability profiles
    vendor_profiles = []
    for i in range(24):
        tier = rng.choice(["reliable", "average", "risky"], p=[0.42, 0.35, 0.23])
        if tier == "reliable":
            base_late = rng.uniform(0.03, 0.16)
            base_delay = rng.uniform(0.1, 1.4)
            base_accept = rng.uniform(0.95, 0.995)
        elif tier == "average":
            base_late = rng.uniform(0.18, 0.42)
            base_delay = rng.uniform(1.5, 4.2)
            base_accept = rng.uniform(0.89, 0.96)
        else:
            base_late = rng.uniform(0.45, 0.85)
            base_delay = rng.uniform(4.0, 9.5)
            base_accept = rng.uniform(0.76, 0.91)
        vendor_profiles.append({
            "vendor_code": f"VND-{i+1:03d}",
            "category": CATEGORIES[i % len(CATEGORIES)],
            "base_late": base_late,
            "base_delay": base_delay,
            "base_accept": base_accept,
        })

    rows = []
    for idx in range(n_records):
        order_dt = start_date + timedelta(days=int(idx * 1.4 + rng.integers(0, 2)))
        profile = vendor_profiles[int(rng.integers(0, len(vendor_profiles)))]

        lead_days = int(rng.integers(3, 35))
        order_value = float(np.round(rng.uniform(4500, 145000), 2))
        ordered_qty = int(rng.integers(20, 600))
        late_rate = float(np.round(np.clip(profile["base_late"] + rng.normal(0, 0.08), 0.0, 1.0), 3))
        avg_delay_days = float(np.round(np.clip(profile["base_delay"] + rng.normal(0, 0.9), 0.0, 15.0), 2))
        acceptance_rate = float(np.round(np.clip(profile["base_accept"] + rng.normal(0, 0.03), 0.65, 1.0), 3))
        category = profile["category"]

        # Seasonal peak (Oct-Dec) and tight lead times slightly elevate delay probability
        seasonal_bump = 0.11 if order_dt.month in (10, 11, 12) else 0.0
        tight_lead_bump = 0.14 if lead_days <= 6 else (0.05 if lead_days <= 10 else 0.0)
        value_bump = 0.07 if order_value >= 90000 else 0.0
        cat_bump = 0.06 if category in ("Logistics", "Raw Materials", "Electronics") else 0.0
        quality_bump = 0.15 * (1.0 - acceptance_rate) / 0.35

        delay_prob = np.clip(
            0.04
            + 0.56 * late_rate
            + 0.032 * avg_delay_days
            + tight_lead_bump
            + value_bump
            + seasonal_bump
            + cat_bump
            + quality_bump
            + rng.normal(0, 0.06),
            0.02,
            0.97,
        )
        delayed = int(rng.random() < delay_prob)
        actual_delay = int(max(1, rng.poisson(max(1.5, avg_delay_days + 1.5)))) if delayed else 0

        rows.append({
            "record_id": idx + 1,
            "order_date": order_dt.isoformat(),
            "vendor_code": profile["vendor_code"],
            "category": category,
            "hist_late_rate": late_rate,
            "hist_avg_delay_days": avg_delay_days,
            "hist_acceptance_rate": acceptance_rate,
            "lead_days": lead_days,
            "order_value": order_value,
            "ordered_qty": ordered_qty,
            "actual_delay_days": actual_delay,
            "delayed": delayed,
        })

    df = pd.DataFrame(rows).sort_values("order_date").reset_index(drop=True)
    DATA_DIR.mkdir(exist_ok=True)
    df.to_csv(DATASET_PATH, index=False)
    return df


def train_and_evaluate(force_regen: bool = False) -> dict:
    DATA_DIR.mkdir(exist_ok=True)
    MODELS_DIR.mkdir(exist_ok=True)

    if force_regen or not DATASET_PATH.exists():
        df = generate_dataset()
    else:
        df = pd.read_csv(DATASET_PATH).sort_values("order_date").reset_index(drop=True)

    numeric_features = [
        "hist_late_rate",
        "hist_avg_delay_days",
        "hist_acceptance_rate",
        "lead_days",
        "order_value",
    ]
    categorical_features = ["category"]
    feature_cols = numeric_features + categorical_features

    # Chronological (time-aware) 80/20 split to avoid temporal data leakage
    split_idx = int(len(df) * 0.80)
    train_df = df.iloc[:split_idx]
    test_df = df.iloc[split_idx:]

    X_train, y_train = train_df[feature_cols], train_df["delayed"]
    X_test, y_test = test_df[feature_cols], test_df["delayed"]

    preprocessor = ColumnTransformer(
        transformers=[
            ("num", "passthrough", numeric_features),
            ("cat", OneHotEncoder(handle_unknown="ignore"), categorical_features),
        ]
    )

    pipeline = Pipeline(
        steps=[
            ("prep", preprocessor),
            (
                "rf",
                RandomForestClassifier(
                    n_estimators=200,
                    max_depth=8,
                    min_samples_leaf=4,
                    class_weight="balanced",
                    random_state=42,
                ),
            ),
        ]
    )

    pipeline.fit(X_train, y_train)
    y_pred = pipeline.predict(X_test)
    y_prob = pipeline.predict_proba(X_test)[:, 1]

    cm = confusion_matrix(y_test, y_pred, labels=[0, 1])
    tn, fp, fn, tp = [int(x) for x in cm.ravel()]

    # Aggregate feature importances cleanly back to human-readable base features
    raw_names = pipeline.named_steps["prep"].get_feature_names_out()
    raw_imp = pipeline.named_steps["rf"].feature_importances_
    friendly_map = {
        "num__hist_late_rate": "Historical Late Rate",
        "num__hist_avg_delay_days": "Average Delay Days",
        "num__hist_acceptance_rate": "Quality Acceptance Rate",
        "num__lead_days": "Planned Lead Time (Days)",
        "num__order_value": "Order Value (INR)",
    }
    agg_imp: dict[str, float] = {}
    for name, val in zip(raw_names, raw_imp):
        if name.startswith("cat__"):
            key = "Vendor Category"
        else:
            key = friendly_map.get(name, name)
        agg_imp[key] = agg_imp.get(key, 0.0) + float(val)

    importances = [
        {"feature": k, "importance": round(v * 100, 1)}
        for k, v in sorted(agg_imp.items(), key=lambda kv: kv[1], reverse=True)
    ]

    # Simple majority-class baseline for honest academic comparison
    majority_class = int(y_train.mode()[0])
    baseline_acc = float(accuracy_score(y_test, np.full_like(y_test, majority_class)))

    metrics = {
        "model_version": MODEL_VERSION,
        "algorithm": "Random Forest Classifier (Scikit-learn)",
        "dataset_file": "data/vendor_history.csv",
        "dataset_type": "Synthetic historical procurement dataset (demo/academic evaluation)",
        "total_records": int(len(df)),
        "train_records": int(len(train_df)),
        "test_records": int(len(test_df)),
        "split_method": "Chronological 80/20 split (time-aware)",
        "date_range": f"{df['order_date'].iloc[0]} to {df['order_date'].iloc[-1]}",
        "delayed_rate_pct": round(float(df["delayed"].mean() * 100), 1),
        "baseline_accuracy_pct": round(baseline_acc * 100, 1),
        "accuracy_pct": round(float(accuracy_score(y_test, y_pred) * 100), 1),
        "precision_pct": round(float(precision_score(y_test, y_pred, zero_division=0) * 100), 1),
        "recall_pct": round(float(recall_score(y_test, y_pred, zero_division=0) * 100), 1),
        "f1_pct": round(float(f1_score(y_test, y_pred, zero_division=0) * 100), 1),
        "roc_auc": round(float(roc_auc_score(y_test, y_prob)), 3),
        "confusion_matrix": {"tn": tn, "fp": fp, "fn": fn, "tp": tp},
        "feature_importances": importances,
        "categories": CATEGORIES,
    }

    joblib.dump(pipeline, MODEL_PATH)
    METRICS_PATH.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


if __name__ == "__main__":
    result = train_and_evaluate(force_regen=True)
    print(f"Trained {result['model_version']} on {result['total_records']} records.")
    print(
        f"Test Accuracy: {result['accuracy_pct']}% | Precision: {result['precision_pct']}% | "
        f"Recall: {result['recall_pct']}% | F1: {result['f1_pct']}% | "
        f"ROC-AUC: {result['roc_auc']}"
    )
    print(f"Saved model -> {MODEL_PATH}")
    print(f"Saved metrics -> {METRICS_PATH}")
