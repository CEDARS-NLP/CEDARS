"""Annotation models for clinical event adjudication."""

import enum
from datetime import UTC, datetime
from uuid import uuid4

from sqlalchemy import Column, DateTime, Text
from sqlmodel import Field, SQLModel


class ReviewStatus(str, enum.Enum):
    """Review status for an annotation."""

    # New pipeline statuses
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    SKIPPED = "skipped"

    # Legacy statuses (kept for backward compat with existing data)
    UNREVIEWED = "unreviewed"
    REVIEWED = "reviewed"


class Annotation(SQLModel, table=True):
    """A clinical annotation linking a prediction result to a patient.

    In the new pipeline: patient-level findings from the agentic pipeline.
    Legacy: sentence-level predictions from separate NLP + LLM runs.
    """

    __tablename__ = "annotations"

    id: str = Field(default_factory=lambda: str(uuid4()), primary_key=True)
    project_id: str = Field(foreign_key="projects.id", index=True)
    patient_id: str = Field(foreign_key="patients.id", index=True)

    # Pipeline linkage (new)
    pipeline_run_id: str | None = Field(default=None, index=True)
    patient_task_id: int | None = Field(default=None)

    # Legacy sentence linkage (kept for backward compat)
    note_id: str | None = Field(default=None, foreign_key="notes.id", index=True)
    sentence_id: str | None = Field(default=None, foreign_key="sentences.id")
    sentence_text: str | None = Field(default=None, sa_column=Column(Text))
    matched_tokens: str = Field(default="")  # comma-separated
    is_negated: bool = Field(default=False)

    # Prediction result
    predicted_score: float | None = Field(default=None)
    predicted_label: str | None = Field(default=None)  # "positive"/"negative"/"inconclusive" or legacy "0"/"1"
    predicted_reasoning: str | None = Field(default=None, sa_column=Column(Text))
    predictor_model: str = Field(default="")

    # Legacy reasoning field (kept for backward compat)
    reasoning: str = Field(sa_column=Column(Text, nullable=False, server_default=""))

    # Human review
    review_status: ReviewStatus = Field(default=ReviewStatus.PENDING)
    reviewer_label: str | None = Field(default=None)
    reviewer_notes: str | None = Field(default=None, sa_column=Column(Text))
    reviewed_by: str | None = Field(default=None, foreign_key="users.id")
    reviewed_at: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )

    # Event tracking
    event_date: datetime | None = Field(
        default=None,
        sa_column=Column(DateTime(timezone=True), nullable=True),
    )

    created_at: datetime = Field(
        default_factory=lambda: datetime.now(UTC),
        sa_column=Column(DateTime(timezone=True), nullable=False),
    )
