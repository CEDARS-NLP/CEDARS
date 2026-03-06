"""Pipeline job executor — processes PatientTasks for a pipeline run.

Called by ARQ worker or inline (sync fallback). For each patient:
1. Load notes
2. Run deterministic search → Evidence records
3. If matches found: classify via LLM → finding
4. Create Annotation with result
5. Update PatientTask status
"""

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.config import settings

logger = logging.getLogger(__name__)


def _make_session_factory() -> async_sessionmaker[AsyncSession]:
    engine = create_async_engine(settings.database_url, echo=False)
    return async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


async def execute_pipeline_run(
    pipeline_run_id: str,
    session_factory: async_sessionmaker[AsyncSession] | None = None,
) -> dict:
    """Process all queued PatientTasks for a pipeline run."""
    from app.annotations.models import Annotation, ReviewStatus
    from app.connectors.models import Note
    from app.pipeline.classifier import classify_patient_notes
    from app.pipeline.models import (
        Evidence,
        PatientTask,
        PatientTaskStatus,
        PipelineRun,
        PipelineRunStatus,
    )
    from app.pipeline.search import search_patient_notes

    if session_factory is None:
        session_factory = _make_session_factory()

    async with session_factory() as session:
        run = await session.get(PipelineRun, pipeline_run_id)
        if not run:
            logger.error("PipelineRun %s not found", pipeline_run_id)
            return {"error": "Run not found"}

        run.status = PipelineRunStatus.RUNNING
        run.started_at = datetime.utcnow()
        session.add(run)
        await session.commit()

    stats = {"processed": 0, "matched": 0, "errors": 0}

    try:
        while True:
            async with session_factory() as session:
                # Check cancellation
                run = await session.get(PipelineRun, pipeline_run_id)
                if not run or run.is_cancelled:
                    break

                # Claim next queued task
                stmt = (
                    select(PatientTask)
                    .where(
                        PatientTask.pipeline_run_id == pipeline_run_id,
                        PatientTask.status == PatientTaskStatus.QUEUED,
                    )
                    .order_by(PatientTask.id)
                    .limit(1)
                )
                task = (await session.execute(stmt)).scalar_one_or_none()
                if not task:
                    break  # No more tasks

                task.status = PatientTaskStatus.PROCESSING
                task.started_at = datetime.utcnow()
                session.add(task)
                await session.commit()

            # Process the patient in its own session
            try:
                await _process_patient_task(
                    session_factory, run, task.id, stats
                )
            except Exception as e:
                logger.exception("Failed processing patient task %s", task.id)
                async with session_factory() as session:
                    task = await session.get(PatientTask, task.id)
                    if task:
                        task.status = PatientTaskStatus.FAILED
                        task.error_message = str(e)[:1000]
                        task.completed_at = datetime.utcnow()
                        session.add(task)
                        await session.commit()
                stats["errors"] += 1

        # Finalize run as completed
        async with session_factory() as session:
            run = await session.get(PipelineRun, pipeline_run_id)
            if run and run.status == PipelineRunStatus.RUNNING:
                run.status = PipelineRunStatus.COMPLETED
                run.completed_at = datetime.utcnow()
                run.result_summary = stats
                session.add(run)
                await session.commit()
    except Exception as e:
        # Mark run as FAILED on any unhandled error
        logger.exception("Pipeline run %s failed", pipeline_run_id)
        try:
            async with session_factory() as session:
                run = await session.get(PipelineRun, pipeline_run_id)
                if run:
                    run.status = PipelineRunStatus.FAILED
                    run.error_message = str(e)[:1000]
                    run.completed_at = datetime.utcnow()
                    session.add(run)
                    await session.commit()
        except Exception:
            logger.exception("Failed to mark pipeline run %s as FAILED", pipeline_run_id)
        raise

    return stats


async def _process_patient_task(
    session_factory: async_sessionmaker[AsyncSession],
    run: "PipelineRun",
    task_id: int,
    stats: dict,
) -> None:
    """Process a single patient: search notes, classify matches, create annotation."""
    # Import all models referenced by Annotation FKs so SQLAlchemy can resolve them
    from app.auth.models import User  # noqa: F401 — annotations.reviewed_by → users.id
    from app.projects.models import Project  # noqa: F401 — annotations.project_id → projects.id
    from app.connectors.models import Note, Patient  # noqa: F401 — annotations.patient_id/note_id
    from app.nlp.models import Sentence  # noqa: F401 — annotations.sentence_id → sentences.id
    from app.annotations.models import Annotation, ReviewStatus
    from app.pipeline.classifier import classify_patient_notes
    from app.pipeline.models import Evidence, PatientTask, PatientTaskStatus
    from app.pipeline.search import search_patient_notes

    config = run.config_snapshot

    async with session_factory() as session:
        task = await session.get(PatientTask, task_id)
        if not task:
            return

        # Load patient notes
        stmt = (
            select(Note)
            .where(
                Note.patient_id == task.patient_id,
                Note.project_id == run.project_id,
                Note.deleted_at.is_(None),
            )
            .order_by(Note.note_date)
        )
        notes = list((await session.execute(stmt)).scalars().all())

        task.notes_searched = len(notes)

        if not notes:
            task.status = PatientTaskStatus.SKIPPED
            task.finding_label = "no_match"
            task.finding_reasoning = "Patient has no notes."
            task.completed_at = datetime.utcnow()
            session.add(task)
            await session.commit()
            stats["processed"] += 1
            return

        # Run deterministic search
        search_patterns = config.get("search_patterns", {})
        kw = search_patterns.get("keywords", [])
        rp = search_patterns.get("regex_patterns", [])
        ep = search_patterns.get("exclusion_patterns", [])
        logger.info(
            "Patient %s: %d notes, %d keywords, %d regex, %d exclusion patterns",
            task.patient_id, len(notes), len(kw), len(rp), len(ep),
        )
        matches = search_patient_notes(
            notes,
            keywords=kw,
            regex_patterns=rp,
            exclusion_patterns=ep,
        )

        task.notes_matched = len({m.note_id for m in matches})
        logger.info(
            "Patient %s: %d matches across %d notes",
            task.patient_id, len(matches), task.notes_matched,
        )

        if not matches:
            task.status = PatientTaskStatus.COMPLETED
            task.finding_label = "no_match"
            task.finding_reasoning = "No search pattern matches found in notes."
            task.completed_at = datetime.utcnow()
            session.add(task)
            await session.commit()

            # Create no-match annotation
            annotation = Annotation(
                project_id=run.project_id,
                patient_id=task.patient_id,
                pipeline_run_id=run.id,
                patient_task_id=task.id,
                predicted_label="no_match",
                predicted_reasoning="No search pattern matches found in notes.",
                review_status=ReviewStatus.PENDING,
            )
            session.add(annotation)
            await session.commit()
            stats["processed"] += 1
            return

        # Save evidence records
        for m in matches:
            session.add(Evidence(
                patient_task_id=task.id,
                note_id=m.note_id,
                text=m.text,
                start_pos=m.start_pos,
                end_pos=m.end_pos,
                match_source=m.match_source,
                match_pattern=m.match_pattern,
            ))
        await session.flush()

        # Group excerpts by note for LLM classification
        note_map: dict[str, Note] = {n.id: n for n in notes}
        excerpts_by_note: dict[str, list[str]] = {}
        for m in matches:
            excerpts_by_note.setdefault(m.note_id, []).append(m.text)

        notes_with_excerpts = [
            (note_map[nid].text, excerpts)
            for nid, excerpts in excerpts_by_note.items()
            if nid in note_map
        ]

        # Classify
        classification = await classify_patient_notes(
            notes_with_excerpts=notes_with_excerpts,
            event_name=config.get("name", ""),
            event_description=config.get("description", ""),
            include_criteria=config.get("include_criteria", ""),
            exclude_criteria=config.get("exclude_criteria", ""),
            llm_provider=config.get("llm_provider", "ollama"),
            llm_model=config.get("llm_model", "llama3"),
            llm_api_base=config.get("llm_api_base"),
        )

        # Update task with results
        task.finding_label = classification.label
        task.finding_reasoning = classification.reasoning
        task.predicted_score = classification.score
        task.token_usage = classification.total_token_usage
        task.status = PatientTaskStatus.COMPLETED
        task.completed_at = datetime.utcnow()
        session.add(task)

        # Create annotation
        annotation = Annotation(
            project_id=run.project_id,
            patient_id=task.patient_id,
            pipeline_run_id=run.id,
            patient_task_id=task.id,
            predicted_score=classification.score,
            predicted_label=classification.label,
            predicted_reasoning=classification.reasoning,
            predictor_model=config.get("llm_model", ""),
            review_status=ReviewStatus.PENDING,
        )
        session.add(annotation)
        await session.commit()

        stats["processed"] += 1
        stats["matched"] += 1
