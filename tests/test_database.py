import csv
import io
import json
from pathlib import Path
import random
import tempfile
import unicodedata
import unittest
from unittest.mock import patch

from src.database import DatabaseEntry, build_index
from src.database.normalizer import CATEGORIES, normalize_key
from src.database.trie import WordTrie


class DatabaseTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        for category in CATEGORIES:
            self.write(category, [])

    def write(self, category, names):
        with (self.directory / f"{category}.csv").open("w", encoding="utf-8-sig", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(["canonical"])
            writer.writerows((name,) for name in names)

    def test_normalization_folds_accents_preserves_canonical_and_punctuation(self):
        name = "Nguy\u1ec5n Th\u1ecb \u0110\u1ecbnh"
        self.write("street", [name, "3/2", "A-B"])
        index = build_index(self.directory)
        self.assertEqual(index.exact_lookup("street", "  " + name.upper().replace(" ", "\t  ") + " "), (name,))
        self.assertEqual(index.exact_lookup("street", "Nguyen Thi Dinh"), (name,))
        self.assertEqual(index.entries("street")[0].normalized, "nguyen thi dinh")
        for query in (name.replace(" ", ""), "3 / 2", "A B", "Nguy"):
            self.assertEqual(index.exact_lookup("street", query), ())
        self.assertEqual(index.exact_lookup("street", "3/2"), ("3/2",))

    def test_unicode_nfc_nfd_and_casefold(self):
        name = "H\u00e0 N\u1ed9i"
        self.write("province", [name, "Stra\u00dfe"])
        index = build_index(self.directory)
        self.assertEqual(index.exact_lookup("province", unicodedata.normalize("NFD", name)), (name,))
        self.assertEqual(index.exact_lookup("province", "STRASSE"), ("Stra\u00dfe",))
        self.assertEqual(index.exact_lookup("province", "Ha Noi"), (name,))
        self.assertEqual(normalize_key(unicodedata.normalize("NFD", name)), "ha noi")
        self.assertEqual(normalize_key("ĐẶNG Đặng dang"), "dang dang dang")

    def test_accent_collisions_retain_all_canonicals(self):
        names = ["Nguyễn Thị Định", "Nguyễn Thị Đinh"]
        self.write("street", names + [names[0]])
        index = build_index(self.directory)
        for query in ("nguyen thi dinh", *names):
            self.assertEqual(index.exact_lookup("street", query), tuple(names))
        self.assertEqual(len(index.entries("street")), 2)

    def test_accented_and_unaccented_queries_in_all_categories(self):
        cases = (("street", "Nguyễn Trãi", "Nguyen Trai"),
                 ("ward", "Bến Thành", "Ben Thanh"),
                 ("province", "Cao Bằng", "cao bang"))
        for category, canonical, query in cases:
            self.write(category, [canonical])
        index = build_index(self.directory)
        for category, canonical, query in cases:
            self.assertEqual(index.exact_lookup(category, query), (canonical,))
            self.assertEqual(index.exact_lookup(category, canonical), (canonical,))
            self.assertEqual(index.entries(category)[0].canonical, canonical)
            self.assertEqual(index.entries(category)[0].normalized, query.casefold())

    def test_only_identical_canonicals_are_deduplicated(self):
        names = ["Alpha", "ALPHA", "Alpha", " Alpha "]
        self.write("street", names)
        index = build_index(self.directory)
        self.assertEqual(index.exact_lookup("street", "alpha"), ("Alpha", "ALPHA", " Alpha "))
        self.assertEqual(len(index.entries("street")), 3)
        self.assertEqual(index.entries("street")[-1].canonical, " Alpha ")

    def test_no_prefix_alias_house_number_or_typo_handling(self):
        self.write("street", ["Alpha Beta"])
        self.write("province", ["City Gamma"])
        (self.directory / "aliases.json").write_text('{"street":{"Alpha Beta":["AB"]}}')
        index = build_index(self.directory)
        for query in ("AB", "12 Alpha Beta", "Street Alpha Beta", "Alpha Btea"):
            self.assertEqual(index.exact_lookup("street", query), ())
        self.assertEqual(index.exact_lookup("province", "Gamma"), ())
        self.assertEqual(index.exact_lookup("province", "City Gamma"), ("City Gamma",))

    def test_category_isolation_and_unknown_category(self):
        self.write("street", ["Shared"])
        index = build_index(self.directory)
        self.assertEqual(index.exact_lookup("ward", "Shared"), ())
        self.assertEqual(index.entries("province"), ())
        for call in (lambda: index.entries("district"), lambda: index.exact_lookup("district", "X")):
            with self.assertRaises(KeyError):
                call()

    def test_cached_immutable_entries_and_result(self):
        self.write("street", ["Alpha"])
        index = build_index(self.directory)
        self.assertIs(index.entries("street"), index.entries("street"))
        self.assertIsInstance(index.exact_lookup("street", "Alpha"), tuple)
        with self.assertRaises(AttributeError):
            index.entries("street")[0].canonical = "Changed"
        with self.assertRaises(TypeError):
            index.tries["street"] = None
        self.write("street", ["Changed"])
        self.assertEqual(index.exact_lookup("street", "Alpha"), ("Alpha",))

    def test_missing_directory_or_required_csv(self):
        with self.assertRaises(FileNotFoundError):
            build_index(self.directory / "missing")
        (self.directory / "ward.csv").unlink()
        with self.assertRaises(FileNotFoundError):
            build_index(self.directory)

    def test_csv_validation(self):
        for content in ("name\nAlpha\n", "canonical,extra\nAlpha,X\n", "canonical\nAlpha,X\n", 'canonical\n"unfinished', 'canonical\n"  "\n'):
            with self.subTest(content=content):
                (self.directory / "street.csv").write_text(content, encoding="utf-8")
                with self.assertRaises(ValueError):
                    build_index(self.directory)

    def test_csv_quotes_multiline_and_canonical_preservation(self):
        names = [" A, B ", "Alpha\nBeta", "---"]
        self.write("street", names)
        index = build_index(self.directory)
        self.assertEqual([e.canonical for e in index.entries("street")], names)
        self.assertEqual(index.exact_lookup("street", "alpha beta"), ("Alpha\nBeta",))
        self.assertEqual(index.exact_lookup("street", "---"), ("---",))

    def test_empty_queries_and_empty_dictionaries(self):
        index = build_index(self.directory)
        self.assertEqual(index.exact_lookup("street", "  "), ())
        self.assertEqual(index.node_counts()["street"], {"uncompressed": 1, "compressed": 1})
        with self.assertRaises(TypeError):
            index.exact_lookup("street", None)

    def test_compressed_edges_require_every_word(self):
        trie = WordTrie((DatabaseEntry("A B C", "street", "a b c"),))
        self.assertEqual(trie.node_count(), 2)
        for query in ("a", "a b", "a x c", "a b c d", "b c"):
            self.assertEqual(trie.lookup(query), ())
        self.assertEqual(trie.lookup("a b c"), ("A B C",))

    def test_terminal_nodes_survive_compression_and_branching(self):
        names = ("a b", "a b c d", "a b c e", "x y z")
        entries = tuple(DatabaseEntry(name, "street", name) for name in names)
        trie = WordTrie(entries)
        for name in names:
            self.assertEqual(trie.lookup(name), (name,))
        self.assertEqual(trie.lookup("a b c"), ())
        self.assertLess(trie.node_count(), WordTrie(entries, compress=False).node_count())

    def test_seeded_randomized_comparison_and_long_path(self):
        rng = random.Random(2026)
        keys = [" ".join(rng.choices(("a", "b", "c", "d"), k=rng.randint(1, 8))) for _ in range(400)]
        keys += [" ".join(f"word{i}" for i in range(1500))]
        entries = tuple(DatabaseEntry(f"Name {i}", "street", key) for i, key in enumerate(keys))
        expected = {}
        for entry in entries:
            expected.setdefault(entry.normalized, []).append(entry.canonical)
        compressed, ordinary = WordTrie(entries), WordTrie(entries, compress=False)
        for query in keys + ["a b c d a b c d x", "missing", ""]:
            self.assertEqual(compressed.lookup(query), tuple(expected.get(query, ())))
            self.assertEqual(compressed.lookup(query), ordinary.lookup(query))
        self.assertLess(compressed.node_count(), ordinary.node_count())

    def test_main_reuses_index_with_new_tuple_api(self):
        from src.main import run_pipeline
        self.write("street", ["Alpha Beta"])
        observed = []

        def segment(raw):
            return {"raw_address": raw, "spans": [{"field": "street", "text": raw}]}

        def search(segmented, index):
            observed.append(index)
            matches = index.exact_lookup("street", segmented["raw_address"])
            return {"street": matches[0] if len(matches) == 1 else None, "ward": None, "province": None}

        output = io.StringIO()
        with patch("src.main._load_teammate_functions", return_value=(build_index, segment, search)):
            run_pipeline(["alpha beta", "unknown"], self.directory, output)
        self.assertIs(observed[0], observed[1])
        self.assertEqual([json.loads(line)["street"] for line in output.getvalue().splitlines()], ["Alpha Beta", None])


if __name__ == "__main__":
    unittest.main()
