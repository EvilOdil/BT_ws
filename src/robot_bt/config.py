"""Configuration loader: YAML file with environment variable overrides."""

from __future__ import annotations

import os
from pathlib import Path

import yaml


def load_config(path: str | Path = "config/default.yaml") -> dict:
    """Load YAML config and apply environment variable overrides."""
    with open(path) as f:
        cfg = yaml.safe_load(f)

    # Environment overrides
    if v := os.getenv("ROBOT_ID"):
        cfg["robot_id"] = v
    if v := os.getenv("MQTT_HOST"):
        cfg["mqtt"]["host"] = v
    if v := os.getenv("MQTT_PORT"):
        cfg["mqtt"]["port"] = int(v)
    if v := os.getenv("MQTT_USER"):
        cfg["mqtt"]["username"] = v
    if v := os.getenv("MQTT_PASSWORD"):
        cfg["mqtt"]["password"] = v
    if v := os.getenv("ZENOH_CONNECT"):
        cfg["zenoh"]["connect"] = v
    if v := os.getenv("DB_HOST"):
        db_user = os.getenv("DB_USER", "robot")
        db_pass = os.getenv("DB_PASSWORD", "changeme")
        db_host = v
        db_port = os.getenv("DB_PORT", "5432")
        db_name = os.getenv("DB_NAME", "robot_bt")
        cfg["database"]["url"] = (
            f"postgresql+psycopg2://{db_user}:{db_pass}@{db_host}:{db_port}/{db_name}"
        )

    return cfg
