# Evaluation Page Rework — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace the old 4-section Evaluation page with a pipeline-aware review page where clinicians confirm/reject patient-level predictions and see live metrics.

**Architecture:** Three new backend endpoints (next-for-review, submit-review, review-progress) added to the existing pipeline router. Three new frontend components (RunSelector, PatientReview, ReviewMetrics) replace the four old evaluation sections. No database changes — uses existing Annotation, Evidence, PatientTask, and Note models.

**Tech Stack:** FastAPI + SQLModel (backend), React + TypeScript + TanStack Query + shadcn/ui (frontend)

---

### Task 1: Backend — Review Service

**Files:**
- Create: `backend/app/pipeline/review_service.py`
- Modify: `backend/app/pipeline/schemas.py` (add response schemas)

**Step 1: Add response schemas to `backend/app/pipeline/schemas.py`**

Append these to the end of the file:

```python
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
    reviewer_label: str | None = None  # required for reject


class SubmitReviewResponse(BaseModel):
    annotation_id: str
    review_status: str
    reviewer_label: str | None = None
```

**Step 2: Create `backend/app/pipeline/review_service.py`**

```python
"""Review service for pipeline annotation review."""

import logging
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.annotations.models import Annotation, ReviewStatus
from app.connectors.models import Note
from app.pipeline.models import Evidence, PatientTask

logger = logging.getLogger(__name__)


async def get_review_progress(
    session: AsyncSession,
    run_id: str,
) -> dict:
    """Count annotations by review status for a pipeline run."""
    stmt = (
        select(Annotation.review_status, func.count())
        .where(Annotation.pipeline_run_id == run_id)
        .group_by(Annotation.review_status)
    )
    rows = (await session.execute(stmt)).all()
    counts = {row[0]: row[1] for row in rows}

    total = sum(counts.values())
    reviewed = counts.get(ReviewStatus.CONFIRMED, 0) + counts.get(ReviewStatus.REJECTED, 0)
    skipped = counts.get(ReviewStatus.SKIPPED, 0)
    pending = total - reviewed - skipped

    return {"total": total, "reviewed": reviewed, "pending": pending, "skipped": skipped}


async def get_next_for_review(
    session: AsyncSession,
    run_id: str,
) -> dict | None:
    """Get the next unreviewed annotation with evidence and note context."""
    # Find next PENDING annotation for this run
    ann_stmt = (
        select(Annotation)
        .where(
            Annotation.pipeline_run_id == run_id,
            Annotation.review_status == ReviewStatus.PENDING,
        )
        .order_by(Annotation.created_at)
        .limit(1)
    )
    annotation = (await session.execute(ann_stmt)).scalar_one_or_none()
    if not annotation:
        return None

    # Get evidence via patient_task_id
    evidence_rows = []
    if annotation.patient_task_id:
        ev_stmt = (
            select(Evidence)
            .where(Evidence.patient_task_id == annotation.patient_task_id)
            .order_by(Evidence.note_id, Evidence.start_pos)
        )
        evidences = list((await session.execute(ev_stmt)).scalars().all())

        # Load notes for evidence
        note_ids = list({e.note_id for e in evidences})
        if note_ids:
            notes_stmt = select(Note).where(Note.id.in_(note_ids))
            notes = {n.id: n for n in (await session.execute(notes_stmt)).scalars().all()}
        else:
            notes = {}

        for ev in evidences:
            note = notes.get(ev.note_id)
            evidence_rows.append({
                "note_id": ev.note_id,
                "note_text_id": note.text_id if note else None,
                "note_date": str(note.note_date) if note and note.note_date else None,
                "text": ev.text,
                "start_pos": ev.start_pos,
                "end_pos": ev.end_pos,
                "match_source": ev.match_source,
                "match_pattern": ev.match_pattern,
                "full_note_text": note.text if note else None,
            })

    progress = await get_review_progress(session, run_id)

    return {
        "annotation": {
            "id": annotation.id,
            "patient_id": annotation.patient_id,
            "predicted_label": annotation.predicted_label,
            "predicted_score": annotation.predicted_score,
            "predicted_reasoning": annotation.predicted_reasoning,
            "review_status": annotation.review_status.value if hasattr(annotation.review_status, 'value') else annotation.review_status,
        },
        "evidence": evidence_rows,
        "progress": progress,
    }


async def submit_review(
    session: AsyncSession,
    annotation_id: str,
    action: str,
    reviewer_id: str,
) -> Annotation | None:
    """Submit a review for an annotation."""
    annotation = await session.get(Annotation, annotation_id)
    if not annotation:
        return None

    if action == "confirm":
        annotation.review_status = ReviewStatus.CONFIRMED
        annotation.reviewer_label = annotation.predicted_label
    elif action == "reject":
        annotation.review_status = ReviewStatus.REJECTED
        # Flip the label
        if annotation.predicted_label == "positive":
            annotation.reviewer_label = "negative"
        else:
            annotation.reviewer_label = "positive"
    elif action == "skip":
        annotation.review_status = ReviewStatus.SKIPPED
    else:
        raise ValueError(f"Invalid action: {action}")

    annotation.reviewed_by = reviewer_id
    annotation.reviewed_at = datetime.utcnow()
    session.add(annotation)
    await session.commit()
    await session.refresh(annotation)
    return annotation
```

**Step 3: Commit**

```bash
git add backend/app/pipeline/review_service.py backend/app/pipeline/schemas.py
git commit -m "feat: add pipeline review service and schemas"
```

---

### Task 2: Backend — Review Router Endpoints

**Files:**
- Modify: `backend/app/pipeline/router.py` (add 3 endpoints)

**Step 1: Add review endpoints to `backend/app/pipeline/router.py`**

Add these after the existing `retry_stalled_endpoint`:

```python
@router.get("/runs/{run_id}/review/progress", response_model=ReviewProgress)
async def get_review_progress_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator", "viewer")),
):
    from app.pipeline.review_service import get_review_progress

    progress = await get_review_progress(session, run_id)
    return progress


@router.get("/runs/{run_id}/review/next", response_model=ReviewNextResponse | None)
async def get_next_for_review_endpoint(
    project_id: str,
    run_id: str,
    session: AsyncSession = Depends(get_session),
    _current_user: User = Depends(require_project_role("admin", "annotator")),
):
    from app.pipeline.review_service import get_next_for_review

    result = await get_next_for_review(session, run_id)
    return result


@router.post("/runs/{run_id}/review/{annotation_id}", response_model=SubmitReviewResponse)
async def submit_review_endpoint(
    project_id: str,
    run_id: str,
    annotation_id: str,
    body: SubmitReviewRequest,
    session: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_project_role("admin", "annotator")),
):
    from app.pipeline.review_service import submit_review

    annotation = await submit_review(session, annotation_id, body.action, current_user.id)
    if not annotation:
        raise HTTPException(status_code=404, detail="Annotation not found")

    return SubmitReviewResponse(
        annotation_id=annotation.id,
        review_status=annotation.review_status.value if hasattr(annotation.review_status, 'value') else annotation.review_status,
        reviewer_label=annotation.reviewer_label,
    )
```

Add the necessary imports at the top of the router file:

```python
from app.pipeline.schemas import (
    # ... existing imports ...
    ReviewProgress,
    ReviewNextResponse,
    SubmitReviewRequest,
    SubmitReviewResponse,
)
```

**Step 2: Commit**

```bash
git add backend/app/pipeline/router.py
git commit -m "feat: add review endpoints to pipeline router"
```

---

### Task 3: Backend — Tests for Review Endpoints

**Files:**
- Create: `backend/tests/test_pipeline_review_api.py`

**Step 1: Write test file**

```python
"""Tests for pipeline review endpoints."""

import asyncio
import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient


async def register_and_login(client: AsyncClient, email: str = "admin@example.com") -> None:
    await client.post("/api/v1/auth/register", json={"email": email, "name": "Admin", "password": "secret123"})
    await client.post("/api/v1/auth/login", json={"email": email, "password": "secret123"})


async def create_project(client: AsyncClient) -> str:
    resp = await client.post("/api/v1/projects", json={"name": "Review Test", "description": "test"})
    return resp.json()["id"]


async def ingest_test_data(client: AsyncClient, pid: str) -> None:
    create_resp = await client.post(
        f"/api/v1/projects/{pid}/data/sources",
        json={
            "name": "test.csv",
            "connector_type": "file_upload",
            "config": {
                "s3_key": "test.csv",
                "file_type": "csv",
                "column_mapping": {"patient_id": "patient_id", "text_id": "text_id", "text": "text", "note_date": "date"},
            },
        },
    )
    ds_id = create_resp.json()["id"]
    csv_data = (
        b"patient_id,text_id,text,date\n"
        b"P001,N001,Patient has acute DVT in lower extremity confirmed by ultrasound.,2026-01-10\n"
        b"P002,N002,No evidence of thrombosis. Patient is healthy.,2026-01-11\n"
        b"P003,N003,Pulmonary embolism diagnosed on CT angiography.,2026-01-12\n"
    )
    with patch("app.connectors.file_upload.download_file", return_value=csv_data):
        await client.post(f"/api/v1/projects/{pid}/data/sources/{ds_id}/ingest")


EVENT_CONFIG = {
    "name": "DVT/PE",
    "description": "Deep venous thrombosis or pulmonary embolism",
    "include_criteria": "Current or recent DVT/PE",
    "exclude_criteria": "Family history only",
    "search_patterns": {"keywords": ["DVT", "pulmonary embolism", "thrombosis"], "regex_patterns": [], "exclusion_patterns": []},
    "llm_provider": "ollama",
    "llm_model": "test-model",
    "llm_api_base": "http://localhost:11434",
}


def mock_llm_response(label="positive", confidence=0.9):
    def _make(*args, **kwargs):
        msg = MagicMock()
        msg.content = json.dumps({
            "event_detected": label == "positive",
            "confidence": confidence,
            "reasoning": f"Test reasoning for {label}",
        })
        choice = MagicMock()
        choice.message = msg
        usage = MagicMock()
        usage.prompt_tokens = 100
        usage.completion_tokens = 50
        usage.total_tokens = 150
        resp = MagicMock()
        resp.choices = [choice]
        resp.usage = usage
        return resp
    return _make


async def setup_completed_run(client: AsyncClient) -> tuple[str, str, str]:
    """Full setup: project + data + event config + completed sample run. Returns (pid, config_id, run_id)."""
    await register_and_login(client)
    pid = await create_project(client)
    await ingest_test_data(client, pid)

    # Create event config
    resp = await client.post(f"/api/v1/projects/{pid}/pipeline/events", json=EVENT_CONFIG)
    config_id = resp.json()["id"]

    # Run sample with mocked LLM
    with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
        mock_llm.side_effect = mock_llm_response()
        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/events/{config_id}/run-sample",
            json={"sample_size": 3},
        )
        run_id = resp.json()["id"]
        # Wait for background task
        await asyncio.sleep(1.0)

    return pid, config_id, run_id


class TestReviewProgress:
    async def test_get_progress(self, client):
        pid, _, run_id = await setup_completed_run(client)
        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/progress")
        assert resp.status_code == 200
        data = resp.json()
        assert "total" in data
        assert "reviewed" in data
        assert "pending" in data
        assert "skipped" in data
        assert data["pending"] == data["total"]  # nothing reviewed yet


class TestReviewNext:
    async def test_get_next(self, client):
        pid, _, run_id = await setup_completed_run(client)
        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        assert resp.status_code == 200
        data = resp.json()
        assert data is not None
        assert "annotation" in data
        assert "evidence" in data
        assert "progress" in data
        assert data["annotation"]["review_status"] == "PENDING"

    async def test_returns_null_when_all_reviewed(self, client):
        pid, _, run_id = await setup_completed_run(client)
        # Review all annotations
        while True:
            resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
            data = resp.json()
            if data is None:
                break
            ann_id = data["annotation"]["id"]
            await client.post(
                f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{ann_id}",
                json={"action": "confirm"},
            )
        # Now next should return null
        resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        assert resp.json() is None


class TestSubmitReview:
    async def test_confirm(self, client):
        pid, _, run_id = await setup_completed_run(client)
        next_resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        ann_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{ann_id}",
            json={"action": "confirm"},
        )
        assert resp.status_code == 200
        assert resp.json()["review_status"] == "CONFIRMED"

    async def test_reject(self, client):
        pid, _, run_id = await setup_completed_run(client)
        next_resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        ann_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{ann_id}",
            json={"action": "reject"},
        )
        assert resp.status_code == 200
        assert resp.json()["review_status"] == "REJECTED"

    async def test_skip(self, client):
        pid, _, run_id = await setup_completed_run(client)
        next_resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        ann_id = next_resp.json()["annotation"]["id"]

        resp = await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{ann_id}",
            json={"action": "skip"},
        )
        assert resp.status_code == 200
        assert resp.json()["review_status"] == "SKIPPED"

    async def test_metrics_update_after_review(self, client):
        pid, _, run_id = await setup_completed_run(client)
        # Review one annotation
        next_resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/next")
        ann_id = next_resp.json()["annotation"]["id"]
        await client.post(
            f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/review/{ann_id}",
            json={"action": "confirm"},
        )
        # Check metrics
        metrics_resp = await client.get(f"/api/v1/projects/{pid}/pipeline/runs/{run_id}/metrics")
        assert metrics_resp.status_code == 200
        assert metrics_resp.json()["total_reviewed"] >= 1
```

**Step 2: Run tests**

```bash
cd backend && uv run pytest tests/test_pipeline_review_api.py -v
```

**Step 3: Fix any failures, then commit**

```bash
git add backend/tests/test_pipeline_review_api.py
git commit -m "test: add pipeline review endpoint tests"
```

---

### Task 4: Frontend — TypeScript Types

**Files:**
- Modify: `frontend/src/projects/types.ts`

**Step 1: Add review types to `frontend/src/projects/types.ts`**

Append after the `RunMetrics` interface:

```typescript
// --- Pipeline Review types ---

export interface EvidenceDetail {
  note_id: string;
  note_text_id: string | null;
  note_date: string | null;
  text: string;
  start_pos: number;
  end_pos: number;
  match_source: string;
  match_pattern: string | null;
  full_note_text: string | null;
}

export interface AnnotationForReview {
  id: string;
  patient_id: string;
  predicted_label: string | null;
  predicted_score: number | null;
  predicted_reasoning: string | null;
  review_status: string;
}

export interface ReviewProgress {
  total: number;
  reviewed: number;
  pending: number;
  skipped: number;
}

export interface ReviewNextResponse {
  annotation: AnnotationForReview;
  evidence: EvidenceDetail[];
  progress: ReviewProgress;
}
```

**Step 2: Commit**

```bash
git add frontend/src/projects/types.ts
git commit -m "feat: add pipeline review TypeScript types"
```

---

### Task 5: Frontend — RunSelector Component

**Files:**
- Create: `frontend/src/projects/evaluation/RunSelector.tsx`

**Step 1: Create RunSelector**

```tsx
import { useQuery } from "@tanstack/react-query";
import { Activity, ChevronDown } from "lucide-react";
import { api } from "@/api/client";
import { Card, CardContent } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import { Progress } from "@/components/ui/progress";
import type { EventConfig, PipelineRun, ReviewProgress } from "@/projects/types";

export default function RunSelector({
  projectId,
  selectedConfigId,
  onSelectConfig,
  selectedRunId,
  onSelectRun,
}: {
  projectId: string;
  selectedConfigId: string | null;
  onSelectConfig: (id: string) => void;
  selectedRunId: string | null;
  onSelectRun: (id: string) => void;
}) {
  const { data: configs } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () => api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const { data: runs } = useQuery<PipelineRun[]>({
    queryKey: ["pipeline-runs", projectId],
    queryFn: () => api.get<PipelineRun[]>(`/projects/${projectId}/pipeline/runs`),
  });

  const { data: progress } = useQuery<ReviewProgress>({
    queryKey: ["review-progress", selectedRunId],
    queryFn: () => api.get<ReviewProgress>(`/projects/${projectId}/pipeline/runs/${selectedRunId}/review/progress`),
    enabled: !!selectedRunId,
  });

  const configRuns = runs
    ?.filter((r) => r.event_config_id === selectedConfigId && r.status.toLowerCase() === "completed")
    .sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime())
    || [];

  return (
    <Card>
      <CardContent className="py-4 space-y-4">
        <div className="flex flex-wrap items-end gap-4">
          {/* Event config selector */}
          <div className="space-y-1.5">
            <label className="text-xs font-medium text-muted-foreground">Event Configuration</label>
            <div className="relative">
              <select
                value={selectedConfigId || ""}
                onChange={(e) => {
                  onSelectConfig(e.target.value);
                  onSelectRun("");
                }}
                className="w-64 rounded-md border border-input bg-background px-3 py-2 text-sm pr-8 appearance-none focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <option value="">Select an event...</option>
                {configs?.map((c) => (
                  <option key={c.id} value={c.id}>
                    {c.name} {c.is_committed ? "" : "(draft)"}
                  </option>
                ))}
              </select>
              <ChevronDown className="absolute right-2 top-2.5 h-4 w-4 text-muted-foreground pointer-events-none" />
            </div>
          </div>

          {/* Run selector */}
          {configRuns.length > 0 && (
            <div className="space-y-1.5">
              <label className="text-xs font-medium text-muted-foreground">Completed Run</label>
              <div className="relative">
                <select
                  value={selectedRunId || ""}
                  onChange={(e) => onSelectRun(e.target.value)}
                  className="w-80 rounded-md border border-input bg-background px-3 py-2 text-sm pr-8 appearance-none focus:outline-none focus:ring-2 focus:ring-ring"
                >
                  <option value="">Select a run...</option>
                  {configRuns.map((r) => (
                    <option key={r.id} value={r.id}>
                      {r.run_type === "sample" ? "Sample" : "Full"} — {r.total_patients} patients — {new Date(r.created_at).toLocaleDateString()}
                    </option>
                  ))}
                </select>
                <ChevronDown className="absolute right-2 top-2.5 h-4 w-4 text-muted-foreground pointer-events-none" />
              </div>
            </div>
          )}
        </div>

        {/* Progress bar */}
        {progress && (
          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-xs text-muted-foreground">
              <span className="flex items-center gap-1.5">
                <Activity className="h-3.5 w-3.5" />
                Review Progress
              </span>
              <span>
                {progress.reviewed} / {progress.total} reviewed
                {progress.skipped > 0 && ` (${progress.skipped} skipped)`}
              </span>
            </div>
            <Progress value={progress.total > 0 ? (progress.reviewed / progress.total) * 100 : 0} className="h-1.5" />
          </div>
        )}

        {selectedConfigId && configRuns.length === 0 && (
          <p className="text-xs text-muted-foreground">
            No completed runs for this event. Run the pipeline first on the Pipeline page.
          </p>
        )}
      </CardContent>
    </Card>
  );
}
```

**Step 2: Commit**

```bash
git add frontend/src/projects/evaluation/RunSelector.tsx
git commit -m "feat: add RunSelector component for evaluation page"
```

---

### Task 6: Frontend — PatientReview Component

**Files:**
- Create: `frontend/src/projects/evaluation/PatientReview.tsx`

**Step 1: Create PatientReview**

```tsx
import { useState, useEffect, useCallback } from "react";
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import {
  CheckCircle2,
  XCircle,
  SkipForward,
  ChevronDown,
  ChevronUp,
  FileText,
  Search,
} from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Badge } from "@/components/ui/badge";
import type { ReviewNextResponse, EvidenceDetail } from "@/projects/types";

function labelBadge(label: string | null) {
  if (!label) return <Badge variant="outline">unknown</Badge>;
  const map: Record<string, string> = {
    positive: "bg-emerald-100 text-emerald-800 dark:bg-emerald-500/20 dark:text-emerald-300",
    negative: "bg-slate-100 text-slate-700 dark:bg-slate-500/20 dark:text-slate-300",
    inconclusive: "bg-amber-100 text-amber-800 dark:bg-amber-500/20 dark:text-amber-300",
    no_match: "bg-slate-100 text-slate-500 dark:bg-slate-500/20 dark:text-slate-400",
  };
  return (
    <Badge variant="secondary" className={`text-xs ${map[label] || ""}`}>
      {label}
    </Badge>
  );
}

function highlightEvidence(fullText: string, evidences: EvidenceDetail[]): JSX.Element {
  if (!fullText || evidences.length === 0) return <span>{fullText}</span>;

  const sorted = [...evidences].sort((a, b) => a.start_pos - b.start_pos);
  const parts: JSX.Element[] = [];
  let cursor = 0;

  for (const ev of sorted) {
    if (ev.start_pos > cursor) {
      parts.push(<span key={`t-${cursor}`}>{fullText.slice(cursor, ev.start_pos)}</span>);
    }
    parts.push(
      <mark key={`h-${ev.start_pos}`} className="bg-yellow-200 dark:bg-yellow-500/30 rounded px-0.5">
        {fullText.slice(ev.start_pos, ev.end_pos)}
      </mark>
    );
    cursor = ev.end_pos;
  }
  if (cursor < fullText.length) {
    parts.push(<span key={`t-${cursor}`}>{fullText.slice(cursor)}</span>);
  }
  return <>{parts}</>;
}

export default function PatientReview({
  projectId,
  runId,
}: {
  projectId: string;
  runId: string;
}) {
  const queryClient = useQueryClient();
  const [expandedNotes, setExpandedNotes] = useState<Set<string>>(new Set());

  const { data, isLoading, refetch } = useQuery<ReviewNextResponse | null>({
    queryKey: ["review-next", runId],
    queryFn: () => api.get<ReviewNextResponse | null>(`/projects/${projectId}/pipeline/runs/${runId}/review/next`),
  });

  const submitMutation = useMutation({
    mutationFn: (args: { annotationId: string; action: string }) =>
      api.post(`/projects/${projectId}/pipeline/runs/${runId}/review/${args.annotationId}`, {
        action: args.action,
      }),
    onSuccess: () => {
      refetch();
      queryClient.invalidateQueries({ queryKey: ["review-progress", runId] });
      queryClient.invalidateQueries({ queryKey: ["run-metrics", runId] });
      setExpandedNotes(new Set());
    },
  });

  const handleAction = useCallback(
    (action: string) => {
      if (!data?.annotation) return;
      submitMutation.mutate({ annotationId: data.annotation.id, action });
    },
    [data, submitMutation]
  );

  // Keyboard shortcuts
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      if (submitMutation.isPending || !data?.annotation) return;
      if (e.key === "1" || e.key === "Enter") { e.preventDefault(); handleAction("confirm"); }
      if (e.key === "2") { e.preventDefault(); handleAction("reject"); }
      if (e.key === "3" || e.key === "ArrowRight") { e.preventDefault(); handleAction("skip"); }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [handleAction, submitMutation.isPending, data]);

  const toggleNote = (noteId: string) => {
    setExpandedNotes((prev) => {
      const next = new Set(prev);
      if (next.has(noteId)) next.delete(noteId);
      else next.add(noteId);
      return next;
    });
  };

  if (isLoading) {
    return (
      <Card>
        <CardContent className="py-8 text-center text-sm text-muted-foreground">
          Loading next patient...
        </CardContent>
      </Card>
    );
  }

  if (!data) {
    return (
      <Card>
        <CardContent className="py-8 text-center space-y-2">
          <CheckCircle2 className="h-8 w-8 text-emerald-500 mx-auto" />
          <p className="text-sm font-medium">All annotations reviewed!</p>
          <p className="text-xs text-muted-foreground">
            Check the metrics below to see results.
          </p>
        </CardContent>
      </Card>
    );
  }

  const { annotation, evidence, progress } = data;

  // Group evidence by note
  const byNote = new Map<string, EvidenceDetail[]>();
  for (const ev of evidence) {
    const key = ev.note_id;
    if (!byNote.has(key)) byNote.set(key, []);
    byNote.get(key)!.push(ev);
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center justify-between text-base">
          <span className="flex items-center gap-2">
            <FileText className="h-4 w-4" />
            Patient Review
          </span>
          <span className="text-xs font-normal text-muted-foreground">
            {progress.reviewed + 1} / {progress.total}
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-4">
        {/* Patient header */}
        <div className="flex items-center gap-4">
          <div>
            <p className="text-xs text-muted-foreground">Patient</p>
            <p className="font-mono text-sm">{annotation.patient_id}</p>
          </div>
          <div>
            <p className="text-xs text-muted-foreground">Prediction</p>
            {labelBadge(annotation.predicted_label)}
          </div>
          {annotation.predicted_score != null && (
            <div>
              <p className="text-xs text-muted-foreground">Score</p>
              <p className="font-mono text-sm font-semibold">{annotation.predicted_score.toFixed(2)}</p>
            </div>
          )}
        </div>

        {/* LLM Reasoning */}
        {annotation.predicted_reasoning && (
          <div className="rounded-lg border border-border bg-muted/30 px-4 py-3">
            <p className="text-xs font-medium text-muted-foreground mb-1">LLM Reasoning</p>
            <p className="text-sm">{annotation.predicted_reasoning}</p>
          </div>
        )}

        {/* Evidence */}
        {evidence.length > 0 && (
          <div className="space-y-2">
            <p className="text-xs font-medium text-muted-foreground flex items-center gap-1.5">
              <Search className="h-3.5 w-3.5" />
              Evidence ({evidence.length} matches from {byNote.size} notes)
            </p>
            {Array.from(byNote.entries()).map(([noteId, evs]) => {
              const first = evs[0];
              const isExpanded = expandedNotes.has(noteId);
              return (
                <div key={noteId} className="rounded-lg border border-border">
                  <div className="px-3 py-2 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs text-muted-foreground">
                        {first.note_text_id || noteId} — {first.note_date || "no date"}
                      </span>
                      <Badge variant="outline" className="text-xs">{first.match_source}</Badge>
                    </div>
                    {evs.map((ev, i) => (
                      <p key={i} className="text-sm bg-yellow-50 dark:bg-yellow-500/10 rounded px-2 py-1 border-l-2 border-yellow-400">
                        "{ev.text}"
                      </p>
                    ))}
                  </div>
                  {first.full_note_text && (
                    <>
                      <button
                        className="w-full flex items-center justify-center gap-1 px-3 py-1.5 text-xs text-muted-foreground hover:bg-muted/50 border-t border-border transition-colors"
                        onClick={() => toggleNote(noteId)}
                      >
                        {isExpanded ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                        {isExpanded ? "Hide" : "View"} full note
                      </button>
                      {isExpanded && (
                        <div className="px-3 py-2 border-t border-border text-sm whitespace-pre-wrap leading-relaxed max-h-96 overflow-y-auto">
                          {highlightEvidence(first.full_note_text, evs)}
                        </div>
                      )}
                    </>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {evidence.length === 0 && (
          <p className="text-xs text-muted-foreground">No evidence matches for this patient.</p>
        )}

        {/* Action buttons */}
        <div className="flex items-center gap-3 pt-2 border-t border-border">
          <Button
            size="sm"
            className="gap-1.5 bg-emerald-600 hover:bg-emerald-700 text-white"
            onClick={() => handleAction("confirm")}
            disabled={submitMutation.isPending}
          >
            <CheckCircle2 className="h-3.5 w-3.5" />
            Confirm
            <kbd className="ml-1 text-[10px] opacity-60 border border-white/20 rounded px-1">1</kbd>
          </Button>
          <Button
            size="sm"
            variant="destructive"
            className="gap-1.5"
            onClick={() => handleAction("reject")}
            disabled={submitMutation.isPending}
          >
            <XCircle className="h-3.5 w-3.5" />
            Reject
            <kbd className="ml-1 text-[10px] opacity-60 border border-white/20 rounded px-1">2</kbd>
          </Button>
          <Button
            size="sm"
            variant="outline"
            className="gap-1.5"
            onClick={() => handleAction("skip")}
            disabled={submitMutation.isPending}
          >
            <SkipForward className="h-3.5 w-3.5" />
            Skip
            <kbd className="ml-1 text-[10px] opacity-60 border border-white/20 rounded px-1">3</kbd>
          </Button>
        </div>
      </CardContent>
    </Card>
  );
}
```

**Step 2: Commit**

```bash
git add frontend/src/projects/evaluation/PatientReview.tsx
git commit -m "feat: add PatientReview component with evidence display and keyboard shortcuts"
```

---

### Task 7: Frontend — ReviewMetrics Component

**Files:**
- Create: `frontend/src/projects/evaluation/ReviewMetrics.tsx`

**Step 1: Create ReviewMetrics**

This is the existing `pipeline/MetricsSection.tsx` adapted for the evaluation page — same content, just takes `projectId` + `runId` + `config` as props and fetches its own data.

```tsx
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BarChart3, Target, Lock } from "lucide-react";
import { api } from "@/api/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import type { EventConfig, RunMetrics } from "@/projects/types";

function pct(value: number | null): string {
  if (value == null) return "\u2014";
  return `${(value * 100).toFixed(1)}%`;
}

function metricColor(value: number | null): string {
  if (value == null) return "text-muted-foreground";
  if (value >= 0.8) return "text-emerald-600 dark:text-emerald-400";
  if (value >= 0.5) return "text-amber-600 dark:text-amber-400";
  return "text-red-600 dark:text-red-400";
}

export default function ReviewMetrics({
  projectId,
  runId,
  config,
}: {
  projectId: string;
  runId: string;
  config: EventConfig | undefined;
}) {
  const queryClient = useQueryClient();

  const { data: metrics } = useQuery<RunMetrics>({
    queryKey: ["run-metrics", runId],
    queryFn: () => api.get<RunMetrics>(`/projects/${projectId}/pipeline/runs/${runId}/metrics`),
  });

  const applyThresholdMutation = useMutation({
    mutationFn: (threshold: number) =>
      api
        .put<EventConfig>(`/projects/${projectId}/pipeline/events/${config!.id}`, {
          confidence_threshold: threshold,
        })
        .then(() =>
          api.post<EventConfig>(`/projects/${projectId}/pipeline/events/${config!.id}/commit`, {})
        ),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["event-configs", projectId] });
    },
  });

  if (!metrics || metrics.total_reviewed === 0) {
    return (
      <Card>
        <CardContent className="py-6">
          <p className="text-sm text-muted-foreground text-center">
            Review annotations above to see metrics here.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="flex items-center gap-2 text-base">
          <BarChart3 className="h-4 w-4" />
          Metrics
          <span className="text-sm font-normal text-muted-foreground">
            {metrics.total_reviewed} reviewed
          </span>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-5">
        {/* Precision / Recall / F1 */}
        <div className="grid grid-cols-3 gap-4">
          {([["Precision", metrics.precision], ["Recall", metrics.recall], ["F1 Score", metrics.f1]] as const).map(
            ([label, value]) => (
              <div key={label} className="text-center">
                <p className={`text-2xl font-bold ${metricColor(value)}`}>{pct(value)}</p>
                <p className="text-xs text-muted-foreground">{label}</p>
              </div>
            )
          )}
        </div>

        {/* Confusion matrix */}
        <div className="space-y-2">
          <p className="text-sm font-medium">Confusion Matrix</p>
          <div className="grid grid-cols-2 gap-1 max-w-[300px]">
            <div className="rounded-tl-lg border border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10 p-3 text-center">
              <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">{metrics.tp}</p>
              <p className="text-xs text-emerald-600 dark:text-emerald-400">True Pos</p>
            </div>
            <div className="rounded-tr-lg border border-red-200 bg-red-50 dark:border-red-500/30 dark:bg-red-500/10 p-3 text-center">
              <p className="text-lg font-bold text-red-700 dark:text-red-300">{metrics.fp}</p>
              <p className="text-xs text-red-600 dark:text-red-400">False Pos</p>
            </div>
            <div className="rounded-bl-lg border border-amber-200 bg-amber-50 dark:border-amber-500/30 dark:bg-amber-500/10 p-3 text-center">
              <p className="text-lg font-bold text-amber-700 dark:text-amber-300">{metrics.fn}</p>
              <p className="text-xs text-amber-600 dark:text-amber-400">False Neg</p>
            </div>
            <div className="rounded-br-lg border border-emerald-200 bg-emerald-50 dark:border-emerald-500/30 dark:bg-emerald-500/10 p-3 text-center">
              <p className="text-lg font-bold text-emerald-700 dark:text-emerald-300">{metrics.tn}</p>
              <p className="text-xs text-emerald-600 dark:text-emerald-400">True Neg</p>
            </div>
          </div>
        </div>

        {/* Suggested threshold */}
        {metrics.suggested_threshold != null && config && (
          <div className="rounded-lg border border-accent/30 bg-accent/5 px-4 py-3 space-y-2">
            <div className="flex items-center gap-2">
              <Target className="h-4 w-4 text-accent" />
              <p className="text-sm font-medium">
                Suggested Confidence Threshold:{" "}
                <span className="text-accent">{metrics.suggested_threshold.toFixed(2)}</span>
              </p>
            </div>
            {!config.is_committed && (
              <Button
                size="sm"
                className="gap-1.5"
                onClick={() => applyThresholdMutation.mutate(metrics.suggested_threshold!)}
                disabled={applyThresholdMutation.isPending}
              >
                <Lock className="h-3.5 w-3.5" />
                {applyThresholdMutation.isPending ? "Applying..." : "Apply Threshold & Commit"}
              </Button>
            )}
            {config.is_committed && (
              <p className="text-xs text-muted-foreground">
                Config already committed with threshold {config.confidence_threshold ?? "none"}.
              </p>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
```

**Step 2: Commit**

```bash
git add frontend/src/projects/evaluation/ReviewMetrics.tsx
git commit -m "feat: add ReviewMetrics component for evaluation page"
```

---

### Task 8: Frontend — Rewrite EvaluationPage and Clean Up

**Files:**
- Rewrite: `frontend/src/projects/EvaluationPage.tsx`
- Modify: `frontend/src/projects/PipelinePage.tsx` (remove MetricsSection, add link)
- Delete: `frontend/src/projects/evaluation/NlpQueriesSection.tsx`
- Delete: `frontend/src/projects/evaluation/PredictorConfigSection.tsx`
- Delete: `frontend/src/projects/evaluation/SessionsSection.tsx`
- Delete: `frontend/src/projects/evaluation/ValidatedPredictorsSection.tsx`
- Delete: `frontend/src/projects/pipeline/MetricsSection.tsx`

**Step 1: Rewrite `frontend/src/projects/EvaluationPage.tsx`**

```tsx
import { useState } from "react";
import { useParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/api/client";
import WorkflowBreadcrumb from "@/components/WorkflowBreadcrumb";
import RunSelector from "@/projects/evaluation/RunSelector";
import PatientReview from "@/projects/evaluation/PatientReview";
import ReviewMetrics from "@/projects/evaluation/ReviewMetrics";
import type { EventConfig } from "@/projects/types";

export default function EvaluationPage() {
  const { projectId } = useParams<{ projectId: string }>();
  const [selectedConfigId, setSelectedConfigId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const { data: configs } = useQuery<EventConfig[]>({
    queryKey: ["event-configs", projectId],
    queryFn: () => api.get<EventConfig[]>(`/projects/${projectId}/pipeline/events`),
  });

  const selectedConfig = configs?.find((c) => c.id === selectedConfigId);

  return (
    <div className="space-y-6">
      <WorkflowBreadcrumb currentStep="evaluation" projectId={projectId!} />

      <div>
        <h2 className="text-lg font-semibold text-foreground">Review Predictions</h2>
        <p className="text-sm text-muted-foreground">
          Review pipeline predictions, confirm or reject findings, and calibrate the confidence threshold.
        </p>
      </div>

      <RunSelector
        projectId={projectId!}
        selectedConfigId={selectedConfigId}
        onSelectConfig={(id) => setSelectedConfigId(id)}
        selectedRunId={selectedRunId}
        onSelectRun={(id) => setSelectedRunId(id)}
      />

      {selectedRunId && (
        <>
          <PatientReview projectId={projectId!} runId={selectedRunId} />

          <ReviewMetrics
            projectId={projectId!}
            runId={selectedRunId}
            config={selectedConfig}
          />
        </>
      )}
    </div>
  );
}
```

**Step 2: Simplify `frontend/src/projects/PipelinePage.tsx`**

Remove MetricsSection import and usage. Replace with a link to evaluation page when a completed run exists. Change the import line and remove lines 8, 27-35, and 66-76. Add a "Review Results" link:

```tsx
import { Link } from "react-router-dom";
```

Replace the MetricsSection block (lines 66-76) with:

```tsx
{selectedConfig && completedRun && (
  <>
    <hr className="border-border" />
    <div className="flex items-center gap-3">
      <p className="text-sm text-muted-foreground">
        Run completed with {completedRun.total_patients} patients.
      </p>
      <Link
        to={`/projects/${projectId}/evaluation`}
        className="text-sm font-medium text-primary hover:underline"
      >
        Review Results →
      </Link>
    </div>
  </>
)}
```

**Step 3: Delete old files**

```bash
rm frontend/src/projects/evaluation/NlpQueriesSection.tsx
rm frontend/src/projects/evaluation/PredictorConfigSection.tsx
rm frontend/src/projects/evaluation/SessionsSection.tsx
rm frontend/src/projects/evaluation/ValidatedPredictorsSection.tsx
rm frontend/src/projects/pipeline/MetricsSection.tsx
```

**Step 4: Verify TypeScript compiles**

```bash
cd frontend && npx tsc --noEmit
```

Fix any type errors.

**Step 5: Commit**

```bash
git add -A frontend/src/projects/
git commit -m "feat: replace evaluation page with pipeline review UI

Remove old NlpQueries, PredictorConfig, Sessions, ValidatedPredictors
sections. Add RunSelector, PatientReview, ReviewMetrics components.
Pipeline page now links to evaluation for result review."
```

---

### Task 9: Integration Test — Full Workflow

**Step 1: Manual test checklist**

Run both backend and frontend dev servers:
```bash
cd backend && uv run uvicorn app.main:create_app --factory --reload
cd frontend && npm run dev
```

Test this flow:
1. Create a project, upload data
2. Go to Pipeline page → create event config → generate patterns → run sample
3. Wait for run to complete (status badge shows "completed")
4. Click "Review Results →" link → lands on Evaluation page
5. Select the event config and run in dropdowns
6. Review patients: Confirm, Reject, Skip — verify auto-advance
7. Check metrics update after each review
8. Verify keyboard shortcuts (1=confirm, 2=reject, 3=skip)

**Step 2: Commit any fixes from manual testing**

```bash
git add -A && git commit -m "fix: address issues found during integration testing"
```
