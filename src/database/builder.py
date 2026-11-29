from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

from .loader import load_database
from .models import DatabaseEntry
from .normalizer import CATEGORIES, Category, normalize_key
from .trie import WordTrie


@dataclass(frozen=True, slots=True)
class AddressIndex:
    tries: Mapping[Category, WordTrie]
    _entries: Mapping[Category, tuple[DatabaseEntry, ...]]

    def exact_lookup(self, field: Category, text: str) -> tuple[str, ...]:
        return self.tries[field].lookup(normalize_key(text))

    def entries(self, category: Category) -> tuple[DatabaseEntry, ...]:
        return self._entries[category]

    def node_counts(self) -> dict[str, dict[str, int]]:
        return {
            category: {
                "uncompressed": WordTrie(self._entries[category], compress=False).node_count(),
                "compressed": self.tries[category].node_count(),
            }
            for category in CATEGORIES
        }


def build_index(database_dir: Path) -> AddressIndex:
    entries = load_database(database_dir)
    tries = {category: WordTrie(entries[category]) for category in CATEGORIES}
    return AddressIndex(MappingProxyType(tries), MappingProxyType(entries))
