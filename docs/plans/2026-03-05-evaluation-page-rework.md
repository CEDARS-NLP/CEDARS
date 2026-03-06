# Evaluation Page Rework — Pipeline Review UI

**Date:** 2026-03-05
**Status:** Approved

## Summary

Replace the current Evaluation page (NLP queries, predictor configs, eval sessions, validated predictors) with a pipeline-aware review page. Clinicians review patient-level predictions from pipeline runs, and metrics update live as reviews accumulate.

## Motivation

The agentic pipeline unified event configuration, search pattern generation, and LLM classification into `EventConfig` + `PipelineRun`. The old Evaluation page's four sections (NlpQueries, PredictorConfig, Sessions, ValidatedPredictors) are now redundant — those concepts are all captured in EventConfig.

After a pipeline run completes, clinicians need to review predictions to calibrate the system. Currently there is no path from pipeline results to review UI.

## Design

### Page Layout

The Evaluation page (`/projects/:id/evaluation`) has three sections:

1. **Run Selector** — Dropdowns for event config and pipeline run. Defaults to latest run. Shows review progress (e.g., "12/50 reviewed").

2. **Patient Review** — Main interaction area. Shows one patient at a time:
   - Prediction: label (positive/negative/inconclusive), confidence score
   - LLM reasoning text
   - Evidence excerpts grouped by note (with note date, text_id)
   - Expandable full note text with evidence highlighted via character offsets
   - Actions: Confirm, Reject, Skip
   - Keyboard shortcuts: 1/Enter=Confirm, 2=Reject, 3/→=Skip
   - Auto-advances to next unreviewed patient after action

3. **Metrics** — Live confusion matrix (TP/FP/FN/TN), precision/recall/F1, score distribution, suggested confidence threshold. Updates after each review via query invalidation. "Apply Threshold & Commit" button.

### Backend Endpoints

New endpoints in `pipeline/router.py`:

| Method | Path | Purpose |
|--------|------|---------|
| GET | `/projects/{id}/pipeline/runs/{run_id}/review/next` | Next unreviewed annotation with evidence and note metadata |
| POST | `/projects/{id}/pipeline/runs/{run_id}/review/{annotation_id}` | Submit review (confirm/reject/skip) |
| GET | `/projects/{id}/pipeline/runs/{run_id}/review/progress` | Review progress counts |

Existing endpoints reused:
- `GET /pipeline/events` — list event configs
- `GET /pipeline/runs` — list runs
- `GET /pipeline/runs/{run_id}/metrics` — classification metrics

### Review Actions

| Action | review_status | reviewer_label |
|--------|---------------|----------------|
| Confirm | CONFIRMED | Same as predicted_label |
| Reject | REJECTED | Opposite of predicted_label (positive↔negative) |
| Skip | SKIPPED | null |

### `/review/next` Response Shape

```json
{
  "annotation": {
    "id": "...",
    "patient_id": "...",
    "predicted_label": "positive",
    "predicted_score": 0.92,
    "predicted_reasoning": "Patient presents with...",
    "review_status": "PENDING"
  },
  "evidence": [
    {
      "note_id": "...",
      "note_text_id": "NOTE-2024-01-15",
      "note_date": "2024-01-15",
      "text": "acute DVT in right lower extremity",
      "start_pos": 142,
      "end_pos": 178,
      "match_source": "keyword",
      "full_note_text": "..."
    }
  ],
  "progress": { "total": 50, "reviewed": 3, "pending": 47 }
}

```

### New Backend Service

`pipeline/review_service.py` with three functions:
- `get_next_for_review(session, run_id)` — query Annotation where pipeline_run_id=run_id and review_status=PENDING, join Evidence + Note for context
- `submit_review(session, annotation_id, action, reviewer_id)` — update Annotation review_status and reviewer_label
- `get_review_progress(session, run_id)` — count annotations by review_status

### Frontend Files

| File | Action |
|------|--------|
| `EvaluationPage.tsx` | Rewrite — 3 new sections |
| `evaluation/RunSelector.tsx` | New component |
| `evaluation/PatientReview.tsx` | New component |
| `evaluation/ReviewMetrics.tsx` | New — adapted from pipeline/MetricsSection |
| `evaluation/NlpQueriesSection.tsx` | Delete |
| `evaluation/PredictorConfigSection.tsx` | Delete |
| `evaluation/SessionsSection.tsx` | Delete |
| `evaluation/ValidatedPredictorsSection.tsx` | Delete |
| `pipeline/MetricsSection.tsx` | Delete (moved to evaluation) |
| `PipelinePage.tsx` | Simplify — remove MetricsSection, add "Review Results →" link |

### No Database Changes

All data already exists: Annotation (with pipeline_run_id, patient_task_id, predicted_label, predicted_reasoning, review_status, reviewer_label), Evidence (with note_id, text, start_pos, end_pos), Note (with text, text_id, note_date).
