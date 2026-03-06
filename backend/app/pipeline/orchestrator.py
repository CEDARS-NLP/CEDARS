"""Pipeline run orchestration — dispatch, cancel, retry, stats."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.connectors.models import Note, Patient
from app.pipeline.models import (
    EventConfig,
    PatientTask,
    PatientTaskStatus,
    PipelineRun,
    PipelineRunStatus,
)

logger = logging.getLogger(__name__)


async def dispatch_sample_run(
    session: AsyncSession,
    project_id: str,
    event_config_id: str,
    user_id: str,
    sample_size: int,
) -> PipelineRun:
    """Create a sample pipeline run with a random subset of patients."""
    config = await session.get(EventConfig, event_config_id)
    if not config or config.project_id != project_id:
        raise ValueError("Event configuration not found")

    # Get random sample of patients
    stmt = (
        select(Patient.id)
        .where(
            Patient.project_id == project_id,
            Patient.deleted_at.is_(None),
        )
        .order_by(func.random())
        .limit(sample_size)
    )
    patient_ids = list((await session.execute(stmt)).scalars().all())

    if not patient_ids:
        raise ValueError("No patients found in project")

    run = PipelineRun(
        project_id=project_id,
        event_config_id=event_config_id,
        run_type="sample",
        status=PipelineRunStatus.QUEUED,
        config_snapshot=_config_snapshot(config),
        sample_size=sample_size,
        total_patients=len(patient_ids),
        created_by=user_id,
    )
    session.add(run)
    await session.flush()

    for pid in patient_ids:
        session.add(PatientTask(pipeline_run_id=run.id, patient_id=pid))

    await session.commit()
    await session.refresh(run)
    return run


async def dispatch_full_run(
    session: AsyncSession,
    project_id: str,
    event_config_id: str,
    user_id: str,
) -> PipelineRun:
    """Create a full pipeline run for all patients. Requires committed config."""
    config = await session.get(EventConfig, event_config_id)
    if not config or config.project_id != project_id:
        raise ValueError("Event configuration not found")
    if not config.is_committed:
        raise ValueError("Event configuration must be committed before a full run")

    # All patients in project
    stmt = select(Patient.id).where(
        Patient.project_id == project_id,
        Patient.deleted_at.is_(None),
    )
    patient_ids = list((await session.execute(stmt)).scalars().all())

    if not patient_ids:
        raise ValueError("No patients found in project")

    run = PipelineRun(
        project_id=project_id,
        event_config_id=event_config_id,
        run_type="full",
        status=PipelineRunStatus.QUEUED,
        config_snapshot=_config_snapshot(config),
        total_patients=len(patient_ids),
        created_by=user_id,
    )
    session.add(run)
    await session.flush()

    for pid in patient_ids:
        session.add(PatientTask(pipeline_run_id=run.id, patient_id=pid))

    await session.commit()
    await session.refresh(run)
    return run


async def cancel_run(
    session: AsyncSession,
    project_id: str,
    run_id: str,
) -> PipelineRun | None:
    """Cancel a pipeline run."""
    run = await _get_run(session, project_id, run_id)
    if not run:
        return None

    run.is_cancelled = True
    if run.status in (PipelineRunStatus.QUEUED, PipelineRunStatus.RUNNING):
        run.status = PipelineRunStatus.CANCELLED
        run.completed_at = datetime.now(UTC)
    session.add(run)
    await session.commit()
    await session.refresh(run)
    return run


async def retry_failed_tasks(
    session: AsyncSession,
    project_id: str,
    run_id: str,
) -> dict:
    """Re-queue failed PatientTasks for retry."""
    run = await _get_run(session, project_id, run_id)
    if not run:
        raise ValueError("Pipeline run not found")

    stmt = select(PatientTask).where(
        PatientTask.pipeline_run_id == run_id,
        PatientTask.status == PatientTaskStatus.FAILED,
    )
    failed_tasks = list((await session.execute(stmt)).scalars().all())

    for task in failed_tasks:
        task.status = PatientTaskStatus.QUEUED
        task.error_message = None
        task.started_at = None
        task.completed_at = None

    # Reset run status so it can be picked up again
    if failed_tasks:
        run.is_cancelled = False
        run.status = PipelineRunStatus.QUEUED
        run.completed_at = None
        session.add(run)

    await session.commit()
    return {"retried_count": len(failed_tasks)}


async def get_run(
    session: AsyncSession,
    project_id: str,
    run_id: str,
) -> PipelineRun | None:
    return await _get_run(session, project_id, run_id)


async def list_runs(
    session: AsyncSession,
    project_id: str,
) -> list[PipelineRun]:
    stmt = (
        select(PipelineRun)
        .where(PipelineRun.project_id == project_id)
        .order_by(PipelineRun.created_at.desc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def get_run_stats(
    session: AsyncSession,
    run_id: str,
) -> dict:
    """Get aggregate stats for a pipeline run by PatientTask status."""
    stmt = (
        select(PatientTask.status, func.count())
        .where(PatientTask.pipeline_run_id == run_id)
        .group_by(PatientTask.status)
    )
    rows = (await session.execute(stmt)).all()
    counts = {s.value.lower(): c for s, c in rows}
    total = sum(counts.values())
    completed = counts.get("completed", 0)
    return {
        "total": total,
        "queued": counts.get("queued", 0),
        "processing": counts.get("processing", 0),
        "completed": completed,
        "failed": counts.get("failed", 0),
        "skipped": counts.get("skipped", 0),
        "progress_pct": int((completed / total) * 100) if total > 0 else 0,
    }


async def list_tasks(
    session: AsyncSession,
    run_id: str,
    status_filter: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[PatientTask]:
    stmt = select(PatientTask).where(PatientTask.pipeline_run_id == run_id)
    if status_filter:
        stmt = stmt.where(PatientTask.status == status_filter)
    stmt = stmt.order_by(PatientTask.id).offset(offset).limit(limit)
    return list((await session.execute(stmt)).scalars().all())


async def get_task(
    session: AsyncSession,
    run_id: str,
    task_id: int,
) -> PatientTask | None:
    """Get a single PatientTask by ID, scoped to a run."""
    stmt = select(PatientTask).where(
        PatientTask.id == task_id,
        PatientTask.pipeline_run_id == run_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def retry_stalled_tasks(
    session: AsyncSession,
    project_id: str,
    run_id: str,
    *,
    stalled_minutes: int = 10,
) -> dict:
    """Re-queue tasks stuck in 'processing' for longer than stalled_minutes."""
    run = await _get_run(session, project_id, run_id)
    if not run:
        raise ValueError("Pipeline run not found")

    cutoff = datetime.now(UTC) - timedelta(minutes=stalled_minutes)
    stmt = select(PatientTask).where(
        PatientTask.pipeline_run_id == run_id,
        PatientTask.status == PatientTaskStatus.PROCESSING,
        PatientTask.started_at < cutoff,
    )
    stalled = list((await session.execute(stmt)).scalars().all())

    for task in stalled:
        task.status = PatientTaskStatus.QUEUED
        task.error_message = f"Stalled: was processing for >{stalled_minutes}min"
        task.started_at = None
        task.completed_at = None

    if stalled:
        run.status = PipelineRunStatus.QUEUED
        run.completed_at = None
        session.add(run)

    await session.commit()
    return {"retried_count": len(stalled)}


def _config_snapshot(config: EventConfig) -> dict:
    """Freeze event config as a JSON-serializable dict."""
    return {
        "name": config.name,
        "description": config.description,
        "include_criteria": config.include_criteria,
        "exclude_criteria": config.exclude_criteria,
        "search_patterns": config.search_patterns,
        "llm_provider": config.llm_provider,
        "llm_model": config.llm_model,
        "llm_api_base": config.llm_api_base,
        "confidence_threshold": config.confidence_threshold,
    }


async def _get_run(
    session: AsyncSession, project_id: str, run_id: str
) -> PipelineRun | None:
    stmt = select(PipelineRun).where(
        PipelineRun.id == run_id,
        PipelineRun.project_id == project_id,
    )
    return (await session.execute(stmt)).scalar_one_or_none()
