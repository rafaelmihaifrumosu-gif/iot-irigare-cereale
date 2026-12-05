"""Configuratie partajata MQTT si schema mesajelor pentru cultura de cereale."""

from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

import paho.mqtt.client as mqtt

DEFAULT_BROKER_HOST = "127.0.0.1"
DEFAULT_BROKER_PORT = 1883
BASE_TOPIC = "ferma/cereale"
DEFAULT_SUBSCRIBE_TOPIC = f"{BASE_TOPIC}/#"

PARCELS = ["Parcela A", "Parcela B", "Parcela C"]
CROPS = ["Grau", "Porumb", "Orz", "Ovaz"]
SOIL_TYPES = ["Argilos", "Lutos", "Nisipos"]
IRRIGATION_MODES = ["Automat", "Fortat PORNIT", "Fortat OPRIT"]
PLANT_STAGES = [
    "Rasarire",
    "Infratire / Crestere",
    "Inspicare / Inflorire",
    "Coacere / Maturitate",
]

CROP_PROFILES: dict[str, dict[str, float]] = {
    "Grau": {"min_humidity": 38.0, "max_humidity": 65.0, "max_temp": 32.0},
    "Porumb": {"min_humidity": 45.0, "max_humidity": 75.0, "max_temp": 34.0},
    "Orz": {"min_humidity": 32.0, "max_humidity": 60.0, "max_temp": 31.0},
    "Ovaz": {"min_humidity": 40.0, "max_humidity": 68.0, "max_temp": 30.0},
}

STAGE_OFFSETS: dict[str, dict[str, float]] = {
    "Rasarire": {"min_delta": 2.0, "max_delta": 0.0, "temp_delta": -1.0},
    "Infratire / Crestere": {"min_delta": 0.0, "max_delta": 0.0, "temp_delta": 0.0},
    "Inspicare / Inflorire": {"min_delta": 8.0, "max_delta": 8.0, "temp_delta": -2.0},
    "Coacere / Maturitate": {"min_delta": -10.0, "max_delta": -10.0, "temp_delta": 2.0},
}


def get_optimal_thresholds(crop: str, plant_stage: str) -> dict[str, float]:
    """Calculeaza pragurile optime de umiditate si canicula pentru planta si stadiul ei."""
    base = CROP_PROFILES.get(crop, {"min_humidity": 38.0, "max_humidity": 65.0, "max_temp": 32.0})
    delta = STAGE_OFFSETS.get(plant_stage, {"min_delta": 0.0, "max_delta": 0.0, "temp_delta": 0.0})
    min_h = max(15.0, min(75.0, base["min_humidity"] + delta["min_delta"]))
    max_h = max(min_h + 10.0, min(90.0, base["max_humidity"] + delta["max_delta"]))
    max_t = max(24.0, min(42.0, base["max_temp"] + delta["temp_delta"]))
    return {"min_humidity": round(min_h, 1), "max_humidity": round(max_h, 1), "max_temp": round(max_t, 1)}


DEFAULT_PARCEL_CROPS: dict[str, str] = {
    "Parcela A": "Grau",
    "Parcela B": "Porumb",
    "Parcela C": "Orz",
}

DEFAULT_PARCEL_STAGES: dict[str, str] = {
    "Parcela A": "Infratire / Crestere",
    "Parcela B": "Inspicare / Inflorire",
    "Parcela C": "Rasarire",
}


def slugify_parcel(parcel: str) -> str:
    """Transforma numele parcelei intr-un segment valid de topic MQTT."""
    cleaned = re.sub(r"[^a-z0-9]+", "_", parcel.strip().lower()).strip("_")
    return cleaned or "parcela_a"


def make_topic(parcel: str, base_topic: str = BASE_TOPIC) -> str:
    """Construieste topicul MQTT de telemetrie pentru o parcela."""
    base = base_topic.strip().rstrip("/") or BASE_TOPIC
    return f"{base}/{slugify_parcel(parcel)}/telemetrie"


def build_telemetry_payload(
    parcel: str,
    crop: str,
    soil_humidity: float,
    air_temp: float,
    rain_mm: float = 0.0,
    tank_level: float = 80.0,
    query_mode: str = "manual",
    sample_seq: int = 1,
    humidity_threshold_min: float = 38.0,
    humidity_threshold_max: float = 65.0,
    heat_threshold: float = 32.0,
    flow_rate_lpm: float = 25.0,
    soil_type: str = "Lutos",
    irrigation_mode: str = "Automat",
    valve_open: bool = False,
    plant_stage: str = "Infratire / Crestere",
) -> dict[str, Any]:
    """Construieste dictionarul complet de telemetrie si praguri pentru cultura de cereale."""
    return {
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "seq": int(sample_seq),
        "parcel": parcel,
        "crop": crop,
        "plant_stage": plant_stage,
        "soil_type": soil_type,
        "soil_humidity": round(float(soil_humidity), 1),
        "humidity_threshold_min": round(float(humidity_threshold_min), 1),
        "humidity_threshold_max": round(float(humidity_threshold_max), 1),
        "heat_threshold": round(float(heat_threshold), 1),
        "air_temp": round(float(air_temp), 1),
        "rain_mm": round(float(rain_mm), 1),
        "tank_level": round(float(tank_level), 1),
        "flow_rate_lpm": round(float(flow_rate_lpm), 1),
        "irrigation_mode": irrigation_mode,
        "valve_open": bool(valve_open),
        "query_mode": query_mode,
    }


def serialize_payload(payload: dict[str, Any]) -> str:
    """Serializeaza mesajul de telemetrie in format JSON UTF-8."""
    return json.dumps(payload, ensure_ascii=False)


def parse_telemetry_payload(raw_payload: str | bytes) -> dict[str, Any] | None:
    """Parseaza si valideaza un mesaj JSON primit prin MQTT."""
    try:
        text = raw_payload.decode("utf-8") if isinstance(raw_payload, bytes) else str(raw_payload)
        data = json.loads(text)
    except (UnicodeDecodeError, json.JSONDecodeError, TypeError):
        return None

    if not isinstance(data, dict):
        return None

    required = ("parcel", "crop", "soil_humidity", "air_temp")
    if any(key not in data for key in required):
        return None

    try:
        crop = str(data["crop"])
        profile = CROP_PROFILES.get(crop, {"min_humidity": 38.0, "max_humidity": 65.0, "max_temp": 32.0})
        return {
            "timestamp": str(data.get("timestamp") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
            "seq": int(data.get("seq", 0)),
            "parcel": str(data["parcel"]),
            "crop": crop,
            "plant_stage": str(data.get("plant_stage", "Infratire / Crestere")),
            "soil_type": str(data.get("soil_type", "Lutos")),
            "soil_humidity": float(data["soil_humidity"]),
            "humidity_threshold_min": float(data.get("humidity_threshold_min", profile["min_humidity"])),
            "humidity_threshold_max": float(data.get("humidity_threshold_max", profile["max_humidity"])),
            "heat_threshold": float(data.get("heat_threshold", profile["max_temp"])),
            "air_temp": float(data["air_temp"]),
            "rain_mm": float(data.get("rain_mm", 0.0)),
            "tank_level": float(data.get("tank_level", 100.0)),
            "flow_rate_lpm": float(data.get("flow_rate_lpm", 25.0)),
            "irrigation_mode": str(data.get("irrigation_mode", "Automat")),
            "valve_open": bool(data.get("valve_open", False)),
            "query_mode": str(data.get("query_mode", "necunoscut")),
        }
    except (ValueError, TypeError):
        return None


def matches_filter(payload: dict[str, Any], parcel_filter: str, crop_filter: str) -> bool:
    """Verifica daca mesajul corespunde filtrelor selectate in GUI de subscriber."""
    if parcel_filter and parcel_filter != "Toate" and payload.get("parcel") != parcel_filter:
        return False
    if crop_filter and crop_filter != "Toate" and payload.get("crop") != crop_filter:
        return False
    return True


def create_mqtt_client(client_id: str) -> mqtt.Client:
    """Creeaza un client paho-mqtt configurat pentru API v2 (MQTT 3.1.1)."""
    return mqtt.Client(
        callback_api_version=mqtt.CallbackAPIVersion.VERSION2,
        client_id=client_id,
        protocol=mqtt.MQTTv311,
    )
