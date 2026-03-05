"""Service layer for the agentic pipeline."""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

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
) -> EventConfig | None:
    config = await get_event_config(session, project_id, config_id)
    if not config:
        return None

    if config.is_committed:
        raise ValueError("Event configuration is already committed")

    config.is_committed = True
    config.updated_at = datetime.utcnow()
    session.add(config)
    await session.commit()
    await session.refresh(config)
    return config
