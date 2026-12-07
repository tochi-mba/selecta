"""Helpers that test_cloud_r2_lifecycle.py shares with other test files.

They moved here so no test file imports another (T-20261207-43cf).
"""

from __future__ import annotations

import json
from pathlib import Path

LIFECYCLE = Path(__file__).resolve().parents[1] / "infra" / "r2" / "lifecycle.tf.json"


def config() -> dict:
    return json.loads(LIFECYCLE.read_text("utf-8"))


def rules(bucket: str) -> list[dict]:
    return config()["resource"]["cloudflare_r2_bucket_lifecycle"][bucket]["rules"]


def ages(bucket: str, transition: str, key: str) -> list[int]:
    return [
        rule[transition]["condition"]["max_age"]
        for rule in rules(bucket)
        if rule["enabled"] and transition in rule and key.startswith(rule["conditions"]["prefix"])
    ]
