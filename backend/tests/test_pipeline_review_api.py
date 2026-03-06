"""API integration tests for pipeline review endpoints."""

import asyncio
import json

import pytest
from httpx import AsyncClient
from unittest.mock import AsyncMock, MagicMock, patch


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
        json={"name": "Review Test Project", "description": "test"},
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


def _mock_classify_response():
    """Set up mock for litellm.acompletion used by classifier."""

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


async def _setup_pipeline_run(client: AsyncClient):
    """Full setup: register, create project, ingest data, run sample pipeline.

    Returns (project_id, run_id).
    """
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
            json={"sample_size": 3},
        )
        run_id = run_resp.json()["id"]
        await asyncio.sleep(1.0)

    return pid, run_id


class TestReviewProgress:
    async def test_get_progress(self, client):
        """Progress endpoint returns total > 0, pending == total, reviewed == 0."""
        pid, run_id = await _setup_pipeline_run(client)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/progress"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["total"] > 0
        assert data["pending"] == data["total"]
        assert data["reviewed"] == 0


class TestReviewNext:
    async def test_get_next_unreviewed(self, client):
        """Next endpoint returns an annotation with evidence and progress."""
        pid, run_id = await _setup_pipeline_run(client)

        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data is not None
        assert "annotation" in data
        assert "evidence" in data
        assert "progress" in data
        assert data["annotation"]["review_status"] == "PENDING"
        assert data["annotation"]["id"] is not None

    async def test_returns_null_when_all_reviewed(self, client):
        """After reviewing all annotations, next returns null."""
        pid, run_id = await _setup_pipeline_run(client)

        # Review all pending annotations one by one
        for _ in range(100):  # safety limit
            resp = await client.get(
                f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
            )
            assert resp.status_code == 200
            data = resp.json()
            if data is None:
                break
            annotation_id = data["annotation"]["id"]
            review_resp = await client.post(
                f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{annotation_id}",
                json={"action": "confirm"},
            )
            assert review_resp.status_code == 200
        else:
            pytest.fail("Did not exhaust all annotations after 100 iterations")

        # Now next should return null
        resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        assert resp.status_code == 200
        assert resp.json() is None


class TestSubmitReview:
    async def test_confirm(self, client):
        """Confirm action sets status to CONFIRMED."""
        pid, run_id = await _setup_pipeline_run(client)

        # Get next annotation
        next_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        annotation_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{annotation_id}",
            json={"action": "confirm"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["review_status"] == "CONFIRMED"
        assert data["annotation_id"] == annotation_id

    async def test_reject(self, client):
        """Reject action sets status to REJECTED."""
        pid, run_id = await _setup_pipeline_run(client)

        next_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        annotation_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{annotation_id}",
            json={"action": "reject"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["review_status"] == "REJECTED"
        assert data["annotation_id"] == annotation_id

    async def test_skip(self, client):
        """Skip action sets status to SKIPPED."""
        pid, run_id = await _setup_pipeline_run(client)

        next_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        annotation_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{annotation_id}",
            json={"action": "skip"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["review_status"] == "SKIPPED"
        assert data["annotation_id"] == annotation_id

    async def test_metrics_update_after_review(self, client):
        """After confirming an annotation, metrics endpoint shows total_reviewed >= 1."""
        pid, run_id = await _setup_pipeline_run(client)

        # Get and confirm first annotation
        next_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next"
        )
        annotation_id = next_resp.json()["annotation"]["id"]

        await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{annotation_id}",
            json={"action": "confirm"},
        )

        # Check metrics
        metrics_resp = await client.get(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/metrics"
        )
        assert metrics_resp.status_code == 200
        metrics = metrics_resp.json()
        assert metrics["total_reviewed"] >= 1
