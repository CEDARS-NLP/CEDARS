"""Tests for LLM-powered search pattern generation."""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


def _mock_response(content: str):
    """Create a mock litellm response."""
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    resp = MagicMock()
    resp.choices = [choice]
    return resp


class TestPatternGenerator:
    async def test_generates_patterns_from_description(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "keywords": ["troponin", "MI", "myocardial infarction"],
                "regex_patterns": [r"troponin.*(?:elevated|positive)"],
                "exclusion_patterns": [r"rule.?out", "family history"],
            }))

            from app.pipeline.pattern_generator import generate_search_patterns
            result = await generate_search_patterns(
                event_name="Myocardial Infarction",
                description="Confirmed MI",
                include_criteria="Troponin elevation, ECG changes",
                exclude_criteria="Rule-outs, family history",
                llm_provider="ollama",
                llm_model="llama3",
            )
            assert len(result["keywords"]) == 3
            assert "troponin" in result["keywords"]
            assert len(result["regex_patterns"]) >= 1
            assert len(result["exclusion_patterns"]) >= 1

    async def test_handles_markdown_code_fence(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(
                '```json\n{"keywords": ["DVT"], "regex_patterns": [], "exclusion_patterns": []}\n```'
            )

            from app.pipeline.pattern_generator import generate_search_patterns
            result = await generate_search_patterns(
                event_name="DVT",
                description="Deep vein thrombosis",
                include_criteria="DVT confirmed",
                exclude_criteria="Suspected only",
                llm_provider="ollama",
                llm_model="llama3",
            )
            assert result["keywords"] == ["DVT"]

    async def test_filters_invalid_regex(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "keywords": ["troponin"],
                "regex_patterns": [r"troponin.*elevated", r"[invalid"],
                "exclusion_patterns": [],
            }))

            from app.pipeline.pattern_generator import generate_search_patterns
            result = await generate_search_patterns(
                event_name="MI",
                description="MI",
                include_criteria="x",
                exclude_criteria="y",
                llm_provider="ollama",
                llm_model="llama3",
            )
            assert len(result["regex_patterns"]) == 1
            assert result["regex_patterns"][0] == r"troponin.*elevated"

    async def test_raises_on_empty_patterns(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "keywords": [],
                "regex_patterns": [],
                "exclusion_patterns": [],
            }))

            from app.pipeline.pattern_generator import generate_search_patterns
            with pytest.raises(ValueError, match="no usable search patterns"):
                await generate_search_patterns(
                    event_name="MI",
                    description="MI",
                    include_criteria="x",
                    exclude_criteria="y",
                    llm_provider="ollama",
                    llm_model="llama3",
                )

    async def test_raises_on_unparseable_response(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response("I cannot generate patterns for this.")

            from app.pipeline.pattern_generator import generate_search_patterns
            with pytest.raises(ValueError, match="Failed to parse"):
                await generate_search_patterns(
                    event_name="MI",
                    description="MI",
                    include_criteria="x",
                    exclude_criteria="y",
                    llm_provider="ollama",
                    llm_model="llama3",
                )

    async def test_uses_correct_litellm_model_format(self):
        with patch("litellm.acompletion", new_callable=AsyncMock) as mock_llm:
            mock_llm.return_value = _mock_response(json.dumps({
                "keywords": ["test"],
                "regex_patterns": [],
                "exclusion_patterns": [],
            }))

            from app.pipeline.pattern_generator import generate_search_patterns
            await generate_search_patterns(
                event_name="Test",
                description="Test",
                include_criteria="x",
                exclude_criteria="y",
                llm_provider="ollama",
                llm_model="llama3",
            )
            call_args = mock_llm.call_args
            assert call_args.kwargs["model"] == "ollama/llama3"
