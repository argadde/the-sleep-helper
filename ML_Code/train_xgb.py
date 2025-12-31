#!/usr/bin/env python3
import os
import argparse
import json

import numpy as np
import pandas as pd
import joblib

from sklearn.model_selection import StratifiedKFold, train_test_split
from sklearn.metrics import classification_report, f1_score, accuracy_score
from sklearn.utils import resample
from xgboost import XGBClassifier

from .data_prep_dreamt import load_folder

LABELS = ["wake", "light", "deep", "rem"]  # canonical order for mapping


def compute_class_weights(y_int: np.ndarray):
    """Inverse-frequency weights: n_samples / (n_classes * count[class])."""
    classes, counts = np.unique(y_int, return_counts=True)
    n = len(y_int)
    k = len(classes)
    weights = {c: (n / (k * cnt)) for c, cnt in zip(classes, counts)}
    w = np.array([weights[c] for c in y_int], dtype=float)
    return w, weights


def oversample_balanced(df: pd.DataFrame, y: np.ndarray):
    """Upsample minority classes so each class has the size of the largest."""
    df = df.copy()
    df["__y__"] = y
    class_counts = df["__y__"].value_counts()
    max_count = class_counts.max()

    balanced_parts = []
    for cls, cnt in class_counts.items():
        df_cls = df[df["__y__"] == cls]
        if cnt < max_count:
            df_up = resample(
                df_cls,
                replace=True,
                n_samples=max_count,
                random_state=42,
            )
            balanced_parts.append(df_up)
        else:
            balanced_parts.append(df_cls)

    df_bal = (
        pd.concat(balanced_parts, axis=0)
        .sample(frac=1.0, random_state=42)
        .reset_index(drop=True)
    )
    y_bal = df_bal["__y__"].values
    df_bal = df_bal.drop(columns=["__y__"])
    return df_bal, y_bal


def kfold_evaluate(X: np.ndarray, y: np.ndarray, int_to_class: dict, k_folds: int = 5):
    """Stratified K-fold CV with per-fold reports + macro metrics."""
    # ensure we don't ask for more folds than the smallest class count
    _, counts = np.unique(y, return_counts=True)
    min_per_class = counts.min()
    k = int(min(k_folds, max(2, min_per_class)))  # at least 2 folds

    skf = StratifiedKFold(n_splits=k, shuffle=True, random_state=42)

    fold_macro_f1 = []
    fold_acc = []

    print(f"Using {k}-fold stratified cross-validation on balanced data.")

    for fold, (tr_idx, te_idx) in enumerate(skf.split(X, y), start=1):
        X_tr, X_te = X[tr_idx], X[te_idx]
        y_tr, y_te = y[tr_idx], y[te_idx]

        # small val split for early stopping
        X_tr2, X_val, y_tr2, y_val = train_test_split(
            X_tr, y_tr, test_size=0.15, random_state=42, stratify=y_tr
        )

        w_tr2, _ = compute_class_weights(y_tr2)

        model = XGBClassifier(
            n_estimators=600,
            max_depth=5,
            subsample=0.9,
            colsample_bytree=0.9,
            learning_rate=0.05,
            reg_lambda=1.0,
            objective="multi:softprob",
            random_state=42,
            tree_method="hist",
            min_child_weight=1,
        )

        model.fit(
            X_tr2,
            y_tr2,
            sample_weight=w_tr2,
            eval_set=[(X_val, y_val)],
            eval_metric=["mlogloss", "merror"],
            verbose=False,
            early_stopping_rounds=50,
        )

        y_pred = model.predict(X_te)

        target_names = [int_to_class[i] for i in sorted(np.unique(y))]
        rep_text = classification_report(
            y_te, y_pred, target_names=target_names, zero_division=0
        )
        print(f"\n=== Fold {fold}/{k} ===")
        print(rep_text)

        fold_macro_f1.append(f1_score(y_te, y_pred, average="macro", zero_division=0))
        fold_acc.append(accuracy_score(y_te, y_pred))

    print("\n=== Cross-Validation Summary ===")
    print(f"Folds used: {k}")
    print(f"Macro F1: {np.mean(fold_macro_f1):.3f} ± {np.std(fold_macro_f1):.3f}")
    print(f"Accuracy: {np.mean(fold_acc):.3f} ± {np.std(fold_acc):.3f}")


def main(data_dir: str, out_dir: str, k_folds: int):
    df = load_folder(data_dir)

    # ---- FEATURES: 2-feature model (no body_temp_c) ----
    feats = ["heart_rate_bpm", "body_movement"]
    missing = [c for c in feats if c not in df.columns]
    if missing:
        raise ValueError(
            f"Missing required features {missing} in data. Available columns: {df.columns.tolist()}"
        )
    print("Using features:", feats)

    X_raw = df[feats].astype(float)
    stages = df["stage"].astype(str)

    # ---- dynamic mapping from stage string -> int ----
    present = sorted(
        stages.unique().tolist(),
        key=lambda s: LABELS.index(s) if s in LABELS else 999,
    )
    CLASS_TO_INT = {s: i for i, s in enumerate(present)}
    INT_TO_CLASS = {i: s for s, i in CLASS_TO_INT.items()}
    y_raw = stages.map(CLASS_TO_INT).values

    print("Class distribution before balancing:")
    for s, i in CLASS_TO_INT.items():
        print(f"  {s:>5}: {np.sum(y_raw == i)} samples")

    # ---- oversample to balance classes ----
    df_all = X_raw.copy()
    df_all["stage_int"] = y_raw
    df_bal, y_bal = oversample_balanced(df_all, y_raw)
    X_bal = df_bal[feats].values.astype(float)

    print("\nClass distribution after oversampling:")
    for i, s in INT_TO_CLASS.items():
        print(f"  {s:>5}: {np.sum(y_bal == i)} samples")

    # ---- stratified K-fold evaluation on balanced data ----
    kfold_evaluate(X_bal, y_bal, INT_TO_CLASS, k_folds=k_folds)

    # ---- final model: fit on all balanced data ----
    w_all, w_map = compute_class_weights(y_bal)
    print("\nFinal training with class weights:", w_map)

    X_tr, X_val, y_tr, y_val, w_tr, w_val = train_test_split(
        X_bal,
        y_bal,
        w_all,
        test_size=0.15,
        random_state=42,
        stratify=y_bal,
    )

    final = XGBClassifier(
        n_estimators=600,
        max_depth=5,
        subsample=0.9,
        colsample_bytree=0.9,
        learning_rate=0.05,
        reg_lambda=1.0,
        objective="multi:softprob",
        random_state=42,
        tree_method="hist",
        min_child_weight=1,
    )

    final.fit(
        X_tr,
        y_tr,
        sample_weight=w_tr,
        eval_set=[(X_val, y_val)],
        eval_metric=["mlogloss", "merror"],
        verbose=False,
        early_stopping_rounds=50,
    )

    os.makedirs(out_dir, exist_ok=True)
    model_path = os.path.join(out_dir, "xgb_classifier.joblib")
    mapping_path = os.path.join(out_dir, "xgb_classes.json")
    joblib.dump(final, model_path)
    with open(mapping_path, "w", encoding="utf-8") as f:
        json.dump(
            {"int_to_class": INT_TO_CLASS, "class_to_int": CLASS_TO_INT}, f, indent=2
        )

    print("\nSaved model to:", model_path)
    print("Saved class map to:", mapping_path)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", required=True)
    ap.add_argument("--out_dir", required=True)
    ap.add_argument(
        "--k_folds",
        type=int,
        default=5,
        help="Number of stratified CV folds (auto lowered if class is too rare)",
    )
    args = ap.parse_args()
    main(args.data_dir, args.out_dir, args.k_folds)
