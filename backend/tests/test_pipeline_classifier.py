"""Tests for the LLM note classifier."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.pipeline.classifier import (
    ClassificationResult,
    PatientClassificationResult,
    classify_note,
    classify_patient_notes,
)


def _mock_response(content: str, prompt_tokens: int = 100, completion_tokens: int = 50):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    usage = MagicMock()
    usage.prompt_tokens = prompt_tokens
    usage.completion_tokens = completion_tokens
    usage.total_tokens = prompt_tokens + completion_tokens
    resp = MagicMock()
    resp.choices = [choice]
    resp.usage = usage
    return resp


EVENT_KWARGS = {
    "event_name": "Myocardial Infarction",
    "event_description": "Confirmed MI",
    "include_criteria": "Troponin elevation, ECG changes",
    "exclude_criteria": "Rule-out, family history",
    "llm_provider": "ollama",
    "llm_model": "llama3",
}


class TestClassifyNote:
    async def test_classifies_positive(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "event_detected": True,
                "confidence": 0.92,
                "reasoning": "Troponin elevated, ECG shows ST changes",
            }))

            result = await classify_note(
                note_text="Troponin I elevated at 2.4 ng/mL with ST elevation on ECG.",
                matched_excerpts=["Troponin I elevated at 2.4 ng/mL"],
                **EVENT_KWARGS,
            )
            assert result.label == "positive"
            assert result.score == 0.92
            assert "Troponin" in result.reasoning

    async def test_classifies_negative(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "event_detected": False,
                "confidence": 0.85,
                "reasoning": "No evidence of MI in this note.",
            }))

            result = await classify_note(
                note_text="Routine check-up, all labs normal.",
                matched_excerpts=[],
                **EVENT_KWARGS,
            )
            assert result.label == "negative"
            assert result.score == pytest.approx(0.15)  # 1.0 - 0.85

    async def test_tracks_token_usage(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(
                json.dumps({"event_detected": True, "confidence": 0.9, "reasoning": "test"}),
                prompt_tokens=200,
                completion_tokens=30,
            )

            result = await classify_note(
                note_text="test",
                matched_excerpts=[],
                **EVENT_KWARGS,
            )
            assert result.token_usage["prompt_tokens"] == 200
            assert result.token_usage["completion_tokens"] == 30
            assert result.token_usage["total_tokens"] == 230

    async def test_handles_markdown_response(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(
                '```json\n{"event_detected": true, "confidence": 0.8, "reasoning": "found"}\n```'
            )

            result = await classify_note(
                note_text="test",
                matched_excerpts=[],
                **EVENT_KWARGS,
            )
            assert result.label == "positive"

    async def test_handles_unparseable_response(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response("I cannot classify this text.")

            result = await classify_note(
                note_text="test",
                matched_excerpts=[],
                **EVENT_KWARGS,
            )
            assert result.label == "inconclusive"


class TestClassifyPatientNotes:
    async def test_positive_if_any_positive(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = [
                _mock_response(json.dumps({
                    "event_detected": False, "confidence": 0.9, "reasoning": "No MI"
                })),
                _mock_response(json.dumps({
                    "event_detected": True, "confidence": 0.95, "reasoning": "MI confirmed"
                })),
            ]

            result = await classify_patient_notes(
                notes_with_excerpts=[
                    ("Normal labs.", ["normal"]),
                    ("Troponin elevated.", ["troponin"]),
                ],
                **EVENT_KWARGS,
            )
            assert result.label == "positive"
            assert result.score == 0.95
            assert len(result.note_results) == 2

    async def test_negative_if_all_negative(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "event_detected": False, "confidence": 0.8, "reasoning": "No MI"
            }))

            result = await classify_patient_notes(
                notes_with_excerpts=[
                    ("Normal labs.", []),
                    ("Routine visit.", []),
                ],
                **EVENT_KWARGS,
            )
            assert result.label == "negative"

    async def test_no_match_if_empty(self):
        result = await classify_patient_notes(
            notes_with_excerpts=[],
            **EVENT_KWARGS,
        )
        assert result.label == "no_match"

    async def test_aggregates_token_usage(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(
                json.dumps({"event_detected": True, "confidence": 0.9, "reasoning": "test"}),
                prompt_tokens=100,
                completion_tokens=50,
            )

            result = await classify_patient_notes(
                notes_with_excerpts=[
                    ("Note 1", ["excerpt1"]),
                    ("Note 2", ["excerpt2"]),
                ],
                **EVENT_KWARGS,
            )
            assert result.total_token_usage["prompt_tokens"] == 200
            assert result.total_token_usage["total_tokens"] == 300

    async def test_handles_classification_errors(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.side_effect = [
                Exception("LLM API error"),
                _mock_response(json.dumps({
                    "event_detected": True, "confidence": 0.9, "reasoning": "MI found"
                })),
            ]

            result = await classify_patient_notes(
                notes_with_excerpts=[
                    ("Note 1", []),
                    ("Note 2", ["troponin"]),
                ],
                **EVENT_KWARGS,
            )
            # Should still return positive from the successful call
            assert result.label == "positive"
            assert len(result.note_results) == 2
