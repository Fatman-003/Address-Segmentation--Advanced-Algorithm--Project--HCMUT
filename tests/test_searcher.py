from dataclasses import dataclass
from pathlib import Path
import time
import unittest

from src.searching.dictionary import AddressDictionary, normalize_text, strip_prefix
from src.searching.searcher import DEFAULT_THRESHOLDS, match_span, search_address

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"


@dataclass(frozen=True, slots=True)
class _MockDatabaseEntry:
    canonical: str
    category: str
    normalized: str


class _MockThienAddressIndex:
    """Strictly mimics commit 880ace8 src.database.builder.AddressIndex.

    No aliases, no prefix stripping, punctuation preserved in normalized keys,
    and exact_lookup returns tuple[str, ...].
    """

    def __init__(self, dictionary: AddressDictionary) -> None:
        import unicodedata

        def _db_norm(text: str) -> str:
            folded = text.casefold().replace("đ", "d")
            decomposed = unicodedata.normalize("NFD", folded)
            unaccented = "".join(c for c in decomposed if unicodedata.category(c) != "Mn")
            return " ".join(unaccented.split())

        self._db_norm = _db_norm
        self._entries = {}
        self._exact: dict[str, dict[str, list[str]]] = {}
        for cat in ("street", "ward", "province"):
            cat_entries = []
            exact_map: dict[str, list[str]] = {}
            for e in dictionary.entries(cat):
                key = _db_norm(e.canonical)
                cat_entries.append(_MockDatabaseEntry(e.canonical, e.category, key))
                exact_map.setdefault(key, []).append(e.canonical)
            self._entries[cat] = tuple(cat_entries)
            self._exact[cat] = exact_map

    def exact_lookup(self, field: str, text: str) -> tuple[str, ...]:
        return tuple(self._exact[field].get(self._db_norm(text), ()))

    def entries(self, category: str):
        return self._entries[category]


def _comma_segmented(raw_address: str) -> dict[str, object]:
    parts = [p.strip() for p in raw_address.split(",")]
    return {
        "raw_address": raw_address,
        "spans": [
            {"field": "street", "text": parts[0]},
            {"field": "ward", "text": parts[1]},
            {"field": "province", "text": parts[2]},
        ],
    }


class TestSearcher(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.dictionary = AddressDictionary.from_directory(DATA_DIR)
        cls.thien_index = _MockThienAddressIndex(cls.dictionary)

    def test_contract_schema_and_empty_input(self):
        with self.assertRaises(TypeError):
            search_address("not a dict", self.thien_index)  # type: ignore[arg-type]

        empty = search_address({"raw_address": "", "spans": []}, self.thien_index)
        self.assertEqual(empty, {"street": None, "ward": None, "province": None})

    def test_examples_and_house_numbers_preserve_numeric_streets(self):
        seg1 = {
            "raw_address": "53 Nguyen Thi Minh Khai P Ben Thanh TP HCM",
            "spans": [
                {"field": "street", "text": "53 Nguyen Thi Minh Khai"},
                {"field": "ward", "text": "P Ben Thanh"},
                {"field": "province", "text": "TP HCM"},
            ],
        }
        self.assertEqual(
            search_address(seg1, self.thien_index),
            {"street": "Nguyễn Thị Minh Khai", "ward": "Bến Thành", "province": "Hồ Chí Minh"},
        )

        seg_numeric = {
            "raw_address": "3/2, P. 1, Hà Nội",
            "spans": [
                {"field": "street", "text": "3/2"},
                {"field": "ward", "text": "P. 1"},
                {"field": "province", "text": "Hà Nội"},
            ],
        }
        self.assertEqual(
            search_address(seg_numeric, self.thien_index),
            {"street": "3/2", "ward": "1", "province": "Hà Nội"},
        )

    def test_noisy_ocr_sample_sheet_cases(self):
        cases = [
            (
                "Ngách 32/36 hố An Dương, Phường Hồng Hà, ễThành phố Hà Nội",
                {"street": "An Dương", "ward": "Hồng Hà", "province": "Hà Nội"},
            ),
            (
                "Phố Tâyớ4, Xã Nghĩi rụ, Tinh õưng Yên",
                {"street": "Tây 4", "ward": "Nghĩa Trụ", "province": "Hưng Yên"},
            ),
            (
                "Hom 70 TrầnDHưng Đạo, Phượng Nink Kiều, Thàn phốCần Thơ",
                {"street": "Trần Hưng Đạo", "ward": "Ninh Kiều", "province": "Cần Thơ"},
            ),
            (
                "Nguyễn Đình Chiểu, Pường huận Hóa, Thành Jhố Huế",
                {"street": "Nguyễn Đình Chiểu", "ward": "Thuận Hóa", "province": "Huế"},
            ),
            (
                "Hẻm e Cách Mạng Tháng 8, Phường Cáiể Kế, Thành phố Cần Thèo",
                {"street": "Cách Mạng Tháng 8", "ward": "Cái Khế", "province": "Cần Thơ"},
            ),
            (
                "Dương Vân Nga, Phườnãg Bắc Nha Trang, Tinh KháMh Hòa",
                {"street": "Dương Vân Nga", "ward": "Bắc Nha Trang", "province": "Khánh Hòa"},
            ),
            (
                "Đường C1, Phỳờn RHải Châu, Thành phố Đà Nẵng",
                {"street": "C1", "ward": "Hải Châu", "province": "Đà Nẵng"},
            ),
            (
                "Đọường ặng Dèng, hường Quang Trung, Tinh Thanh Hóa",
                {"street": "Đặng Dung", "ward": "Quang Trung", "province": "Thanh Hóa"},
            ),
            (
                "Đuềng Nguyễn Biểu, Phường Đồng H, Tinh QuỡngTrị",
                {"street": "Nguyễn Biểu", "ward": None, "province": "Quảng Trị"},
            ),
            (
                "Hẻm ứ55è19/14 Phố Gia Thượng, Phường Bồ Đề, Từhành phố Hà Nội",
                {"street": "Gia Thượng", "ward": "Bồ Đề", "province": "Hà Nội"},
            ),
            (
                "ū Thị Đức, Phườngeng Quy Nhơn, Tinf Gia Lai",
                {"street": None, "ward": "Quy Nhơn", "province": "Gia Lai"},
            ),
            (
                "ĐườngbTôn Kức Thắnăg, Phường Đoàn uKế, Tinh Lai ahâu",
                {"street": "Tôn Đức Thắng", "ward": "Đoàn Kết", "province": "Lai Châu"},
            ),
            (
                "Đường Nguyễn Văn Cừ, Phựờng Móng Ci ổ, Tinh uQuảng Ninớ",
                {"street": "Nguyễn Văn Cừ", "ward": "Móng Cái 2", "province": "Quảng Ninh"},
            ),
            (
                "Phố Thiện Nhân, Phưnkg Tân ưng, Thành phbố Hảiự Phòng",
                {"street": "Thiện Nhân", "ward": "Tân Hưng", "province": "Hải Phòng"},
            ),
            (
                "Ngõ 97 Đường Gia Thượng, hượg Việt Hưng, Thành phố òàēNội",
                {"street": "Gia Thượng", "ward": "Việt Hưng", "province": "Hà Nội"},
            ),
        ]

        for raw, expected in cases:
            with self.subTest(raw=raw):
                self.assertEqual(search_address(_comma_segmented(raw), self.thien_index), expected)
                self.assertEqual(search_address(_comma_segmented(raw), self.dictionary), expected)

    def test_ambiguous_collision_and_unknown_rejection(self):
        custom = AddressDictionary.from_lists(
            wards=("Phường Tân Phú", "Xã Tân Phú"),
            provinces=("Hà Nội",),
        )
        self.assertEqual(match_span("Phường Tân Phú", "ward", custom).canonical, "Phường Tân Phú")  # type: ignore[union-attr]
        self.assertIsNone(match_span("Tân Phú", "ward", custom))
        self.assertIsNone(match_span("XYZ12345", "street", self.thien_index))

    def test_unknown_spans_and_empty_spans_fallback_to_raw_address(self):
        raw = "53 Nam Ky Khoi Nghia, Phuong Ben Thanh, Thanh pho Ho Chi Minh"
        res_empty_spans = search_address({"raw_address": raw, "spans": []}, self.thien_index)
        self.assertEqual(
            res_empty_spans,
            {"street": "Nam Kỳ Khởi Nghĩa", "ward": "Bến Thành", "province": "Hồ Chí Minh"},
        )

        res_unknown = search_address(
            {
                "raw_address": "53 Nguyễn Trãi, Hà Nội",
                "spans": [
                    {"field": "street", "text": "53 Nguyễn Trãi"},
                    {"field": "unknown", "text": "Hà Nội"},
                ],
            },
            self.thien_index,
        )
        self.assertEqual(res_unknown, {"street": "Nguyễn Trãi", "ward": None, "province": "Hà Nội"})

    def test_shorthands_reversed_addresses_and_single_province_with_strict_trie_index(self):
        # Shorthands work even when AddressIndex has no aliases.json support (880ace8)
        self.assertEqual(
            search_address(
                {
                    "raw_address": "123 CMT8, P. 1, TP.HCM",
                    "spans": [
                        {"field": "street", "text": "123 CMT8"},
                        {"field": "ward", "text": "P. 1"},
                        {"field": "province", "text": "TP.HCM"},
                    ],
                },
                self.thien_index,
            ),
            {"street": "Cách Mạng Tháng 8", "ward": "1", "province": "Hồ Chí Minh"},
        )
        # Reversed address recovery when province ends up in street and street in province
        self.assertEqual(
            search_address(
                {
                    "raw_address": "Thành phố Hồ Chí Minh, Phường Bến Thành, 53 Nguyễn Thị Minh Khai",
                    "spans": [
                        {"field": "street", "text": "Thành phố Hồ Chí Minh"},
                        {"field": "ward", "text": "Phường Bến Thành"},
                        {"field": "province", "text": "53 Nguyễn Thị Minh Khai"},
                    ],
                },
                self.thien_index,
            ),
            {"street": "Nguyễn Thị Minh Khai", "ward": "Bến Thành", "province": "Hồ Chí Minh"},
        )
        # Single province mis-tagged as street recovers cleanly
        self.assertEqual(
            search_address(
                {
                    "raw_address": "HoChiMinh",
                    "spans": [{"field": "street", "text": "HoChiMinh"}],
                },
                self.thien_index,
            ),
            {"street": None, "ward": None, "province": "Hồ Chí Minh"},
        )
        # Punctuated canonicals (hyphen) resolve exactly on strict 880ace8 index
        self.assertEqual(
            match_span("Bà Rịa - Vũng Tàu", "province", self.thien_index).canonical,  # type: ignore[union-attr]
            "Bà Rịa - Vũng Tàu",
        )
        self.assertEqual(
            match_span("BRVT", "province", self.thien_index).canonical,  # type: ignore[union-attr]
            "Bà Rịa - Vũng Tàu",
        )

    def test_latency_within_contract_limits(self):
        samples = [
            _comma_segmented("Ngách 32/36 hố An Dương, Phường Hồng Hà, ễThành phố Hà Nội"),
            _comma_segmented("Hẻm e Cách Mạng Tháng 8, Phường Cáiể Kế, Thành phố Cần Thèo"),
            _comma_segmented("Đọường ặng Dèng, hường Quang Trung, Tinh Thanh Hóa"),
            _comma_segmented("Phố Thiện Nhân, Phưnkg Tân ưng, Thành phbố Hảiự Phòng"),
            {
                "raw_address": "53 Nguyen Thi Minh Khai P Ben Thanh TP HCM",
                "spans": [
                    {"field": "street", "text": "53 Nguyen Thi Minh Khai"},
                    {"field": "ward", "text": "P Ben Thanh"},
                    {"field": "province", "text": "TP HCM"},
                ],
            },
        ]
        # Warm up cache once
        search_address(samples[0], self.thien_index)

        max_s = 0.0
        total_s = 0.0
        iterations = 10
        for _ in range(iterations):
            for seg in samples:
                t0 = time.perf_counter()
                search_address(seg, self.thien_index, thresholds=DEFAULT_THRESHOLDS)
                dt = time.perf_counter() - t0
                total_s += dt
                if dt > max_s:
                    max_s = dt

        mean_s = total_s / (iterations * len(samples))
        self.assertLess(mean_s, 0.01)
        self.assertLess(max_s, 0.1)


if __name__ == "__main__":
    unittest.main()
