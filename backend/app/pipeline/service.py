"""Service layer for the agentic pipeline."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.annotations.models import Annotation, ReviewStatus
from app.pipeline.models import EventConfig


async def create_event_config(
    session: AsyncSession,
    project_id: str,
    *,
    name: str,
    description: str,
    include_criteria: str,
    exclude_criteria: str,
    search_patterns: dict,
    llm_provider: str,
    llm_model: str,
    llm_api_base: str | None = None,
) -> EventConfig:
    config = EventConfig(
        project_id=project_id,
        name=name,
        description=description,
        include_criteria=include_criteria,
        exclude_criteria=exclude_criteria,
        search_patterns=search_patterns,
        llm_provider=llm_provider,
        llm_model=llm_model,
        llm_api_base=llm_api_base,
    )
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config


async def list_event_configs(
    session: AsyncSession,
    project_id: str,
) -> list[EventConfig]:
    stmt = (
        select(EventConfig)
        .where(EventConfig.project_id == project_id)
        .order_by(EventConfig.created_at.desc())
    )
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def get_event_config(
    session: AsyncSession,
    project_id: str,
    config_id: str,
) -> EventConfig | None:
    stmt = select(EventConfig).where(
        EventConfig.id == config_id,
        EventConfig.project_id == project_id,
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def update_event_config(
    session: AsyncSession,
    project_id: str,
    config_id: str,
    **updates: object,
) -> EventConfig | None:
    config = await get_event_config(session, project_id, config_id)
    if not config:
        return None

    if config.is_committed:
        raise ValueError("Cannot update a committed event configuration")

    for key, value in updates.items():
        if value is not None and hasattr(config, key):
            setattr(config, key, value)

    config.updated_at = datetime.utcnow()
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config


async def delete_event_config(
    session: AsyncSession,
    project_id: str,
    config_id: str,
) -> bool:
    config = await get_event_config(session, project_id, config_id)
    if not config:
        return False

    if config.is_committed:
        raise ValueError("Cannot delete a committed event configuration")

    await session.delete(config)
    await session.commit()
    return True


async def commit_event_config(
    session: AsyncSession,
    project_id: str,
    config_id: str,
    *,
    confidence_threshold: float | None = None,
) -> EventConfig | None:
    config = await get_event_config(session, project_id, config_id)
    if not config:
        return None

    if config.is_committed:
        raise ValueError("Event configuration is already committed")

    if confidence_threshold is not None:
        config.confidence_threshold = confidence_threshold
    config.is_committed = True
    config.updated_at = datetime.utcnow()
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config


async def compute_run_metrics(
    session: AsyncSession,
    run_id: str,
) -> dict:
    """Compute classification metrics for a pipeline run by comparing
    predicted_label vs reviewer_label on reviewed annotations.

    Returns precision, recall, F1, confusion matrix, and a suggested
    confidence threshold based on score distribution.
    """
    stmt = select(Annotation).where(
        Annotation.pipeline_run_id == run_id,
        Annotation.review_status.in_([
            ReviewStatus.CONFIRMED,
            ReviewStatus.REJECTED,
        ]),
    )
    reviewed = list((await session.execute(stmt)).scalars().all())

    if not reviewed:
        return {
            "total_reviewed": 0,
            "tp": 0, "fp": 0, "fn": 0, "tn": 0,
            "precision": None, "recall": None, "f1": None,
            "suggested_threshold": None,
            "score_distribution": [],
        }

    tp = fp = fn = tn = 0
    scores: list[dict] = []

    for ann in reviewed:
        predicted_positive = ann.predicted_label == "positive"
        reviewer_positive = ann.reviewer_label == "positive"

        if predicted_positive and reviewer_positive:
            tp += 1
        elif predicted_positive and not reviewer_positive:
            fp += 1
        elif not predicted_positive and reviewer_positive:
            fn += 1
        else:
            tn += 1

        if ann.predicted_score is not None:
            scores.append({
                "score": ann.predicted_score,
                "predicted": ann.predicted_label,
                "actual": ann.reviewer_label,
            })

    precision = tp / (tp + fp) if (tp + fp) > 0 else None
    recall = tp / (tp + fn) if (tp + fn) > 0 else None
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision and recall and (precision + recall) > 0
        else None
    )

    # Suggest threshold: find the score that maximizes F1 on reviewed data
    suggested_threshold = _suggest_threshold(scores)

    return {
        "total_reviewed": len(reviewed),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4) if precision is not None else None,
        "recall": round(recall, 4) if recall is not None else None,
        "f1": round(f1, 4) if f1 is not None else None,
        "suggested_threshold": suggested_threshold,
        "score_distribution": sorted(scores, key=lambda s: s["score"]),
    }


def _suggest_threshold(scores: list[dict]) -> float | None:
    """Find score threshold that maximizes F1 on reviewed data."""
    if not scores:
        return None

    best_f1 = -1.0
    best_threshold = None
    thresholds = sorted({s["score"] for s in scores})

    for t in thresholds:
        tp = sum(1 for s in scores if s["score"] >= t and s["actual"] == "positive")
        fp = sum(1 for s in scores if s["score"] >= t and s["actual"] != "positive")
        fn = sum(1 for s in scores if s["score"] < t and s["actual"] == "positive")

        prec = tp / (tp + fp) if (tp + fp) > 0 else 0
        rec = tp / (tp + fn) if (tp + fn) > 0 else 0
        f1 = 2 * prec * rec / (prec + rec) if (prec + rec) > 0 else 0

        if f1 > best_f1:
            best_f1 = f1
            best_threshold = round(t, 4)

    return best_threshold
