"""Data models for the agentic pipeline."""

import enum
from datetime import datetime
from typing import Optional

from sqlalchemy import BigInteger, Column, Index, Text
from sqlalchemy.dialects import sqlite
from sqlmodel import Field, SQLModel

# Use JSON type that works with both PostgreSQL and SQLite
JSON = sqlite.JSON


# ── Enums ────────────────────────────────────────────────────────


class PipelineRunStatus(str, enum.Enum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class PipelineRunType(str, enum.Enum):
    SAMPLE = "sample"
    FULL = "full"


class PatientTaskStatus(str, enum.Enum):
    QUEUED = "QUEUED"
    PROCESSING = "PROCESSING"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    SKIPPED = "SKIPPED"


# ── EventConfig ──────────────────────────────────────────────────


class EventConfig(SQLModel, table=True):
    __tablename__ = "event_configs"

    id: str = Field(
        default_factory=lambda: __import__("uuid").uuid4().hex,
        primary_key=True,
    )
    project_id: str = Field(index=True)

    # Event definition (natural language from clinician)
    name: str
    description: str = Field(sa_column=Column(Text))
    include_criteria: str = Field(sa_column=Column(Text))
    exclude_criteria: str = Field(sa_column=Column(Text))

    # LLM-generated search patterns
    search_patterns: dict = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )

    # LLM configuration
    llm_provider: str
    llm_model: str
    llm_api_base: Optional[str] = None

    # Calibration (set after eval on sample)
    confidence_threshold: Optional[float] = None
    is_committed: bool = Field(default=False)

    created_at: datetime = Field(default_factory=datetime.utcnow)
    updated_at: datetime = Field(default_factory=datetime.utcnow)


# ── PipelineRun ──────────────────────────────────────────────────


class PipelineRun(SQLModel, table=True):
    __tablename__ = "pipeline_runs"

    id: str = Field(
        default_factory=lambda: __import__("uuid").uuid4().hex,
        primary_key=True,
    )
    project_id: str = Field(index=True)
    event_config_id: str = Field(index=True)
    run_type: str  # "sample" or "full"
    status: PipelineRunStatus = Field(default=PipelineRunStatus.QUEUED)
    config_snapshot: dict = Field(
        default_factory=dict,
        sa_column=Column(JSON, nullable=False),
    )
    sample_size: Optional[int] = None
    total_patients: int = Field(default=0)
    is_cancelled: bool = Field(default=False)
    result_summary: Optional[dict] = Field(
        default=None,
        sa_column=Column(JSON),
    )
    error_message: Optional[str] = None
    created_by: str
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime = Field(default_factory=datetime.utcnow)


# ── PatientTask ──────────────────────────────────────────────────


class PatientTask(SQLModel, table=True):
    __tablename__ = "patient_tasks"
    __table_args__ = (
        Index("ix_patient_tasks_run_status", "pipeline_run_id", "status"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    pipeline_run_id: str = Field(index=True)
    patient_id: str = Field(index=True)
    status: PatientTaskStatus = Field(default=PatientTaskStatus.QUEUED)

    # Search results
    notes_searched: int = Field(default=0)
    notes_matched: int = Field(default=0)

    # Classification results
    finding_label: Optional[str] = None  # positive | negative | inconclusive | no_match
    finding_reasoning: Optional[str] = Field(
        default=None, sa_column=Column(Text)
    )
    finding_evidence: Optional[dict] = Field(
        default=None, sa_column=Column(JSON)
    )
    predicted_score: Optional[float] = None
    token_usage: Optional[dict] = Field(default=None, sa_column=Column(JSON))
    error_message: Optional[str] = Field(default=None, sa_column=Column(Text))

    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None


# ── Evidence ─────────────────────────────────────────────────────


class Evidence(SQLModel, table=True):
    __tablename__ = "evidences"

    id: str = Field(
        default_factory=lambda: __import__("uuid").uuid4().hex,
        primary_key=True,
    )
    patient_task_id: int = Field(sa_column=Column(BigInteger, index=True))
    note_id: str = Field(index=True)
    text: str = Field(sa_column=Column(Text))
    start_pos: int
    end_pos: int
    match_source: str  # "keyword", "regex", "exclusion_match"
    match_pattern: Optional[str] = None
