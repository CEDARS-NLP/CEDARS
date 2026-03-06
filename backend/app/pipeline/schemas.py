"""Request/response schemas for the agentic pipeline."""

from datetime import datetime

from pydantic import BaseModel


# ── EventConfig ──────────────────────────────────────────────────


class CreateEventConfigRequest(BaseModel):
    name: str
    description: str
    include_criteria: str
    exclude_criteria: str
    search_patterns: dict = {}
    llm_provider: str
    llm_model: str
    llm_api_base: str | None = None


class UpdateEventConfigRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    include_criteria: str | None = None
    exclude_criteria: str | None = None
    search_patterns: dict | None = None
    llm_provider: str | None = None
    llm_model: str | None = None
    llm_api_base: str | None = None
    confidence_threshold: float | None = None


class EventConfigResponse(BaseModel):
    id: str
    project_id: str
    name: str
    description: str
    include_criteria: str
    exclude_criteria: str
    search_patterns: dict
    llm_provider: str
    llm_model: str
    llm_api_base: str | None = None
    confidence_threshold: float | None = None
    is_committed: bool
    created_at: datetime
    updated_at: datetime


# ── PipelineRun ──────────────────────────────────────────────────


class PipelineRunResponse(BaseModel):
    id: str
    project_id: str
    event_config_id: str
    run_type: str
    status: str
    config_snapshot: dict
    sample_size: int | None = None
    total_patients: int
    is_cancelled: bool
    result_summary: dict | None = None
    error_message: str | None = None
    created_by: str
    started_at: datetime | None = None
    completed_at: datetime | None = None
    created_at: datetime


# ── PatientTask ──────────────────────────────────────────────────


class PatientTaskResponse(BaseModel):
    id: int
    pipeline_run_id: str
    patient_id: str
    status: str
    notes_searched: int
    notes_matched: int
    finding_label: str | None = None
    finding_reasoning: str | None = None
    predicted_score: float | None = None
    error_message: str | None = None
    started_at: datetime | None = None
    completed_at: datetime | None = None


class RunSampleRequest(BaseModel):
    sample_size: int = 50


class RunStatsResponse(BaseModel):
    total: int
    queued: int
    processing: int
    completed: int
    failed: int
    skipped: int
    progress_pct: int


class RunMetricsResponse(BaseModel):
    total_reviewed: int
    tp: int
    fp: int
    fn: int
    tn: int
    precision: float | None = None
    recall: float | None = None
    f1: float | None = None
    suggested_threshold: float | None = None
    score_distribution: list[dict] = []


class CommitEventConfigRequest(BaseModel):
    confidence_threshold: float | None = None


# ── Review ──────────────────────────────────────────────────────


class EvidenceDetail(BaseModel):
    note_id: str
    note_text_id: str | None = None
    note_date: str | None = None
    text: str
    start_pos: int
    end_pos: int
    match_source: str
    match_pattern: str | None = None
    full_note_text: str | None = None


class AnnotationForReview(BaseModel):
    id: str
    patient_id: str
    predicted_label: str | None = None
    predicted_score: float | None = None
    predicted_reasoning: str | None = None
    review_status: str


class ReviewProgress(BaseModel):
    total: int
    reviewed: int
    pending: int
    skipped: int


class ReviewNextResponse(BaseModel):
    annotation: AnnotationForReview
    evidence: list[EvidenceDetail]
    progress: ReviewProgress


class SubmitReviewRequest(BaseModel):
    action: str  # "confirm", "reject", "skip"
    reviewer_label: str | None = None  # optional override for reject


class SubmitReviewResponse(BaseModel):
    annotation_id: str
    review_status: str
    reviewer_label: str | None = None
