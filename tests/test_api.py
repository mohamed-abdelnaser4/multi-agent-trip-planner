from __future__ import annotations

import json

import httpx
import pytest
from httpx import ASGITransport

from trip_planner.api import _rate_buckets, app
from trip_planner.config import settings


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "offline_mode", True)
    monkeypatch.setattr(settings, "mock_latency_ms", 0)
    _rate_buckets.clear()


async def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_health_and_session_lifecycle() -> None:
    async with await _client() as client:
        health = await client.get("/api/health")
        assert health.status_code == 200
        assert health.json()["mode"] == "offline"

        created = await client.post("/api/sessions")
        session_id = created.json()["session_id"]
        state = await client.get(f"/api/sessions/{session_id}/state")
        assert state.status_code == 200
        assert state.json()["destination"] is None

        reset = await client.post(f"/api/sessions/{session_id}/reset")
        assert reset.json() == {"reset": True}

        deleted = await client.delete(f"/api/sessions/{session_id}")
        assert deleted.json() == {"deleted": True}
        missing = await client.get(f"/api/sessions/{session_id}/state")
        assert missing.status_code == 404


async def test_sse_message_stream() -> None:
    async with await _client() as client:
        created = await client.post("/api/sessions")
        session_id = created.json()["session_id"]
        payload = {
            "text": (
                "5 days in March from Cairo for two, about $3,000, "
                "warm weather, food and history, relaxed pace"
            )
        }
        events = []
        async with client.stream(
            "POST", f"/api/sessions/{session_id}/messages", json=payload
        ) as response:
            assert response.status_code == 200
            async for line in response.aiter_lines():
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))
        kinds = [event["type"] for event in events]
        assert "handoff" in kinds
        assert "done" in kinds
        assert "error" not in kinds
        state = await client.get(f"/api/sessions/{session_id}/state")
        assert state.json()["destination"]["id"] == "nairobi"
