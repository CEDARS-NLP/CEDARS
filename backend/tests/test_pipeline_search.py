"""Tests for the deterministic note search engine."""

from dataclasses import dataclass

import pytest

from app.pipeline.search import SearchMatch, search_patient_notes


@dataclass
class FakeNote:
    id: str
    text: str


class TestKeywordSearch:
    def test_finds_keyword_match(self):
        notes = [
            FakeNote(id="n1", text="Patient has troponin elevation and chest pain."),
            FakeNote(id="n2", text="No significant findings today."),
        ]
        results = search_patient_notes(
            notes,
            keywords=["troponin"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert len(results) == 1
        assert results[0].note_id == "n1"
        assert results[0].match_source == "keyword"
        assert results[0].text == "troponin"

    def test_case_insensitive_keyword(self):
        notes = [FakeNote(id="n1", text="TROPONIN was elevated.")]
        results = search_patient_notes(
            notes,
            keywords=["troponin"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert len(results) == 1

    def test_multiple_keywords_multiple_matches(self):
        notes = [
            FakeNote(id="n1", text="Troponin elevated, confirmed MI."),
        ]
        results = search_patient_notes(
            notes,
            keywords=["troponin", "MI"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert len(results) == 2
        sources = {r.match_pattern for r in results}
        assert sources == {"troponin", "MI"}

    def test_multi_word_keyword(self):
        notes = [FakeNote(id="n1", text="Patient has myocardial infarction.")]
        results = search_patient_notes(
            notes,
            keywords=["myocardial infarction"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert len(results) == 1
        assert results[0].text == "myocardial infarction"

    def test_character_offsets_correct(self):
        text = "xyz troponin abc"
        notes = [FakeNote(id="n1", text=text)]
        results = search_patient_notes(
            notes,
            keywords=["troponin"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert results[0].start_pos == 4
        assert results[0].end_pos == 12
        assert text[4:12] == "troponin"


class TestRegexSearch:
    def test_regex_finds_pattern(self):
        notes = [FakeNote(id="n1", text="Troponin I level: 2.4 ng/mL, elevated.")]
        results = search_patient_notes(
            notes,
            keywords=[],
            regex_patterns=[r"troponin.*?\d+\.?\d*\s*ng/mL"],
            exclusion_patterns=[],
        )
        assert len(results) == 1
        assert results[0].match_source == "regex"

    def test_regex_timeout_protection(self):
        """Catastrophic backtracking should not hang."""
        notes = [FakeNote(id="n1", text="a" * 10000)]
        results = search_patient_notes(
            notes,
            keywords=[],
            regex_patterns=[r"(a+)+b"],
            exclusion_patterns=[],
        )
        assert len(results) == 0

    def test_invalid_regex_skipped(self):
        notes = [FakeNote(id="n1", text="test text")]
        results = search_patient_notes(
            notes,
            keywords=["test"],
            regex_patterns=[r"[invalid"],
            exclusion_patterns=[],
        )
        # Keyword should still match even though regex is invalid
        assert len(results) == 1
        assert results[0].match_source == "keyword"


class TestExclusionPatterns:
    def test_exclusion_filters_note(self):
        notes = [
            FakeNote(id="n1", text="Family history of MI."),
            FakeNote(id="n2", text="Confirmed MI with troponin elevation."),
        ]
        results = search_patient_notes(
            notes,
            keywords=["MI"],
            regex_patterns=[],
            exclusion_patterns=["family history"],
        )
        assert len(results) == 1
        assert results[0].note_id == "n2"

    def test_multiple_exclusion_patterns(self):
        notes = [
            FakeNote(id="n1", text="Rule out MI."),
            FakeNote(id="n2", text="Family history of MI."),
            FakeNote(id="n3", text="Confirmed MI."),
        ]
        results = search_patient_notes(
            notes,
            keywords=["MI"],
            regex_patterns=[],
            exclusion_patterns=["rule.?out", "family history"],
        )
        assert len(results) == 1
        assert results[0].note_id == "n3"


class TestEdgeCases:
    def test_empty_notes_list(self):
        results = search_patient_notes(
            [],
            keywords=["troponin"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert results == []

    def test_empty_note_text(self):
        notes = [FakeNote(id="n1", text="")]
        results = search_patient_notes(
            notes,
            keywords=["troponin"],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert results == []

    def test_no_patterns(self):
        notes = [FakeNote(id="n1", text="Some text")]
        results = search_patient_notes(
            notes,
            keywords=[],
            regex_patterns=[],
            exclusion_patterns=[],
        )
        assert results == []

    def test_combined_keyword_and_regex(self):
        notes = [FakeNote(id="n1", text="Troponin I level: 2.4 ng/mL, elevated.")]
        results = search_patient_notes(
            notes,
            keywords=["troponin"],
            regex_patterns=[r"\d+\.?\d*\s*ng/mL"],
            exclusion_patterns=[],
        )
        assert len(results) == 2
        sources = {r.match_source for r in results}
        assert sources == {"keyword", "regex"}
