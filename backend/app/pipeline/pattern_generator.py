"""LLM-powered search pattern generation for the agentic pipeline."""

import json
import logging
import re

import litellm

logger = logging.getLogger(__name__)

PATTERN_GENERATION_PROMPT = """You are a clinical NLP expert. Given a clinical event description, generate search patterns to find relevant mentions in clinical notes.

You must respond ONLY with a JSON object containing:
{
  "keywords": ["list", "of", "keywords"],
  "regex_patterns": ["list of regex patterns"],
  "exclusion_patterns": ["patterns that indicate false positives"]
}

Rules:
- Keywords should be single words or short phrases that appear in clinical notes when this event is documented
- Regex patterns should capture variations in how the event is described (abbreviations, lab values, etc.)
- Exclusion patterns should match text that looks like the event but is NOT (e.g., "family history of", "rule out")
- All patterns should be case-insensitive
- Regex patterns must be valid Python regex syntax
- Include common medical abbreviations and synonyms
- Be thorough but precise — false positives waste clinician time"""


def _build_pattern_prompt(
    event_name: str,
    description: str,
    include_criteria: str,
    exclude_criteria: str,
) -> str:
    return f"""Generate search patterns for the following clinical event:

Event name: {event_name}
Description: {description}
Include criteria: {include_criteria}
Exclude criteria: {exclude_criteria}

Respond with JSON only."""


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


def _validate_regex_patterns(patterns: list[str]) -> list[str]:
    """Filter out invalid regex patterns."""
    valid = []
    for p in patterns:
        try:
            re.compile(p)
            valid.append(p)
        except re.error:
            logger.warning("Invalid regex pattern from LLM, skipping: %s", p)
    return valid


async def generate_search_patterns(
    *,
    event_name: str,
    description: str,
    include_criteria: str,
    exclude_criteria: str,
    llm_provider: str,
    llm_model: str,
    llm_api_base: str | None = None,
) -> dict:
    """Generate search patterns from an event description using an LLM.

    Returns dict with keys: keywords, regex_patterns, exclusion_patterns.
    """
    user_prompt = _build_pattern_prompt(
        event_name, description, include_criteria, exclude_criteria
    )

    response = await litellm.acompletion(
        model=_build_litellm_model(llm_provider, llm_model),
        messages=[
            {"role": "system", "content": PATTERN_GENERATION_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        temperature=0.0,
        timeout=60,
        **_connection_kwargs(llm_provider, llm_api_base),
    )

    content = response.choices[0].message.content or ""
    content = content.strip()

    # Strip markdown code fences if present
    if content.startswith("```"):
        content = re.sub(r"```(?:json)?\s*", "", content)
        content = content.rstrip("`").strip()

    try:
        data = json.loads(content)
    except json.JSONDecodeError:
        match = re.search(r"\{[^}]*\}", content, re.DOTALL)
        if match:
            data = json.loads(match.group())
        else:
            raise ValueError(f"Failed to parse LLM response as JSON: {content[:200]}")

    keywords = data.get("keywords", [])
    regex_patterns = _validate_regex_patterns(data.get("regex_patterns", []))
    exclusion_patterns = _validate_regex_patterns(data.get("exclusion_patterns", []))

    if not keywords and not regex_patterns:
        raise ValueError("LLM generated no usable search patterns")

    return {
        "keywords": keywords,
        "regex_patterns": regex_patterns,
        "exclusion_patterns": exclusion_patterns,
    }
