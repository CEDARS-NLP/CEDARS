"""API routes for the agentic pipeline."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.common.database import get_session
from app.dependencies import require_project_role
from app.pipeline.schemas import (
    CreateEventConfigRequest,
    EventConfigResponse,
    PatientTaskResponse,
    PipelineRunResponse,
    RunSampleRequest,
    RunStatsResponse,
    UpdateEventConfigRequest,
)
from app.pipeline.service import (
    commit_event_config,
    create_event_config,
    delete_event_config,
    get_event_config,
    list_event_configs,
    update_event_config,
)

router = APIRouter(
    prefix="/api/v1/projects/{project_id}/pipeline",
    tags=["pipeline"],
)


# ── EventConfig CRUD ─────────────────────────────────────────────


@router.post(
    "/events",
    response_model=EventConfigResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_event_config_endpoint(
    project_id: str,
    body: CreateEventConfigRequest,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    config = await create_event_config(
        session,
        project_id,
        name=body.name,
        description=body.description,
        include_criteria=body.include_criteria,
        exclude_criteria=body.exclude_criteria,
        search_patterns=body.search_patterns,
        llm_provider=body.llm_provider,
        llm_model=body.llm_model,
        llm_api_base=body.llm_api_base,
    )
    return config


@router.get("/events", response_model=list[EventConfigResponse])
async def list_event_configs_endpoint(
    project_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    return await list_event_configs(session, project_id)


@router.get("/events/{event_id}", response_model=EventConfigResponse)
async def get_event_config_endpoint(
    project_id: str,
    event_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    config = await get_event_config(session, project_id, event_id)
    if not config:
        raise HTTPException(status_code=404, detail="Event configuration not found")
    return config


@router.put("/events/{event_id}", response_model=EventConfigResponse)
async def update_event_config_endpoint(
    project_id: str,
    event_id: str,
    body: UpdateEventConfigRequest,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    try:
        config = await update_event_config(
            session,
            project_id,
            event_id,
            **body.model_dump(exclude_unset=True),
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not config:
        raise HTTPException(status_code=404, detail="Event configuration not found")
    return config


@router.delete("/events/{event_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_event_config_endpoint(
    project_id: str,
    event_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    try:
        deleted = await delete_event_config(session, project_id, event_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not deleted:
        raise HTTPException(status_code=404, detail="Event configuration not found")


@router.post("/events/{event_id}/commit", response_model=EventConfigResponse)
async def commit_event_config_endpoint(
    project_id: str,
    event_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    try:
        config = await commit_event_config(session, project_id, event_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    if not config:
        raise HTTPException(status_code=404, detail="Event configuration not found")
    return config


@router.post("/events/{event_id}/generate-patterns", response_model=EventConfigResponse)
async def generate_patterns_endpoint(
    project_id: str,
    event_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    from app.pipeline.pattern_generator import generate_search_patterns

    config = await get_event_config(session, project_id, event_id)
    if not config:
        raise HTTPException(status_code=404, detail="Event configuration not found")
    if config.is_committed:
        raise HTTPException(status_code=400, detail="Cannot regenerate patterns for a committed configuration")

    try:
        patterns = await generate_search_patterns(
            event_name=config.name,
            description=config.description,
            include_criteria=config.include_criteria,
            exclude_criteria=config.exclude_criteria,
            llm_provider=config.llm_provider,
            llm_model=config.llm_model,
            llm_api_base=config.llm_api_base,
        )
    except ValueError as e:
        raise HTTPException(status_code=422, detail=str(e))

    updated = await update_event_config(
        session, project_id, event_id, search_patterns=patterns
    )
    return updated


# ── Pipeline Runs ────────────────────────────────────────────────


@router.post("/events/{event_id}/run-sample", response_model=PipelineRunResponse)
async def run_sample_endpoint(
    project_id: str,
    event_id: str,
    body: RunSampleRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_project_role("admin")),
):
    from app.pipeline.orchestrator import dispatch_sample_run

    try:
        run = await dispatch_sample_run(
            session, project_id, event_id, current_user.id, body.sample_size,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    # Execute synchronously (ARQ fallback) as a background task
    await _start_pipeline_execution(session, run.id)
    return run


@router.post("/events/{event_id}/run-full", response_model=PipelineRunResponse)
async def run_full_endpoint(
    project_id: str,
    event_id: str,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_project_role("admin")),
):
    from app.pipeline.orchestrator import dispatch_full_run

    try:
        run = await dispatch_full_run(
            session, project_id, event_id, current_user.id,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    await _start_pipeline_execution(session, run.id)
    return run


@router.get("/runs", response_model=list[PipelineRunResponse])
async def list_runs_endpoint(
    project_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    from app.pipeline.orchestrator import list_runs

    return await list_runs(session, project_id)


@router.get("/runs/{run_id}", response_model=PipelineRunResponse)
async def get_run_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    from app.pipeline.orchestrator import get_run

    run = await get_run(session, project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Pipeline run not found")
    return run


@router.get("/runs/{run_id}/stats", response_model=RunStatsResponse)
async def get_run_stats_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    from app.pipeline.orchestrator import get_run, get_run_stats

    run = await get_run(session, project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Pipeline run not found")
    return await get_run_stats(session, run_id)


@router.get("/runs/{run_id}/tasks", response_model=list[PatientTaskResponse])
async def list_tasks_endpoint(
    project_id: str,
    run_id: str,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    from app.pipeline.orchestrator import list_tasks

    return await list_tasks(session, run_id, status_filter=status, limit=limit, offset=offset)


@router.post("/runs/{run_id}/cancel", response_model=PipelineRunResponse)
async def cancel_run_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    from app.pipeline.orchestrator import cancel_run

    run = await cancel_run(session, project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Pipeline run not found")
    return run


@router.post("/runs/{run_id}/retry-failed")
async def retry_failed_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin")),
):
    from app.pipeline.orchestrator import retry_failed_tasks

    try:
        result = await retry_failed_tasks(session, project_id, run_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    # Re-start execution if tasks were retried
    if result["retried_count"] > 0:
        await _start_pipeline_execution(session, run_id)
    return result


async def _start_pipeline_execution(session: AsyncSession, run_id: str) -> None:
    """Start pipeline execution — tries ARQ, falls back to sync background task."""
    import asyncio
    import logging

    logger = logging.getLogger(__name__)

    use_sync = True
    try:
        from arq import create_pool
        from app.worker import parse_redis_settings

        redis = await create_pool(parse_redis_settings())
        worker_keys = await redis.keys("arq:worker:*")
        if worker_keys:
            await redis.enqueue_job("run_pipeline_job", run_id)
            use_sync = False
        else:
            logger.warning("No ARQ workers found, running pipeline synchronously")
        await redis.aclose()
    except Exception:
        logger.warning("ARQ unavailable, running pipeline synchronously")

    if use_sync:
        from sqlalchemy.ext.asyncio import async_sessionmaker
        from sqlalchemy.ext.asyncio import AsyncSession as _AsyncSession
        from app.jobs.pipeline import execute_pipeline_run

        factory = async_sessionmaker(
            session.bind, class_=_AsyncSession, expire_on_commit=False
        )

        def _on_done(t: asyncio.Task) -> None:
            if not t.cancelled() and t.exception():
                logger.exception("Background pipeline task failed", exc_info=t.exception())

        task = asyncio.create_task(execute_pipeline_run(run_id, session_factory=factory))
        task.add_done_callback(_on_done)
