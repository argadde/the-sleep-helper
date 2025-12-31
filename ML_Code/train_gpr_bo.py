import os, argparse, json, joblib
import kagglehub
import numpy as np
import pandas as pd
from sklearn.gaussian_process.kernels import RBF, WhiteKernel
from sklearn.gaussian_process import GaussianProcessRegressor
from sklearn.compose import ColumnTransformer
from sklearn.preprocessing import StandardScaler, OneHotEncoder
from sklearn.pipeline import Pipeline
from sklearn.impute import SimpleImputer
from .data_prep_kaggle import load_kaggle_folder

STAGES = ["wake","light","deep","rem"]

def fit_gpr(df: pd.DataFrame, use_features: list[str]):
    # Features: selected ambient + stage
    num_cols = use_features
    cat_cols = ["stage"]
    # Numeric pipeline: impute NaN (constant) then scale
    num_pipe = Pipeline([
        ("imputer", SimpleImputer(strategy="constant", fill_value=0.0)),
        ("scaler", StandardScaler()),
    ])
    pre = ColumnTransformer([
        ("num", num_pipe, num_cols),
        ("stage", OneHotEncoder(categories=[STAGES], handle_unknown="ignore"), cat_cols)
    ], remainder="drop")
    kernel = 1.0 * RBF(length_scale=1.0) + WhiteKernel(noise_level=1.0)
    gpr = GaussianProcessRegressor(kernel=kernel, alpha=1e-6, normalize_y=True, random_state=42)
    pipe = Pipeline([("pre", pre), ("gpr", gpr)])
    X = df[num_cols + ["stage"]]
    y = df["sleep_score"].values.astype(float)
    pipe.fit(X, y)
    return pipe

def derive_comfort(df: pd.DataFrame):
    # Learn a simple ideal temperature band per stage by maximizing sleep_score over temp bins
    out = {}
    for stg, sub in df.groupby("stage"):
        if len(sub) < 50:
            continue
        bins = np.linspace(sub["temp_c"].min(), sub["temp_c"].max(), 12)
        sub["bin"] = pd.cut(sub["temp_c"], bins, include_lowest=True)
        grp = sub.groupby("bin")["sleep_score"].mean().dropna()
        if grp.empty:
            continue
        best_bin = grp.idxmax()
        low = best_bin.left if hasattr(best_bin, "left") else float(sub["temp_c"].quantile(0.4))
        high = best_bin.right if hasattr(best_bin, "right") else float(sub["temp_c"].quantile(0.6))
        ideal = float((low + high) / 2.0)
        out[stg] = {"low": float(low), "high": float(high), "ideal_temp_c": ideal}
    # backfill missing
    for st in ["wake","light","deep","rem"]:
        out.setdefault(st, {"low": 24.0, "high": 27.0, "ideal_temp_c": 25.5})
    return out

def main(data_dir: str | None, out_dir: str, kaggle_id: str, features_csv: str | None):
    if not data_dir:
        print(f"[kagglehub] downloading dataset: {kaggle_id} ...")
        data_dir = kagglehub.dataset_download(kaggle_id)
        print(f"[kagglehub] cached at: {data_dir}")
    df = load_kaggle_folder(data_dir)
    # subsample to speed up GPR fitting (optional)
    df = df.sample(n=5000, random_state=42)  # try 2000–5000 rows if large

    os.makedirs(out_dir, exist_ok=True)
    # Determine features to use
    default_feats = ["temp_c","humidity_pct","light_lux","sound_db"]
    use_feats = [s.strip() for s in (features_csv.split(",") if features_csv else default_feats) if s.strip() in df.columns]
    if not use_feats:
        raise ValueError(f"No usable features found in data. Tried: {features_csv or default_feats}")
    print(f"[gpr] using features: {use_feats}")
    pipe = fit_gpr(df, use_feats)
    # Save the selected features for inference
    with open(os.path.join(out_dir, "gpr_features.json"), "w", encoding="utf-8") as f:
        json.dump({"features": use_feats}, f)
    joblib.dump(pipe, os.path.join(out_dir, "gpr_pipeline.joblib"))
    comfort = derive_comfort(df)
    with open(os.path.join(out_dir, "comfort_by_stage.json"), "w", encoding="utf-8") as f:
        json.dump(comfort, f, indent=2)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--data_dir", required=False, default=None, help="Optional local dir of Kaggle CSVs; if omitted, downloads via kagglehub")
    ap.add_argument("--out_dir", required=True)
    ap.add_argument("--kaggle_id", required=False, default="manideepreddy966/wearables-dataset", help="Kaggle dataset identifier for kagglehub")
    ap.add_argument("--features", required=False, default=None, help="Comma-separated ambient features to use, e.g., 'temp_c,humidity_pct'")
    args = ap.parse_args()
    main(args.data_dir, args.out_dir, args.kaggle_id, args.features)
