"""Service functions for annotation review in the agentic pipeline."""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.annotations.models import Annotation, ReviewStatus
from app.connectors.models import Note
from app.pipeline.models import Evidence


def _serialize_annotation(annotation: Annotation) -> dict:
    """Serialize an Annotation to a dict matching AnnotationForReview shape."""
    return {
        "id": annotation.id,
        "patient_id": annotation.patient_id,
        "predicted_label": annotation.predicted_label,
        "predicted_score": annotation.predicted_score,
        "predicted_reasoning": annotation.predicted_reasoning,
        "review_status": annotation.review_status.value
        if isinstance(annotation.review_status, ReviewStatus)
        else annotation.review_status,
    }


async def _fetch_evidence(session: AsyncSession, patient_task_id: int) -> list[dict]:
    """Fetch evidence records with joined note data for a patient task."""
    ev_result = await session.execute(
        select(Evidence, Note)
        .outerjoin(Note, Evidence.note_id == Note.id)
        .where(Evidence.patient_task_id == patient_task_id)
    )
    evidence_list: list[dict] = []
    for evidence, note in ev_result.all():
        evidence_list.append({
            "note_id": evidence.note_id,
            "note_text_id": note.text_id if note else None,
            "note_date": str(note.note_date) if note and note.note_date else None,
            "text": evidence.text,
            "start_pos": evidence.start_pos,
            "end_pos": evidence.end_pos,
            "match_source": evidence.match_source,
            "match_pattern": evidence.match_pattern,
            "full_note_text": note.text if note else None,
        })
    return evidence_list


async def get_review_progress(session: AsyncSession, run_id: str) -> dict:
    """Count annotations by review_status for a pipeline run.

    Returns dict with total, reviewed (CONFIRMED+REJECTED), pending, skipped.
    """
    result = await session.execute(
        select(Annotation.review_status, func.count())
        .where(Annotation.pipeline_run_id == run_id)
        .group_by(Annotation.review_status)
    )
    counts: dict[str, int] = {}
    for status_val, cnt in result.all():
        counts[status_val] = cnt

    confirmed = counts.get(ReviewStatus.CONFIRMED, 0) + counts.get(ReviewStatus.CONFIRMED.value, 0)
    rejected = counts.get(ReviewStatus.REJECTED, 0) + counts.get(ReviewStatus.REJECTED.value, 0)
    pending = counts.get(ReviewStatus.PENDING, 0) + counts.get(ReviewStatus.PENDING.value, 0)
    skipped = counts.get(ReviewStatus.SKIPPED, 0) + counts.get(ReviewStatus.SKIPPED.value, 0)

    total = confirmed + rejected + pending + skipped
    reviewed = confirmed + rejected

    return {
        "total": total,
        "reviewed": reviewed,
        "pending": pending,
        "skipped": skipped,
    }


async def list_annotations_for_review(session: AsyncSession, run_id: str) -> list[dict]:
    """Return all annotations for a pipeline run, ordered by patient_id."""
    result = await session.execute(
        select(Annotation)
        .where(Annotation.pipeline_run_id == run_id)
        .order_by(Annotation.patient_id, Annotation.created_at)
    )
    return [_serialize_annotation(a) for a in result.scalars().all()]


async def get_annotation_detail(session: AsyncSession, annotation_id: str) -> dict | None:
    """Get full detail for a single annotation including evidence and note text."""
    ann_result = await session.execute(
        select(Annotation).where(Annotation.id == annotation_id)
    )
    annotation = ann_result.scalar_one_or_none()
    if annotation is None:
        return None

    evidence_list: list[dict] = []
    if annotation.patient_task_id is not None:
        evidence_list = await _fetch_evidence(session, annotation.patient_task_id)

    return {
        "annotation": _serialize_annotation(annotation),
        "evidence": evidence_list,
    }


async def get_next_for_review(session: AsyncSession, run_id: str) -> dict | None:
    """Find the next PENDING annotation for a pipeline run.

    Ordered by created_at ascending. Returns dict matching
    ReviewNextResponse shape, or None if all reviewed.
    """
    ann_result = await session.execute(
        select(Annotation)
        .where(
            Annotation.pipeline_run_id == run_id,
            Annotation.review_status == ReviewStatus.PENDING,
        )
        .order_by(Annotation.created_at.asc())
        .limit(1)
    )
    annotation = ann_result.scalar_one_or_none()
    if annotation is None:
        return None

    evidence_list: list[dict] = []
    if annotation.patient_task_id is not None:
        evidence_list = await _fetch_evidence(session, annotation.patient_task_id)

    progress = await get_review_progress(session, run_id)

    return {
        "annotation": _serialize_annotation(annotation),
        "evidence": evidence_list,
        "progress": progress,
    }


_LABEL_OPPOSITES = {
    "positive": "negative",
    "negative": "positive",
}


async def submit_review(
    session: AsyncSession,
    annotation_id: str,
    action: str,
    reviewer_id: str,
    reviewer_label_override: str | None = None,
) -> dict | None:
    """Update an annotation based on reviewer action.

    Actions:
    - "confirm": sets CONFIRMED, reviewer_label = predicted_label
    - "reject": sets REJECTED, reviewer_label = override or opposite of predicted_label
    - "skip": sets SKIPPED

    Returns dict matching SubmitReviewResponse, or None if not found.
    """
    result = await session.execute(
        select(Annotation).where(Annotation.id == annotation_id)
    )
    annotation = result.scalar_one_or_none()
    if annotation is None:
        return None

    now = datetime.now(UTC)

    if action == "confirm":
        annotation.review_status = ReviewStatus.CONFIRMED
        annotation.reviewer_label = annotation.predicted_label
    elif action == "reject":
        annotation.review_status = ReviewStatus.REJECTED
        if reviewer_label_override:
            annotation.reviewer_label = reviewer_label_override
        else:
            predicted = annotation.predicted_label or ""
            annotation.reviewer_label = _LABEL_OPPOSITES.get(predicted, "negative")
    elif action == "skip":
        annotation.review_status = ReviewStatus.SKIPPED
    else:
        raise ValueError(f"Invalid review action: {action}")

    annotation.reviewed_by = reviewer_id
    annotation.reviewed_at = now

    session.add(annotation)
    await session.commit()

    return {
        "annotation_id": annotation.id,
        "review_status": annotation.review_status.value
        if isinstance(annotation.review_status, ReviewStatus)
        else annotation.review_status,
        "reviewer_label": annotation.reviewer_label,
    }
