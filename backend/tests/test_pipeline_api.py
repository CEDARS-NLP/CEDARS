"""API integration tests for the agentic pipeline."""

import asyncio
import json

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, patch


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


# ── Pipeline Run helpers ─────────────────────────────────────────


async def _ingest_test_data(client: AsyncClient, pid: str) -> None:
    """Create data source and ingest test notes."""
    create_resp = await client.post(
        f"/api/v1/projects/{pid}/data/sources",
        json={
            "name": "test.csv",
            "connector_type": "file_upload",
            "config": {
                "s3_key": "test.csv",
                "file_type": "csv",
                "column_mapping": {
                    "patient_id": "patient_id",
                    "text_id": "text_id",
                    "text": "text",
                    "note_date": "date",
                },
            },
        },
    )
    ds_id = create_resp.json()["id"]

    csv_data = (
        b"patient_id,text_id,text,date\n"
        b"P001,N001,Patient presents with troponin elevation and chest pain.,2026-01-10\n"
        b"P001,N002,No evidence of DVT was found in lower extremities.,2026-01-11\n"
        b"P002,N003,Confirmed MI with troponin elevation and ST changes.,2026-01-12\n"
        b"P003,N004,Routine check-up all labs normal.,2026-01-13\n"
    )
    with patch("app.connectors.file_upload.download_file", return_value=csv_data):
        await client.post(f"/api/v1/projects/{pid}/data/sources/{ds_id}/ingest")


async def _create_committed_event_config(client: AsyncClient, pid: str) -> str:
    """Create and commit an event config, return its ID."""
    resp = await client.post(
        f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
    )
    eid = resp.json()["id"]
    await client.post(f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit")
    return eid


def _mock_classify_response():
    """Set up mock for litellm.acompletion used by classifier."""
    from unittest.mock import MagicMock

    def _make_response(*args, **kwargs):
        msg = MagicMock()
        msg.content = json.dumps({
            "event_detected": True,
            "confidence": 0.9,
            "reasoning": "Troponin elevated, consistent with MI",
        })
        choice = MagicMock()
        choice.message = msg
        usage = MagicMock()
        usage.prompt_tokens = 100
        usage.completion_tokens = 50
        usage.total_tokens = 150
        resp = MagicMock()
        resp.choices = [choice]
        resp.usage = usage
        return resp

    return _make_response


class TestPipelineRun:
    async def test_run_sample(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["run_type"] == "sample"
            assert data["total_patients"] <= 2
            # Wait for background task to complete
            await asyncio.sleep(0.5)

    async def test_run_full_requires_committed(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-full",
        )
        assert resp.status_code == 400
        assert "committed" in resp.json()["detail"].lower()

    async def test_run_full_committed(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = await _create_committed_event_config(client, pid)

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-full",
            )
            assert resp.status_code == 200
            data = resp.json()
            assert data["run_type"] == "full"
            assert data["total_patients"] == 3
            await asyncio.sleep(0.5)

    async def test_list_runs(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 1},
            )
            await asyncio.sleep(0.5)

        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs")
        assert resp.status_code == 200
        runs = resp.json()
        assert len(runs) == 1

    async def test_get_run_stats(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(1)

        stats_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/stats"
        )
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["total"] > 0
        assert stats["completed"] + stats["queued"] + stats["failed"] + stats["skipped"] == stats["total"]

    async def test_cancel_run(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            run_id = run_resp.json()["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/cancel"
        )
        assert resp.status_code == 200
        assert resp.json()["is_cancelled"] is True

    async def test_list_tasks(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(1)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/tasks"
        )
        assert resp.status_code == 200
        tasks = resp.json()
        assert len(tasks) > 0
        assert all("status" in t for t in tasks)

    async def test_get_single_task(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(1)

        # Get task list, then fetch single task
        tasks_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/tasks"
        )
        task_id = tasks_resp.json()[0]["id"]

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/tasks/{task_id}"
        )
        assert resp.status_code == 200
        assert resp.json()["id"] == task_id

    async def test_get_task_not_found(self, client):
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 1},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(0.5)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/tasks/999999"
        )
        assert resp.status_code == 404


class TestPipelineMetrics:
    async def test_metrics_no_reviews(self, client):
        """Metrics endpoint returns zeros when no annotations reviewed."""
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 2},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(1)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/metrics"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total_reviewed"] == 0
        assert data["precision"] is None

    async def test_metrics_run_not_found(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/nonexistent/metrics"
        )
        assert resp.status_code == 404

    async def test_commit_with_threshold(self, client):
        """Commit endpoint accepts optional confidence_threshold."""
        await register_and_login(client)
        pid = await create_project(client)

        create_resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )
        eid = create_resp.json()["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events/{eid}/commit",
            json={"confidence_threshold": 0.85},
        )
        assert resp.status_code == 200
        assert resp.json()["is_committed"] is True
        assert resp.json()["confidence_threshold"] == 0.85

    async def test_retry_stalled(self, client):
        """Retry-stalled endpoint returns retried count."""
        await register_and_login(client)
        pid = await create_project(client)
        await _ingest_test_data(client, pid)
        eid = (await client.post(
            f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG_BODY
        )).json()["id"]

        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = _mock_classify_response()
            run_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/events/{eid}/run-sample",
                json={"sample_size": 1},
            )
            run_id = run_resp.json()["id"]
            await asyncio.sleep(0.5)

        # No tasks should be stalled (just created)
        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/retry-stalled"
        )
        assert resp.status_code == 200
        assert resp.json()["retried_count"] == 0

    async def test_retry_stalled_not_found(self, client):
        await register_and_login(client)
        pid = await create_project(client)

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/nonexistent/retry-stalled"
        )
        assert resp.status_code == 404
