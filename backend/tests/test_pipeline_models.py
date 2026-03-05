"""Tests for pipeline data models."""

import pytest


async def _get_session(app):
    from app.common.database import get_session

    gen = app.dependency_overrides[get_session]()
    session = await gen.__anext__()
    yield session
    try:
        await gen.__anext__()
    except StopAsyncIteration:
        pass


class TestEventConfigModel:
    async def test_create_event_config(self, app):
        from app.pipeline.models import EventConfig

        async for session in _get_session(app):
            config = EventConfig(
                project_id="proj-1",
                name="Myocardial Infarction",
                description="Confirmed MI event",
                include_criteria="Troponin elevation, ECG changes",
                exclude_criteria="Rule-out, family history only",
                search_patterns={
                    "keywords": ["troponin", "MI"],
                    "regex_patterns": [r"troponin.*elevated"],
                    "exclusion_patterns": ["rule.?out"],
                },
                llm_provider="ollama",
                llm_model="llama3",
            )
            session.add(config)
            await session.commit()
            await session.refresh(config)
            assert config.id is not None
            assert config.is_committed is False
            assert config.confidence_threshold is None

    async def test_event_config_search_patterns_json(self, app):
        from app.pipeline.models import EventConfig

        async for session in _get_session(app):
            config = EventConfig(
                project_id="proj-1",
                name="DVT",
                description="Deep vein thrombosis",
                include_criteria="DVT confirmed",
                exclude_criteria="Suspected only",
                search_patterns={
                    "keywords": ["DVT", "embolism"],
                    "regex_patterns": [r"clot.*leg"],
                    "exclusion_patterns": [],
                },
                llm_provider="openai",
                llm_model="gpt-4o",
            )
            session.add(config)
            await session.commit()

            result = await session.get(EventConfig, config.id)
            assert result.search_patterns["keywords"] == ["DVT", "embolism"]
            assert len(result.search_patterns["regex_patterns"]) == 1


class TestPipelineRunModel:
    async def test_create_pipeline_run(self, app):
        from app.pipeline.models import EventConfig, PipelineRun, PipelineRunStatus

        async for session in _get_session(app):
            ec = EventConfig(
                project_id="proj-1",
                name="MI",
                description="MI",
                include_criteria="x",
                exclude_criteria="y",
                search_patterns={},
                llm_provider="ollama",
                llm_model="llama3",
            )
            session.add(ec)
            await session.commit()
            await session.refresh(ec)

            run = PipelineRun(
                project_id="proj-1",
                event_config_id=ec.id,
                run_type="sample",
                status=PipelineRunStatus.QUEUED,
                config_snapshot={"name": "MI"},
                sample_size=50,
                total_patients=50,
                created_by="user-1",
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)

            assert run.id is not None
            assert run.is_cancelled is False
            assert run.run_type == "sample"


class TestPatientTaskModel:
    async def test_create_patient_task(self, app):
        from app.pipeline.models import (
            EventConfig,
            PatientTask,
            PatientTaskStatus,
            PipelineRun,
            PipelineRunStatus,
        )

        async for session in _get_session(app):
            ec = EventConfig(
                project_id="proj-1",
                name="MI",
                description="MI",
                include_criteria="x",
                exclude_criteria="y",
                search_patterns={},
                llm_provider="ollama",
                llm_model="llama3",
            )
            session.add(ec)
            await session.commit()
            await session.refresh(ec)

            run = PipelineRun(
                project_id="proj-1",
                event_config_id=ec.id,
                run_type="full",
                status=PipelineRunStatus.QUEUED,
                config_snapshot={},
                total_patients=1,
                created_by="user-1",
            )
            session.add(run)
            await session.commit()
            await session.refresh(run)

            task = PatientTask(
                pipeline_run_id=run.id,
                patient_id="patient-1",
                status=PatientTaskStatus.QUEUED,
            )
            session.add(task)
            await session.commit()
            await session.refresh(task)

            assert task.id is not None
            assert task.notes_matched == 0
            assert task.finding_label is None


class TestEvidenceModel:
    async def test_create_evidence(self, app):
        from app.pipeline.models import Evidence

        ev = Evidence(
            patient_task_id=1,
            note_id="note-1",
            text="troponin elevated at 2.4 ng/mL",
            start_pos=120,
            end_pos=155,
            match_source="keyword",
            match_pattern="troponin",
        )
        assert ev.match_source == "keyword"
