from dataclasses import dataclass

from .normalizer import Category


@dataclass(frozen=True, slots=True)
class DatabaseEntry:
    canonical: str
    category: Category
    normalized: str
