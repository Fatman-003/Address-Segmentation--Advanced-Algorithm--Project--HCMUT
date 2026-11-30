"""Address searcher: resolves segmented address spans to canonical DB values.

Public entry point required by ``contract.md`` and ``src/main.py``:
    search_address(segmented: dict, index: object) -> dict[str, str | None]

Compatible with both ``src.database.builder.AddressIndex`` (compressed WordTrie
with ``exact_lookup`` returning ``tuple[str, ...]`` and ``entries(category)``)
and ``src.searching.dictionary.AddressDictionary``.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
import re
from typing import Mapping, Sequence

from src.searching.dictionary import (
    CATEGORIES,
    Category,
    MatchResult,
    edit_similarity,
    normalize_text,
    strip_prefix,
)

DEFAULT_THRESHOLDS: dict[Category, float] = {
    "street": 0.70,
    "ward": 0.65,
    "province": 0.65,
}

_HOUSE_NUMBER_RE = re.compile(r"^\d+[a-z]?(?:/\d+[a-z]?)*$")
_NOISY_ALLEY_CODE_RE = re.compile(r"^(?:[a-z]?\d+[\w/]*|[a-z])$")
_ALLEY_WORDS = ("ngach", "hem", "ngo", "kiet", "hom")
_STREET_ANCHOR_WORDS = ("duong", "pho")
_FUZZY_SINGLE_PREFIXES: dict[Category, tuple[str, ...]] = {
    "province": ("tinh",),
    "ward": ("phuong",),
    "street": ("duong", "pho"),
}

# Common Vietnamese query shorthands mapped to normalized search keys (outputs still come strictly from index).
_SHORTHAND_EXPANSIONS: dict[Category, dict[str, tuple[str, ...]]] = {
    "province": {
        "hcm": ("ho chi minh",),
        "tphcm": ("ho chi minh",),
        "tp hcm": ("ho chi minh",),
        "sai gon": ("ho chi minh",),
        "saigon": ("ho chi minh",),
        "sg": ("ho chi minh",),
        "hn": ("ha noi",),
        "tp hn": ("ha noi",),
        "hp": ("hai phong",),
        "tp hp": ("hai phong",),
        "dn": ("da nang",),
        "tp dn": ("da nang",),
        "ct": ("can tho",),
        "tp ct": ("can tho",),
        "tth": ("thua thien hue", "hue"),
        "tt hue": ("thua thien hue", "hue"),
        "brvt": ("ba ria vung tau",),
        "ba ria": ("ba ria vung tau",),
    },
    "ward": {
        "tnpa": ("tang nhon phu a",),
        "tnpb": ("tang nhon phu b",),
    },
    "street": {
        "cmt8": ("cach mang thang 8", "cach mang thang tam"),
        "cach mang thang tam": ("cach mang thang 8",),
        "cach mang thang 8": ("cach mang thang tam",),
        "3 thang 2": ("3/2",),
        "ba thang hai": ("3/2",),
        "2 thang 9": ("2/9",),
        "hai thang chin": ("2/9",),
        "30 thang 4": ("30/4",),
        "ba muoi thang tu": ("30/4",),
        "19 thang 5": ("19/5",),
        "26 thang 3": ("26/3",),
        "xvnt": ("xo viet nghe tinh",),
        "xlhn": ("xa lo ha noi",),
        "ntmk": ("nguyen thi minh khai",),
        "nkkn": ("nam ky khoi nghia",),
        "dbp": ("dien bien phu",),
        "lhp": ("le hong phong",),
        "nvl": ("nguyen van linh",),
        "hvt": ("hoang van thu",),
    },
}


@dataclass(frozen=True, slots=True)
class _PreparedCategoryIndex:
    entries: tuple[tuple[str, str, int, str, int], ...]
    norm_exact: dict[str, tuple[str, ...]]


_PREPARED_CACHE: dict[tuple[int, Category], _PreparedCategoryIndex] = {}


def _bounded_edit_distance(a: str, b: str, max_dist: int) -> int:
    """Levenshtein distance with early exit once every cell in a row exceeds ``max_dist``."""
    if a == b:
        return 0
    la, lb = len(a), len(b)
    if abs(la - lb) > max_dist:
        return max_dist + 1
    if la == 0:
        return lb
    if lb == 0:
        return la
    if la < lb:
        a, b = b, a
        la, lb = lb, la

    prev = list(range(lb + 1))
    for i, ca in enumerate(a, start=1):
        curr = [i]
        row_min = i
        for j, cb in enumerate(b, start=1):
            cost = 0 if ca == cb else 1
            val = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[-1]


def _exact_lookup(index: object, category: Category, text: str) -> list[str]:
    """Query exact matches from either AddressIndex or AddressDictionary."""
    if hasattr(index, "exact_lookup"):
        return list(index.exact_lookup(category, text))
    if hasattr(index, "lookup_exact"):
        return [m.canonical for m in index.lookup_exact(text, category)]
    raise TypeError("Index must provide exact_lookup(field, text) or lookup_exact(query, category)")


def _prepared_index(index: object, category: Category) -> _PreparedCategoryIndex:
    """Build and cache normalized entries + O(1) punctuation/compact exact map per index."""
    if not hasattr(index, "entries"):
        raise TypeError("Index must provide entries(category)")
    cache_key = (id(index), category)
    cached = _PREPARED_CACHE.get(cache_key)
    if cached is not None:
        return cached
    if len(_PREPARED_CACHE) > 64:
        _PREPARED_CACHE.clear()

    prepared_list: list[tuple[str, str, int, str, int]] = []
    exact_buckets: dict[str, list[str]] = defaultdict(list)

    for entry in index.entries(category):
        canonical = entry.canonical
        full_norm = normalize_text(canonical)
        core_norm = strip_prefix(full_norm, category)
        if not core_norm:
            continue
        compact_core = core_norm.replace(" ", "")
        prepared_list.append((canonical, core_norm, len(core_norm), compact_core, len(compact_core)))

        for key in (full_norm, core_norm, full_norm.replace(" ", ""), compact_core):
            if key:
                exact_buckets[key].append(canonical)

    prepared = _PreparedCategoryIndex(
        entries=tuple(prepared_list),
        norm_exact={k: tuple(dict.fromkeys(v)) for k, v in exact_buckets.items()},
    )
    _PREPARED_CACHE[cache_key] = prepared
    return prepared


def _strip_leading_house_number(normalized_text: str) -> str:
    """Drop a leading house number when followed by a street name (preserves bare ``3/2``)."""
    tokens = normalized_text.split()
    if len(tokens) >= 2 and _HOUSE_NUMBER_RE.match(tokens[0]):
        return " ".join(tokens[1:])
    return normalized_text


def _strip_noisy_alley_and_street_prefix(normalized_text: str) -> str | None:
    """Strip noisy alley blocks such as ``ngach 32/36 ho ...`` or ``hem u55e19/14 pho ...``."""
    tokens = normalized_text.split()
    if len(tokens) < 3:
        return None
    if max(edit_similarity(tokens[0], w) for w in _ALLEY_WORDS) < 0.75:
        return None

    for idx in range(1, min(len(tokens) - 1, 4)):
        tok = tokens[idx]
        if (
            tok in _STREET_ANCHOR_WORDS
            or tok == "ho"
            or max(edit_similarity(tok, w) for w in _STREET_ANCHOR_WORDS) >= 0.75
        ):
            rest = " ".join(tokens[idx + 1 :]).strip()
            if rest:
                return rest

    if _NOISY_ALLEY_CODE_RE.match(tokens[1]):
        rest = " ".join(tokens[2:]).strip()
        if rest:
            return rest
    return None


def _strip_noisy_admin_prefix(normalized_text: str, category: Category) -> list[str]:
    """Generate candidate strings after stripping OCR-corrupted administrative prefixes."""
    tokens = normalized_text.split()
    if len(tokens) < 2:
        return []

    extra: list[str] = []

    if category == "province":
        if len(tokens) >= 3 and edit_similarity(f"{tokens[0]} {tokens[1]}", "thanh pho") >= 0.65:
            extra.append(" ".join(tokens[2:]))
        if edit_similarity(tokens[0], "thanh") >= 0.75 and tokens[1].startswith("pho") and len(tokens[1]) > 3:
            extra.append(" ".join([tokens[1][3:], *tokens[2:]]))

    if category == "street":
        alley_stripped = _strip_noisy_alley_and_street_prefix(normalized_text)
        if alley_stripped:
            extra.append(alley_stripped)
        if tokens[0].startswith("duong") and len(tokens[0]) > 5:
            tail = tokens[0][5:]
            extra.append(" ".join([tail, *tokens[1:]]))
            if len(tail) > 2:
                extra.append(" ".join([tail[1:], *tokens[1:]]))

    for prefix in _FUZZY_SINGLE_PREFIXES[category]:
        min_sim = 0.75 if prefix == "tinh" else 0.65
        if tokens[0] != prefix and edit_similarity(tokens[0], prefix) >= min_sim:
            rest = " ".join(tokens[1:]).strip()
            if rest:
                extra.append(rest)

    return [c for c in dict.fromkeys(extra) if c and c != normalized_text]


def _expand_shorthands(candidates: Sequence[str], category: Category) -> list[str]:
    """Append standard Vietnamese shorthand expansions (e.g. ``tp hcm`` -> ``ho chi minh``)."""
    expansions = _SHORTHAND_EXPANSIONS[category]
    out: list[str] = list(candidates)
    for cand in list(candidates):
        for lookup_key in (cand, cand.replace(" ", "")):
            for expanded in expansions.get(lookup_key, ()):
                if expanded not in out:
                    out.append(expanded)
    return out


def _query_candidates(raw_text: str, category: Category) -> tuple[list[str], list[str]]:
    """Return (primary_candidates, fallback_noisy_candidates) for ``raw_text``."""
    norm = normalize_text(raw_text)
    if not norm:
        return [], []

    stripped = strip_prefix(norm, category)
    primary: list[str] = [norm]
    if stripped and stripped not in primary:
        primary.append(stripped)

    if category == "street":
        for base in list(primary):
            no_house = _strip_leading_house_number(base)
            if no_house and no_house not in primary:
                primary.append(no_house)
                re_stripped = strip_prefix(no_house, category)
                if re_stripped and re_stripped not in primary:
                    primary.append(re_stripped)

    primary = _expand_shorthands(primary, category)

    noisy: list[str] = []
    roots = [primary[-1]] if primary[-1] == norm else [primary[-1], norm]
    for base in roots:
        for cand in _strip_noisy_admin_prefix(base, category):
            if cand not in primary and cand not in noisy:
                noisy.append(cand)
            if category == "street":
                no_house = _strip_leading_house_number(cand)
                if no_house and no_house not in primary and no_house not in noisy:
                    noisy.append(no_house)

    noisy = [c for c in _expand_shorthands(noisy, category) if c not in primary]
    return primary, noisy


def _resolve_exact_collision(matches: Sequence[str], raw_text: str) -> str | None:
    """Resolve multiple exact matches only if the query uniquely matches one full canonical name."""
    if not matches:
        return None
    if len(matches) == 1:
        return matches[0]
    norm_raw = normalize_text(raw_text)
    full_hits = [m for m in matches if normalize_text(m) == norm_raw]
    if len(full_hits) == 1:
        return full_hits[0]
    return None


def _lookup_exact_any(
    index: object,
    prepared: _PreparedCategoryIndex,
    category: Category,
    cand: str,
) -> list[str]:
    """Query Trie exact_lookup first, then punctuation/compact-normalized index entries."""
    direct = _exact_lookup(index, category, cand)
    if direct:
        return direct
    for key in (cand, cand.replace(" ", "")):
        hits = prepared.norm_exact.get(key)
        if hits:
            return list(hits)
    return []


def _best_edit_match(
    query_key: str,
    category: Category,
    prepared: _PreparedCategoryIndex,
    threshold: float,
    min_score: float = 0.0,
) -> MatchResult | None:
    """Find the single highest edit-similarity entry >= ``threshold`` with bounded DP pruning."""
    if not query_key:
        return None

    q_len = len(query_key)
    q_spaces = query_key.count(" ")
    q_compact = query_key.replace(" ", "")
    qc_len = len(q_compact)

    best_score = max(threshold, min_score)
    best_canonical: str | None = None
    tie_count = 0

    for canonical, target, t_len, t_compact, tc_len in prepared.entries:
        max_len = q_len if q_len >= t_len else t_len
        len_bound = 1.0 - abs(q_len - t_len) / max_len

        allow_compact = q_spaces < (t_len - tc_len)
        max_clen = qc_len if qc_len >= tc_len else tc_len
        compact_bound = (1.0 - abs(qc_len - tc_len) / max_clen) if allow_compact else 0.0

        if len_bound < best_score and compact_bound < best_score:
            continue

        score = 0.0
        if len_bound >= best_score:
            max_edits = int((1.0 - best_score) * max_len + 1e-9)
            dist = _bounded_edit_distance(query_key, target, max_edits)
            if dist <= max_edits:
                score = 1.0 - dist / max_len

        if allow_compact and compact_bound >= best_score and compact_bound > score:
            max_cedits = int((1.0 - max(best_score, score)) * max_clen + 1e-9)
            cdist = _bounded_edit_distance(q_compact, t_compact, max_cedits)
            if cdist <= max_cedits:
                cscore = 1.0 - cdist / max_clen
                if cscore > score:
                    score = cscore

        if score < threshold:
            continue
        if score > best_score or best_canonical is None:
            best_score = score
            best_canonical = canonical
            tie_count = 1
        elif score == best_score:
            tie_count += 1

    if best_canonical is None:
        return None
    if tie_count > 1 and best_score < 0.99:
        return None
    return MatchResult(
        canonical=best_canonical,
        category=category,
        score=round(best_score, 6),
        method="edit",
    )


def match_span(
    text: str,
    category: Category,
    index: object,
    *,
    threshold: float | None = None,
) -> MatchResult | None:
    """Match one text span against ``index`` for ``category`` using exact lookup then Edit Distance."""
    if not text or not text.strip():
        return None

    cutoff = DEFAULT_THRESHOLDS[category] if threshold is None else threshold
    primary, noisy = _query_candidates(text, category)
    if not primary:
        return None

    prepared = _prepared_index(index, category)

    # 1. Exact lookup on clean/primary candidates (including shorthand expansions).
    for cand in primary:
        matches = _lookup_exact_any(index, prepared, category, cand)
        if matches:
            resolved = _resolve_exact_collision(matches, text)
            if resolved is not None:
                return MatchResult(canonical=resolved, category=category, score=1.0, method="exact")
            return None

    # 2. Exact lookup on noisy-prefix-stripped candidates.
    for cand in noisy:
        matches = _lookup_exact_any(index, prepared, category, cand)
        if matches:
            resolved = _resolve_exact_collision(matches, cand)
            if resolved is not None:
                return MatchResult(canonical=resolved, category=category, score=1.0, method="exact")

    # 3. Fuzzy Edit Distance fallback.
    best: MatchResult | None = None
    fuzzy_keys = list(dict.fromkeys([*noisy, primary[-1]]))
    for key in fuzzy_keys:
        if len(key) < 2 and category != "ward":
            continue
        current_best = best.score if best is not None else 0.0
        candidate = _best_edit_match(key, category, prepared, cutoff, min_score=current_best)
        if candidate is not None and (best is None or candidate.score > best.score):
            best = candidate
            if best.score >= 0.90:
                break
    return best


def _fallback_spans_from_raw(raw_address: str) -> list[dict[str, str]]:
    """Recover coarse spans from ``raw_address`` if segmentation emitted no spans."""
    cleaned = raw_address.strip()
    if not cleaned:
        return []
    if "," in cleaned:
        parts = [p.strip() for p in cleaned.split(",") if p.strip()]
        if len(parts) >= 3:
            return [
                {"field": "street", "text": parts[0]},
                {"field": "ward", "text": parts[1]},
                {"field": "province", "text": parts[-1]},
            ]
        if len(parts) == 2:
            return [
                {"field": "street", "text": parts[0]},
                {"field": "province", "text": parts[1]},
            ]
    return [{"field": "unknown", "text": cleaned}]


def search_address(
    segmented: Mapping[str, object],
    index: object,
    *,
    thresholds: Mapping[Category, float] | None = None,
) -> dict[str, str | None]:
    """Resolve segmented address spans against ``index`` into canonical street/ward/province."""
    if not isinstance(segmented, Mapping):
        raise TypeError("segmented must be a mapping (see contract.md)")

    active_thresholds = dict(DEFAULT_THRESHOLDS)
    if thresholds:
        for cat in CATEGORIES:
            if cat in thresholds:
                active_thresholds[cat] = float(thresholds[cat])

    raw_address = segmented.get("raw_address")
    raw_spans = segmented.get("spans")
    spans: list[Mapping[str, object]] = (
        [s for s in raw_spans if isinstance(s, Mapping)]
        if isinstance(raw_spans, Sequence) and not isinstance(raw_spans, (str, bytes))
        else []
    )

    if not spans and isinstance(raw_address, str) and raw_address.strip():
        spans = _fallback_spans_from_raw(raw_address)

    best_by_field: dict[Category, MatchResult | None] = {cat: None for cat in CATEGORIES}
    texts_by_field: dict[Category, list[str]] = {cat: [] for cat in CATEGORIES}
    unknown_texts: list[str] = []

    for span in spans:
        field = span.get("field")
        text = span.get("text")
        if not isinstance(text, str) or not text.strip():
            continue
        if field in CATEGORIES:
            cat: Category = field  # type: ignore[assignment]
            texts_by_field[cat].append(text)
            match = match_span(text, cat, index, threshold=active_thresholds[cat])
            current = best_by_field[cat]
            if match is not None and (current is None or match.score > current.score):
                best_by_field[cat] = match
        elif field == "unknown":
            unknown_texts.append(text)

    # Recovery 1: reversed address direction (province placed in street span and street in province span).
    if (
        best_by_field["street"] is None
        and best_by_field["province"] is None
        and texts_by_field["street"]
        and texts_by_field["province"]
    ):
        swapped_prov = match_span(
            texts_by_field["street"][0], "province", index, threshold=active_thresholds["province"]
        )
        swapped_street = match_span(
            texts_by_field["province"][0], "street", index, threshold=active_thresholds["street"]
        )
        if swapped_prov is not None:
            best_by_field["province"] = swapped_prov
        if swapped_street is not None:
            best_by_field["street"] = swapped_street

    # Recovery 2: single unmatched span (e.g. "HoChiMinh" placed in street by short-text fallback).
    if len(spans) == 1 and all(v is None for v in best_by_field.values()):
        only_text = spans[0].get("text")
        if isinstance(only_text, str) and only_text.strip():
            unknown_texts.append(only_text)

    for text in unknown_texts:
        missing = [cat for cat in ("province", "ward", "street") if best_by_field[cat] is None]
        if not missing:
            break
        best_unknown: MatchResult | None = None
        for cat in missing:
            match = match_span(text, cat, index, threshold=active_thresholds[cat])
            if match is not None and (best_unknown is None or match.score > best_unknown.score):
                best_unknown = match
        if best_unknown is not None:
            best_by_field[best_unknown.category] = best_unknown

    return {
        "street": best_by_field["street"].canonical if best_by_field["street"] else None,
        "ward": best_by_field["ward"].canonical if best_by_field["ward"] else None,
        "province": best_by_field["province"].canonical if best_by_field["province"] else None,
    }
