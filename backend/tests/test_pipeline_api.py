"""API integration tests for the agentic pipeline."""

import pytest
from httpx import AsyncClient


async def register_and_login(client: AsyncClient, email: str = "admin@example.com") -> None:
    await client.post(
        "/api/v1/auth/register",
        json={"email": email, "name": "Admin", "password": "secret123"},
    )
    await client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "secret123"},
    )


async def create_project(client: AsyncClient) -> str:
    resp = await client.post(
        "/api/v1/projects",
        json={"name": "Pipeline Test Project", "description": "test"},
    )
    return resp.json()["id"]


EVENT_CONFIG_BODY = {
    "name": "Myocardial Infarction",
    "description": "Confirmed MI event in clinical notes",
    "include_criteria": "Troponin elevation, ECG changes, chest pain",
    "exclude_criteria": "Rule-out, family history only",
    "search_patterns": {
        "keywords": ["troponin", "MI"],
        "regex_patterns": [r"troponin.*elevated"],
        "exclusion_patterns": ["rule.?out"],
    },
    "llm_provider": "ollama",
    "llm_model": "llama3",
}


class TestEventConfigCRUD:
    async def test_create_event_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events",
            json=EVENT_CONFIG_BODY,
        )
        assert resp.status_code == 201
        data = resp.json()
        assert data["name"] == "Myocardial Infarction"
        assert data["project_id"] == pid
        assert data["is_committed"] is False
        assert data["search_patterns"]["keywords"] == ["troponin", "MI"]

    async def test_list_event_configs(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        await client.post(f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY)
        await client.post(
            f"/api/v1/projects/{pid}/pipeline/events",
            json={**EVENT_CONFIG_BODY, "name": "DVT"},
        )

        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/events")
        assert resp.status_code == 200
        configs = resp.json()
        assert len(configs) == 2

    async def test_get_event_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/events/{eid}")
        assert resp.status_code == 200
        assert resp.json()["id"] == eid

    async def test_get_nonexistent_returns_404(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/events/nonexistent")
        assert resp.status_code == 404

    async def test_update_event_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        resp = await client.put(
            f"/api/v1/projects/{pid}/pipeline/events/{eid}",
            json={"name": "Updated MI", "confidence_threshold": 0.75},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["name"] == "Updated MI"
        assert data["confidence_threshold"] == 0.75

    async def test_delete_event_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        resp = await client.delete(f"/api/v1/projects/{pid}/pipeline/events/{eid}")
        assert resp.status_code == 204

        # Verify it's gone
        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/events/{eid}")
        assert resp.status_code == 404

    async def test_commit_event_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        resp = await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")
        assert resp.status_code == 200
        assert resp.json()["is_committed"] is True

    async def test_cannot_update_committed_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")

        resp = await client.put(
            f"/api/v1/projects/{pid}/pipeline/events/{eid}",
            json={"name": "Should Fail"},
        )
        assert resp.status_code == 400
        assert "committed" in resp.json()["detail"].lower()

    async def test_cannot_delete_committed_config(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")

        resp = await client.delete(f"/api/v1/projects/{pid}/pipeline/events/{eid}")
        assert resp.status_code == 400
        assert "committed" in resp.json()["detail"].lower()

    async def test_cannot_double_commit(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")

        resp = await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")
        assert resp.status_code == 400
        assert "already committed" in resp.json()["detail"].lower()
