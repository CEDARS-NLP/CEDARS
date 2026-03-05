"""LLM note classifier for the agentic pipeline.

Classifies clinical notes (with highlighted evidence excerpts) against
an event definition. Uses litellm for multi-provider LLM abstraction.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field

import litellm

logger = logging.getLogger(__name__)

MAX_NOTE_LENGTH = 100_000


@dataclass
class ClassificationResult:
    """Result from classifying a single note."""
    label: str  # "positive", "negative", "inconclusive"
    score: float  # 0.0 to 1.0 confidence
    reasoning: str
    token_usage: dict = field(default_factory=dict)


@dataclass
class PatientClassificationResult:
    """Aggregated classification result for a patient across all their matched notes."""
    label: str  # "positive", "negative", "inconclusive", "no_match"
    score: float
    reasoning: str
    note_results: list[ClassificationResult] = field(default_factory=list)
    total_token_usage: dict = field(default_factory=lambda: {
        "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0,
    })


CLASSIFICATION_SYSTEM_PROMPT = """You are a clinical NLP system that classifies whether a clinical note contains evidence of a specific medical event. You must respond ONLY with a JSON object.

Classification rules:
- Analyze the full clinical note and the highlighted evidence excerpts
- Determine if the note contains evidence of the defined event
- Consider inclusion and exclusion criteria carefully
- Negated mentions (e.g., "no evidence of", "ruled out") should NOT be classified as positive
- If uncertain, classify as "inconclusive"

Response format (JSON only, no other text):
{
  "event_detected": true or false,
  "confidence": 0.0 to 1.0,
  "reasoning": "Brief clinical explanation"
}"""


def _sanitize_text(text: str) -> str:
    text = text.replace("</clinical_note>", "&lt;/clinical_note&gt;")
    text = text.replace("<clinical_note>", "&lt;clinical_note&gt;")
    return text[:MAX_NOTE_LENGTH]


def _build_classification_prompt(
    note_text: str,
    matched_excerpts: list[str],
    event_name: str,
    event_description: str,
    include_criteria: str,
    exclude_criteria: str,
) -> str:
    sanitized = _sanitize_text(note_text)
    excerpts_text = "\n".join(f"- {e}" for e in matched_excerpts) if matched_excerpts else "None"
    return f"""Event to detect: {event_name}
Description: {event_description}
Include criteria: {include_criteria}
Exclude criteria: {exclude_criteria}

Matched evidence excerpts:
{excerpts_text}

<clinical_note>
{sanitized}
</clinical_note>

Classify whether this note contains evidence of the event. Respond with JSON only."""


def _build_litellm_model(provider: str, model: str) -> str:
    if provider == "ollama":
        return f"ollama/{model}"
    if provider == "bedrock":
        return f"bedrock/{model}"
    if provider in ("vllm", "lmstudio", "tgi", "openai_compatible"):
        return f"openai/{model}"
    return model


def _connection_kwargs(provider: str, api_base: str | None) -> dict:
    kwargs: dict = {}
    if api_base:
        api_base = api_base.rstrip("/")
        if provider in ("vllm", "lmstudio", "tgi", "openai_compatible"):
            if not api_base.endswith("/v1"):
                api_base = api_base + "/v1"
        kwargs["api_base"] = api_base
    if provider in ("ollama", "vllm", "lmstudio", "tgi", "openai_compatible"):
        kwargs["api_key"] = "no-key-required"
    return kwargs


def _parse_classification_response(content: str, model: str) -> ClassificationResult:
    """Parse LLM JSON response into ClassificationResult."""
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"```(?:json)?\s*", "", content)
        content = content.rstrip("`").strip()

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{[^}]+\}", content, re.DOTALL)
        if match:
            data = json.loads(match.group())
        else:
            logger.warning("Failed to parse classifier response: %s", content[:200])
            return ClassificationResult(
                label="inconclusive", score=0.0,
                reasoning=f"Failed to parse response: {content[:100]}",
            )

    detected = data.get("event_detected", False)
    confidence = float(data.get("confidence", 0.5))
    reasoning = data.get("reasoning", "")

    if detected:
        label = "positive"
        score = confidence
    else:
        label = "negative"
        score = 1.0 - confidence

    return ClassificationResult(label=label, score=score, reasoning=reasoning)


async def classify_note(
    *,
    note_text: str,
    matched_excerpts: list[str],
    event_name: str,
    event_description: str,
    include_criteria: str,
    exclude_criteria: str,
    llm_provider: str,
    llm_model: str,
    llm_api_base: str | None = None,
) -> ClassificationResult:
    """Classify a single note against an event definition."""
    user_prompt = _build_classification_prompt(
        note_text, matched_excerpts,
        event_name, event_description,
        include_criteria, exclude_criteria,
    )

    response = await litellm.acompletion(
        model=_build_litellm_model(llm_provider, llm_model),
        messages=[
            {"role": "system", "content": CLASSIFICATION_SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        timeout=60,
        **_connection_kwargs(llm_provider, llm_api_base),
    )

    content = response.choices[0].message.content or ""
    result = _parse_classification_response(content, llm_model)

    if hasattr(response, "usage") and response.usage:
        result.token_usage = {
            "prompt_tokens": getattr(response.usage, "prompt_tokens", 0) or 0,
            "completion_tokens": getattr(response.usage, "completion_tokens", 0) or 0,
            "total_tokens": getattr(response.usage, "total_tokens", 0) or 0,
        }

    return result


async def classify_patient_notes(
    *,
    notes_with_excerpts: list[tuple[str, list[str]]],  # [(note_text, [excerpts]), ...]
    event_name: str,
    event_description: str,
    include_criteria: str,
    exclude_criteria: str,
    llm_provider: str,
    llm_model: str,
    llm_api_base: str | None = None,
    max_concurrent: int = 5,
) -> PatientClassificationResult:
    """Classify all matched notes for a patient concurrently.

    Aggregates per-note results into a patient-level finding.
    Positive if ANY note is positive. Otherwise inconclusive if any inconclusive.
    Otherwise negative.
    """
    if not notes_with_excerpts:
        return PatientClassificationResult(
            label="no_match", score=0.0,
            reasoning="No matched notes to classify.",
        )

    semaphore = asyncio.Semaphore(max_concurrent)

    async def _classify_one(note_text: str, excerpts: list[str]) -> ClassificationResult:
        async with semaphore:
            return await classify_note(
                note_text=note_text,
                matched_excerpts=excerpts,
                event_name=event_name,
                event_description=event_description,
                include_criteria=include_criteria,
                exclude_criteria=exclude_criteria,
                llm_provider=llm_provider,
                llm_model=llm_model,
                llm_api_base=llm_api_base,
            )

    tasks = [_classify_one(text, excerpts) for text, excerpts in notes_with_excerpts]
    note_results = await asyncio.gather(*tasks, return_exceptions=True)

    # Filter out exceptions
    valid_results: list[ClassificationResult] = []
    for r in note_results:
        if isinstance(r, Exception):
            logger.warning("Note classification failed: %s", r)
            valid_results.append(ClassificationResult(
                label="inconclusive", score=0.0,
                reasoning=f"Classification error: {r}",
            ))
        else:
            valid_results.append(r)

    # Aggregate: positive if any positive, inconclusive if any inconclusive, else negative
    total_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    best_positive = None
    has_inconclusive = False

    for r in valid_results:
        for k in total_usage:
            total_usage[k] += r.token_usage.get(k, 0)
        if r.label == "positive":
            if best_positive is None or r.score > best_positive.score:
                best_positive = r
        elif r.label == "inconclusive":
            has_inconclusive = True

    if best_positive:
        return PatientClassificationResult(
            label="positive",
            score=best_positive.score,
            reasoning=best_positive.reasoning,
            note_results=valid_results,
            total_token_usage=total_usage,
        )
    elif has_inconclusive:
        return PatientClassificationResult(
            label="inconclusive",
            score=0.5,
            reasoning="Some notes could not be conclusively classified.",
            note_results=valid_results,
            total_token_usage=total_usage,
        )
    else:
        best_neg = max(valid_results, key=lambda r: r.score) if valid_results else None
        return PatientClassificationResult(
            label="negative",
            score=best_neg.score if best_neg else 0.0,
            reasoning=best_neg.reasoning if best_neg else "No evidence found.",
            note_results=valid_results,
            total_token_usage=total_usage,
        )
