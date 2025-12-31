import os, glob
import numpy as np
import pandas as pd

"""Dreamt-format wearable loader (tailored to S002_whole_df.csv schema)

Expected columns (case-sensitive as in sample):
- TIMESTAMP (seconds, float) — high-frequency index (e.g., 64 Hz)
- HR (heart rate, bpm)
- TEMP (skin/body temp, °C)
- ACC_X, ACC_Y, ACC_Z (accelerometer axes, arbitrary units)
- Sleep_Stage (stage codes like W, P, N1, N2, N3, R)

We aggregate to 30s windows to match the runtime cadence.
Features per 30s window:
- heart_rate_bpm: mean(HR)
- body_temp_c: mean(TEMP)
- body_movement: mean(|accel|) where |accel| = sqrt(ACC_X^2 + ACC_Y^2 + ACC_Z^2)
Target:
- stage mapped to {wake, light, deep, rem} using:
  W->wake, P->wake, N1/N2->light, N3->deep, R->rem (others→wake)
"""

STAGE_MAP = {
    "w": "wake",
    "p": "wake",
    "n1": "light",
    "n2": "light",
    "n3": "deep",
    "r": "rem",
}

def _map_stage(x: str) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "wake"
    x = str(x).strip().lower()
    return STAGE_MAP.get(x, "wake")  # default to wake

def _agg_30s(df: pd.DataFrame) -> pd.DataFrame:
    # Derive 30s window id
    df = df.copy()
    df["window"] = (df["TIMESTAMP"].astype(float) // 30).astype(int)
    # Movement magnitude per sample
    acc_mag = np.sqrt(df["ACC_X"].astype(float)**2 + df["ACC_Y"].astype(float)**2 + df["ACC_Z"].astype(float)**2)
    df["acc_mag"] = acc_mag
    # Aggregate features
    feats = df.groupby("window").agg({
        "HR": "mean",
        "TEMP": "mean",
        "acc_mag": "mean",
        "Sleep_Stage": lambda s: s.mode().iloc[0] if len(s.mode()) else s.iloc[-1]
    }).rename(columns={
        "HR": "heart_rate_bpm",
        "TEMP": "body_temp_c",
        "acc_mag": "body_movement",
        "Sleep_Stage": "stage_raw",
    }).reset_index(drop=True)
    feats["stage"] = feats["stage_raw"].apply(_map_stage)
    return feats[["heart_rate_bpm","body_temp_c","body_movement","stage"]]

def load_folder(folder: str) -> pd.DataFrame:
    files = glob.glob(os.path.join(folder, "*.csv"))
    if not files:
        raise FileNotFoundError(f"No CSVs in {folder}")
    frames = []
    required = {"TIMESTAMP","HR","TEMP","ACC_X","ACC_Y","ACC_Z","Sleep_Stage"}
    for fp in files:
        df = pd.read_csv(fp)
        missing = [c for c in required if c not in df.columns]
        if missing:
            raise KeyError(f"{fp} missing columns: {missing}")
        frames.append(_agg_30s(df))
    all_df = pd.concat(frames, axis=0, ignore_index=True)
    # Basic cleaning
    all_df = all_df.replace([np.inf, -np.inf], np.nan).dropna()
    return all_df
