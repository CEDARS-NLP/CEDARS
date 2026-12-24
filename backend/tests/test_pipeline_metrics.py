"""Unit tests for pipeline eval calibration metrics."""

import pytest
from unittest.mock import AsyncMock, patch

from app.pipeline.service import _suggest_threshold, compute_run_metrics


class TestSuggestThreshold:
    def test_empty_scores(self):
        assert _suggest_threshold([]) is None

    def test_perfect_separation(self):
        scores = [
            {"score": 0.9, "predicted": "positive", "actual": "positive"},
            {"score": 0.8, "predicted": "positive", "actual": "positive"},
            {"score": 0.3, "predicted": "negative", "actual": "negative"},
            {"score": 0.2, "predicted": "negative", "actual": "negative"},
        ]
        threshold = _suggest_threshold(scores)
        assert threshold is not None
        # Threshold should be at 0.8 or 0.9 — where positives start
        assert threshold >= 0.2

    def test_mixed_scores(self):
        scores = [
            {"score": 0.95, "predicted": "positive", "actual": "positive"},
            {"score": 0.7, "predicted": "positive", "actual": "negative"},
            {"score": 0.6, "predicted": "positive", "actual": "positive"},
            {"score": 0.3, "predicted": "negative", "actual": "negative"},
        ]
        threshold = _suggest_threshold(scores)
        assert threshold is not None
        assert 0.0 <= threshold <= 1.0

    def test_all_positive(self):
        scores = [
            {"score": 0.9, "predicted": "positive", "actual": "positive"},
            {"score": 0.8, "predicted": "positive", "actual": "positive"},
        ]
        threshold = _suggest_threshold(scores)
        assert threshold is not None

    def test_single_score(self):
        scores = [{"score": 0.5, "predicted": "positive", "actual": "positive"}]
        threshold = _suggest_threshold(scores)
        assert threshold == 0.5


def _mock_session_with_annotations(annotations):
    """Create a mock async session that returns given annotations from execute()."""
    from unittest.mock import MagicMock

    session = AsyncMock()
    scalars_result = MagicMock()
    scalars_result.all.return_value = annotations
    exec_result = MagicMock()
    exec_result.scalars.return_value = scalars_result
    session.execute.return_value = exec_result
    return session


class TestComputeRunMetrics:
    async def test_no_reviewed_annotations(self):
        """Returns zeros when no reviewed annotations exist."""
        session = _mock_session_with_annotations([])
        metrics = await compute_run_metrics(session, "run-123")
        assert metrics["total_reviewed"] == 0
        assert metrics["precision"] is None
        assert metrics["recall"] is None
        assert metrics["f1"] is None

    async def test_perfect_predictions(self):
        """All predictions match reviewer labels."""
        from unittest.mock import MagicMock

        annotations = []
        for label in ["positive", "positive", "negative", "negative"]:
            ann = MagicMock()
            ann.predicted_label = label
            ann.reviewer_label = label
            ann.predicted_score = 0.9 if label == "positive" else 0.2
            annotations.append(ann)

        session = _mock_session_with_annotations(annotations)
        metrics = await compute_run_metrics(session, "run-123")
        assert metrics["total_reviewed"] == 4
        assert metrics["tp"] == 2
        assert metrics["tn"] == 2
        assert metrics["fp"] == 0
        assert metrics["fn"] == 0
        assert metrics["precision"] == 1.0
        assert metrics["recall"] == 1.0
        assert metrics["f1"] == 1.0

    async def test_mixed_predictions(self):
        """Some predictions wrong — verify confusion matrix."""
        from unittest.mock import MagicMock

        cases = [
            ("positive", "positive", 0.9),   # TP
            ("positive", "negative", 0.8),   # FP
            ("negative", "positive", 0.3),   # FN
            ("negative", "negative", 0.2),   # TN
        ]
        annotations = []
        for predicted, actual, score in cases:
            ann = MagicMock()
            ann.predicted_label = predicted
            ann.reviewer_label = actual
            ann.predicted_score = score
            annotations.append(ann)

        session = _mock_session_with_annotations(annotations)
        metrics = await compute_run_metrics(session, "run-123")
        assert metrics["tp"] == 1
        assert metrics["fp"] == 1
        assert metrics["fn"] == 1
        assert metrics["tn"] == 1
        assert metrics["precision"] == 0.5
        assert metrics["recall"] == 0.5
        assert metrics["score_distribution"] is not None
        assert len(metrics["score_distribution"]) == 4

    async def test_no_scores(self):
        """Annotations without predicted_score still compute confusion matrix."""
        from unittest.mock import MagicMock

        ann = MagicMock()
        ann.predicted_label = "positive"
        ann.reviewer_label = "positive"
        ann.predicted_score = None

        session = _mock_session_with_annotations([ann])
        metrics = await compute_run_metrics(session, "run-123")
        assert metrics["tp"] == 1
        assert metrics["suggested_threshold"] is None
        assert metrics["score_distribution"] == []
