import os, glob
import numpy as np
import pandas as pd

# Flexible header mapping for common variants
AMBIENT_COLS = {
    "temp_c": ["temp_c", "ambient_temp", "temperature", "Temp", "Room Temperature", "Room_Temperature"],
    "humidity_pct": ["humidity_pct", "humidity", "Humidity"],
    "light_lux": ["light_lux", "light", "Lux"],                # optional
    "sound_db": ["sound_db", "sound", "SoundDb", "Noise"],      # optional
    # if missing, we'll synthesize sleep_score from stage
    "sleep_score": ["sleep_score", "quality", "SleepQuality", "Efficiency", "score"]
}

def pick_col(df, options, allow_missing=False):
    for c in options:
        if c in df.columns:
            return c
    if allow_missing:
        return None
    raise KeyError(f"None of {options} found in {df.columns.tolist()}.")

def _stage_normalize(x: str) -> str:
    if x is None or (isinstance(x, float) and np.isnan(x)):
        return "wake"
    x = str(x).strip().lower()
    # Common encodings: W,P,N1,N2,N3,R
    if x in ("w", "wake", "p"):
        return "wake"
    if x in ("n1", "n2", "light"):
        return "light"
    if x in ("n3", "deep"):
        return "deep"
    if x in ("r", "rem"):
        return "rem"
    return "wake"

# Simple ordinal score if no label is present
# (tunable, but preserves ordering: wake < light < rem < deep)
_STAGE_TO_SCORE = {
    "wake": 0.25,
    "light": 0.55,
    "rem": 0.75,
    "deep": 0.90,
}

CANDIDATE_FILES = ["*.csv", "*sleep*.csv", "*quality*.csv"]

def load_kaggle_folder(folder: str):
    files = []
    for pat in CANDIDATE_FILES:
        files.extend(glob.glob(os.path.join(folder, pat)))
    if not files:
        raise FileNotFoundError(f"No CSVs found in {folder}. Please place Kaggle files there.")

    frames = []
    for fp in files:
        df = pd.read_csv(fp)

        # find columns
        cols = {}
        for key, opts in AMBIENT_COLS.items():
            cols[key] = pick_col(df, opts, allow_missing=(key in ["light_lux","sound_db","sleep_score"]))

        # map stage
        stage_col = None
        for cand in ["Sleep Stage", "stage", "Stage", "sleep_stage"]:
            if cand in df.columns:
                stage_col = cand
                break

        # build unified subset
        sub = pd.DataFrame()
        # required features we intend to train with
        sub["temp_c"] = df[cols["temp_c"]].astype(float)
        sub["humidity_pct"] = df[cols["humidity_pct"]].astype(float)
        # optionals
        sub["light_lux"] = df[cols["light_lux"]] if cols["light_lux"] else np.nan
        sub["sound_db"] = df[cols["sound_db"]] if cols["sound_db"] else np.nan

        # stage normalization
        if stage_col is None:
            # fallback: if no stage, treat everything as 'light'
            sub["stage"] = "light"
        else:
            sub["stage"] = df[stage_col].map(_stage_normalize)

        # sleep_score: prefer real column; otherwise synthesize from stage
        if cols["sleep_score"] is not None:
            sub["sleep_score"] = df[cols["sleep_score"]].astype(float)
        else:
            sub["sleep_score"] = sub["stage"].map(_STAGE_TO_SCORE).astype(float)

        frames.append(sub)

    all_df = pd.concat(frames, axis=0, ignore_index=True)
    # drop obvious bad rows
    all_df = all_df.replace([np.inf, -np.inf], np.nan).dropna(subset=["temp_c","humidity_pct","sleep_score"])
    return all_df
