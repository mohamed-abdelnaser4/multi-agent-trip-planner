from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path

from trip_planner.config import DATA_DIR
from trip_planner.providers.mock import WorldData


def _digest() -> str:
    hasher = hashlib.sha256()
    for path in sorted(DATA_DIR.glob("*.json")):
        hasher.update(path.name.encode())
        hasher.update(path.read_bytes())
    return hasher.hexdigest()


def test_dataset_is_complete() -> None:
    world = WorldData()
    assert len(world.destinations) == 25
    assert len(world.origins) == 10
    assert len(world.routes) == 243
    assert len(world.hotels) == 238
    assert len(world.activities) == 568
    assert len(world.events) == 47
    assert all(len(months) == 12 for months in world.climate.values())
    assert len({item["id"] for item in world.activities}) == len(world.activities)
    assert len({item["id"] for item in world.hotels}) == len(world.hotels)


def test_generator_is_reproducible() -> None:
    before = _digest()
    script = Path(__file__).resolve().parents[1] / "scripts" / "generate_mock_data.py"
    subprocess.run([sys.executable, str(script)], check=True, capture_output=True)
    assert _digest() == before
