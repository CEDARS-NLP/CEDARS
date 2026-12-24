"""WebSocket endpoint for real-time pipeline run progress."""

import asyncio
import logging

from fastapi import WebSocket, WebSocketDisconnect

from app.common.database import async_session
from app.pipeline.models import PipelineRun, PipelineRunStatus
from app.pipeline.orchestrator import get_run_stats

logger = logging.getLogger(__name__)

TERMINAL_STATUSES = {
    PipelineRunStatus.COMPLETED,
    PipelineRunStatus.FAILED,
    PipelineRunStatus.CANCELLED,
}


async def pipeline_run_ws(websocket: WebSocket, project_id: str, run_id: str):
    """Stream pipeline run progress over WebSocket.

    Polls PatientTask aggregate counts every 1s and pushes updates.
    Closes when the run reaches a terminal state.
    """
    await websocket.accept()

    last_progress = -1

    try:
        while True:
            async with async_session() as session:
                run = await session.get(PipelineRun, run_id)

                if not run or run.project_id != project_id:
                    await websocket.send_json({"type": "error", "detail": "Run not found"})
                    break

                stats = await get_run_stats(session, run_id)

            progress = stats["progress_pct"]
            is_terminal = run.status in TERMINAL_STATUSES

            if progress != last_progress or is_terminal:
                last_progress = progress
                await websocket.send_json({
                    "type": "progress" if not is_terminal else run.status.value,
                    "run_id": run.id,
                    "status": run.status.value,
                    "progress_pct": progress,
                    "stats": stats,
                })

            if is_terminal:
                break

            await asyncio.sleep(1)
    except WebSocketDisconnect:
        pass
    finally:
        try:
            await websocket.close()
        except Exception:
            pass
