import os
import sys
import zipfile
import math
import json
import boto3
from decimal import Decimal

S3_BUCKET = "sleep-models-bucket"
S3_KEY = "all-ml-layer.zip"
LOCAL_ZIP_PATH = "/tmp/all-ml-layer.zip"
EXTRACT_PATH = "/tmp/deps"
PYTHON_PATH = os.path.join(EXTRACT_PATH, "python")

os.makedirs(EXTRACT_PATH, exist_ok=True)

if not os.path.exists(LOCAL_ZIP_PATH):
    s3 = boto3.client("s3")
    s3.download_file(S3_BUCKET, S3_KEY, LOCAL_ZIP_PATH)

if not os.path.exists(PYTHON_PATH) or not os.listdir(PYTHON_PATH):
    with zipfile.ZipFile(LOCAL_ZIP_PATH, "r") as zip_ref:
        zip_ref.extractall(EXTRACT_PATH)

if PYTHON_PATH not in sys.path:
    sys.path.insert(0, PYTHON_PATH)

import numpy as np
import pandas as pd
import joblib

dynamodb = boto3.resource("dynamodb")
iot = boto3.client("iot-data")
s3 = boto3.client("s3")

SLEEP_TABLE = os.environ.get("SLEEP_TABLE", "SleepData")
MQTT_TOPIC_BUZZER = os.environ.get("MQTT_TOPIC_BUZZER", "sleep/buzzer")
MQTT_TOPIC_FAN = os.environ.get("MQTT_TOPIC_FAN", "sleep/fan")

XGB_KEY = "xgb_classifier.joblib"
GPR_KEY = "gpr_pipeline.joblib"

table = dynamodb.Table(SLEEP_TABLE)

_xgb = None
_gpr = None

def download_model_from_s3(key: str) -> str:
    tmp_path = f"/tmp/{key}"
    if not os.path.exists(tmp_path):
        s3.download_file(S3_BUCKET, key, tmp_path)
    return tmp_path

def load_xgb():
    global _xgb
    if _xgb is None:
        _xgb = joblib.load(download_model_from_s3(XGB_KEY))
    return _xgb

def load_gpr():
    global _gpr
    if _gpr is None:
        _gpr = joblib.load(download_model_from_s3(GPR_KEY))
    return _gpr

def dd_to_py(attr):
    if "N" in attr:
        return float(attr["N"]) if "." in attr["N"] else int(attr["N"])
    if "S" in attr:
        return attr["S"]
    if "BOOL" in attr:
        return bool(attr["BOOL"])
    if "NULL" in attr:
        return None
    return attr

def has_required_fields(flat):
    needed = ["ax", "ay", "az", "bpm", "avg_temp", "avg_hum"]
    return all(k in flat for k in needed)

def classify_stage(ax, ay, az, bpm):
    xgb = load_xgb()
    body_movement = math.sqrt(ax*ax + ay*ay + az*az)
    X = np.array([[bpm, body_movement]], dtype=float)
    pred_int = int(xgb.predict(X)[0])
    stage_map = {0: "wake", 1: "light", 2: "deep", 3: "rem"}
    return stage_map.get(pred_int, "unknown")

def predict_sleep_score(stage, temp_c, humidity_pct):
    gpr = load_gpr()
    df = pd.DataFrame([{"stage": stage, "temp_c": temp_c, "humidity_pct": humidity_pct}])
    return float(gpr.predict(df)[0])

def optimize_temperature(stage, humidity_pct):
    gpr = load_gpr()
    temps = np.linspace(18, 28, 50)
    df = pd.DataFrame([{"stage": stage, "temp_c": t, "humidity_pct": humidity_pct} for t in temps])
    scores = gpr.predict(df)
    best_idx = int(np.argmax(scores))
    return float(temps[best_idx]), float(scores[best_idx])

def run_pipeline(flat):
    stage = classify_stage(float(flat["ax"]), float(flat["ay"]), float(flat["az"]), float(flat["bpm"]))
    stage = "light" if float(flat["avg_lux"]) < 100 else stage
    target_temp, sleep_score = optimize_temperature(stage, float(flat["avg_hum"]))
    fan_on = target_temp < float(flat["avg_temp"])
    return {
        "stage": stage,
        "predicted_sleep_score": sleep_score,
        "fan_on": fan_on,
        "target_temp_c": target_temp
    }

def run_inference_and_update(pk_value, flat):
    results = run_pipeline(flat)
    table.update_item(
        Key={"timestamp": pk_value},
        UpdateExpression="SET sleep_stage = :s, predicted_sleep_score = :p",
        ExpressionAttributeValues={":s": results["stage"], ":p": Decimal(str(results["predicted_sleep_score"]))}
    )
    iot.publish(topic=MQTT_TOPIC_BUZZER, qos=1, payload=json.dumps({"stage": results["stage"]}))
    iot.publish(topic=MQTT_TOPIC_FAN, qos=1, payload=json.dumps({"fan_on": results["fan_on"]}))
    return results

def lambda_handler(event, context):
    results = []
    for rec in event.get("Records", []):
        newimg = rec["dynamodb"].get("NewImage", {})
        flat = {k: dd_to_py(v) for k, v in newimg.items()}
        if not has_required_fields(flat) or "timestamp" not in flat:
            results.append({"skipped": True, "reason": "missing required fields"})
            continue
        results.append({"ok": True, "result": run_inference_and_update(flat["timestamp"], flat)})
    return {"results": results}
