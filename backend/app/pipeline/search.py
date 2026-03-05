"""Deterministic note search engine for the agentic pipeline.

Runs keyword + regex matching on clinical notes. Returns evidence matches
with character offsets for highlighting. No LLM calls — pure compute.
"""

import logging
import multiprocessing
import re
from concurrent.futures import ProcessPoolExecutor, TimeoutError as FuturesTimeoutError
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

REGEX_TIMEOUT_SECONDS = 2


@dataclass
class SearchMatch:
    """A single search match within a note."""
    note_id: str
    text: str
    start_pos: int
    end_pos: int
    match_source: str  # "keyword", "regex", "exclusion_match"
    match_pattern: str | None = None


@dataclass
class NoteSearchResult:
    """Aggregated search result for a single note."""
    note_id: str
    matches: list[SearchMatch] = field(default_factory=list)
    excluded: bool = False


def _keyword_matches(text: str, keywords: list[str]) -> list[tuple[int, int, str]]:
    """Find all keyword matches (case-insensitive, word boundary)."""
    results = []
    for kw in keywords:
        pattern = re.compile(r'\b' + re.escape(kw) + r'\b', re.IGNORECASE)
        for m in pattern.finditer(text):
            results.append((m.start(), m.end(), kw))
    return results


def _do_regex_search(args: tuple[str, str]) -> list[tuple[int, int]]:
    """Execute regex search in a subprocess (must be top-level for pickling)."""
    pattern, text = args
    compiled = re.compile(pattern, re.IGNORECASE)
    return [(m.start(), m.end()) for m in compiled.finditer(text)]


def _regex_matches_with_timeout(
    text: str, pattern: str, timeout: float = REGEX_TIMEOUT_SECONDS
) -> list[tuple[int, int]]:
    """Run a regex with timeout protection against catastrophic backtracking.

    Uses a subprocess via ProcessPoolExecutor so the GIL doesn't prevent
    timeout from working on CPU-bound regex patterns.
    """
    ctx = multiprocessing.get_context("fork")
    executor = ProcessPoolExecutor(max_workers=1, mp_context=ctx)
    future = executor.submit(_do_regex_search, (pattern, text))
    try:
        result = future.result(timeout=timeout)
    except FuturesTimeoutError:
        logger.warning("Regex timed out after %ss: %s", timeout, pattern[:100])
        executor.shutdown(wait=False, cancel_futures=True)
        return []
    except re.error as e:
        logger.warning("Invalid regex pattern: %s — %s", pattern, e)
        executor.shutdown(wait=False)
        return []
    except Exception as e:
        logger.warning("Regex execution failed: %s — %s", pattern, e)
        executor.shutdown(wait=False)
        return []
    else:
        executor.shutdown(wait=False)
        return result


def _has_exclusion_match(text: str, exclusion_patterns: list[str]) -> bool:
    """Check if any exclusion pattern matches the text."""
    for pat in exclusion_patterns:
        try:
            if re.search(pat, text, re.IGNORECASE):
                return True
        except re.error:
            continue
    return False


def search_patient_notes(
    notes: list,
    *,
    keywords: list[str],
    regex_patterns: list[str],
    exclusion_patterns: list[str],
) -> list[SearchMatch]:
    """Search a patient's notes using keywords and regex patterns.

    Args:
        notes: List of note objects with .id and .text attributes.
        keywords: Case-insensitive keyword search terms.
        regex_patterns: Regex patterns for flexible matching.
        exclusion_patterns: Patterns that indicate false positives — notes
            matching these are excluded from results.

    Returns:
        List of SearchMatch objects with character offsets for each match.
        Notes that match an exclusion pattern are excluded entirely.
    """
    all_matches: list[SearchMatch] = []

    for note in notes:
        note_id = note.id
        text = note.text

        if not text:
            continue

        # Check exclusions first
        if _has_exclusion_match(text, exclusion_patterns):
            continue

        note_matches: list[SearchMatch] = []

        # Keyword matching
        for start, end, kw in _keyword_matches(text, keywords):
            note_matches.append(SearchMatch(
                note_id=note_id,
                text=text[start:end],
                start_pos=start,
                end_pos=end,
                match_source="keyword",
                match_pattern=kw,
            ))

        # Regex matching
        for pattern in regex_patterns:
            for start, end in _regex_matches_with_timeout(text, pattern):
                note_matches.append(SearchMatch(
                    note_id=note_id,
                    text=text[start:end],
                    start_pos=start,
                    end_pos=end,
                    match_source="regex",
                    match_pattern=pattern,
                ))

        all_matches.extend(note_matches)

    return all_matches
