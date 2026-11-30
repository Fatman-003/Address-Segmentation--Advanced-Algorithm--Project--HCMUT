"""Searching package: address dictionary, edit-distance matching, and searcher."""

from src.searching.dictionary import (
    CATEGORIES,
    AddressDictionary,
    DictionaryEntry,
    MatchResult,
    edit_distance,
    edit_similarity,
    normalize_text,
    remove_vietnamese_diacritics,
    strip_prefix,
)
from src.searching.searcher import DEFAULT_THRESHOLDS, match_span, search_address

__all__ = [
    "CATEGORIES",
    "DEFAULT_THRESHOLDS",
    "AddressDictionary",
    "DictionaryEntry",
    "MatchResult",
    "edit_distance",
    "edit_similarity",
    "match_span",
    "normalize_text",
    "remove_vietnamese_diacritics",
    "search_address",
    "strip_prefix",
]
